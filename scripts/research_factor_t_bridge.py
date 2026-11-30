"""Research-only NAV factor -> T trading bridge.

This module is deliberately outside the production strategy path.  It keeps
the research contract explicit:

* factor observations use only NAV values strictly before ``signal_date``;
* factor selection, robust transforms, and the percentile reference are fit
  inside each training window;
* orders are delegated to ``core.trading.run_t_trading``;
* cohort failures are reported without attempting a backtest.

The default CLI writes only to ``D:\\tmp``.  It never unlocks a Gate, changes
the daily strategy, or writes ``data/**``/``results/**``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import OrderedDict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.backtest.canonical import canonical_json_sha256
from core.data_fetcher import load_nav_csv_with_metadata
from core.factor_utils import _hurst_dfa, compute_nav_factors
from core.interface_observations import (
    INTERFACE_EXPLICIT_OBSERVED,
    INTERFACE_NOT_OBSERVED,
    UNKNOWN as INTERFACE_UNKNOWN,
    extract_observation_records,
    parse_observation_date,
    valid_sha256,
)
from core.metrics import (
    DEFAULT_RETURN_BASIS,
    DEFAULT_RESEARCH_INPUT_LANE,
    MIN_INTERFACE_OBSERVATIONS,
    NavBasisError,
    NAV_SOURCE_METADATA_FIELDS,
    RESEARCH_INPUT_LANES,
    load_nav_source_metadata,
    validate_interface_observed_research_contract,
)
from core.trading.engine import DayResult, load_fund_nav, run_t_trading
from scripts.check_nav_basis_coverage import (
    DEFAULT_FUNDS_UNIVERSE_PATH,
    DEFAULT_MANIFEST_PATH,
    DEFAULT_NAV_DIR,
    build_coverage_rows,
)


# Keep this list aligned with the 30 values returned by compute_nav_factors.
NAV_FACTOR_NAMES: tuple[str, ...] = (
    "sharpe",
    "sortino",
    "calmar",
    "max_dd",
    "volatility",
    "ann_ret",
    "mom_1m",
    "mom_3m",
    "mom_6m",
    "mom_12m",
    "mom_weighted",
    "vol_adj_mom",
    "pain_index",
    "recovery_speed",
    "dd_frequency",
    "ulcer_index",
    "max_streak",
    "consistency",
    "skewness",
    "omega_ratio",
    "tail_ratio",
    "hit_rate",
    "max_dd_duration",
    "return_autocorr",
    "hurst",
    "rolling_calmar_2y",
    "avg_monthly_ret",
    "positive_month_pct",
    "downside_vol_ratio",
    "gain_loss_ratio",
)
COST_SCENARIO_NAMES: tuple[str, ...] = ("zero", "base", "stress")

# A short alias is useful to callers that use the existing scripts' naming.
FACTOR_NAMES = NAV_FACTOR_NAMES

RESEARCH_GATE_SNAPSHOT: dict[str, object] = {
    "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
    "gate_unlock": False,
    "research_only": True,
    "optimization_allowed": False,
    "shadow_allowed": False,
    "production_allowed": False,
}

DEFAULT_OUT_DIR = Path("D:/tmp/research_factor_t_bridge")
DEFAULT_T_BUY_SCORE = 35.0
DEFAULT_T_SELL_SCORE = 65.0
FACTOR_BUY_PERCENTILES: tuple[float, ...] = (20.0, 25.0, 30.0, 35.0, 40.0)
FACTOR_SELL_PERCENTILES: tuple[float, ...] = (60.0, 65.0, 70.0, 75.0, 80.0)
DEFAULT_COST_BPS = 20.0
DEFAULT_STRESS_COST_BPS = 50.0
MIN_COHORT_SIZE = 50
MIN_COHORT_OBSERVATIONS = 1_260
NEXT_OBSERVATION_ASSUMPTION = (
    "next_available_unit_nav_after_signal_date; publication timing UNKNOWN"
)
RESEARCH_SOURCE_METADATA_FIELDS: tuple[str, ...] = (
    "source_id",
    "source_family",
    "source_version",
    "currency",
    "timezone",
    "date_semantics",
    "license_status",
)


@dataclass(frozen=True)
class BridgeConfig:
    """Frozen research parameters; no final holdout tuning is permitted."""

    train_days: int = 252
    test_days: int = 63
    step_days: int = 63
    forward_days: int = 20
    top_k_factors: int = 4
    selection_metric: str = "icir"
    holdout_fraction: float = 0.20
    min_ic_dates: int = 3
    min_cross_section: int = 3
    min_oos_windows: int = 8
    t_buy_score: float = DEFAULT_T_BUY_SCORE
    t_sell_score: float = DEFAULT_T_SELL_SCORE
    factor_buy_max: float = DEFAULT_T_BUY_SCORE
    factor_sell_min: float = DEFAULT_T_SELL_SCORE
    initial_cash: float = 100_000.0
    base_buy_amount: float = 10.0
    cost_bps: float = DEFAULT_COST_BPS
    stress_cost_bps: float = DEFAULT_STRESS_COST_BPS
    required_cohort_size: int = MIN_COHORT_SIZE
    minimum_history_years: int = 5
    minimum_observations: int = MIN_COHORT_OBSERVATIONS
    return_basis: str = "unit_nav_unadjusted_research_only"
    research_input_lane: str = DEFAULT_RESEARCH_INPUT_LANE

    def __post_init__(self) -> None:
        if self.train_days <= 0 or self.test_days <= 0 or self.step_days <= 0:
            raise ValueError("train_days, test_days, and step_days must be positive")
        if self.forward_days <= 0 or self.top_k_factors <= 0:
            raise ValueError("forward_days and top_k_factors must be positive")
        if self.selection_metric not in {"icir", "mean_ic"}:
            raise ValueError("selection_metric must be 'icir' or 'mean_ic'")
        if not 0 < self.holdout_fraction < 1:
            raise ValueError("holdout_fraction must be between zero and one")
        if self.t_buy_score >= self.t_sell_score:
            raise ValueError("T buy threshold must be below T sell threshold")
        if not 0.0 <= self.factor_buy_max < self.factor_sell_min <= 100.0:
            raise ValueError("factor buy threshold must be below factor sell threshold")
        if self.required_cohort_size <= 0:
            raise ValueError("required_cohort_size must be positive")
        if self.minimum_observations <= 0:
            raise ValueError("minimum_observations must be positive")
        if self.research_input_lane not in RESEARCH_INPUT_LANES:
            raise ValueError(
                "research_input_lane must be one of "
                f"{sorted(RESEARCH_INPUT_LANES)}"
            )


@dataclass(frozen=True)
class WalkForwardFold:
    fold_id: str
    train_dates: tuple[str, ...]
    test_dates: tuple[str, ...]
    holdout: bool = False

    @property
    def train_start(self) -> str:
        return self.train_dates[0]

    @property
    def train_end_exclusive(self) -> str:
        return self.test_dates[0]

    @property
    def test_start(self) -> str:
        return self.test_dates[0]

    @property
    def test_end(self) -> str:
        return self.test_dates[-1]


@dataclass(frozen=True)
class FactorTransform:
    """Training-only robust distribution parameters for one factor."""

    center: float
    scale: float
    q_low: float
    q_high: float

    def transform(self, value: float) -> float:
        if not math.isfinite(float(value)):
            return math.nan
        clipped = min(max(float(value), self.q_low), self.q_high)
        return (clipped - self.center) / self.scale


@dataclass(frozen=True)
class FactorStat:
    factor: str
    mean_ic: float
    ic_std: float
    icir: float
    n_dates: int
    n_observations: int


@dataclass(frozen=True)
class FactorModel:
    weights: dict[str, float]
    transforms: dict[str, FactorTransform]
    stats: tuple[FactorStat, ...]
    train_score_distribution: tuple[float, ...]
    train_start: str
    train_end_exclusive: str

    @property
    def model_id(self) -> str:
        """Stable identifier for this frozen model and its training data."""
        return factor_model_id(self)

    def score(self, factors: Mapping[str, object]) -> float | None:
        weighted = 0.0
        available_weight = 0.0
        for factor, weight in self.weights.items():
            raw = factors.get(factor)
            if raw is None:
                continue
            try:
                value = float(raw)
            except (TypeError, ValueError):
                continue
            transformed = self.transforms[factor].transform(value)
            if not math.isfinite(transformed):
                continue
            weighted += transformed * weight
            available_weight += abs(weight)
        if available_weight <= 0:
            return None
        # Missing factors are rescaled to the same total weight.  The fit and
        # test paths use the same rule, so missing NAV cannot create a hidden
        # score shift.
        total_weight = sum(abs(weight) for weight in self.weights.values())
        return float(weighted * total_weight / available_weight)


def factor_model_id(model: FactorModel) -> str:
    """Return a deterministic ID for a frozen factor model."""
    payload = {
        "weights": model.weights,
        "transforms": {
            factor: asdict(transform)
            for factor, transform in sorted(model.transforms.items())
        },
        "stats": [asdict(stat) for stat in model.stats],
        "train_score_distribution": list(model.train_score_distribution),
        "train_start": model.train_start,
        "train_end_exclusive": model.train_end_exclusive,
    }
    return f"factor_t_v1_{canonical_json_sha256(payload)[:16]}"


def _finite(value: object) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _date_strings(values: Sequence[object] | pd.Index) -> tuple[str, ...]:
    parsed = pd.to_datetime(list(values), errors="coerce")
    parsed = pd.DatetimeIndex(parsed).dropna().normalize().unique().sort_values()
    return tuple(value.strftime("%Y-%m-%d") for value in parsed)


def _select_nav_column(frame: pd.DataFrame) -> str:
    attrs = frame.attrs if isinstance(frame.attrs, dict) else {}
    selection = attrs.get("return_nav_selection") or {}
    selected = str(selection.get("selected_column") or "").strip()
    if selected and selected in frame.columns:
        return selected

    basis = str(
        selection.get("return_basis")
        or attrs.get("return_basis")
        or attrs.get("return_basis_candidate")
        or ""
    ).strip()
    if basis in {"adjusted_nav", "adjusted_nav_research_candidate"} and "adjusted_nav" in frame:
        return "adjusted_nav"
    if basis in {"acc_nav", "acc_nav_research_only"} and "acc_nav" in frame:
        return "acc_nav"
    if basis in {
        "unit_nav",
        "unit_nav_unadjusted",
        "unit_nav_unadjusted_research_only",
        "nav",
        "",
    }:
        if "unit_nav" in frame and not ({"adjusted_nav", "acc_nav"} & set(frame.columns)):
            return "unit_nav"
        if "nav" in frame:
            return "nav"

    candidates = [column for column in ("adjusted_nav", "acc_nav", "unit_nav", "nav") if column in frame]
    if len(candidates) == 1:
        return candidates[0]
    raise ValueError(
        "NAV frame needs explicit return_nav_selection when multiple NAV bases are present"
    )


def normalize_nav_series(frame: pd.Series | pd.DataFrame) -> pd.Series:
    """Return a strict, positive, date-indexed NAV series.

    This helper accepts the small ``date/nav`` test fixture shape and the
    metadata-bearing frames returned by ``load_fund_nav``.  It never treats
    ``acc_nav`` as ``adjusted_nav``.
    """

    if isinstance(frame, pd.Series):
        source_attrs = dict(frame.attrs if isinstance(frame.attrs, dict) else {})
        dates = pd.to_datetime(frame.index, errors="coerce")
        values = pd.to_numeric(frame, errors="coerce")
    elif isinstance(frame, pd.DataFrame):
        source_attrs = dict(frame.attrs if isinstance(frame.attrs, dict) else {})
        if "date" in frame.columns:
            dates = pd.to_datetime(frame["date"], errors="coerce")
        else:
            dates = pd.to_datetime(frame.index, errors="coerce")
        values = pd.to_numeric(frame[_select_nav_column(frame)], errors="coerce")
    else:
        raise TypeError("NAV input must be a pandas Series or DataFrame")

    # Drop the original index alignment/name before building the temporary
    # frame; a Series whose index is named ``date`` would otherwise make the
    # ``date`` column ambiguous to pandas sort_values.
    clean = pd.DataFrame(
        {"date": np.asarray(dates), "nav": np.asarray(values, dtype=float)}
    ).dropna()
    clean["date"] = clean["date"].dt.normalize()
    clean = clean.sort_values("date")
    if clean["date"].duplicated().any():
        raise ValueError("NAV dates must be unique")
    if (clean["nav"] <= 0).any() or not np.isfinite(clean["nav"].to_numpy(dtype=float)).all():
        raise ValueError("NAV values must be finite and positive")
    normalized = pd.Series(
        clean["nav"].to_numpy(dtype=float),
        index=pd.DatetimeIndex(clean["date"]),
        name="nav",
    )
    normalized.attrs.update(source_attrs)
    return normalized


def normalize_nav_data(
    nav_data: Mapping[str, pd.Series | pd.DataFrame],
) -> dict[str, pd.Series]:
    return {
        str(code): normalize_nav_series(nav_data[code])
        for code in sorted(nav_data, key=str)
    }


def visible_nav(nav: pd.Series, signal_date: object) -> pd.Series:
    """NAV visible before a signal; the signal-date NAV is excluded."""

    return nav[nav.index < pd.Timestamp(signal_date).normalize()]


def _visible_prefix_values(nav: pd.Series, signal_date: object) -> np.ndarray:
    """Return the strict pre-signal NAV prefix for internal hot paths."""

    signal = pd.Timestamp(signal_date).normalize()
    stop = int(nav.index.searchsorted(signal, side="left"))
    return nav.to_numpy(dtype=float)[:stop]


def compute_visible_factors(
    nav: pd.Series,
    signal_date: object,
    *,
    min_nav: int = 252,
) -> dict[str, float]:
    """Compute the 30 NAV factors using only pre-signal observations."""

    visible_values = _visible_prefix_values(nav, signal_date)
    finite_values = visible_values[np.isfinite(visible_values)]
    hurst_value = None
    if len(finite_values) >= min_nav:
        returns = np.diff(finite_values) / np.clip(finite_values[:-1], 1e-10, None)
        hurst_value = _hurst_dfa(returns)
    factors = compute_nav_factors(
        visible_values,
        min_nav=min_nav,
        hurst_value=hurst_value,
    )
    return {name: float(factors[name]) for name in NAV_FACTOR_NAMES if name in factors and _finite(factors[name])}


class FactorSnapshotCache:
    """Run-scoped per-fund LRU for complete pre-signal factor snapshots."""

    def __init__(self, capacity: int) -> None:
        if capacity <= 0:
            raise ValueError("factor snapshot cache capacity must be positive")
        self.capacity = int(capacity)
        self.hits = 0
        self.misses = 0
        self._entries: dict[
            str,
            OrderedDict[tuple[str, pd.Timestamp, int], dict[str, float]],
        ] = {}

    def get(
        self,
        fund_code: object,
        nav: pd.Series,
        signal_date: object,
        *,
        min_nav: int = 252,
    ) -> dict[str, float]:
        code = str(fund_code)
        normalized_date = pd.Timestamp(signal_date).normalize()
        key = (code, normalized_date, int(min_nav))
        entries = self._entries.setdefault(code, OrderedDict())
        cached = entries.pop(key, None)
        if cached is not None:
            self.hits += 1
            entries[key] = cached
            return cached

        self.misses += 1
        # Store empty snapshots too: insufficient history is a valid result.
        snapshot = compute_visible_factors(nav, normalized_date, min_nav=min_nav)
        entries[key] = snapshot
        while len(entries) > self.capacity:
            entries.popitem(last=False)
        return snapshot


def _forward_return(
    nav: pd.Series,
    signal_date: object,
    horizon: int,
    *,
    cutoff_exclusive: object | None = None,
) -> float | None:
    """Return from the last visible NAV to the horizon-th future NAV.

    ``cutoff_exclusive`` prevents the last training observations from using
    outcomes that would only be known after the walk-forward split.
    """

    signal = pd.Timestamp(signal_date).normalize()
    index = nav.index
    visible_stop = int(index.searchsorted(signal, side="left"))
    future_start = int(index.searchsorted(signal, side="right"))
    future_end = len(nav)
    if cutoff_exclusive is not None:
        cutoff = pd.Timestamp(cutoff_exclusive).normalize()
        future_end = int(index.searchsorted(cutoff, side="left"))
    if visible_stop <= 0 or future_end - future_start < horizon:
        return None
    values = nav.to_numpy(dtype=float)
    base = float(values[visible_stop - 1])
    end = float(values[future_start + horizon - 1])
    if base <= 0 or not _finite(end):
        return None
    return end / base - 1.0


def build_training_observations(
    nav_data: Mapping[str, pd.Series | pd.DataFrame],
    train_dates: Sequence[object],
    train_end_exclusive: object,
    *,
    forward_days: int = 20,
    min_nav: int = 252,
    cache: FactorSnapshotCache | None = None,
    normalized_nav_data: Mapping[str, pd.Series] | None = None,
) -> pd.DataFrame:
    """Build factor/forward-return rows without crossing the train cutoff."""

    series_by_code = (
        normalized_nav_data
        if normalized_nav_data is not None
        else normalize_nav_data(nav_data)
    )
    cutoff = pd.Timestamp(train_end_exclusive).normalize()
    rows: list[dict[str, object]] = []
    for date_value in _date_strings(train_dates):
        signal_date = pd.Timestamp(date_value)
        if signal_date >= cutoff:
            continue
        for code, nav in series_by_code.items():
            factors = (
                cache.get(code, nav, signal_date, min_nav=min_nav)
                if cache is not None
                else compute_visible_factors(nav, signal_date, min_nav=min_nav)
            )
            forward = _forward_return(
                nav,
                signal_date,
                forward_days,
                cutoff_exclusive=cutoff,
            )
            if not factors or forward is None:
                continue
            row: dict[str, object] = {
                "date": date_value,
                "code": code,
                "forward_return": float(forward),
            }
            row.update(factors)
            rows.append(row)
    columns = ["date", "code", "forward_return", *NAV_FACTOR_NAMES]
    return pd.DataFrame(rows, columns=columns)


def _rank_average(values: object) -> np.ndarray:
    array = np.asarray(values, dtype=float).reshape(-1)
    if array.size == 0 or np.isnan(array).any():
        return np.full(array.shape, np.nan, dtype=float)
    order = np.argsort(array, kind="mergesort")
    ordered = array[order]
    starts = np.flatnonzero(np.r_[True, ordered[1:] != ordered[:-1]])
    ends = np.r_[starts[1:], array.size]
    average_ranks = (starts + 1 + ends) / 2.0
    ranked = np.empty(array.size, dtype=float)
    ranked[order] = np.repeat(average_ranks, ends - starts)
    return ranked


def _spearman(values: pd.Series, target: pd.Series) -> float | None:
    ranked_values = _rank_average(values)
    ranked_target = _rank_average(target)
    if len(ranked_values) < 2 or not np.isfinite(ranked_values).all() or not np.isfinite(ranked_target).all():
        return None
    centered_values = ranked_values - np.mean(ranked_values)
    centered_target = ranked_target - np.mean(ranked_target)
    denominator = float(
        np.sqrt(np.dot(centered_values, centered_values) * np.dot(centered_target, centered_target))
    )
    if denominator <= 0:
        return None
    correlation = float(np.dot(centered_values, centered_target) / denominator)
    return correlation if _finite(correlation) else None


def _factor_stats(
    observations: pd.DataFrame,
    *,
    min_ic_dates: int,
    min_cross_section: int,
) -> list[FactorStat]:
    stats: list[FactorStat] = []
    if observations.empty:
        return stats
    factors = [factor for factor in NAV_FACTOR_NAMES if factor in observations]
    if not factors:
        return stats
    valid = observations[["date", "forward_return", *factors]].copy().reset_index(drop=True)
    for column in ["forward_return", *factors]:
        valid[column] = pd.to_numeric(valid[column], errors="coerce")
    numeric = valid[["forward_return", *factors]].to_numpy(dtype=float, copy=True)
    numeric[~np.isfinite(numeric)] = np.nan
    date_groups = tuple(
        np.asarray(indices, dtype=np.intp)
        for indices in valid.groupby("date", sort=True).indices.values()
    )
    forward_returns = numeric[:, 0]
    factor_values = numeric[:, 1:]
    for factor_index, factor in enumerate(factors):
        ics: list[float] = []
        n_observations = 0
        for indices in date_groups:
            targets = forward_returns[indices]
            values = factor_values[indices, factor_index]
            mask = np.isfinite(targets) & np.isfinite(values)
            valid_count = int(np.count_nonzero(mask))
            if valid_count < min_cross_section:
                continue
            ic = _spearman(values[mask], targets[mask])
            if ic is not None:
                ics.append(ic)
                n_observations += valid_count
        if len(ics) < min_ic_dates:
            continue
        mean_ic = float(np.mean(ics))
        ic_std = float(np.std(ics, ddof=1)) if len(ics) > 1 else 0.0
        # A constant non-zero IC is stable, but infinity is not a useful
        # serialized ranking value.  Its finite sentinel keeps selection
        # deterministic while retaining the strong signal.
        icir = mean_ic / ic_std if ic_std > 1e-12 else (100.0 if mean_ic > 0 else -100.0)
        stats.append(
            FactorStat(
                factor=factor,
                mean_ic=mean_ic,
                ic_std=ic_std,
                icir=float(icir),
                n_dates=len(ics),
                n_observations=n_observations,
            )
        )
    return stats


def _fit_transform(values: pd.Series) -> FactorTransform | None:
    numeric = pd.to_numeric(values, errors="coerce").replace([np.inf, -np.inf], np.nan).dropna()
    if numeric.empty:
        return None
    array = numeric.to_numpy(dtype=float)
    center = float(np.median(array))
    mad = float(np.median(np.abs(array - center)))
    scale = 1.4826 * mad
    if scale <= 1e-12:
        scale = float(np.std(array, ddof=1)) if len(array) > 1 else 0.0
    if scale <= 1e-12 or not _finite(scale):
        scale = 1.0
    q_low, q_high = (float(value) for value in np.quantile(array, [0.05, 0.95]))
    if q_high <= q_low:
        q_low, q_high = center - scale, center + scale
    return FactorTransform(center=center, scale=scale, q_low=q_low, q_high=q_high)


def fit_factor_model(
    observations: pd.DataFrame,
    *,
    train_start: object,
    train_end_exclusive: object,
    top_k_factors: int = 4,
    min_ic_dates: int = 3,
    min_cross_section: int = 3,
    selection_metric: str = "icir",
) -> FactorModel | None:
    """Select signed IC weights and fit every transform on train rows only.

    ``icir`` preserves the original stability-first ranking.  ``mean_ic``
    ranks by absolute training mean IC and uses absolute ICIR as a tie-break.
    """

    stats = _factor_stats(
        observations,
        min_ic_dates=min_ic_dates,
        min_cross_section=min_cross_section,
    )
    if selection_metric == "mean_ic":
        stats.sort(key=lambda item: (-abs(item.mean_ic), -abs(item.icir), item.factor))
    elif selection_metric == "icir":
        stats.sort(key=lambda item: (-abs(item.icir), -abs(item.mean_ic), item.factor))
    else:
        raise ValueError("selection_metric must be 'icir' or 'mean_ic'")
    selected = stats[:top_k_factors]
    raw_weights = {item.factor: item.mean_ic for item in selected if abs(item.mean_ic) > 1e-12}
    normalizer = sum(abs(value) for value in raw_weights.values())
    if normalizer <= 0:
        return None

    transforms: dict[str, FactorTransform] = {}
    for factor in raw_weights:
        transform = _fit_transform(observations[factor])
        if transform is not None:
            transforms[factor] = transform
    raw_weights = {factor: weight for factor, weight in raw_weights.items() if factor in transforms}
    normalizer = sum(abs(value) for value in raw_weights.values())
    if normalizer <= 0:
        return None
    weights = {factor: float(weight / normalizer) for factor, weight in raw_weights.items()}

    provisional = FactorModel(
        weights=weights,
        transforms=transforms,
        stats=tuple(selected),
        train_score_distribution=(),
        train_start=pd.Timestamp(train_start).strftime("%Y-%m-%d"),
        train_end_exclusive=pd.Timestamp(train_end_exclusive).strftime("%Y-%m-%d"),
    )
    train_scores: list[float] = []
    for row in observations.to_dict("records"):
        score = provisional.score(row)
        if score is not None and _finite(score):
            train_scores.append(float(score))
    train_scores.sort()
    return FactorModel(
        weights=weights,
        transforms=transforms,
        stats=tuple(selected),
        train_score_distribution=tuple(train_scores),
        train_start=provisional.train_start,
        train_end_exclusive=provisional.train_end_exclusive,
    )


def train_only_percentile(score: float, train_distribution: Sequence[float]) -> float:
    """Empirical percentile using only the frozen training distribution."""

    values = np.asarray(train_distribution, dtype=float)
    values = values[np.isfinite(values)]
    if values.size == 0 or not _finite(score):
        return 50.0
    values.sort()
    rank = int(np.searchsorted(values, float(score), side="right"))
    return float(100.0 * rank / len(values))


def factor_score_to_t_score(score: float, train_distribution: Sequence[float]) -> float:
    """Convert high-is-good factor score to low-is-buy T polarity."""

    percentile = train_only_percentile(score, train_distribution)
    return float(max(0.0, min(100.0, 100.0 - percentile)))


def factor_t_train_distribution(train_distribution: Sequence[float]) -> tuple[float, ...]:
    """Convert a frozen model's raw training scores to its T-polarity sample."""
    raw_values = [float(value) for value in train_distribution if _finite(value)]
    return tuple(
        sorted(
            factor_score_to_t_score(value, raw_values)
            for value in raw_values
        )
    )


