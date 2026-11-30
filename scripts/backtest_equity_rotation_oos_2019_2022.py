"""Run the 2019-2022 out-of-sample sector ETF rotation comparison."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from scripts import backtest_dca_upgrade_v2 as v2  # noqa: E402
from scripts import backtest_equity_rotation_v1 as v1  # noqa: E402
from scripts import fetch_etf_hfq_data as fetcher  # noqa: E402

OUTPUT = ROOT / "reports/equity_rotation_oos_2019_2022"
DATA_DIR = ROOT / "data/research/etf_hfq_2019_2022"
START = "2019-01-02"
END = "2022-12-30"
LOOKBACK = 60
MIN_CLOSES = LOOKBACK + 1
FEE = 0.0005
GROUPS = ("Bond-Only", "B2", "E1", "E2")


def load_data(
    data_dir: Path = DATA_DIR,
    registry_path: Path = fetcher.REGISTRY,
) -> tuple[pd.DataFrame, np.ndarray, dict[str, Any], dict[str, str]]:
    check_path = data_dir / "data_check.json"
    panel_path = data_dir / "etf_hfq_close.csv"
    check = json.loads(check_path.read_text(encoding="utf-8"))
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    names = {str(row["etf_code"]): str(row["etf_name"]) for row in registry["etfs"]}
    codes = sorted(names)
    if (
        check.get("complete") is not True
        or check.get("start") != START
        or check.get("end") != END
        or check.get("success_count") != 28
    ):
        raise ValueError(
            "2019-2022 HFQ data check does not report complete 28/28 coverage"
        )

    panel = pd.read_csv(panel_path, parse_dates=["date"]).sort_values("date")
    expected = {"date", *codes, fetcher.SAFE_CODE}
    if set(panel.columns) != expected:
        missing = sorted(expected - set(panel.columns))
        extra = sorted(set(panel.columns) - expected)
        raise ValueError(f"HFQ panel schema mismatch; missing={missing}, extra={extra}")
    if panel["date"].duplicated().any():
        raise ValueError("duplicate dates in HFQ panel")
    first = panel["date"].iloc[0].strftime("%Y-%m-%d")
    last = panel["date"].iloc[-1].strftime("%Y-%m-%d")
    if first != START or last != END:
        raise ValueError(f"HFQ panel range mismatch: {first}..{last}")

    safe = panel[fetcher.SAFE_CODE].to_numpy(dtype=float)
    values = panel[codes].to_numpy(dtype=float)
    if not np.isfinite(safe).all() or (safe <= 0).any():
        raise ValueError("511010 closes must be finite and positive")
    present = np.isfinite(values)
    if (values[present] <= 0).any():
        raise ValueError("industry ETF closes must be positive")
    if not present[-1].all():
        raise ValueError("every industry ETF must reach the sample end")
    return panel.set_index("date")[codes], safe, check, names


def eligibility(
    prices: pd.DataFrame,
    signal_row: int,
    *,
    require_lookback: bool,
) -> list[str]:
    """Return assets observable by the signal close, without future rows."""
    history = prices.iloc[: signal_row + 1]
    if require_lookback:
        window = history.iloc[-MIN_CLOSES:]
        return [
            code
            for code in prices.columns
            if len(window) == MIN_CLOSES and window[code].notna().all()
        ]
    return [code for code in prices.columns if history[code].notna().any()]


def select_equities(
    prices: pd.DataFrame,
    signal_row: int,
    group: str,
) -> list[str]:
    if group == "B2":
        return eligibility(prices, signal_row, require_lookback=False)
    if group not in {"E1", "E2"}:
        raise ValueError(f"unknown equity group: {group}")
    codes = eligibility(prices, signal_row, require_lookback=True)
    if not codes:
        return []
    window = prices.iloc[signal_row - LOOKBACK : signal_row + 1][codes]
    if len(window) != MIN_CLOSES:
        return []
    if group == "E1":
        score = window.iloc[-1] / window.iloc[0] - 1
        ranked = score.sort_values(ascending=False, kind="stable")
    else:
        score = window.pct_change(fill_method=None).std(ddof=1)
        ranked = score.sort_values(ascending=True, kind="stable")
    return ranked.index[:5].tolist()


def target_weights(
    prices: pd.DataFrame,
    signal_row: int,
    execution_row: int,
    group: str,
) -> tuple[np.ndarray, list[str], list[str]]:
    weights = np.zeros(len(prices.columns) + 1)
    if group == "Bond-Only":
        weights[-1] = 1.0
        return weights, [], []
    eligible = eligibility(prices, signal_row, require_lookback=False)
    executable = prices.iloc[execution_row].notna()
    selected = [
        code for code in select_equities(prices, signal_row, group) if executable[code]
    ]
    if selected:
        for code in selected:
            weights[prices.columns.get_loc(code)] = 0.6 / len(selected)
    weights[-1] = 1.0 - weights.sum()
    return weights, selected, eligible


def simulate(
    prices: pd.DataFrame,
    bond: np.ndarray,
    group: str,
    *,
    fee: float = FEE,
) -> dict[str, Any]:
    close = prices.to_numpy(dtype=float)
    valuation_close = prices.ffill().to_numpy(dtype=float)
    bond = np.asarray(bond, dtype=float)
    n, assets = close.shape
    if (
        group not in GROUPS
        or not 0 <= fee < 1
        or n != len(bond)
        or not prices.index.is_monotonic_increasing
        or prices.index.has_duplicates
    ):
        raise ValueError("invalid group, fee, or price panel")

    shares = np.zeros(assets + 1)
    weights = np.zeros(assets + 1)
    portfolio = np.zeros(n)
    curve = np.zeros(n)
    costs = np.zeros(n)
    turnover = np.zeros(n)
    events: list[dict[str, Any]] = []
    for row in range(n):
        mark = np.where(np.isfinite(valuation_close[row]), valuation_close[row], 1.0)
        current = np.r_[mark, bond[row]]
        old_values = shares * current
        new_month = row > 0 and (
            prices.index[row].to_period("M") != prices.index[row - 1].to_period("M")
        )
        should_initialize = row == 0
        should_rebalance = row > 0 and new_month
        if should_initialize or should_rebalance:
            signal_row = row if should_initialize else row - 1
            weights, selected, eligible = target_weights(prices, signal_row, row, group)
            values, turnover[row], costs[row] = v1.rebalance(
                old_values, 1.0 if should_initialize else 0.0, weights, fee
            )
            if should_rebalance:
                events.append(
                    {
                        "signal_date": str(prices.index[signal_row].date()),
                        "execution_date": str(prices.index[row].date()),
                        "group": group,
                        "selected": selected,
                        "eligible_count": len(eligible),
                        "warmup_insufficient": not selected,
                        "weights_after_cost": {
                            code: float(values[index] / values.sum())
                            for index, code in enumerate(prices.columns)
                            if values[index] > 0
                        }
                        | {fetcher.SAFE_CODE: float(values[-1] / values.sum())},
                        "trade_notional": float(turnover[row]),
                        "transaction_cost": float(costs[row]),
                    }
                )
        else:
            values = old_values
        shares = values / current
        portfolio[row] = float(values.sum())
        curve[row] = portfolio[row]

    daily = curve[1:] / curve[:-1] - 1
    std = float(np.std(daily, ddof=1))
    drawdown_series = np.r_[1.0, curve]
    drawdown = float(
        np.min(drawdown_series / np.maximum.accumulate(drawdown_series) - 1)
    )
    years = (prices.index[-1] - prices.index[0]).days / 365.25
    annual = float(curve[-1] ** (1 / years) - 1)
    metrics = {
        "total_return": float(curve[-1] - 1),
        "annual_return": annual,
        "sharpe": float(np.mean(daily) / std * math.sqrt(252)) if std > 0 else None,
        "max_drawdown": drawdown,
        "calmar": annual / abs(drawdown) if drawdown < 0 else None,
        "annual_turnover": float(turnover.sum() / np.mean(portfolio) / years),
        "transaction_cost_amount": float(costs.sum()),
        "transaction_cost_pct_initial_capital": float(costs.sum()),
        "rebalance_executions": len(events),
    }
    return {
        "portfolio": portfolio,
        "curve": curve,
        "costs": costs,
        "turnover": turnover,
        "rebalance_events": events,
        "metrics": metrics,
        "annual": v2.annual_metrics(curve, prices.index),
    }


def build_report() -> dict[str, Any]:
    prices, bond, check, names = load_data()
    report: dict[str, Any] = {
        "schema": "equity_rotation_oos_2019_2022_v1",
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
        "start": str(prices.index[0].date()),
        "end": str(prices.index[-1].date()),
        "trading_days": len(prices),
        "equity_codes": list(prices.columns),
        "bond_code": fetcher.SAFE_CODE,
        "price_basis": "HFQ ETF exchange close, not approved fund NAV",
        "fee_one_way": FEE,
        "lookback_trading_returns": LOOKBACK,
        "minimum_complete_closes": MIN_CLOSES,
        "calendar_policy": check.get("calendar_policy"),
        "data_check_sha256": v2.sha256(DATA_DIR / "data_check.json"),
        "panel_sha256": v2.sha256(DATA_DIR / "etf_hfq_close.csv"),
        "registry_sha256": v2.sha256(fetcher.REGISTRY),
        "listing_dates": {
            code: str(prices[code].first_valid_index().date())
            for code in prices.columns
        },
        "groups": {},
    }
    for group in GROUPS:
        run = simulate(prices, bond, group)
        report["groups"][group] = {
            "metrics": run["metrics"],
            "annual": run["annual"],
            "rebalance_events": run["rebalance_events"],
        }
    return report


def render(report: dict[str, Any]) -> str:
    pct = v2.pct
    number = v2.number
    groups = report["groups"]
    lines = [
        "# 行业 ETF 月度轮动：2019–2022 样本外验证",
        "",
        "仅供 research-only；`BACKTEST_CREDIBILITY_BLOCKED`，不改变 Gate、持仓或生产权限。",
        f"样本：{report['start']} 至 {report['end']}，{report['trading_days']} 个交易日。",
        "价格为后复权 ETF 交易所收盘价；不是已批准的基金净值证据。",
        "",
        "## 计算口径",
        "",
        "- 初始资本为 1，B2/E1/E2 执行后权益 60%、511010 40%；Bond-Only 始终 100% 持有 511010。",
        "- 每月最后一个观测交易日 T 收盘形成信号，下一交易日 T+1 收盘按目标权重再平衡；最后一个无下一交易日的月末不虚构执行。",
        f"- E1/E2 仅使用截至 T 已有 {report['minimum_complete_closes']} 个连续收盘观测的 ETF，对应 60 个日收益；不足 5 只时全选等权，无有效名单时当月持有债券。",
        "- B2 仅纳入截至 T 已有观测的行业 ETF 并等权；ETF 上市前不进入面板权重。",
        "- 每笔买卖单边成本 0.05%；换手为买卖成交额合计，按平均组合资产和实际年数年化。",
        "- 年化收益按实际日历天数；Sharpe 使用日度时间加权收益、零无风险利率和 252 日年化；回撤含期初净值。",
        "",
        "## 全区间核心指标",
        "",
        "| 组别 | 累计收益 | 年化收益 | Sharpe | 最大回撤 | Calmar | 年均换手率 | 累计交易成本占初始资本 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        metric = groups[group]["metrics"]
        lines.append(
            f"| {group} | {pct(metric['total_return'])} | {pct(metric['annual_return'])} | "
            f"{number(metric['sharpe'])} | {pct(metric['max_drawdown'])} | "
            f"{number(metric['calmar'])} | {pct(metric['annual_turnover'])} | "
            f"{pct(metric['transaction_cost_pct_initial_capital'])} |"
        )
    lines += [
        "",
        "## 年度收益 / 年内最大回撤",
        "",
        "| 组别 | 2019 | 2020 | 2021 | 2022 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        annual = groups[group]["annual"]
        cells = [
            f"{pct(annual[year]['return'])} / {pct(annual[year]['max_drawdown'])}"
            for year in ("2019", "2020", "2021", "2022")
        ]
        lines.append(f"| {group} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main() -> None:
    check_path = DATA_DIR / "data_check.json"
    complete = False
    if check_path.exists():
        complete = (
            json.loads(check_path.read_text(encoding="utf-8")).get("complete") is True
        )
    if not complete:
        fetcher.run(
            output_dir=DATA_DIR,
            start=START,
            end=END,
            full_calendar=False,
            provider="auto",
            sleep_seconds=0.5,
            force=check_path.exists(),
        )
    report = build_report()
    markdown = render(report)
    json_text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    targets = (OUTPUT / "summary.json", OUTPUT / "summary.md")
    if any(path.exists() for path in targets):
        if all(path.exists() for path in targets) and all(
            path.read_text(encoding="utf-8") == expected
            for path, expected in zip(targets, (json_text, markdown), strict=True)
        ):
            print(f"Verified existing reports in {OUTPUT}; no files changed")
            return
        raise FileExistsError(f"refusing to overwrite existing outputs in {OUTPUT}")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    targets[0].write_text(json_text, encoding="utf-8")
    targets[1].write_text(markdown, encoding="utf-8")
    print(f"Wrote {OUTPUT}")


if __name__ == "__main__":
    main()
