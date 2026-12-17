"""Run the research-only Phase-2 B2 overlay comparison suite.

The suite uses exchange-close HFQ prices as a research return series.  It does
not change production weights, unlock a Gate, or create executable orders.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from core.backtest.rtl_stress import (  # noqa: E402
    compare_tranched_rebalance,
    evaluate_rebalance_timing_luck,
)
from core.research.cvar_tail_allocation import (  # noqa: E402
    compute_min_cvar_weights,
)
from core.research.etf_crowding_guard import (  # noqa: E402
    apply_crowding_buy_guard,
    compute_etf_crowding_scores,
)
from core.research.fx_qdii_tilt import (  # noqa: E402
    compute_qdii_fx_multiplier_series,
)
from core.research.regime_risk_parity import (  # noqa: E402
    compute_regime_risk_parity_weights,
)
from core.research.risk_premium_allocation import (  # noqa: E402
    compute_erp_corridor_weights,
)
from core.research.stock_bond_regime import (  # noqa: E402
    adjust_weights_for_correlation_regime,
    classify_stock_bond_regime,
)
from core.research.vol_target_overlay import (  # noqa: E402
    apply_vol_target_overlay,
)

DEFAULT_PRICES = ROOT / "data/research/etf_broad_hfq_2019_2026/close.csv"
DEFAULT_REGIMES = ROOT / "data/regimes.csv"
DEFAULT_OUTPUT_DIR = ROOT / "results/b2_research_overlays"
ASSETS = ("510300", "510500", "512890", "511010")
EQUITY_ASSETS = ("510300", "510500", "512890")
BASE_WEIGHTS = {
    "510300": 0.20,
    "510500": 0.20,
    "512890": 0.20,
    "511010": 0.40,
}
STATIC_5050_WEIGHTS = {
    "510300": 1.0 / 6.0,
    "510500": 1.0 / 6.0,
    "512890": 1.0 / 6.0,
    "511010": 0.50,
}
FIXED_BOND_WEIGHT = 0.40
FEE_RATE = 0.0005
RTL_OFFSETS = (1, 5, 10, 15, 20)
PERIOD_BOUNDARIES = {
    "in_sample": ("2019-01-01", "2023-12-31"),
    "out_of_sample": ("2024-01-01", "2026-12-31"),
}
MIN_SHARPE_IMPROVEMENT = 0.05
MIN_CALMAR_IMPROVEMENT = 0.02
MIN_CVAR_IMPROVEMENT = 0.001
MAX_RTL_WORSENING_BPS = 1.0

MODULE_LABELS = {
    "stock_bond_regime": "B1 股债相关性三态防御",
    "risk_premium_allocation": "B2 ERP 风险溢价走廊",
    "rtl_cost_aware_tranched_rebalance": "B3 RTL 成本感知分批",
    "vol_target_overlay": "B4 波动率目标防御",
    "regime_risk_parity": "P2-1 条件风险平价 / 控风险 TAA",
    "etf_crowding_guard": "P2-2 ETF 拥挤度追高阀",
    "fx_qdii_tilt": "P2-3 跨境 QDII 汇率三因子",
    "cvar_tail_allocation": "P2-4 左尾 CVaR 最小化",
}

TargetWeightsFn = Callable[[pd.Timestamp], Mapping[str, float]]


def load_prices(path: Path = DEFAULT_PRICES) -> pd.DataFrame:
    frame = pd.read_csv(path)
    missing = {"date", *ASSETS} - set(frame.columns)
    if missing:
        raise ValueError(f"price CSV is missing columns: {sorted(missing)}")
    dates = pd.to_datetime(frame["date"], errors="raise").dt.normalize()
    if dates.duplicated().any():
        raise ValueError("price CSV has duplicate dates")
    prices = frame.loc[:, list(ASSETS)].apply(pd.to_numeric, errors="raise")
    prices.index = pd.DatetimeIndex(dates)
    prices = prices.sort_index()
    values = prices.to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values <= 0.0).any():
        raise ValueError("price matrix must be complete, finite, and positive")
    return prices


def _period_prices(prices: pd.DataFrame, period: str) -> pd.DataFrame:
    start, end = PERIOD_BOUNDARIES[period]
    subset = prices.loc[start:end]
    if len(subset) < 2:
        raise ValueError(f"{period} contains fewer than two price dates")
    return subset


def _static_target(_signal_date: pd.Timestamp) -> Mapping[str, float]:
    return BASE_WEIGHTS


def _static_5050_target(_signal_date: pd.Timestamp) -> Mapping[str, float]:
    return STATIC_5050_WEIGHTS


def _target_from_weights(
    weights: pd.DataFrame,
    *,
    fallback: Mapping[str, float],
) -> TargetWeightsFn:
    normalized = weights.copy()
    normalized.index = pd.to_datetime(normalized.index, errors="coerce").normalize()
    normalized = normalized.sort_index()

    def target(signal_date: pd.Timestamp) -> Mapping[str, float]:
        eligible = normalized.loc[normalized.index <= signal_date]
        if eligible.empty:
            return dict(fallback)
        return {
            str(code): float(value)
            for code, value in eligible.iloc[-1].items()
        }

    return target


def _correlation_target(prices: pd.DataFrame) -> TargetWeightsFn:
    asset_returns = prices.pct_change(fill_method=None)
    equity = asset_returns[["510300", "510500"]].mean(axis=1)
    regimes = classify_stock_bond_regime(equity, asset_returns["511010"])

    def target(signal_date: pd.Timestamp) -> Mapping[str, float]:
        eligible = regimes.loc[regimes.index <= signal_date].dropna()
        state = str(eligible.iloc[-1]) if not eligible.empty else "neutral"
        return adjust_weights_for_correlation_regime(BASE_WEIGHTS, state)

    return target


def _vol_target(prices: pd.DataFrame) -> TargetWeightsFn:
    asset_returns = prices.pct_change(fill_method=None)
    static_weights = pd.Series(BASE_WEIGHTS, dtype=float)
    static_returns = asset_returns.mul(static_weights, axis=1).sum(axis=1)

    def target(signal_date: pd.Timestamp) -> Mapping[str, float]:
        history = static_returns.loc[
            static_returns.index <= signal_date
        ].dropna()
        return apply_vol_target_overlay(
            BASE_WEIGHTS,
            history,
            target_vol=0.10,
            window=60,
            deadband=0.05,
            max_leverage=1.0,
        )

    return target


def _load_market_regimes(
    prices: pd.DataFrame,
    path: Path = DEFAULT_REGIMES,
) -> tuple[pd.Series, dict[str, Any]]:
    if not path.is_file():
        return (
            pd.Series("neutral", index=prices.index),
            {
                "status": "degraded_to_neutral",
                "source": str(path),
                "reason": "missing_local_regime_cache",
            },
        )
    frame = pd.read_csv(path)
    if {"date", "regime"} - set(frame.columns):
        raise ValueError("regime cache must contain date and regime columns")
    frame["date"] = pd.to_datetime(frame["date"], errors="raise").dt.normalize()
    regimes = (
        frame.drop_duplicates("date", keep="last")
        .set_index("date")["regime"]
        .astype(str)
        .str.lower()
        .replace({"unknown": "neutral"})
        .where(lambda values: values.isin(["bull", "neutral", "bear"]), "neutral")
        .reindex(prices.index)
        .ffill()
        .fillna("neutral")
    )
    return regimes, {
        "status": "loaded",
        "source": str(path),
        "rows": len(frame),
    }


def _month_signal_dates(prices: pd.DataFrame) -> list[pd.Timestamp]:
    periods = prices.index.to_period("M")
    starts: list[int] = []
    seen: set[pd.Period] = set()
    for position, period in enumerate(periods):
        if period not in seen:
            starts.append(position)
            seen.add(period)
    return [
        prices.index[start - 1]
        if start > 0
        else prices.index[0] - pd.Timedelta(days=1)
        for start in starts
    ]


def _drift_weights(
    weights: Mapping[str, float],
    asset_returns: pd.DataFrame,
    start: pd.Timestamp,
    end: pd.Timestamp,
) -> dict[str, float]:
    history = asset_returns.loc[
        (asset_returns.index > start) & (asset_returns.index <= end)
    ].fillna(0.0)
    growth = (1.0 + history).prod(axis=0)
    values = {
        code: float(weights.get(code, 0.0) * growth.get(code, 1.0))
        for code in ASSETS
    }
    total = sum(values.values())
    return {code: value / total for code, value in values.items()}


def _crowding_target(prices: pd.DataFrame) -> TargetWeightsFn:
    asset_returns = prices.pct_change(fill_method=None)
    scores = compute_etf_crowding_scores(prices)
    decisions: dict[pd.Timestamp, dict[str, float]] = {}
    previous_date: pd.Timestamp | None = None
    previous_weights = dict(BASE_WEIGHTS)
    for signal_date in _month_signal_dates(prices):
        if previous_date is not None:
            current = _drift_weights(
                previous_weights,
                asset_returns,
                previous_date,
                signal_date,
            )
        else:
            current = dict(BASE_WEIGHTS)
        eligible = scores.loc[scores.index <= signal_date]
        score_row = (
            eligible.iloc[-1].to_dict() if not eligible.empty else {}
        )
        previous_weights = apply_crowding_buy_guard(
            BASE_WEIGHTS,
            current,
            score_row,
            block_threshold=0.85,
        )
        decisions[signal_date] = dict(previous_weights)
        previous_date = signal_date

    def target(signal_date: pd.Timestamp) -> Mapping[str, float]:
        eligible = [
            date for date in decisions if date <= pd.Timestamp(signal_date)
        ]
        return decisions[max(eligible)] if eligible else BASE_WEIGHTS

    return target


def _cvar_decisions(prices: pd.DataFrame) -> pd.DataFrame:
    asset_returns = prices.pct_change(fill_method=None)
    decisions: dict[pd.Timestamp, dict[str, float]] = {}
    previous = dict(BASE_WEIGHTS)
    for signal_date in _month_signal_dates(prices):
        history = asset_returns.loc[asset_returns.index <= signal_date]
        if history.empty:
            weights = previous
        else:
            weights = compute_min_cvar_weights(
                history,
                alpha=0.95,
                bounds=(0.10, 0.50),
                prev_weights=previous,
                turnover_penalty=0.002,
                window=120,
            )
        previous = weights
        decisions[signal_date] = weights

    return pd.DataFrame.from_dict(decisions, orient="index").reindex(
        columns=list(ASSETS)
    )


def _fixed_bond40_cvar_decisions(prices: pd.DataFrame) -> pd.DataFrame:
    """Lock 511010 at 40% and allocate only the remaining equity budget."""
    asset_returns = prices.pct_change(fill_method=None)
    equity_returns = asset_returns.loc[:, list(EQUITY_ASSETS)]
    decisions: dict[pd.Timestamp, dict[str, float]] = {}
    previous_equity = {code: 1.0 / 3.0 for code in EQUITY_ASSETS}
    equity_budget = 1.0 - FIXED_BOND_WEIGHT
    relative_bounds = (
        0.10 / equity_budget,
        0.50 / equity_budget,
    )
    for signal_date in _month_signal_dates(prices):
        history = equity_returns.loc[
            equity_returns.index <= signal_date
        ]
        if history.empty:
            equity_weights = previous_equity
        else:
            equity_weights = compute_min_cvar_weights(
                history,
                alpha=0.95,
                bounds=relative_bounds,
                prev_weights=previous_equity,
                turnover_penalty=0.002,
                window=120,
            )
        previous_equity = equity_weights
        decisions[signal_date] = {
            **{
                code: equity_budget * float(equity_weights[str(code)])
                for code in EQUITY_ASSETS
            },
            "511010": FIXED_BOND_WEIGHT,
        }
    return pd.DataFrame.from_dict(decisions, orient="index").reindex(
        columns=list(ASSETS)
    )


def _cvar_target(prices: pd.DataFrame) -> TargetWeightsFn:
    return _target_from_weights(_cvar_decisions(prices), fallback=BASE_WEIGHTS)


def _cvar_weight_diagnostics(
    decisions: pd.DataFrame,
    prices: pd.DataFrame,
) -> dict[str, Any]:
    """Summarise the monthly decisions actually used inside a price period."""
    ordered = decisions.sort_index()
    used_dates: list[pd.Timestamp] = []
    for signal_date in _month_signal_dates(prices):
        eligible = ordered.index[ordered.index <= signal_date]
        if not eligible.empty:
            used_dates.append(pd.Timestamp(eligible[-1]))
    if not used_dates:
        return {
            "decision_count": 0,
            "average_weights": {code: None for code in ASSETS},
            "bond_cap_count": 0,
            "bond_cap_share": None,
        }
    sample = ordered.loc[used_dates]
    bond_at_cap = np.isclose(
        sample["511010"].to_numpy(dtype=float),
        0.50,
        atol=1e-6,
    )
    return {
        "decision_count": len(sample),
        "average_weights": {
            code: float(sample[code].mean())
            for code in ASSETS
        },
        "bond_cap_count": int(bond_at_cap.sum()),
        "bond_cap_share": float(bond_at_cap.mean()),
    }


def _read_cache(
    path: Path,
    *,
    aliases: Mapping[str, tuple[str, ...]],
    required: tuple[str, ...],
) -> pd.DataFrame:
    frame = pd.read_csv(path)
    columns = {str(column).strip().lower(): column for column in frame.columns}
    if "date" not in columns:
        raise ValueError(f"{path} is missing a date column")
    selected: dict[str, Any] = {"date": pd.to_datetime(frame[columns["date"]])}
    for canonical, candidates in aliases.items():
        source = next((columns[name] for name in candidates if name in columns), None)
        if source is None:
            continue
        values = frame[source]
        selected[canonical] = (
            values
            if canonical == "date"
            else pd.to_numeric(values, errors="coerce")
        )
    missing = set(required) - set(selected)
    if missing:
        raise ValueError(f"{path} is missing cache columns: {sorted(missing)}")
    return pd.DataFrame(selected).sort_values("date").set_index("date")


FX_ALIASES = {
    "fx": ("fx", "usdcny", "usd_cny", "dexchus"),
    "us_10y": ("us_10y", "us10y", "us10y_yield", "dgs10"),
    "cn_10y": ("cn_10y", "cn10y", "cn10y_yield"),
}
VALUE_ALIASES = {
    "equity_earnings_yield": (
        "equity_earnings_yield",
        "earnings_yield",
        "ey",
    ),
    "bond_yield": ("bond_yield", "cn_10y", "cn10y"),
    "dividend_yield": ("dividend_yield", "dy"),
}


def discover_cache(
    *,
    kind: str,
    explicit: Path | None,
) -> Path | None:
    if explicit is not None:
        return explicit if explicit.is_file() else None
    search_roots = [
        ROOT / "data/research",
        ROOT / "data/raw/market/macro",
    ]
    for search_root in search_roots:
        if not search_root.exists():
            continue
        for path in sorted(search_root.rglob("*.csv")):
            name = path.name.lower()
            if kind == "fx" and (
                ("fx" in name and "rate" in name)
                or ("usdcny" in name and "10y" in name)
            ):
                try:
                    _read_cache(path, aliases=FX_ALIASES, required=tuple(FX_ALIASES))
                except (OSError, ValueError, pd.errors.ParserError):
                    continue
                return path
            if kind == "valuation" and any(
                token in name for token in ("valuation", "earnings_yield", "erp")
            ):
                try:
                    _read_cache(
                        path,
                        aliases=VALUE_ALIASES,
                        required=("equity_earnings_yield", "bond_yield"),
                    )
                except (OSError, ValueError, pd.errors.ParserError):
                    continue
                return path
    return None


def _fx_summary(path: Path | None) -> dict[str, Any]:
    if path is None:
        return {
            "status": "skipped",
            "degraded": True,
            "reason": "missing_local_combined_fx_and_10y_rate_cache",
            "cache_path": None,
        }
    cache = _read_cache(path, aliases=FX_ALIASES, required=tuple(FX_ALIASES))
    series = compute_qdii_fx_multiplier_series(
        cache["fx"],
        cache["us_10y"],
        cache["cn_10y"],
    )
    valid = series.loc[~series["degraded"]]
    return {
        "status": "diagnostics_only_no_qdii_price",
        "degraded": True,
        "reason": "multiplier_computed_but_price_panel_has_no_qdii_asset",
        "cache_path": str(path),
        "rows": len(series),
        "non_degraded_rows": len(valid),
        "latest_multiplier": float(series["multiplier"].iloc[-1]),
    }


def _metrics_from_rtl(rtl: Mapping[str, Any]) -> dict[str, float]:
    return {
        "cagr": float(rtl["cagr_max"]),
        "sharpe": float(np.mean([
            float(value["sharpe"]) for value in rtl["by_offset"].values()
        ])),
        "max_dd": float(rtl["max_dd_worst"]),
        "cvar_95": float(np.mean([
            float(value["cvar_95"]) for value in rtl["by_offset"].values()
        ])),
        "annual_turnover": float(rtl["avg_annual_turnover"]),
    }


def _fixed_offset(
    prices: pd.DataFrame,
    target: TargetWeightsFn,
) -> tuple[dict[str, float], dict[str, Any]]:
    rtl = evaluate_rebalance_timing_luck(
        prices,
        target,
        offsets=RTL_OFFSETS,
        fee_rate=FEE_RATE,
    )
    metrics = rtl["by_offset"]["1"]
    return (
        {
            "cagr": float(metrics["cagr"]),
            "sharpe": float(metrics["sharpe"]),
            "max_dd": float(metrics["max_dd"]),
            "cvar_95": float(metrics["cvar_95"]),
            "annual_turnover": float(metrics["annual_turnover"]),
        },
        rtl,
    )


def _evaluate_tranched(
    prices: pd.DataFrame,
) -> tuple[dict[str, float], dict[str, Any]]:
    comparison = compare_tranched_rebalance(
        prices,
        _static_target,
        fee_rate=FEE_RATE,
        n_tranches=2,
        offsets=RTL_OFFSETS,
    )
    rtl = comparison["tranched"]
    metrics = rtl["by_offset"]["1"]
    return (
        {
            "cagr": float(metrics["cagr"]),
            "sharpe": float(metrics["sharpe"]),
            "max_dd": float(metrics["max_dd"]),
            "cvar_95": float(metrics["cvar_95"]),
            "annual_turnover": float(metrics["annual_turnover"]),
        },
        rtl,
    )


def _calmar(metrics: Mapping[str, float] | None) -> float | None:
    if metrics is None or metrics["max_dd"] >= 0.0:
        return None if metrics is None else 0.0
    return float(metrics["cagr"] / abs(metrics["max_dd"]))


def _metric_changes(
    metrics: Mapping[str, float] | None,
    baseline: Mapping[str, float],
) -> dict[str, float] | None:
    if metrics is None:
        return None
    return {
        key: float(metrics[key] - baseline[key])
        for key in ("cagr", "sharpe", "max_dd", "cvar_95", "annual_turnover")
    }


def _oos_metrics(
    metrics: Mapping[str, float] | None,
    rtl_spread: float | None,
) -> dict[str, float | None]:
    return {
        "OOS_CAGR": None if metrics is None else float(metrics["cagr"]),
        "OOS_Sharpe": None if metrics is None else float(metrics["sharpe"]),
        "OOS_MaxDD": None if metrics is None else float(metrics["max_dd"]),
        "OOS_CVaR_95": None if metrics is None else float(metrics["cvar_95"]),
        "Annual_Turnover": (
            None if metrics is None else float(metrics["annual_turnover"])
        ),
        "RTL_cagr_spread_bps": rtl_spread,
    }


def _auto_gate(
    *,
    oos: Mapping[str, float | None],
    baseline: Mapping[str, float],
    baseline_rtl: float,
    status: str,
    degraded: bool,
) -> dict[str, Any]:
    sharpe = oos["OOS_Sharpe"]
    max_dd = oos["OOS_MaxDD"]
    dollars = oos["OOS_CAGR"]
    cvar = oos["OOS_CVaR_95"]
    rtl_spread = oos["RTL_cagr_spread_bps"]
    calmar = (
        None
        if sharpe is None or max_dd is None or dollars is None or max_dd >= 0.0
        else dollars / abs(max_dd)
    )
    baseline_calmar = _calmar(baseline)
    reasons: list[str] = []
    if status != "evaluated" or sharpe is None or rtl_spread is None:
        reasons.append("not_evaluated_with_unified_return_engine")
        return {
            "label": "REJECTED",
            "reasons": reasons,
            "criteria_met": False,
        }

    sharpe_improvement = sharpe - baseline["sharpe"]
    calmar_improvement = (
        float(calmar - baseline_calmar)
        if calmar is not None and baseline_calmar is not None
        else 0.0
    )
    cvar_improvement = baseline["cvar_95"] - cvar
    performance_pass = (
        sharpe_improvement >= MIN_SHARPE_IMPROVEMENT
        or calmar_improvement >= MIN_CALMAR_IMPROVEMENT
        or cvar_improvement >= MIN_CVAR_IMPROVEMENT
    )
    rtl_worsening = rtl_spread - baseline_rtl
    rtl_pass = rtl_worsening <= MAX_RTL_WORSENING_BPS
    if not performance_pass:
        reasons.append("no_material_OOS_sharpe_calmar_or_cvar_improvement")
    if not rtl_pass:
        reasons.append("RTL_cagr_spread_worsened_beyond_tolerance")
    if degraded:
        reasons.append("degraded_or_partial_research_inputs")
    criteria_met = performance_pass and rtl_pass and not degraded
    return {
        "label": "KEEP_CANDIDATE" if criteria_met else "REJECTED",
        "reasons": reasons,
        "criteria_met": criteria_met,
        "improvements": {
            "sharpe": sharpe_improvement,
            "calmar": calmar_improvement,
            "cvar_95_loss_reduction": cvar_improvement,
            "rtl_spread_change_bps": rtl_worsening,
        },
    }


def _same_risk_control_gate(
    *,
    oos: Mapping[str, float | None],
    control: Mapping[str, float],
    status: str,
    degraded: bool,
) -> dict[str, Any]:
    """Require P2-4 to beat the zero-complexity 50/50 control materially."""
    sharpe = oos["OOS_Sharpe"]
    max_dd = oos["OOS_MaxDD"]
    dollars = oos["OOS_CAGR"]
    cvar = oos["OOS_CVaR_95"]
    if status != "evaluated" or degraded or sharpe is None or max_dd is None:
        return {
            "label": "FAIL",
            "reasons": ["not_evaluated_or_degraded"],
            "criteria_met": False,
        }
    calmar = None if max_dd >= 0.0 else dollars / abs(max_dd)
    control_calmar = _calmar(control)
    sharpe_improvement = sharpe - control["sharpe"]
    calmar_improvement = (
        float(calmar - control_calmar)
        if calmar is not None and control_calmar is not None
        else 0.0
    )
    cvar_improvement = control["cvar_95"] - cvar
    criteria_met = (
        sharpe_improvement >= MIN_SHARPE_IMPROVEMENT
        or calmar_improvement >= MIN_CALMAR_IMPROVEMENT
        or cvar_improvement >= MIN_CVAR_IMPROVEMENT
    )
    return {
        "label": "PASS" if criteria_met else "FAIL",
        "reasons": (
            []
            if criteria_met
            else ["no_material_improvement_over_static_50_50"]
        ),
        "criteria_met": criteria_met,
        "control": "static_50_50",
        "improvements": {
            "sharpe": sharpe_improvement,
            "calmar": calmar_improvement,
            "cvar_95_loss_reduction": cvar_improvement,
        },
    }


def run_suite(
    prices: pd.DataFrame,
    *,
    regime_path: Path = DEFAULT_REGIMES,
    fx_cache: Path | None = None,
    valuation_cache: Path | None = None,
) -> dict[str, Any]:
    if prices.empty or prices.index.has_duplicates:
        raise ValueError("prices must have unique, non-empty dates")

    returns = prices.pct_change(fill_method=None)
    regime_labels, regime_status = _load_market_regimes(prices, regime_path)
    cvar_decisions = _cvar_decisions(prices)
    fixed_bond40_cvar_decisions = _fixed_bond40_cvar_decisions(prices)
    regime_weights = compute_regime_risk_parity_weights(
        returns,
        regime_labels,
        min_weight=0.05,
        max_weight=0.50,
        deadband=0.03,
    )

    if valuation_cache is not None:
        valuation = _read_cache(
            valuation_cache,
            aliases=VALUE_ALIASES,
            required=("equity_earnings_yield", "bond_yield"),
        )
        erp_weights = compute_erp_corridor_weights(
            valuation["equity_earnings_yield"],
            valuation["bond_yield"],
            valuation["dividend_yield"]
            if "dividend_yield" in valuation
            else None,
        )
        erp_target = _target_from_weights(erp_weights, fallback=BASE_WEIGHTS)
        erp_status = {
            "status": "evaluated",
            "degraded": False,
            "source": str(valuation_cache),
        }
    else:
        erp_target = _static_target
        erp_status = {
            "status": "evaluated_static_fallback",
            "degraded": True,
            "source": None,
            "reason": "missing_local_valuation_cache",
        }

    targets: dict[str, TargetWeightsFn | None] = {
        "stock_bond_regime": _correlation_target(prices),
        "risk_premium_allocation": erp_target,
        "rtl_cost_aware_tranched_rebalance": None,
        "vol_target_overlay": _vol_target(prices),
        "regime_risk_parity": _target_from_weights(
            regime_weights,
            fallback={code: 0.25 for code in ASSETS},
        ),
        "etf_crowding_guard": _crowding_target(prices),
        "fx_qdii_tilt": None,
        "cvar_tail_allocation": _target_from_weights(
            cvar_decisions,
            fallback=BASE_WEIGHTS,
        ),
    }
    statuses: dict[str, dict[str, Any]] = {
        name: {"status": "evaluated", "degraded": False, "reasons": []}
        for name in targets
    }
    statuses["risk_premium_allocation"] = {
        **erp_status,
        "reasons": [erp_status["reason"]] if erp_status["degraded"] else [],
    }
    statuses["etf_crowding_guard"] = {
        "status": "evaluated_partial_inputs",
        "degraded": True,
        "reasons": [
            "amount_turnover_and_premium_inputs_unavailable_price_only_score"
        ],
    }
    statuses["fx_qdii_tilt"] = _fx_summary(
        discover_cache(kind="fx", explicit=fx_cache)
    )

    period_results: dict[str, Any] = {}
    for period in PERIOD_BOUNDARIES:
        scoped = _period_prices(prices, period)
        baseline_metrics, baseline_rtl = _fixed_offset(scoped, _static_target)
        modules: dict[str, Any] = {}
        for name, target in targets.items():
            status = statuses[name]
            if name == "fx_qdii_tilt":
                metrics = None
                rtl_spread = None
                rtl_detail = None
            elif name == "rtl_cost_aware_tranched_rebalance":
                metrics, rtl = _evaluate_tranched(scoped)
                rtl_spread = float(rtl["cagr_spread_bps"])
                rtl_detail = rtl
            else:
                assert target is not None
                metrics, rtl = _fixed_offset(scoped, target)
                rtl_spread = float(rtl["cagr_spread_bps"])
                rtl_detail = rtl
            modules[name] = {
                "label": MODULE_LABELS[name],
                "status": status["status"],
                "degraded": bool(status["degraded"]),
                "status_reasons": list(status.get("reasons", [])),
                "metrics": metrics,
                "changes_vs_static": _metric_changes(metrics, baseline_metrics),
                "rtl_cagr_spread_bps": rtl_spread,
                "rtl": rtl_detail,
                "unified_oos_metrics": (
                    _oos_metrics(metrics, rtl_spread)
                    if period == "out_of_sample"
                    else None
                ),
            }
        modules["cvar_tail_allocation"]["weight_diagnostics"] = (
            _cvar_weight_diagnostics(cvar_decisions, scoped)
        )
        controls: dict[str, Any] = {}
        control_targets: dict[str, TargetWeightsFn] = {
            "static_50_50": _static_5050_target,
            "fixed_bond40_cvar": _target_from_weights(
                fixed_bond40_cvar_decisions,
                fallback=BASE_WEIGHTS,
            ),
        }
        for control_name, control_target in control_targets.items():
            control_metrics, control_rtl = _fixed_offset(
                scoped,
                control_target,
            )
            controls[control_name] = {
                "metrics": control_metrics,
                "rtl_cagr_spread_bps": float(control_rtl["cagr_spread_bps"]),
                "changes_vs_static_b2": _metric_changes(
                    control_metrics,
                    baseline_metrics,
                ),
                "comparison_to_cvar_tail_allocation": _metric_changes(
                    modules["cvar_tail_allocation"]["metrics"],
                    control_metrics,
                ),
                "unified_oos_metrics": (
                    _oos_metrics(
                        control_metrics,
                        float(control_rtl["cagr_spread_bps"]),
                    )
                    if period == "out_of_sample"
                    else None
                ),
            }
        period_results[period] = {
            "range": {
                "start": scoped.index[0].date().isoformat(),
                "end": scoped.index[-1].date().isoformat(),
                "trading_days": len(scoped),
            },
            "static_b2_60_40": {
                "metrics": baseline_metrics,
                "rtl_cagr_spread_bps": float(baseline_rtl["cagr_spread_bps"]),
            },
            "modules": modules,
            "same_risk_controls": controls,
        }

    oos = period_results["out_of_sample"]
    baseline_oos = oos["static_b2_60_40"]["metrics"]
    baseline_rtl = oos["static_b2_60_40"]["rtl_cagr_spread_bps"]
    for name, module in oos["modules"].items():
        module["auto_gate"] = _auto_gate(
            oos=module["unified_oos_metrics"],
            baseline=baseline_oos,
            baseline_rtl=baseline_rtl,
            status=module["status"] if not module["degraded"] else "degraded",
            degraded=module["degraded"],
        )
        if module["status"].startswith("evaluated") and module["degraded"]:
            module["auto_gate"]["label"] = "REJECTED"
            if (
                "degraded_or_partial_research_inputs"
                not in module["auto_gate"]["reasons"]
            ):
                module["auto_gate"]["reasons"].append(
                    "degraded_or_partial_research_inputs"
                )
    cvar_module = oos["modules"]["cvar_tail_allocation"]
    same_risk_gate = _same_risk_control_gate(
        oos=cvar_module["unified_oos_metrics"],
        control=oos["same_risk_controls"]["static_50_50"]["metrics"],
        status=cvar_module["status"],
        degraded=cvar_module["degraded"],
    )
    cvar_module["same_risk_control_gate"] = same_risk_gate
    if not same_risk_gate["criteria_met"]:
        cvar_module["auto_gate"]["label"] = "REJECTED"
        cvar_module["auto_gate"]["criteria_met"] = False
        for reason in same_risk_gate["reasons"]:
            if reason not in cvar_module["auto_gate"]["reasons"]:
                cvar_module["auto_gate"]["reasons"].append(reason)
    for module in period_results["in_sample"]["modules"].values():
        module["auto_gate"] = None

    return {
        "schema": "b2-research-overlay-suite-v2",
        "research_only": True,
        "gate_unlock": False,
        "production_default_weights_modified": False,
        "price_basis": "exchange_close_hfq_research_only",
        "price_source": str(DEFAULT_PRICES.relative_to(ROOT)),
        "data_range": {
            "start": prices.index[0].date().isoformat(),
            "end": prices.index[-1].date().isoformat(),
        },
        "fee_rate_one_way": FEE_RATE,
        "base_weights": BASE_WEIGHTS,
        "rtl_offsets": list(RTL_OFFSETS),
        "gate_thresholds": {
            "minimum_sharpe_improvement": MIN_SHARPE_IMPROVEMENT,
            "minimum_calmar_improvement": MIN_CALMAR_IMPROVEMENT,
            "minimum_cvar95_loss_reduction": MIN_CVAR_IMPROVEMENT,
            "maximum_rtl_spread_worsening_bps": MAX_RTL_WORSENING_BPS,
            "nature": "predetermined economic-materiality gate, not p-value",
        },
        "market_regime_input": regime_status,
        "valuation_input": erp_status,
        "fx_input": statuses["fx_qdii_tilt"],
        "periods": period_results,
    }


def _format_metric(value: float | None, *, percent: bool = False) -> str:
    if value is None:
        return "N/A"
    return f"{value:.2%}" if percent else f"{value:.3f}"


def render_markdown(report: Mapping[str, Any]) -> str:
    oos = report["periods"]["out_of_sample"]
    baseline = oos["static_b2_60_40"]["metrics"]
    baseline_spread = oos["static_b2_60_40"]["rtl_cagr_spread_bps"]
    lines = [
        "# B2 Phase-2 研究叠加层统一对比",
        "",
        "- `research_only=true`，`gate_unlock=false`。",
        "- 不修改现有 Gate、B2 v1.1 默认权重或生产权限。",
        "- 价格：后复权交易所收盘价，仅为研究收益序列，不能作为真实股数依据。",
        f"- 样本外：{oos['range']['start']} 至 {oos['range']['end']}，"
        f"单边费率 {report['fee_rate_one_way']:.2%}。",
        "- T 日冻结目标，下一交易日执行；RTL 使用月内第 1/5/10/15/20 个交易日。",
        "",
        "## 样本外统一对比",
        "",
        "| 模块 | OOS CAGR | OOS Sharpe | OOS MaxDD | OOS CVaR 95% | "
        "年换手 | RTL 离散度 bps | 自动结论 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        f"| 静态 B2 60/40 | {_format_metric(baseline['cagr'], percent=True)} "
        f"| {_format_metric(baseline['sharpe'])} "
        f"| {_format_metric(baseline['max_dd'], percent=True)} "
        f"| {_format_metric(baseline['cvar_95'], percent=True)} "
        f"| {_format_metric(baseline['annual_turnover'], percent=True)} "
        f"| {_format_metric(baseline_spread)} | 基线 |",
    ]
    for name, module in oos["modules"].items():
        unified = module["unified_oos_metrics"]
        gate = module["auto_gate"]
        reasons = "; ".join(gate["reasons"]) if gate["reasons"] else "通过"
        lines.append(
            f"| {module['label']} (`{name}`) "
            f"| {_format_metric(unified['OOS_CAGR'], percent=True)} "
            f"| {_format_metric(unified['OOS_Sharpe'])} "
            f"| {_format_metric(unified['OOS_MaxDD'], percent=True)} "
            f"| {_format_metric(unified['OOS_CVaR_95'], percent=True)} "
            f"| {_format_metric(unified['Annual_Turnover'], percent=True)} "
            f"| {_format_metric(unified['RTL_cagr_spread_bps'])} "
            f"| {gate['label']}：{reasons} |"
        )
    cvar_module = oos["modules"]["cvar_tail_allocation"]
    cvar_diagnostics = cvar_module["weight_diagnostics"]
    same_risk_gate = cvar_module["same_risk_control_gate"]
    average_weights = "，".join(
        f"{code} {_format_metric(value, percent=True)}"
        for code, value in cvar_diagnostics["average_weights"].items()
    )
    lines.extend(
        [
            "",
            "## P2-4 同风险对照组证伪",
            "",
            f"- 样本外月度决策数：{cvar_diagnostics['decision_count']}。",
            f"- P2-4 平均目标权重：{average_weights}。",
            "- `511010` 触及 50% 上限："
            f"{cvar_diagnostics['bond_cap_count']}/"
            f"{cvar_diagnostics['decision_count']}，占 "
            f"{_format_metric(cvar_diagnostics['bond_cap_share'], percent=True)}。",
            "",
            "| 同风险对照组 | OOS CAGR | OOS Sharpe | OOS MaxDD | OOS CVaR 95% | "
            "年换手 | RTL 离散度 bps |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    control_labels = {
        "static_50_50": "静态 50/50（三只权益各 1/6）",
        "fixed_bond40_cvar": "锁定国债 40%，仅三只权益做 CVaR",
    }
    for control_name, control in oos["same_risk_controls"].items():
        control_unified = control["unified_oos_metrics"]
        lines.append(
            f"| {control_labels[control_name]} (`{control_name}`) "
            f"| {_format_metric(control_unified['OOS_CAGR'], percent=True)} "
            f"| {_format_metric(control_unified['OOS_Sharpe'])} "
            f"| {_format_metric(control_unified['OOS_MaxDD'], percent=True)} "
            f"| {_format_metric(control_unified['OOS_CVaR_95'], percent=True)} "
            f"| {_format_metric(control_unified['Annual_Turnover'], percent=True)} "
            f"| {_format_metric(control_unified['RTL_cagr_spread_bps'])} |"
        )
    improvements = same_risk_gate.get("improvements", {})
    if same_risk_gate["criteria_met"]:
        conclusion = (
            "PASS：相对静态 50/50 达到预设经济显著性门槛"
            f"（Sharpe Δ {improvements['sharpe']:.3f}，"
            f"Calmar Δ {improvements['calmar']:.3f}，"
            "CVaR 95% 损失改善 "
            f"{improvements['cvar_95_loss_reduction']:.2%}）。"
        )
    else:
        conclusion = (
            "FAIL：相对静态 50/50 未达到预设经济显著性门槛，"
            "P2-4 自动淘汰为 `REJECTED`。"
        )
    fixed_control_difference = oos["same_risk_controls"][
        "fixed_bond40_cvar"
    ]["comparison_to_cvar_tail_allocation"]
    lines.extend(
        [
            "",
            f"- 同风险证伪结论：{conclusion}",
            "- 锁定国债 40% 的对照只用于判断 P2-4 的增量是否来自"
            "权益内部的 CVaR 优化，而不是把更多仓位推给国债上限。",
            "- P2-4 减锁定国债 40% 对照：CAGR "
            f"{_format_metric(fixed_control_difference['cagr'], percent=True)}、"
            "Sharpe "
            f"{fixed_control_difference['sharpe']:+.3f}、MaxDD "
            f"{_format_metric(fixed_control_difference['max_dd'], percent=True)}、"
            "CVaR 95% "
            f"{_format_metric(fixed_control_difference['cvar_95'], percent=True)}；"
            "只有前者同时明显优于静态 50/50，不能把这一结果单独表述为"
            "相对固定 40% 国债的纯线性规划 Alpha。",
        ]
    )
    thresholds = report["gate_thresholds"]
    fx_input = report["fx_input"]
    lines.extend(
        [
            "",
            "## 自动淘汰口径",
            "",
            f"- Sharpe 改善至少 {thresholds['minimum_sharpe_improvement']:.3f}，"
            f"或 Calmar 改善至少 {thresholds['minimum_calmar_improvement']:.3f}，"
            "或 CVaR 95% 左尾损失下降至少 "
            f"{thresholds['minimum_cvar95_loss_reduction']:.2%}；且 RTL "
            "离散度恶化不超过 "
            f"{thresholds['maximum_rtl_spread_worsening_bps']:.1f} bps。",
            "- 这是预先设定的经济显著性门槛，不是统计 p 值检验。",
            "- 缺失/部分输入导致的降级项不得标为 `KEEP_CANDIDATE`。",
            "- P2-4 还必须相对静态 50/50 同风险对照达到上述 Sharpe、"
            "Calmar 或 CVaR 经济显著性门槛，否则自动淘汰。",
            "",
            "## 数据缺口与边界",
            "",
            f"- 市场状态：`{report['market_regime_input']['status']}`。",
            f"- 估值数据：`{report['valuation_input']['status']}`；"
            f"原因：`{report['valuation_input'].get('reason', 'available')}`。",
            f"- 汇率/利差数据：`{fx_input['status']}`；"
            f"原因：`{fx_input['reason']}`。",
            "- ERP、汇率利差或 QDII 价格不可得时，不把同权重回退或未执行模块"
            "解释为有效收益证据。",
            "- HFQ 价格、固定当前产品池和理想化收盘成交仍是研究限制；"
            "本报告不构成生产准入或实盘指令。",
            "",
        ]
    )
    return "\n".join(lines)


def _atomic_write(path: Path, text: str) -> None:
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n")
    os.replace(temporary, path)


def write_report(
    report: Mapping[str, Any],
    output_dir: Path = DEFAULT_OUTPUT_DIR,
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "suite_v2_report.json"
    markdown_path = output_dir / "suite_v2_report.md"
    _atomic_write(
        json_path,
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
    )
    _atomic_write(markdown_path, render_markdown(report))
    return json_path, markdown_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prices", type=Path, default=DEFAULT_PRICES)
    parser.add_argument("--regimes", type=Path, default=DEFAULT_REGIMES)
    parser.add_argument("--fx-cache", type=Path)
    parser.add_argument("--valuation-cache", type=Path)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args(argv)

    report = run_suite(
        load_prices(args.prices),
        regime_path=args.regimes,
        fx_cache=discover_cache(kind="fx", explicit=args.fx_cache),
        valuation_cache=discover_cache(
            kind="valuation",
            explicit=args.valuation_cache,
        ),
    )
    json_path, markdown_path = write_report(report, args.output_dir)
    print(
        f"{json_path}; {markdown_path}; research_only=true; gate_unlock=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
