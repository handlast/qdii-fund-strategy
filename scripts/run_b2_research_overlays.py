"""Run the research-only 2025-2026 B2 overlay comparison.

The experiment uses exchange-close HFQ data only as a research return series.
It never changes production weights, unlocks a financial gate, or creates
executable share/trade instructions.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from core.backtest.rtl_stress import (  # noqa: E402
    compare_tranched_rebalance,
    evaluate_rebalance_timing_luck,
)
from core.research.stock_bond_regime import (  # noqa: E402
    adjust_weights_for_correlation_regime,
    classify_stock_bond_regime,
)
from core.research.vol_target_overlay import (  # noqa: E402
    apply_vol_target_overlay,
)

DEFAULT_PRICES = (
    ROOT / "data/research/etf_broad_hfq_2019_2026/close.csv"
)
DEFAULT_OUTPUT_DIR = ROOT / "results/b2_research_overlays"
ASSETS = ("510300", "510500", "512890", "511010")
BASE_WEIGHTS: dict[str, float] = {
    "510300": 0.20,
    "510500": 0.20,
    "512890": 0.20,
    "511010": 0.40,
}
FEE_RATE = 0.0005
RTL_OFFSETS = (1, 5, 10, 15, 20)
PERIOD_BOUNDARIES = {
    "in_sample": ("2019-01-01", "2023-12-31"),
    "out_of_sample": ("2024-01-01", "2026-12-31"),
}

TargetWeightsFn = Callable[[pd.Timestamp], Mapping[str, float]]


def load_prices(path: Path = DEFAULT_PRICES) -> pd.DataFrame:
    """Load the finite, positive research close matrix ordered by date."""
    frame = pd.read_csv(path)
    required = {"date", *ASSETS}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"price CSV is missing columns: {sorted(missing)}")
    dates = pd.to_datetime(frame["date"], errors="raise")
    if dates.duplicated().any():
        raise ValueError("price CSV has duplicate dates")
    prices = frame.loc[:, list(ASSETS)].apply(pd.to_numeric, errors="raise")
    prices.index = pd.DatetimeIndex(dates)
    prices = prices.sort_index()
    if prices.isna().any().any() or (prices <= 0.0).any().any():
        raise ValueError("price matrix must be complete, finite, and positive")
    return prices


def _signal_history(
    returns: pd.Series,
    signal_date: pd.Timestamp,
) -> pd.Series:
    """Return only observations visible at the supplied signal date."""
    return returns.loc[returns.index <= signal_date].dropna()


def static_b2_target(_signal_date: pd.Timestamp) -> Mapping[str, float]:
    return BASE_WEIGHTS


def make_correlation_target(
    prices: pd.DataFrame,
) -> TargetWeightsFn:
    """Build a causal monthly target callback for the B1 regime overlay."""
    returns = prices.pct_change(fill_method=None)
    equity_returns = returns[["510300", "510500"]].mean(axis=1)
    bond_returns = returns["511010"]

    def target(signal_date: pd.Timestamp) -> Mapping[str, float]:
        history = returns.loc[returns.index <= signal_date]
        if history.empty:
            return adjust_weights_for_correlation_regime(
                BASE_WEIGHTS, "neutral"
            )
        regimes = classify_stock_bond_regime(
            equity_returns.loc[:signal_date],
            bond_returns.loc[:signal_date],
        )
        state = str(regimes.iloc[-1]) if not regimes.empty else "neutral"
        return adjust_weights_for_correlation_regime(BASE_WEIGHTS, state)

    return target


def make_vol_target_callback(
    prices: pd.DataFrame,
    *,
    target_vol: float = 0.10,
    window: int = 60,
    deadband: float = 0.05,
) -> TargetWeightsFn:
    """Build a causal monthly target callback for the B4 overlay."""
    asset_returns = prices.pct_change(fill_method=None)
    static_weights = pd.Series(BASE_WEIGHTS, dtype=float)
    static_returns = asset_returns.mul(static_weights, axis=1).sum(axis=1)

    def target(signal_date: pd.Timestamp) -> Mapping[str, float]:
        history = _signal_history(static_returns, signal_date)
        return apply_vol_target_overlay(
            BASE_WEIGHTS,
            history,
            target_vol=target_vol,
            window=window,
            deadband=deadband,
            max_leverage=1.0,
        )

    return target


def _fixed_offset_metrics(
    prices: pd.DataFrame,
    target_weights_fn: TargetWeightsFn,
) -> dict[str, float]:
    result = evaluate_rebalance_timing_luck(
        prices,
        target_weights_fn,
        offsets=(1,),
        fee_rate=FEE_RATE,
    )
    metrics = result["by_offset"]["1"]
    return {
        "cagr": float(metrics["cagr"]),
        "sharpe": float(metrics["sharpe"]),
        "max_dd": float(metrics["max_dd"]),
        "cvar_95": float(metrics["cvar_95"]),
        "annual_turnover": float(metrics["annual_turnover"]),
    }


def _metric_change(
    strategy: Mapping[str, float],
    baseline: Mapping[str, float],
) -> dict[str, float]:
    return {
        key: float(strategy[key] - baseline[key])
        for key in ("cagr", "sharpe", "max_dd", "cvar_95", "annual_turnover")
    }


def _period_frame(prices: pd.DataFrame, period: str) -> pd.DataFrame:
    start, end = PERIOD_BOUNDARIES[period]
    subset = prices.loc[start:end]
    if len(subset) < 2:
        raise ValueError(f"{period} contains fewer than two price dates")
    return subset


def _evaluate_period(
    prices: pd.DataFrame,
    period: str,
    correlation_target: TargetWeightsFn,
    vol_target: TargetWeightsFn,
) -> dict[str, Any]:
    period_prices = _period_frame(prices, period)
    strategy_targets: dict[str, TargetWeightsFn] = {
        "static_b2_60_40": static_b2_target,
        "correlation_regime_overlay": correlation_target,
        "vol_target_overlay": vol_target,
    }
    strategies = {
        name: _fixed_offset_metrics(period_prices, target)
        for name, target in strategy_targets.items()
    }
    baseline = strategies["static_b2_60_40"]
    changes = {
        name: _metric_change(metrics, baseline)
        for name, metrics in strategies.items()
        if name != "static_b2_60_40"
    }
    rtl = evaluate_rebalance_timing_luck(
        period_prices,
        static_b2_target,
        offsets=RTL_OFFSETS,
        fee_rate=FEE_RATE,
    )
    tranches = compare_tranched_rebalance(
        period_prices,
        static_b2_target,
        fee_rate=FEE_RATE,
        n_tranches=2,
        offsets=RTL_OFFSETS,
    )
    return {
        "period": {
            "start": period_prices.index[0].date().isoformat(),
            "end": period_prices.index[-1].date().isoformat(),
            "trading_days": len(period_prices),
        },
        "strategies": strategies,
        "changes_vs_static": changes,
        "rtl_static_b2": rtl,
        "two_tranche_cost_comparison": tranches,
    }


def run_comparison(prices: pd.DataFrame) -> dict[str, Any]:
    correlation_target = make_correlation_target(prices)
    vol_target = make_vol_target_callback(prices)
    return {
        "schema": "b2-research-overlays-comparison-v1",
        "research_only": True,
        "gate_unlock": False,
        "production_default_weights_modified": False,
        "price_basis": "exchange_close_hfq_research_only",
        "price_source": (
            "data/research/etf_broad_hfq_2019_2026/close.csv"
        ),
        "data_range": {
            "start": prices.index[0].date().isoformat(),
            "end": prices.index[-1].date().isoformat(),
        },
        "fee_rate_one_way": FEE_RATE,
        "base_weights": BASE_WEIGHTS,
        "rtl_offsets": list(RTL_OFFSETS),
        "periods": {
            period: _evaluate_period(
                prices, period, correlation_target, vol_target
            )
            for period in PERIOD_BOUNDARIES
        },
        "erp_corridor_status": (
            "not_evaluated: local ETF price cache has no earnings-yield, "
            "dividend-yield, or bond-yield panel; missing-data behavior is "
            "covered by unit tests"
        ),
    }


def render_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        "# B2 多资产研究叠加层离线对比",
        "",
        "- `research_only=true`，`gate_unlock=false`。",
        "- 不修改现有 Gate 状态，也不修改 B2 v1.1 生产默认权重。",
        f"- 数据：{report['price_source']}（后复权研究收益序列，不可作为实盘股数依据）。",
        f"- 区间：{report['data_range']['start']} 至 {report['data_range']['end']}；"
        "统一单边费率 0.05%。",
        "- 月度目标只传给回测执行日前一交易日，采用 T 决策、下一交易日执行。",
        "",
    ]
    for period_key, title in (
        ("in_sample", "样本内 2019–2023"),
        ("out_of_sample", "样本外 2024–2026"),
    ):
        detail = report["periods"][period_key]
        lines.extend(
            [
                f"## {title}",
                "",
                "| 策略 | CAGR | Sharpe | MaxDD | CVaR 95% | 年换手 |",
                "| --- | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        labels = {
            "static_b2_60_40": "静态 B2 60/40",
            "correlation_regime_overlay": "B1 股债相关性三态防御",
            "vol_target_overlay": "B4 波动率目标防御",
        }
        for name, metrics in detail["strategies"].items():
            lines.append(
                f"| {labels[name]} | {metrics['cagr']:.2%} | "
                f"{metrics['sharpe']:.3f} | {metrics['max_dd']:.2%} | "
                f"{metrics['cvar_95']:.2%} | "
                f"{metrics['annual_turnover']:.2%} |"
            )
        rtl = detail["rtl_static_b2"]
        lines.extend(
            [
                "",
                "### 静态 B2 的调仓时点运气（RTL）",
                "",
                f"月内偏移：{report['rtl_offsets']}；"
                f"`cagr_spread_bps={rtl['cagr_spread_bps']:.2f}`，"
                f"`sharpe_std={rtl['sharpe_std']:.4f}`，"
                f"`max_dd_worst={rtl['max_dd_worst']:.2%}`，"
                f"`avg_annual_turnover={rtl['avg_annual_turnover']:.2%}`。",
                "",
                "### 单日调仓 vs 2-tranche 分批",
                "",
                "| 单日 RTL bps | 分批 RTL bps | RTL 降幅 bps | 额外成本 bps | "
                "净收益 bps | 结论 |",
                "| ---: | ---: | ---: | ---: | ---: | --- |",
                f"| {detail['two_tranche_cost_comparison']['single_day']['cagr_spread_bps']:.2f} "
                f"| {detail['two_tranche_cost_comparison']['tranched']['cagr_spread_bps']:.2f} "
                f"| {detail['two_tranche_cost_comparison']['rtl_reduction_bps']:.2f} "
                f"| {detail['two_tranche_cost_comparison']['extra_cost_bps']:.2f} "
                f"| {detail['two_tranche_cost_comparison']['net_benefit_bps']:.2f} "
                f"| {detail['two_tranche_cost_comparison']['cost_aware_verdict']} |",
                "",
            ]
        )
    lines.extend(
        [
            "## 范围说明",
            "",
            str(report["erp_corridor_status"]),
            "",
        ]
    )
    return "\n".join(lines)


def write_report(
    report: Mapping[str, Any],
    output_dir: Path = DEFAULT_OUTPUT_DIR,
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "comparison_report.json"
    markdown_path = output_dir / "comparison_report.md"
    json_text = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    json_path.write_text(json_text, encoding="utf-8", newline="\n")
    markdown_path.write_text(
        render_markdown(report), encoding="utf-8", newline="\n"
    )
    return json_path, markdown_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prices", type=Path, default=DEFAULT_PRICES)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args(argv)

    report = run_comparison(load_prices(args.prices))
    json_path, markdown_path = write_report(report, args.output_dir)
    print(
        f"{json_path}; {markdown_path}; research_only=true; "
        "gate_unlock=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
