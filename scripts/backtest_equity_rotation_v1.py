"""Offline, research-only monthly sector ETF rotation backtest."""

from __future__ import annotations

import json
import sys
import warnings
from collections import Counter
from pathlib import Path

# Keep imports from creating bytecode files in the existing project tree.
sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from scripts import backtest_dca_upgrade_v2 as v2  # noqa: E402
from scripts import backtest_external_filter_v1 as baseline  # noqa: E402

OUTPUT = ROOT / "reports/equity_rotation_v1"
GROUPS = ("Bond-Only", "B2", "E1", "E2", "E3")
LOOKBACK = 60
FEE = 0.0005


def select_equities(prices: pd.DataFrame, group: str) -> list[str]:
    """Rank using only the supplied history, whose last row is signal day T."""
    if group == "B2" or len(prices) <= LOOKBACK:
        return sorted(prices.columns)
    window = prices.iloc[-(LOOKBACK + 1) :]
    momentum = window.iloc[-1] / window.iloc[0] - 1
    volatility = window.pct_change(fill_method=None).iloc[1:].std(ddof=1)
    if group == "E1":
        score = momentum
    elif group == "E2":
        score = volatility
    elif group == "E3":
        score = momentum / volatility.replace(0, np.nan)
    else:
        raise ValueError(f"unknown strategy: {group}")
    score = score.replace([np.inf, -np.inf], np.nan).dropna().sort_index()
    if len(score) < 5:
        raise ValueError(f"fewer than five valid rankings for {group}")
    return score.sort_values(ascending=group == "E2", kind="stable").index[:5].tolist()


def rebalance(
    old_values: np.ndarray, cash: float, weights: np.ndarray, fee: float
) -> tuple[np.ndarray, float, float]:
    """Hit target weights after paying fees on both sales and purchases."""
    wealth = float(old_values.sum() + cash)
    low, high = 0.0, wealth
    for _ in range(60):
        after = (low + high) / 2
        traded = float(np.abs(weights * after - old_values).sum())
        if after + fee * traded > wealth:
            high = after
        else:
            low = after
    values = weights * ((low + high) / 2)
    traded = float(np.abs(values - old_values).sum())
    return values, traded, fee * traded


def simulate(
    prices: pd.DataFrame,
    bond: np.ndarray,
    flows: np.ndarray,
    group: str,
    *,
    fee: float = FEE,
) -> dict:
    if group not in GROUPS or not 0 <= fee < 1:
        raise ValueError("invalid group or fee")
    close = prices.to_numpy(dtype=float)
    bond = np.asarray(bond, dtype=float)
    flows = np.asarray(flows, dtype=float)
    n, n_assets = close.shape
    if (
        n < 2
        or n_assets < 5
        or len(bond) != n
        or len(flows) != n
        or not prices.index.is_monotonic_increasing
        or prices.index.has_duplicates
        or not np.isfinite(close).all()
        or not np.isfinite(bond).all()
        or not np.isfinite(flows).all()
        or (close <= 0).any()
        or (bond <= 0).any()
        or (flows < 0).any()
        or flows[0] <= 0
    ):
        raise ValueError("invalid price or contribution panel")

    shares = np.zeros(n_assets + 1)
    weights = np.zeros(n_assets + 1)
    portfolio, curve, costs, turnover = (np.zeros(n) for _ in range(4))
    events = []
    for i in range(n):
        current_prices = np.r_[close[i], bond[i]]
        old_values = shares * current_prices
        new_month = i > 0 and prices.index[i].to_period("M") != prices.index[
            i - 1
        ].to_period("M")
        if i == 0 or (new_month and group != "Bond-Only"):
            weights[:] = 0
            if group == "Bond-Only":
                selected = []
                weights[-1] = 1
            else:
                # On an execution day use the prior close only for selection.
                selected = (
                    select_equities(prices.iloc[:i], group)
                    if i
                    else sorted(prices.columns)
                )
                weights[[prices.columns.get_loc(code) for code in selected]] = (
                    0.6 / len(selected)
                )
                weights[-1] = 0.4
            values, turnover[i], costs[i] = rebalance(
                old_values, flows[i], weights, fee
            )
        else:
            purchases = weights * flows[i] / (1 + fee)
            values = old_values + purchases
            turnover[i] = purchases.sum()
            costs[i] = fee * turnover[i]
        shares = values / current_prices
        portfolio[i] = values.sum()
        curve[i] = (
            portfolio[i] / flows[i]
            if i == 0
            else curve[i - 1] * (portfolio[i] - flows[i]) / portfolio[i - 1]
        )
        if new_month and group != "Bond-Only":
            allocations = {
                code: float(values[j] / portfolio[i])
                for j, code in enumerate(prices.columns)
                if values[j] > 0
            }
            allocations[v2.SAFE_CODE] = float(values[-1] / portfolio[i])
            events.append(
                {
                    "trigger": "month_end",
                    "signal_date": str(prices.index[i - 1].date()),
                    "execution_date": str(prices.index[i].date()),
                    "warmup": i - 1 < LOOKBACK,
                    "selected": selected,
                    "weights_after_cost": allocations,
                    "trade_notional": float(turnover[i]),
                    "transaction_cost": float(costs[i]),
                }
            )
    return {
        "portfolio": portfolio,
        "curve": curve,
        "costs": costs,
        "turnover": turnover,
        "rebalance_events": events,
    }