def summarize_factor_t_distribution(
    train_distribution: Sequence[float],
) -> dict[str, object]:
    """Summarize the training-only factor T distribution."""
    values = np.asarray(factor_t_train_distribution(train_distribution), dtype=float)
    if values.size == 0:
        return {"count": 0, "min": None, "max": None, "mean": None, "std": None}
    return {
        "count": int(values.size),
        "min": float(np.min(values)),
        "max": float(np.max(values)),
        "mean": float(np.mean(values)),
        "std": float(np.std(values)),
        "p20": float(np.percentile(values, 20.0)),
        "p25": float(np.percentile(values, 25.0)),
        "p30": float(np.percentile(values, 30.0)),
        "p35": float(np.percentile(values, 35.0)),
        "p40": float(np.percentile(values, 40.0)),
        "p60": float(np.percentile(values, 60.0)),
        "p65": float(np.percentile(values, 65.0)),
        "p70": float(np.percentile(values, 70.0)),
        "p75": float(np.percentile(values, 75.0)),
        "p80": float(np.percentile(values, 80.0)),
    }


def build_factor_threshold_grid(
    train_distribution: Sequence[float],
    *,
    buy_percentiles: Sequence[float] = FACTOR_BUY_PERCENTILES,
    sell_percentiles: Sequence[float] = FACTOR_SELL_PERCENTILES,
    baseline_buy: float = DEFAULT_T_BUY_SCORE,
    baseline_sell: float = DEFAULT_T_SELL_SCORE,
) -> list[dict[str, object]]:
    """Build threshold candidates from a frozen training distribution only.

    The returned baseline row is retained for comparison, but no row is
    selected here.  Test/holdout NAV is never read by this function.
    """
    if not 0.0 <= float(baseline_buy) < float(baseline_sell) <= 100.0:
        raise ValueError("baseline factor thresholds must satisfy 0 <= buy < sell <= 100")
    baseline_id = f"baseline_{float(baseline_buy):g}_{float(baseline_sell):g}"
    train_t_values = factor_t_train_distribution(train_distribution)
    if not train_t_values:
        return [
            {
                "threshold_id": baseline_id,
                "role": "baseline",
                "buy_percentile": None,
                "sell_percentile": None,
                "factor_buy_max": float(baseline_buy),
                "factor_sell_min": float(baseline_sell),
            }
        ]

    values = np.asarray(train_t_values, dtype=float)
    candidates: list[dict[str, object]] = []
    seen: set[tuple[float, float]] = set()
    for buy_percentile in buy_percentiles:
        buy_percentile = float(buy_percentile)
        if not 0.0 <= buy_percentile <= 100.0:
            raise ValueError("factor buy percentiles must be between 0 and 100")
        buy_threshold = float(np.percentile(values, buy_percentile))
        for sell_percentile in sell_percentiles:
            sell_percentile = float(sell_percentile)
            if not 0.0 <= sell_percentile <= 100.0:
                raise ValueError("factor sell percentiles must be between 0 and 100")
            sell_threshold = float(np.percentile(values, sell_percentile))
            if buy_threshold >= sell_threshold:
                continue
            key = (buy_threshold, sell_threshold)
            if key in seen:
                continue
            seen.add(key)
            candidates.append(
                {
                    "threshold_id": f"p{buy_percentile:g}_p{sell_percentile:g}",
                    "role": "training_percentile_candidate",
                    "buy_percentile": buy_percentile,
                    "sell_percentile": sell_percentile,
                    "factor_buy_max": buy_threshold,
                    "factor_sell_min": sell_threshold,
                }
            )
    baseline = {
        "threshold_id": baseline_id,
        "role": "baseline",
        "buy_percentile": None,
        "sell_percentile": None,
        "factor_buy_max": float(baseline_buy),
        "factor_sell_min": float(baseline_sell),
    }
    return [baseline, *candidates]


