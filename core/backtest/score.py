"""Strict fund scoring entry points.

The legacy quality model remains available as an explicitly selected model.
Factor scoring never substitutes zero for a missing factor and never falls
back to quality scoring after a factor failure.
"""

from __future__ import annotations

import logging
import math
import os
from typing import Mapping

import pandas as pd

from core.backtest.data import BacktestData, FundCandidate, ScoredFund
from core.backtest.routing import (
    MISSING_DATA,
    FactorAssessment,
    FundModel,
    _cached_assessments,
    _normalize_scores,
    _strict_realtime_assessment,
)
from scripts._backtest_common import compute_quality_scores_normalized

log = logging.getLogger(__name__)


def score_quality(
    candidates: list[FundCandidate],
    data: BacktestData,
    as_of: pd.Timestamp,
) -> list[ScoredFund]:
    """Explicit legacy 6-factor quality model, normalized across its input."""
    if not candidates:
        return []

    scores = compute_quality_scores_normalized(
        data.nav_cache,
        [candidate.code for candidate in candidates],
        as_of,
    )
    result: list[ScoredFund] = []
    for candidate in candidates:
        score = scores.get(candidate.code)
        result.append(ScoredFund(
            code=candidate.code,
            name=candidate.name,
            sector=candidate.sector,
            quality_score=score if score is not None else -1.0,
            score_status="scored" if score is not None else MISSING_DATA,
            model_id="quality_v1",
            reason_codes=() if score is not None else ("missing_quality_nav",),
        ))
    log.info(
        "质量评分: %d只已评分, %d只无足够NAV",
        sum(1 for item in result if item.score_status == "scored"),
        sum(1 for item in result if item.score_status != "scored"),
    )
    return result


def _load_from_cache(
    data: BacktestData,
    as_of: pd.Timestamp,
    factor_weights: dict[str, float],
    candidates: list[FundCandidate],
) -> dict[str, float] | None:
    """Load a strict full-factor cache result."""
    try:
        result = data.cache_weighted_scores(
            as_of,
            factor_weights,
            {str(candidate.code) for candidate in candidates},
        )
    except Exception as exc:
        log.warning("因子缓存读取失败: %s", exc)
        return None
    if result is not None:
        log.info("因子缓存命中: %d只", len(result))
    return result


def _compute_from_nav(
    data: BacktestData,
    candidates: list[FundCandidate],
    as_of: pd.Timestamp,
    factor_weights: dict[str, float],
) -> dict[str, float]:
    """Compute factor scores from NAV, requiring every requested factor."""
    model = FundModel("factor_v1", "factor_model", dict(factor_weights))
    result: dict[str, float] = {}
    for candidate in candidates:
        assessment = _strict_realtime_assessment(data, candidate, as_of, model)
        if assessment.raw_score is not None:
            result[candidate.code] = assessment.raw_score
    return result


def _valid_weights(factor_weights: Mapping[str, object]) -> dict[str, float] | None:
    if not factor_weights:
        return None
    result: dict[str, float] = {}
    for factor, weight in factor_weights.items():
        try:
            value = float(weight)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(value):
            return None
        result[str(factor)] = value
    return result or None


def _factor_result(
    candidate: FundCandidate,
    assessment: FactorAssessment,
    normalized: Mapping[str, float],
) -> ScoredFund:
    valid = tuple(factor for factor, status in assessment.status_by_factor.items() if status == "valid")
    missing = tuple(factor for factor, status in assessment.status_by_factor.items() if status == MISSING_DATA)
    score = normalized.get(candidate.code)
    if score is None:
        return ScoredFund(
            code=candidate.code,
            name=candidate.name,
            sector=candidate.sector,
            quality_score=-1.0,
            score_status=MISSING_DATA,
            model_id="factor_v1",
            reason_codes=("missing_required_factor",),
            valid_factors=valid,
            missing_factors=missing or tuple(assessment.status_by_factor),
        )
    return ScoredFund(
        code=candidate.code,
        name=candidate.name,
        sector=candidate.sector,
        quality_score=float(score),
        score_status="scored",
        model_id="factor_v1",
        valid_factors=valid,
        missing_factors=missing,
    )


