"""回测引擎：月度循环 + 可插拔模块。

核心流程：信号 → 选基 → 评分 → 仓位 → 收益计算 → 基准对比
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
import inspect
import sys
from typing import Callable

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
_SCRIPT_DIR = str(Path(__file__).resolve().parent)
while _SCRIPT_DIR in sys.path:
    sys.path.remove(_SCRIPT_DIR)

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
from core.metrics import (
    DEFAULT_RETURN_BASIS,
    MAX_NAV_GAP_DAYS,
    NavBasisError,
    validate_research_nav_aggregation_contract,
)
from core.backtest.personal_research import DEFAULT_PERSONAL_RESEARCH_CONTRACT, PersonalResearchContract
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
    return_basis: str = DEFAULT_RETURN_BASIS
    # Optional metadata/profile for the personal research contract.  The
    # monthly engine remains an auxiliary monthly path and does not replace
    # the daily lot model.
    personal_research: bool = False
    personal_research_contract: PersonalResearchContract | None = None
    research_contract: PersonalResearchContract | None = None
    fee_schedule: object | None = None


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



def _get_monthly_return(
    nav: pd.Series,
    year: int,
    month: int,
    *,
    max_gap_days: int = MAX_NAV_GAP_DAYS,
) -> float | None:
    """Compute decision-date-to-month-end return without stale/fabricated fills."""
    if nav.empty or month < 1 or month > 12:
        return None

    month_start = pd.Timestamp(year=year, month=month, day=1)
    month_end = month_start + pd.offsets.MonthEnd(0)
    index = pd.DatetimeIndex(pd.to_datetime(nav.index, errors="coerce")).normalize()
    if index.isna().any() or index.has_duplicates or not index.is_monotonic_increasing:
        return None
    gaps = index.to_series().diff().dt.days.dropna()
    if not gaps.empty and int(gaps.max()) > max_gap_days:
        return None
    values = pd.to_numeric(nav, errors="coerce").to_numpy(dtype=float)
    if not np.isfinite(values).all() or not (values > 0).all():
        return None

    normalized = pd.Series(values, index=index)
    decision_date = month_start - pd.Timedelta(days=1)
    prior = normalized[normalized.index <= decision_date]
    ending = normalized[normalized.index <= month_end]
    if prior.empty or ending.empty:
        return None

    start_date = prior.index[-1]
    end_date = ending.index[-1]
    if start_date >= end_date:
        return None
    if (decision_date - start_date).days > max_gap_days:
        return None
    if (month_end - end_date).days > max_gap_days:
        return None
    return float(ending.iloc[-1] / prior.iloc[-1] - 1)


def _get_forward_return(nav_cache: dict[str, pd.Series], code: str, signal_month: str) -> float | None:
    """计算下月收益。

    Args:
        nav_cache: NAV缓存。
        code: 基金代码。
        signal_month: 信号月 "YYYY-MM"。

    Returns:
        下月收益率，无有效边界时返回 ``None``。
    """
    parts = signal_month.split("-")
    if len(parts) != 2:
        return None
    year, month = int(parts[0]), int(parts[1])
    next_month = month + 1
    next_year = year
    if next_month > 12:
        next_month = 1
        next_year += 1

    nav = nav_cache.get(code)
    if nav is None:
        return None

    return _get_monthly_return(nav, next_year, next_month)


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

    try:
        nav_contract = validate_research_nav_aggregation_contract(
            data.nav_cache,
            context="unified_backtest",
            max_gap_days=MAX_NAV_GAP_DAYS,
        )
    except NavBasisError as exc:
        log.error("NAV aggregation contract rejected unified backtest: %s", exc)
        return []

    expected_basis = str(config.return_basis or DEFAULT_RETURN_BASIS)
    expected_basis = {
        "unit_nav": DEFAULT_RETURN_BASIS,
        "nav": DEFAULT_RETURN_BASIS,
        "unit_nav_unadjusted": DEFAULT_RETURN_BASIS,
        "acc_nav": "acc_nav_research_only",
        "adjusted_nav": "adjusted_nav_research_candidate",
    }.get(expected_basis, expected_basis)
    personal_contract = (
        config.personal_research_contract
        or config.research_contract
        or (DEFAULT_PERSONAL_RESEARCH_CONTRACT if config.personal_research else None)
    )
    if personal_contract is not None and not isinstance(personal_contract, PersonalResearchContract):
        log.error("invalid personal research contract: %r", personal_contract)
        return []
    contract_metadata: dict[str, object] = {
        "model_profile": "monthly_auxiliary",
        "personal_research": personal_contract is not None,
        "gross_return_basis": "unit_nav_price_return",
        "net_return": None,
        "net_return_status": "blocked_missing_fee_schedule",
    }
    if personal_contract is not None:
        contract_metadata["personal_research_contract"] = personal_contract.to_dict()
    observed_bases = {
        str(value)
        for value in (nav_contract.get("basis_by_code") or {}).values()
        if str(value)
    }
    if observed_bases and observed_bases != {expected_basis}:
        log.error(
            "NAV return basis does not match BacktestConfig: expected=%s observed=%s",
            expected_basis,
            sorted(observed_bases),
        )
        return []

    signals = data.load_signals(config.date_range, config.min_confidence)

    # 月份范围：即使信号字典非空，也要保留范围内的空月。
    # 稀疏信号月不能跳过空周期，否则上一期持仓会错误地跨越未决策月份。
    start_str, end_str = config.date_range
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

    def _append_cash_month(
        month_str: str,
        reason: str,
        n_candidates: int = 0,
        *,
        excluded_codes: dict[str, str] | None = None,
        previous_holdings: set[str] | None = None,
    ) -> None:
        benchmark_ret, benchmark_diagnostics = _compute_benchmark_details(data, month_str)
        prior_codes = sorted(str(code) for code in (previous_holdings or set()))
        metadata: dict[str, object] = {
            "backtest_credibility": "blocked",
            "gate_unlock": False,
            "source_approval_status": "not_approved",
            "production_allowed": False,
            "research_only": True,
            "cycle_status": "cash",
            "cash_reason": reason,
            "decision_date": (pd.Timestamp(f"{month_str}-01") - pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
            "holding_month": _next_month(month_str),
            "holding_start": f"{_next_month(month_str)}-01",
            "holding_end": str(_month_end(_next_month(month_str)).date()),
            "n_valid_members": 0,
            "excluded_funds": excluded_codes or {},
            "previous_holdings": prior_codes,
            "current_holdings": [],
            "new_holdings": [],
            "cost_basis": {
                "method": "no_investment_cash_cycle",
                "cost_bps": float(config.cost_bps),
                "new_weight": 0.0,
                "cost_return": 0.0,
            },
            "benchmark": benchmark_diagnostics,
            "nav_contract": nav_contract,
            "return_basis": expected_basis,
            "return_basis_counts": {},
            "nav_basis_used_counts": {},
            "degraded_reason_counts": {},
            "basis_metadata_missing_codes": [],
        }
        metadata.update(contract_metadata)
        results.append(MonthResult(
            month=month_str,
            strategy_return=0.0,
            benchmark_return=benchmark_ret,
            selected_funds=[],
            regime="cash",
            n_candidates=n_candidates,
            metadata=metadata,
            backtest_credibility="blocked",
            gate_unlock=False,
            source_approval_status="not_approved",
            production_allowed=False,
            research_only=True,
        ))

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
            previous_holdings = set(prev_codes)
            prev_codes = set()
            _append_cash_month(month_str, "no_candidates", previous_holdings=previous_holdings)
            continue

        # Step 2: 评分（信号月初触发，只能用上月末数据，避免前视偏差）
        as_of = pd.Timestamp(f"{month_str}-01") - pd.offsets.Day(1)
        scored = config.score_fn(candidates, data, as_of, **config.score_kwargs)

        # 取 Top-K
        valid_scored = [f for f in scored if f.quality_score >= 0]
        valid_scored.sort(
            key=lambda f: (-float(f.quality_score), str(f.code)),
        )
        top_funds = valid_scored[:config.top_k]

        if not top_funds:
            log.info("%s: 无有效评分基金", month_str)
            previous_holdings = set(prev_codes)
            prev_codes = set()
            _append_cash_month(
                month_str,
                "no_valid_scores",
                len(candidates),
                previous_holdings=previous_holdings,
            )
            continue

        # Step 3: 仓位
        positioned, regime = _call_position_fn(
            config.position_fn, top_funds, data, as_of, config.position_kwargs
        )

        if not positioned:
            previous_holdings = set(prev_codes)
            prev_codes = set()
            _append_cash_month(
                month_str,
                "no_positions",
                len(candidates),
                previous_holdings=previous_holdings,
            )
            continue

        # Step 4: 计算收益。没有有效的两端 NAV 时，该基金是现金，不是
        # “收益为 0 的基金”；同时保留排除原因供审计。
        fund_details: list[FundDetail] = []
        strategy_returns: list[float] = []
        selected_nav_basis: list[dict[str, object]] = []
        excluded_funds: dict[str, str] = {}

        valid_positioned: list[PositionedFund] = []
        for p in sorted(positioned, key=lambda item: str(item.code)):
            ret = _get_forward_return(data.nav_cache, p.code, month_str)
            if ret is None or not np.isfinite(ret):
                excluded_funds[str(p.code)] = "missing_or_stale_decision_or_month_end_nav"
                continue
            valid_positioned.append(p)
            nav = data.nav_cache.get(p.code)
            nav_attrs = getattr(nav, "attrs", {}) if nav is not None else {}
            research_only = False if nav_attrs.get("research_only") is False else True
            production_allowed = nav_attrs.get("production_allowed") is True
            resolution = nav_attrs.get("nav_resolution") if isinstance(nav_attrs, dict) else None
            selected_nav_basis.append({
                "code": p.code,
                "return_basis": str(
                    (resolution or {}).get("return_basis")
                    if isinstance(resolution, dict)
                    else nav_attrs.get("return_basis") or ""
                ),
                "nav_basis_used": str(
                    (resolution or {}).get("nav_basis_used")
                    if isinstance(resolution, dict)
                    else nav_attrs.get("nav_basis_used") or ""
                ),
                "research_only": research_only,
                "production_allowed": production_allowed,
                "degraded_reason": str(
                    (resolution or {}).get("degraded_reason")
                    if isinstance(resolution, dict)
                    else nav_attrs.get("degraded_reason") or ""
                ),
            })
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

        if not valid_positioned:
            previous_holdings = set(prev_codes)
            prev_codes = set()
            _append_cash_month(
                month_str,
                "no_valid_position_returns",
                len(candidates),
                excluded_codes=excluded_funds,
                previous_holdings=previous_holdings,
            )
            log.info("%s: 无有效持仓收益，现金周期 (%s)", month_str, list(excluded_funds))
            continue

        cur_codes = {p.code for p in valid_positioned}
        new_codes = cur_codes - prev_codes  # 本月新买入，需扣成本
        previous_holdings = sorted(str(code) for code in prev_codes)
        prev_codes = cur_codes

        # 策略收益：加权平均，归一化后扣成本
        gross_strategy_return = 0.0
        new_weight = 0.0
        cost_return = 0.0
        if strategy_returns:
            total_weight = sum(p.position_pct for p in valid_positioned)
            gross_strategy_return = sum(strategy_returns) / max(total_weight, 0.01)
            # 成本只计新增持仓，并按新增仓位权重计费。
            new_weight = sum(
                p.position_pct for p in valid_positioned if p.code in new_codes
            ) / max(total_weight, 0.01)
            cost_return = -(config.cost_bps / 10000) * new_weight
        strategy_ret = gross_strategy_return + cost_return

        # 基准收益：使用相同的决策日前→持有月末区间，只纳入有效成员。
        benchmark_ret, benchmark_diagnostics = _compute_benchmark_details(data, month_str)

        month_metadata: dict[str, object] = {
            "backtest_credibility": "blocked",
            "gate_unlock": False,
            "source_approval_status": "not_approved",
            "production_allowed": False,
            "research_only": True,
            "cycle_status": "invested",
            "decision_date": prev_month_end,
            "holding_month": _next_month(month_str),
            "holding_start": f"{_next_month(month_str)}-01",
            "holding_end": str(_month_end(_next_month(month_str)).date()),
            "n_valid_members": len(valid_positioned),
            "excluded_funds": excluded_funds,
            "previous_holdings": previous_holdings,
            "current_holdings": sorted(str(code) for code in cur_codes),
            "new_holdings": sorted(str(code) for code in new_codes),
            "gross_strategy_return": round(gross_strategy_return, 12),
            "cost_basis": {
                "method": "new_holdings_position_weight",
                "cost_bps": float(config.cost_bps),
                "new_weight": round(float(new_weight), 12),
                "cost_return": round(float(cost_return), 12),
            },
            "benchmark": benchmark_diagnostics,
            "nav_contract": nav_contract,
            "return_basis": expected_basis,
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
        month_metadata.update(contract_metadata)

        results.append(MonthResult(
            month=month_str,
            strategy_return=round(strategy_ret, 6),
            benchmark_return=round(benchmark_ret, 6) if np.isfinite(benchmark_ret) else float("nan"),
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
                 benchmark_ret * 100 if np.isfinite(benchmark_ret) else float("nan"),
                 (strategy_ret - benchmark_ret) * 100 if np.isfinite(benchmark_ret) else float("nan"),
                 len(valid_positioned))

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


def _month_end(month_str: str) -> pd.Timestamp:
    return pd.Timestamp(f"{month_str}-01") + pd.offsets.MonthEnd(0)


def _compute_benchmark_details(
    data: BacktestData,
    month_str: str,
) -> tuple[float, dict[str, object]]:
    """Return benchmark and diagnostics for the exact strategy holding interval."""
    universe = data.load_universe()
    nav_cache = data.nav_cache
    valid_returns: list[float] = []
    included_codes: list[str] = []
    excluded_codes: dict[str, str] = {}
    holding_month = _next_month(month_str)
    parts = holding_month.split("-")
    holding_year, holding_month_num = int(parts[0]), int(parts[1])
    for code in sorted(universe, key=str):
        nav = nav_cache.get(code)
        if nav is None:
            excluded_codes[str(code)] = "missing_nav"
            continue
        ret = _get_monthly_return(nav, holding_year, holding_month_num)
        if ret is None or not np.isfinite(ret):
            excluded_codes[str(code)] = "missing_or_stale_decision_or_month_end_nav"
            continue
        included_codes.append(str(code))
        valid_returns.append(float(ret))

    diagnostics: dict[str, object] = {
        "holding_month": holding_month,
        "decision_date": (
            pd.Timestamp(f"{holding_month}-01") - pd.Timedelta(days=1)
        ).strftime("%Y-%m-%d"),
        "holding_start": f"{holding_month}-01",
        "holding_end": str(_month_end(holding_month).date()),
        "included_codes": included_codes,
        "excluded_codes": excluded_codes,
        "n_valid_members": len(included_codes),
    }
    if not valid_returns:
        diagnostics["exclusion_reason"] = "no_valid_benchmark_members"
        return float("nan"), diagnostics
    return float(np.mean(valid_returns)), diagnostics


def _compute_benchmark(data: BacktestData, month_str: str) -> float:
    """计算基准收益（全池有效成员等权）。

    Args:
        data: 回测数据容器。
        month_str: 信号月 "YYYY-MM"。

    Returns:
        基准收益率。
    """
    return _compute_benchmark_details(data, month_str)[0]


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
    data = BacktestData.load(config)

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