def summarize_factor_t_coverage(
    factor_t_scores: Mapping[str, Mapping[str, object]],
    signal_dates: Sequence[object],
) -> dict[str, object]:
    """Report score coverage without looking beyond the supplied dates."""
    dates = _date_strings(signal_dates)
    expected = len(factor_t_scores) * len(dates)
    available = 0
    for per_code in factor_t_scores.values():
        if not isinstance(per_code, Mapping):
            continue
        for date_value in dates:
            try:
                score = float(per_code.get(date_value))
            except (TypeError, ValueError):
                continue
            if math.isfinite(score) and 0.0 <= score <= 100.0:
                available += 1
    return {
        "available": available,
        "expected": expected,
        "coverage": float(available / expected) if expected else 0.0,
    }


def build_factor_t_scores(
    nav_data: Mapping[str, pd.Series | pd.DataFrame],
    signal_dates: Sequence[object],
    model: FactorModel,
    *,
    min_nav: int = 252,
    cache: FactorSnapshotCache | None = None,
    normalized_nav_data: Mapping[str, pd.Series] | None = None,
) -> dict[str, dict[str, float]]:
    """Build external T scores for a test window from one frozen model."""

    series_by_code = (
        normalized_nav_data
        if normalized_nav_data is not None
        else normalize_nav_data(nav_data)
    )
    output: dict[str, dict[str, float]] = {code: {} for code in series_by_code}
    for date_value in _date_strings(signal_dates):
        for code, nav in series_by_code.items():
            factors = (
                cache.get(code, nav, date_value, min_nav=min_nav)
                if cache is not None
                else compute_visible_factors(nav, date_value, min_nav=min_nav)
            )
            score = model.score(factors)
            if score is None:
                continue
            output[code][date_value] = factor_score_to_t_score(
                score,
                model.train_score_distribution,
            )
    return output


def build_factor_filter_input(
    nav_data: Mapping[str, pd.Series | pd.DataFrame],
    train_dates: Sequence[object],
    signal_dates: Sequence[object],
    *,
    train_end_exclusive: object,
    forward_days: int = 20,
    top_k_factors: int = 4,
    selection_metric: str = "icir",
    min_ic_dates: int = 3,
    min_cross_section: int = 3,
    min_nav: int = 252,
    cache: FactorSnapshotCache | None = None,
    normalized_nav_data: Mapping[str, pd.Series] | None = None,
) -> tuple[FactorModel | None, dict[str, dict[str, float]]]:
    """Adapt the research NAV-factor module to the T filter input contract.

    The returned score map is independent from the original T intent and can
    be passed directly as ``factor_t_scores`` to :func:`run_t_trading`.  Model
    fitting uses only rows before ``train_end_exclusive``; scoring delegates to
    :func:`build_factor_t_scores`, which computes each factor snapshot from the
    strict pre-signal NAV prefix.

    ``FactorPanelCache`` is intentionally not used here as an implicit source.
    Callers may pass the run-scoped ``FactorSnapshotCache`` above, whose keys
    include the signal date and whose values are built from visible NAV only.
    """

    series_by_code = (
        normalized_nav_data
        if normalized_nav_data is not None
        else normalize_nav_data(nav_data)
    )
    training_dates = _date_strings(train_dates)
    observations = build_training_observations(
        series_by_code,
        training_dates,
        train_end_exclusive,
        forward_days=forward_days,
        min_nav=min_nav,
        cache=cache,
        normalized_nav_data=series_by_code,
    )
    model = fit_factor_model(
        observations,
        train_start=training_dates[0] if training_dates else train_end_exclusive,
        train_end_exclusive=train_end_exclusive,
        top_k_factors=top_k_factors,
        selection_metric=selection_metric,
        min_ic_dates=min_ic_dates,
        min_cross_section=min_cross_section,
    )
    if model is None:
        return model, {code: {} for code in series_by_code}

    return model, build_factor_t_scores(
        series_by_code,
        signal_dates,
        model,
        min_nav=min_nav,
        cache=cache,
        normalized_nav_data=series_by_code,
    )


def _momentum_value(nav: pd.Series, signal_date: object, lookback: int = 120) -> float | None:
    stop = int(nav.index.searchsorted(pd.Timestamp(signal_date).normalize(), side="left"))
    if stop < lookback:
        return None
    values = nav.to_numpy(dtype=float)
    return float(values[stop - 1] / values[stop - lookback] - 1.0)


def build_momentum_t_scores(
    nav_data: Mapping[str, pd.Series | pd.DataFrame],
    train_dates: Sequence[object],
    test_dates: Sequence[object],
    *,
    lookback: int = 120,
    normalized_nav_data: Mapping[str, pd.Series] | None = None,
) -> dict[str, dict[str, float]]:
    """Research reproduction of the existing 120-day momentum T polarity."""

    series_by_code = (
        normalized_nav_data
        if normalized_nav_data is not None
        else normalize_nav_data(nav_data)
    )
    train_values: list[float] = []
    for date_value in _date_strings(train_dates):
        for nav in series_by_code.values():
            value = _momentum_value(nav, date_value, lookback)
            if value is not None:
                train_values.append(value)
    train_values.sort()
    output: dict[str, dict[str, float]] = {code: {} for code in series_by_code}
    for date_value in _date_strings(test_dates):
        for code, nav in series_by_code.items():
            value = _momentum_value(nav, date_value, lookback)
            if value is None:
                continue
            output[code][date_value] = factor_score_to_t_score(value, train_values)
    return output


def build_walk_forward_folds(
    dates: Sequence[object],
    config: BridgeConfig | None = None,
) -> list[WalkForwardFold]:
    """Build rolling OOS folds and one untouched final holdout fold."""

    cfg = config or BridgeConfig()
    clean = list(_date_strings(dates))
    if len(clean) <= cfg.train_days:
        return []
    holdout_start = int(len(clean) * (1.0 - cfg.holdout_fraction))
    holdout_start = max(cfg.train_days, min(holdout_start, len(clean) - 1))
    folds: list[WalkForwardFold] = []
    train_end = cfg.train_days
    fold_number = 1
    while train_end + cfg.test_days <= holdout_start:
        folds.append(
            WalkForwardFold(
                fold_id=f"oos_{fold_number:02d}",
                train_dates=tuple(clean[train_end - cfg.train_days : train_end]),
                test_dates=tuple(clean[train_end : train_end + cfg.test_days]),
            )
        )
        train_end += cfg.step_days
        fold_number += 1
    if holdout_start < len(clean):
        folds.append(
            WalkForwardFold(
                fold_id="holdout",
                train_dates=tuple(clean[holdout_start - cfg.train_days : holdout_start]),
                test_dates=tuple(clean[holdout_start:]),
                holdout=True,
            )
        )
    return folds


def _trade_to_dict(trade: object) -> dict[str, object]:
    fields = ("date", "code", "action", "amount", "shares", "nav", "cost", "reason")
    return {field: getattr(trade, field, None) for field in fields}


def _result_days(results: Sequence[DayResult]) -> list[dict[str, object]]:
    return [
        {
            "date": day.date,
            "portfolio_value": float(day.portfolio_value),
            "cash": float(day.cash),
            "daily_return": float(day.daily_return),
            "factor_scores": {
                str(code): float(score) for code, score in sorted(day.factor_scores.items()) if _finite(score)
            },
            "trades": [_trade_to_dict(trade) for trade in day.trades],
            "diagnostics": {
                key: day.diagnostics.get(key)
                for key in (
                    "signal_date",
                    "execution_date",
                    "signal_nav_date_by_code",
                    "execution_nav_date_by_code",
                    "executed_signal_date_by_code",
                    "pending_signal_date_by_code",
                    "executed_signal_nav_date_by_code",
                    "executed_t_score_by_code",
                    "factor_filter_enabled",
                    "factor_filter_events",
                    "factor_rejected_signals",
                    "factor_filter_reason_counts",
                    "factor_filter_signal_count",
                    "factor_filter_pass_count",
                    "factor_filter_reject_count",
                    "factor_rejected_risk_exit_count",
                    "executed_factor_filter_by_code",
                    "pending_factor_filter_by_code",
                )
                if key in day.diagnostics
            },
        }
        for day in results
    ]


def _daily_artifact(
    results: Sequence[DayResult],
    *,
    retain: bool,
) -> tuple[list[dict[str, object]], str]:
    """Hash a complete daily path and optionally retain its JSON payload."""

    payload = _result_days(results)
    digest = canonical_json_sha256(payload)
    return (payload if retain else []), digest


def _hold_values(
    nav: pd.Series,
    dates: Sequence[str],
    initial_cash: float,
    cost_bps: float,
) -> list[float]:
    if not dates:
        return []
    index = pd.DatetimeIndex(pd.to_datetime(list(dates))).normalize()
    available = nav.reindex(index).dropna()
    if available.empty:
        return [initial_cash for _ in dates]
    first_nav = float(available.iloc[0])
    rate = max(float(cost_bps), 0.0) / 10_000.0
    shares = initial_cash / (first_nav * (1.0 + rate))
    cash = initial_cash - shares * first_nav * (1.0 + rate)
    values: list[float] = []
    last_nav = first_nav
    for date_value in index:
        if date_value in nav.index:
            last_nav = float(nav.loc[date_value])
        values.append(float(cash + shares * last_nav))
    return values


def _max_drawdown(values: Sequence[float]) -> float:
    if len(values) == 0:
        return 0.0
    array = np.asarray(values, dtype=float)
    peaks = np.maximum.accumulate(array)
    drawdowns = array / np.clip(peaks, 1e-12, None) - 1.0
    return float(np.min(drawdowns))


def _annualized_return(total_return: float, n_days: int) -> float:
    if n_days <= 0:
        return 0.0
    base = 1.0 + total_return
    return float(np.sign(base) * abs(base) ** (252.0 / n_days) - 1.0) if base > 0 else -1.0


def summarize_execution(
    results: Sequence[DayResult],
    nav: pd.Series,
    *,
    initial_cash: float,
    cost_bps: float,
) -> dict[str, object]:
    """Summarize returns, exposure, turnover, lot costs, and benchmarks."""

    dates = [day.date for day in results]
    values = [float(day.portfolio_value) for day in results]
    if not values:
        return {
            "n_days": 0,
            "total_return": 0.0,
            "annualized_return": 0.0,
            "sharpe": 0.0,
            "calmar": 0.0,
            "max_drawdown": 0.0,
            "mean_exposure": 0.0,
            "mean_cash_ratio": 1.0,
            "turnover": 0.0,
            "trade_count": 0,
            "total_cost": 0.0,
            "factor_filter_enabled": False,
            "factor_filter_signal_count": 0,
            "factor_filter_pass_count": 0,
            "factor_filter_reject_count": 0,
            "factor_rejected_risk_exit_count": 0,
            "factor_filter_reason_counts": {},
            "hold_total_return": 0.0,
            "benchmark_relative_gross_alpha": 0.0,
            "exposure_matched_alpha": 0.0,
        }

    daily_returns = np.asarray([float(day.daily_return) for day in results], dtype=float)
    sharpe_std = float(np.std(daily_returns, ddof=1)) if len(daily_returns) > 1 else 0.0
    total_return = values[-1] / initial_cash - 1.0 if initial_cash else 0.0
    annualized = _annualized_return(total_return, len(values))
    max_dd = _max_drawdown(values)
    sharpe = float(np.mean(daily_returns) / sharpe_std * np.sqrt(252.0)) if sharpe_std > 1e-12 else 0.0
    calmar = annualized / abs(max_dd) if abs(max_dd) > 1e-12 else 0.0

    exposures: list[float] = []
    cash_ratios: list[float] = []
    for day in results:
        invested = sum(float(position.market_value) for position in day.positions.values())
        value = float(day.portfolio_value)
        exposures.append(invested / value if value > 0 else 0.0)
        cash_ratios.append(float(day.cash) / value if value > 0 else 1.0)

    trades = [trade for day in results for trade in day.trades]
    turnover = sum(abs(float(getattr(trade, "amount", 0.0))) for trade in trades)
    total_cost = sum(float(getattr(trade, "cost", 0.0)) for trade in trades)
    factor_filter_enabled = any(
        bool(day.diagnostics.get("factor_filter_enabled")) for day in results
    )
    factor_filter_signal_count = sum(
        int(day.diagnostics.get("factor_filter_signal_count", 0)) for day in results
    )
    factor_filter_pass_count = sum(
        int(day.diagnostics.get("factor_filter_pass_count", 0)) for day in results
    )
    factor_filter_reject_count = sum(
        int(day.diagnostics.get("factor_filter_reject_count", 0)) for day in results
    )
    factor_rejected_risk_exit_count = sum(
        int(day.diagnostics.get("factor_rejected_risk_exit_count", 0))
        for day in results
    )
    factor_filter_reason_counts: dict[str, int] = {}
    for day in results:
        for reason, count in (
            day.diagnostics.get("factor_filter_reason_counts", {}) or {}
        ).items():
            factor_filter_reason_counts[str(reason)] = (
                factor_filter_reason_counts.get(str(reason), 0) + int(count)
            )
    hold_values = _hold_values(nav, dates, initial_cash, cost_bps)
    hold_return = hold_values[-1] / initial_cash - 1.0 if hold_values and initial_cash else 0.0
    raw_nav = nav.reindex(pd.DatetimeIndex(pd.to_datetime(dates))).dropna()
    gross_benchmark_return = float(raw_nav.iloc[-1] / raw_nav.iloc[0] - 1.0) if len(raw_nav) >= 2 else 0.0

    matched_values = [initial_cash]
    for idx in range(1, len(values)):
        date = pd.Timestamp(dates[idx])
        previous_date = pd.Timestamp(dates[idx - 1])
        if date in nav.index and previous_date in nav.index and float(nav.loc[previous_date]) > 0:
            nav_return = float(nav.loc[date] / nav.loc[previous_date] - 1.0)
        else:
            nav_return = 0.0
        matched_values.append(matched_values[-1] * (1.0 + exposures[idx - 1] * nav_return))
    matched_return = matched_values[-1] / initial_cash - 1.0 if initial_cash else 0.0

    return {
        "n_days": len(values),
        "total_return": float(total_return),
        "annualized_return": float(annualized),
        "sharpe": float(sharpe),
        "calmar": float(calmar),
        "max_drawdown": float(max_dd),
        "mean_exposure": float(np.mean(exposures)),
        "mean_cash_ratio": float(np.mean(cash_ratios)),
        "turnover": float(turnover / initial_cash if initial_cash else 0.0),
        "trade_count": len(trades),
        "total_cost": float(total_cost),
        "factor_filter_enabled": factor_filter_enabled,
        "factor_filter_signal_count": factor_filter_signal_count,
        "factor_filter_pass_count": factor_filter_pass_count,
        "factor_filter_reject_count": factor_filter_reject_count,
        "factor_rejected_risk_exit_count": factor_rejected_risk_exit_count,
        "factor_filter_reason_counts": factor_filter_reason_counts,
        "hold_total_return": float(hold_return),
        "cash_total_return": 0.0,
        "benchmark_relative_gross_alpha": float(total_return - gross_benchmark_return),
        "alpha_vs_hold": float(total_return - hold_return),
        "exposure_matched_return": float(matched_return),
        "exposure_matched_alpha": float(total_return - matched_return),
    }


