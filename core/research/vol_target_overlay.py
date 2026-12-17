"""Defensive volatility targeting and low-volatility signal gating."""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

RESEARCH_ONLY = True
GATE_UNLOCK = False
BOND_CODE = "511010"
CASH_CODE = "CASH"


def _validated_weights(weights: Mapping[str, float]) -> dict[str, float]:
    result = {str(code): float(value) for code, value in weights.items()}
    if any(not np.isfinite(value) or value < 0.0 for value in result.values()):
        raise ValueError("weights must be finite and non-negative")
    if not np.isclose(sum(result.values()), 1.0, atol=1e-9):
        raise ValueError("weights must sum to one")
    return result


def _last_lagged_realized_vol(
    portfolio_returns_lagged: pd.Series | np.ndarray,
    window: int,
) -> float:
    returns = pd.Series(
        pd.to_numeric(portfolio_returns_lagged, errors="coerce")
    ).sort_index()
    if returns.index.has_duplicates:
        raise ValueError("return indices must be unique")
    shifted = returns.shift(1)
    realized = shifted.rolling(window, min_periods=window).std(ddof=1) * np.sqrt(252)
    if realized.empty or pd.isna(realized.iloc[-1]):
        return float("nan")
    return float(realized.iloc[-1])


def apply_vol_target_overlay(
    weights: Mapping[str, float],
    portfolio_returns_lagged: pd.Series | np.ndarray,
    target_vol: float = 0.10,
    window: int = 60,
    deadband: float = 0.05,
    max_leverage: float = 1.0,
) -> dict[str, float]:
    """Scale only non-bond equity exposure down when realized vol breaches."""
    if target_vol <= 0.0 or not np.isfinite(target_vol):
        raise ValueError("target_vol must be finite and positive")
    if window < 2:
        raise ValueError("window must be at least two")
    if deadband < 0.0 or not np.isfinite(deadband):
        raise ValueError("deadband must be finite and non-negative")
    if not np.isfinite(max_leverage) or max_leverage < 0.0:
        raise ValueError("max_leverage must be finite and non-negative")

    base = _validated_weights(weights)
    realized = _last_lagged_realized_vol(portfolio_returns_lagged, window)
    if pd.isna(realized) or realized <= target_vol * (1.0 + deadband):
        return base

    effective_cap = min(float(max_leverage), 1.0)
    scale = min(effective_cap, target_vol / realized)
    scale = max(min(scale, 1.0), 0.0)
    defensive_codes = {BOND_CODE, CASH_CODE}
    equity_codes = [code for code in base if code not in defensive_codes]
    equity_total = sum(base[code] for code in equity_codes)
    reduction = equity_total * (1.0 - scale)
    adjusted = base.copy()
    for code in equity_codes:
        adjusted[code] *= scale

    destination = BOND_CODE if BOND_CODE in adjusted else CASH_CODE
    adjusted[destination] = adjusted.get(destination, 0.0) + reduction
    total = sum(adjusted.values())
    return {code: value / total for code, value in adjusted.items()}


def low_vol_signal_gate(
    realized_vol_lagged: pd.Series | float,
    vol_threshold: float,
) -> pd.Series | bool:
    """Return true only when lagged realized volatility is safely below limit.

    For an indexed series, the observation at ``t`` is shifted so a gate stamped
    at ``t`` uses volatility through ``t-1``. Missing observations fail closed.
    """
    if vol_threshold <= 0.0 or not np.isfinite(vol_threshold):
        raise ValueError("vol_threshold must be finite and positive")
    if np.isscalar(realized_vol_lagged):
        value = float(realized_vol_lagged)
        return bool(np.isfinite(value) and value <= vol_threshold)

    series = pd.Series(realized_vol_lagged, dtype=float).sort_index()
    if series.index.has_duplicates:
        raise ValueError("volatility indices must be unique")
    shifted = series.shift(1)
    return shifted.notna() & shifted.le(vol_threshold)


def apply_low_vol_signal_gate(
    static_weights: Mapping[str, float],
    aggressive_weights: Mapping[str, float],
    realized_vol_lagged: pd.Series | float,
    vol_threshold: float,
) -> dict[str, float]:
    """Use static B2 whenever the low-vol gate is closed."""
    gate = low_vol_signal_gate(realized_vol_lagged, vol_threshold)
    if isinstance(gate, pd.Series):
        allowed = bool(gate.iloc[-1]) if not gate.empty else False
    else:
        allowed = gate
    selected = aggressive_weights if allowed else static_weights
    return _validated_weights(selected)
