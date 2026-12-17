"""Compare the current B2 allocation with gold and CVaR research upgrades.

This is a research-only exchange-close HFQ experiment.  It does not modify
production weights, financial Gates, or executable order plans.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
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

RESEARCH_ONLY = True
GATE_UNLOCK = False

DEFAULT_BASE_PRICES = (
    ROOT / "data/research/etf_broad_hfq_2019_2026/close.csv"
)
DEFAULT_EXTRA_CACHE = (
    ROOT / "data/research/etf_broad_hfq_2019_2026/extra_assets_hfq.csv"
)
DEFAULT_OUTPUT_DIR = ROOT / "results/b2_research_overlays"

BASE_ASSETS = ("510300", "510500", "512890", "511010")
EQUITY_ASSETS = ("510300", "510500", "512890")
GOLD_ASSET = "518880"
GLOBAL_ASSET = "513500"
EXTRA_ASSETS = (GOLD_ASSET, GLOBAL_ASSET)

STATIC_B2_WEIGHTS = {
    "510300": 0.20,
    "510500": 0.20,
    "512890": 0.20,
    "511010": 0.40,
}
UPGRADE_A1_WEIGHTS = {
    "510300": 0.20,
    "510500": 0.10,
    "512890": 0.30,
    "511010": 0.30,
    "518880": 0.10,
}
UPGRADE_B_WEIGHTS = {
    "510300": 0.15,
    "510500": 0.10,
    "512890": 0.20,
    "513500": 0.15,
    "511010": 0.30,
    "518880": 0.10,
}

DYNAMIC_EQUITY_BOUNDS = (0.10, 0.35)
DYNAMIC_FIXED_WEIGHTS = {
    "fixed_bond40_cvar": {"511010": 0.40},
    "upgrade_a2_gold_eq_cvar": {"511010": 0.30, "518880": 0.10},
}

FEE_RATE = 0.0005
RTL_OFFSETS = (1, 5, 10, 15, 20)
PERIOD_BOUNDARIES = {
    "in_sample": ("2019-01-01", "2023-12-31"),
    "out_of_sample": ("2024-01-01", "2026-12-31"),
}

STRATEGY_LABELS = {
    "static_b2_60_40": "静态 B2 60/40",
    "fixed_bond40_cvar": "锁定国债 40% + 权益内 CVaR",
    "upgrade_a1_gold_static": "升级 A1：五标的静态",
    "upgrade_a2_gold_eq_cvar": "升级 A2：五标的 + 权益内 CVaR",
    "upgrade_b_global_static": "升级 B：六标的静态",
}

TargetWeightsFn = Callable[[pd.Timestamp], Mapping[str, float]]
ExtraFetcher = Callable[[str, str, str], pd.DataFrame]


def _validate_positive_price_frame(
    prices: pd.DataFrame,
    *,
    label: str,
    expected_assets: Sequence[str],
) -> pd.DataFrame:
    missing = set(expected_assets) - set(prices.columns)
    if missing:
        raise ValueError(f"{label} is missing columns: {sorted(missing)}")
    frame = prices.loc[:, list(expected_assets)].copy()
    frame.index = pd.to_datetime(frame.index, errors="raise").normalize()
    if frame.index.has_duplicates:
        raise ValueError(f"{label} has duplicate dates")
    frame = frame.sort_index().apply(pd.to_numeric, errors="coerce")
    values = frame.to_numpy(dtype=float)
    if frame.empty or not np.isfinite(values).all() or (values <= 0.0).any():
        raise ValueError(f"{label} must contain finite positive prices")
    return frame


def load_base_prices(path: Path = DEFAULT_BASE_PRICES) -> pd.DataFrame:
    raw = pd.read_csv(path)
    if "date" not in raw.columns:
        raise ValueError("base price CSV must contain a date column")
    dates = pd.to_datetime(raw["date"], errors="raise")
    raw.index = pd.DatetimeIndex(dates)
    return _validate_positive_price_frame(
        raw,
        label="base prices",
        expected_assets=BASE_ASSETS,
    )


def _normalize_extra_asset_frame(raw: pd.DataFrame, code: str) -> pd.Series:
    if not isinstance(raw, pd.DataFrame) or raw.empty:
        raise ValueError(f"{code}: provider returned an empty table")
    date_column = next(
        (column for column in ("date", "日期") if column in raw.columns),
        None,
    )
    close_column = next(
        (column for column in ("close", "收盘", "收盘价") if column in raw.columns),
        None,
    )
    if date_column is None or close_column is None:
        raise ValueError(f"{code}: provider lacks a date/close pair")
    dates = pd.to_datetime(raw[date_column], errors="coerce").dt.normalize()
    closes = pd.to_numeric(raw[close_column], errors="coerce")
    if dates.isna().any() or closes.isna().any():
        raise ValueError(f"{code}: provider returned invalid dates or closes")
    result = pd.Series(
        closes.to_numpy(dtype=float),
        index=pd.DatetimeIndex(dates),
        name=code,
    )
    if result.index.has_duplicates:
        raise ValueError(f"{code}: provider returned duplicate dates")
    result = result.sort_index()
    if not np.isfinite(result.to_numpy()).all() or (result <= 0.0).any():
        raise ValueError(f"{code}: closes must be finite and positive")
    return result


def _default_extra_fetcher(code: str, start: str, end: str) -> pd.DataFrame:
    from scripts.fetch_etf_hfq_data import fetch_akshare

    return fetch_akshare(
        code,
        start=start,
        end=end,
        require_requested_start=False,
    )


def _atomic_csv_write(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        frame.to_csv(temporary, index_label="date", lineterminator="\n")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def load_extra_cache(
    path: Path,
    *,
    require_gold: bool = True,
) -> pd.DataFrame:
    raw = pd.read_csv(path, index_col=0)
    available = tuple(
        code for code in EXTRA_ASSETS if code in raw.columns
    )
    if require_gold and GOLD_ASSET not in available:
        raise ValueError(f"extra asset cache lacks {GOLD_ASSET}")
    frame = raw.loc[:, list(available)].apply(pd.to_numeric, errors="coerce")
    frame.index = pd.to_datetime(frame.index, errors="raise").normalize()
    if frame.index.has_duplicates:
        raise ValueError("extra asset cache has duplicate dates")
    # Missing ETF observations remain missing.  They are never forward-filled.
    for code in available:
        values = frame[code].dropna()
        if values.empty or not np.isfinite(values).all() or (values <= 0.0).any():
            raise ValueError(f"{code}: cached values must be finite and positive")
    return frame.sort_index()


def prepare_extra_asset_cache(
    *,
    cache_path: Path = DEFAULT_EXTRA_CACHE,
    base_prices: pd.DataFrame,
    refresh: bool = False,
    fetcher: ExtraFetcher | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Load cached extra assets or fetch HFQ closes through the repo adapter.

    A failed optional ``513500`` fetch is reported and omitted.  Gold is
    required because every upgrade candidate in this experiment contains it.
    """
    if cache_path.exists() and not refresh:
        extra = load_extra_cache(cache_path, require_gold=True)
        available = [code for code in EXTRA_ASSETS if code in extra.columns]
        return extra, {
            "status": "reused_local_cache",
            "source": str(cache_path.relative_to(ROOT))
            if cache_path.is_relative_to(ROOT)
            else str(cache_path),
            "available_codes": available,
            "provider_by_code": {
                code: "cached_research_hfq_csv" for code in available
            },
            "failed_codes": [],
            "errors": {},
            "missing_observations_by_code": {
                code: int(extra[code].isna().sum()) for code in available
            },
        }

    fetch = fetcher or _default_extra_fetcher
    start = "2019-01-01"
    end = base_prices.index[-1].date().isoformat()
    series: list[pd.Series] = []
    providers: dict[str, str] = {}
    errors: dict[str, str] = {}
    for code in EXTRA_ASSETS:
        try:
            raw = fetch(code, start, end)
            normalized = _normalize_extra_asset_frame(raw, code)
            if normalized.index[-1] > pd.Timestamp(end):
                normalized = normalized.loc[:end]
            if normalized.empty or normalized.index[-1] != pd.Timestamp(end):
                raise ValueError(
                    f"{code}: fetched history does not reach {end}"
                )
            providers[code] = str(
                raw.attrs.get("provider", "injected_hfq_fetcher")
            )
            series.append(normalized)
        except Exception as exc:  # noqa: BLE001
            errors[code] = f"{type(exc).__name__}: {exc}"

    if GOLD_ASSET not in providers:
        raise RuntimeError(
            f"{GOLD_ASSET}: mandatory gold fetch failed: "
            f"{errors.get(GOLD_ASSET, 'unknown error')}"
        )

    extra = pd.concat(series, axis=1, join="outer").sort_index()
    extra.index.name = "date"
    _atomic_csv_write(extra, cache_path)
    available = [code for code in EXTRA_ASSETS if code in extra.columns]
    return extra, {
        "status": "fetched" if not errors else "fetched_with_optional_skip",
        "source": "scripts.fetch_etf_hfq_data.fetch_akshare",
        "cache": str(cache_path.relative_to(ROOT))
        if cache_path.is_relative_to(ROOT)
        else str(cache_path),
        "available_codes": available,
        "provider_by_code": providers,
        "failed_codes": [code for code in errors],
        "errors": errors,
        "missing_observations_by_code": {
            code: int(extra[code].isna().sum()) for code in available
        },
    }


