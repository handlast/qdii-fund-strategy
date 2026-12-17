"""Three-state stock-bond correlation regime with hysteresis.

All classifications and weight changes use observations strictly before the
decision date. The module is research-only and never edits production weights.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

RESEARCH_ONLY = True
GATE_UNLOCK = False
DEFENSIVE_CODE = "512890"
RISK_SOURCE_CODES = ("510300", "510500", "511010")


def _rolling_pair_correlation(
    equity: pd.Series,
    bond: pd.Series,
    window: int,
) -> pd.Series:
    return equity.rolling(window, min_periods=window).corr(bond)


def classify_stock_bond_regime(
    equity_returns: pd.Series,
    bond_returns: pd.Series,
    *,
    short_window: int = 60,
    long_window: int = 120,
    negative_threshold: float = -0.20,
    positive_threshold: float = 0.20,
    negative_exit: float = -0.08,
    positive_exit: float = 0.08,
) -> pd.Series:
    """Return a hysteresis-smoothed negative/neutral/positive regime series.

    Values at ``t`` are based on returns through ``t-1`` only. The mean of the
    60-day and 120-day correlations is used once both are available; the
    short-window value is used during warm-up.
    """
    if min(short_window, long_window) < 2:
        raise ValueError("correlation windows must be at least two observations")
    if long_window <= short_window:
        raise ValueError("long_window must exceed short_window")
    if not negative_threshold < negative_exit <= 0.0:
        raise ValueError("negative thresholds must be ordered below zero")
    if not 0.0 <= positive_exit < positive_threshold:
        raise ValueError("positive thresholds must be ordered above zero")

    paired = pd.concat(
        [
            pd.to_numeric(equity_returns, errors="coerce").rename("equity"),
            pd.to_numeric(bond_returns, errors="coerce").rename("bond"),
        ],
        axis=1,
        join="inner",
    ).sort_index()
    if paired.empty:
        return pd.Series(dtype="object", name="regime")
    if paired.index.has_duplicates:
        raise ValueError("return indices must be unique")

    # A decision stamped at t may only observe returns at t-1 and earlier.
    lagged = paired.shift(1)
    short_corr = _rolling_pair_correlation(
        lagged["equity"], lagged["bond"], short_window
    )
    long_corr = _rolling_pair_correlation(
        lagged["equity"], lagged["bond"], long_window
    )
    combined = pd.concat([short_corr, long_corr], axis=1).mean(axis=1, skipna=True)

    states: list[str] = []
    current = "neutral"
    for correlation in combined:
        if pd.isna(correlation):
            states.append(current)
            continue
        value = float(correlation)
        if current == "neutral":
            if value <= negative_threshold:
                current = "negative"
            elif value >= positive_threshold:
                current = "positive"
        elif current == "negative":
            if value >= positive_threshold:
                current = "positive"
            elif value >= negative_exit:
                current = "neutral"
        else:
            if value <= negative_threshold:
                current = "negative"
            elif value <= positive_exit:
                current = "neutral"
        states.append(current)

    return pd.Series(states, index=paired.index, name="regime", dtype="object")


def adjust_weights_for_correlation_regime(
    base_weights: Mapping[str, float],
    regime_state: str,
    defensive_shift: float = 0.15,
) -> dict[str, float]:
    """Shift risk exposure toward ``512890`` only in the positive regime."""
    if defensive_shift < 0.0 or not np.isfinite(defensive_shift):
        raise ValueError("defensive_shift must be finite and non-negative")
    weights = {str(code): float(value) for code, value in base_weights.items()}
    if any(not np.isfinite(value) or value < 0.0 for value in weights.values()):
        raise ValueError("base weights must be finite and non-negative")
    if not np.isclose(sum(weights.values()), 1.0, atol=1e-9):
        raise ValueError("base weights must sum to one")

    adjusted = weights.copy()
    if str(regime_state).lower() != "positive":
        return adjusted

    source_total = sum(max(weights.get(code, 0.0), 0.0) for code in RISK_SOURCE_CODES)
    shift = min(float(defensive_shift), source_total)
    if shift <= 0.0:
        return adjusted
    for code in RISK_SOURCE_CODES:
        original = weights.get(code, 0.0)
        if source_total > 0.0:
            adjusted[code] = max(original - shift * original / source_total, 0.0)
    adjusted[DEFENSIVE_CODE] = weights.get(DEFENSIVE_CODE, 0.0) + shift
    return adjusted