def relative_to_no_factor_baseline(
    metrics: Mapping[str, object],
    baseline_metrics: Mapping[str, object],
) -> dict[str, float]:
    """Compare a filtered run with the same-fold, same-cost T baseline."""
    fields = (
        "total_return",
        "sharpe",
        "calmar",
        "max_drawdown",
        "turnover",
        "mean_cash_ratio",
        "trade_count",
        "factor_rejected_risk_exit_count",
    )
    return {
        f"relative_no_factor_{field}": float(metrics.get(field, 0.0) or 0.0)
        - float(baseline_metrics.get(field, 0.0) or 0.0)
        for field in fields
    }


def _curve_metrics(
    values: Sequence[float],
    *,
    initial_cash: float,
    mean_exposure: float,
    mean_cash_ratio: float,
    turnover: float,
    total_cost: float,
    hold_total_return: float,
) -> dict[str, object]:
    """Use the same metric vocabulary for synthetic hold/cash baselines."""

    if not values:
        return {
            "n_days": 0,
            "total_return": 0.0,
            "annualized_return": 0.0,
            "sharpe": 0.0,
            "calmar": 0.0,
            "max_drawdown": 0.0,
            "mean_exposure": mean_exposure,
            "mean_cash_ratio": mean_cash_ratio,
            "turnover": turnover,
            "trade_count": 0,
            "total_cost": total_cost,
            "hold_total_return": hold_total_return,
            "cash_total_return": 0.0,
            "benchmark_relative_gross_alpha": 0.0,
            "alpha_vs_hold": 0.0,
            "exposure_matched_return": None,
            "exposure_matched_alpha": None,
        }
    array = np.asarray(values, dtype=float)
    daily = np.concatenate(([0.0], array[1:] / np.clip(array[:-1], 1e-12, None) - 1.0))
    total_return = float(array[-1] / initial_cash - 1.0) if initial_cash else 0.0
    annualized = _annualized_return(total_return, len(array))
    daily_std = float(np.std(daily, ddof=1)) if len(daily) > 1 else 0.0
    sharpe = float(np.mean(daily) / daily_std * np.sqrt(252.0)) if daily_std > 1e-12 else 0.0
    drawdown = _max_drawdown(array)
    return {
        "n_days": len(array),
        "total_return": total_return,
        "annualized_return": annualized,
        "sharpe": sharpe,
        "calmar": annualized / abs(drawdown) if abs(drawdown) > 1e-12 else 0.0,
        "max_drawdown": drawdown,
        "mean_exposure": mean_exposure,
        "mean_cash_ratio": mean_cash_ratio,
        "turnover": turnover,
        "trade_count": 0,
        "total_cost": total_cost,
        "hold_total_return": hold_total_return,
        "cash_total_return": 0.0,
        "benchmark_relative_gross_alpha": total_return - hold_total_return,
        "alpha_vs_hold": total_return - hold_total_return,
        "exposure_matched_return": None,
        "exposure_matched_alpha": None,
    }


def summarize_baselines(
    nav: pd.Series,
    dates: Sequence[str],
    *,
    initial_cash: float,
    cost_bps: float,
    exposure_matched_metrics: Mapping[str, object],
) -> dict[str, dict[str, object]]:
    """Return explicit hold, cash, and exposure-matched benchmark metrics."""

    hold_values = _hold_values(nav, dates, initial_cash, cost_bps)
    hold_metrics = _curve_metrics(
        hold_values,
        initial_cash=initial_cash,
        mean_exposure=1.0,
        mean_cash_ratio=0.0,
        turnover=0.0,
        total_cost=initial_cash * (cost_bps / 10_000.0) / (1.0 + cost_bps / 10_000.0),
        hold_total_return=(hold_values[-1] / initial_cash - 1.0) if hold_values and initial_cash else 0.0,
    )
    cash_metrics = _curve_metrics(
        [initial_cash for _ in dates],
        initial_cash=initial_cash,
        mean_exposure=0.0,
        mean_cash_ratio=1.0,
        turnover=0.0,
        total_cost=0.0,
        hold_total_return=hold_metrics["total_return"],
    )
    matched_return = float(exposure_matched_metrics.get("exposure_matched_return") or 0.0)
    matched = dict(exposure_matched_metrics)
    matched.update(
        {
            "total_return": matched_return,
            "strategy": "exposure_matched_cash_hold",
            "hold_total_return": hold_metrics["total_return"],
            "alpha_vs_hold": matched_return - float(hold_metrics["total_return"]),
        }
    )
    return {
        "hold": hold_metrics,
        "cash": cash_metrics,
        "exposure_matched_cash_hold": matched,
    }


def block_bootstrap_lower_95(
    values: Sequence[float],
    *,
    block_size: int = 4,
    n_bootstrap: int = 2_000,
    seed: int = 20260802,
) -> float | None:
    """Deterministic moving-block bootstrap lower confidence bound."""

    clean = np.asarray([float(value) for value in values if _finite(value)], dtype=float)
    if clean.size < 2:
        return None
    size = max(1, min(int(block_size), len(clean)))
    rng = np.random.default_rng(seed)
    samples: list[float] = []
    starts = np.arange(len(clean))
    for _ in range(max(1, n_bootstrap)):
        drawn: list[float] = []
        while len(drawn) < len(clean):
            start = int(rng.choice(starts))
            drawn.extend(float(clean[(start + offset) % len(clean)]) for offset in range(size))
        samples.append(float(np.mean(drawn[: len(clean)])))
    return float(np.quantile(np.asarray(samples), 0.05))


def _metadata_complete(metadata: Mapping[str, object]) -> bool:
    required = tuple(str(field) for field in NAV_SOURCE_METADATA_FIELDS)
    if any(not str(metadata.get(field) or "").strip() for field in required):
        return False
    return metadata.get("sha256_verified") is True


def _metadata_text(metadata: Mapping[str, object], field: str) -> str:
    """Read a source field without turning an absent value into evidence."""

    aliases = {
        "license_status": ("license_status", "license", "license_evidence_status"),
    }.get(field, (field,))
    for alias in aliases:
        value = str(metadata.get(alias) or "").strip()
        if value.upper() == "UNKNOWN":
            continue
        if value:
            return value
    return ""


def _valid_sha256(value: object) -> bool:
    text = str(value or "").strip()
    return len(text) == 64 and all(char in "0123456789abcdefABCDEF" for char in text)


def _research_hash_verified(metadata: Mapping[str, object]) -> bool:
    return _valid_sha256(metadata.get("sha256")) and metadata.get("sha256_verified") is True


def _load_research_cohort_codes(path: Path) -> tuple[str, ...]:
    """Load an immutable, already-screened research-only cohort declaration."""

    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"research cohort file is unreadable: {path}") from exc
    if not isinstance(payload, Mapping):
        raise ValueError("research cohort file must contain an object")
    if payload.get("artifact_type") != "NAV_RESEARCH_ONLY_COHORT":
        raise ValueError("research cohort artifact type is not supported")
    if payload.get("cohort_status") != "READY_FOR_RESEARCH":
        raise ValueError("research cohort is not READY_FOR_RESEARCH")
    criteria = payload.get("criteria")
    if not isinstance(criteria, Mapping) or criteria.get("return_basis") != DEFAULT_RETURN_BASIS:
        raise ValueError("research cohort return basis is not unit NAV research-only")
    raw_eligible_codes = payload.get("eligible_codes")
    if not isinstance(raw_eligible_codes, list) or not raw_eligible_codes:
        raise ValueError("research cohort eligible_codes must be a non-empty list")
    raw_codes = payload.get("selected_codes", raw_eligible_codes)
    if not isinstance(raw_codes, list) or not raw_codes:
        raise ValueError("research cohort selected_codes must be a non-empty list")
    codes: list[str] = []
    for raw_code in raw_codes:
        code = str(raw_code).strip()
        if len(code) != 6 or not code.isdigit():
            raise ValueError(f"research cohort contains invalid fund code: {raw_code!r}")
        codes.append(code)
    if len(set(codes)) != len(codes):
        raise ValueError("research cohort selected_codes contains duplicates")
    eligible_code_set = {str(raw_code).strip() for raw_code in raw_eligible_codes}
    if not set(codes).issubset(eligible_code_set):
        raise ValueError("research cohort selected_codes must be a subset of eligible_codes")
    try:
        declared_count = int(payload.get("cohort_count"))
    except (TypeError, ValueError) as exc:
        raise ValueError("research cohort cohort_count is invalid") from exc
    if declared_count != len(codes):
        raise ValueError("research cohort cohort_count does not match eligible_codes")
    return tuple(sorted(codes))


def _source_metadata_record(
    code: str,
    metadata: Mapping[str, object],
    *,
    raw_file_sha256: str | None = None,
    raw_file_path: str | None = None,
) -> dict[str, object]:
    missing = [
        field
        for field in RESEARCH_SOURCE_METADATA_FIELDS
        if not _metadata_text(metadata, field)
    ]
    fields = {
        field: _metadata_text(metadata, field) or "UNKNOWN"
        for field in RESEARCH_SOURCE_METADATA_FIELDS
    }
    declared_sha256 = str(metadata.get("sha256") or "").strip() or None
    verified = (
        bool(metadata.get("sha256_verified") is True)
        and _valid_sha256(declared_sha256)
    )
    return {
        "code": str(code),
        "source_credibility": "UNVERIFIED",
        "source_metadata_complete": not missing,
        "missing_source_fields": missing,
        "unknown_source_fields": {field: "UNKNOWN" for field in missing},
        **fields,
        "sha256": declared_sha256,
        "raw_file_sha256": raw_file_sha256 or (declared_sha256 if verified else None),
        "sha256_verified": verified,
        "raw_file_path": raw_file_path,
    }