def align_market_prices(
    base_prices: pd.DataFrame,
    extra_assets: pd.DataFrame,
) -> pd.DataFrame:
    """Strictly inner-join each extra ETF on the base trading calendar."""
    aligned = base_prices.copy()
    for code in EXTRA_ASSETS:
        if code not in extra_assets.columns:
            continue
        aligned = aligned.join(
            extra_assets[code].rename(code),
            how="inner",
        )
    aligned = aligned.sort_index().dropna(how="any")
    expected = [code for code in (*BASE_ASSETS, *EXTRA_ASSETS) if code in aligned]
    if aligned.empty or not aligned.index.is_unique:
        raise ValueError("aligned price matrix is empty or has duplicate dates")
    return _validate_positive_price_frame(
        aligned,
        label="aligned price matrix",
        expected_assets=expected,
    )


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


def _static_target(weights: Mapping[str, float]) -> TargetWeightsFn:
    frozen = {str(code): float(value) for code, value in weights.items()}

    def target(_signal_date: pd.Timestamp) -> Mapping[str, float]:
        return frozen

    return target


def compute_dynamic_decisions(
    prices: pd.DataFrame,
    *,
    fixed_weights: Mapping[str, float],
    bounds: tuple[float, float] = DYNAMIC_EQUITY_BOUNDS,
    alpha: float = 0.95,
    window: int = 120,
    turnover_penalty: float = 0.002,
) -> pd.DataFrame:
    """Build monthly causal equity-CVaR decisions with fixed defensive legs."""
    if any(code not in prices.columns for code in EQUITY_ASSETS):
        raise ValueError("dynamic allocation requires all three equity ETFs")
    if any(code not in prices.columns for code in fixed_weights):
        raise ValueError("price panel is missing a fixed-weight asset")
    fixed_sum = float(sum(fixed_weights.values()))
    if fixed_sum <= 0.0 or fixed_sum >= 1.0:
        raise ValueError("fixed defensive weight must be between zero and one")
    lower, upper = map(float, bounds)
    equity_budget = 1.0 - fixed_sum
    relative_bounds = (lower / equity_budget, upper / equity_budget)
    if (
        not 0.0 <= lower <= upper <= equity_budget
        or len(EQUITY_ASSETS) * relative_bounds[0] > 1.0 + 1e-12
        or len(EQUITY_ASSETS) * relative_bounds[1] < 1.0 - 1e-12
    ):
        raise ValueError("equity bounds are infeasible for the defensive budget")

    returns = prices.loc[:, list(EQUITY_ASSETS)].pct_change(fill_method=None)
    previous = {code: 1.0 / len(EQUITY_ASSETS) for code in EQUITY_ASSETS}
    decisions: dict[pd.Timestamp, dict[str, float]] = {}
    for signal_date in _month_signal_dates(prices):
        history = returns.loc[returns.index <= signal_date]
        if history.empty:
            equity_weights = dict(previous)
        else:
            optimized = compute_min_cvar_weights(
                history,
                alpha=alpha,
                bounds=relative_bounds,
                prev_weights=previous,
                turnover_penalty=turnover_penalty,
                window=window,
            )
            if not optimized:
                equity_weights = dict(previous)
            else:
                equity_weights = optimized
        previous = {
            code: float(equity_weights.get(code, previous[code]))
            for code in EQUITY_ASSETS
        }
        row = {
            code: equity_budget * previous[code] for code in EQUITY_ASSETS
        }
        row.update(
            {str(code): float(value) for code, value in fixed_weights.items()}
        )
        decisions[signal_date] = row
    ordered_columns = [*EQUITY_ASSETS, *fixed_weights]
    return pd.DataFrame.from_dict(decisions, orient="index").reindex(
        columns=ordered_columns
    )


