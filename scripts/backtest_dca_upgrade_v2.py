"""Research-only DCA rebalancing study using HFQ ETF closes."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import backtest_external_filter_v1 as baseline  # noqa: E402

DATA_DIR = ROOT / "data/research/etf_hfq_2023_2026"
DATA_CHECK = DATA_DIR / "data_check.json"
PANEL = DATA_DIR / "etf_hfq_close.csv"
REGISTRY = ROOT / "data/research/unified_etf_registry.json"
OUTPUT = ROOT / "reports/dca_upgrade_v2"
START, END = "2023-01-03", "2026-11-27"
SAFE_CODE = "511010"
FEE = 0.0005
REBALANCE_BAND = 0.05
GROUPS = {"A": 1.00, "B1": 0.70, "B2": 0.60, "B3": 0.50}


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_hfq_data(
    panel_path: Path = PANEL,
    check_path: Path = DATA_CHECK,
    registry_path: Path = REGISTRY,
) -> tuple[pd.DataFrame, np.ndarray, dict[str, Any]]:
    check = json.loads(check_path.read_text(encoding="utf-8"))
    if (
        check.get("complete") is not True
        or check.get("date_aligned") is not True
        or check.get("success_count") != 28
    ):
        raise ValueError("HFQ data check does not report complete 28/28 coverage")
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    codes = sorted(str(row["etf_code"]) for row in registry["etfs"])
    if len(codes) != 27 or len(set(codes)) != 27:
        raise ValueError("the registry must contain exactly 27 unique ETFs")
    panel = pd.read_csv(panel_path, parse_dates=["date"])
    expected = {"date", *codes, SAFE_CODE}
    if set(panel.columns) != expected:
        missing = sorted(expected - set(panel.columns))
        extra = sorted(set(panel.columns) - expected)
        raise ValueError(f"HFQ panel schema mismatch; missing={missing}, extra={extra}")
    if panel["date"].duplicated().any():
        raise ValueError("duplicate dates in HFQ panel")
    panel = panel.sort_values("date").reset_index(drop=True)
    if (
        panel["date"].iloc[0].strftime("%Y-%m-%d") != START
        or panel["date"].iloc[-1].strftime("%Y-%m-%d") != END
        or panel[codes + [SAFE_CODE]].isna().any().any()
    ):
        raise ValueError("HFQ panel date range or completeness mismatch")
    values = panel[codes + [SAFE_CODE]].to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values <= 0).any():
        raise ValueError("HFQ closes must be finite and positive")
    prices = panel.set_index("date")[codes]
    hedge = panel[SAFE_CODE].to_numpy(dtype=float)
    return prices, hedge, check


def quarterly_signals(dates: pd.DatetimeIndex) -> np.ndarray:
    quarters = dates.year.to_numpy() * 4 + dates.quarter.to_numpy()
    signals = np.zeros(len(dates), dtype=bool)
    signals[:-1] = quarters[:-1] != quarters[1:]
    return signals


def plan_rebalance(
    equity: float,
    safe: float,
    safe_units: float,
    safe_price: float,
    weights: np.ndarray,
    equity_target: float,
    fee: float,
    safe_fee: float,
) -> dict[str, Any] | None:
    """Freeze an order at T using the current close and total target weights."""
    total = equity + safe
    if total <= 0 or weights.sum() <= 0 or not 0 < equity_target <= 1:
        return None
    deviation = equity - equity_target * total
    if abs(deviation) <= 1e-10 * total:
        return None
    if deviation > 0:
        cost_fraction = (fee + safe_fee) / (1 + safe_fee)
        notional = deviation / (1 - equity_target * cost_fraction)
        return {"kind": "sell_equity", "fraction": min(notional / equity, 1.0)}
    cost_fraction = (fee + safe_fee) / (1 - safe_fee)
    notional = -deviation / (1 + equity_target * cost_fraction)
    units = min(
        notional * (1 + fee) / ((1 - safe_fee) * safe_price),
        safe_units,
    )
    return {
        "kind": "buy_equity",
        "safe_units": units,
        "weights": weights / weights.sum(),
    }


def simulate(
    prices: pd.DataFrame,
    contributions: np.ndarray,
    hedge: np.ndarray,
    group: str,
    *,
    fee: float = FEE,
) -> dict[str, Any]:
    if group not in GROUPS or not 0 <= fee < 1:
        raise ValueError("invalid group or transaction fee")
    close = prices.to_numpy(dtype=float)
    contributions = np.asarray(contributions, dtype=float)
    hedge = np.asarray(hedge, dtype=float)
    if (
        close.shape != contributions.shape
        or len(hedge) != len(prices)
        or not np.isfinite(close).all()
        or not np.isfinite(hedge).all()
        or not np.isfinite(contributions).all()
        or (close <= 0).any()
        or (hedge <= 0).any()
        or (contributions < 0).any()
        or contributions[0].sum() <= 0
    ):
        raise ValueError("invalid prices, hedge or contribution panel")

    equity_target = GROUPS[group]
    safe_target = 1 - equity_target
    rebalance_enabled = safe_target > 0
    quarter_ends = quarterly_signals(prices.index)
    shares = np.zeros(close.shape[1], dtype=float)
    safe_units = 0.0
    pending: dict[str, Any] | None = None
    value = np.zeros(len(prices))
    curve = np.zeros(len(prices))
    equity_values = np.zeros(len(prices))
    safe_values = np.zeros(len(prices))
    costs = np.zeros(len(prices))
    turnover = np.zeros(len(prices))
    rebalance_events: list[dict[str, Any]] = []

    for i in range(len(prices)):
        p, hp = close[i], hedge[i]

        def buy_equity(budgets: np.ndarray) -> None:
            notional = budgets / (1 + fee)
            shares[:] += notional / p
            costs[i] += float((budgets - notional).sum())
            turnover[i] += float(notional.sum())

        def buy_safe(budget: float) -> float:
            notional = budget / (1 + fee)
            costs[i] += float(budget - notional)
            turnover[i] += notional
            return notional / hp

        def sell_safe(units: float) -> float:
            notional = units * hp
            costs[i] += notional * fee
            turnover[i] += notional
            return notional * (1 - fee)

        if pending is not None:
            event = {
                "signal_date": pending["signal_date"],
                "execution_date": str(prices.index[i].date()),
                "trigger": pending["trigger"],
                "kind": pending["kind"],
            }
            if pending["kind"] == "sell_equity":
                sold = float((shares * p).sum()) * pending["fraction"]
                shares *= 1 - pending["fraction"]
                costs[i] += sold * fee
                turnover[i] += sold
                safe_units += buy_safe(sold * (1 - fee))
                event["fraction"] = pending["fraction"]
                event["equity_notional"] = sold
            else:
                units = min(float(pending["safe_units"]), safe_units)
                safe_units -= units
                budget = sell_safe(units)
                buy_equity(budget * pending["weights"])
                event["safe_units"] = units
                event["equity_notional"] = budget / (1 + fee)
            rebalance_events.append(event)
            pending = None

        flow = contributions[i]
        buy_equity(flow * equity_target)
        if safe_target > 0:
            safe_units += buy_safe(float(flow.sum()) * safe_target)

        equity_values[i] = float(np.dot(shares, p))
        safe_values[i] = safe_units * hp
        value[i] = equity_values[i] + safe_values[i]
        if value[i] <= 0:
            raise ValueError("portfolio value must remain positive")
        curve[i] = (
            value[i] / flow.sum()
            if i == 0
            else curve[i - 1] * (value[i] - flow.sum()) / value[i - 1]
        )
        if curve[i] <= 0:
            raise ValueError("invalid time-weighted return")

        if rebalance_enabled:
            equity_weight = equity_values[i] / value[i]
            trigger = None
            if quarter_ends[i]:
                trigger = "quarter_end"
            elif abs(equity_weight - equity_target) >= REBALANCE_BAND:
                trigger = "deviation_band"
            if trigger is not None:
                weights = contributions[i].copy()
                if weights.sum() <= 0:
                    weights = shares * p
                pending = plan_rebalance(
                    equity_values[i],
                    safe_values[i],
                    safe_units,
                    hp,
                    weights,
                    equity_target,
                    fee,
                    fee,
                )
                if pending is not None:
                    pending["signal_date"] = str(prices.index[i].date())
                    pending["trigger"] = trigger

    return {
        "curve": curve,
        "portfolio": value,
        "equity": equity_values,
        "safe": safe_values,
        "costs": costs,
        "turnover": turnover,
        "rebalance_events": rebalance_events,
    }


def metrics(
    run: dict[str, Any],
    days: pd.DatetimeIndex,
    contributions: np.ndarray,
) -> dict[str, Any]:
    curve = run["curve"]
    years = (days[-1] - days[0]).days / 365.25
    total = float(curve[-1] - 1)
    annual = float(curve[-1] ** (1 / years) - 1)
    daily = curve[1:] / curve[:-1] - 1
    std = float(np.std(daily, ddof=1))
    series = np.r_[1.0, curve]
    drawdown = float(np.min(series / np.maximum.accumulate(series) - 1))
    fees = float(run["costs"].sum())
    return {
        "total_return": total,
        "annual_return": annual,
        "sharpe": float(np.mean(daily) / std * math.sqrt(252)) if std > 0 else None,
        "max_drawdown": drawdown,
        "calmar": annual / abs(drawdown) if drawdown < 0 else None,
        "annual_turnover": float(
            run["turnover"].sum() / np.mean(run["portfolio"]) / years
        ),
        "transaction_cost_amount": fees,
        "transaction_cost_pct_contributions": fees / float(contributions.sum()),
        "contributions": float(contributions.sum()),
        "rebalance_executions": len(run["rebalance_events"]),
        "quarter_end_rebalances": sum(
            event["trigger"] == "quarter_end" for event in run["rebalance_events"]
        ),
        "deviation_band_rebalances": sum(
            event["trigger"] == "deviation_band" for event in run["rebalance_events"]
        ),
    }


def annual_metrics(
    curve: np.ndarray,
    days: pd.DatetimeIndex,
) -> dict[str, dict[str, float]]:
    result: dict[str, dict[str, float]] = {}
    for year in sorted(set(days.year)):
        locations = np.flatnonzero(days.year == year)
        first, last = int(locations[0]), int(locations[-1])
        prior = 1.0 if first == 0 else float(curve[first - 1])
        year_curve = np.r_[prior, curve[first : last + 1]]
        result[str(year)] = {
            "return": float(year_curve[-1] / prior - 1),
            "max_drawdown": float(
                np.min(year_curve / np.maximum.accumulate(year_curve) - 1)
            ),
        }
    return result


def pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.2%}"


def number(value: float | None) -> str:
    return "—" if value is None else f"{value:.3f}"


def render(report: dict[str, Any]) -> str:
    lines = [
        "# DCA 股债再平衡敏感度：HFQ 回测 V2",
        "",
        "仅供研究；`BACKTEST_CREDIBILITY_BLOCKED`，不改变 Gate、持仓或生产权限。",
        f"样本：{report['start']} 至 {report['end']}，27 只行业 ETF 与 511010 国债 ETF，{report['trading_days']} 个交易日。",
        "所有价格均为后复权交易所收盘价；收益包含 ETF 分配收益的复权影响，但不是批准净值或官方证据。",
        "交易成本为每个 ETF 买卖方向单边 0.05%；T 日收盘信号、T+1 收盘执行。",
        "B1/B2/B3 在季度末或股票权重偏离目标达到 ±5 个百分点时触发再平衡；A 保持 100% 行业 ETF。",
        "累计收益为现金流调整后的时间加权收益；换手率为年度化成交额除以平均每日资产。",
        "",
        "## 全区间核心指标",
        "",
        "| 组别 | 配置 | 累计收益 | 年化收益 | Sharpe | 最大回撤 | Calmar | 年均换手率 |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for group, target in GROUPS.items():
        metric = report["groups"][group]["metrics"]
        allocation = "100/0" if target == 1 else f"{target:.0%}/{1 - target:.0%}"
        lines.append(
            f"| {group} | {allocation} | {pct(metric['total_return'])} | "
            f"{pct(metric['annual_return'])} | {number(metric['sharpe'])} | "
            f"{pct(metric['max_drawdown'])} | {number(metric['calmar'])} | "
            f"{pct(metric['annual_turnover'])} |"
        )
    lines += [
        "",
        "## 分年度收益 / 年内最大回撤",
        "",
        "| 组别 | 2023 | 2024 | 2025 | 2026 YTD（至 11-27） |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        yearly = report["groups"][group]["annual"]
        cells = [
            f"{pct(yearly[year]['return'])} / {pct(yearly[year]['max_drawdown'])}"
            for year in ("2023", "2024", "2025", "2026")
        ]
        lines.append(f"| {group} | {' | '.join(cells)} |")
    lines += [
        "",
        "年度收益与回撤均从上一年末的时间加权净值起算；首年从 1 起算。",
        "",
    ]
    return "\n".join(lines)


def build_report() -> dict[str, Any]:
    prices, hedge, data_check = load_hfq_data()
    amounts = baseline.prepare_dca(prices)
    runs = {group: simulate(prices, amounts, hedge, group) for group in GROUPS}
    report: dict[str, Any] = {
        "schema": "dca_upgrade_v2",
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
        "start": START,
        "end": END,
        "trading_days": len(prices),
        "etf_count": len(prices.columns),
        "etf_codes": list(prices.columns),
        "safe_asset": {
            "etf_code": SAFE_CODE,
            "price_basis": "AKShare HFQ ETF close",
            "data_check_complete": data_check["complete"],
            "data_check_date_aligned": data_check["date_aligned"],
        },
        "price_basis": "HFQ ETF exchange close; distributions incorporated",
        "fee_one_way": FEE,
        "rebalance_band": REBALANCE_BAND,
        "signal_timing": "T close signal; T+1 close execution",
        "panel_sha256": sha256(PANEL),
        "data_check_sha256": sha256(DATA_CHECK),
        "registry_sha256": sha256(REGISTRY),
        "groups": {},
    }
    for group, run in runs.items():
        report["groups"][group] = {
            "equity_target": GROUPS[group],
            "safe_target": 1 - GROUPS[group],
            "metrics": metrics(run, prices.index, amounts),
            "annual": annual_metrics(run["curve"], prices.index),
            "rebalance_events": run["rebalance_events"],
        }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    targets = (OUTPUT / "summary.md", OUTPUT / "summary.json")
    if any(path.exists() for path in targets):
        raise FileExistsError(f"refusing to overwrite existing outputs in {OUTPUT}")
    report = build_report()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "summary.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    (OUTPUT / "summary.md").write_text(render(report), encoding="utf-8")
    print(
        f"Wrote {OUTPUT}; groups={','.join(GROUPS)}; "
        f"ETFs={report['etf_count']}; days={report['trading_days']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
