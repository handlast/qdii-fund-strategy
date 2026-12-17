"""做T交易引擎：日循环 + CLI。

日循环：更新NAV → 计算因子 → 生成信号 → 执行交易 → 记录结果
"""

from __future__ import annotations

import argparse
import copy
import logging
import sys
import weakref
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(_ROOT))

from core.metrics import (
    DEFAULT_RETURN_BASIS,
    NavBasisError,
    calc_max_drawdown,
    calc_sharpe,
    load_nav_dataframe,
    resolve_nav_basis,
    validate_research_nav_aggregation_contract,
    NAV_DIR,
)
from core.factor_utils import compute_nav_factors
from core.trading.executor import TradingConfig, execute_daily
from core.trading.settlement_calendar import resolve_settlement_date
from core.trading.signal import (
    DailySignal,
    evaluate_factor_t_filter,
    generate_signal,
    generate_t_signal,
)
from core.trading.position import Portfolio, Position, Trade


_NAV_RESOLUTION_CACHE: dict[
    tuple[int, str, bool],
    tuple[
        weakref.ReferenceType[pd.DataFrame],
        pd.Series,
        pd.Series,
        dict[str, object],
        dict[str, object],
    ],
] = {}

log = logging.getLogger(__name__)

_GATE_SNAPSHOT = {
    "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
    "gate_unlock": False,
    "production_allowed": False,
}


# ── 数据结构 ─────────────────────────────────────────────────────────────────


@dataclass
class DayResult:
    """单日结果。"""

    date: str
    portfolio_value: float
    cash: float
    positions: dict[str, Position]
    trades: list[Trade]
    daily_return: float
    factor_scores: dict[str, float]
    diagnostics: dict[str, Any] = field(default_factory=dict)


def _snapshot_positions(positions: Mapping[str, Position]) -> dict[str, Position]:
    """Copy position scalars and lots without traversing unrelated objects."""
    snapshots: dict[str, Position] = {}
    for code, position in positions.items():
        snapshot = copy.copy(position)
        snapshot.lots = [copy.copy(lot) for lot in position.lots]
        snapshots[code] = snapshot
    return snapshots


# ── 数据加载 ─────────────────────────────────────────────────────────────────


