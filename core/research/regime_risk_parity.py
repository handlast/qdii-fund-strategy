"""Causal, regime-conditioned risk-parity weights for research only."""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize

RESEARCH_ONLY = True
GATE_UNLOCK = False


def _returns_frame(returns: pd.Series | pd.DataFrame) -> pd.DataFrame:
    frame = returns.to_frame("asset") if isinstance(returns, pd.Series) else returns
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise ValueError("returns must be a non-empty Series or DataFrame")
    result = frame.copy()
    result.columns = [str(column) for column in result.columns]
    result.index = pd.to_datetime(result.index, errors="coerce").normalize()
    if result.index.hasnans:
        raise ValueError("returns index contains invalid dates")
    if result.index.has_duplicates:
        raise ValueError("returns index must be unique")
    result = result.sort_index().apply(pd.to_numeric, errors="coerce")
    result = result.replace([np.inf, -np.inf], np.nan)
    return result


def _regime_series(regimes: pd.Series | pd.DataFrame) -> pd.Series:
    if isinstance(regimes, pd.DataFrame):
        if "regime" in regimes.columns:
            values = regimes["regime"]
        elif regimes.shape[1] == 1:
            values = regimes.iloc[:, 0]
        else:
            raise ValueError("regime DataFrame must contain a regime column")
    elif isinstance(regimes, pd.Series):
        values = regimes
    else:
        raise TypeError("regime_series_lagged must be a Series or DataFrame")

    result = values.copy()
    result.index = pd.to_datetime(result.index, errors="coerce").normalize()
    if result.index.hasnans:
        raise ValueError("regime index contains invalid dates")
    if result.index.has_duplicates:
        raise ValueError("regime index must be unique")
    return result.sort_index().astype("string").str.strip().str.lower()


def _project_bounded_simplex(
    preferences: np.ndarray,
    *,
    min_weight: float,
    max_weight: float,
) -> np.ndarray:
    """Project positive preferences onto a bounded simplex by bisection."""
    lower = float(np.min(preferences) - max_weight - 1.0)
    upper = float(np.max(preferences) - min_weight + 1.0)
    for _ in range(100):
        midpoint = 0.5 * (lower + upper)
        projected = np.clip(preferences - midpoint, min_weight, max_weight)
        if projected.sum() > 1.0:
            lower = midpoint
        else:
            upper = midpoint
    weights = np.clip(
        preferences - 0.5 * (lower + upper),
        min_weight,
        max_weight,
    )
    # The bisection already enforces sum(weights) == 1.  Re-normalising here
    # could move a clipped component outside [min_weight, max_weight].
    return weights


def _covariance_risk_budget_weights(
    sample: pd.DataFrame,
    *,
    min_weight: float,
    max_weight: float,
) -> np.ndarray:
    observations = sample.dropna(how="any")
    if len(observations) < max(2, observations.shape[1] + 1):
        return np.full(observations.shape[1], 1.0 / observations.shape[1])

    covariance = np.cov(observations.to_numpy(dtype=float), rowvar=False, ddof=1)
    variances = np.diag(covariance)
    if not np.isfinite(covariance).all() or (variances <= 1e-18).any():
        return np.full(observations.shape[1], 1.0 / observations.shape[1])

    # Correlation scaling leaves equal-risk-contribution weights unchanged but
    # improves numerical conditioning when assets have very different ranges.
    volatility = np.sqrt(variances)
    correlation = covariance / np.outer(volatility, volatility)
    count = observations.shape[1]
    inverse_volatility = 1.0 / volatility
    initial = _project_bounded_simplex(
        inverse_volatility / inverse_volatility.sum(),
        min_weight=min_weight,
        max_weight=max_weight,
    )

    def risk_contribution_error(weights: np.ndarray) -> float:
        covariance_weights = correlation @ weights
        variance = max(float(weights @ covariance_weights), 1e-18)
        contributions = weights * covariance_weights / variance
        return float(np.sum((contributions - 1.0 / count) ** 2))

    solution = minimize(
        risk_contribution_error,
        initial,
        method="SLSQP",
        bounds=[(min_weight, max_weight)] * count,
        constraints={"type": "eq", "fun": lambda weights: weights.sum() - 1.0},
        options={"ftol": 1e-12, "maxiter": 250},
    )
    candidate = solution.x if solution.success and np.isfinite(solution.x).all() else initial
    # Projection removes solver-scale numerical drift while preserving the
    # long-only box and fully invested constraints.
    return _project_bounded_simplex(
        np.asarray(candidate, dtype=float),
        min_weight=min_weight,
        max_weight=max_weight,
    )


def compute_regime_risk_parity_weights(
    returns_lagged: pd.Series | pd.DataFrame,
    regime_series_lagged: pd.Series | pd.DataFrame,
    *,
    min_weight: float = 0.05,
    max_weight: float = 0.50,
    deadband: float = 0.03,
    window: int = 60,
    min_state_samples: int = 20,
) -> pd.DataFrame:
    """Return daily causal covariance-aware equal-risk-contribution weights.

    The function accepts end-of-day observations stamped at ``t`` and shifts
    all inputs once internally.  A row at ``t`` therefore uses returns and a
    known regime no later than ``t-1``.  It prefers complete observations from
    the currently known regime and falls back to the latest ``window`` rows.
    The deterministic bounded optimizer uses the full sample covariance, so
    cross-asset co-movement changes risk contributions rather than only the
    asset-level volatility ranking. Missing or short history returns bounded
    equal risk budgets.
    """
    if not (np.isfinite(min_weight) and np.isfinite(max_weight)):
        raise ValueError("weight bounds must be finite")
    if not 0.0 <= min_weight <= max_weight <= 1.0:
        raise ValueError("weight bounds must be ordered within [0, 1]")
    if not np.isfinite(deadband) or deadband < 0.0:
        raise ValueError("deadband must be finite and non-negative")
    if window < 2 or min_state_samples < 2:
        raise ValueError("window and min_state_samples must be at least two")

    returns = _returns_frame(returns_lagged)
    count = returns.shape[1]
    if count * min_weight > 1.0 + 1e-12 or count * max_weight < 1.0 - 1e-12:
        raise ValueError("weight bounds are infeasible for the asset count")

    regimes = _regime_series(regime_series_lagged)
    aligned_regimes = regimes.reindex(returns.index).ffill()
    lagged_returns = returns.shift(1)
    lagged_regimes = aligned_regimes.shift(1)

    equal = np.full(count, 1.0 / count)
    previous = equal.copy()
    rows: list[np.ndarray] = []
    for row_number in range(len(returns)):
        history = lagged_returns.iloc[: row_number + 1]
        state = lagged_regimes.iloc[row_number]
        same_state = pd.Series(False, index=history.index)
        if pd.notna(state) and str(state).strip():
            same_state = lagged_regimes.iloc[: row_number + 1].eq(state)
        sample = history.loc[same_state].dropna(how="any")
        if len(sample) < min_state_samples:
            sample = history.tail(window).dropna(how="any")

        candidate = _covariance_risk_budget_weights(
            sample,
            min_weight=min_weight,
            max_weight=max_weight,
        )
        turnover = 0.5 * float(np.abs(candidate - previous).sum())
        if turnover >= deadband:
            previous = candidate
        rows.append(previous.copy())

    return pd.DataFrame(rows, index=returns.index, columns=returns.columns)