def diagnose_cohort(
    coverage_rows: Sequence[Mapping[str, object]],
    *,
    metadata_by_code: Mapping[str, Mapping[str, object]] | None = None,
    required_size: int = MIN_COHORT_SIZE,
    minimum_history_years: int = 5,
    minimum_observations: int = MIN_COHORT_OBSERVATIONS,
    research_only: bool = False,
    research_input_lane: str | None = None,
    research_cohort_codes: Sequence[str] | None = None,
) -> dict[str, object]:
    """Fail-closed cohort diagnostic for strict and explicit research lanes."""

    if research_input_lane is not None and research_input_lane not in RESEARCH_INPUT_LANES:
        raise ValueError(f"unknown research_input_lane: {research_input_lane}")
    explicit_interface_lane = research_input_lane == "interface_observed_research_only"
    legacy_personal_lane = research_only and research_input_lane is None
    effective_required_size = 1 if explicit_interface_lane else int(required_size)
    effective_minimum_observations = (
        MIN_INTERFACE_OBSERVATIONS if explicit_interface_lane else int(minimum_observations)
    )
    explicit_cohort = (
        {str(code).strip() for code in research_cohort_codes}
        if research_cohort_codes is not None
        else None
    )
    membership_source = (
        "explicit_research_cohort" if explicit_cohort is not None else "funds_universe"
    )

    metadata_map = metadata_by_code or {}
    excluded: dict[str, list[str]] = {}
    source_metadata_by_code: dict[str, dict[str, object]] = {}
    eligible: list[str] = []
    stage_counts = {
        "in_universe": 0,
        "nav_file": 0,
        "unit_nav_basis": 0,
        "history_5y": 0,
        "minimum_observations": 0,
        "sha256_verified": 0,
        "source_metadata_complete": 0,
        "interface_observed": 0,
    }
    for raw_row in coverage_rows:
        code = str(raw_row.get("code") or "")
        if not code:
            continue
        reasons: list[str] = []
        metadata = metadata_map.get(code, {})
        source_metadata_by_code[code] = _source_metadata_record(code, metadata)
        in_scope = (
            code in explicit_cohort
            if explicit_cohort is not None
            else bool(raw_row.get("in_universe"))
        )
        if in_scope:
            stage_counts["in_universe"] += 1
        else:
            reasons.append("not_in_universe")
        if bool(raw_row.get("has_nav_file")):
            stage_counts["nav_file"] += 1
        else:
            reasons.append("missing_nav_file")
        basis = str(raw_row.get("return_basis") or "")
        basis_used = str(raw_row.get("nav_basis_used") or "")
        valid_interface_basis = {
            ("unit_nav", DEFAULT_RETURN_BASIS),
            ("nav", DEFAULT_RETURN_BASIS),
            ("acc_nav", "acc_nav_research_only"),
            ("adjusted_nav", "adjusted_nav_research_candidate"),
        }
        basis_ok = (
            (basis_used, basis) in valid_interface_basis
            if explicit_interface_lane
            else basis_used in {"unit_nav", "nav"} and basis == DEFAULT_RETURN_BASIS
        )
        if not basis_ok:
            reasons.append("basis_not_unit_nav_unadjusted_research_only")
        else:
            stage_counts["unit_nav_basis"] += 1
        if legacy_personal_lane:
            if bool(raw_row.get("has_acc_nav")):
                reasons.append("acc_nav_present")
            if bool(raw_row.get("has_adjusted_nav")):
                reasons.append("adjusted_nav_present")
        start = pd.to_datetime(raw_row.get("date_start"), errors="coerce")
        end = pd.to_datetime(raw_row.get("date_end"), errors="coerce")
        history_ok = bool(
            not pd.isna(start)
            and not pd.isna(end)
            and (end - start).days >= int(minimum_history_years * 365)
        )
        if history_ok:
            stage_counts["history_5y"] += 1
        elif not explicit_interface_lane:
            reasons.append("less_than_5_years_history")
        if legacy_personal_lane or explicit_interface_lane:
            observation_count = int(raw_row.get("rows") or 0)
            if explicit_interface_lane:
                observation_count = int(
                    raw_row.get("interface_unique_date_count")
                    or raw_row.get("interface_observation_count")
                    or 0
                )
                observation_status = str(
                    raw_row.get("interface_observation_status") or INTERFACE_UNKNOWN
                )
                if (
                    observation_status == INTERFACE_EXPLICIT_OBSERVED
                    and observation_count >= effective_minimum_observations
                    and bool(raw_row.get("interface_observed_research_only"))
                ):
                    stage_counts["interface_observed"] += 1
                elif observation_status == INTERFACE_EXPLICIT_OBSERVED and observation_count < effective_minimum_observations:
                    reasons.append("COLD_START_NOT_ADMITTED")
                else:
                    reasons.append("interface_observation_not_explicit")
            if observation_count >= int(effective_minimum_observations):
                stage_counts["minimum_observations"] += 1
            else:
                reasons.append(f"fewer_than_{int(effective_minimum_observations)}_observations")
            if _research_hash_verified(metadata):
                stage_counts["sha256_verified"] += 1
            elif not str(metadata.get("sha256") or "").strip():
                reasons.append("sha256_missing")
            else:
                reasons.append("sha256_unverified_or_mismatch")
        if _metadata_complete(metadata):
            stage_counts["source_metadata_complete"] += 1
        elif not legacy_personal_lane and not explicit_interface_lane:
            reasons.append("source_identity_version_or_sha256_incomplete")
        if reasons:
            excluded[code] = reasons
        else:
            eligible.append(code)

    eligible = sorted(set(eligible))
    lane = (
        "interface_observed_research_only"
        if explicit_interface_lane
        else "research_only"
        if legacy_personal_lane
        else "strict"
    )
    return {
        "lane": lane,
        "research_only": True,
        "status": "READY_FOR_RESEARCH"
        if len(eligible) >= effective_required_size
        else "BLOCKED_COHORT_INSUFFICIENT",
        "required_cohort_size": int(effective_required_size),
        "minimum_observations": int(effective_minimum_observations),
        "eligible_count": len(eligible),
        "eligible_codes": eligible,
        "membership_source": membership_source,
        "stage_counts": stage_counts,
        "excluded_by_code": {code: excluded[code] for code in sorted(excluded)},
        "source_metadata_by_code": {
            code: source_metadata_by_code[code]
            for code in sorted(source_metadata_by_code)
        },
        "source_credibility": "UNVERIFIED"
        if legacy_personal_lane or explicit_interface_lane
        else "STRICT_SOURCE_METADATA_REQUIRED",
        "next_observation_assumption": NEXT_OBSERVATION_ASSUMPTION,
        "criteria": {
            "return_basis": DEFAULT_RETURN_BASIS,
            "nav_basis": "unit_nav_or_legacy_nav_compatibility_only",
            "source_metadata_fields": list(
                ("sha256",)
                if explicit_interface_lane
                else RESEARCH_SOURCE_METADATA_FIELDS
                if legacy_personal_lane
                else NAV_SOURCE_METADATA_FIELDS
            ),
            "sha256_verified": True,
            "minimum_history_years": int(minimum_history_years)
            if not explicit_interface_lane
            else None,
            "minimum_observations": int(effective_minimum_observations),
            "source_metadata_required": not (legacy_personal_lane or explicit_interface_lane),
        },
        "missing_source_fields_by_code": {
            code: list(source_metadata_by_code[code]["missing_source_fields"])
            for code in sorted(source_metadata_by_code)
        },
        "unknown_source_fields_by_code": {
            code: dict(source_metadata_by_code[code]["unknown_source_fields"])
            for code in sorted(source_metadata_by_code)
        },
        "gate_snapshot": dict(RESEARCH_GATE_SNAPSHOT),
        "gate_unlock": False,
        "shadow_allowed": False,
        "adjusted_nav_source_approved": False,
        "optimization_allowed": False,
        "production_allowed": False,
    }


def collect_cohort_diagnostic(
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    nav_dir: Path = DEFAULT_NAV_DIR,
    funds_universe_path: Path = DEFAULT_FUNDS_UNIVERSE_PATH,
    cohort_path: Path | None = None,
    required_size: int = MIN_COHORT_SIZE,
    minimum_history_years: int = 5,
    minimum_observations: int = MIN_COHORT_OBSERVATIONS,
    research_only: bool = False,
    research_input_lane: str | None = None,
) -> dict[str, object]:
    """Run the local, read-only cohort inventory and metadata check."""

    try:
        if cohort_path is not None and not research_only:
            raise ValueError("cohort_path requires research_only=True")
        research_cohort_codes = (
            _load_research_cohort_codes(cohort_path)
            if cohort_path is not None
            else None
        )
        rows = build_coverage_rows(
            manifest_path=manifest_path,
            nav_dir=nav_dir,
            funds_universe_path=funds_universe_path,
        )
        if research_cohort_codes is not None:
            rows_by_code = {str(row.get("code") or ""): row for row in rows}
            missing_codes = sorted(set(research_cohort_codes) - set(rows_by_code))
            if missing_codes:
                raise ValueError(
                    "research cohort codes are missing from the staging inventory: "
                    + ", ".join(missing_codes)
                )
            rows = [rows_by_code[code] for code in research_cohort_codes]
        metadata_by_code = {
            str(row["code"]): load_nav_source_metadata(
                str(row["code"]), nav_dir / f"{row['code']}.csv"
            )
            for row in rows
            if row.get("code")
        }
        report = diagnose_cohort(
            rows,
            metadata_by_code=metadata_by_code,
            required_size=required_size,
            minimum_history_years=minimum_history_years,
            minimum_observations=minimum_observations,
            research_only=research_only,
            research_input_lane=research_input_lane,
            research_cohort_codes=research_cohort_codes,
        )
        report["input"] = {
            "manifest_path": str(manifest_path),
            "nav_dir": str(nav_dir),
            "funds_universe_path": str(funds_universe_path),
            "cohort_path": str(cohort_path) if cohort_path is not None else None,
            "cohort_sha256": _file_sha256(cohort_path) if cohort_path is not None else None,
        }
        return report
    except Exception as exc:  # read-only diagnostic must fail closed
        error_lane = research_input_lane or ("research_only" if research_only else "strict")
        return {
            "research_only": True,
            "status": "BLOCKED_COHORT_DIAGNOSTIC_ERROR",
            "lane": error_lane,
            "research_input_lane": research_input_lane
            or ("research_only" if research_only else "strict_research"),
            "interface_observed_research_only": research_input_lane
            == "interface_observed_research_only",
            "required_cohort_size": int(required_size),
            "minimum_observations": int(minimum_observations),
            "eligible_count": 0,
            "eligible_codes": [],
            "error": f"{type(exc).__name__}: {exc}",
            "source_credibility": "UNVERIFIED" if research_only else "STRICT_SOURCE_METADATA_REQUIRED",
            "source_approval_status": "not_approved",
            "next_observation_assumption": NEXT_OBSERVATION_ASSUMPTION,
            "gate_snapshot": dict(RESEARCH_GATE_SNAPSHOT),
            "gate_unlock": False,
            "shadow_allowed": False,
            "optimization_allowed": False,
            "production_allowed": False,
        }


def _run_t(
    code: str,
    fold: WalkForwardFold,
    scores: Mapping[str, Mapping[str, float]],
    *,
    initial_cash: float,
    base_buy_amount: float,
    t_buy_score: float,
    t_sell_score: float,
    cost_bps: float,
    return_basis: str,
    executor: Callable[..., list[DayResult]],
    factor_t_scores: Mapping[str, Mapping[str, float]] | None = None,
    factor_buy_max: float = DEFAULT_T_BUY_SCORE,
    factor_sell_min: float = DEFAULT_T_SELL_SCORE,
    factor_model_id: str | None = None,
    nav_data: Mapping[str, pd.Series | pd.DataFrame] | None = None,
) -> list[DayResult]:
    kwargs: dict[str, object] = {
        "initial_cash": initial_cash,
        "base_buy_amount": base_buy_amount,
        "t_buy_score": t_buy_score,
        "t_sell_score": t_sell_score,
        "cost_bps": cost_bps,
        "redeem_cost_bps": cost_bps,
        "t_scores": {code: dict(scores.get(code, {}))},
        "return_basis": return_basis,
    }
    if factor_t_scores is not None:
        kwargs.update(
            {
                "factor_t_scores": {code: dict(factor_t_scores.get(code, {}))},
                "factor_buy_max": factor_buy_max,
                "factor_sell_min": factor_sell_min,
                "factor_model_id": factor_model_id,
            }
        )
    if nav_data is not None:
        kwargs["nav_data"] = nav_data
    return executor(
        [code],
        (fold.test_start, fold.test_end),
        **kwargs,
    )


def _summarize_rows(
    rows: Sequence[Mapping[str, object]],
    strategy: str,
    cost_scenario: str,
    *,
    holdout: bool = False,
) -> dict[str, object]:
    selected = [
        row
        for row in rows
        if (
            row.get("strategy") == strategy
            and row.get("cost_scenario") == cost_scenario
            and bool(row.get("holdout")) is holdout
        )
    ]
    alphas = [float(row["metrics"]["benchmark_relative_gross_alpha"]) for row in selected]
    matched = [float(row["metrics"]["exposure_matched_alpha"]) for row in selected]
    exposures = [float(row["metrics"]["mean_exposure"]) for row in selected]
    scope = "holdout" if holdout else "oos"
    return {
        "strategy": strategy,
        "cost_scenario": cost_scenario,
        "scope": scope,
        "holdout": holdout,
        f"n_{scope}_windows": len({str(row.get("fold_id")) for row in selected}),
        f"n_{scope}_fund_windows": len(alphas),
        "aggregate_alpha_mean": float(np.mean(alphas)) if alphas else None,
        "median_alpha": float(np.median(alphas)) if alphas else None,
        "positive_window_ratio": float(np.mean(np.asarray(alphas) > 0)) if alphas else None,
        "bootstrap_lower_95": block_bootstrap_lower_95(alphas) if alphas else None,
        "exposure_matched_alpha_mean": float(np.mean(matched)) if matched else None,
        "mean_exposure": float(np.mean(exposures)) if exposures else None,
    }


def summarize_factor_threshold_grid(
    rows: Sequence[Mapping[str, object]],
    *,
    cost_scenario: str = "base",
) -> list[dict[str, object]]:
    """Aggregate candidate deltas without ranking or selecting a candidate."""
    groups: OrderedDict[str, list[Mapping[str, object]]] = OrderedDict()
    for row in rows:
        if (
            row.get("cost_scenario") != cost_scenario
            or row.get("holdout")
            or row.get("comparison_role") != "factor_filter"
        ):
            continue
        threshold_id = str(row.get("threshold_id") or "")
        if threshold_id:
            groups.setdefault(threshold_id, []).append(row)

    delta_fields = (
        "relative_no_factor_total_return",
        "relative_no_factor_sharpe",
        "relative_no_factor_calmar",
        "relative_no_factor_max_drawdown",
        "relative_no_factor_turnover",
        "relative_no_factor_mean_cash_ratio",
        "relative_no_factor_factor_rejected_risk_exit_count",
    )
    summary: list[dict[str, object]] = []
    for threshold_id, selected in groups.items():
        first = selected[0]
        metrics = [row.get("metrics") or {} for row in selected]
        summary.append(
            {
                "threshold_id": threshold_id,
                "threshold_role": first.get("threshold_role"),
                "buy_percentile": first.get("buy_percentile"),
                "sell_percentile": first.get("sell_percentile"),
                "factor_buy_max": first.get("factor_buy_max"),
                "factor_sell_min": first.get("factor_sell_min"),
                "cost_scenario": cost_scenario,
                "n_oos_fund_windows": len(selected),
                **{
                    f"mean_{field}": float(
                        np.mean([float(metrics_row.get(field, 0.0) or 0.0) for metrics_row in metrics])
                    )
                    for field in delta_fields
                },
                "selection_status": (
                    "baseline_saved"
                    if first.get("threshold_role") == "baseline"
                    else "not_selected"
                ),
            }
        )
    return summary