def target_from_decisions(
    decisions: pd.DataFrame,
    *,
    fallback: Mapping[str, float],
) -> TargetWeightsFn:
    ordered = decisions.sort_index()

    def target(signal_date: pd.Timestamp) -> Mapping[str, float]:
        eligible = ordered.loc[ordered.index <= signal_date]
        if eligible.empty:
            return {str(code): float(value) for code, value in fallback.items()}
        row = eligible.iloc[-1]
        return {str(code): float(value) for code, value in row.items()}

    return target


def _validate_weights(
    weights: Mapping[str, float],
    assets: Sequence[str],
) -> tuple[np.ndarray, float]:
    values = {str(code): float(value) for code, value in weights.items()}
    unknown = set(values) - set(assets) - {"cash", "CASH", "__CASH__"}
    if unknown:
        raise ValueError(f"target contains unknown assets: {sorted(unknown)}")
    if any(not np.isfinite(value) or value < 0.0 for value in values.values()):
        raise ValueError("target weights must be finite and non-negative")
    if not np.isclose(sum(values.values()), 1.0, atol=1e-9):
        raise ValueError("target weights must sum to one")
    array = np.array([values.get(code, 0.0) for code in assets], dtype=float)
    cash = sum(values.get(code, 0.0) for code in ("cash", "CASH", "__CASH__"))
    return array, float(cash)


