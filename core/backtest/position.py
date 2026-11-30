"""仓位模块：市场状态、等权、质量加权。

复用 scripts/_backtest_common.py 的 classify_market_regime()。
"""

from __future__ import annotations

import logging
from typing import Any

import numpy as np
import pandas as pd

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


def coerce_market_datetime_index(index: Any) -> pd.DatetimeIndex | None:
    """将市场序列索引规范为 DatetimeIndex；非法索引返回 None（fail-closed）。

    拒绝：
    - RangeIndex / 纯整数 / 纯浮点索引（pd.to_datetime 会把它们当成 1970 纳秒）
    - TimedeltaIndex
    - 解析后全为 NaT 的对象索引
    """
    if index is None:
        return None
    if isinstance(index, pd.DatetimeIndex):
        return index
    if isinstance(index, pd.PeriodIndex):
        try:
            return index.to_timestamp()
        except Exception:
            return None
    if isinstance(index, pd.RangeIndex):
        return None
    if isinstance(index, pd.TimedeltaIndex):
        return None

    dtype = getattr(index, "dtype", None)
    try:
        if dtype is not None and (
            pd.api.types.is_integer_dtype(dtype) or pd.api.types.is_float_dtype(dtype)
        ):
            return None
    except Exception:
        pass

    # 非日期类型的纯数值 Index（无 dtype 场景）
    try:
        if len(index) > 0:
            sample = list(index[: min(8, len(index))])
            if sample and all(
                isinstance(x, (int, np.integer, float, np.floating))
                and not isinstance(x, (bool, np.bool_))
                for x in sample
            ):
                return None
    except Exception:
        pass

    try:
        idx = pd.to_datetime(index, errors="coerce")
    except Exception:
        return None
    if not isinstance(idx, pd.DatetimeIndex):
        try:
            idx = pd.DatetimeIndex(idx)
        except Exception:
            return None
    if len(idx) == 0 or bool(pd.isna(idx).all()):
        return None
    return idx


def prepare_market_nav_series(series: pd.Series | None) -> pd.Series:
    """规范化单只基金/市场 NAV 序列，供 as-of 裁剪与等权合成。

    Fail-closed（返回空 Series）：
    - 空输入
    - 非法数字索引
    - 无法解析的日期
    - 重复时间戳（歧义，不静默聚合）
    """
    if series is None or getattr(series, "empty", True):
        return pd.Series(dtype=float)

    idx = coerce_market_datetime_index(series.index)
    if idx is None:
        return pd.Series(dtype=float)

    values = series.to_numpy()
    valid = ~pd.isna(idx)
    if not bool(valid.any()):
        return pd.Series(dtype=float)

    cleaned = pd.Series(
        values[valid],
        index=pd.DatetimeIndex(idx[valid]),
        dtype=float,
    )
    cleaned = cleaned[~cleaned.index.isna()]
    if cleaned.empty:
        return pd.Series(dtype=float)
    if bool(cleaned.index.has_duplicates):
        log.warning("市场/NAV 序列含重复日期，fail-closed 丢弃该序列")
        return pd.Series(dtype=float)
    return cleaned.sort_index()


def _as_of_to_timestamp(as_of: Any) -> pd.Timestamp | None:
    try:
        as_of_ts = pd.Timestamp(as_of)
    except Exception:
        return None
    if pd.isna(as_of_ts):
        return None
    return as_of_ts


def _align_as_of_to_index_tz(
    as_of_ts: pd.Timestamp,
    idx: pd.DatetimeIndex,
) -> pd.Timestamp | None:
    """将 as_of 与索引时区对齐以便比较；无法安全对齐时返回 None。"""
    try:
        idx_tz = idx.tz
        if idx_tz is None and as_of_ts.tzinfo is None:
            return as_of_ts
        if idx_tz is None and as_of_ts.tzinfo is not None:
            # aware as_of + naive index：转到 UTC 后去掉 tz，按 UTC 墙钟比较
            return as_of_ts.tz_convert("UTC").tz_localize(None)
        if idx_tz is not None and as_of_ts.tzinfo is None:
            # naive as_of + aware index：把 as_of 当作 index 时区的墙钟时间
            return as_of_ts.tz_localize(idx_tz)
        # 双方均 aware：统一到 index 时区
        return as_of_ts.tz_convert(idx_tz)
    except Exception:
        return None