def _research_lane_fields(
    research_input_lane: str,
    input_provenance: Mapping[str, object],
) -> dict[str, object]:
    interface_lane = research_input_lane == "interface_observed_research_only"
    return {
        "research_input_lane": research_input_lane,
        "interface_observed_research_only": interface_lane,
        "interface_provenance": input_provenance.get("interface_provenance_by_code", {}),
        "source_credibility": "UNVERIFIED"
        if interface_lane
        else input_provenance.get("source_credibility", "UNVERIFIED"),
        "source_approval_status": "not_approved",
    }


def _interface_blocked_status(input_provenance: Mapping[str, object]) -> str:
    """Choose the cold-start label only for a short, otherwise explicit lane."""

    interface = input_provenance.get("interface_provenance_by_code")
    if not isinstance(interface, Mapping) or not interface:
        return "BLOCKED_INTERFACE_OBSERVATION_CONTRACT"
    has_short = False
    for record in interface.values():
        if not isinstance(record, Mapping):
            continue
        count = int(record.get("unique_date_count") or record.get("observed_row_count") or 0)
        status = str(record.get("observation_status") or INTERFACE_UNKNOWN)
        if status == INTERFACE_EXPLICIT_OBSERVED and count < MIN_INTERFACE_OBSERVATIONS:
            has_short = True
        if status in {INTERFACE_UNKNOWN, INTERFACE_NOT_OBSERVED}:
            return "BLOCKED_INTERFACE_OBSERVATION_CONTRACT"
    return "COLD_START_NOT_ADMITTED" if has_short else "BLOCKED_INTERFACE_OBSERVATION_CONTRACT"


def run_research(
    nav_data: Mapping[str, pd.Series | pd.DataFrame],
    *,
    config: BridgeConfig | None = None,
    start: object | None = None,
    end: object | None = None,
    date_calendar: Sequence[object] | None = None,
    enforce_cohort: bool = False,
    cohort: Mapping[str, object] | None = None,
    metadata_by_code: Mapping[str, Mapping[str, object]] | None = None,
    executor: Callable[..., list[DayResult]] | None = None,
    research_input_lane: str | None = None,
    retain_daily_scenarios: Sequence[str] | None = None,
) -> dict[str, object]:
    """Run no-factor T and frozen-factor-filter comparisons over walk-forward folds."""

    cfg = config or BridgeConfig()
    retained_daily_scenarios = (
        set(COST_SCENARIO_NAMES)
        if retain_daily_scenarios is None
        else {str(value) for value in retain_daily_scenarios}
    )
    unknown_daily_scenarios = retained_daily_scenarios - set(COST_SCENARIO_NAMES)
    if unknown_daily_scenarios:
        raise ValueError(
            "retain_daily_scenarios contains unknown scenarios: "
            + ", ".join(sorted(unknown_daily_scenarios))
        )
    lane = research_input_lane or cfg.research_input_lane
    if lane not in RESEARCH_INPUT_LANES:
        raise ValueError(f"unknown research_input_lane: {lane}")
    series_by_code = normalize_nav_data(nav_data)
    input_provenance = _input_provenance(
        nav_data,
        metadata_by_code=metadata_by_code,
    )
    cohort_info = _cohort_summary(cohort, fund_codes=list(series_by_code))
    lane_fields = _research_lane_fields(lane, input_provenance)
    if lane == "interface_observed_research_only":
        try:
            interface_contract = validate_interface_observed_research_contract(
                series_by_code,
                metadata_by_code=metadata_by_code,
                context="research_factor_t_bridge.interface_observed_research_only",
                return_basis=cfg.return_basis,
                minimum_observations=MIN_INTERFACE_OBSERVATIONS,
                required_start=start,
                required_end=end,
            )
            input_provenance["interface_provenance_by_code"] = dict(
                interface_contract.get("interface_provenance_by_code") or {}
            )
            input_provenance["interface_observed_research_only"] = True
            lane_fields = _research_lane_fields(lane, input_provenance)
        except (NavBasisError, ValueError) as exc:
            return {
                "research_only": True,
                "status": _interface_blocked_status(input_provenance),
                "research_status": "RESEARCH_NOT_RUN",
                "gate_unlock": False,
                "shadow_allowed": False,
                "optimization_allowed": False,
                "production_allowed": False,
                "eligible_count": len(series_by_code),
                "required_cohort_size": cfg.required_cohort_size,
                "folds": [],
                "comparisons": [],
                "acceptance": {"passed": False, "reason": "interface_observation_contract_rejected"},
                "error": str(exc),
                "gate_snapshot": dict(RESEARCH_GATE_SNAPSHOT),
                "next_observation_assumption": NEXT_OBSERVATION_ASSUMPTION,
                "cohort": cohort_info,
                "input_provenance": input_provenance,
                **lane_fields,
            }
    if date_calendar is None:
        all_dates = sorted({date for nav in series_by_code.values() for date in nav.index})
    else:
        all_dates = sorted(
            {
                pd.Timestamp(date_value).normalize()
                for date_value in date_calendar
            }
        )
    if start is not None:
        all_dates = [date for date in all_dates if date >= pd.Timestamp(start).normalize()]
    if end is not None:
        all_dates = [date for date in all_dates if date <= pd.Timestamp(end).normalize()]
    date_strings = _date_strings(all_dates)
    folds = build_walk_forward_folds(date_strings, cfg)
    oos_folds = [fold for fold in folds if not fold.holdout]
    if enforce_cohort and len(series_by_code) < cfg.required_cohort_size:
        return {
            "research_only": True,
            "status": "BLOCKED_COHORT_INSUFFICIENT",
            "gate_unlock": False,
            "shadow_allowed": False,
            "optimization_allowed": False,
            "production_allowed": False,
            "eligible_count": len(series_by_code),
            "required_cohort_size": cfg.required_cohort_size,
            "folds": [],
            "comparisons": [],
            "acceptance": {"passed": False, "reason": "cohort_size_below_threshold"},
            "gate_snapshot": dict(RESEARCH_GATE_SNAPSHOT),
            "next_observation_assumption": NEXT_OBSERVATION_ASSUMPTION,
            "cohort": cohort_info,
            "input_provenance": input_provenance,
            **lane_fields,
        }
    if len(oos_folds) < cfg.min_oos_windows:
        return {
            "research_only": True,
            "status": "BLOCKED_INSUFFICIENT_OOS_WINDOWS",
            "gate_unlock": False,
            "shadow_allowed": False,
            "optimization_allowed": False,
            "production_allowed": False,
            "eligible_count": len(series_by_code),
            "required_cohort_size": cfg.required_cohort_size,
            "n_oos_windows": len(oos_folds),
            "folds": [asdict(fold) for fold in folds],
            "comparisons": [],
            "acceptance": {"passed": False, "reason": "oos_window_count_below_threshold"},
            "gate_snapshot": dict(RESEARCH_GATE_SNAPSHOT),
            "next_observation_assumption": NEXT_OBSERVATION_ASSUMPTION,
            "cohort": cohort_info,
            "input_provenance": input_provenance,
            **lane_fields,
        }

    run_executor = executor or run_t_trading
    use_default_executor = executor is None or executor is run_t_trading
    execution_nav_data = nav_data if use_default_executor else None
    snapshot_cache = FactorSnapshotCache(
        cfg.train_days + cfg.step_days + cfg.test_days
    )
    comparison_rows: list[dict[str, object]] = []
    threshold_grid_rows: list[dict[str, object]] = []
    model_records: list[dict[str, object]] = []
    cost_scenarios = (
        ("zero", 0.0),
        ("base", float(cfg.cost_bps)),
        ("stress", float(cfg.stress_cost_bps)),
    )
    for fold in folds:
        model, factor_scores = build_factor_filter_input(
            series_by_code,
            fold.train_dates,
            fold.test_dates,
            train_end_exclusive=fold.train_end_exclusive,
            forward_days=cfg.forward_days,
            top_k_factors=cfg.top_k_factors,
            selection_metric=cfg.selection_metric,
            min_ic_dates=cfg.min_ic_dates,
            min_cross_section=cfg.min_cross_section,
            min_nav=252,
            cache=snapshot_cache,
            normalized_nav_data=series_by_code,
        )
        if model is None:
            model_records.append({"fold_id": fold.fold_id, "status": "NO_VALID_FACTORS"})
            continue
        momentum_scores = build_momentum_t_scores(
            series_by_code,
            fold.train_dates,
            fold.test_dates,
            normalized_nav_data=series_by_code,
        )
        threshold_grid = build_factor_threshold_grid(
            model.train_score_distribution,
            baseline_buy=cfg.factor_buy_max,
            baseline_sell=cfg.factor_sell_min,
        )
        factor_coverage = summarize_factor_t_coverage(
            factor_scores,
            fold.test_dates,
        )
        model_records.append(
            {
                "fold_id": fold.fold_id,
                "holdout": fold.holdout,
                "status": "OK",
                "model_id": model.model_id,
                "selection_metric": cfg.selection_metric,
                "weights": model.weights,
                "stats": [asdict(stat) for stat in model.stats],
                "train_start": model.train_start,
                "train_end_exclusive": model.train_end_exclusive,
                "train_score_count": len(model.train_score_distribution),
                "score_polarity": "low_is_buy_high_is_sell",
                "train_score_distribution_summary": summarize_factor_t_distribution(
                    model.train_score_distribution
                ),
                "threshold_grid_source": "frozen_training_distribution_only",
                "threshold_grid": threshold_grid,
            }
        )
        for scenario, scenario_cost in cost_scenarios:
            for code, nav in series_by_code.items():
                # Both runs use the same original T intent.  Only the
                # filtered run receives the independent factor score map.
                momentum_results = _run_t(
                    code,
                    fold,
                    momentum_scores,
                    initial_cash=cfg.initial_cash,
                    base_buy_amount=cfg.base_buy_amount,
                    t_buy_score=cfg.t_buy_score,
                    t_sell_score=cfg.t_sell_score,
                    cost_bps=scenario_cost,
                    return_basis=cfg.return_basis,
                    executor=run_executor,
                    nav_data=execution_nav_data,
                )
                momentum_metrics = summarize_execution(
                    momentum_results,
                    nav,
                    initial_cash=cfg.initial_cash,
                    cost_bps=scenario_cost,
                )
                momentum_metrics.update(
                    {
                        "factor_coverage": None,
                        "factor_scores_available": None,
                        "factor_scores_expected": None,
                    }
                )
                baseline_daily, baseline_sha256 = _daily_artifact(
                    momentum_results,
                    retain=scenario in retained_daily_scenarios,
                )
                comparison_rows.append(
                    {
                        "fold_id": fold.fold_id,
                        "holdout": fold.holdout,
                        "code": code,
                        "strategy": "momentum_120d_t",
                        "comparison_role": "no_factor_baseline",
                        "cost_scenario": scenario,
                        "cost_bps": scenario_cost,
                        "metrics": momentum_metrics,
                        "daily": baseline_daily,
                        "daily_result_sha256": baseline_sha256,
                        "daily_retained": scenario in retained_daily_scenarios,
                        "factor_filter_enabled": False,
                        "t_score_source": "momentum_120d_t",
                        "factor_coverage": None,
                    }
                )

                factor_results: list[DayResult] = []
                factor_metrics: dict[str, object] = {}
                for threshold in threshold_grid:
                    threshold_buy = float(threshold["factor_buy_max"])
                    threshold_sell = float(threshold["factor_sell_min"])
                    candidate_results = _run_t(
                        code,
                        fold,
                        momentum_scores,
                        initial_cash=cfg.initial_cash,
                        base_buy_amount=cfg.base_buy_amount,
                        t_buy_score=cfg.t_buy_score,
                        t_sell_score=cfg.t_sell_score,
                        cost_bps=scenario_cost,
                        return_basis=cfg.return_basis,
                        executor=run_executor,
                        factor_t_scores=factor_scores,
                        factor_buy_max=threshold_buy,
                        factor_sell_min=threshold_sell,
                        factor_model_id=model.model_id,
                        nav_data=execution_nav_data,
                    )
                    candidate_metrics = summarize_execution(
                        candidate_results,
                        nav,
                        initial_cash=cfg.initial_cash,
                        cost_bps=scenario_cost,
                    )
                    candidate_metrics.update(
                        {
                            "factor_coverage": factor_coverage["coverage"],
                            "factor_scores_available": factor_coverage["available"],
                            "factor_scores_expected": factor_coverage["expected"],
                        }
                    )
                    candidate_metrics.update(
                        relative_to_no_factor_baseline(
                            candidate_metrics,
                            momentum_metrics,
                        )
                    )
                    is_baseline_threshold = threshold["role"] == "baseline"
                    if is_baseline_threshold:
                        factor_results = candidate_results
                        factor_metrics = candidate_metrics
                    candidate_daily, candidate_sha256 = _daily_artifact(
                        candidate_results,
                        retain=is_baseline_threshold and scenario in retained_daily_scenarios,
                    )
                    candidate_row = {
                        "fold_id": fold.fold_id,
                        "holdout": fold.holdout,
                        "code": code,
                        "strategy": "factor_t" if is_baseline_threshold else "factor_t_threshold_grid",
                        "comparison_role": "factor_filter",
                        "cost_scenario": scenario,
                        "cost_bps": scenario_cost,
                        "metrics": candidate_metrics,
                        "daily": candidate_daily,
                        "daily_result_sha256": candidate_sha256,
                        "daily_retained": is_baseline_threshold and scenario in retained_daily_scenarios,
                        "factor_filter_enabled": True,
                        "t_score_source": "momentum_120d_t",
                        "factor_model_id": model.model_id,
                        "factor_score_polarity": "low_is_buy_high_is_sell",
                        "factor_buy_max": threshold_buy,
                        "factor_sell_min": threshold_sell,
                        "buy_percentile": threshold["buy_percentile"],
                        "sell_percentile": threshold["sell_percentile"],
                        "threshold_id": threshold["threshold_id"],
                        "threshold_role": threshold["role"],
                        "threshold_source": "training_distribution_only",
                        "factor_coverage": factor_coverage["coverage"],
                        "factor_scores_available": factor_coverage["available"],
                        "factor_scores_expected": factor_coverage["expected"],
                    }
                    comparison_rows.append(candidate_row)
                    threshold_grid_rows.append(
                        {
                            **candidate_row,
                            "selection_status": "baseline_saved" if is_baseline_threshold else "not_selected",
                        }
                    )
                baselines = summarize_baselines(
                    nav,
                    fold.test_dates,
                    initial_cash=cfg.initial_cash,
                    cost_bps=scenario_cost,
                    exposure_matched_metrics=factor_metrics,
                )
                for strategy, metrics in baselines.items():
                    comparison_rows.append(
                        {
                            "fold_id": fold.fold_id,
                            "holdout": fold.holdout,
                            "code": code,
                            "strategy": strategy,
                            "cost_scenario": scenario,
                            "cost_bps": scenario_cost,
                            "metrics": metrics,
                            "daily": [],
                            "daily_result_sha256": None,
                            "daily_retained": False,
                        }
                    )

    summaries = [
        _summarize_rows(comparison_rows, strategy, scenario)
        for strategy in ("factor_t", "momentum_120d_t")
        for scenario, _ in cost_scenarios
    ]
    holdout_summaries = [
        _summarize_rows(comparison_rows, strategy, scenario, holdout=True)
        for strategy in ("factor_t", "momentum_120d_t")
        for scenario, _ in cost_scenarios
    ]
    base_factor = next(
        (row for row in summaries if row["strategy"] == "factor_t" and row["cost_scenario"] == "base"),
        {},
    )
    stress_factor = next(
        (
            row
            for row in summaries
            if row["strategy"] == "factor_t" and row["cost_scenario"] == "stress"
        ),
        {},
    )
    valid_oos_fold_ids = {
        str(record["fold_id"])
        for record in model_records
        if record.get("status") == "OK" and not record.get("holdout")
    }
    holdout_folds = [fold for fold in folds if fold.holdout]
    valid_holdout_fold_ids = {
        str(record["fold_id"])
        for record in model_records
        if record.get("status") == "OK" and record.get("holdout")
    }
    holdout_locked = len(holdout_folds) == 1 and valid_holdout_fold_ids == {
        holdout_folds[0].fold_id
    }
    max_drawdown_rows_ok = True
    for factor_row in comparison_rows:
        if (
            factor_row.get("strategy") != "factor_t"
            or factor_row.get("cost_scenario") != "base"
            or factor_row.get("holdout")
        ):
            continue
        hold_row = next(
            (
                row
                for row in comparison_rows
                if row.get("fold_id") == factor_row.get("fold_id")
                and row.get("code") == factor_row.get("code")
                and row.get("cost_scenario") == "base"
                and row.get("strategy") == "hold"
            ),
            None,
        )
        if hold_row is None:
            max_drawdown_rows_ok = False
            break
        factor_dd = float(factor_row["metrics"]["max_drawdown"])
        hold_dd = float(hold_row["metrics"]["max_drawdown"])
        if factor_dd < hold_dd - 0.05:
            max_drawdown_rows_ok = False
            break
    base_exposure_matched_positive = (base_factor.get("exposure_matched_alpha_mean") or 0.0) > 0
    acceptance = {
        "passed": False,
        "reason": "research_result_is_not_an_approval_or_gate_unlock",
        "criteria": {
            "cohort_size": len(series_by_code) >= cfg.required_cohort_size,
            "five_year_history": all(len(nav) >= cfg.minimum_history_years * 252 for nav in series_by_code.values()),
            "oos_windows": len(valid_oos_fold_ids) >= cfg.min_oos_windows,
            "aggregate_alpha_positive": (base_factor.get("aggregate_alpha_mean") or 0.0) > 0,
            "median_alpha_positive": (base_factor.get("median_alpha") or 0.0) > 0,
            "positive_window_ratio_at_least_60pct": (base_factor.get("positive_window_ratio") or 0.0) >= 0.60,
            "bootstrap_lower_95_positive": (base_factor.get("bootstrap_lower_95") or 0.0) > 0,
            "not_only_lower_exposure": base_exposure_matched_positive,
            "max_drawdown_not_worse_than_hold_by_5pp": max_drawdown_rows_ok,
            "cost_scenarios_reported": len(cost_scenarios) == 3,
            "base_and_stress_conclusion_not_erased": (
                (base_factor.get("aggregate_alpha_mean") or 0.0) > 0
                and (stress_factor.get("aggregate_alpha_mean") or 0.0) > 0
            ),
            "holdout_locked": holdout_locked,
        },
    }
    acceptance["passed"] = all(bool(value) for value in acceptance["criteria"].values())
    acceptance["reason"] = (
        "criteria_passed_but_research_only_no_gate_unlock"
        if acceptance["passed"]
        else "one_or_more_research_acceptance_criteria_failed"
    )
    result: dict[str, object] = {
        "research_only": True,
        "status": "BACKTEST_CREDIBILITY_BLOCKED",
        "research_status": "RESEARCH_COMPLETED_NOT_ACCEPTED",
        "gate_snapshot": dict(RESEARCH_GATE_SNAPSHOT),
        "gate_unlock": False,
        "shadow_allowed": False,
        "optimization_allowed": False,
        "production_allowed": False,
        "next_observation_assumption": NEXT_OBSERVATION_ASSUMPTION,
        "cohort": cohort_info,
        "input_provenance": input_provenance,
        **lane_fields,
        "contract": {
            "return_basis": cfg.return_basis,
            "nav_basis_used": "unit_nav_or_legacy_nav_only",
            "source_credibility": input_provenance["source_credibility"],
            "missing_source_fields": input_provenance["missing_source_fields"],
            "unknown_source_fields": input_provenance["unknown_source_fields"],
            "next_observation_assumption": NEXT_OBSERVATION_ASSUMPTION,
            "signal_uses_nav_before_signal_date": True,
            "execution_policy": "next_available_unit_nav",
            "fees_and_lots_delegated_to": "core.trading.run_t_trading",
            "thresholds_frozen": {"buy": cfg.t_buy_score, "sell": cfg.t_sell_score},
            "factor_filter_thresholds": {
                "buy_max": cfg.factor_buy_max,
                "sell_min": cfg.factor_sell_min,
                "comparison_baseline": True,
            },
            "factor_score_polarity": "low_is_buy_high_is_sell",
            "factor_scores_are_filter_only": True,
            "threshold_selection": "reported_candidates_not_auto_selected",
            "holdout_fraction": cfg.holdout_fraction,
        },
        "config": asdict(cfg),
        "calendar_scope": (
            "explicit_date_calendar"
            if date_calendar is not None
            else "union_of_input_dates"
        ),
        "daily_retention": {
            "retained_scenarios": sorted(retained_daily_scenarios),
            "active_strategies": [
                "factor_t",
                "factor_t_threshold_grid",
                "momentum_120d_t",
            ],
            "omitted_daily_paths_still_hashed": True,
        },
        "factor_filter": {
            "enabled_for_filtered_strategy": True,
            "t_score_source": "momentum_120d_t",
            "selection_metric": cfg.selection_metric,
            "model_ids": [
                str(record["model_id"])
                for record in model_records
                if record.get("status") == "OK"
            ],
            "score_polarity": "low_is_buy_high_is_sell",
            "threshold_grid_source": "each_fold_training_distribution_only",
            "baseline": {
                "factor_buy_max": cfg.factor_buy_max,
                "factor_sell_min": cfg.factor_sell_min,
            },
            "selection_status": "no_candidate_auto_selected",
            "risk_exit_intercepts_reported": True,
        },
        "folds": [asdict(fold) for fold in folds],
        "holdout": {
            "fold_ids": [fold.fold_id for fold in holdout_folds],
            "model_ids": sorted(valid_holdout_fold_ids),
            "included_in_oos_summaries": False,
            "selection_metric": cfg.selection_metric,
            "threshold_source": "holdout_model_training_distribution_only",
        },
        "models": model_records,
        "comparisons": comparison_rows,
        "threshold_grid": threshold_grid_rows,
        "threshold_grid_summary": summarize_factor_threshold_grid(threshold_grid_rows),
        "summaries": summaries,
        "holdout_summaries": holdout_summaries,
        "acceptance": acceptance,
    }
    return result