def _simulation_schedule(
    dates: pd.DatetimeIndex,
    offset: int = 1,
) -> list[tuple[int, int]]:
    periods = dates.to_period("M")
    schedule: list[tuple[int, int]] = []
    start = 0
    while start < len(dates):
        end = start + 1
        while end < len(dates) and periods[end] == periods[start]:
            end += 1
        position = min(max(int(offset) - 1, 0), end - start - 1)
        schedule.append((start + position, end - 1))
        start = end
    return schedule


def simulate_wealth_curve(
    prices: pd.DataFrame,
    target_weights_fn: TargetWeightsFn,
) -> np.ndarray:
    """Run the same monthly fee-paid T-close/T+1 path as the RTL stress test."""
    assets = list(prices.columns)
    returns = prices.pct_change(fill_method=None).fillna(0.0).to_numpy(dtype=float)
    events: dict[int, tuple[np.ndarray, float]] = {}
    for month_start, _month_end in _simulation_schedule(prices.index):
        signal_date = (
            prices.index[month_start - 1]
            if month_start > 0
            else prices.index[0] - pd.Timedelta(days=1)
        )
        events[month_start] = _validate_weights(
            target_weights_fn(signal_date),
            assets,
        )

    asset_weights = np.zeros(len(assets), dtype=float)
    cash_weight = 1.0
    wealth = 1.0
    curve: list[float] = []
    for day, row_returns in enumerate(returns):
        growth = float(
            asset_weights @ row_returns
            + float(asset_weights.sum())
            + cash_weight
        )
        wealth *= growth
        if growth > 0.0:
            asset_weights = asset_weights * (1.0 + row_returns) / growth
            cash_weight /= growth
        event = events.get(day)
        if event is not None:
            desired_assets, desired_cash = event
            difference = np.abs(desired_assets - asset_weights).sum()
            difference += abs(desired_cash - cash_weight)
            turnover = float(0.5 * difference)
            wealth *= 1.0 - turnover * FEE_RATE
            asset_weights = desired_assets
            cash_weight = desired_cash
        curve.append(wealth)
    return np.asarray(curve, dtype=float)


def annual_performance(
    curve: np.ndarray,
    dates: pd.DatetimeIndex,
) -> dict[str, dict[str, float]]:
    result: dict[str, dict[str, float]] = {}
    years = sorted(set(dates.year))
    for year in years:
        positions = np.flatnonzero(dates.year == year)
        first = int(positions[0])
        last = int(positions[-1])
        prior = 1.0 if first == 0 else float(curve[first - 1])
        year_curve = np.r_[prior, curve[first : last + 1]]
        drawdown = year_curve / np.maximum.accumulate(year_curve) - 1.0
        result[str(year)] = {
            "return": float(year_curve[-1] / prior - 1.0),
            "max_drawdown": float(np.min(drawdown)),
            "start_date": dates[first].date().isoformat(),
            "end_date": dates[last].date().isoformat(),
            "partial_year": dates[last].month != 12
            or dates[last].day != 31,
        }
    return result