def clip_market_series_as_of(
    series: pd.Series | None,
    as_of: Any,
) -> pd.Series:
    """按 decision-date/as-of 裁剪市场序列（日期比较，fail-closed）。

    - 空序列 / 无法解析 as_of / 非法数字索引 / 索引无法解析 → 空 Series
    - tz-aware 与 tz-naive 混用时对齐后比较，不抛 TypeError
    - 返回序列保证 index 全部 <= as_of（在对齐时区语义下）
    """
    if series is None or getattr(series, "empty", True):
        return pd.Series(dtype=float)

    as_of_ts = _as_of_to_timestamp(as_of)
    if as_of_ts is None:
        log.warning("无法解析 as_of=%r，拒绝使用完整市场序列", as_of)
        return pd.Series(dtype=float)

    cleaned = prepare_market_nav_series(series)
    if cleaned.empty:
        log.warning("市场序列索引非法/空/重复，拒绝使用完整序列")
        return pd.Series(dtype=float)

    as_of_aligned = _align_as_of_to_index_tz(as_of_ts, cleaned.index)
    if as_of_aligned is None:
        log.warning("as_of 与索引时区无法对齐，fail-closed")
        return pd.Series(dtype=float)

    try:
        clipped = cleaned.loc[cleaned.index <= as_of_aligned]
    except TypeError:
        log.warning("as_of 与索引比较失败，fail-closed")
        return pd.Series(dtype=float)

    if not clipped.empty:
        try:
            if bool((clipped.index > as_of_aligned).any()):
                clipped = clipped.loc[clipped.index <= as_of_aligned]
        except TypeError:
            return pd.Series(dtype=float)
    return clipped


def apply_regime(
    funds: list[ScoredFund],
    data: BacktestData,
    window: int = 60,
    as_of: Any = None,
    decision_date: Any = None,
) -> tuple[list[PositionedFund], str]:
    """市场状态 → 仓位系数。

    Args:
        funds: 已评分基金列表。
        data: 回测数据容器（需要 market_index）。
        window: 市场状态回看窗口（天）。
        as_of: 决策日/可见性上界；仅使用 index <= as_of 的市场序列。
        decision_date: as_of 的别名（兼容引擎/调用方命名）。

    Returns:
        (已分配仓位的基金列表, 市场状态字符串)。
        quality_score < 0 的基金被过滤。
    """
    if not funds:
        return [], "normal"

    boundary = as_of if as_of is not None else decision_date
    market_nav = data.market_index
    if boundary is not None:
        market_nav = clip_market_series_as_of(market_nav, boundary)

    if market_nav is None or market_nav.empty:
        log.warning("无可用市场指数（空序列或 as-of 裁剪后为空），使用默认仓位 100%")
        return [
            PositionedFund(
                code=f.code, name=f.name, sector=f.sector,
                quality_score=f.quality_score, position_pct=1.0,
                score_status=getattr(f, "score_status", "scored"),
                route=getattr(f, "route", None), model_id=getattr(f, "model_id", None),
                reason_codes=getattr(f, "reason_codes", ()),
                valid_factors=getattr(f, "valid_factors", ()),
                not_applicable_factors=getattr(f, "not_applicable_factors", ()),
                missing_factors=getattr(f, "missing_factors", ()),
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
            score_status=getattr(f, "score_status", "scored"),
            route=getattr(f, "route", None), model_id=getattr(f, "model_id", None),
            reason_codes=getattr(f, "reason_codes", ()),
            valid_factors=getattr(f, "valid_factors", ()),
            not_applicable_factors=getattr(f, "not_applicable_factors", ()),
            missing_factors=getattr(f, "missing_factors", ()),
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
            score_status=getattr(f, "score_status", "scored"),
            route=getattr(f, "route", None), model_id=getattr(f, "model_id", None),
            reason_codes=getattr(f, "reason_codes", ()),
            valid_factors=getattr(f, "valid_factors", ()),
            not_applicable_factors=getattr(f, "not_applicable_factors", ()),
            missing_factors=getattr(f, "missing_factors", ()),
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
            score_status=getattr(f, "score_status", "scored"),
            route=getattr(f, "route", None), model_id=getattr(f, "model_id", None),
            reason_codes=getattr(f, "reason_codes", ()),
            valid_factors=getattr(f, "valid_factors", ()),
            not_applicable_factors=getattr(f, "not_applicable_factors", ()),
            missing_factors=getattr(f, "missing_factors", ()),
        ))
    return result, "normal"
