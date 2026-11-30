"""选基模块：行业匹配、因子排序、持仓匹配。

所有函数签名统一：(data, ...) → list[FundCandidate]
"""

from __future__ import annotations

import logging
import math

import pandas as pd

from core.backtest.data import BacktestData, FundCandidate
from scripts._backtest_common import (
    FUND_SECTOR_KEYWORDS,
    QDII_KEYWORDS,
    classify_fund_sector,
    map_sectors_to_thematic,
)

log = logging.getLogger(__name__)


def select_by_sector(
    data: BacktestData,
    *,
    sectors: tuple[str, ...] = (),
    top_k: int = 100,
    as_of: object | None = None,
    **kwargs: object,
) -> list[FundCandidate]:
    """按行业匹配选基。

    优先级：名称关键词 > 持仓行业 > 跳过QDII。

    Args:
        data: 回测数据容器。
        sectors: 目标行业列表，如 ("科技", "新能源")。
        top_k: 最多返回候选数。
        as_of: 决策日；传给 load_holdings，仅使用当时可见持仓。

    Returns:
        候选基金列表，按匹配方法排序（name > holdings）。
    """
    if not sectors:
        log.warning("sectors 为空，跳过选基")
        return []
    if top_k <= 0:
        log.warning("top_k <= 0: %d", top_k)
        return []

    universe = data.load_universe()
    if not universe:
        return []

    holdings = data.load_holdings(as_of=as_of)

    # 构建持仓行业映射
    holdings_sector: dict[str, str] = {}
    if not holdings.empty:
        for _, row in holdings.iterrows():
            code = str(row["fund_code"]).zfill(6)
            stock = str(row.get("stock_name", ""))
            weight = float(row.get("weight_pct", 0))
            if code not in holdings_sector and weight > 5:
                for sector, keywords in FUND_SECTOR_KEYWORDS.items():
                    if any(kw in stock for kw in keywords):
                        holdings_sector[code] = sector
                        break

    candidates: list[FundCandidate] = []
    for code, pool_name in universe.items():
        # 跳过QDII
        if any(kw in pool_name for kw in QDII_KEYWORDS):
            continue

        # 名称匹配
        name_sector = classify_fund_sector(pool_name)
        if name_sector and name_sector in sectors:
            candidates.append(FundCandidate(
                code=code, name=pool_name,
                sector=name_sector, match_method="name",
            ))
            continue

        # 持仓匹配
        hold_sector = holdings_sector.get(code)
        if hold_sector and hold_sector in sectors:
            candidates.append(FundCandidate(
                code=code, name=pool_name,
                sector=hold_sector, match_method="holdings",
            ))

    # 按匹配方法排序：name > holdings
    candidates.sort(key=lambda c: (0 if c.match_method == "name" else 1))

    if len(candidates) > top_k:
        candidates = candidates[:top_k]

    log.info("选基(行业=%s): %d 只候选", ",".join(sectors), len(candidates))
    return candidates


def _select_from_nav(
    data: BacktestData,
    universe: dict[str, str],
    as_of: str | None,
    factor_weights: dict[str, float],
) -> dict[str, float]:
    """从NAV实时计算全池评分，返回 {code: weighted_score}。"""
    from core.factor_utils import compute_nav_factors
    nav_cache = data.load_all_nav()
    scores: dict[str, float] = {}
    for code in universe:
        nav = nav_cache.get(code)
        if nav is None:
            continue
        if as_of is not None:
            nav = nav[nav.index <= as_of]
        if len(nav) < 120:
            continue
        factors = compute_nav_factors(nav.values)
        if not factors:
            continue
        values: dict[str, float] = {}
        for factor in factor_weights:
            value = factors.get(factor)
            if value is None or not pd.notna(value) or not math.isfinite(float(value)):
                values = {}
                break
            values[factor] = float(value)
        if len(values) != len(factor_weights):
            continue
        score = sum(values[factor] * weight for factor, weight in factor_weights.items())
        scores[code] = score
    return scores


def select_by_factor(
    data: BacktestData,
    *,
    factor_weights: dict[str, float],
    top_k: int = 20,
    as_of: str | None = None,
    **kwargs: object,
) -> list[FundCandidate]:
    """按因子权重选基。全池排序取Top-K。

    Args:
        data: 回测数据容器。
        factor_weights: {因子名: 权重} 字典。
        top_k: 最多返回候选数。
        as_of: 截止日期（YYYY-MM-DD），只用该日期之前的数据计算因子。避免未来数据泄露。

    Returns:
        候选基金列表，按因子得分降序。
    """
    if not factor_weights:
        log.warning("factor_weights 为空")
        return []
    if top_k <= 0:
        return []

    universe = data.load_universe()

    # Prefer factor cache only when as_of is provided and chronology-qualified.
    # Missing/illegal as_of must not invent a far-future panel key (fail-closed).
    # Cache None keeps research-only real-time NAV fallback (not production-ready
    # publication semantics).
    scores = data.cache_weighted_scores(as_of, factor_weights)
    if scores is not None:
        log.info("选基(因子缓存): %d只", len(scores))
    else:
        scores = _select_from_nav(data, universe, as_of, factor_weights)

    ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:top_k]

    candidates = []
    for code, score in ranked:
        name = universe.get(code, code)
        sector = classify_fund_sector(name)
        candidates.append(FundCandidate(
            code=code, name=name,
            sector=sector, match_method="factor",
        ))

    log.info("选基(因子): %d 只候选", len(candidates))
    return candidates