def _file_sha256(path: Path) -> str | None:
    if not path.exists() or not path.is_file():
        return None
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def _input_provenance(
    nav_data: Mapping[str, pd.Series | pd.DataFrame],
    *,
    metadata_by_code: Mapping[str, Mapping[str, object]] | None = None,
) -> dict[str, object]:
    metadata_map = metadata_by_code or {}
    records: list[dict[str, object]] = []
    for raw_code in sorted(nav_data, key=str):
        code = str(raw_code)
        frame = nav_data[raw_code]
        attrs = getattr(frame, "attrs", {}) if hasattr(frame, "attrs") else {}
        frame_metadata = attrs.get("source_metadata")
        metadata = dict(frame_metadata) if isinstance(frame_metadata, Mapping) else {}
        metadata.update(
            {
                str(key): value
                for key, value in (metadata_map.get(code) or {}).items()
                if value not in (None, "")
            }
        )
        source_path_text = str(
            attrs.get("source_path")
            or metadata.get("source_path")
            or metadata.get("path")
            or ""
        ).strip()
        source_path = Path(source_path_text) if source_path_text else None
        actual_sha256 = _file_sha256(source_path) if source_path is not None else None
        declared_sha256 = str(metadata.get("sha256") or "").strip() or None
        hash_verified = bool(
            actual_sha256
            and declared_sha256
            and actual_sha256.lower() == declared_sha256.lower()
        )
        if source_path is None and metadata.get("sha256_verified") is True:
            hash_verified = _valid_sha256(declared_sha256)
        source_record = _source_metadata_record(
            code,
            metadata,
            raw_file_sha256=actual_sha256,
            raw_file_path=str(source_path) if source_path is not None else None,
        )
        source_record["sha256_verified"] = hash_verified
        source_record["raw_file_sha256"] = actual_sha256 or (
            declared_sha256 if hash_verified else None
        )
        source_record["file_hash_status"] = (
            "verified"
            if hash_verified
            else "missing"
            if not declared_sha256
            else "mismatch_or_unverified"
        )
        source_record["frame_sha256"] = _frame_hash(frame)
        observation_records = extract_observation_records(metadata)
        observation_status = str(
            metadata.get("interface_observation_status") or INTERFACE_UNKNOWN
        ).strip().upper()
        explicit_records = [
            record
            for record in observation_records
            if str(
                record.get("observation_status")
                or record.get("interface_observation_status")
                or observation_status
            ).strip().upper()
            == INTERFACE_EXPLICIT_OBSERVED
        ]
        observation_dates = sorted(
            {
                parsed
                for record in explicit_records
                if (parsed := parse_observation_date(record.get("date") or record.get("nav_date")))
            }
        )
        response_hashes = sorted(
            {
                str(record.get("response_sha256") or record.get("raw_response_sha256") or "")
                .strip()
                .lower()
                for record in explicit_records
                if valid_sha256(record.get("response_sha256") or record.get("raw_response_sha256"))
            }
        )
        source_record["interface_provenance"] = {
            "observation_status": observation_status
            if observation_status in {INTERFACE_EXPLICIT_OBSERVED, INTERFACE_NOT_OBSERVED}
            else INTERFACE_UNKNOWN,
            "interface_observed_research_only": bool(
                metadata.get("interface_observed_research_only") is True
                and observation_status == INTERFACE_EXPLICIT_OBSERVED
            ),
            "observation_row_count": len(explicit_records),
            "unique_date_count": len(observation_dates),
            "date_start": observation_dates[0] if observation_dates else None,
            "date_end": observation_dates[-1] if observation_dates else None,
            "response_sha256": response_hashes,
            "csv_sha256": declared_sha256,
            "observations": explicit_records,
        }
        records.append(source_record)

    missing_fields = sorted(
        {
            str(field)
            for record in records
            for field in record.get("missing_source_fields", [])
        }
    )
    return {
        "source_credibility": "UNVERIFIED",
        "missing_source_fields": missing_fields,
        "unknown_source_fields": {field: "UNKNOWN" for field in missing_fields},
        "next_observation_assumption": NEXT_OBSERVATION_ASSUMPTION,
        "inputs": records,
        "interface_provenance_by_code": {
            str(record["code"]): dict(record.get("interface_provenance") or {})
            for record in records
        },
        "interface_observed_research_only": False,
    }


def _cohort_summary(
    cohort: Mapping[str, object] | None,
    *,
    fund_codes: Sequence[str],
) -> dict[str, object]:
    if cohort is None:
        return {
            "lane": "direct_fixture_or_api",
            "required_cohort_size": None,
            "eligible_count": len(fund_codes),
            "eligible_codes": sorted(str(code) for code in fund_codes),
            "status": "NOT_APPLICABLE",
        }
    return {
        "lane": str(cohort.get("lane") or "strict"),
        "status": str(cohort.get("status") or "UNKNOWN"),
        "required_cohort_size": cohort.get("required_cohort_size"),
        "minimum_history_years": cohort.get("criteria", {}).get("minimum_history_years")
        if isinstance(cohort.get("criteria"), Mapping)
        else None,
        "minimum_observations": cohort.get("minimum_observations"),
        "eligible_count": cohort.get("eligible_count", len(fund_codes)),
        "eligible_codes": sorted(
            str(code) for code in (cohort.get("eligible_codes") or fund_codes)
        ),
    }


def _frame_hash(frame: pd.Series | pd.DataFrame) -> str:
    series = normalize_nav_series(frame)
    payload = [[date.strftime("%Y-%m-%d"), float(value)] for date, value in series.items()]
    return canonical_json_sha256(payload)


