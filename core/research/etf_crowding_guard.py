"""Causal ETF crowding score and buy-only risk guard."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

RESEARCH_ONLY = True
GATE_UNLOCK = False
BOND_CODE = "511010"
CASH_CODE = "CASH"


def _wide_numeric(
    values: pd.Series | pd.DataFrame,
    *,
    columns: pd.Index,
    label: str,
) -> pd.DataFrame:
    frame = values.to_frame(label) if isinstance(values, pd.Series) else values
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise ValueError(f"{label} must be a non-empty Series or DataFrame")
    result = frame.copy()
    result.columns = [str(column) for column in result.columns]
    result.index = pd.to_datetime(result.index, errors="coerce").normalize()
    if result.index.hasnans or result.index.has_duplicates:
        raise ValueError(f"{label} index must contain unique valid dates")
    result = result.sort_index().apply(pd.to_numeric, errors="coerce")
    result = result.replace([np.inf, -np.inf], np.nan)
    if result.shape[1] == 1 and len(columns) > 1:
        result = pd.DataFrame(
            np.repeat(result.to_numpy(), len(columns), axis=1),
            index=result.index,
            columns=columns,
        )
    missing = set(columns) - set(result.columns)
    if missing:
        raise ValueError(f"{label} is missing assets: {sorted(missing)}")
    return result.loc[:, list(columns)]


def _historical_percentile(
    series: pd.Series,
    window: int,
    min_periods: int,
) -> pd.Series:
    def percentile(values: np.ndarray) -> float:
        finite = values[np.isfinite(values)]
        current = values[-1]
        if finite.size < min_periods or not np.isfinite(current):
            return np.nan
        return float(np.mean(finite <= current))

    return series.rolling(window, min_periods=min_periods).apply(
        percentile,
        raw=True,
    )


def compute_etf_crowding_scores(
    prices: pd.Series | pd.DataFrame,
    *,
    amount: pd.Series | pd.DataFrame | None = None,
    turnover: pd.Series | pd.DataFrame | None = None,
    premium_pct: pd.Series | pd.DataFrame | None = None,
    return_window: int = 20,
    activity_window: int = 60,
    percentile_window: int = 252,
) -> pd.DataFrame:
    """Return causal, bounded ETF crowding scores.

    Return and activity inputs are shifted once internally.  The score combines
    the lagged rolling-return percentile, abnormal amount/turnover multiples,
    and optional QDII premium in percentage points.  Missing optional fields
    are omitted and the remaining component weights are renormalised.
    """
    if return_window < 1 or activity_window < 2 or percentile_window < 2:
        raise ValueError("rolling windows are too short")
    if percentile_window < return_window:
        raise ValueError("percentile_window must cover return_window")

    if isinstance(prices, pd.DataFrame):
        columns = prices.columns.map(str)
        columns_index = pd.Index(columns)
        price_frame = prices.copy()
        price_frame.columns = list(columns_index)
        price_frame.index = pd.to_datetime(price_frame.index, errors="coerce").normalize()
        if price_frame.index.hasnans or price_frame.index.has_duplicates:
            raise ValueError("prices index must contain unique valid dates")
        price_frame = price_frame.sort_index().apply(pd.to_numeric, errors="coerce")
        price_frame = price_frame.replace([np.inf, -np.inf], np.nan)
        if (price_frame.dropna() <= 0.0).any().any():
            raise ValueError("prices must be positive")
    else:
        price_frame = _wide_numeric(
            prices,
            columns=pd.Index(["asset"]),
            label="prices",
        )
        columns_index = price_frame.columns

    shifted_prices = price_frame.shift(1)
    cumulative_return = shifted_prices / shifted_prices.shift(return_window) - 1.0
    return_score = cumulative_return.apply(
        lambda column: _historical_percentile(
            column,
            percentile_window,
            return_window,
        )
    )

    activity_scores: list[pd.DataFrame] = []
    for label, values in (("amount", amount), ("turnover", turnover)):
        if values is None:
            continue
        frame = _wide_numeric(
            values,
            columns=columns_index,
            label=label,
        ).reindex(price_frame.index)
        shifted = frame.shift(1)
        baseline = shifted.rolling(
            activity_window,
            min_periods=activity_window,
        ).mean()
        ratio = shifted / baseline.replace(0.0, np.nan)
        activity_scores.append(((ratio - 1.0) / 2.0).clip(0.0, 1.0))

    if activity_scores:
        activity = sum(activity_scores) / len(activity_scores)
    else:
        activity = pd.DataFrame(np.nan, index=price_frame.index, columns=columns_index)

    if premium_pct is not None:
        premium = _wide_numeric(
            premium_pct,
            columns=columns_index,
            label="premium_pct",
        ).reindex(price_frame.index).shift(1)
        premium_score = (premium / 10.0).clip(0.0, 1.0)
    else:
        premium_score = pd.DataFrame(
            np.nan,
            index=price_frame.index,
            columns=columns_index,
        )

    weighted_sum = (
        0.50 * return_score.fillna(0.0)
        + 0.35 * activity.fillna(0.0)
        + 0.15 * premium_score.fillna(0.0)
    )
    available_weight = (
        0.50 * return_score.notna().astype(float)
        + 0.35 * activity.notna().astype(float)
        + 0.15 * premium_score.notna().astype(float)
    )
    scores = weighted_sum / available_weight.replace(0.0, np.nan)
    return scores.fillna(0.0).clip(0.0, 1.0)


def _validated_weights(
    weights: Mapping[str, float],
    label: str,
) -> dict[str, float]:
    result = {str(code): float(value) for code, value in weights.items()}
    if any(not np.isfinite(value) or value < 0.0 for value in result.values()):
        raise ValueError(f"{label} must contain finite non-negative weights")
    if not np.isclose(sum(result.values()), 1.0, atol=1e-9):
        raise ValueError(f"{label} must sum to one")
    return result


def _latest_scores(crowding_scores: Any) -> dict[str, float]:
    if isinstance(crowding_scores, pd.DataFrame):
        if crowding_scores.empty:
            return {}
        row = crowding_scores.iloc[-1]
        return {
            str(code): float(value)
            for code, value in row.items()
            if pd.notna(value) and np.isfinite(float(value))
        }
    if isinstance(crowding_scores, pd.Series):
        row = crowding_scores.dropna()
        return {
            str(code): float(value)
            for code, value in row.items()
            if np.isfinite(float(value))
        }
    if isinstance(crowding_scores, Mapping):
        return {
            str(code): float(value)
            for code, value in crowding_scores.items()
            if value is not None and np.isfinite(float(value))
        }
    raise TypeError("crowding_scores must be a mapping, Series, or DataFrame")


def apply_crowding_buy_guard(
    target_weights: Mapping[str, float],
    current_weights: Mapping[str, float],
    crowding_scores: Any,
    block_threshold: float = 0.85,
) -> dict[str, float]:
    """Freeze only increases in names whose crowding score blocks buying."""
    target = _validated_weights(target_weights, "target_weights")
    current = _validated_weights(current_weights, "current_weights")
    scores = _latest_scores(crowding_scores)
    if not np.isfinite(block_threshold) or not 0.0 <= block_threshold <= 1.0:
        raise ValueError("block_threshold must be finite and within [0, 1]")

    universe = list(dict.fromkeys([*target, *current]))
    result = {
        code: target.get(code, 0.0)
        for code in universe
    }
    blocked = {
        code
        for code, score in scores.items()
        if score >= block_threshold
    }
    for code in blocked:
        requested = target.get(code, 0.0)
        held = current.get(code, 0.0)
        if code in result and requested > held:
            result[code] = held

    shortfall = max(0.0, 1.0 - sum(result.values()))
    reserve = BOND_CODE if BOND_CODE not in blocked else CASH_CODE
    result[reserve] = result.get(reserve, 0.0) + shortfall
    total = sum(result.values())
    return {
        code: float(value / total)
        for code, value in result.items()
        if abs(value) > 1e-15
    }
