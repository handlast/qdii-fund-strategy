"""仓位模块：市场状态、等权、质量加权。

复用 scripts/_backtest_common.py 的 classify_market_regime()。
"""

from __future__ import annotations

import logging

from core.backtest.data import BacktestData, PositionedFund, ScoredFund
from scripts._backtest_common import classify_market_regime

log = logging.getLogger(__name__)

REGIME_POSITION: dict[str, float] = {
    # core.regime 模块 (3月动量法)
    "bull": 0.7,
    "bear": 0.3,
    "neutral": 1.0,
    # 旧逻辑兼容
    "normal": 1.0,
    "strong_bull": 0.7,
    "panic": 0.3,
    # 兜底
    "unknown": 1.0,
}


def apply_regime(
    funds: list[ScoredFund],
    data: BacktestData,
    window: int = 60,
) -> tuple[list[PositionedFund], str]:
    """市场状态 → 仓位系数。

    Args:
        funds: 已评分基金列表。
        data: 回测数据容器（需要 market_index）。
        window: 市场状态回看窗口（天）。

    Returns:
        (已分配仓位的基金列表, 市场状态字符串)。
        quality_score < 0 的基金被过滤。
    """
    if not funds:
        return [], "normal"

    market_nav = data.market_index
    if market_nav.empty:
        log.warning("无市场指数数据，使用默认仓位 100%")
        return [
            PositionedFund(
                code=f.code, name=f.name, sector=f.sector,
                quality_score=f.quality_score, position_pct=1.0,
            )
            for f in funds if f.quality_score >= 0
        ], "normal"

    regime = classify_market_regime(market_nav, window)
    position_pct = REGIME_POSITION.get(regime, 1.0)

    result = []
    for f in funds:
        if f.quality_score < 0:
            continue
        result.append(PositionedFund(
            code=f.code, name=f.name, sector=f.sector,
            quality_score=f.quality_score,
            position_pct=position_pct,
        ))

    log.info("市场状态: %s, 仓位: %.0f%%, %d只基金", regime, position_pct * 100, len(result))
    return result, regime


def apply_equal_weight(funds: list[ScoredFund]) -> tuple[list[PositionedFund], str]:
    """等权分配（100%）。

    Args:
        funds: 已评分基金列表。

    Returns:
        (已分配仓位的基金列表, "normal")。quality_score < 0 的基金被过滤。
    """
    result = []
    for f in funds:
        if f.quality_score < 0:
            continue
        result.append(PositionedFund(
            code=f.code, name=f.name, sector=f.sector,
            quality_score=f.quality_score,
            position_pct=1.0,
        ))
    return result, "normal"


def apply_quality_weight(funds: list[ScoredFund]) -> tuple[list[PositionedFund], str]:
    """质量加权：quality_score 越高，仓位越大。

    Args:
        funds: 已评分基金列表。

    Returns:
        (已分配仓位的基金列表, "normal")。quality_score < 0 的基金被过滤。
        所有基金 position_pct 之和 = 1.0。
    """
    valid = [f for f in funds if f.quality_score >= 0]
    if not valid:
        return [], "normal"

    total = sum(f.quality_score for f in valid)
    if total <= 0:
        return apply_equal_weight(funds)

    result = []
    for f in valid:
        weight = f.quality_score / total
        result.append(PositionedFund(
            code=f.code, name=f.name, sector=f.sector,
            quality_score=f.quality_score,
            position_pct=weight,
        ))
    return result, "normal"
