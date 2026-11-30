"""Fund-profile routing and strict fund-factor scoring.

This module is research-only.  It records the route and model used for every
candidate and never changes the production Gate.
"""

from __future__ import annotations

import math
import logging
from dataclasses import dataclass
from typing import Iterable, Mapping, Sequence

import pandas as pd

from core.backtest.data import BacktestData, FundCandidate, ScoredFund
from core.backtest.fund_profile import (
    DOMESTIC_FUND,
    QDII_FUND,
    FundProfileRegistry,
    PROFILE_TABLE,
)

log = logging.getLogger(__name__)

VALID = "valid"
NOT_APPLICABLE = "not_applicable"
MISSING_DATA = "missing_data"
UNKNOWN_PROFILE = "unknown_profile"

NAV_MODEL_FACTORS: tuple[str, ...] = (
    "sharpe",
    "calmar",
    "max_dd",
    "volatility",
    "consistency",
    "ann_ret",
)
NAV_MODEL_WEIGHTS: dict[str, float] = {
    "sharpe": 0.25,
    "calmar": 0.20,
    "max_dd": -0.15,
    "volatility": -0.10,
    "consistency": 0.15,
    "ann_ret": 0.15,
}
DEFAULT_AUDIT_FACTORS: tuple[str, ...] = (*NAV_MODEL_FACTORS, "policy", "industry")


@dataclass(frozen=True)
class FundModel:
    model_id: str
    route: str
    factor_weights: Mapping[str, float]
    not_applicable_factors: tuple[str, ...] = ("policy", "industry")

    @property
    def required_factors(self) -> tuple[str, ...]:
        return tuple(self.factor_weights)


FUND_MODELS: dict[str, FundModel] = {
    DOMESTIC_FUND: FundModel("domestic_fund_v1", DOMESTIC_FUND, dict(NAV_MODEL_WEIGHTS)),
    QDII_FUND: FundModel("qdii_fund_v1", QDII_FUND, dict(NAV_MODEL_WEIGHTS)),
}
MODEL_REGISTRY = FUND_MODELS


@dataclass(frozen=True)
class FactorAssessment:
    status_by_factor: Mapping[str, str]
    raw_score: float | None = None


