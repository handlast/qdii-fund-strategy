"""红利因子：新闻信号 → 基金候选 → 主力过滤 → 质量评分 → 市场状态 → 回测。

端到端可运行的6步管线，每步纯函数、显式类型、边界校验、异常捕获+日志。

用法：
    python scripts/pipeline.py --backtest                        # 端到端回测
    python scripts/pipeline.py --backtest --top 10 --cost-bps 30
    python scripts/pipeline.py --step extract                    # 单步：提取信号
    python scripts/pipeline.py --step search --sectors 科技,新能源
    python scripts/pipeline.py --step score --codes 000001,000002
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.backtest.data import filter_holdings_as_of
from core.backtest.position import clip_market_series_as_of, prepare_market_nav_series
from scripts._backtest_common import (
    DEFAULT_RETURN_BASIS,
    QDII_KEYWORDS,
    classify_market_regime,
    compute_quality_scores_normalized,
    get_period_return,
    build_research_run_manifest,
    load_holdings,
    load_nav_strict,
    load_universe,
    map_sectors_to_thematic,
    month_end,
    versioned_research_output_dir,
    write_research_run_manifest,
)
from tools.dynamic_pool import (
    STOCK_SECTOR_MAP,
    build_sector_earnings,
    build_stock_sector_map,
    classify_all_funds,
    classify_fund_sector,
    filter_sectors_by_earnings,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("pipeline")

FACTOR_DAILY_DIR = DATA_DIR / "factor" / "daily"
NEWS_DAILY_DIR = DATA_DIR / "news" / "daily"
LEGACY_REPORT_SOURCE = "研报聚合"
REGIME_POSITION: dict[str, float] = {
    "normal": 1.0,
    "strong_bull": 0.7,
    "panic": 0.3,
}
BACKTEST_METADATA: dict[str, object] = {
    "backtest_credibility": "blocked",
    "source_approval_status": "not_approved",
    "gate_unlock": False,
    "production_allowed": False,
    "research_only": True,
}


# ── 数据结构 ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class PolicySignal:
    """单月政策信号。"""
    month: str                    # YYYY-MM
    sectors: tuple[str, ...]      # 主题行业列表（frozen用tuple）
    sentiment: float              # 总情绪分
    item_count: int               # 信号条数
    confidence: float             # 0-1, 有行业信号的比例


@dataclass
class FundCandidate:
    """候选基金。"""
    code: str                     # 6位代码
    name: str
    sector: str | None            # 匹配到的行业
    match_method: str             # "name" | "holdings" | "fallback"


@dataclass
class ScoredFund:
    """已评分基金。"""
    code: str
    name: str
    sector: str | None
    quality_score: float          # 0-1 百分位


@dataclass
class PositionedFund:
    """已分配仓位的基金。"""
    code: str
    name: str
    sector: str | None
    quality_score: float
    position_pct: float           # 仓位系数 0.3-1.0


@dataclass
class FundDetail:
    """单只基金的回测明细。"""
    signal_month: str             # 信号月 YYYY-MM
    return_month: str             # 收益月 YYYY-MM
    code: str
    name: str
    sector: str | None
    quality_score: float
    position_pct: float
    forward_return: float         # 下月实际涨幅 (%)
    top_holdings: str             # "寒武纪(18%), 中芯国际(15%), ..."


# ── Step 1: 提取政策信号 ──────────────────────────────────────────────────


@dataclass
class _MonthAgg:
    """月度信号聚合状态（内部使用）。"""
    sectors: set[str]
    sentiment: float
    items_with_sectors: int
    total_items: int


def _load_items_by_date(factor_dir: Path, news_dir: Path, start_dt: pd.Timestamp, end_dt: pd.Timestamp) -> dict[str, list[dict[str, object]]]:
    """按日期加载信号 items。

    优先从 factor/daily 读（LLM confirmed_real items），
    回退到 news/daily 读（关键词 sectors，无 LLM 过滤）。
    """
    by_date: dict[str, list[dict[str, object]]] = {}

    # 1. factor/daily（LLM 过滤后的 confirmed_real items）
    if factor_dir.exists():
        for f in sorted(factor_dir.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            file_date = data.get("date", f.stem)
            try:
                dt = pd.Timestamp(file_date)
            except ValueError:
                continue
            if dt < start_dt or dt > end_dt:
                continue
            items = data.get("items", [])
            if isinstance(items, list):
                policy_items = [
                    item for item in items
                    if not isinstance(item, dict) or item.get("source") != LEGACY_REPORT_SOURCE
                ]
                if policy_items:
                    by_date[file_date] = policy_items

    # 2. news/daily 回退（关键词 sectors，用于 factor/daily 无 items 的日期）
    if news_dir.exists():
        for f in sorted(news_dir.glob("*.json")):
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            file_date = data.get("date", f.stem)
            if file_date in by_date:
                continue  # factor/daily 已有，跳过
            try:
                dt = pd.Timestamp(file_date)
            except ValueError:
                continue
            if dt < start_dt or dt > end_dt:
                continue
            items = data.get("items", [])
            if isinstance(items, list):
                policy_items = [
                    item for item in items
                    if not isinstance(item, dict) or item.get("source") != LEGACY_REPORT_SOURCE
                ]
                if policy_items:
                    by_date[file_date] = policy_items

    return by_date


def extract_policy_signals(
    factor_dir: Path,
    date_range: tuple[str, str],
    min_confidence: float = 0.3,
    news_dir: Path | None = None,
) -> dict[str, PolicySignal]:
    """提取月度政策信号。

    数据源优先级:
    1. factor/daily items — LLM confirmed_real（有 sectors + score）
    2. news/daily items — 关键词 sectors（无 LLM 过滤，回退）

    Args:
        factor_dir: factor/daily 目录路径。
        date_range: (start_date, end_date) 格式 "YYYY-MM-DD"。
        min_confidence: 最低置信度阈值。
        news_dir: news/daily 回退目录。

    Returns:
        {月份YYYY-MM: PolicySignal} 字典。
    """
    if news_dir is None:
        news_dir = NEWS_DAILY_DIR

    start_str, end_str = date_range
    start_dt = pd.Timestamp(start_str)
    end_dt = pd.Timestamp(end_str)

    by_date = _load_items_by_date(factor_dir, news_dir, start_dt, end_dt)
    if not by_date:
        logger.warning("无信号数据 (factor=%s, news=%s)", factor_dir, news_dir)
        return {}

    monthly: dict[str, _MonthAgg] = {}
    for file_date, items in by_date.items():
        month_key = file_date[:7]
        if month_key not in monthly:
            monthly[month_key] = _MonthAgg(
                sectors=set(), sentiment=0.0, items_with_sectors=0, total_items=0,
            )
        agg = monthly[month_key]
        # 只用 confirmed_real items（factor/daily 现在保存全量，需过滤）
        real_items = [
            it for it in items
            if it.get("source") != LEGACY_REPORT_SOURCE
            and it.get("classification") in ("confirmed_real", None)
        ]
        for item in real_items:
            agg.total_items += 1
            item_sectors: list[str] = item.get("sectors", [])
            if item_sectors:
                agg.items_with_sectors += 1
                thematic = map_sectors_to_thematic(item_sectors)
                for s in thematic:
                    agg.sectors.add(s)
            score = item.get("adjusted_score", 0)
            direction = item.get("direction", "positive")
            mult = -1.0 if direction == "negative" else 1.0
            agg.sentiment += mult * float(score) if score else float(item.get("sentiment", 0))

    result: dict[str, PolicySignal] = {}
    for month_key, agg in sorted(monthly.items()):
        confidence = agg.items_with_sectors / agg.total_items if agg.total_items > 0 else 0.0
        if confidence < min_confidence:
            logger.info("%s: confidence=%.2f < %.2f, 跳过", month_key, confidence, min_confidence)
            continue
        result[month_key] = PolicySignal(
            month=month_key,
            sectors=tuple(sorted(agg.sectors)),
            sentiment=agg.sentiment,
            item_count=agg.total_items,
            confidence=confidence,
        )
        logger.info(
            "%s: %d行业, %d条信号, confidence=%.2f, sentiment=%.0f",
            month_key, len(agg.sectors), agg.total_items, confidence, agg.sentiment,
        )

    logger.info("共提取 %d 个月的政策信号", len(result))
    return result


# ── Step 2: 搜索基金候选 ──────────────────────────────────────────────────


def search_fund_candidates(
    sectors: list[str],
    universe: pd.DataFrame,
    holdings: pd.DataFrame,
    sector_map: dict[str, str] | None = None,
) -> list[FundCandidate]:
    """活跃行业 → 候选基金列表。

    匹配逻辑：
    1. 基金名称关键词匹配行业
    2. 持仓反推行业（fallback）
    3. 排除 QDII/港股/海外基金

    Args:
        sectors: 主题行业列表，如 ["科技", "新能源"]。空=全池A股。
        universe: 基金 universe DataFrame (code, name, type)。
        holdings: 持仓 DataFrame (fund_code, stock_code, weight_pct)。
        sector_map: 股票→行业映射，None 则用硬编码 STOCK_SECTOR_MAP。

    Returns:
        候选基金列表。

    边界校验:
        - universe 为空 → 返回空列表
        - sectors 为空 → 全池 A 股 fallback
        - holdings 为空 → 仅用名称匹配
    """
    if universe.empty:
        logger.warning("universe 为空，无法搜索候选")
        return []

    if sector_map is None:
        sector_map = STOCK_SECTOR_MAP

    # 构建 code6 列
    if "code6" not in universe.columns:
        universe = universe.copy()
        universe["code6"] = universe["code"].astype(str).str.zfill(6)

    # 持仓反推基金行业（一次性构建）
    # classify_all_funds 返回 {code: (sector, confidence)}，confidence="name"/"holdings"/"none"
    fund_holdings_sector: dict[str, tuple[str | None, str]] = {}
    if not holdings.empty:
        fund_holdings_sector = classify_all_funds(universe, holdings, sector_map)

    candidates: list[FundCandidate] = []
    for _, row in universe.iterrows():
        name = str(row["name"])
        code = str(row["code6"])

        # 排除 QDII/港股/海外
        if any(kw in name for kw in QDII_KEYWORDS):
            continue

        # 名称匹配
        name_sector = classify_fund_sector(name)

        if not sectors:
            # 无信号 → 全池 A 股
            candidates.append(FundCandidate(
                code=code, name=name,
                sector=name_sector, match_method="name",
            ))
            continue

        # 有行业信号 → 匹配
        if name_sector in sectors:
            candidates.append(FundCandidate(
                code=code, name=name,
                sector=name_sector, match_method="name",
            ))
            continue

        # 持仓反推 fallback（权重低）
        sector_tuple = fund_holdings_sector.get(code)
        holding_sector = sector_tuple[0] if sector_tuple else None
        if holding_sector in sectors:
            candidates.append(FundCandidate(
                code=code, name=name,
                sector=holding_sector, match_method="holdings",  # ponytail: 持仓匹配权重低于名称匹配
            ))

    logger.info("候选基金: %d 只 (行业=%s)", len(candidates), sectors or "全池")
    return candidates


# ── Step 3: 主力资金过滤 ──────────────────────────────────────────────────


def filter_by_main_force(
    candidates: list[FundCandidate],
    nav_cache: dict[str, pd.Series],
    max_return_1m: float = 15.0,
    as_of: pd.Timestamp | str | None = None,
) -> list[FundCandidate]:
    """排除近1月涨幅过高的基金。

    回测模式：仅用NAV涨幅过滤。
    实盘模式：扩展 dynamic_pool.filter_by_main_force() 做主力资金过滤。

    Args:
        candidates: 候选基金列表。
        nav_cache: NAV 缓存。
        max_return_1m: 近1月涨幅上限（%）。
        as_of: 截止日期；None 时保留现有全序列行为。

    Returns:
        过滤后的候选列表。

    边界校验:
        - candidates 为空 → 返回空列表
        - NAV < 20 天 → 跳过涨幅检查，保留
    """
    if not candidates:
        return []

    filtered: list[FundCandidate] = []
    excluded_return = 0
    no_nav = 0
    as_of_ts = pd.Timestamp(as_of) if as_of is not None else None

    for c in candidates:
        nav = nav_cache.get(c.code)
        if nav is not None and as_of_ts is not None:
            if isinstance(nav.index, pd.DatetimeIndex):
                nav = nav[nav.index <= as_of_ts]
            elif nav.index.name in ("date", "trade_date"):
                nav_dates = pd.to_datetime(nav.index, errors="coerce")
                nav = nav[nav_dates <= as_of_ts]
            else:
                raise ValueError(
                    f"{c.code}: NAV 数据缺少 date/trade_date 日期索引，无法按 as_of 裁剪"
                )

        if nav is None or len(nav) < 20:
            # 无足够 NAV → 保留（可能是新基金）
            no_nav += 1
            filtered.append(c)
            continue

        # 近1月涨幅检查
        ret_1m = float(nav.iloc[-1] / nav.iloc[-20] - 1) * 100
        if ret_1m > max_return_1m:
            excluded_return += 1
            continue

        filtered.append(c)

    logger.info(
        "主力过滤: 排除涨幅>%d%% %d只, 无NAV %d只, 保留 %d只",
        int(max_return_1m), excluded_return, no_nav, len(filtered),
    )
    return filtered


# ── Step 4: 质量评分 ──────────────────────────────────────────────────────


def score_fund_quality(
    candidates: list[FundCandidate],
    nav_cache: dict[str, pd.Series],
    as_of: pd.Timestamp,
) -> list[ScoredFund]:
    """6因子加权 → 百分位归一化 0-1。

    Args:
        candidates: 候选基金列表。
        nav_cache: NAV 缓存。
        as_of: 评分截止日期。

    Returns:
        已评分基金列表（含 quality_score）。

    边界校验:
        - candidates 为空 → 返回空列表
        - NAV < 120 天 → quality_score = -1
    """
    if not candidates:
        return []

    codes = [c.code for c in candidates]
    scores = compute_quality_scores_normalized(nav_cache, codes, as_of)

    result: list[ScoredFund] = []
    for c in candidates:
        score = scores.get(c.code, -1.0)
        result.append(ScoredFund(
            code=c.code, name=c.name,
            sector=c.sector, quality_score=score,
        ))

    scored_count = sum(1 for f in result if f.quality_score >= 0)
    logger.info("质量评分: %d只已评分, %d只无足够NAV", scored_count, len(result) - scored_count)
    return result


# ── Step 5: 市场状态 → 仓位 ───────────────────────────────────────────────


def apply_market_regime(
    funds: list[ScoredFund],
    market_nav: pd.Series,
    window: int = 60,
    as_of: pd.Timestamp | str | None = None,
) -> tuple[list[PositionedFund], str]:
    """市场状态 → 仓位系数。

    Args:
        funds: 已评分基金列表。
        market_nav: 市场指数 NAV 序列（可含完整历史；将按 as_of 裁剪）。
        window: 回看窗口。
        as_of: 决策日/可见性上界；仅使用 index <= as_of 的点。

    Returns:
        (已分配仓位的基金列表, regime 字符串)。仓位与返回的 regime 基于同一裁剪序列。

    边界校验:
        - funds 为空 → ([], "normal")
        - as_of 裁剪后序列为空或短历史 → 默认 normal (100%)
    """
    if not funds:
        return [], "normal"

    visible = market_nav
    if as_of is not None:
        visible = clip_market_series_as_of(market_nav, as_of)

    if visible is None or visible.empty:
        regime = "normal"
        position_pct = REGIME_POSITION.get(regime, 1.0)
        result = [
            PositionedFund(
                code=f.code, name=f.name, sector=f.sector,
                quality_score=f.quality_score, position_pct=position_pct,
            )
            for f in funds
        ]
        logger.info("市场状态: %s (空/不可用序列), 仓位=%.0f%%, 基金=%d只",
                    regime, position_pct * 100, len(result))
        return result, regime

    regime = classify_market_regime(visible, window)
    position_pct = REGIME_POSITION.get(regime, 1.0)

    result: list[PositionedFund] = []
    for f in funds:
        result.append(PositionedFund(
            code=f.code, name=f.name, sector=f.sector,
            quality_score=f.quality_score, position_pct=position_pct,
        ))

    logger.info("市场状态: %s, 仓位=%.0f%%, 基金=%d只", regime, position_pct * 100, len(result))
    return result, regime


# ── Step 6: 回测 ──────────────────────────────────────────────────────────


def _build_market_nav(nav_cache: dict[str, pd.Series], window: int) -> pd.Series:
    """从全部基金等权 NAV 近似市场指数（完整日期轴，供按月 as-of 裁剪）。

    Returns:
        等权平均 NAV 序列。数据不足时返回空 Series。

    边界校验:
        - nav_cache 为空 → 空 Series
        - 无基金长度 >= window → 空 Series（短历史走默认 regime）
        - RangeIndex/纯数字索引、无法解析日期、重复日期 → 丢弃该基金（fail-closed）
        - 全部输入无效 → 空 Series
        - 不因任一基金重复标签而使整个 pipeline 崩溃
    """
    if not nav_cache:
        return pd.Series(dtype=float)

    cleaned: list[pd.Series] = []
    for raw in nav_cache.values():
        s = prepare_market_nav_series(raw)
        if s.empty or len(s) < window:
            continue
        cleaned.append(s)

    if not cleaned:
        return pd.Series(dtype=float)

    try:
        df = pd.concat(cleaned, axis=1, join="outer")
    except ValueError as exc:
        # 防御：若仍出现索引对齐问题，fail-closed 为空序列
        logger.warning("市场 NAV 合成失败，返回空序列: %s", exc)
        return pd.Series(dtype=float)

    avg = df.mean(axis=1, skipna=True).dropna()
    if avg.empty:
        return pd.Series(dtype=float)
    # 合成后若出现重复标签，fail-closed
    if bool(getattr(avg.index, "has_duplicates", False)):
        logger.warning("合成市场 NAV 含重复日期，fail-closed 返回空序列")
        return pd.Series(dtype=float)
    return avg.sort_index()



def run_pipeline_backtest(
    signals: dict[str, PolicySignal],
    universe: pd.DataFrame,
    holdings: pd.DataFrame,
    nav_cache: dict[str, pd.Series],
    top_k: int = 5,
    cost_bps: float = 20.0,
    regime_window: int = 60,
    max_return_1m: float = 15.0,
    sector_map: dict[str, str] | None = None,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> tuple[pd.DataFrame, list[FundDetail]]:
    """逐月端到端回测。

    每月: extract→search→filter→score→regime→下月收益→汇总。

    Args:
        signals: {月份: PolicySignal}。
        universe: 基金 universe。
        holdings: 持仓数据。
        nav_cache: NAV 缓存。
        top_k: 每期选几只。
        cost_bps: 交易成本（基点）。
        regime_window: 市场状态回看窗口。
        max_return_1m: 近1月涨幅上限。
        sector_map: 股票→行业映射，None 则自动构建。

    Returns:
        (回测结果 DataFrame, 基金明细列表)。

    边界校验:
        - signals 为空 → 返回空 DataFrame
        - nav_cache 为空 → 返回空 DataFrame
        - top_k < 1 → 强制为 1
    """
    if not signals:
        logger.warning("无政策信号，无法回测")
        return pd.DataFrame(), []

    if not nav_cache:
        logger.warning("无 NAV 数据，无法回测")
        return pd.DataFrame(), []

    if top_k < 1:
        logger.warning("top_k=%d < 1，强制为 1", top_k)
        top_k = 1

    # sector_map 默认仅作 fallback；每月由 signal_end 可见 holdings 重建
    default_sector_map = sector_map if sector_map is not None else STOCK_SECTOR_MAP

    # 市场 NAV
    market_nav = _build_market_nav(nav_cache, regime_window)

    # 预构建 code→name 映射 + QDII基金集合（避免 O(n²) 逐月扫描）
    code_name_map: dict[str, str] = {}
    qdii_codes: set[str] = set()
    if "code6" not in universe.columns:
        universe = universe.copy()
        universe["code6"] = universe["code"].astype(str).str.zfill(6)
    for _, row in universe.iterrows():
        code = str(row["code6"])
        name = str(row["name"])
        code_name_map[code] = name
        if any(kw in name for kw in QDII_KEYWORDS):
            qdii_codes.add(code)

    cost_rate = cost_bps / 10000
    results: list[dict[str, object]] = []
    fund_details: list[FundDetail] = []
    prev_pool: set[str] = set()

    for month_str, signal in sorted(signals.items()):
        year = int(month_str[:4])
        month = int(month_str[5:7])

        # Step 1.5: 板块业绩过滤（排除利空板块）
        earnings = build_sector_earnings(f"{year}-{month:02d}-01")
        active_sectors = filter_sectors_by_earnings(list(signal.sectors), earnings)
        if not active_sectors and signal.sectors:
            logger.info("%s: 业绩过滤后无活跃行业，跳过", month_str)
            continue

        signal_end = month_end(year, month)

        # 仅使用 signal_end 当时可见的持仓（缺日期/未来披露 fail-closed）
        visible_holdings = filter_holdings_as_of(holdings, signal_end)
        if not visible_holdings.empty:
            month_sector_map = build_stock_sector_map(visible_holdings, universe)
        else:
            month_sector_map = default_sector_map

        # Step 2: 搜索候选（sector_map / holdings 匹配共用可见切片）
        candidates = search_fund_candidates(
            active_sectors, universe, visible_holdings, month_sector_map,
        )
        if not candidates:
            logger.info("%s: 无候选基金，跳过", month_str)
            continue

        # Step 3: 主力过滤
        candidates = filter_by_main_force(
            candidates, nav_cache, max_return_1m, as_of=signal_end
        )
        if not candidates:
            logger.info("%s: 主力过滤后无候选，跳过", month_str)
            continue

        # Step 4: 质量评分
        scored = score_fund_quality(candidates, nav_cache, signal_end)
        if not scored:
            continue

        # 按质量分排序，取 Top-K
        scored.sort(key=lambda f: f.quality_score, reverse=True)
        selected_scored = scored[:top_k]

        # Step 5: 市场状态 → 仓位（仅使用 signal_end 及之前可见的市场序列）
        positioned, regime = apply_market_regime(
            selected_scored, market_nav, regime_window, as_of=signal_end,
        )
        if not positioned:
            continue

        # 计算下月收益
        next_month = month + 1
        next_year = year
        if next_month > 12:
            next_month = 1
            next_year += 1

        raw_returns: list[float] = []
        weighted_returns: list[float] = []
        return_month = f"{next_year}-{next_month:02d}"
        for p in positioned:
            nav = nav_cache.get(p.code)
            if nav is None:
                continue
            period_start = pd.Timestamp(f"{next_year}-{next_month:02d}-01")
            period_end = period_start + pd.offsets.MonthEnd(0)
            ret = get_period_return(
                nav,
                period_start,
                period_end,
                return_basis=return_basis,
            )
            if ret is None:
                continue
            raw_returns.append(ret)
            weighted_returns.append(ret * p.position_pct)

            # 收集基金明细（top_holdings 与候选同一可见切片）
            top_holdings = ""
            if not visible_holdings.empty:
                h = visible_holdings[visible_holdings["fund_code"] == p.code].sort_values("weight_pct", ascending=False).head(5)
                if not h.empty:
                    top_holdings = ", ".join(
                        f"{row['stock_name']}({row['weight_pct']:.1f}%)"
                        for _, row in h.iterrows()
                    )
            fund_details.append(FundDetail(
                signal_month=month_str,
                return_month=return_month,
                code=p.code,
                name=p.name,
                sector=p.sector,
                quality_score=round(p.quality_score, 3),
                position_pct=round(p.position_pct, 2),
                forward_return=round(ret * 100, 2),
                top_holdings=top_holdings,
            ))

        if not raw_returns:
            continue

        # 交易成本
        current_codes = {p.code for p in positioned}
        new_buys = current_codes - prev_pool
        sells = prev_pool - current_codes
        n_trades = len(new_buys) + len(sells)
        turnover = n_trades / max(len(current_codes), 1)
        trade_cost = turnover * cost_rate

        # 策略收益（百分比）
        strategy_ret = float(np.mean(weighted_returns)) - trade_cost
        benchmark_ret = float(np.mean(raw_returns))

        # 基准：全池 A 股基金等权
        all_a_returns: list[float] = []
        for code, nav in nav_cache.items():
            if code in qdii_codes:
                continue
            if code not in code_name_map:
                continue
            period_start = pd.Timestamp(f"{next_year}-{next_month:02d}-01")
            period_end = period_start + pd.offsets.MonthEnd(0)
            ret = get_period_return(
                nav,
                period_start,
                period_end,
                return_basis=return_basis,
            )
            if ret is not None:
                all_a_returns.append(ret)

        all_benchmark_ret = float(np.mean(all_a_returns)) * 100 if all_a_returns else 0.0

        results.append({
            "signal_month": month_str,
            "return_month": f"{next_year}-{next_month:02d}",
            "sectors": ", ".join(signal.sectors) or "全池",
            "regime": regime,
            "position": f"{positioned[0].position_pct:.0%}",
            "strategy": round(strategy_ret * 100, 2),
            "benchmark": round(benchmark_ret * 100, 2),
            "all_benchmark": round(all_benchmark_ret, 2),
            "n_candidates": len(candidates),
            "n_selected": len(positioned),
            "turnover": round(turnover, 2),
            "cost": round(trade_cost * 100, 3),
            "avg_quality": round(float(np.mean([p.quality_score for p in positioned])), 3),
            "return_basis": return_basis,
            **BACKTEST_METADATA,
        })

        prev_pool = current_codes

    if not results:
        logger.warning("回测无有效月份")
        return pd.DataFrame(), []

    df = pd.DataFrame(results)
    logger.info("回测完成: %d 个月", len(df))
    return df, fund_details


# ── 报告 ──────────────────────────────────────────────────────────────────


def print_report(df: pd.DataFrame) -> None:
    """打印回测报告。"""
    if df.empty:
        print("无回测数据")
        return

    def _cum(returns: list[float]) -> float:
        return (np.prod([1 + r / 100 for r in returns]) - 1) * 100

    strategy_cum = _cum(df["strategy"].tolist())
    benchmark_cum = _cum(df["benchmark"].tolist())
    all_bench_cum = _cum(df["all_benchmark"].tolist())

    win_rate = (df["strategy"] > df["benchmark"]).mean()

    print(f"\n{'='*90}")
    print(f"  红利因子回测")
    print(f"{'='*90}")
    print("  BACKTEST_CREDIBILITY_BLOCKED")
    print("  source_approval_status=not_approved")
    print("  gate_unlock=False")
    print("  production_allowed=False")
    print("  research_only=True")
    print(f"\n  {'月份':<10s} {'行业':<20s} {'状态':<10s} {'仓位':>5s} {'策略':>8s} {'基准':>8s} {'全池':>8s}")
    print(f"  {'-'*80}")

    for _, r in df.iterrows():
        print(f"  {r['signal_month']:<10s} {r['sectors']:<20s} {r['regime']:<10s} "
              f"{r['position']:>5s} {r['strategy']:>+7.2f}% {r['benchmark']:>+7.2f}% {r['all_benchmark']:>+7.2f}%")

    print(f"\n  汇总 ({len(df)} 个月):")
    print(f"    策略累计:    {strategy_cum:>+.1f}%")
    print(f"    基准累计:    {benchmark_cum:>+.1f}%")
    print(f"    全池累计:    {all_bench_cum:>+.1f}%")
    print(f"    策略 vs 基准: {strategy_cum - benchmark_cum:>+.1f}%")
    print(f"    策略 vs 全池: {strategy_cum - all_bench_cum:>+.1f}%")
    print(f"    月度胜率:    {win_rate:.0%}")
    print(f"    平均换手:    {df['turnover'].mean():.0%}")
    print(f"    平均质量:    {df['avg_quality'].mean():.3f}")


def print_fund_details(details: list[FundDetail]) -> None:
    """打印每只被选中基金的涨幅和重仓股明细。"""
    if not details:
        print("无基金明细")
        return

    print(f"\n{'='*100}")
    print(f"  红利因子基金明细")
    print(f"{'='*100}")

    # 按信号月分组
    by_month: dict[str, list[FundDetail]] = {}
    for d in details:
        by_month.setdefault(d.signal_month, []).append(d)

    for month_str in sorted(by_month):
        items = by_month[month_str]
        sectors = {d.sector for d in items if d.sector}
        ret_month = items[0].return_month if items else ""
        print(f"\n  {month_str} → {ret_month} (信号行业: {', '.join(sorted(sectors)) or '无'})")
        print(f"  {'#':>2s}  {'代码':<8s} {'名称':<30s} {'行业':<8s} {'质量分':>6s} {'仓位':>5s} {'下月涨幅':>8s}  {'重仓股'}")
        print(f"  {'-'*95}")

        for i, d in enumerate(items, 1):
            holdings_short = d.top_holdings[:50] + "..." if len(d.top_holdings) > 50 else d.top_holdings
            print(f"  {i:>2d}  {d.code:<8s} {d.name:<30s} {d.sector or '-':<8s} "
                  f"{d.quality_score:>6.3f} {d.position_pct:>5.0%} {d.forward_return:>+7.2f}%  {holdings_short}")

    # 汇总
    avg_ret = sum(d.forward_return for d in details) / len(details)
    print(f"\n  汇总: {len(details)} 只基金, 平均下月涨幅 {avg_ret:>+.2f}%")


def save_fund_details_csv(details: list[FundDetail], path: Path) -> None:
    """保存基金明细到 CSV。"""
    if not details:
        return
    rows = []
    for d in details:
        rows.append({
            "signal_month": d.signal_month,
            "return_month": d.return_month,
            "code": d.code,
            "name": d.name,
            "sector": d.sector or "",
            "quality_score": d.quality_score,
            "position_pct": d.position_pct,
            "forward_return": d.forward_return,
            "top_holdings": d.top_holdings,
        })
    df = pd.DataFrame(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8-sig")
    logger.info("基金明细已保存: %s (%d 行)", path, len(df))


# ── CLI ───────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="红利因子")
    parser.add_argument("--backtest", action="store_true", help="端到端回测")
    parser.add_argument("--step", choices=["extract", "search", "filter", "score", "regime"],
                        help="单步调试")
    parser.add_argument("--sectors", type=str, default="", help="行业列表（逗号分隔）")
    parser.add_argument("--codes", type=str, default="", help="基金代码列表（逗号分隔）")
    parser.add_argument("--top", type=int, default=5, help="每期选几只")
    parser.add_argument("--cost-bps", type=float, default=20.0, help="交易成本(基点)")
    parser.add_argument("--regime-window", type=int, default=60, help="市场状态回看窗口")
    parser.add_argument("--max-return-1m", type=float, default=15.0, help="近1月涨幅上限(%%)")
    parser.add_argument("--min-confidence", type=float, default=0.3, help="最低信号置信度")
    parser.add_argument("--detail", action="store_true", help="打印每只基金的涨幅和重仓股明细")
    parser.add_argument("--start", type=str, default="2024-01-01", help="开始日期")
    parser.add_argument("--end", type=str, default="2026-12-31", help="结束日期")
    args = parser.parse_args()

    if args.backtest:
        # 端到端回测
        signals = extract_policy_signals(
            FACTOR_DAILY_DIR, (args.start, args.end), args.min_confidence,
        )
        if not signals:
            print("无政策信号，退出")
            return

        universe = load_universe()
        holdings = load_holdings()

        nav_cache: dict[str, pd.Series] = {}
        nav_rejections: dict[str, dict[str, object]] = {}
        for _, row in universe.iterrows():
            code = str(row["code6"])
            try:
                nav = load_nav_strict(code, return_basis=DEFAULT_RETURN_BASIS)
            except Exception as exc:
                print(f"nav_contract_rejected {code}: {exc}")
                nav_rejections[code] = {
                    "status": "nav_contract_rejected",
                    "code": code,
                    "reason": str(exc),
                }
                continue
            if nav is not None:
                nav_cache[code] = nav
        logger.info("NAV 缓存: %d 只", len(nav_cache))

        df, details = run_pipeline_backtest(
            signals, universe, holdings, nav_cache,
            top_k=args.top, cost_bps=args.cost_bps,
            regime_window=args.regime_window, max_return_1m=args.max_return_1m,
            return_basis=DEFAULT_RETURN_BASIS,
        )
        print_report(df)

        if args.detail and details:
            print_fund_details(details)

        if not df.empty:
            input_paths = [
                Path(str(nav.attrs["source_path"]))
                for nav in nav_cache.values()
                if nav.attrs.get("source_path")
            ]
            run_id, out_dir = versioned_research_output_dir("pipeline_backtest")
            manifest = build_research_run_manifest(
                run_id=run_id,
                return_basis=DEFAULT_RETURN_BASIS,
                input_paths=input_paths,
                sidecar_paths=[path.with_suffix(".metadata.json") for path in input_paths],
                fee_bps=args.cost_bps,
                exclusions=nav_rejections,
            )
            write_research_run_manifest(out_dir, manifest)
            df.to_csv(out_dir / "pipeline_backtest.csv", index=False)
            print(f"\n  保存: {out_dir / 'pipeline_backtest.csv'}")
            if details:
                save_fund_details_csv(details, out_dir / "pipeline_fund_details.csv")
                print(f"  保存: {out_dir / 'pipeline_fund_details.csv'}")
        return

    if args.step == "extract":
        signals = extract_policy_signals(
            FACTOR_DAILY_DIR, (args.start, args.end), args.min_confidence,
        )
        for m, s in sorted(signals.items()):
            print(f"{m}: {list(s.sectors)} ({s.item_count}条, conf={s.confidence:.2f})")
        return

    if args.step == "search":
        sectors = [s.strip() for s in args.sectors.split(",") if s.strip()]
        universe = load_universe()
        holdings = load_holdings()
        candidates = search_fund_candidates(sectors, universe, holdings)
        for c in candidates[:20]:
            print(f"  {c.code} {c.name:<30s} [{c.sector}] via={c.match_method}")
        print(f"  共 {len(candidates)} 只")
        return

    if args.step == "filter":
        codes = [s.strip() for s in args.codes.split(",") if s.strip()]
        universe = load_universe()
        holdings = load_holdings()
        nav_cache: dict[str, pd.Series] = {}
        candidates: list[FundCandidate] = []
        for code in codes:
            code6 = code.zfill(6)
            try:
                nav = load_nav_strict(code6, return_basis=DEFAULT_RETURN_BASIS)
            except Exception:
                nav = None
            if nav is not None:
                nav_cache[code6] = nav
            row = universe[universe["code6"] == code6]
            name = str(row["name"].iloc[0]) if not row.empty else code6
            candidates.append(FundCandidate(code=code6, name=name, sector=None, match_method="fallback"))
        filtered = filter_by_main_force(candidates, nav_cache)
        for c in filtered:
            print(f"  {c.code} {c.name}")
        return

    if args.step == "score":
        codes = [s.strip() for s in args.codes.split(",") if s.strip()]
        universe = load_universe()
        nav_cache: dict[str, pd.Series] = {}
        candidates: list[FundCandidate] = []
        for code in codes:
            code6 = code.zfill(6)
            try:
                nav = load_nav_strict(code6, return_basis=DEFAULT_RETURN_BASIS)
            except Exception:
                nav = None
            if nav is not None:
                nav_cache[code6] = nav
            row = universe[universe["code6"] == code6]
            name = str(row["name"].iloc[0]) if not row.empty else code6
            candidates.append(FundCandidate(code=code6, name=name, sector=None, match_method="fallback"))
        scored = score_fund_quality(candidates, nav_cache, pd.Timestamp.now())
        for f in scored:
            print(f"  {f.code} {f.name:<30s} quality={f.quality_score:.3f}")
        return

    if args.step == "regime":
        universe = load_universe()
        nav_cache: dict[str, pd.Series] = {}
        for _, row in universe.iterrows():
            code = str(row["code6"])
            try:
                nav = load_nav_strict(code, return_basis=DEFAULT_RETURN_BASIS)
            except Exception:
                nav = None
            if nav is not None:
                nav_cache[code] = nav
        market_nav = _build_market_nav(nav_cache, args.regime_window)
        regime = classify_market_regime(market_nav, args.regime_window)
        print(f"市场状态: {regime}, 仓位: {REGIME_POSITION.get(regime, 1.0):.0%}")
        return

    parser.print_help()


if __name__ == "__main__":
    main()