def score_factors(
    candidates: list[FundCandidate],
    data: BacktestData,
    as_of: pd.Timestamp,
    *,
    factor_weights: dict[str, float],
) -> list[ScoredFund]:
    """Score only when every requested factor has a finite value.

    An empty/invalid factor specification is an unscorable factor request, not
    an instruction to run the quality model.
    """
    if not candidates:
        return []
    weights = _valid_weights(factor_weights)
    if weights is None:
        return [ScoredFund(
            code=candidate.code,
            name=candidate.name,
            sector=candidate.sector,
            quality_score=-1.0,
            score_status=MISSING_DATA,
            model_id="factor_v1",
            reason_codes=("invalid_factor_weights",),
            missing_factors=tuple(str(factor) for factor in factor_weights),
        ) for candidate in candidates]

    model = FundModel("factor_v1", "factor_model", weights)
    cached = _cached_assessments(data, candidates, as_of, model)
    if cached is not None:
        assessments = cached
        # Keep the old opt-in cache verification path, but both paths remain
        # strict: a mismatch or missing factor never becomes a zero.
        if os.environ.get("VERIFY_CACHE") == "1":
            realtime = {
                candidate.code: _strict_realtime_assessment(data, candidate, as_of, model)
                for candidate in candidates
            }
            mismatches = 0
            comparable = 0
            for code, cached_assessment in assessments.items():
                realtime_assessment = realtime.get(code)
                if cached_assessment.raw_score is None or realtime_assessment is None:
                    continue
                if realtime_assessment.raw_score is None:
                    mismatches += 1
                    continue
                comparable += 1
                threshold = max(abs(cached_assessment.raw_score) * 0.01, 0.001)
                if abs(cached_assessment.raw_score - realtime_assessment.raw_score) > threshold:
                    mismatches += 1
            if comparable and mismatches > comparable * 0.5:
                assessments = realtime
    else:
        assessments = {
            candidate.code: _strict_realtime_assessment(data, candidate, as_of, model)
            for candidate in candidates
        }

    raw = {
        code: assessment.raw_score
        for code, assessment in assessments.items()
        if assessment.raw_score is not None
    }
    normalized = _normalize_scores(raw)
    result = [
        _factor_result(
            candidate,
            assessments.get(candidate.code, FactorAssessment({factor: MISSING_DATA for factor in weights})),
            normalized,
        )
        for candidate in candidates
    ]
    log.info("因子评分: %d只", sum(item.score_status == "scored" for item in result))
    return result


def score_combined(
    candidates: list[FundCandidate],
    data: BacktestData,
    as_of: pd.Timestamp,
    quality_w: float = 0.5,
    factor_w: float = 0.5,
    factor_weights: dict[str, float] | None = None,
) -> list[ScoredFund]:
    """Combine explicit quality and factor models without hidden downgrade."""
    if not candidates:
        return []
    if quality_w < 0 or factor_w < 0 or not math.isfinite(float(quality_w)) or not math.isfinite(float(factor_w)):
        return [ScoredFund(
            code=candidate.code, name=candidate.name, sector=candidate.sector,
            quality_score=-1.0, score_status=MISSING_DATA,
            model_id="combined_v1", reason_codes=("invalid_combined_weights",),
        ) for candidate in candidates]

    # No factor request is the explicit quality-only mode.  An explicit empty
    # dict is still a failed factor request and must not downgrade silently.
    quality_scores = score_quality(candidates, data, as_of)
    if factor_weights is None:
        return [ScoredFund(
            code=quality.code,
            name=quality.name,
            sector=quality.sector,
            quality_score=quality.quality_score * (quality_w + factor_w),
            score_status=quality.score_status,
            model_id="quality_v1",
            reason_codes=quality.reason_codes,
        ) for quality in quality_scores]

    try:
        factor_scores = score_factors(candidates, data, as_of, factor_weights=factor_weights)
    except Exception as exc:
        log.warning("因子评分失败，保持不可评分状态: %s", exc)
        return [ScoredFund(
            code=candidate.code,
            name=candidate.name,
            sector=candidate.sector,
            quality_score=-1.0,
            score_status=MISSING_DATA,
            model_id="combined_v1",
            reason_codes=("factor_scoring_exception",),
        ) for candidate in candidates]
    result: list[ScoredFund] = []
    for quality, factor in zip(quality_scores, factor_scores):
        if quality.score_status != "scored" and quality_w > 0:
            result.append(ScoredFund(
                code=quality.code, name=quality.name, sector=quality.sector,
                quality_score=-1.0, score_status=MISSING_DATA,
                route=factor.route, model_id="combined_v1",
                reason_codes=("missing_quality_score",),
                missing_factors=factor.missing_factors,
            ))
            continue
        if factor.score_status != "scored" and factor_w > 0:
            result.append(ScoredFund(
                code=factor.code, name=factor.name, sector=factor.sector,
                quality_score=-1.0, score_status=factor.score_status,
                route=factor.route, model_id="combined_v1",
                reason_codes=factor.reason_codes or ("factor_scoring_failed",),
                valid_factors=factor.valid_factors,
                missing_factors=factor.missing_factors,
            ))
            continue
        combined = quality.quality_score * quality_w + factor.quality_score * factor_w
        if not math.isfinite(float(combined)):
            result.append(ScoredFund(
                code=quality.code, name=quality.name, sector=quality.sector,
                quality_score=-1.0, score_status=MISSING_DATA,
                route=factor.route, model_id="combined_v1",
                reason_codes=("non_finite_combined_score",),
            ))
            continue
        result.append(ScoredFund(
            code=quality.code, name=quality.name, sector=quality.sector,
            quality_score=float(combined), score_status="scored",
            route=factor.route, model_id="combined_v1",
            valid_factors=factor.valid_factors,
            missing_factors=factor.missing_factors,
        ))
    return result
