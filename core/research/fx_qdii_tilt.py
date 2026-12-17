"""Causal three-factor FX tilt for research-only QDII allocation."""

from __future__ import annotations

import numpy as np
import pandas as pd

RESEARCH_ONLY = True
GATE_UNLOCK = False


def _numeric_series(
    values: pd.Series | pd.DataFrame,
    *,
    preferred: tuple[str, ...],
    label: str,
) -> pd.Series:
    if isinstance(values, pd.DataFrame):
        column = next(
            (name for name in preferred if name in values.columns),
            values.columns[0] if values.shape[1] == 1 else None,
        )
        if column is None:
            raise ValueError(f"{label} DataFrame needs one of {preferred}")
        series = values[column]
    elif isinstance(values, pd.Series):
        series = values
    else:
        raise TypeError(f"{label} must be a Series or DataFrame")

    result = pd.to_numeric(series, errors="coerce")
    result.index = pd.to_datetime(result.index, errors="coerce").normalize()
    if result.index.hasnans or result.index.has_duplicates:
        raise ValueError(f"{label} index must contain unique valid dates")
    return result.sort_index().replace([np.inf, -np.inf], np.nan)


def _lagged_frame(
    inputs: dict[str, pd.Series],
    *,
    max_staleness_days: int,
) -> tuple[pd.DataFrame, pd.Series]:
    value_parts: list[pd.Series] = []
    for name, series in inputs.items():
        lagged = series.shift(1).rename(name)
        origin = pd.Series(
            series.index.to_numpy(),
            index=series.index,
            dtype="datetime64[ns]",
        ).shift(1).rename(f"{name}_origin")
        value_parts.extend([lagged, origin])
    frame = pd.concat(value_parts, axis=1, join="outer").sort_index()
    frame = frame.ffill()
    decision_index = frame.index
    fresh = pd.Series(True, index=decision_index)
    for name in inputs:
        origins = pd.to_datetime(frame[f"{name}_origin"], errors="coerce")
        age = (decision_index - origins).dt.total_seconds() / 86_400.0
        fresh &= origins.notna() & (age <= max_staleness_days)
    return frame.drop(columns=[f"{name}_origin" for name in inputs]), fresh


def compute_qdii_fx_multiplier_series(
    fx_series_lagged: pd.Series | pd.DataFrame,
    us_rate_lagged: pd.Series | pd.DataFrame,
    cn_rate_lagged: pd.Series | pd.DataFrame,
    *,
    min_mult: float = 0.5,
    max_mult: float = 1.2,
    carry_window: int = 252,
    ppp_window: int = 756,
    trend_windows: tuple[int, int] = (60, 120),
    max_staleness_days: int = 7,
) -> pd.DataFrame:
    """Return causal factor components and a bounded QDII multiplier series."""
    if not (
        np.isfinite(min_mult)
        and np.isfinite(max_mult)
        and 0.0 < min_mult <= max_mult
    ):
        raise ValueError("multiplier bounds must be finite and positive")
    if carry_window < 2 or ppp_window < 2 or max_staleness_days < 1:
        raise ValueError("windows and staleness limits are too short")
    if any(window < 1 for window in trend_windows):
        raise ValueError("trend windows must be positive")

    fx = _numeric_series(
        fx_series_lagged,
        preferred=("usdcny", "usd_cny", "fx", "DEXCHUS"),
        label="fx_series_lagged",
    )
    us_rate = _numeric_series(
        us_rate_lagged,
        preferred=("us_10y", "us10y", "us10y_yield", "DGS10"),
        label="us_rate_lagged",
    )
    cn_rate = _numeric_series(
        cn_rate_lagged,
        preferred=("cn_10y", "cn10y", "cn10y_yield"),
        label="cn_rate_lagged",
    )
    frame, fresh = _lagged_frame(
        {"fx": fx, "us_10y": us_rate, "cn_10y": cn_rate},
        max_staleness_days=max_staleness_days,
    )

    carry = frame["us_10y"] - frame["cn_10y"]
    carry_mean = carry.rolling(carry_window, min_periods=carry_window).mean()
    carry_std = carry.rolling(
        carry_window,
        min_periods=carry_window,
    ).std(ddof=0)
    carry_z = (carry - carry_mean) / carry_std.replace(0.0, np.nan)
    carry_component = (carry_z / 2.0).clip(-1.0, 1.0)

    ppp_mean = frame["fx"].rolling(ppp_window, min_periods=ppp_window).mean()
    ppp_std = frame["fx"].rolling(
        ppp_window,
        min_periods=ppp_window,
    ).std(ddof=0)
    ppp_z = -(frame["fx"] - ppp_mean) / ppp_std.replace(0.0, np.nan)
    ppp_component = (ppp_z / 2.0).clip(-1.0, 1.0)

    short_trend, long_trend = trend_windows
    short_return = frame["fx"].pct_change(
        short_trend,
        fill_method=None,
    )
    long_return = frame["fx"].pct_change(
        long_trend,
        fill_method=None,
    )
    trend_component = 0.5 * (
        np.tanh(short_return / 0.03) + np.tanh(long_return / 0.03)
    )

    complete = (
        fresh
        & carry_component.notna()
        & ppp_component.notna()
        & trend_component.notna()
    )
    composite = (
        0.40 * carry_component.fillna(0.0)
        + 0.25 * ppp_component.fillna(0.0)
        + 0.35 * trend_component.fillna(0.0)
    )
    multiplier = (
        1.0 + 0.2 * composite
    ).clip(lower=min_mult, upper=max_mult)
    multiplier = multiplier.where(complete, 1.0)

    result = pd.DataFrame(
        {
            "multiplier": multiplier,
            "degraded": ~complete,
            "carry_z": carry_z,
            "ppp_z": ppp_z,
            "fx_trend": trend_component,
        },
        index=frame.index,
    )
    return result


def compute_qdii_fx_multiplier(
    fx_series_lagged: pd.Series | pd.DataFrame,
    us_rate_lagged: pd.Series | pd.DataFrame,
    cn_rate_lagged: pd.Series | pd.DataFrame,
    *,
    min_mult: float = 0.5,
    max_mult: float = 1.2,
) -> dict[str, object]:
    """Return the latest causal QDII multiplier and degradation status."""
    series = compute_qdii_fx_multiplier_series(
        fx_series_lagged,
        us_rate_lagged,
        cn_rate_lagged,
        min_mult=min_mult,
        max_mult=max_mult,
    )
    if series.empty:
        return {
            "multiplier": 1.0,
            "degraded": True,
            "reason": "missing_fx_or_rate_history",
            "components": {},
        }
    row = series.iloc[-1]
    degraded = bool(row["degraded"])
    return {
        "multiplier": float(row["multiplier"]),
        "degraded": degraded,
        "reason": (
            "insufficient_or_stale_fx_or_rate_history" if degraded else "ok"
        ),
        "decision_date": series.index[-1].date().isoformat(),
        "components": {
            "carry_z": (
                None if pd.isna(row["carry_z"]) else float(row["carry_z"])
            ),
            "ppp_z": None if pd.isna(row["ppp_z"]) else float(row["ppp_z"]),
            "fx_trend": (
                None if pd.isna(row["fx_trend"]) else float(row["fx_trend"])
            ),
        },
    }