def build_report() -> dict:
    prices, bond, check = v2.load_hfq_data()
    registry = json.loads(v2.REGISTRY.read_text(encoding="utf-8"))
    names = {row["etf_code"]: row["etf_name"] for row in registry["etfs"]}
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        amounts = baseline.prepare_dca(prices)
    warning_counts = Counter(f"{w.category.__name__}: {w.message}" for w in caught)

    reference = baseline.dca_curve(prices.to_numpy(dtype=float), amounts)
    no_fee = v2.simulate(prices, amounts, bond, "A", fee=0)["curve"]
    if not np.allclose(reference, no_fee, rtol=1e-10, atol=1e-12):
        raise AssertionError("fee-free DCA baseline does not match")
    flows = amounts.sum(axis=1)
    report = {
        "schema": "equity_rotation_v1",
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
        "start": str(prices.index[0].date()),
        "end": str(prices.index[-1].date()),
        "trading_days": len(prices),
        "equity_codes": list(prices.columns),
        "bond_code": v2.SAFE_CODE,
        "price_basis": "HFQ ETF exchange close, not approved fund NAV",
        "panel_sha256": v2.sha256(v2.PANEL),
        "data_check_sha256": v2.sha256(v2.DATA_CHECK),
        "registry_sha256": v2.sha256(v2.REGISTRY),
        "data_check_complete": check["complete"] and check["date_aligned"],
        "fee_one_way": FEE,
        "lookback_trading_returns": LOOKBACK,
        "contribution_method": "dca_upgrade_v2 daily dynamic amounts summed across 27 ETFs; each group receives the same total and invests it at current target weights",
        "contributions_total": float(flows.sum()),
        "per_etf_daily_contribution_range": [
            float(amounts.min()),
            float(amounts.max()),
        ],
        "total_daily_contribution_range": [float(flows.min()), float(flows.max())],
        "baseline_no_fee_max_abs_difference": float(np.max(np.abs(reference - no_fee))),
        "warning_counts": dict(warning_counts),
        "groups": {},
    }
    for group in GROUPS:
        run = simulate(prices, bond, flows, group)
        metrics = v2.metrics(run, prices.index, amounts)
        metrics.pop("quarter_end_rebalances")
        metrics.pop("deviation_band_rebalances")
        events = run["rebalance_events"]
        counts = Counter(
            code
            for event in events
            if event["execution_date"].startswith("2026-") and not event["warmup"]
            for code in event["selected"]
        )
        frequency = [
            {"etf_code": code, "etf_name": names[code], "months": count}
            for code, count in sorted(
                counts.items(), key=lambda item: (-item[1], item[0])
            )
        ]
        report["groups"][group] = {
            "metrics": metrics,
            "annual": v2.annual_metrics(run["curve"], prices.index),
            "selection_frequency_2026": frequency,
            "rebalance_events": events,
        }
    return report


