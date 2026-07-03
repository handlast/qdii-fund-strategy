"""评分模块：质量评分、因子评分、组合评分。

复用 scripts/_backtest_common.py 的 compute_quality_scores_normalized()。
"""

from __future__ import annotations

import logging
import os

import pandas as pd

from core.backtest.data import BacktestData, FundCandidate, ScoredFund
from scripts._backtest_common import compute_quality_scores_normalized

log = logging.getLogger(__name__)


def score_quality(
    candidates: list[FundCandidate],
    data: BacktestData,
    as_of: pd.Timestamp,
) -> list[ScoredFund]:
    """6因子加权质量评分 → 百分位归一化 0-1。

    Args:
        candidates: 候选基金列表。
        data: 回测数据容器。
        as_of: 评分截止日期。

    Returns:
        已评分基金列表（含 quality_score）。无足够NAV的基金 quality_score = -1。
    """
    if not candidates:
        return []

    codes = [c.code for c in candidates]
    nav_cache = data.nav_cache
    scores = compute_quality_scores_normalized(nav_cache, codes, as_of)

    result: list[ScoredFund] = []
    for c in candidates:
        score = scores.get(c.code, -1.0)
        result.append(ScoredFund(
            code=c.code, name=c.name,
            sector=c.sector, quality_score=score,
        ))

    scored = sum(1 for f in result if f.quality_score >= 0)
    log.info("质量评分: %d只已评分, %d只无足够NAV", scored, len(result) - scored)
    return result


def _load_from_cache(
    data: BacktestData,
    as_of: pd.Timestamp,
    factor_weights: dict[str, float],
    candidates: list[FundCandidate],
) -> dict[str, float] | None:
    """从因子缓存读取，返回 {code: weighted_score} 或 None。"""
    try:
        codes = {c.code for c in candidates}
        result = data.cache_weighted_scores(as_of.strftime("%Y-%m-%d"), factor_weights, codes)
        if result is not None:
            log.info("因子缓存命中: %d只", len(result))
        return result
    except Exception as e:
        log.warning("因子缓存读取失败: %s", e)
        return None


def _compute_from_nav(
    data: BacktestData,
    candidates: list[FundCandidate],
    as_of: pd.Timestamp,
    factor_weights: dict[str, float],
) -> dict[str, float]:
    """从NAV实时计算因子，返回 {code: weighted_score}。"""
    from core.factor_utils import compute_nav_factors
    nav_cache = data.nav_cache
    raw: dict[str, float] = {}
    for c in candidates:
        try:
            nav = nav_cache.get(c.code)
            if nav is None:
                continue
            sub = nav[nav.index <= as_of]
            if len(sub) < 252:
                continue
            factors = compute_nav_factors(sub.values)
            if not factors:
                continue
            score = sum(factors.get(f, 0) * w for f, w in factor_weights.items())
            raw[c.code] = score
        except Exception as e:
            log.debug("因子计算失败 %s: %s", c.code, e)
    return raw


def score_factors(
    candidates: list[FundCandidate],
    data: BacktestData,
    as_of: pd.Timestamp,
    *,
    factor_weights: dict[str, float],
) -> list[ScoredFund]:
    """按因子权重评分。

    Args:
        candidates: 候选基金列表。
        data: 回测数据容器。
        factor_weights: {因子名: 权重} 字典。
        as_of: 评分截止日期。

    Returns:
        已评分基金列表（含 quality_score）。
    """
    if not candidates:
        return []
    if not factor_weights:
        log.warning("factor_weights 为空，回退到质量评分")
        return score_quality(candidates, data, as_of)

    # 读取缓存
    cached = _load_from_cache(data, as_of, factor_weights, candidates)

    # VERIFY_CACHE=1 时双路径验证（开发/CI），生产默认跳过
    if cached is not None and os.environ.get("VERIFY_CACHE") == "1":
        realtime = _compute_from_nav(data, candidates, as_of, factor_weights)
        n_match, n_mismatch, n_missing = 0, 0, 0
        for code in cached:
            try:
                if code not in realtime:
                    n_missing += 1
                    continue
                diff = abs(cached[code] - realtime[code])
                threshold = max(abs(cached[code]) * 0.01, 0.001)
                if diff > threshold:
                    log.warning(
                        "缓存偏差: %s cached=%.4f realtime=%.4f diff=%.4f>%.4f",
                        code, cached[code], realtime[code], diff, threshold,
                    )
                    n_mismatch += 1
                else:
                    n_match += 1
            except Exception as e:
                log.debug("缓存对比失败 %s: %s", code, e)
                n_mismatch += 1
        total = n_match + n_mismatch
        if n_mismatch > 0 or n_missing > 0:
            log.warning("缓存一致性: %d匹配 %d偏差 %d缺失 (共%d)", n_match, n_mismatch, n_missing, len(cached))
        if total > 0 and n_mismatch > total * 0.5:
            log.error("缓存偏差率%.0f%%过高，降级到实时计算", n_mismatch / total * 100)
            raw = realtime
        else:
            raw = cached
    elif cached is not None:
        raw = cached
    else:
        raw = _compute_from_nav(data, candidates, as_of, factor_weights)

    # 百分位归一化
    if len(raw) < 3:
        return [ScoredFund(code=c.code, name=c.name, sector=c.sector, quality_score=raw.get(c.code, -1))
                for c in candidates]

    sorted_codes = sorted(raw, key=lambda c: raw[c])
    n = len(sorted_codes)
    normalized = {code: i / max(n - 1, 1) for i, code in enumerate(sorted_codes)}

    result = []
    for c in candidates:
        score = normalized.get(c.code, -1.0)
        result.append(ScoredFund(
            code=c.code, name=c.name,
            sector=c.sector, quality_score=score,
        ))

    log.info("因子评分: %d只", len(raw))
    return result


def score_combined(
    candidates: list[FundCandidate],
    data: BacktestData,
    as_of: pd.Timestamp,
    quality_w: float = 0.5,
    factor_w: float = 0.5,
    factor_weights: dict[str, float] | None = None,
) -> list[ScoredFund]:
    """组合评分：质量分 × quality_w + 因子分 × factor_w。

    Args:
        candidates: 候选基金列表。
        data: 回测数据容器。
        as_of: 评分截止日期。
        quality_w: 质量分权重。
        factor_w: 因子分权重。
        factor_weights: {因子名: 权重} 字典，为None时只用质量分。

    Returns:
        已评分基金列表（含 quality_score）。
    """
    if not candidates:
        return []
    if quality_w < 0 or factor_w < 0:
        log.warning("权重不能为负: quality_w=%f, factor_w=%f", quality_w, factor_w)
        return score_quality(candidates, data, as_of)

    quality_scores = score_quality(candidates, data, as_of)
    if factor_weights:
        try:
            factor_scores = score_factors(candidates, data, as_of, factor_weights=factor_weights)
        except Exception as e:
            log.warning("因子评分失败，降级到质量评分: %s", e)
            factor_scores = quality_scores
    else:
        factor_scores = quality_scores

    result = []
    for qf, ff in zip(quality_scores, factor_scores):
        combined = qf.quality_score * quality_w + ff.quality_score * factor_w
        result.append(ScoredFund(
            code=qf.code, name=qf.name,
            sector=qf.sector, quality_score=combined,
        ))

    log.info("组合评分: quality_w=%.1f, factor_w=%.1f", quality_w, factor_w)
    return result