def load_fund_nav(
    code: str,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> pd.DataFrame | None:
    """加载基金日度NAV（委托 metrics 模块）。"""
    return load_nav_dataframe(code, return_basis=return_basis)


def _load_fund_nav_for_basis(code: str, return_basis: str) -> pd.DataFrame | None:
    """Load NAV with an explicit basis while preserving legacy test adapters."""
    try:
        return load_fund_nav(code, return_basis=return_basis)
    except TypeError as exc:
        # Existing research adapters sometimes expose ``load_fund_nav(code)``
        # only.  The resolver below still receives the explicit basis, so a
        # narrow compatibility fallback does not reintroduce basis guessing.
        if "unexpected keyword argument 'return_basis'" not in str(exc):
            raise
        return load_fund_nav(code)


def _resolve_return_and_execution_nav(
    df: pd.DataFrame,
    code: str,
    *,
    return_basis: str | None = None,
) -> tuple[pd.Series, pd.Series, dict[str, object], dict[str, object]]:
    """Resolve research/return NAV and execution NAV independently."""
    attrs = df.attrs if isinstance(df.attrs, dict) else {}
    selection_meta = dict(attrs.get("return_nav_selection") or {})
    declared = str(selection_meta.get("return_basis") or "")
    legacy_nav_compat = False
    declared = {
        "adjusted_nav": "adjusted_nav_research_candidate",
        "acc_nav": "acc_nav_research_only",
        "unit_nav": DEFAULT_RETURN_BASIS,
        "unit_nav_unadjusted": "unit_nav_unadjusted_research_only",
        "unit_nav_unadjusted_research_only": "unit_nav_unadjusted_research_only",
        "nav": DEFAULT_RETURN_BASIS,
    }.get(declared, declared)
    if return_basis is not None:
        declared = return_basis
    if not declared:
        candidate_columns = {"unit_nav", "acc_nav", "adjusted_nav", "nav"}.intersection(
            df.columns
        )
        if candidate_columns != {"nav"}:
            # A raw mixed frame has no safe implicit return basis.  A legacy
            # nav-only frame remains an explicit unit-NAV compatibility case.
            raise NavBasisError(
                f"{code}: missing explicit return_nav_selection metadata"
            )
        declared = DEFAULT_RETURN_BASIS
        legacy_nav_compat = True
    cache_key = (id(df), str(declared), legacy_nav_compat)
    cached = _NAV_RESOLUTION_CACHE.get(cache_key)
    if cached is not None and cached[0]() is df:
        return (
            cached[1],
            cached[2],
            dict(cached[3]),
            dict(cached[4]),
        )
    source_metadata = dict(attrs.get("source_metadata") or {})
    source_metadata["return_basis"] = declared
    gate_snapshot = attrs.get("gate_snapshot")
    if not isinstance(gate_snapshot, dict):
        gate_snapshot = dict(_GATE_SNAPSHOT)
    return_resolution = resolve_nav_basis(
        df,
        purpose="signal_research",
        mode="research_only",
        source_metadata=source_metadata,
        gate_snapshot=gate_snapshot,
        code=code,
    )
    execution_resolution = resolve_nav_basis(
        df,
        purpose="execution_price",
        mode="research_only",
        source_metadata={
            **source_metadata,
            "return_basis": "unit_nav_unadjusted_research_only",
        },
        gate_snapshot=gate_snapshot,
        code=code,
    )
    if legacy_nav_compat:
        for resolution in (return_resolution, execution_resolution):
            resolution.metadata["missing_source_metadata"] = list(
                resolution.metadata.get("missing_source_metadata") or []
            )
            resolution.series.attrs["nav_resolution"] = resolution.to_metadata()
    resolved = (
        return_resolution.series,
        execution_resolution.series,
        return_resolution.metadata,
        execution_resolution.metadata,
    )
    frame_ref = weakref.ref(
        df, lambda ref, key=cache_key: _NAV_RESOLUTION_CACHE.pop(key, None)
    )
    _NAV_RESOLUTION_CACHE[cache_key] = (frame_ref, *resolved)
    return resolved


def compute_daily_factor_score(
    nav_series: pd.Series,
    as_of: pd.Timestamp,
    factor_weights: dict[str, float],
    min_days: int = 120,
) -> float | None:
    """计算单只基金的日度因子评分（原始值）。

    Args:
        nav_series: NAV 序列（按日期升序）。
        as_of: 截止日期。
        factor_weights: 因子权重。
        min_days: 最少天数。

        Returns:
        因子评分原始值。数据不足或任一请求因子缺失返回 ``None``。
    """
    sub = nav_series[nav_series.index <= as_of]
    if len(sub) < min_days:
        return None

    factors = compute_nav_factors(sub.values, min_nav=min_days)
    if not factors:
        return None

    values: dict[str, float] = {}
    for factor in factor_weights:
        value = factors.get(factor)
        if value is None:
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        if not np.isfinite(number):
            return None
        values[factor] = number
    score = sum(values[factor] * weight for factor, weight in factor_weights.items())
    return float(score) if np.isfinite(score) else None


def normalize_factor_scores(
    raw_scores: dict[str, float],
) -> dict[str, float]:
    """将原始因子评分归一化到 0~1（截面百分位）。

    Args:
        raw_scores: {code: 原始评分}。

    Returns:
        {code: 归一化评分 0~1}。不足 3 只时返回原始排名比例。
    """
    if not raw_scores:
        return {}

    sorted_codes = sorted(raw_scores, key=lambda c: raw_scores[c])
    n = len(sorted_codes)
    if n < 3:
        # 不足3只时简单归一化
        min_v = min(raw_scores.values())
        max_v = max(raw_scores.values())
        span = max_v - min_v
        if span < 1e-10:
            return {c: 0.5 for c in raw_scores}
        return {c: (v - min_v) / span for c, v in raw_scores.items()}

    return {c: i / (n - 1) for i, c in enumerate(sorted_codes)}


def _nav_on_date(nav_s: pd.Series, dt: pd.Timestamp) -> tuple[float, str] | None:
    """Return the NAV published for exactly this date."""
    position = int(nav_s.index.searchsorted(dt, side="right")) - 1
    if position < 0 or nav_s.index[position] != dt:
        return None
    return float(nav_s.iloc[position]), nav_s.index[position].strftime("%Y-%m-%d")


def _visible_nav_context(
    nav_s: pd.Series, as_of: pd.Timestamp
) -> tuple[float | None, str | None, float]:
    """Return latest NAV/change visible before as_of, never including as_of."""
    position = int(nav_s.index.searchsorted(as_of, side="left")) - 1
    if position < 0:
        return None, None, 0.0

    current_nav = float(nav_s.iloc[position])
    nav_date = nav_s.index[position].strftime("%Y-%m-%d")
    nav_change_pct = 0.0
    if position >= 1:
        prev_nav = float(nav_s.iloc[position - 1])
        if prev_nav > 0:
            nav_change_pct = current_nav / prev_nav - 1.0
    return current_nav, nav_date, nav_change_pct


def _is_redeem_suspended(
    redeem_suspensions: dict[str, object] | None,
    code: str,
    date_str: str,
) -> bool:
    return _is_suspended_on(redeem_suspensions, code, date_str)


def _is_suspended_on(
    suspensions: dict[str, object] | None,
    code: str,
    date_str: str,
) -> bool:
    if not suspensions:
        return False
    dates = suspensions.get(code)
    if dates is None:
        return False
    if isinstance(dates, dict):
        return bool(dates.get(date_str))
    if isinstance(dates, (set, list, tuple)):
        return date_str in {str(d)[:10] for d in dates}
    return False


def _positive_constraint(value: float | None) -> bool:
    return value is not None and value > 0


def _settlement_holiday_count(settlement_holidays: object | None) -> int:
    if settlement_holidays is None:
        return 0
    if isinstance(settlement_holidays, (set, list, tuple)):
        return len({str(value)[:10] for value in settlement_holidays})
    return 0


# ── 引擎 ─────────────────────────────────────────────────────────────────────


def run_trading(
    fund_codes: list[str],
    factor_weights: dict[str, float],
    date_range: tuple[str, str],
    config: TradingConfig,
    initial_cash: float = 100000.0,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> list[DayResult]:
    """运行做T交易回测。

    Args:
        fund_codes: 基金代码列表。
        factor_weights: 因子权重。
        date_range: (start_date, end_date) 格式 "YYYY-MM-DD"。
        config: 交易配置。
        initial_cash: 初始现金。

    Returns:
        每日结果列表。
    """
    errors = config.validate()
    if errors:
        for e in errors:
            log.error("配置错误: %s", e)
        return []

    # 加载所有基金NAV。return NAV 与 execution NAV 分离，但主回测的
    # return basis 由调用方明确声明（默认 unit NAV 研究口径）。
    nav_data: dict[str, pd.DataFrame] = {}
    return_nav_series: dict[str, pd.Series] = {}
    execution_nav_series: dict[str, pd.Series] = {}
    return_basis_by_code: dict[str, str] = {}
    execution_basis_by_code: dict[str, str] = {}
    return_nav_metadata_by_code: dict[str, dict[str, object]] = {}
    execution_nav_metadata_by_code: dict[str, dict[str, object]] = {}

    for code in fund_codes:
        df = _load_fund_nav_for_basis(code, return_basis)
        if df is not None:
            try:
                return_series, execution_series, return_meta, execution_meta = (
                    _resolve_return_and_execution_nav(
                        df,
                        str(code),
                        return_basis=return_basis,
                    )
                )
            except NavBasisError as exc:
                log.warning("跳过 %s: NAV basis 无法解析: %s", code, exc)
                continue
            nav_data[code] = df
            return_nav_series[str(code)] = return_series
            execution_nav_series[str(code)] = execution_series
            return_basis_by_code[str(code)] = str(return_meta["return_basis"])
            execution_basis_by_code[str(code)] = str(execution_meta["return_basis"])
            return_nav_metadata_by_code[str(code)] = dict(return_meta)
            execution_nav_metadata_by_code[str(code)] = dict(execution_meta)

    if not nav_data:
        log.error("无有效基金NAV数据")
        return []
    if len(set(return_basis_by_code.values())) > 1:
        log.error(
            "拒绝混合 return NAV basis 聚合: %s",
            sorted(set(return_basis_by_code.values())),
        )
        return []
    try:
        nav_contract = validate_research_nav_aggregation_contract(
            return_nav_series,
            context="core.trading.run_trading",
        )
    except NavBasisError as exc:
        log.error("拒绝 NAV 聚合: %s", exc)
        return []

    # 确定交易日（取所有基金的并集）
    all_dates: set[str] = set()
    for nav_s in execution_nav_series.values():
        for dt in nav_s.index:
            all_dates.add(pd.Timestamp(dt).strftime("%Y-%m-%d"))

    start_dt = pd.Timestamp(date_range[0])
    end_dt = pd.Timestamp(date_range[1])
    trading_days = sorted(
        d
        for d in all_dates
        if start_dt.strftime("%Y-%m-%d") <= d <= end_dt.strftime("%Y-%m-%d")
    )

    if not trading_days:
        log.error("日期范围内无交易日")
        return []

    log.info(
        "交易回测: %d只基金, %d个交易日 (%s ~ %s)",
        len(nav_data),
        len(trading_days),
        trading_days[0],
        trading_days[-1],
    )

    # 初始化组合
    portfolio = Portfolio(cash=initial_cash, initial_cash=initial_cash)
    results: list[DayResult] = []
    prev_value = initial_cash
    pending_signals: dict[str, DailySignal] = {}
    pending_signal_meta: dict[str, dict[str, object]] = {}

    for date_str in trading_days:
        dt = pd.Timestamp(date_str)

        # 1. 当前日期只接受真实存在的 unit NAV 作为估值/成交价。
        execution_navs: dict[str, float] = {}
        execution_nav_dates: dict[str, str] = {}
        for code in fund_codes:
            nav_s = execution_nav_series.get(str(code))
            if nav_s is None:
                continue
            current = _nav_on_date(nav_s, dt)
            if current is not None:
                execution_navs[str(code)], execution_nav_dates[str(code)] = current

        for code in list(portfolio.positions.keys()):
            current_nav = execution_navs.get(code)
            if current_nav is not None:
                portfolio.update_nav(code, current_nav)

        # 2. 因子只使用 signal_date 之前可见的 return NAV。
        raw_scores: dict[str, float] = {}
        for code in fund_codes:
            nav_s = return_nav_series.get(str(code))
            if nav_s is None:
                continue
            visible_return_nav = nav_s[nav_s.index < dt]
            score = compute_daily_factor_score(
                visible_return_nav,
                dt,
                factor_weights,
            )
            if score is not None:
                raw_scores[code] = score
        factor_scores = normalize_factor_scores(raw_scores)

        # 3. 为信号提供最后一条已可见的 unit NAV；不得把当前日期 NAV
        # 作为因子/信号输入。
        signal_navs: dict[str, float] = {}
        signal_nav_dates: dict[str, str] = {}
        nav_changes: dict[str, float] = {}
        for code in fund_codes:
            nav_s = execution_nav_series.get(str(code))
            if nav_s is None:
                continue
            signal_nav, signal_nav_date, nav_change_pct = _visible_nav_context(
                nav_s, dt
            )
            if signal_nav is None:
                continue
            signal_navs[str(code)] = signal_nav
            signal_nav_dates[str(code)] = signal_nav_date or ""
            nav_changes[str(code)] = nav_change_pct

        # 4. 执行上一个 signal_date 留下的信号。只有当前日期存在真实
        # unit NAV 时才成交；末日没有下一条 NAV 的 pending 信号会保留。
        executable_codes = [
            str(code)
            for code in fund_codes
            if str(code) in pending_signals and str(code) in execution_navs
        ]
        executable_signals = [
            replace(pending_signals[code], date=date_str) for code in executable_codes
        ]
        executed_meta = {
            code: pending_signal_meta.get(code, {}) for code in executable_codes
        }
        trades = execute_daily(
            portfolio,
            executable_signals,
            config,
            navs=execution_navs,
            initial_cash=portfolio.initial_cash,
        )
        for code in executable_codes:
            pending_signals.pop(code, None)
            pending_signal_meta.pop(code, None)

        # 5. 以信号日前最后 unit NAV 重估一份副本，生成今日信号；今日
        # NAV 只会在下一轮执行阶段使用。
        # Signal generation only reads position fields and updates the copied
        # Position's NAV; avoid deep-copying lots, pending lists, and the fee
        # table on every day.  Result snapshots below remain deep copies.
        signal_portfolio = copy.copy(portfolio)
        signal_portfolio.positions = {
            code: copy.copy(position) for code, position in portfolio.positions.items()
        }
        for code, signal_nav in signal_navs.items():
            if signal_portfolio.get_position(code) is not None:
                signal_portfolio.update_nav(code, signal_nav)

        for code in fund_codes:
            code_str = str(code)
            if code_str in pending_signals:
                continue
            signal_nav = signal_navs.get(code_str)
            if signal_nav is None:
                continue
            signal = generate_signal(
                position=signal_portfolio.get_position(code_str),
                nav=signal_nav,
                nav_change_pct=nav_changes.get(code_str, 0.0),
                factor_score=factor_scores.get(code_str, 0.0),
                date=date_str,
                code=code_str,
                portfolio_value=signal_portfolio.total_value,
                base_buy_amount=config.base_buy_amount,
                max_position_pct=config.max_position_pct,
                dip_buy_multiplier=config.dip_buy_multiplier,
                max_consecutive_down=config.max_consecutive_down,
                max_loss_pct=config.max_loss_pct,
                buy_threshold=config.buy_threshold,
                stop_threshold=config.stop_threshold,
                exit_threshold=config.exit_threshold,
                take_profit_pct=config.take_profit_pct,
                stop_loss_pct=config.stop_loss_pct,
                trailing_stop_pct=config.trailing_stop_pct,
            )
            if signal.action in {"buy", "sell"}:
                pending_signals[code_str] = signal
                pending_signal_meta[code_str] = {
                    "signal_date": date_str,
                    "signal_nav_date": signal_nav_dates.get(code_str, ""),
                    "action": signal.action,
                }

        # 6. 记录结果
        daily_ret = (
            (portfolio.total_value / prev_value - 1.0) if prev_value > 0 else 0.0
        )
        prev_value = portfolio.total_value

        results.append(
            DayResult(
                date=date_str,
                portfolio_value=round(portfolio.total_value, 2),
                cash=round(portfolio.cash, 2),
                positions=_snapshot_positions(portfolio.positions),
                trades=trades,
                daily_return=round(daily_ret, 6),
                factor_scores=factor_scores,
                diagnostics={
                    "signal_date": date_str,
                    "execution_date": date_str,
                    "return_basis_by_code": return_basis_by_code,
                    "execution_basis_by_code": execution_basis_by_code,
                    "return_nav_metadata_by_code": return_nav_metadata_by_code,
                    "execution_nav_metadata_by_code": execution_nav_metadata_by_code,
                    "nav_contract": nav_contract,
                    "signal_nav_date_by_code": signal_nav_dates,
                    "execution_nav_date_by_code": execution_nav_dates,
                    "executed_signal_date_by_code": {
                        code: str(meta.get("signal_date", ""))
                        for code, meta in executed_meta.items()
                    },
                    "pending_signal_date_by_code": {
                        code: str(meta.get("signal_date", ""))
                        for code, meta in pending_signal_meta.items()
                    },
                    "gate_snapshot": dict(_GATE_SNAPSHOT),
                },
            )
        )

    return results


def run_t_trading(
    fund_codes: list[str],
    date_range: tuple[str, str],
    initial_cash: float = 100000.0,
    *,
    base_buy_amount: float = 10.0,
    t_buy_score: float = 35.0,
    t_sell_score: float = 65.0,
    stop_loss_pct: float = -0.12,
    take_profit_pct: float = 0.08,
    sell_pct: float = 0.30,
    max_position_pct: float = 0.30,
    base_position_only: bool = False,
    cost_bps: float = 20.0,
    redeem_cost_bps: float = 50.0,
    short_redemption_days: int = 0,
    short_redemption_cost_bps: float | None = None,
    subscribe_confirm_lag_days: int = 0,
    redeem_settlement_lag_days: int = 0,
    settlement_lag_basis: str = "calendar_days",
    settlement_holidays: object | None = None,
    settlement_roll_rule: str = "following",
    fund_rule_calendar: object | None = None,
    fee_schedule: pd.DataFrame | None = None,
    redeem_suspensions: dict[str, object] | None = None,
    purchase_suspensions: dict[str, object] | None = None,
    buy_suspensions: dict[str, object] | None = None,
    min_redeem_amount: float | None = None,
    min_redeem_shares: float | None = None,
    t_scores: dict[str, dict[str, float]] | None = None,
    factor_t_scores: Mapping[str, Mapping[str, float]] | None = None,
    factor_buy_max: float = 35.0,
    factor_sell_min: float = 65.0,
    factor_model_id: str | None = None,
    return_basis: str = DEFAULT_RETURN_BASIS,
    nav_data: Mapping[str, pd.Series | pd.DataFrame] | None = None,
) -> list[DayResult]:
    """运行做T评分驱动回测。

    使用 generate_t_signal 适配器，评分0-100，低分买高分卖。

    Args:
        fund_codes: 基金代码列表。
        date_range: (start_date, end_date)。
        initial_cash: 初始资金。
        base_buy_amount: 单次买入金额。
        t_buy_score: 买入阈值。
        t_sell_score: 卖出阈值。
        stop_loss_pct: 止损线。
        take_profit_pct: 止盈线。
        sell_pct: 减仓比例。
        max_position_pct: 单只基金最大仓位占比。
        base_position_only: 为 True 时仅在空仓时建立一次底仓，不继续加仓。
        cost_bps: 交易成本基点。
        redeem_cost_bps: 卖出/赎回成本基点。
        short_redemption_days: 短赎惩罚持有天数阈值，0表示禁用。
        short_redemption_cost_bps: 短赎费率基点，None表示禁用。
        subscribe_confirm_lag_days: 申购成交后份额确认滞后天数。
        redeem_settlement_lag_days: 赎回成交后现金结算滞后天数。
        settlement_lag_basis: 滞后日期解析方式，支持 calendar_days 或 business_days。
        settlement_holidays: business_days fixture holidays，set/list/tuple 日期集合。
        settlement_roll_rule: 结算日滚动规则，本阶段仅支持 following。
        fund_rule_calendar: QDII/fund fixture rule 输入，仅用于 research/backtest resolver。
        fee_schedule: 申购/赎回费率表。None时完全沿用旧标量手续费行为。
        redeem_suspensions: {code: {date_str, ...}} 或 {code: {date_str: True}}。
        purchase_suspensions: 暂停申购日，格式同 redeem_suspensions。
        buy_suspensions: purchase_suspensions 的别名，便于研究数据源命名。
        min_redeem_amount: 最低赎回金额，None表示禁用。
        min_redeem_shares: 最低赎回份额，None表示禁用。
        t_scores: {code: {date_str: score}} 外部传入的做T评分。
            若为None，则用NAV动量近似（120日收益率百分位）。
        factor_t_scores: 可选的外部冻结因子T分数，仅用于过滤原始T交易意图。
        factor_buy_max: 因子过滤买入确认上限（严格小于）。
        factor_sell_min: 因子过滤卖出确认下限（严格大于）。
        factor_model_id: 外部冻结因子模型标识，仅写入研究诊断。
        nav_data: 可选的内存 NAV 映射；提供后不从仓库重复加载。

    Returns:
        每日结果列表。
    """
    if not 0.0 < max_position_pct <= 1.0:
        raise ValueError("max_position_pct must satisfy 0 < value <= 1")
    factor_filter_enabled = factor_t_scores is not None
    if factor_filter_enabled:
        # Validate thresholds even when the input NAV later turns out to be
        # empty, so a research run cannot silently use an invalid filter.
        evaluate_factor_t_filter(
            "hold",
            None,
            factor_buy_max=factor_buy_max,
            factor_sell_min=factor_sell_min,
        )

    provided_nav_data = (
        {str(code): frame for code, frame in nav_data.items()}
        if nav_data is not None
        else None
    )
    loaded_nav_data: dict[str, pd.DataFrame] = {}
    return_nav_series: dict[str, pd.Series] = {}
    execution_nav_series: dict[str, pd.Series] = {}
    return_basis_by_code: dict[str, str] = {}
    execution_basis_by_code: dict[str, str] = {}
    return_nav_metadata_by_code: dict[str, dict[str, object]] = {}
    execution_nav_metadata_by_code: dict[str, dict[str, object]] = {}

    for code in fund_codes:
        raw_frame = (
            provided_nav_data.get(str(code))
            if provided_nav_data is not None
            else _load_fund_nav_for_basis(code, return_basis)
        )
        if isinstance(raw_frame, pd.Series):
            df = raw_frame.to_frame(name="nav")
            df.attrs.update(raw_frame.attrs)
            df.attrs.setdefault(
                "return_nav_selection",
                {"selected_column": "nav", "return_basis": return_basis},
            )
        else:
            df = raw_frame
        if df is not None:
            try:
                return_series, execution_series, return_meta, execution_meta = (
                    _resolve_return_and_execution_nav(
                        df,
                        str(code),
                        return_basis=return_basis,
                    )
                )
            except NavBasisError as exc:
                log.warning("跳过 %s: NAV basis 无法解析: %s", code, exc)
                continue
            loaded_nav_data[code] = df
            return_nav_series[str(code)] = return_series
            execution_nav_series[str(code)] = execution_series
            return_basis_by_code[str(code)] = str(return_meta["return_basis"])
            execution_basis_by_code[str(code)] = str(execution_meta["return_basis"])
            return_nav_metadata_by_code[str(code)] = dict(return_meta)
            execution_nav_metadata_by_code[str(code)] = dict(execution_meta)

    if not loaded_nav_data:
        log.error("无有效基金NAV数据")
        return []
    if len(set(return_basis_by_code.values())) > 1:
        log.error(
            "拒绝混合 return NAV basis 聚合: %s",
            sorted(set(return_basis_by_code.values())),
        )
        return []
    try:
        nav_contract = validate_research_nav_aggregation_contract(
            return_nav_series,
            context="core.trading.run_t_trading",
        )
    except NavBasisError as exc:
        log.error("拒绝 NAV 聚合: %s", exc)
        return []

    all_dates: set[str] = set()
    for nav_s in execution_nav_series.values():
        for dt in nav_s.index:
            all_dates.add(dt.strftime("%Y-%m-%d"))

    start_dt = pd.Timestamp(date_range[0])
    end_dt = pd.Timestamp(date_range[1])
    trading_days = sorted(
        d
        for d in all_dates
        if start_dt.strftime("%Y-%m-%d") <= d <= end_dt.strftime("%Y-%m-%d")
    )

    if not trading_days:
        log.error("日期范围内无交易日")
        return []

    config = TradingConfig(
        base_buy_amount=base_buy_amount,
        max_position_pct=max_position_pct,
        take_profit_pct=take_profit_pct,
        stop_loss_pct=stop_loss_pct,
        cost_bps=cost_bps,
        redeem_cost_bps=redeem_cost_bps,
        short_redemption_days=short_redemption_days,
        short_redemption_cost_bps=short_redemption_cost_bps,
        subscribe_confirm_lag_days=subscribe_confirm_lag_days,
        redeem_settlement_lag_days=redeem_settlement_lag_days,
        min_buy_amount=10.0,  # ponytail: 做T场景小额买入
    )

    portfolio = Portfolio(
        cash=initial_cash,
        initial_cash=initial_cash,
        fee_schedule=fee_schedule,
    )
    results: list[DayResult] = []
    prev_value = initial_cash
    pending_signals: dict[str, DailySignal] = {}
    pending_signal_meta: dict[str, dict[str, Any]] = {}
    purchase_restrictions_enabled = bool(purchase_suspensions or buy_suspensions)
    min_redeem_amount_enabled = _positive_constraint(min_redeem_amount)
    min_redeem_shares_enabled = _positive_constraint(min_redeem_shares)
    min_redeem_constraints_enabled = (
        min_redeem_amount_enabled or min_redeem_shares_enabled
    )
    settlement_holidays_count = _settlement_holiday_count(settlement_holidays)
    assumptions: dict[str, Any] = {
        "fund_codes": [str(code) for code in fund_codes],
        "date_range": {"start": str(date_range[0]), "end": str(date_range[1])},
        "initial_cash": initial_cash,
        "base_buy_amount": base_buy_amount,
        "t_buy_score": t_buy_score,
        "t_sell_score": t_sell_score,
        "stop_loss_pct": stop_loss_pct,
        "take_profit_pct": take_profit_pct,
        "sell_pct": sell_pct,
        "max_position_pct": config.max_position_pct,
        "base_position_only": base_position_only,
        "min_buy_amount": config.min_buy_amount,
        "t_scores_provided": t_scores is not None,
        "score_source": "external_t_scores_or_120d_return_percentile",
        "factor_filter_enabled": factor_filter_enabled,
        "factor_buy_max": factor_buy_max,
        "factor_sell_min": factor_sell_min,
        "factor_model_id": factor_model_id,
        "factor_score_source": (
            "external_frozen_factor_t_scores" if factor_filter_enabled else None
        ),
        "execution_model": "next_available_unit_nav",
        "signal_uses_prior_visible_nav": True,
        "next_nav_execution": True,
        "cost_bps": cost_bps,
        "redeem_cost_bps": redeem_cost_bps,
        "short_redemption_enabled": (
            short_redemption_days > 0 and short_redemption_cost_bps is not None
        ),
        "short_redemption_days": short_redemption_days,
        "short_redemption_cost_bps": short_redemption_cost_bps,
        "subscribe_confirm_lag_days": subscribe_confirm_lag_days,
        "redeem_settlement_lag_days": redeem_settlement_lag_days,
        "settlement_lag_basis": settlement_lag_basis,
        "settlement_roll_rule": settlement_roll_rule,
        "settlement_calendar_enabled": settlement_lag_basis == "business_days",
        "settlement_holidays_enabled": settlement_holidays_count > 0,
        "settlement_holidays_count": settlement_holidays_count,
        "fund_rule_calendar_enabled": fund_rule_calendar is not None,
        "qdii_fixture_rule_enabled": fund_rule_calendar is not None,
        "fee_schedule_enabled": fee_schedule is not None,
        "redeem_constraints_enabled": bool(redeem_suspensions),
        "purchase_restrictions_enabled": purchase_restrictions_enabled,
        "min_redeem_constraints_enabled": min_redeem_constraints_enabled,
        "min_redeem_amount": min_redeem_amount,
        "min_redeem_shares": min_redeem_shares,
        "return_basis": return_basis,
    }

    for date_str in trading_days:
        dt = pd.Timestamp(date_str)

        # 信号只看 signal_date 之前已可见的 NAV；不包含 execution_date 当日 NAV。
        signal_navs: dict[str, float] = {}
        signal_nav_dates: dict[str, str] = {}
        nav_changes: dict[str, float] = {}
        for code in fund_codes:
            # Signal price/position valuation stays on real unit NAV.  Return
            # NAV is reserved for the score below.
            nav_s = execution_nav_series.get(code)
            if nav_s is None:
                continue
            signal_nav, signal_nav_date, nav_change_pct = _visible_nav_context(
                nav_s, dt
            )
            if signal_nav is None:
                continue
            signal_navs[code] = signal_nav
            signal_nav_dates[code] = signal_nav_date or ""
            nav_changes[code] = nav_change_pct

        # 执行只使用 execution_date 当天真实存在的 NAV，不用前值补齐成交。
        execution_navs: dict[str, float] = {}
        execution_nav_dates: dict[str, str] = {}
        for code in fund_codes:
            nav_s = execution_nav_series.get(code)
            if nav_s is None:
                continue
            current = _nav_on_date(nav_s, dt)
            if current is None:
                continue
            execution_navs[code], execution_nav_dates[code] = current

        # 更新真实组合到执行日 NAV，并执行上一信号日留下的 pending 信号。
        for code in list(portfolio.positions.keys()):
            nav = execution_navs.get(code)
            if nav is not None:
                portfolio.update_nav(code, nav)
        portfolio.settle_redemptions(date_str)
        portfolio.confirm_subscriptions(date_str, execution_navs)

        executable_codes = [
            code
            for code in fund_codes
            if code in pending_signals and code in execution_navs
        ]
        executable_signals: list[DailySignal] = []
        executed_codes: list[str] = []
        skipped_trades: list[dict[str, Any]] = []
        factor_filter_events: list[dict[str, object]] = []
        factor_rejected_signals: list[dict[str, object]] = []
        factor_filter_reason_counts: dict[str, int] = {}
        factor_filter_signal_count = 0
        factor_filter_pass_count = 0
        factor_filter_reject_count = 0
        factor_rejected_risk_exit_count = 0
        for code in executable_codes:
            sig = replace(pending_signals[code], date=date_str)
            meta = pending_signal_meta.get(code, {})
            if sig.action == "sell" and _is_redeem_suspended(
                redeem_suspensions, code, date_str
            ):
                skipped_trades.append(
                    {
                        "date": date_str,
                        "code": code,
                        "action": sig.action,
                        "reason": "redeem_suspended",
                        "signal_date": str(meta.get("signal_date", "")),
                        "signal_reason": sig.reason,
                    }
                )
                continue
            if sig.action == "buy" and (
                _is_suspended_on(purchase_suspensions, code, date_str)
                or _is_suspended_on(buy_suspensions, code, date_str)
            ):
                skipped_trades.append(
                    {
                        "date": date_str,
                        "code": code,
                        "action": sig.action,
                        "reason": "purchase_suspended",
                        "signal_date": str(meta.get("signal_date", "")),
                        "signal_reason": sig.reason,
                    }
                )
                continue
            if sig.action == "sell" and min_redeem_constraints_enabled:
                pos = portfolio.get_position(code)
                nav = execution_navs.get(code)
                if pos is not None and not pos.is_empty and nav is not None and nav > 0:
                    sell_shares = pos.shares * sig.sell_pct
                    sell_amount = sell_shares * nav
                    if (
                        min_redeem_amount_enabled
                        and min_redeem_amount is not None
                        and sell_amount < min_redeem_amount
                    ):
                        skipped_trades.append(
                            {
                                "date": date_str,
                                "code": code,
                                "action": sig.action,
                                "reason": "below_min_redeem_amount",
                                "signal_date": str(meta.get("signal_date", "")),
                                "signal_reason": sig.reason,
                                "attempted_amount": sell_amount,
                                "attempted_shares": sell_shares,
                                "min_redeem_amount": min_redeem_amount,
                            }
                        )
                        continue
                    if (
                        min_redeem_shares_enabled
                        and min_redeem_shares is not None
                        and sell_shares < min_redeem_shares
                    ):
                        skipped_trades.append(
                            {
                                "date": date_str,
                                "code": code,
                                "action": sig.action,
                                "reason": "below_min_redeem_shares",
                                "signal_date": str(meta.get("signal_date", "")),
                                "signal_reason": sig.reason,
                                "attempted_amount": sell_amount,
                                "attempted_shares": sell_shares,
                                "min_redeem_shares": min_redeem_shares,
                            }
                        )
                        continue
            executable_signals.append(sig)
            executed_codes.append(code)
        executed_meta = {
            code: pending_signal_meta.get(code, {}) for code in executed_codes
        }
        subscribe_confirm_dates = {
            sig.code: resolve_settlement_date(
                fund_code=sig.code,
                side="subscribe",
                trade_date=date_str,
                lag_days=subscribe_confirm_lag_days,
                lag_basis=settlement_lag_basis,
                settlement_holidays=settlement_holidays,
                roll_rule=settlement_roll_rule,
                fund_rule_calendar=fund_rule_calendar,
            )
            for sig in executable_signals
            if sig.action == "buy"
        }
        redeem_settlement_dates = {
            sig.code: resolve_settlement_date(
                fund_code=sig.code,
                side="redeem",
                trade_date=date_str,
                lag_days=redeem_settlement_lag_days,
                lag_basis=settlement_lag_basis,
                settlement_holidays=settlement_holidays,
                roll_rule=settlement_roll_rule,
                fund_rule_calendar=fund_rule_calendar,
            )
            for sig in executable_signals
            if sig.action == "sell"
        }
        trades = execute_daily(
            portfolio,
            executable_signals,
            config,
            navs=execution_navs,
            initial_cash=initial_cash,
            subscribe_confirm_dates=subscribe_confirm_dates,
            redeem_settlement_dates=redeem_settlement_dates,
        )
        for code in executed_codes:
            pending_signals.pop(code, None)
            pending_signal_meta.pop(code, None)

        # This signal snapshot must reflect today's executions and cash/position
        # changes. Its positions are marked at the last visible signal NAV, not
        # at today's execution NAV.
        signal_portfolio = copy.copy(portfolio)
        signal_portfolio.positions = {
            code: copy.copy(position) for code, position in portfolio.positions.items()
        }
        for code, signal_nav in signal_navs.items():
            if signal_portfolio.get_position(code) is not None:
                signal_portfolio.update_nav(code, signal_nav)

        # 评分：外部传入 or 用120日收益率截面百分位
        t_scores_by_code: dict[str, float] = {}
        if t_scores:
            for code in fund_codes:
                if code in t_scores:
                    t_scores_by_code[code] = t_scores[code].get(date_str, 50.0)

        # 没有外部评分的基金，用 signal_date 之前的120日收益率百分位排名。
        unrated = [c for c in fund_codes if c not in t_scores_by_code]
        if unrated:
            raw_rets: dict[str, float] = {}
            for code in unrated:
                nav_s = return_nav_series.get(code)
                if nav_s is None:
                    continue
                position = int(nav_s.index.searchsorted(dt, side="left")) - 1
                if position >= 119:
                    values = nav_s.to_numpy(dtype=float, copy=False)
                    raw_rets[code] = float(
                        values[position] / values[position - 119] - 1
                    )
            # Percentile rank to 0-100
            sorted_codes = sorted(raw_rets, key=lambda c: raw_rets[c])
            n = len(sorted_codes)
            for i, c in enumerate(sorted_codes):
                t_scores_by_code[c] = i / max(n - 1, 1) * 100
            # 不足120天的给中位数
            for code in unrated:
                if code not in t_scores_by_code:
                    t_scores_by_code[code] = 50.0

        # 生成今日信号，挂到下一次该基金有 NAV 的日期执行。
        for code in fund_codes:
            if code in pending_signals:
                continue
            signal_position = signal_portfolio.get_position(code)
            nav = signal_navs.get(code)
            if nav is None and signal_position is not None:
                nav = signal_position.current_nav
            if nav is None and t_scores and code in t_scores:
                nav = 1.0
            if nav is None or nav <= 0:
                continue
            sig = generate_t_signal(
                position=signal_position,
                nav=nav,
                nav_change_pct=nav_changes.get(code, 0.0),
                t_score=t_scores_by_code.get(code, 50.0),
                date=date_str,
                code=code,
                portfolio_value=signal_portfolio.total_value,
                base_buy_amount=base_buy_amount,
                t_buy_score=t_buy_score,
                t_sell_score=t_sell_score,
                stop_loss_pct=stop_loss_pct,
                take_profit_pct=take_profit_pct,
                sell_pct=sell_pct,
                max_position_pct=max_position_pct,
                base_position_only=base_position_only,
            )
            factor_decision = None
            factor_event: dict[str, object] | None = None
            if factor_filter_enabled and sig.action in {"buy", "sell"}:
                raw_factor_scores = (
                    factor_t_scores.get(code)
                    if isinstance(factor_t_scores, Mapping)
                    else None
                )
                raw_factor_score = (
                    raw_factor_scores.get(date_str)
                    if isinstance(raw_factor_scores, Mapping)
                    else None
                )
                factor_decision = evaluate_factor_t_filter(
                    sig.action,
                    raw_factor_score,
                    factor_buy_max=factor_buy_max,
                    factor_sell_min=factor_sell_min,
                )
                factor_filter_signal_count += 1
                for reason in factor_decision.reasons:
                    factor_filter_reason_counts[reason] = (
                        factor_filter_reason_counts.get(reason, 0) + 1
                    )
                factor_event = {
                    "code": code,
                    "signal_date": date_str,
                    "action": sig.action,
                    "t_score": t_scores_by_code.get(code, 50.0),
                    "status": "factor_pass"
                    if factor_decision.passed
                    else "factor_rejected",
                    **factor_decision.as_dict(),
                }
                factor_filter_events.append(factor_event)
                if factor_decision.passed:
                    factor_filter_pass_count += 1
                else:
                    factor_filter_reject_count += 1
                    is_risk_exit = any(
                        marker in sig.reason for marker in ("止损", "止盈", "跟踪止盈")
                    )
                    if is_risk_exit:
                        factor_rejected_risk_exit_count += 1
                        factor_event.update(
                            {
                                "status": "risk_exit_bypass",
                                "risk_exit": True,
                                "signal_reason": sig.reason,
                            }
                        )
                    rejected_event = {
                        **factor_event,
                        "status": "factor_rejected",
                        "risk_exit": is_risk_exit,
                        "signal_reason": sig.reason,
                    }
                    factor_rejected_signals.append(rejected_event)
                    if not is_risk_exit:
                        continue
            if sig.action in {"buy", "sell"}:
                pending_signals[code] = sig
                pending_signal_meta[code] = {
                    "signal_date": date_str,
                    "signal_nav_date": signal_nav_dates.get(code),
                    "t_score": t_scores_by_code.get(code, 50.0),
                    "action": sig.action,
                }
                if factor_decision is not None:
                    factor_meta = {
                        **factor_decision.as_dict(),
                        "status": factor_event.get("status"),
                    }
                    if factor_event.get("risk_exit"):
                        factor_meta["risk_exit"] = True
                        factor_meta["signal_reason"] = sig.reason
                    pending_signal_meta[code]["factor_filter"] = factor_meta
                    pending_signal_meta[code]["factor_model_id"] = factor_model_id

        daily_ret = (
            (portfolio.total_value / prev_value - 1.0) if prev_value > 0 else 0.0
        )
        prev_value = portfolio.total_value
        diagnostics: dict[str, Any] = {
            "signal_date": date_str,
            "execution_date": date_str,
            "return_basis_by_code": return_basis_by_code,
            "execution_basis_by_code": execution_basis_by_code,
            "return_nav_metadata_by_code": return_nav_metadata_by_code,
            "execution_nav_metadata_by_code": execution_nav_metadata_by_code,
            "nav_contract": nav_contract,
            "gate_snapshot": dict(_GATE_SNAPSHOT),
            "signal_nav_date_by_code": signal_nav_dates,
            "execution_nav_date_by_code": execution_nav_dates,
            "executed_signal_date_by_code": {
                code: str(meta.get("signal_date", ""))
                for code, meta in executed_meta.items()
            },
            "executed_signal_nav_date_by_code": {
                code: meta.get("signal_nav_date")
                for code, meta in executed_meta.items()
            },
            "executed_t_score_by_code": {
                code: meta.get("t_score") for code, meta in executed_meta.items()
            },
            "factor_filter_enabled": factor_filter_enabled,
            "factor_filter_events": factor_filter_events,
            "factor_rejected_signals": factor_rejected_signals,
            "factor_filter_reason_counts": factor_filter_reason_counts,
            "factor_filter_signal_count": factor_filter_signal_count,
            "factor_filter_pass_count": factor_filter_pass_count,
            "factor_filter_reject_count": factor_filter_reject_count,
            "factor_rejected_risk_exit_count": factor_rejected_risk_exit_count,
            "executed_factor_filter_by_code": {
                code: meta.get("factor_filter")
                for code, meta in executed_meta.items()
                if "factor_filter" in meta
            },
            "pending_factor_filter_by_code": {
                code: meta.get("factor_filter")
                for code, meta in pending_signal_meta.items()
                if "factor_filter" in meta
            },
            "pending_signal_date_by_code": {
                code: str(meta.get("signal_date", ""))
                for code, meta in pending_signal_meta.items()
            },
            "pending_signal_nav_date_by_code": {
                code: meta.get("signal_nav_date")
                for code, meta in pending_signal_meta.items()
            },
            "skipped_trades": skipped_trades,
            "assumptions": assumptions,
        }

        results.append(
            DayResult(
                date=date_str,
                portfolio_value=round(portfolio.total_value, 2),
                cash=round(portfolio.cash, 2),
                positions=_snapshot_positions(portfolio.positions),
                trades=trades,
                daily_return=round(daily_ret, 6),
                factor_scores=t_scores_by_code,
                diagnostics=diagnostics,
            )
        )

    return results


# ── 报告 ─────────────────────────────────────────────────────────────────────


_BACKTEST_SAFETY_METADATA = {
    "backtest_credibility": "blocked",
    "source_approval_status": "not_approved",
    "gate_unlock": False,
    "production_allowed": False,
    "research_only": True,
}


def print_summary(
    results: list[DayResult],
    config: TradingConfig,
    initial_cash: float = 100000.0,
) -> None:
    """打印交易摘要。"""
    if not results:
        print("无交易结果")
        return

    last = results[-1]
    initial = initial_cash

    total_return = last.portfolio_value / initial - 1.0 if initial > 0 else 0.0

    daily_rets = [r.daily_return for r in results]
    arr = np.array(daily_rets)
    rf_daily = 0.02 / 252  # 无风险利率~2%年化
    sharpe = float((np.mean(arr) - rf_daily) / max(np.std(arr), 1e-10) * np.sqrt(252))
    win_rate = float(np.mean(arr > 0))

    values = [r.portfolio_value for r in results]
    max_dd = calc_max_drawdown(values)

    total_trades = sum(len(r.trades) for r in results)
    buy_trades = sum(1 for r in results for t in r.trades if t.action == "buy")
    sell_trades = sum(1 for r in results for t in r.trades if t.action == "sell")
    total_cost = sum(t.cost for r in results for t in r.trades)

    # 最终持仓
    final_positions = last.positions

    print()
    print("=" * 65)
    print("  做T交易回测摘要")
    print("=" * 65)
    print("  BACKTEST_CREDIBILITY_BLOCKED")
    print("  source_approval_status=not_approved")
    print("  gate_unlock=False")
    print("  production_allowed=False")
    print("  research_only=True")
    print(
        f"  期间:          {results[0].date} ~ {results[-1].date} ({len(results)} 交易日)"
    )
    print(f"  初始资金:      {initial:,.0f}")
    print(f"  最终资产:      {last.portfolio_value:,.0f}")
    print(f"  累计收益:      {total_return:+.2%}")
    print(f"  年化Sharpe:    {sharpe:+.2f}")
    print(f"  最大回撤:      {max_dd:+.2%}")
    print(f"  日度胜率:      {win_rate:.0%}")
    print(f"  交易次数:      {total_trades} (买{buy_trades}/卖{sell_trades})")
    print(f"  交易成本:      {total_cost:,.0f}")
    print(f"  最终持仓:      {len(final_positions)} 只基金")
    print()

    if final_positions:
        print(
            f"  {'基金':<10} {'份额':>10} {'成本':>8} {'现价':>8} {'盈亏':>8} {'仓位':>6}"
        )
        print(f"  {'-' * 54}")
        for code, pos in sorted(
            final_positions.items(), key=lambda x: -x[1].market_value
        ):
            pos_pct = (
                pos.market_value / last.portfolio_value
                if last.portfolio_value > 0
                else 0
            )
            print(
                f"  {code:<10} {pos.shares:>10.0f} {pos.cost_basis:>8.4f} "
                f"{pos.current_nav:>8.4f} {pos.unrealized_pnl_pct:>+7.1%} {pos_pct:>5.0%}"
            )

    print("=" * 65)


def save_csv(results: list[DayResult], out_dir: Path) -> None:
    """保存交易结果到CSV。"""
    out_dir.mkdir(parents=True, exist_ok=True)

    # 每日净值
    rows = []
    for r in results:
        rows.append(
            {
                "date": r.date,
                "portfolio_value": r.portfolio_value,
                "cash": r.cash,
                "daily_return": r.daily_return,
                "n_positions": len(r.positions),
                "n_trades": len(r.trades),
                **_BACKTEST_SAFETY_METADATA,
            }
        )
    pd.DataFrame(rows).to_csv(out_dir / "daily_nav.csv", index=False)

    # 交易记录
    trade_rows = []
    for r in results:
        for t in r.trades:
            trade_rows.append(
                {
                    "date": t.date,
                    "code": t.code,
                    "action": t.action,
                    "amount": t.amount,
                    "shares": t.shares,
                    "nav": t.nav,
                    "cost": t.cost,
                    "reason": t.reason,
                    **_BACKTEST_SAFETY_METADATA,
                }
            )
    pd.DataFrame(trade_rows).to_csv(out_dir / "trades.csv", index=False)

    print(f"  保存: {out_dir}")


# ── CLI ──────────────────────────────────────────────────────────────────────


def main() -> None:
    """CLI 入口。"""
    parser = argparse.ArgumentParser(description="做T交易引擎")
    parser.add_argument("--funds", type=str, default=None, help="基金代码，逗号分隔")
    parser.add_argument(
        "--from-ir", action="store_true", help="从IR优化器获取最优基金和因子权重"
    )
    parser.add_argument("--top", type=int, default=5, help="IR选基数量")
    parser.add_argument("--start", type=str, default="2026-01-01", help="开始日期")
    parser.add_argument("--end", type=str, default="2026-06-30", help="结束日期")
    parser.add_argument("--cash", type=float, default=100000, help="初始资金")
    parser.add_argument(
        "--buy-amount", type=float, default=10000, help="单次基础买入金额"
    )
    parser.add_argument("--max-pos", type=float, default=0.30, help="单只最大仓位占比")
    parser.add_argument("--take-profit", type=float, default=0.20, help="止盈线")
    parser.add_argument("--stop-loss", type=float, default=-0.10, help="止损线")
    parser.add_argument(
        "--sector-sample", type=int, default=50, help="板块平均抽样基金数量"
    )
    parser.add_argument("--detail", action="store_true", help="显示每日明细")
    args = parser.parse_args()

    # 确定基金和因子权重
    if args.from_ir:
        # IR最优因子权重
        factor_weights = {
            "mom_12m": 1.0,
            "mom_6m": 0.8,
            "vol_adj_mom": 0.7,
            "sharpe": 0.5,
            "max_dd": -0.3,
        }
        # TODO: 从 IR 优化器结果加载最优基金
        if args.funds:
            fund_codes = args.funds.split(",")
        else:
            print("需要 --funds 指定基金代码（--from-ir 模式）")
            return
    elif args.funds:
        fund_codes = args.funds.split(",")
        factor_weights = {
            "sharpe": 0.25,
            "calmar": 0.20,
            "ann_ret": 0.15,
            "consistency": 0.15,
            "max_dd": -0.15,
            "volatility": -0.10,
        }
    else:
        print("需要 --funds 或 --from-ir")
        return

    # ponytail: 根据基金类型设置 cost_bps / redeem_cost_bps（ETF 5/5, OTC 20/50）
    config = TradingConfig(
        base_buy_amount=args.buy_amount,
        max_position_pct=args.max_pos,
        take_profit_pct=args.take_profit,
        stop_loss_pct=args.stop_loss,
    )

    print(f"基金: {fund_codes}")
    print(f"期间: {args.start} ~ {args.end}")
    print(f"初始资金: {args.cash:,.0f}")
    print(f"单次买入: {args.buy_amount:,.0f}")

    results = run_trading(
        fund_codes=fund_codes,
        factor_weights=factor_weights,
        date_range=(args.start, args.end),
        config=config,
        initial_cash=args.cash,
    )

    if not results:
        print("无结果")
        return

    print_summary(results, config, args.cash)

    # 基准对比
    try:
        from core.benchmark import run_full_benchmark, print_benchmark_report

        bench = run_full_benchmark(
            dividend_funds=fund_codes,
            sector_sample_size=args.sector_sample,
            date_range=(args.start, args.end),
            trading_results=results,
            initial_cash=args.cash,
        )
        print_benchmark_report(bench)
    except Exception as e:
        log.warning("基准对比失败: %s", e)

    if args.detail:
        print()
        print("逐日明细:")
        print(f"  {'日期':<12} {'资产':>10} {'日收益':>8} {'交易':>4} {'持仓':>4}")
        print(f"  {'-' * 42}")
        for r in results:
            if r.trades or abs(r.daily_return) > 0.001:
                trade_str = ",".join(
                    f"{t.action[0]}{t.code[-4:]}" for t in r.trades[:3]
                )
                print(
                    f"  {r.date:<12} {r.portfolio_value:>10,.0f} "
                    f"{r.daily_return:>+7.2%} {len(r.trades):>4} {len(r.positions):>4}  {trade_str}"
                )

    save_csv(results, Path("results") / "trading")


if __name__ == "__main__":
    main()
