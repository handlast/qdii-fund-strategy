"""Deterministic causal minimum-CVaR allocation for research only."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import numpy as np
import pandas as pd
from scipy.optimize import linprog

RESEARCH_ONLY = True
GATE_UNLOCK = False


def _returns_frame(returns: pd.Series | pd.DataFrame) -> pd.DataFrame:
    frame = returns.to_frame("asset") if isinstance(returns, pd.Series) else returns
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise ValueError("returns must be a non-empty Series or DataFrame")
    result = frame.copy()
    result.columns = [str(column) for column in result.columns]
    result.index = pd.to_datetime(result.index, errors="coerce").normalize()
    if result.index.hasnans or result.index.has_duplicates:
        raise ValueError("returns index must contain unique valid dates")
    return (
        result.sort_index()
        .apply(pd.to_numeric, errors="coerce")
        .replace([np.inf, -np.inf], np.nan)
    )


def _previous_weights(
    columns: pd.Index,
    prev_weights: Mapping[str, float] | Sequence[float] | None,
) -> np.ndarray:
    if prev_weights is None:
        return np.full(len(columns), 1.0 / len(columns))
    if isinstance(prev_weights, Mapping):
        raw = np.array(
            [float(prev_weights.get(str(code), 0.0)) for code in columns],
            dtype=float,
        )
    else:
        raw = np.asarray(prev_weights, dtype=float)
    if raw.shape != (len(columns),):
        raise ValueError("prev_weights has the wrong number of assets")
    if not np.isfinite(raw).all() or (raw < 0.0).any():
        raise ValueError("prev_weights must be finite and non-negative")
    if not np.isclose(raw.sum(), 1.0, atol=1e-9):
        raise ValueError("prev_weights must sum to one")
    return raw


def _bounded_equal_weights(
    count: int,
    lower: float,
    upper: float,
) -> np.ndarray:
    if count * lower > 1.0 + 1e-12 or count * upper < 1.0 - 1e-12:
        raise ValueError("bounds are infeasible for the asset count")
    equal = np.full(count, 1.0 / count)
    if ((equal >= lower) & (equal <= upper)).all():
        return equal
    preferences = np.ones(count, dtype=float)
    search_lower = float(np.min(preferences) - upper - 1.0)
    search_upper = float(np.max(preferences) - lower + 1.0)
    for _ in range(100):
        midpoint = 0.5 * (search_lower + search_upper)
        candidate = np.clip(preferences - midpoint, lower, upper)
        if candidate.sum() > 1.0:
            search_lower = midpoint
        else:
            search_upper = midpoint
    candidate = np.clip(
        preferences - 0.5 * (search_lower + search_upper),
        lower,
        upper,
    )
    return candidate / candidate.sum()


def _portfolio_cvar(returns: np.ndarray, weights: np.ndarray, alpha: float) -> float:
    losses = -(returns @ weights)
    order = np.argsort(losses, kind="stable")
    tail_count = max(1, int(np.ceil((1.0 - alpha) * len(losses))))
    return float(np.mean(losses[order[-tail_count:]]))


def compute_min_cvar_weights(
    returns_lagged: pd.Series | pd.DataFrame,
    *,
    alpha: float = 0.95,
    bounds: tuple[float, float] = (0.10, 0.50),
    prev_weights: Mapping[str, float] | Sequence[float] | None = None,
    turnover_penalty: float = 0.002,
    window: int = 120,
    as_of: pd.Timestamp | str | None = None,
) -> dict[str, float]:
    """Minimise historical left-tail CVaR after a mandatory one-day shift.

    Rockafellar-Uryasev linearisation gives a deterministic convex program.
    L1 turnover is added with a linear auxiliary variable.  Incomplete or
    short history safely returns the previous valid weights or bounded equal
    weights.
    """
    if not np.isfinite(alpha) or not 0.0 < alpha < 1.0:
        raise ValueError("alpha must be strictly between zero and one")
    if (
        len(bounds) != 2
        or not np.isfinite(bounds).all()
        or not 0.0 <= bounds[0] <= bounds[1] <= 1.0
    ):
        raise ValueError("bounds must be an ordered tuple within [0, 1]")
    if not np.isfinite(turnover_penalty) or turnover_penalty < 0.0:
        raise ValueError("turnover_penalty must be finite and non-negative")
    if window < 2:
        raise ValueError("window must be at least two")

    returns = _returns_frame(returns_lagged)
    if as_of is not None:
        decision_date = pd.to_datetime(as_of, errors="raise").normalize()
        returns = returns.loc[returns.index <= decision_date]
        if returns.empty:
            return {}
    columns = returns.columns
    count = len(columns)
    lower, upper = map(float, bounds)
    fallback = _bounded_equal_weights(count, lower, upper)
    previous = _previous_weights(columns, prev_weights)
    if (
        (previous >= lower - 1e-12).all()
        and (previous <= upper + 1e-12).all()
    ):
        fallback = previous

    sample = returns.shift(1).tail(window).dropna(how="any")
    if len(sample) < max(2, count + 1):
        return {
            str(code): float(weight)
            for code, weight in zip(columns, fallback, strict=True)
        }

    observations = sample.to_numpy(dtype=float)
    observation_count = len(observations)
    variable_count = count + 1 + observation_count + count
    w = slice(0, count)
    var = count
    u = slice(count + 1, count + 1 + observation_count)
    turnover = slice(count + 1 + observation_count, variable_count)
    objective = np.zeros(variable_count, dtype=float)
    objective[var] = 1.0
    objective[u] = 1.0 / ((1.0 - alpha) * observation_count)
    objective[turnover] = turnover_penalty

    inequality = np.zeros((observation_count + 2 * count, variable_count))
    for row in range(observation_count):
        inequality[row, w] = -observations[row]
        inequality[row, var] = -1.0
        inequality[row, count + 1 + row] = -1.0
    for asset in range(count):
        row = observation_count + asset
        inequality[row, asset] = 1.0
        inequality[row, count + 1 + observation_count + asset] = -1.0
        row = observation_count + count + asset
        inequality[row, asset] = -1.0
        inequality[row, count + 1 + observation_count + asset] = -1.0

    inequality_rhs = np.concatenate(
        [
            np.zeros(observation_count),
            previous,
            -previous,
        ]
    )
    equality = np.zeros((1, variable_count))
    equality[0, w] = 1.0
    equality_rhs = np.array([1.0])
    variable_bounds = (
        [(lower, upper) for _ in range(count)]
        + [(None, None)]
        + [(0.0, None) for _ in range(observation_count)]
        + [(0.0, None) for _ in range(count)]
    )
    solution = linprog(
        objective,
        A_ub=inequality,
        b_ub=inequality_rhs,
        A_eq=equality,
        b_eq=equality_rhs,
        bounds=variable_bounds,
        method="highs",
        options={"presolve": True},
    )
    if not solution.success or not np.isfinite(solution.x).all():
        weights = fallback
    else:
        weights = solution.x[w]
        weights = np.clip(weights, lower, upper)
        weights = weights / weights.sum()

    return {
        str(code): float(weight)
        for code, weight in zip(columns, weights, strict=True)
    }


def portfolio_cvar_95(
    returns_lagged: pd.Series | pd.DataFrame,
    weights: Mapping[str, float] | Sequence[float],
    *,
    alpha: float = 0.95,
    window: int = 120,
) -> float:
    """Return the empirical shifted-window portfolio Expected Shortfall."""
    returns = _returns_frame(returns_lagged)
    weight_array = _previous_weights(returns.columns, weights)
    sample = returns.shift(1).tail(window).dropna(how="any")
    if len(sample) < 2:
        return 0.0
    return _portfolio_cvar(sample.to_numpy(dtype=float), weight_array, alpha)