def _finite(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _as_of_timestamp(as_of: object) -> pd.Timestamp | None:
    try:
        timestamp = pd.Timestamp(as_of)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(timestamp) else timestamp


def _compute_nav_values(
    data: BacktestData,
    candidate: FundCandidate,
    as_of: object,
    required_factors: Sequence[str],
) -> dict[str, float]:
    """Compute NAV values without inventing a value for a missing factor."""
    from core.factor_utils import compute_nav_factors

    missing = {factor: None for factor in required_factors}
    nav = data.nav_cache.get(candidate.code)
    boundary = _as_of_timestamp(as_of)
    if nav is None or boundary is None:
        return {}
    try:
        index = pd.to_datetime(nav.index, errors="coerce")
        if bool(pd.isna(index).any()):
            return {}
        subset = nav.loc[index <= boundary]
        if len(subset) < 252:
            return {}
        factors = compute_nav_factors(subset.to_numpy(dtype=float), min_nav=252)
    except (TypeError, ValueError, KeyError):
        return {}
    if not factors:
        return {}

    values: dict[str, float] = {}
    for factor in required_factors:
        value = _finite(factors.get(factor))
        if value is not None:
            values[factor] = value
    return values


def _strict_realtime_assessment(
    data: BacktestData,
    candidate: FundCandidate,
    as_of: object,
    model: FundModel,
) -> FactorAssessment:
    values = _compute_nav_values(data, candidate, as_of, model.required_factors)
    statuses = {
        factor: (VALID if factor in values else MISSING_DATA)
        for factor in model.required_factors
    }
    if any(status != VALID for status in statuses.values()):
        return FactorAssessment(statuses)
    score = sum(values[factor] * float(weight) for factor, weight in model.factor_weights.items())
    return FactorAssessment(statuses, score if math.isfinite(score) else None)


def _cached_assessments(
    data: BacktestData,
    candidates: Sequence[FundCandidate],
    as_of: object,
    model: FundModel,
) -> dict[str, FactorAssessment] | None:
    """Read the strict cache contract; None means use the NAV fallback."""
    try:
        scores = data.cache_weighted_scores(
            as_of,
            dict(model.factor_weights),
            {str(candidate.code) for candidate in candidates},
        )
    except Exception as exc:  # cache is an optional research accelerator
        log.warning("factor cache read failed for %s: %s", model.model_id, exc)
        return None
    if scores is None:
        return None

    assessments: dict[str, FactorAssessment] = {}
    for candidate in candidates:
        raw = _finite(scores.get(str(candidate.code)))
        if raw is None:
            statuses = {factor: MISSING_DATA for factor in model.required_factors}
            assessments[str(candidate.code)] = FactorAssessment(statuses)
            continue
        statuses = {factor: VALID for factor in model.required_factors}
        assessments[str(candidate.code)] = FactorAssessment(statuses, raw)
    return assessments


def _normalize_scores(raw_scores: Mapping[str, float]) -> dict[str, float]:
    """Normalize one route only; no cross-route percentile comparison."""
    finite = {code: value for code, value in raw_scores.items() if _finite(value) is not None}
    if not finite:
        return {}
    if len(finite) == 1:
        return {next(iter(finite)): 0.5}
    ordered = sorted(finite, key=lambda code: (finite[code], code))
    denominator = max(len(ordered) - 1, 1)
    return {code: index / denominator for index, code in enumerate(ordered)}


def _unscored(
    candidate: FundCandidate,
    *,
    score_status: str,
    route: str | None,
    model_id: str | None,
    reason_codes: Iterable[str],
    valid_factors: Iterable[str] = (),
    not_applicable_factors: Iterable[str] = (),
    missing_factors: Iterable[str] = (),
) -> ScoredFund:
    return ScoredFund(
        code=candidate.code,
        name=candidate.name,
        sector=candidate.sector,
        quality_score=-1.0,
        score_status=score_status,
        route=route,
        model_id=model_id,
        reason_codes=tuple(reason_codes),
        valid_factors=tuple(valid_factors),
        not_applicable_factors=tuple(not_applicable_factors),
        missing_factors=tuple(missing_factors),
    )


def _score_approved_group(
    candidates: Sequence[FundCandidate],
    data: BacktestData,
    as_of: object,
    model: FundModel,
) -> dict[str, ScoredFund]:
    cached = _cached_assessments(data, candidates, as_of, model)
    assessments = (
        cached
        if cached is not None
        else {
            candidate.code: _strict_realtime_assessment(data, candidate, as_of, model)
            for candidate in candidates
        }
    )
    raw_scores = {
        code: assessment.raw_score
        for code, assessment in assessments.items()
        if assessment.raw_score is not None
    }
    normalized = _normalize_scores(raw_scores)
    output: dict[str, ScoredFund] = {}
    for candidate in candidates:
        assessment = assessments.get(candidate.code)
        if assessment is None:
            assessment = FactorAssessment({factor: MISSING_DATA for factor in model.required_factors})
        valid = tuple(factor for factor, status in assessment.status_by_factor.items() if status == VALID)
        missing = tuple(factor for factor, status in assessment.status_by_factor.items() if status == MISSING_DATA)
        score = normalized.get(candidate.code)
        if score is None:
            output[candidate.code] = _unscored(
                candidate,
                score_status="missing_data",
                route=model.route,
                model_id=model.model_id,
                reason_codes=("missing_required_factor",),
                valid_factors=valid,
                not_applicable_factors=model.not_applicable_factors,
                missing_factors=missing or model.required_factors,
            )
            continue
        output[candidate.code] = ScoredFund(
            code=candidate.code,
            name=candidate.name,
            sector=candidate.sector,
            quality_score=float(score),
            score_status="scored",
            route=model.route,
            model_id=model.model_id,
            reason_codes=(),
            valid_factors=valid,
            not_applicable_factors=model.not_applicable_factors,
            missing_factors=missing,
        )
    return output


def score_routed(
    candidates: Sequence[FundCandidate],
    data: BacktestData,
    as_of: object,
    *,
    profile_registry: FundProfileRegistry | None = None,
    profile_path: object | None = None,
) -> list[ScoredFund]:
    """Score candidates through their approved profile route.

    Unknown, unapproved, expired, conflicting, or incomplete candidates stay
    in the returned audit set with ``quality_score=-1`` and never enter a
    route's normalized ranking.
    """
    if not candidates:
        return []
    registry = profile_registry or FundProfileRegistry.from_csv(profile_path or PROFILE_TABLE)
    grouped: dict[str, list[FundCandidate]] = {route: [] for route in FUND_MODELS}
    result: dict[str, ScoredFund] = {}
    for candidate in candidates:
        resolution = registry.resolve(candidate.code, as_of)
        route = resolution.profile.route if resolution.profile is not None else None
        if resolution.status != "approved" or route not in FUND_MODELS:
            result[candidate.code] = _unscored(
                candidate,
                score_status=resolution.status,
                route=None,
                model_id=None,
                reason_codes=resolution.reason_codes,
            )
            continue
        grouped[route].append(candidate)

    for route, route_candidates in grouped.items():
        if route_candidates:
            result.update(_score_approved_group(route_candidates, data, as_of, FUND_MODELS[route]))
    return [result[candidate.code] for candidate in candidates]


score_by_route = score_routed
score_by_profile = score_routed


def audit_factor_applicability(
    candidates: Sequence[FundCandidate],
    data: BacktestData,
    as_of: object,
    *,
    requested_factors: Sequence[str] = DEFAULT_AUDIT_FACTORS,
    profile_registry: FundProfileRegistry | None = None,
    profile_path: object | None = None,
) -> dict[str, object]:
    """Build a JSON/CSV-friendly applicability matrix without changing state."""
    registry = profile_registry or FundProfileRegistry.from_csv(profile_path or PROFILE_TABLE)
    scores = score_routed(
        candidates,
        data,
        as_of,
        profile_registry=registry,
    )
    rows: list[dict[str, object]] = []
    for candidate, scored in zip(candidates, scores):
        resolution = registry.resolve(candidate.code, as_of)
        model = FUND_MODELS.get(scored.route or "")
        factor_states: dict[str, str] = {}
        for factor in requested_factors:
            if resolution.status != "approved" or model is None:
                factor_states[str(factor)] = UNKNOWN_PROFILE
            elif factor in scored.valid_factors:
                factor_states[str(factor)] = VALID
            elif factor in scored.missing_factors:
                factor_states[str(factor)] = MISSING_DATA
            else:
                factor_states[str(factor)] = NOT_APPLICABLE
        rows.append({
            "code": candidate.code,
            "name": candidate.name,
            "route": scored.route,
            "model_id": scored.model_id,
            "profile_status": resolution.status,
            "score_status": scored.score_status,
            "reason_codes": list(scored.reason_codes),
            "valid_factors": list(scored.valid_factors),
            "not_applicable_factors": [factor for factor, state in factor_states.items() if state == NOT_APPLICABLE],
            "missing_factors": list(scored.missing_factors),
            "factor_states": factor_states,
            "score": scored.quality_score if scored.score_status == "scored" else None,
        })

    summary: list[dict[str, object]] = []
    for route in (*FUND_MODELS.keys(), "unknown"):
        route_rows = [row for row in rows if (row["route"] or "unknown") == route]
        if not route_rows:
            continue
        counts = {state: 0 for state in (VALID, NOT_APPLICABLE, MISSING_DATA, UNKNOWN_PROFILE)}
        for row in route_rows:
            for state in row["factor_states"].values():
                counts[state] += 1
        applicable = counts[VALID] + counts[MISSING_DATA]
        summary.append({
            "route": route,
            "scored_count": sum(row["score_status"] == "scored" for row in route_rows),
            "unknown_profile_count": sum(row["score_status"] == UNKNOWN_PROFILE for row in route_rows),
            "invalid_profile_count": sum(row["score_status"] == "invalid_profile" for row in route_rows),
            "not_applicable_factor_count": counts[NOT_APPLICABLE],
            "missing_data_factor_count": counts[MISSING_DATA],
            "valid_factor_count": counts[VALID],
            "factor_counts": counts,
            "factor_coverage_rate": (counts[VALID] / applicable) if applicable else None,
        })
    return {
        "as_of": str(pd.Timestamp(as_of).date()) if _as_of_timestamp(as_of) is not None else None,
        "requested_factors": list(requested_factors),
        "records": rows,
        "summary": summary,
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }


assess_factor_applicability = audit_factor_applicability


__all__ = [
    "VALID",
    "NOT_APPLICABLE",
    "MISSING_DATA",
    "UNKNOWN_PROFILE",
    "NAV_MODEL_FACTORS",
    "NAV_MODEL_WEIGHTS",
    "DEFAULT_AUDIT_FACTORS",
    "FundModel",
    "FUND_MODELS",
    "MODEL_REGISTRY",
    "assess_factor_applicability",
    "audit_factor_applicability",
    "score_by_profile",
    "score_by_route",
    "score_routed",
]