def _period_prices(prices: pd.DataFrame, period: str) -> pd.DataFrame:
    start, end = PERIOD_BOUNDARIES[period]
    subset = prices.loc[start:end]
    if len(subset) < 2:
        raise ValueError(f"{period} contains fewer than two price dates")
    return subset


def _evaluate_strategy(
    prices: pd.DataFrame,
    target: TargetWeightsFn,
) -> tuple[dict[str, float], dict[str, Any]]:
    rtl = evaluate_rebalance_timing_luck(
        prices,
        target,
        offsets=RTL_OFFSETS,
        fee_rate=FEE_RATE,
    )
    source = rtl["by_offset"]["1"]
    metrics = {
        "cagr": float(source["cagr"]),
        "sharpe": float(source["sharpe"]),
        "max_dd": float(source["max_dd"]),
        "cvar_95": float(source["cvar_95"]),
        "annual_turnover": float(source["annual_turnover"]),
    }
    metrics["calmar"] = (
        metrics["cagr"] / abs(metrics["max_dd"])
        if metrics["max_dd"] < 0.0
        else 0.0
    )
    metrics["rtl_cagr_spread_bps"] = float(rtl["cagr_spread_bps"])
    return metrics, rtl


def _metric_changes(
    metrics: Mapping[str, float],
    baseline: Mapping[str, float],
) -> dict[str, float]:
    keys = (
        "cagr",
        "sharpe",
        "calmar",
        "max_dd",
        "cvar_95",
        "annual_turnover",
        "rtl_cagr_spread_bps",
    )
    return {key: float(metrics[key] - baseline[key]) for key in keys}


def _weight_diagnostics(
    decisions: pd.DataFrame,
    prices: pd.DataFrame,
    *,
    fixed_weights: Mapping[str, float],
) -> dict[str, Any]:
    ordered = decisions.sort_index()
    used_dates: list[pd.Timestamp] = []
    for signal_date in _month_signal_dates(prices):
        eligible = ordered.index[ordered.index <= signal_date]
        if not eligible.empty:
            used_dates.append(pd.Timestamp(eligible[-1]))
    if not used_dates:
        return {
            "decision_count": 0,
            "assets": {},
        }
    sample = ordered.loc[used_dates]
    assets: dict[str, Any] = {}
    lower, upper = DYNAMIC_EQUITY_BOUNDS
    for code in ordered.columns:
        values = sample[code].to_numpy(dtype=float)
        if code in EQUITY_ASSETS:
            asset_lower, asset_upper = lower, upper
        else:
            fixed = float(fixed_weights.get(code, 0.0))
            asset_lower = fixed
            asset_upper = fixed
        at_lower = np.isclose(values, asset_lower, atol=1e-6)
        at_upper = np.isclose(values, asset_upper, atol=1e-6)
        assets[code] = {
            "average_weight": float(np.mean(values)),
            "lower_bound": float(asset_lower),
            "upper_bound": float(asset_upper),
            "lower_bound_count": int(at_lower.sum()),
            "lower_bound_share": float(np.mean(at_lower)),
            "upper_bound_count": int(at_upper.sum()),
            "upper_bound_share": float(np.mean(at_upper)),
        }
    return {
        "decision_count": len(used_dates),
        "assets": assets,
    }


def _build_targets(
    prices: pd.DataFrame,
    *,
    include_global: bool,
) -> tuple[dict[str, TargetWeightsFn], dict[str, pd.DataFrame]]:
    static_b2 = _static_target(STATIC_B2_WEIGHTS)
    fixed_bond_decisions = compute_dynamic_decisions(
        prices,
        fixed_weights=DYNAMIC_FIXED_WEIGHTS["fixed_bond40_cvar"],
    )
    fixed_bond = target_from_decisions(
        fixed_bond_decisions,
        fallback=STATIC_B2_WEIGHTS,
    )
    static_a1 = _static_target(UPGRADE_A1_WEIGHTS)
    a2_decisions = compute_dynamic_decisions(
        prices,
        fixed_weights=DYNAMIC_FIXED_WEIGHTS["upgrade_a2_gold_eq_cvar"],
    )
    a2 = target_from_decisions(a2_decisions, fallback=UPGRADE_A1_WEIGHTS)
    targets: dict[str, TargetWeightsFn] = {
        "static_b2_60_40": static_b2,
        "fixed_bond40_cvar": fixed_bond,
        "upgrade_a1_gold_static": static_a1,
        "upgrade_a2_gold_eq_cvar": a2,
    }
    decisions = {
        "fixed_bond40_cvar": fixed_bond_decisions,
        "upgrade_a2_gold_eq_cvar": a2_decisions,
    }
    if include_global:
        if any(code not in prices.columns for code in UPGRADE_B_WEIGHTS):
            raise ValueError("global static strategy is missing a required asset")
        targets["upgrade_b_global_static"] = _static_target(UPGRADE_B_WEIGHTS)
    return targets, decisions


