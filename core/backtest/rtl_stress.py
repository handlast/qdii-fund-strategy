"""Rebalance-timing luck stress tests for research-only allocation rules."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

import numpy as np
import pandas as pd

RESEARCH_ONLY = True
GATE_UNLOCK = False
CASH_CODES = {"cash", "CASH", "__CASH__"}


def _price_matrix(prices_df: pd.DataFrame) -> pd.DataFrame:
    frame = prices_df.copy()
    if "date" in frame.columns:
        frame["date"] = pd.to_datetime(frame["date"])
        frame = frame.set_index("date")
    frame.index = pd.to_datetime(frame.index)
    frame = frame.sort_index()
    if frame.empty or frame.index.has_duplicates:
        raise ValueError("prices_df needs unique, non-empty date-indexed rows")
    frame = frame.apply(pd.to_numeric, errors="coerce")
    if frame.isna().any().any() or not np.isfinite(frame.to_numpy()).all():
        raise ValueError("price matrix must be complete and finite")
    if (frame <= 0.0).any().any():
        raise ValueError("price matrix must be positive")
    return frame


def _target_weights(
    raw: Mapping[str, float],
    assets: Sequence[str],
) -> tuple[np.ndarray, float]:
    values = {str(code): float(value) for code, value in raw.items()}
    assets_set = set(assets)
    unknown = set(values) - assets_set - CASH_CODES
    if unknown:
        raise ValueError(f"target weights contain unknown assets: {sorted(unknown)}")
    if any(not np.isfinite(value) or value < 0.0 for value in values.values()):
        raise ValueError("target weights must be finite and non-negative")
    if not np.isclose(sum(values.values()), 1.0, atol=1e-9):
        raise ValueError("target weights must sum to one")
    weights = np.array([values.get(code, 0.0) for code in assets], dtype=float)
    cash_weight = sum(values.get(code, 0.0) for code in CASH_CODES)
    return weights, cash_weight


def _weighted_turnover(
    current_assets: np.ndarray,
    current_cash: float,
    target_assets: np.ndarray,
    target_cash: float,
) -> float:
    difference = np.abs(target_assets - current_assets).sum()
    difference += abs(target_cash - current_cash)
    return float(0.5 * difference)


def _performance_metrics(
    wealth: np.ndarray,
    dates: pd.DatetimeIndex,
    total_turnover: float,
) -> dict[str, float]:
    if len(wealth) < 2:
        raise ValueError("at least two dates are required")
    daily_returns = wealth[1:] / wealth[:-1] - 1.0
    years = max((dates[-1] - dates[0]).days / 365.25, len(dates) / 252.0, 1e-9)
    cagr = float((wealth[-1] / wealth[0]) ** (1.0 / years) - 1.0)
    std = float(np.std(daily_returns, ddof=1))
    sharpe = (
        float(np.mean(daily_returns) / std * np.sqrt(252)) if std > 0.0 else 0.0
    )
    cutoff = float(np.quantile(daily_returns, 0.05))
    tail = daily_returns[daily_returns <= cutoff]
    cvar_95 = float(np.mean(tail)) if tail.size else 0.0
    drawdown = wealth / np.maximum.accumulate(wealth) - 1.0
    return {
        "cagr": cagr,
        "sharpe": sharpe,
        "max_dd": float(np.min(drawdown)),
        "cvar_95": cvar_95,
        "annual_turnover": float(total_turnover / years),
    }


def _schedule_months(
    dates: pd.DatetimeIndex,
    offset: int,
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


def _simulate(
    prices: pd.DataFrame,
    target_weights_fn: Callable[[pd.Timestamp], Mapping[str, float]],
    *,
    offset: int,
    fee_rate: float,
    n_tranches: int,
) -> dict[str, object]:
    if fee_rate < 0.0 or not np.isfinite(fee_rate):
        raise ValueError("fee_rate must be finite and non-negative")
    if n_tranches < 1:
        raise ValueError("n_tranches must be positive")
    if offset < 1:
        raise ValueError("offsets must use one-based positive trading days")

    assets = list(prices.columns)
    returns = prices.pct_change(fill_method=None).fillna(0.0).to_numpy(dtype=float)
    schedule = _schedule_months(prices.index, offset)
    events: dict[int, tuple[pd.Timestamp, np.ndarray, float, float]] = {}
    for month_start, month_end in schedule:
        signal_date = (
            prices.index[month_start - 1]
            if month_start > 0
            else prices.index[0] - pd.Timedelta(days=1)
        )
        target_assets, target_cash = _target_weights(
            target_weights_fn(signal_date), assets
        )
        event_days = [
            min(month_start + tranche, month_end)
            for tranche in range(n_tranches)
        ]
        unique_days = list(dict.fromkeys(event_days))
        for position, day in enumerate(unique_days):
            fraction = (position + 1) / len(unique_days)
            events[day] = (signal_date, target_assets, target_cash, fraction)

    asset_weights = np.zeros(len(assets), dtype=float)
    cash_weight = 1.0
    wealth = 1.0
    curve: list[float] = []
    total_turnover = 0.0
    month_start_weights: tuple[np.ndarray, float] | None = None
    previous_period = None

    for day, (date, row_returns) in enumerate(zip(prices.index, returns, strict=True)):
        period = date.to_period("M")
        if previous_period is not None and period != previous_period:
            month_start_weights = None
        previous_period = period

        # Total return includes each invested asset's principal:
        # sum(w_i * (1 + r_i)) + cash. Omitting sum(asset_weights) makes an
        # invested portfolio appear to shrink by roughly 60%-100% each day.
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
            _signal_date, target_assets, target_cash, fraction = event
            if month_start_weights is None:
                month_start_weights = (asset_weights.copy(), cash_weight)
            start_assets, start_cash = month_start_weights
            desired_assets = (1.0 - fraction) * start_assets + fraction * target_assets
            desired_cash = (1.0 - fraction) * start_cash + fraction * target_cash
            turnover = _weighted_turnover(
                asset_weights,
                cash_weight,
                desired_assets,
                desired_cash,
            )
            cost = turnover * fee_rate
            total_turnover += turnover
            wealth *= 1.0 - cost
            # Pay the cost at portfolio level, then normalize the remaining
            # capital to the desired target. Applying ``(1 - cost)`` to asset
            # weights as well would deduct the same fee twice from risk assets.
            asset_weights = desired_assets
            cash_weight = desired_cash
        curve.append(wealth)

    metrics = _performance_metrics(
        np.asarray(curve, dtype=float),
        prices.index,
        total_turnover,
    )
    metrics["fee_rate"] = fee_rate
    metrics["n_tranches"] = n_tranches
    metrics["offset"] = offset
    return metrics


def _evaluate(
    prices_df: pd.DataFrame,
    target_weights_fn: Callable[[pd.Timestamp], Mapping[str, float]],
    offsets: Sequence[int],
    fee_rate: float,
    n_tranches: int,
) -> dict[str, object]:
    prices = _price_matrix(prices_df)
    normalized_offsets = tuple(dict.fromkeys(int(offset) for offset in offsets))
    if not normalized_offsets or any(offset < 1 for offset in normalized_offsets):
        raise ValueError("offsets must contain positive one-based trading days")
    runs = [
        _simulate(
            prices,
            target_weights_fn,
            offset=offset,
            fee_rate=fee_rate,
            n_tranches=n_tranches,
        )
        for offset in normalized_offsets
    ]
    cagrs = np.array([run["cagr"] for run in runs], dtype=float)
    sharpes = np.array([run["sharpe"] for run in runs], dtype=float)
    max_dds = np.array([run["max_dd"] for run in runs], dtype=float)
    turnovers = np.array([run["annual_turnover"] for run in runs], dtype=float)
    return {
        "cagr_min": float(np.min(cagrs)),
        "cagr_max": float(np.max(cagrs)),
        "cagr_spread_bps": float((np.max(cagrs) - np.min(cagrs)) * 10_000.0),
        "sharpe_std": float(np.std(sharpes, ddof=1)) if len(runs) > 1 else 0.0,
        "max_dd_worst": float(np.min(max_dds)),
        "avg_annual_turnover": float(np.mean(turnovers)),
        "by_offset": {
            str(offset): run
            for offset, run in zip(normalized_offsets, runs, strict=True)
        },
        "fee_rate": float(fee_rate),
        "n_tranches": int(n_tranches),
    }


def evaluate_rebalance_timing_luck(
    prices_df: pd.DataFrame,
    target_weights_fn: Callable[[pd.Timestamp], Mapping[str, float]],
    offsets: Sequence[int] = (1, 5, 10, 15, 20),
    fee_rate: float = 0.0005,
) -> dict[str, object]:
    """Run the same monthly target at several within-month trading offsets."""
    return _evaluate(
        prices_df,
        target_weights_fn,
        offsets,
        fee_rate,
        n_tranches=1,
    )


def compare_tranched_rebalance(
    prices_df: pd.DataFrame,
    target_weights_fn: Callable[[pd.Timestamp], Mapping[str, float]],
    *,
    fee_rate: float = 0.0005,
    n_tranches: int = 2,
    offsets: Sequence[int] = (1, 5, 10, 15, 20),
) -> dict[str, object]:
    """Compare timing luck reduction with the extra turnover's real cost."""
    if n_tranches < 2:
        raise ValueError("n_tranches must be at least two for a comparison")
    single = _evaluate(
        prices_df,
        target_weights_fn,
        offsets,
        fee_rate,
        n_tranches=1,
    )
    tranched = _evaluate(
        prices_df,
        target_weights_fn,
        offsets,
        fee_rate,
        n_tranches=n_tranches,
    )
    single_cost_bps = single["avg_annual_turnover"] * fee_rate * 10_000.0
    tranched_cost_bps = tranched["avg_annual_turnover"] * fee_rate * 10_000.0
    extra_cost_bps = max(tranched_cost_bps - single_cost_bps, 0.0)
    rtl_reduction_bps = single["cagr_spread_bps"] - tranched["cagr_spread_bps"]
    use_tranches = rtl_reduction_bps > extra_cost_bps and rtl_reduction_bps > 0.0
    return {
        "single_day": single,
        "tranched": tranched,
        "rtl_reduction_bps": float(rtl_reduction_bps),
        "extra_cost_bps": float(extra_cost_bps),
        "net_benefit_bps": float(rtl_reduction_bps - extra_cost_bps),
        "cost_aware_verdict": (
            "USE_TRANCHED" if use_tranches else "USE_SINGLE_DAY"
        ),
        "fee_rate": float(fee_rate),
        "n_tranches": int(n_tranches),
    }