def build_manifest(
    nav_data: Mapping[str, pd.Series | pd.DataFrame],
    *,
    config: BridgeConfig,
    start: object | None = None,
    end: object | None = None,
    cohort: Mapping[str, object] | None = None,
    metadata_by_code: Mapping[str, Mapping[str, object]] | None = None,
    retain_daily_scenarios: Sequence[str] | None = None,
) -> dict[str, object]:
    """Build a deterministic manifest without volatile timestamps."""

    normalized = normalize_nav_data(nav_data)
    input_provenance = _input_provenance(
        nav_data,
        metadata_by_code=metadata_by_code,
    )
    provenance_by_code = {
        str(record["code"]): record
        for record in input_provenance["inputs"]
        if isinstance(record, Mapping) and record.get("code") is not None
    }
    nav_inputs: list[dict[str, object]] = []
    for code in sorted(normalized):
        provenance = dict(provenance_by_code.get(code) or {})
        provenance.update(
            {
                "code": code,
                "row_count": len(normalized[code]),
                "coverage_start": normalized[code].index[0].strftime("%Y-%m-%d"),
                "coverage_end": normalized[code].index[-1].strftime("%Y-%m-%d"),
                "frame_sha256": _frame_hash(normalized[code]),
            }
        )
        nav_inputs.append(provenance)
    manifest: dict[str, object] = {
        "manifest_version": 2,
        "research_only": True,
        "gate_snapshot": dict(RESEARCH_GATE_SNAPSHOT),
        "gate_unlock": False,
        "shadow_allowed": False,
        "optimization_allowed": False,
        "production_allowed": False,
        "status": "BACKTEST_CREDIBILITY_BLOCKED",
        "fund_codes": sorted(normalized),
        "nav_basis": config.return_basis,
        "research_input_lane": config.research_input_lane,
        "interface_observed_research_only": config.research_input_lane
        == "interface_observed_research_only",
        "interface_provenance": input_provenance.get(
            "interface_provenance_by_code", {}
        ),
        "source_credibility": input_provenance["source_credibility"],
        "source_approval_status": "not_approved",
        "next_observation_assumption": NEXT_OBSERVATION_ASSUMPTION,
        "missing_source_fields": input_provenance["missing_source_fields"],
        "unknown_source_fields": input_provenance["unknown_source_fields"],
        "cohort": _cohort_summary(cohort, fund_codes=list(normalized)),
        "date_range": {
            "start": pd.Timestamp(start).strftime("%Y-%m-%d") if start is not None else None,
            "end": pd.Timestamp(end).strftime("%Y-%m-%d") if end is not None else None,
        },
        "config": asdict(config),
        "daily_retention": {
            "retained_scenarios": sorted(
                set(COST_SCENARIO_NAMES)
                if retain_daily_scenarios is None
                else {str(value) for value in retain_daily_scenarios}
            ),
            "active_strategies": [
                "factor_t",
                "factor_t_threshold_grid",
                "momentum_120d_t",
            ],
            "omitted_daily_paths_still_hashed": True,
        },
        "factor_names": list(NAV_FACTOR_NAMES),
        "factor_filter": {
            "enabled_for_filtered_strategy": True,
            "t_score_source": "momentum_120d_t",
            "selection_metric": config.selection_metric,
            "score_polarity": "low_is_buy_high_is_sell",
            "threshold_grid_source": "fold_training_distribution_only",
            "baseline": {
                "factor_buy_max": config.factor_buy_max,
                "factor_sell_min": config.factor_sell_min,
            },
            "selection_status": "no_candidate_auto_selected",
        },
        "execution_policy": "next_available_unit_nav",
        "timing_assumptions": {
            "next_observation_assumption": NEXT_OBSERVATION_ASSUMPTION,
            "publication_at": "UNKNOWN",
            "available_at": "UNKNOWN",
        },
        "input_provenance": input_provenance,
        "nav_inputs": nav_inputs,
    }
    canonical = json.loads(json.dumps(manifest, ensure_ascii=False, sort_keys=True))
    return {**canonical, "manifest_sha256": canonical_json_sha256(canonical)}


def build_result_hash(result: Mapping[str, object]) -> str:
    """Hash canonical research content, excluding no result fields."""

    return canonical_json_sha256(result)


def _assert_tmp_output(path: Path) -> Path:
    resolved = path.resolve()
    tmp_root = Path("D:/tmp").resolve()
    try:
        resolved.relative_to(tmp_root)
    except ValueError as exc:
        raise ValueError(f"research output must remain under {tmp_root}") from exc
    return resolved


def write_blocked_diagnostic(report: Mapping[str, object], out_dir: Path) -> Path:
    output_dir = _assert_tmp_output(out_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    payload = dict(report)
    payload.update(
        {
            "research_only": True,
            "gate_unlock": False,
            "shadow_allowed": False,
            "optimization_allowed": False,
            "production_allowed": False,
            "gate_snapshot": dict(RESEARCH_GATE_SNAPSHOT),
        }
    )
    payload["canonical_result_hash"] = build_result_hash(payload)
    path = output_dir / "cohort_diagnostic.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def write_research_outputs(
    manifest: Mapping[str, object],
    result: Mapping[str, object],
    out_dir: Path,
) -> tuple[Path, Path]:
    output_dir = _assert_tmp_output(out_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_payload = dict(manifest)
    result_payload = dict(result)
    for payload in (manifest_payload, result_payload):
        payload.update(
            {
                "research_only": True,
                "gate_unlock": False,
                "shadow_allowed": False,
                "optimization_allowed": False,
                "production_allowed": False,
                "gate_snapshot": dict(RESEARCH_GATE_SNAPSHOT),
            }
        )
    result_payload["canonical_result_hash"] = build_result_hash(result_payload)
    manifest_path = output_dir / "manifest.json"
    result_path = output_dir / "result.json"
    manifest_path.write_text(
        json.dumps(manifest_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    result_path.write_text(
        json.dumps(result_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest_path, result_path


def _load_nav_inputs(
    codes: Sequence[str],
    return_basis: str,
    *,
    nav_dir: Path | None = None,
) -> dict[str, pd.DataFrame]:
    loaded: dict[str, pd.DataFrame] = {}
    for code in sorted({str(value).zfill(6) if str(value).isdigit() else str(value) for value in codes}):
        if nav_dir is None or nav_dir.resolve() == DEFAULT_NAV_DIR.resolve():
            frame = load_fund_nav(code, return_basis=return_basis)
        else:
            path = nav_dir / f"{code}.csv"
            if not path.exists():
                continue
            try:
                frame = load_nav_csv_with_metadata(path)
            except (OSError, ValueError, pd.errors.ParserError):
                continue
            normalized_basis = str(return_basis or "").strip()
            basis_columns = {
                "adjusted_nav_research_candidate": ("adjusted_nav",),
                "acc_nav_research_only": ("acc_nav",),
                "unit_nav_unadjusted_research_only": ("unit_nav", "nav"),
            }
            candidates = [
                column
                for column in basis_columns.get(normalized_basis, ("unit_nav", "nav"))
                if column in frame.columns
            ]
            if not candidates:
                continue
            frame.attrs["code"] = code
            frame.attrs["source_path"] = str(path)
            frame.attrs["source_metadata"] = load_nav_source_metadata(code, path)
            frame.attrs["return_nav_selection"] = {
                "selected_column": candidates[0],
                "return_basis": return_basis,
            }
        if frame is not None:
            loaded[code] = frame
    return loaded


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Research-only NAV factor to T bridge")
    parser.add_argument(
        "--research-only",
        action="store_true",
        help="use the personal research cohort; source identity may remain unverified",
    )
    parser.add_argument(
        "--research-input-lane",
        choices=tuple(sorted(RESEARCH_INPUT_LANES)),
        default=DEFAULT_RESEARCH_INPUT_LANE,
        help="explicit input lane; interface observations are research-only",
    )
    parser.add_argument("--diagnose-only", action="store_true", help="only run the read-only cohort diagnostic")
    parser.add_argument("--codes", default="", help="comma-separated eligible codes; default uses the diagnostic cohort")
    parser.add_argument("--start", default=None, help="optional research start date")
    parser.add_argument("--end", default=None, help="optional research end date")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--nav-dir", type=Path, default=DEFAULT_NAV_DIR)
    parser.add_argument("--funds-universe", type=Path, default=DEFAULT_FUNDS_UNIVERSE_PATH)
    parser.add_argument(
        "--cohort",
        type=Path,
        default=None,
        help="explicit READY_FOR_RESEARCH cohort JSON for a staging-only replay",
    )
    parser.add_argument(
        "--compact-daily",
        action="store_true",
        help="retain only base-cost active-strategy daily paths; hash omitted paths",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    explicit_lane = (
        args.research_input_lane
        if args.research_input_lane != DEFAULT_RESEARCH_INPUT_LANE
        else None
    )
    cfg = BridgeConfig(
        research_input_lane=args.research_input_lane,
    )
    diagnostic = collect_cohort_diagnostic(
        manifest_path=args.manifest,
        nav_dir=args.nav_dir,
        funds_universe_path=args.funds_universe,
        cohort_path=args.cohort,
        required_size=cfg.required_cohort_size,
        minimum_history_years=cfg.minimum_history_years,
        minimum_observations=cfg.minimum_observations,
        research_only=bool(args.research_only),
        research_input_lane=explicit_lane,
    )
    if args.diagnose_only or diagnostic.get("status") != "READY_FOR_RESEARCH":
        path = write_blocked_diagnostic(diagnostic, args.out_dir)
        print(
            json.dumps(
                {
                    "status": diagnostic.get("status"),
                    "path": str(path),
                    "research_only": True,
                    "gate_unlock": False,
                    "shadow_allowed": False,
                    "optimization_allowed": False,
                    "production_allowed": False,
                },
                ensure_ascii=False,
            )
        )
        return 2 if diagnostic.get("status") != "READY_FOR_RESEARCH" else 0

    requested = [value.strip() for value in str(args.codes).split(",") if value.strip()]
    codes = requested or [str(value) for value in diagnostic.get("eligible_codes", [])]
    eligible_codes = {
        str(value).zfill(6) if str(value).isdigit() else str(value)
        for value in diagnostic.get("eligible_codes", [])
    }
    codes = [str(value).zfill(6) if str(value).isdigit() else str(value) for value in codes]
    outside_codes = sorted(set(codes) - eligible_codes)
    if outside_codes:
        diagnostic["status"] = "BLOCKED_REQUESTED_CODES_OUTSIDE_COHORT"
        diagnostic["requested_codes_outside_cohort"] = outside_codes
        path = write_blocked_diagnostic(diagnostic, args.out_dir)
        print(
            json.dumps(
                {
                    "status": diagnostic["status"],
                    "path": str(path),
                    "research_only": True,
                    "gate_unlock": False,
                    "shadow_allowed": False,
                    "optimization_allowed": False,
                    "production_allowed": False,
                },
                ensure_ascii=False,
            )
        )
        return 2
    required_code_count = int(
        diagnostic.get("required_cohort_size") or cfg.required_cohort_size
    )
    if len(codes) < required_code_count:
        diagnostic["status"] = "BLOCKED_COHORT_INSUFFICIENT"
        diagnostic["requested_code_count"] = len(codes)
        path = write_blocked_diagnostic(diagnostic, args.out_dir)
        print(
            json.dumps(
                {
                    "status": diagnostic["status"],
                    "path": str(path),
                    "research_only": True,
                    "gate_unlock": False,
                    "shadow_allowed": False,
                    "optimization_allowed": False,
                    "production_allowed": False,
                },
                ensure_ascii=False,
            )
        )
        return 2

    if args.nav_dir.resolve() == DEFAULT_NAV_DIR.resolve():
        nav_data = _load_nav_inputs(codes, cfg.return_basis)
    else:
        nav_data = _load_nav_inputs(codes, cfg.return_basis, nav_dir=args.nav_dir)
    if len(nav_data) < required_code_count:
        diagnostic["status"] = "BLOCKED_NAV_LOAD_INCOMPLETE"
        diagnostic["loaded_code_count"] = len(nav_data)
        path = write_blocked_diagnostic(diagnostic, args.out_dir)
        print(
            json.dumps(
                {
                    "status": diagnostic["status"],
                    "path": str(path),
                    "research_only": True,
                    "gate_unlock": False,
                    "shadow_allowed": False,
                    "optimization_allowed": False,
                    "production_allowed": False,
                },
                ensure_ascii=False,
            )
        )
        return 2

    metadata_by_code = diagnostic.get("source_metadata_by_code")
    if not isinstance(metadata_by_code, Mapping):
        metadata_by_code = {}
    loaded_provenance = _input_provenance(
        nav_data,
        metadata_by_code=metadata_by_code,
    )
    hash_failures = [
        record
        for record in loaded_provenance["inputs"]
        if isinstance(record, Mapping) and record.get("sha256_verified") is not True
    ]
    if hash_failures:
        diagnostic["status"] = "BLOCKED_NAV_HASH_VERIFICATION"
        diagnostic["hash_failures"] = [
            {
                "code": record.get("code"),
                "file_hash_status": record.get("file_hash_status"),
                "raw_file_path": record.get("raw_file_path"),
            }
            for record in hash_failures
        ]
        path = write_blocked_diagnostic(diagnostic, args.out_dir)
        print(
            json.dumps(
                {
                    "status": diagnostic["status"],
                    "path": str(path),
                    "research_only": True,
                    "gate_unlock": False,
                    "shadow_allowed": False,
                    "optimization_allowed": False,
                    "production_allowed": False,
                },
                ensure_ascii=False,
            )
        )
        return 2
    manifest = build_manifest(
        nav_data,
        config=cfg,
        start=args.start,
        end=args.end,
        cohort=diagnostic,
        metadata_by_code=metadata_by_code,
        retain_daily_scenarios=("base",) if args.compact_daily else None,
    )
    result = run_research(
        nav_data,
        config=cfg,
        start=args.start,
        end=args.end,
        enforce_cohort=True,
        cohort=diagnostic,
        metadata_by_code=metadata_by_code,
        research_input_lane=args.research_input_lane,
        retain_daily_scenarios=("base",) if args.compact_daily else None,
    )
    result["manifest_sha256"] = manifest.get("manifest_sha256")
    manifest_path, result_path = write_research_outputs(manifest, result, args.out_dir)
    print(
        json.dumps(
            {
                "status": result.get("status"),
                "manifest_sha256": manifest.get("manifest_sha256"),
                "canonical_result_hash": build_result_hash(result),
                "manifest_path": str(manifest_path),
                "result_path": str(result_path),
                "research_only": True,
                "gate_unlock": False,
                "shadow_allowed": False,
                "optimization_allowed": False,
                "production_allowed": False,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