def run_allocation_comparison(
    prices: pd.DataFrame,
    *,
    extra_manifest: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    include_global = GLOBAL_ASSET in prices.columns
    expected = [
        code
        for code in (*BASE_ASSETS, *EXTRA_ASSETS)
        if code in prices.columns
    ]
    if GOLD_ASSET not in prices.columns:
        raise ValueError(f"{GOLD_ASSET} is required for the allocation upgrades")
    prices = _validate_positive_price_frame(
        prices,
        label="comparison prices",
        expected_assets=expected,
    )
    targets, decisions = _build_targets(
        prices,
        include_global=include_global,
    )

    periods: dict[str, Any] = {}
    for period in PERIOD_BOUNDARIES:
        scoped = _period_prices(prices, period)
        evaluated: dict[str, Any] = {}
        for name, target in targets.items():
            metrics, rtl = _evaluate_strategy(scoped, target)
            evaluated[name] = {
                "label": STRATEGY_LABELS[name],
                "metrics": metrics,
                "rtl": rtl,
            }
        baseline = evaluated["static_b2_60_40"]["metrics"]
        for name, result in evaluated.items():
            result["changes_vs_static_b2"] = _metric_changes(
                result["metrics"],
                baseline,
            )
        periods[period] = {
            "range": {
                "start": scoped.index[0].date().isoformat(),
                "end": scoped.index[-1].date().isoformat(),
                "trading_days": len(scoped),
            },
            "strategies": evaluated,
        }

    annual: dict[str, Any] = {}
    for name, target in targets.items():
        curve = simulate_wealth_curve(prices, target)
        annual[name] = annual_performance(curve, prices.index)

    diagnostics: dict[str, Any] = {}
    for period, detail in periods.items():
        scoped_start = pd.Timestamp(detail["range"]["start"])
        scoped_end = pd.Timestamp(detail["range"]["end"])
        scoped_prices = prices.loc[scoped_start:scoped_end]
        diagnostics[period] = {}
        for name, decision_frame in decisions.items():
            diagnostics[period][name] = _weight_diagnostics(
                decision_frame,
                scoped_prices,
                fixed_weights=DYNAMIC_FIXED_WEIGHTS[name],
            )

    oos_strategies = periods["out_of_sample"]["strategies"]
    best_name = max(
        oos_strategies,
        key=lambda name: oos_strategies[name]["metrics"]["sharpe"],
    )
    tranche_comparison: dict[str, Any] = {
        "best_strategy": best_name,
        "label": STRATEGY_LABELS[best_name],
        "selection_rule": "highest out-of-sample Sharpe within this experiment",
        "scopes": {},
    }
    scoped_inputs = {
        "full_2019_2026": prices,
        **{
            period: _period_prices(prices, period)
            for period in PERIOD_BOUNDARIES
        },
    }
    for scope_name, scoped in scoped_inputs.items():
        tranche_comparison["scopes"][scope_name] = compare_tranched_rebalance(
            scoped,
            targets[best_name],
            fee_rate=FEE_RATE,
            n_tranches=2,
            offsets=RTL_OFFSETS,
        )

    manifest = dict(extra_manifest or {})
    if not manifest:
        manifest = {
            "status": "in_memory",
            "available_codes": [
                code for code in EXTRA_ASSETS if code in prices.columns
            ],
        }
    return {
        "schema": "b2-allocation-upgrade-compare-v1",
        "research_only": RESEARCH_ONLY,
        "gate_unlock": GATE_UNLOCK,
        "production_default_weights_modified": False,
        "price_basis": "exchange_close_hfq_research_only",
        "fee_rate_one_way": FEE_RATE,
        "execution_timing": "signal at T close; execute at next trading day",
        "monthly_rebalance": True,
        "zero_lookahead": {
            "target_callback_date": "previous trading day",
            "cvar_internal_lag": 1,
            "forward_fill": False,
            "backward_fill": False,
        },
        "data": {
            "range": {
                "start": prices.index[0].date().isoformat(),
                "end": prices.index[-1].date().isoformat(),
                "trading_days": len(prices),
            },
            "assets": list(prices.columns),
            "six_asset_enabled": include_global,
            "alignment": "strict inner join on common trading dates",
            "extra_cache": manifest,
        },
        "strategies": {
            name: STRATEGY_LABELS[name]
            for name in targets
        },
        "dynamic_weight_rules": {
            "equity_budget": 0.60,
            "equity_weight_bounds": list(DYNAMIC_EQUITY_BOUNDS),
            "fixed_weights": DYNAMIC_FIXED_WEIGHTS,
            "cvar_alpha": 0.95,
            "window": 120,
            "turnover_penalty": 0.002,
        },
        "periods": periods,
        "annual_2019_2026": annual,
        "dynamic_weight_diagnostics": diagnostics,
        "best_strategy_two_tranche_comparison": tranche_comparison,
        "limitations": [
            "HFQ exchange closes are research return proxies, not official NAV evidence",
            "no executable share plans are produced",
            "local-history CVaR is not a forecast and can overfit a regime",
            "513500 had no parameter selection in this experiment",
            "live purchases of QDII 513500 still require a premium-rate gate below 1%",
        ],
    }


def _pct(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.2%}"


def _num(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.3f}"


def _bps(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.2f}"


def render_markdown(report: Mapping[str, Any]) -> str:
    data = report["data"]
    extra = data["extra_cache"]
    lines = [
        "# B2 资产池升级与 CVaR 费后对比",
        "",
        "- `research_only=true`，`gate_unlock=false`。",
        "- 不修改 Gate、B2 v1.1 生产默认权重，也不生成实盘股数清单。",
        f"- 数据区间：{data['range']['start']} 至 {data['range']['end']}，"
        f"共同交易日 {data['range']['trading_days']} 日；统一单边费率 "
        f"{report['fee_rate_one_way']:.2%}。",
        "- 价格是交易所后复权收盘价的 HFQ 研究收益序列，不能替代官方单位净值。",
        "- 月度目标在 T 日收盘冻结并在下一交易日执行；CVaR 内部再滞后一日。",
        "- 各标的严格按共同交易日内连接，无 `bfill`、无前向填充。",
        "",
        "## 数据与可用方案",
        "",
        "- 黄金 `518880`：可用；五标的方案执行。",
        f"- 标普 500 `{GLOBAL_ASSET}`："
        + (
            "可用；六标的方案执行。"
            if data["six_asset_enabled"]
            else "不可用；已按规则跳过第六套方案。"
        ),
        f"- 额外资产缓存状态：`{extra.get('status', 'in_memory')}`；"
        f"可用代码：{', '.join(extra.get('available_codes', []))}。",
    ]
    if extra.get("errors"):
        lines.append(f"- 抓取错误：`{json.dumps(extra['errors'], ensure_ascii=False)}`。")

    for period, title in (
        ("in_sample", "样本内 2019–2023"),
        ("out_of_sample", "样本外 2024–2026"),
    ):
        detail = report["periods"][period]
        lines.extend(
            [
                "",
                f"## {title} 总对比",
                "",
                "| 方案 | CAGR | Sharpe | Calmar | MaxDD | CVaR 95% | "
                "年换手 | RTL bps |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for name, result in detail["strategies"].items():
            metrics = result["metrics"]
            lines.append(
                f"| {result['label']} (`{name}`) "
                f"| {_pct(metrics['cagr'])} "
                f"| {_num(metrics['sharpe'])} "
                f"| {_num(metrics['calmar'])} "
                f"| {_pct(metrics['max_dd'])} "
                f"| {_pct(metrics['cvar_95'])} "
                f"| {_pct(metrics['annual_turnover'])} "
                f"| {_bps(metrics['rtl_cagr_spread_bps'])} |"
            )

    annual_reference = next(iter(report["annual_2019_2026"].values()))
    annual_years = sorted(int(year) for year in annual_reference)
    lines.extend(
        [
            "",
            "## 2019–2026 逐年收益与年内最大回撤",
            "",
            "每格为“年度收益 / 年内最大回撤”。"
            "数据末日所在年度为截至该日的 YTD。",
            "",
            "| 方案 | "
            + " | ".join(str(year) for year in annual_years)
            + " |",
            "| --- | "
            + " | ".join("---:" for _ in annual_years)
            + " |",
        ]
    )
    for name, result in report["periods"]["in_sample"]["strategies"].items():
        annual = report["annual_2019_2026"][name]
        cells = [
            f"{_pct(annual[str(year)]['return'])} / "
            f"{_pct(annual[str(year)]['max_drawdown'])}"
            for year in annual_years
        ]
        label = STRATEGY_LABELS[name]
        lines.append(f"| {label} (`{name}`) | " + " | ".join(cells) + " |")

    lines.extend(
        [
            "",
            "## 动态方案平均权重与边界占比",
            "",
            "边界占比按实际使用的月度目标权重统计；固定腿上下界相同，"
            "因此触顶/触底均为 100%。",
        ]
    )
    for period, title in (
        ("in_sample", "样本内"),
        ("out_of_sample", "样本外"),
    ):
        lines.extend(
            [
                "",
                f"### {title}",
                "",
                "| 方案 | 资产 | 平均权重 | 上界 | 触顶占比 | "
                "下界 | 触底占比 |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for name, detail in report["dynamic_weight_diagnostics"][period].items():
            for code, item in detail["assets"].items():
                lines.append(
                    f"| {STRATEGY_LABELS[name]} | {code} "
                    f"| {_pct(item['average_weight'])} "
                    f"| {_pct(item['upper_bound'])} "
                    f"| {_pct(item['upper_bound_share'])} "
                    f"| {_pct(item['lower_bound'])} "
                    f"| {_pct(item['lower_bound_share'])} |"
                )

    tranche = report["best_strategy_two_tranche_comparison"]
    lines.extend(
        [
            "",
            "## 最优方案的 2-tranche 费后净对比",
            "",
            f"- 本实验按样本外 Sharpe 自动选择：`{tranche['best_strategy']}`"
            f"（{tranche['label']}）。",
            "- 该选择本身是样本外研究诊断，不代表生产准入口径。",
            "",
            "| 区间 | 单日 RTL bps | 双批 RTL bps | RTL 降幅 bps | "
            "额外成本 bps | 净收益 bps | 结论 |",
            "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
    )
    for scope, item in tranche["scopes"].items():
        lines.append(
            f"| {scope} "
            f"| {_bps(item['single_day']['cagr_spread_bps'])} "
            f"| {_bps(item['tranched']['cagr_spread_bps'])} "
            f"| {_bps(item['rtl_reduction_bps'])} "
            f"| {_bps(item['extra_cost_bps'])} "
            f"| {_bps(item['net_benefit_bps'])} "
            f"| `{item['cost_aware_verdict']}` |"
        )

    lines.extend(
        [
            "",
            "## 使用边界",
            "",
            "- 上述结果仅比较费后历史路径；没有做统计显著性检验，不能把"
            "单一年份或一个样本外区间的高收益直接称为稳定 Alpha。",
            "- `513500` 若进入实盘清单，必须先核对实时二级市场溢价率并执行"
            "“溢价率 < 1%”门槛；本文没有该历史溢价面板。",
            "- 后复权价格用于收益研究时仍含有分红调整与 ETF 跟踪误差，"
            "不能用于计算实盘可买份数。",
            "",
        ]
    )
    return "\n".join(lines)


def write_report(
    report: Mapping[str, Any],
    output_dir: Path = DEFAULT_OUTPUT_DIR,
) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "allocation_upgrade_report.json"
    markdown_path = output_dir / "allocation_upgrade_report.md"
    json_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    markdown_path.write_text(
        render_markdown(report),
        encoding="utf-8",
        newline="\n",
    )
    return json_path, markdown_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-prices", type=Path, default=DEFAULT_BASE_PRICES)
    parser.add_argument("--extra-cache", type=Path, default=DEFAULT_EXTRA_CACHE)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument(
        "--refresh-extra",
        action="store_true",
        help="refresh 518880/513500 through AKShare before running",
    )
    args = parser.parse_args(argv)

    base_prices = load_base_prices(args.base_prices)
    extra, manifest = prepare_extra_asset_cache(
        cache_path=args.extra_cache,
        base_prices=base_prices,
        refresh=args.refresh_extra,
    )
    prices = align_market_prices(base_prices, extra)
    report = run_allocation_comparison(
        prices,
        extra_manifest=manifest,
    )
    json_path, markdown_path = write_report(report, args.output_dir)
    print(
        f"{json_path}; {markdown_path}; research_only=true; gate_unlock=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