def select_by_holdings(
    data: BacktestData,
    *,
    target_stocks: list[str],
    top_k: int = 20,
    as_of: object | None = None,
    **kwargs: object,
) -> list[FundCandidate]:
    """按重仓股匹配选基。找持有目标股票的基金。

    Args:
        data: 回测数据容器。
        target_stocks: 目标股票名称列表。
        top_k: 最多返回候选数。
        as_of: 决策日；传给 load_holdings，仅使用当时可见持仓。

    Returns:
        候选基金列表，按持仓匹配权重降序。
    """
    if not target_stocks:
        log.warning("target_stocks 为空")
        return []
    if top_k <= 0:
        return []

    holdings = data.load_holdings(as_of=as_of)
    universe = data.load_universe()

    if holdings.empty:
        log.warning("无持仓数据")
        return []

    fund_scores: dict[str, float] = {}
    for _, row in holdings.iterrows():
        stock_name = str(row.get("stock_name", ""))
        if any(ts in stock_name for ts in target_stocks):
            code = str(row["fund_code"]).zfill(6)
            weight = float(row.get("weight_pct", 0))
            fund_scores[code] = fund_scores.get(code, 0) + weight

    ranked = sorted(fund_scores.items(), key=lambda x: x[1], reverse=True)[:top_k]

    candidates = []
    for code, score in ranked:
        name = universe.get(code, code)
        sector = classify_fund_sector(name)
        candidates.append(FundCandidate(
            code=code, name=name,
            sector=sector, match_method="holdings",
        ))

    log.info("选基(重仓): %d 只候选", len(candidates))
    return candidates


def select_universe(
    data: BacktestData,
    *,
    top_k: int = 1000,
    min_nav_days: int = 120,
    **kwargs: object,
) -> list[FundCandidate]:
    """全池选择（排除QDII和数据不足的基金）。

    Args:
        data: 回测数据容器。
        top_k: 最多返回候选数。
        min_nav_days: 最少NAV天数。

    Returns:
        候选基金列表。
    """
    universe = data.load_universe()
    nav_cache = data.load_all_nav(min_days=min_nav_days)

    candidates = []
    for code, pool_name in universe.items():
        if any(kw in pool_name for kw in QDII_KEYWORDS):
            continue
        nav = nav_cache.get(code)
        if nav is None or len(nav) < min_nav_days:
            continue
        sector = classify_fund_sector(pool_name)
        candidates.append(FundCandidate(
            code=code, name=pool_name,
            sector=sector, match_method="universe",
        ))

    if len(candidates) > top_k:
        candidates = candidates[:top_k]

    log.info("选基(全池): %d 只候选", len(candidates))
    return candidates


def select_qdii(
    data: BacktestData,
    *,
    top_k: int = 100,
    min_nav_days: int = 120,
    **kwargs: object,
) -> list[FundCandidate]:
    """只选QDII基金（海外/港股/美元债等）。

    Args:
        data: 回测数据容器。
        top_k: 最多返回候选数。
        min_nav_days: 最少NAV天数。

    Returns:
        QDII候选基金列表。
    """
    universe = data.load_universe()
    nav_cache = data.load_all_nav(min_days=min_nav_days)

    candidates = []
    for code, pool_name in universe.items():
        if not any(kw in pool_name for kw in QDII_KEYWORDS):
            continue
        nav = nav_cache.get(code)
        if nav is None or len(nav) < min_nav_days:
            continue
        sector = classify_fund_sector(pool_name)
        candidates.append(FundCandidate(
            code=code, name=pool_name,
            sector=sector, match_method="qdii",
        ))

    if len(candidates) > top_k:
        candidates = candidates[:top_k]

    log.info("选基(QDII): %d 只候选", len(candidates))
    return candidates


def select_all_universe(
    data: BacktestData,
    *,
    top_k: int = 1000,
    min_nav_days: int = 120,
    **kwargs: object,
) -> list[FundCandidate]:
    """Return domestic and QDII candidates for profile-based routing.

    Name keywords are intentionally not used to approve a route here; the
    routing scorer applies the approved versioned profile afterward.
    """
    universe = data.load_universe()
    nav_cache = data.load_all_nav(min_days=min_nav_days)
    candidates: list[FundCandidate] = []
    for code, pool_name in universe.items():
        nav = nav_cache.get(code)
        if nav is None or len(nav) < min_nav_days:
            continue
        candidates.append(FundCandidate(
            code=code,
            name=pool_name,
            sector=classify_fund_sector(pool_name),
            match_method="universe",
        ))
    candidates.sort(key=lambda candidate: str(candidate.code))
    return candidates[:max(0, top_k)]
