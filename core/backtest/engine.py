"""回测引擎：月度循环 + 可插拔模块。

核心流程：信号 → 选基 → 评分 → 仓位 → 收益计算 → 基准对比
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
import inspect
from typing import Callable

import numpy as np
import pandas as pd

from core.backtest.data import (
    BacktestData,
    FundCandidate,
    FundDetail,
    PositionedFund,
    ScoredFund,
)
from core.backtest.position import apply_regime
from core.backtest.score import score_quality
from core.backtest.select import select_by_sector
from scripts._backtest_common import classify_market_regime

log = logging.getLogger(__name__)


# ── 配置 ─────────────────────────────────────────────────────────────────────


@dataclass
class BacktestConfig:
    """回测配置。

    所有可插拔函数必须签名一致：
        select_fn(data, ..., top_k=...) → list[FundCandidate]
        score_fn(candidates, data, as_of, ...) → list[ScoredFund]
        position_fn(funds, data, ...) → list[PositionedFund]
    """
    name: str                                    # 回测名称
    date_range: tuple[str, str]                  # (start, end) 格式 "YYYY-MM-DD"
    top_k: int = 5                               # 选基数量
    cost_bps: float = 20                         # 交易成本(bps)
    min_confidence: float = 0.3                  # 最低信号置信度

    # 可插拔函数
    select_fn: Callable[..., list[FundCandidate]] = field(default=select_by_sector)
    score_fn: Callable[..., list[ScoredFund]] = field(default=score_quality)
    position_fn: Callable[..., list[PositionedFund]] = field(default=apply_regime)

    # 额外参数
    select_kwargs: dict = field(default_factory=dict)
    score_kwargs: dict = field(default_factory=dict)
    position_kwargs: dict = field(default_factory=dict)

    # 基准
    benchmark: str = "equal_weight"              # equal_weight | all_funds


@dataclass
class MonthResult:
    """单月回测结果。"""
    month: str
    strategy_return: float
    benchmark_return: float
    selected_funds: list[FundDetail]
    regime: str
    n_candidates: int
    metadata: dict[str, object] = field(default_factory=dict)
    backtest_credibility: str = "blocked"
    gate_unlock: bool = False
    source_approval_status: str = "not_approved"
    production_allowed: bool = False
    research_only: bool = True


# ── 工具函数 ──────────────────────────────────────────────────────────────────



def _call_position_fn(
    position_fn: Callable[..., object],
    funds: list[ScoredFund],
    data: BacktestData,
    as_of: pd.Timestamp,
    position_kwargs: dict,
) -> tuple[list[PositionedFund], str]:
    """调用仓位函数；as_of/decision_date 为引擎保留边界参数。

    - 调用前始终从 position_kwargs 剥离 as_of / decision_date，防止调用方
      用未来日期覆盖引擎上月末决策日。
    - 再按签名注入且仅注入引擎计算的 as_of：
        * apply_regime 或接受 as_of → 注入 as_of
        * 仅接受 decision_date → 注入 decision_date（值为引擎 as_of）
        * 仅 **kwargs → 注入 as_of
        * 旧签名 → 不注入日期键
    - 其余 position_kwargs 原样保留。
    """
    kwargs = dict(position_kwargs or {})
    # 引擎保留键：调用方不得覆盖
    kwargs.pop("as_of", None)
    kwargs.pop("decision_date", None)

    inject_key: str | None = None
    if position_fn is apply_regime:
        inject_key = "as_of"
    else:
        try:
            params = inspect.signature(position_fn).parameters
        except (TypeError, ValueError):
            params = {}
        if "as_of" in params:
            inject_key = "as_of"
        elif "decision_date" in params:
            inject_key = "decision_date"
        elif any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            inject_key = "as_of"

    if inject_key is not None:
        kwargs[inject_key] = as_of

    result = position_fn(funds, data, **kwargs)
    if not isinstance(result, tuple) or len(result) != 2:
        raise TypeError(
            "position_fn must return (list[PositionedFund], regime:str); "
            f"got {type(result)!r}"
        )
    return result  # type: ignore[return-value]



def _get_monthly_return(nav: pd.Series, year: int, month: int) -> float | None:
    """计算单月收益。

    Args:
        nav: NAV序列。
        year: 年份。
        月份: 1-12。

    Returns:
        月收益率，或None（数据不足）。
    """
    if nav.empty:
        return None
    if month < 1 or month > 12:
        return None
    mask = (nav.index.year == year) & (nav.index.month == month)
    month_data = nav[mask]
    if len(month_data) < 2:
        return None
    return float(month_data.iloc[-1] / month_data.iloc[0] - 1)


def _get_forward_return(nav_cache: dict[str, pd.Series], code: str, signal_month: str) -> float:
    """计算下月收益。

    Args:
        nav_cache: NAV缓存。
        code: 基金代码。
        signal_month: 信号月 "YYYY-MM"。

    Returns:
        下月收益率，无数据时返回 0.0。
    """
    parts = signal_month.split("-")
    if len(parts) != 2:
        return 0.0
    year, month = int(parts[0]), int(parts[1])
    next_month = month + 1
    next_year = year
    if next_month > 12:
        next_month = 1
        next_year += 1

    nav = nav_cache.get(code)
    if nav is None:
        return 0.0

    ret = _get_monthly_return(nav, next_year, next_month)
    return ret if ret is not None else 0.0


def _get_top_holdings(holdings: pd.DataFrame, code: str, n: int = 5) -> str:
    """获取基金前N大重仓股。

    Args:
        holdings: 持仓DataFrame。
        code: 基金代码。
        n: 取前N大。

    Returns:
        格式化字符串 "股票名(weight%), ..."。无数据时返回空字符串。
    """
    if holdings.empty or not code:
        return ""
    h = holdings[holdings["fund_code"] == code].sort_values("weight_pct", ascending=False).head(n)
    if h.empty:
        return ""
    return ", ".join(
        f"{row['stock_name']}({row['weight_pct']:.1f}%)"
        for _, row in h.iterrows()
    )


# ── 引擎 ─────────────────────────────────────────────────────────────────────


def run_backtest(
    config: BacktestConfig,
    data: BacktestData,
) -> list[MonthResult]:
    """运行回测。

    Args:
        config: 回测配置。
        data: 数据容器。

    Returns:
        每月回测结果列表。
    """
    # 边界校验
    if not config.date_range or len(config.date_range) != 2:
        log.error("date_range 格式错误: %s", config.date_range)
        return []
    if config.top_k <= 0:
        log.error("top_k <= 0: %d", config.top_k)
        return []
    if config.cost_bps < 0:
        log.error("cost_bps < 0: %f", config.cost_bps)
        return []

    signals = data.load_signals(config.date_range, config.min_confidence)

    # 月份范围
    start_str, end_str = config.date_range
    if signals:
        months = sorted(signals.keys())
        months = [m for m in months if start_str[:7] <= m <= end_str[:7]]
    else:
        # 无信号时从日期范围生成月份（用于 select_universe 等不依赖信号的模式）
        months = _generate_months(start_str[:7], end_str[:7])

    if not months:
        log.warning("月份范围内无数据")
        return []

    log.info("回测 %s: %d 月 (%s ~ %s)", config.name, len(months), months[0], months[-1])

    results: list[MonthResult] = []
    prev_codes: set[str] = set()  # 上月持仓，用于计算换手成本

    def _basis_counts(rows: list[dict[str, object]], key: str) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in rows:
            value = str(row.get(key) or "")
            if value:
                counts[value] = counts.get(value, 0) + 1
        return counts

    for month_str in months:
        signal = signals.get(month_str)
        sectors = signal.sectors if signal else ()

        # 决策日 = 上月末；holdings / 选基 / top_holdings 共用同一 as_of
        prev_month_end = (pd.Timestamp(f"{month_str}-01") - pd.offsets.Day(1)).strftime("%Y-%m-%d")
        holdings = data.load_holdings(as_of=prev_month_end)

        # Step 1: 选基（信号月初触发，用上月末可见持仓避免前视偏差）
        candidates = config.select_fn(
            data, top_k=config.top_k * 10,
            sectors=sectors, as_of=prev_month_end, **config.select_kwargs,
        )

        if not candidates:
            log.info("%s: 无候选基金", month_str)
            continue

        # Step 2: 评分（信号月初触发，只能用上月末数据，避免前视偏差）
        as_of = pd.Timestamp(f"{month_str}-01") - pd.offsets.Day(1)
        scored = config.score_fn(candidates, data, as_of, **config.score_kwargs)

        # 取 Top-K
        valid_scored = [f for f in scored if f.quality_score >= 0]
        valid_scored.sort(key=lambda f: f.quality_score, reverse=True)
        top_funds = valid_scored[:config.top_k]

        if not top_funds:
            log.info("%s: 无有效评分基金", month_str)
            continue

        # Step 3: 仓位
        positioned, regime = _call_position_fn(
            config.position_fn, top_funds, data, as_of, config.position_kwargs
        )

        if not positioned:
            continue

        # Step 4: 计算收益
        fund_details: list[FundDetail] = []
        strategy_returns: list[float] = []
        selected_nav_basis: list[dict[str, object]] = []

        cur_codes = {p.code for p in positioned}
        new_codes = cur_codes - prev_codes  # 本月新买入，需扣成本
        prev_codes = cur_codes

        for p in positioned:
            nav = data.nav_cache.get(p.code)
            nav_attrs = getattr(nav, "attrs", {}) if nav is not None else {}
            research_only = False if nav_attrs.get("research_only") is False else True
            production_allowed = nav_attrs.get("production_allowed") is True
            selected_nav_basis.append({
                "code": p.code,
                "return_basis": str(nav_attrs.get("return_basis") or ""),
                "nav_basis_used": str(nav_attrs.get("nav_basis_used") or ""),
                "research_only": research_only,
                "production_allowed": production_allowed,
                "degraded_reason": str(nav_attrs.get("degraded_reason") or ""),
            })
            ret = _get_forward_return(data.nav_cache, p.code, month_str)

            fund_details.append(FundDetail(
                signal_month=month_str,
                return_month=_next_month(month_str),
                code=p.code,
                name=p.name,
                sector=p.sector,
                quality_score=round(p.quality_score, 3),
                position_pct=round(p.position_pct, 2),
                forward_return=round(ret * 100, 2),
                top_holdings=_get_top_holdings(holdings, p.code),
            ))
            strategy_returns.append(ret * p.position_pct)

        # 策略收益：加权平均，归一化后扣成本
        if strategy_returns:
            total_weight = sum(p.position_pct for p in positioned)
            strategy_ret = sum(strategy_returns) / max(total_weight, 0.01)
            # 成本按持有只数均摊，不受 position_pct 缩放影响
            n_new = len(new_codes)
            strategy_ret -= (config.cost_bps / 10000) * n_new / max(len(positioned), 1)
        else:
            strategy_ret = 0.0

        # 基准收益：全池等权
        benchmark_ret = _compute_benchmark(data, month_str)

        month_metadata: dict[str, object] = {
            "backtest_credibility": "blocked",
            "gate_unlock": False,
            "source_approval_status": "not_approved",
            "production_allowed": False,
            "research_only": True,
            "selected_fund_nav_basis": selected_nav_basis,
            "return_basis_by_code": {
                str(row["code"]): str(row.get("return_basis") or "")
                for row in selected_nav_basis
            },
            "nav_basis_used_by_code": {
                str(row["code"]): str(row.get("nav_basis_used") or "")
                for row in selected_nav_basis
            },
            "degraded_reason_by_code": {
                str(row["code"]): str(row.get("degraded_reason") or "")
                for row in selected_nav_basis
            },
            "return_basis_counts": _basis_counts(selected_nav_basis, "return_basis"),
            "nav_basis_used_counts": _basis_counts(selected_nav_basis, "nav_basis_used"),
            "degraded_reason_counts": _basis_counts(selected_nav_basis, "degraded_reason"),
            "basis_metadata_missing_codes": [
                str(row["code"])
                for row in selected_nav_basis
                if not row.get("return_basis") or not row.get("nav_basis_used")
            ],
        }

        results.append(MonthResult(
            month=month_str,
            strategy_return=round(strategy_ret, 6),
            benchmark_return=round(benchmark_ret, 6),
            selected_funds=fund_details,
            regime=regime,
            n_candidates=len(candidates),
            metadata=month_metadata,
            backtest_credibility="blocked",
            gate_unlock=False,
            source_approval_status="not_approved",
            production_allowed=False,
            research_only=True,
        ))

        log.info("%s: 策略=%+.2f%%, 基准=%+.2f%%, 超额=%+.2f%% (%d只)",
                 month_str,
                 strategy_ret * 100,
                 benchmark_ret * 100,
                 (strategy_ret - benchmark_ret) * 100,
                 len(positioned))

    return results


def _generate_months(start: str, end: str) -> list[str]:
    """从 "YYYY-MM" 范围生成月份列表。"""
    months: list[str] = []
    y, m = int(start[:4]), int(start[5:7])
    ye, me = int(end[:4]), int(end[5:7])
    while (y, m) <= (ye, me):
        months.append(f"{y}-{m:02d}")
        m += 1
        if m > 12:
            m = 1
            y += 1
    return months


def _next_month(month_str: str) -> str:
    """计算下一个月。"2026-06" → "2026-07"。"""
    parts = month_str.split("-")
    year, month = int(parts[0]), int(parts[1])
    next_month = month + 1
    next_year = year
    if next_month > 12:
        next_month = 1
        next_year += 1
    return f"{next_year}-{next_month:02d}"


def _compute_benchmark(data: BacktestData, month_str: str) -> float:
    """计算基准收益（全池等权）。

    Args:
        data: 回测数据容器。
        month_str: 信号月 "YYYY-MM"。

    Returns:
        基准收益率。
    """
    universe = data.load_universe()
    nav_cache = data.nav_cache

    next_m = _next_month(month_str)
    parts = next_m.split("-")
    next_year, next_month = int(parts[0]), int(parts[1])

    returns: list[float] = []
    for code in universe:
        nav = nav_cache.get(code)
        if nav is None:
            continue
        ret = _get_monthly_return(nav, next_year, next_month)
        if ret is not None:
            returns.append(ret)

    return float(np.mean(returns)) if returns else 0.0


# ── CLI ──────────────────────────────────────────────────────────────────────


def main() -> None:
    """CLI 入口。"""
    import argparse

    parser = argparse.ArgumentParser(description="统一回测引擎")
    parser.add_argument("--mode", type=str, default="pipeline",
                        choices=["pipeline", "selection", "policy_pool", "factor_ic"],
                        help="回测模式")
    parser.add_argument("--start", type=str, default="2025-12-31")
    parser.add_argument("--end", type=str, default="2026-06-30")
    parser.add_argument("--top", type=int, default=5)
    parser.add_argument("--cost-bps", type=float, default=20)
    parser.add_argument("--min-confidence", type=float, default=0.0)
    parser.add_argument("--detail", action="store_true")
    args = parser.parse_args()

    # 按模式配置
    if args.mode == "pipeline":
        config = BacktestConfig(
            name="红利因子",
            date_range=(args.start, args.end),
            top_k=args.top,
            cost_bps=args.cost_bps,
            min_confidence=args.min_confidence,
            select_fn=select_by_sector,
            score_fn=score_quality,
            position_fn=apply_regime,
        )
    elif args.mode == "selection":
        from core.backtest.select import select_universe
        config = BacktestConfig(
            name="纯选基",
            date_range=(args.start, args.end),
            top_k=args.top,
            cost_bps=args.cost_bps,
            select_fn=select_universe,
            score_fn=score_quality,
            position_fn=apply_regime,
        )
    elif args.mode == "policy_pool":
        config = BacktestConfig(
            name="政策池",
            date_range=(args.start, args.end),
            top_k=args.top,
            cost_bps=args.cost_bps,
            min_confidence=args.min_confidence,
            select_fn=select_by_sector,
            score_fn=score_quality,
            position_fn=apply_regime,
        )
    elif args.mode == "factor_ic":
        # ICIR加权因子选基 — 用因子预测力选基金
        factor_weights = {
            "recovery_speed": 1.70,
            "tail_ratio": 1.24,
            "skewness": 1.04,
            "gain_loss_ratio": 0.91,
            "max_dd_duration": 0.90,
            "mom_12m": 0.89,
            "ann_ret": 0.84,
            "consistency": 0.82,
            "calmar": 0.78,
            "sortino": 0.77,
        }
        from core.backtest.score import score_factors
        from core.backtest.select import select_universe
        config = BacktestConfig(
            name="ICIR因子选基",
            date_range=(args.start, args.end),
            top_k=args.top,
            cost_bps=args.cost_bps,
            select_fn=select_universe,
            score_fn=score_factors,
            position_fn=apply_regime,
            score_kwargs={"factor_weights": factor_weights},
        )
    else:
        parser.error(f"未知模式: {args.mode}")

    # 加载数据
    data = BacktestData.load(config.date_range, config.min_confidence)

    # 运行回测
    results = run_backtest(config, data)

    # 输出报告
    from core.backtest.report import print_fund_details, print_summary, save_csv
    print_summary(results, config)
    if args.detail:
        print_fund_details(results)
    save_csv(results, Path("results") / f"backtest_{args.mode}")


if __name__ == "__main__":
    main()