def render(report: dict) -> str:
    pct = v2.pct
    number = v2.number
    groups = report["groups"]
    first_rotation = next(
        event for event in groups["E1"]["rebalance_events"] if not event["warmup"]
    )
    lines = [
        "# 行业 ETF 月度轮动：60/40 离线回测 V1",
        "",
        "仅供 research-only；`BACKTEST_CREDIBILITY_BLOCKED`，不改变 Gate、持仓或生产权限。",
        f"样本：{report['start']} 至 {report['end']}，{report['trading_days']} 个交易日，27 只行业 ETF 和 511010。",
        "价格为后复权 ETF 交易所收盘价，复权口径包含分配影响；不属于已批准的基金净值证据。",
        "",
        "## 计算口径",
        "",
        "- 与 DCA V2 使用相同的 27 只 ETF、每日动态定投总额和时间加权收益；五组每天投入相同总额，按各自当期目标权重分配。B2 月度将权益端重置为 27 只等权。",
        f"- 本样本每只 ETF 单日投入范围为 {report['per_etf_daily_contribution_range'][0]:.2f}–{report['per_etf_daily_contribution_range'][1]:.2f}，组合每日总投入范围为 {report['total_daily_contribution_range'][0]:.2f}–{report['total_daily_contribution_range'][1]:.2f}。",
        "- V2 原 B2 按各 ETF 动态金额分别买入，并用季度或偏离阈值触发股债调整；本次按月重置个券权重，故两次 B2 数值不能直接视为相同基线。",
        "- 60 日收益为 T 收盘 / T 前 60 个交易日收盘 − 1；波动率是截至 T 的 60 个日收益率样本标准差（ddof=1），E3 用未年化日波动率作分母；并列按 ETF 代码升序。",
        "- 每月最后观测交易日 T 收盘选定名单和权重，下一交易日 T+1 收盘执行；执行日根据成交价计算数量，使扣费后权重精确达到目标。该收盘价成交是理想化假设。",
        "- 信号窗口不足 60 个日收益率时，权益端持有 27 只等权；有完整窗口后，E1/E2/E3 依次持有动量、低波、风险调整动量前 5 只。最后一个样本日无下一交易日，不虚构执行。",
        f"- 受月末调仓时点约束，首次切换前 5 名的信号日为 {first_rotation['signal_date']}，执行日为 {first_rotation['execution_date']}。",
        "- 每笔买卖单边成本 0.05%，包括首次及每日投入、换仓和再平衡；成交使用可分割份额，不考虑冲击、涨跌停、停牌或整手限制。",
        "- 年化收益按实际日历天数计算；Sharpe 以日度时间加权收益、零无风险利率和 252 日年化计算；最大回撤含期初净值，年度回撤以年初前一交易日净值为起点。",
        "- 年均换手率 = 全部买卖成交额之和 / 日均组合资产 / 样本年数，包含每日新增投入和双边成交；累计交易成本占比 = 累计成本 / 累计投入。",
        "- 这是固定 27 只样本池上的历史回测，尚未做独立样本外验证或幸存者偏差校正。",
        f"- 无成本原 DCA 基线逐日复核最大绝对误差：{report['baseline_no_fee_max_abs_difference']:.3g}；累计投入 {report['contributions_total']:.2f}。",
        "",
        "## 全区间核心指标",
        "",
        "| 组别 | 累计收益 | 年化收益 | Sharpe | 最大回撤 | Calmar | 年均换手率 | 累计交易成本占比 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        m = groups[group]["metrics"]
        lines.append(
            f"| {group} | {pct(m['total_return'])} | {pct(m['annual_return'])} | "
            f"{number(m['sharpe'])} | {pct(m['max_drawdown'])} | {number(m['calmar'])} | "
            f"{pct(m['annual_turnover'])} | {pct(m['transaction_cost_pct_contributions'])} |"
        )
    lines += [
        "",
        "## 年度收益 / 年内最大回撤",
        "",
        "| 组别 | 2023 | 2024 | 2025 | 2026 YTD |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for group in GROUPS:
        annual = groups[group]["annual"]
        cells = [
            f"{pct(annual[y]['return'])} / {pct(annual[y]['max_drawdown'])}"
            for y in ("2023", "2024", "2025", "2026")
        ]
        lines.append(f"| {group} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "## 2026 年权益端高频入选 ETF",
        "",
        "按 2026 年实际调仓执行日计数，每月每只入选记 1 次；包括上年 12 月信号在次年 1 月执行，按频次降序、ETF 代码升序取前 5。ETF 名称用于人工识别，并非唯一申万行业分类。完整每月名单见 JSON。",
        "",
        "| 组别 | 排名 | ETF 代码 | ETF 名称 | 入选月数 |",
        "| --- | ---: | --- | --- | ---: |",
    ]
    for group in ("E1", "E2", "E3"):
        for rank, row in enumerate(groups[group]["selection_frequency_2026"][:5], 1):
            lines.append(
                f"| {group} | {rank} | {row['etf_code']} | {row['etf_name']} | {row['months']} |"
            )
    lines += ["", "## 运行警告", ""]
    if report["warning_counts"]:
        for warning, count in report["warning_counts"].items():
            lines.append(f"- {count} 次：{warning}")
    else:
        lines.append("- 无。")
    return "\n".join(lines) + "\n"


def main() -> None:
    targets = [OUTPUT / "summary.md", OUTPUT / "summary.json"]
    report = build_report()
    markdown = render(report)
    json_text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if any(path.exists() for path in targets):
        if all(path.exists() for path in targets) and all(
            path.read_text(encoding="utf-8") == expected
            for path, expected in zip(targets, (markdown, json_text), strict=True)
        ):
            print(f"Verified existing reports in {OUTPUT}; no files changed")
            return
        raise FileExistsError(f"refusing to overwrite existing outputs in {OUTPUT}")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    targets[1].write_text(json_text, encoding="utf-8")
    targets[0].write_text(markdown, encoding="utf-8")
    print(f"Wrote {OUTPUT}; groups={','.join(GROUPS)}")


if __name__ == "__main__":
    main()
