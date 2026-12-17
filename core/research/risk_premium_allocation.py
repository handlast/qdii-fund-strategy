"""Slow equity-risk-premium allocation corridor.

The corridor uses lagged valuation spreads and falls back to static B2 60/40
weights whenever a historical percentile is unavailable.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

RESEARCH_ONLY = True
GATE_UNLOCK = False
BROAD_EQUITY_CODES = ("510300", "510500")
DEFENSIVE_CODE = "512890"
BOND_CODE = "511010"
BASE_WEIGHTS = {
    "510300": 0.20,
    "510500": 0.20,
    "512890": 0.20,
    "511010": 0.40,
}


def _validate_weights(weights: Mapping[str, float]) -> dict[str, float]:
    validated = {str(code): float(value) for code, value in weights.items()}
    if any(not np.isfinite(value) or value < 0.0 for value in validated.values()):
        raise ValueError("base weights must be finite and non-negative")
    if not np.isclose(sum(validated.values()), 1.0, atol=1e-9):
        raise ValueError("base weights must sum to one")
    return validated


def _lagged_rolling_percentile(
    values: pd.Series,
    lookback: int,
    min_periods: int,
) -> pd.Series:
    lagged = pd.to_numeric(values, errors="coerce").sort_index().shift(1)

    def percentile(window: np.ndarray) -> float:
        finite = window[np.isfinite(window)]
        if finite.size < min_periods or not np.isfinite(window[-1]):
            return np.nan
        return float(np.mean(finite <= window[-1]))

    return lagged.rolling(lookback, min_periods=min_periods).apply(
        percentile, raw=True
    )


def compute_erp_corridor_weights(
    equity_earnings_yield: pd.Series,
    bond_yield: pd.Series,
    dividend_yield: pd.Series | None = None,
    *,
    base_weights: Mapping[str, float] | None = None,
    min_equity_weight: float = 0.50,
    max_equity_weight: float = 0.70,
    deadband: float = 0.03,
    lookback: int = 756,
    min_periods: int = 252,
    max_dividend_boost: float = 0.15,
) -> pd.DataFrame:
    """Return pure-long ERP corridor weights indexed by decision date.

    ``ERP = earnings_yield - bond_yield`` and the optional dividend spread is
    ``dividend_yield - bond_yield``. Percentiles are computed only from the
    shifted series, so a row at ``t`` never reads valuation observations at
    ``t`` or later.
    """
    if not 0.0 <= min_equity_weight <= max_equity_weight <= 1.0:
        raise ValueError("equity corridor bounds must be ordered within [0, 1]")
    if deadband < 0.0 or max_dividend_boost < 0.0:
        raise ValueError("deadband and dividend boost must be non-negative")
    if min_periods < 2 or lookback < min_periods:
        raise ValueError("lookback must be at least min_periods and min_periods >= 2")

    base = _validate_weights(base_weights or BASE_WEIGHTS)
    inputs = pd.concat(
        [
            pd.to_numeric(equity_earnings_yield, errors="coerce").rename(
                "earnings_yield"
            ),
            pd.to_numeric(bond_yield, errors="coerce").rename("bond_yield"),
        ]
        + (
            [pd.to_numeric(dividend_yield, errors="coerce").rename("dividend_yield")]
            if dividend_yield is not None
            else []
        ),
        axis=1,
        join="inner",
    ).sort_index()
    if inputs.empty:
        return pd.DataFrame(columns=list(base))
    if inputs.index.has_duplicates:
        raise ValueError("valuation indices must be unique")

    erp = inputs["earnings_yield"] - inputs["bond_yield"]
    erp_percentile = _lagged_rolling_percentile(erp, lookback, min_periods)
    if dividend_yield is not None:
        dividend_spread = inputs["dividend_yield"] - inputs["bond_yield"]
        dividend_percentile = _lagged_rolling_percentile(
            dividend_spread, lookback, min_periods
        )
    else:
        dividend_percentile = pd.Series(np.nan, index=inputs.index)

    base_equity_weight = 1.0 - base.get(BOND_CODE, 0.0)
    current_equity_weight = base_equity_weight
    rows: list[dict[str, float]] = []
    for idx in inputs.index:
        percentile = erp_percentile.loc[idx]
        if pd.isna(percentile):
            current_equity_weight = base_equity_weight
            rows.append(base.copy())
            continue

        target_equity = np.interp(
            float(percentile),
            [0.25, 0.75],
            [min_equity_weight, max_equity_weight],
        )
        if abs(target_equity - current_equity_weight) >= deadband:
            current_equity_weight = float(target_equity)

        dividend_pct = dividend_percentile.loc[idx]
        if pd.isna(dividend_pct):
            defensive_share = base.get(DEFENSIVE_CODE, 0.0) / max(
                base_equity_weight, 1e-12
            )
        else:
            high_dividend = np.clip((float(dividend_pct) - 0.70) / 0.30, 0.0, 1.0)
            defensive_share = max_dividend_boost * high_dividend + base.get(
                DEFENSIVE_CODE, 0.0
            ) / max(base_equity_weight, 1e-12)
            defensive_share = min(defensive_share, 1.0)

        broad_base_total = sum(
            base.get(code, 0.0) for code in BROAD_EQUITY_CODES
        )
        defensive_weight = current_equity_weight * defensive_share
        broad_total = current_equity_weight - defensive_weight
        row = {code: 0.0 for code in base}
        row[DEFENSIVE_CODE] = defensive_weight
        row[BOND_CODE] = 1.0 - current_equity_weight
        for code in BROAD_EQUITY_CODES:
            if code in row and broad_base_total > 0.0:
                row[code] = broad_total * base.get(code, 0.0) / broad_base_total
        rows.append(row)

    result = pd.DataFrame(rows, index=inputs.index)
    result = result.clip(lower=0.0)
    result = result.div(result.sum(axis=1), axis=0)
    return result
