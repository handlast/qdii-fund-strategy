"""Walk-Forward 回测引擎 v2：IR选因子 + 买卖双信号。

核心改动：
  - 用 IR = IC_mean / IC_std 选因子（而非单纯 IC）
  - 正IR因子 → 买入权重，负IR因子 → 卖出权重
  - 信号引擎支持双分数：buy_score + sell_score

保证：test 期间的因子权重完全由 train 期间数据决定，无未来泄露。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from core.config import DATA_DIR
from core.factor_utils import compute_nav_factors, ALL_FACTOR_DIRECTION
from core.metrics import calc_sharpe, calc_newey_west_sharpe, calc_max_drawdown
from core.metrics import NavBasisError, resolve_nav_basis
from core.trading.engine import (
    _nav_on_date,
    _visible_nav_context,
    compute_daily_factor_score,
    load_fund_nav,
    normalize_factor_scores,
)
from core.trading.executor import TradingConfig, execute_daily
from core.trading.position import Portfolio, Position, Trade
from core.trading.signal import DailySignal, calc_buy_amount

log = logging.getLogger(__name__)

# ── 候选因子池 ──────────────────────────────────────────────────────────────

_DEFAULT_FACTORS: list[str] = [
    "vol_adj_mom", "mom_1m", "mom_3m", "mom_6m", "mom_12m",
    "sharpe", "sortino", "calmar", "max_dd", "volatility",
    "hit_rate", "consistency", "ann_ret", "recovery_speed",
    "tail_ratio", "gain_loss_ratio", "skewness",
    "pain_index", "dd_frequency", "ulcer_index",
    "omega_ratio", "hurst", "return_autocorr",
    "positive_month_pct", "downside_vol_ratio",
]

_FACTORS_JSON = DATA_DIR / "factor" / "registered_factors.json"
_GATE_SNAPSHOT = {
    "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
    "gate_unlock": False,
    "production_allowed": False,
}


def get_candidate_factors() -> list[str]:
    """从注册表加载 nav 因子，回退到默认列表。

    ponytail: custom 因子需要独立的 compute 函数，compute_nav_factors 算不出来，
    加进来只会静默 IR=0。只取 source=nav。
    """
    if _FACTORS_JSON.exists():
        try:
            data = json.loads(_FACTORS_JSON.read_text(encoding="utf-8"))
            names = [
                f["name"] for f in data.get("factors", {}).values()
                if f.get("source") == "nav"
            ]
            if names:
                log.info("WF因子池: 动态加载 %d 个 nav 因子", len(names))
                return sorted(names)
        except (json.JSONDecodeError, KeyError) as exc:
            log.warning("WF因子池: JSON解析失败 %s, 回退默认", exc)
    log.info("WF因子池: 使用默认 %d 个因子", len(_DEFAULT_FACTORS))
    return list(_DEFAULT_FACTORS)


# ── 数据结构 ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class FactorIR:
    """单个因子的 IC/IR 统计。"""
    name: str
    ic_mean: float       # 平均 Rank IC
    ic_std: float        # IC 标准差
    ir: float            # IC_mean / IC_std
    direction: int       # 因子方向 (1 or -1)
    effective_ir: float  # ir × direction（正=预测涨，负=预测跌）
    valid: bool = True
    invalid_reason: str = ""


@dataclass(frozen=True)
class DualWeights:
    """买卖双因子权重。"""
    buy_weights: dict[str, float]    # 正IR因子，用于买入评分
    sell_weights: dict[str, float]   # 负IR因子的正权重，用于卖出评分
    buy_factors: list[str]
    sell_factors: list[str]
    factor_irs: list[FactorIR]


@dataclass(frozen=True)
class WFPeriod:
    """单个 walk-forward 周期。"""
    train_start: str
    train_end: str
    test_start: str
    test_end: str
    weights: DualWeights
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class WFResult:
    """walk-forward 完整结果。"""
    periods: list[WFPeriod]
    daily_values: list[tuple[str, float]]  # (date, portfolio_value)
    trades: list[Trade]
    fund_codes: list[str]
    metadata: dict[str, object] = field(default_factory=dict)


# ── IC/IR 计算 ──────────────────────────────────────────────────────────────


def compute_factor_ic_series(
    fund_codes: list[str],
    nav_series: dict[str, pd.Series],
    factor_name: str,
    train_start: str,
    train_end: str,
    return_observations: bool = False,
) -> list[float] | list[dict[str, object]]:
    """计算因子在训练期的逐月 IC 序列。

    Args:
        fund_codes: 基金代码列表。
        nav_series: {code: NAV Series}。
        factor_name: 因子名称。
        train_start: 训练开始日期。
        train_end: 训练结束日期。

    Returns:
        逐月 Rank IC 列表。
    """
    start_dt = pd.Timestamp(train_start)
    end_dt = pd.Timestamp(train_end)

    dates = pd.date_range(start_dt, end_dt, freq="ME")
    if len(dates) < 3:
        dates = pd.date_range(start_dt, end_dt, freq="MS")

    ics: list[float] = []
    observations: list[dict[str, object]] = []

    for dt in dates:
        factor_vals: dict[str, float] = {}
        for code in fund_codes:
            s = nav_series.get(code)
            if s is None:
                continue
            sub = s[s.index <= dt]
            if len(sub) < 120:
                continue
            factors = compute_nav_factors(sub.values, min_nav=120)
            if factors and factor_name in factors:
                try:
                    factor_value = float(factors[factor_name])
                except (TypeError, ValueError):
                    continue
                if np.isfinite(factor_value):
                    factor_vals[code] = factor_value

        observation: dict[str, object] = {
            "evaluation_date": dt.strftime("%Y-%m-%d"),
            "feature_as_of_date": dt.strftime("%Y-%m-%d"),
            "feature_available_date": dt.strftime("%Y-%m-%d"),
            "signal_date": dt.strftime("%Y-%m-%d"),
            "decision_date": dt.strftime("%Y-%m-%d"),
            "execution_date": None,
            "horizon": 1,
            "horizon_unit": "calendar_month",
            "metric_kind": "cross_section",
        }
        if len(factor_vals) < 3:
            observation["ic"] = None
            observation["invalid_reason"] = "insufficient_factor_cross_section"
            observations.append(observation)
            continue

        # In the month-start fallback, always advance to the complete end of
        # the following calendar month instead of collapsing to this month.
        next_month = (dt.to_period("M") + 1).end_time.normalize()
        ret_vals: dict[str, float] = {}
        return_end_dates: dict[str, str] = {}
        return_start_dates: dict[str, str] = {}
        for code in factor_vals:
            s = nav_series.get(code)
            if s is None:
                continue
            starts = s[s.index <= dt]
            ends = s[(s.index > dt) & (s.index <= next_month)]
            if starts.empty or ends.empty:
                continue
            return_end_date = ends.index[-1]
            # 训练标签的真实结束日期必须落在训练窗口内，不能由位置压缩推断。
            if return_end_date > end_dt:
                continue
            nav_start = float(starts.iloc[-1])
            nav_end = float(ends.iloc[-1])
            if np.isfinite(nav_start) and np.isfinite(nav_end) and nav_start > 0 and nav_end > 0:
                ret_vals[code] = nav_end / nav_start - 1.0
                return_start_dates[code] = starts.index[-1].strftime("%Y-%m-%d")
                return_end_dates[code] = return_end_date.strftime("%Y-%m-%d")

        common = set(factor_vals) & set(ret_vals)
        if len(common) < 3:
            observation["ic"] = None
            observation["invalid_reason"] = "insufficient_forward_cross_section"
            observations.append(observation)
            continue

        codes = sorted(common)
        f_arr = np.array([factor_vals[c] for c in codes])
        r_arr = np.array([ret_vals[c] for c in codes])

        if not np.isfinite(f_arr).all() or not np.isfinite(r_arr).all():
            observation["ic"] = None
            observation["invalid_reason"] = "nonfinite_observation"
            observations.append(observation)
            continue
        if np.std(f_arr) < 1e-10:
            observation["ic"] = None
            observation["invalid_reason"] = "constant_factor"
            observations.append(observation)
            continue
        if np.std(r_arr) < 1e-10:
            observation["ic"] = None
            observation["invalid_reason"] = "constant_forward_return"
            observations.append(observation)
            continue

        corr, _ = spearmanr(f_arr, r_arr)
        execution_dates = [
            pd.Timestamp(date)
            for s in nav_series.values()
            for date in s.index
            if pd.Timestamp(date) > dt
        ]
        observation.update(
            {
                "return_start_date_by_code": {code: return_start_dates[code] for code in codes},
                "return_end_date_by_code": {code: return_end_dates[code] for code in codes},
                "return_end_date": max(return_end_dates[code] for code in codes),
                "execution_date": min(execution_dates).strftime("%Y-%m-%d") if execution_dates else None,
            }
        )
        if np.isfinite(corr):
            ics.append(corr)
            observation["ic"] = float(corr)
            observation["invalid_reason"] = None
        else:
            observation["ic"] = None
            observation["invalid_reason"] = "invalid_ic"
        observations.append(observation)

    return observations if return_observations else ics


def compute_factor_ir(
    fund_codes: list[str],
    nav_series: dict[str, pd.Series],
    factor_name: str,
    train_start: str,
    train_end: str,
    min_obs: int = 6,
) -> FactorIR:
    """计算单个因子的 IC/IR。

    Returns:
        FactorIR。数据不足时 IR=0。
    """
    direction = ALL_FACTOR_DIRECTION.get(factor_name, 1)
    ics = compute_factor_ic_series(
        fund_codes, nav_series, factor_name, train_start, train_end,
    )

    if len(ics) < min_obs:
        return FactorIR(
            name=factor_name, ic_mean=0.0, ic_std=0.0,
            ir=0.0, direction=direction, effective_ir=0.0,
            valid=False, invalid_reason="insufficient_valid_ic",
        )

    ic_mean = float(np.mean(ics))
    ic_std = float(np.std(ics, ddof=1))
    if ic_std == 0:
        return FactorIR(
            name=factor_name,
            ic_mean=ic_mean,
            ic_std=0.0,
            ir=0.0,
            direction=direction,
            effective_ir=0.0,
            valid=False,
            invalid_reason="zero_variance_ic",
        )
    ir = ic_mean / ic_std

    return FactorIR(
        name=factor_name,
        ic_mean=ic_mean,
        ic_std=ic_std,
        ir=ir,
        direction=direction,
        effective_ir=ir * direction,
        valid=True,
    )


# ── IR 选因子 ───────────────────────────────────────────────────────────────


def select_dual_weights(
    fund_codes: list[str],
    nav_series: dict[str, pd.Series],
    train_start: str,
    train_end: str,
    top_n: int = 4,
    min_ir: float = 0.1,
) -> DualWeights:
    """用 IR 选出买卖双因子权重。

    正 effective_ir → 买入因子（预测涨）
    负 effective_ir → 卖出因子（预测跌）

    Args:
        fund_codes: 基金代码列表。
        nav_series: {code: NAV Series}。
        train_start: 训练开始日期。
        train_end: 训练结束日期。
        top_n: 每方向取前N个因子。
        min_ir: 最小 |IR| 阈值。

    Returns:
        DualWeights。
    """
    factor_irs: list[FactorIR] = []

    for name in get_candidate_factors():
        fir = compute_factor_ir(
            fund_codes, nav_series, name, train_start, train_end,
        )
        factor_irs.append(fir)

    # 按 effective_ir 排序
    factor_irs.sort(key=lambda x: x.effective_ir, reverse=True)

    # 正IR → 买入因子
    buy_factors = [f for f in factor_irs if f.effective_ir >= min_ir][:top_n]
    # 负IR → 卖出因子（绝对值最大的负IR）
    sell_factors = [f for f in factor_irs if f.effective_ir <= -min_ir]
    sell_factors.sort(key=lambda x: x.effective_ir)
    sell_factors = sell_factors[:top_n]

    # 权重 = IR 的绝对值（归一化）
    buy_weights: dict[str, float] = {}
    if buy_factors:
        total_ir = sum(abs(f.effective_ir) for f in buy_factors)
        for f in buy_factors:
            buy_weights[f.name] = round(f.effective_ir / max(total_ir, 1e-8), 4)

    sell_weights: dict[str, float] = {}
    if sell_factors:
        total_ir = sum(abs(f.effective_ir) for f in sell_factors)
        for f in sell_factors:
            # A negative effective IR identifies a sell factor. Keep its
            # magnitude positive so high raw risk produces a high sell score.
            sell_weights[f.name] = round(abs(f.effective_ir) / max(total_ir, 1e-8), 4)

    return DualWeights(
        buy_weights=buy_weights,
        sell_weights=sell_weights,
        buy_factors=[f.name for f in buy_factors],
        sell_factors=[f.name for f in sell_factors],
        factor_irs=factor_irs,
    )


# ── 双分数信号生成 ──────────────────────────────────────────────────────────


def generate_dual_signal(
    position: Position | None,
    nav: float,
    nav_change_pct: float,
    buy_score: float,
    sell_score: float,
    date: str,
    code: str,
    portfolio_value: float,
    config: TradingConfig,
) -> DailySignal:
    """用买卖双分数生成信号。

    Args:
        position: 当前持仓。
        nav: 当日净值。
        nav_change_pct: 当日涨跌幅。
        buy_score: 买入因子分 (0~1, 越高越该买)。
        sell_score: 卖出因子分 (0~1, 越高越该卖)。
        date: 日期。
        code: 基金代码。
        portfolio_value: 组合总资产。
        config: 交易配置。

    Returns:
        DailySignal。
    """
    is_empty = position is None or position.is_empty

    # 空仓：只看买入分
    if is_empty:
        if buy_score >= config.buy_threshold:
            amount = calc_buy_amount(
                config.base_buy_amount, buy_score, nav_change_pct,
                config.dip_buy_multiplier, 0.0, config.max_position_pct,
                portfolio_value,
            )
            return DailySignal(
                code=code, date=date, action="buy",
                amount=amount, sell_pct=0.0,
                reason=f"空仓建仓 buy={buy_score:.2f}",
                factor_score=buy_score, nav_change_pct=nav_change_pct,
            )
        return DailySignal(
            code=code, date=date, action="hold",
            amount=0.0, sell_pct=0.0,
            reason=f"空仓等待 buy={buy_score:.2f}",
            factor_score=buy_score, nav_change_pct=nav_change_pct,
        )

    pnl_pct = position.unrealized_pnl_pct
    pos_pct = position.market_value / portfolio_value if portfolio_value > 0 else 0

    # ── 卖出检查（优先级从高到低）──

    # 1. 硬止损
    if pnl_pct <= config.stop_loss_pct:
        return DailySignal(
            code=code, date=date, action="sell", amount=0.0, sell_pct=1.0,
            reason=f"止损 {pnl_pct:+.1%}",
            factor_score=buy_score, nav_change_pct=nav_change_pct,
        )

    # 2. 跟踪止盈
    if position.max_nav > 0 and position.cost_basis > 0:
        peak_pnl = position.max_nav / position.cost_basis - 1.0
        if peak_pnl > config.take_profit_pct * 0.5:
            dd_from_peak = (position.current_nav - position.max_nav) / position.max_nav
            if dd_from_peak < -config.trailing_stop_pct * peak_pnl:
                return DailySignal(
                    code=code, date=date, action="sell", amount=0.0, sell_pct=0.8,
                    reason=f"跟踪止盈 峰值回撤={dd_from_peak:+.1%}",
                    factor_score=buy_score, nav_change_pct=nav_change_pct,
                )

    # 3. 因子卖出：sell_score 高 → 卖
    if sell_score >= 0.6:
        return DailySignal(
            code=code, date=date, action="sell", amount=0.0, sell_pct=0.6,
            reason=f"因子卖出 sell={sell_score:.2f}",
            factor_score=buy_score, nav_change_pct=nav_change_pct,
        )
    if sell_score >= 0.4 and buy_score < 0.3:
        return DailySignal(
            code=code, date=date, action="sell", amount=0.0, sell_pct=0.4,
            reason=f"弱买强卖 sell={sell_score:.2f} buy={buy_score:.2f}",
            factor_score=buy_score, nav_change_pct=nav_change_pct,
        )

    # 4. 止盈
    if pnl_pct >= config.take_profit_pct:
        return DailySignal(
            code=code, date=date, action="sell", amount=0.0, sell_pct=0.5,
            reason=f"止盈 {pnl_pct:+.1%}",
            factor_score=buy_score, nav_change_pct=nav_change_pct,
        )

    # ── 停止买入 ──

    if pos_pct >= config.max_position_pct:
        return DailySignal(
            code=code, date=date, action="hold", amount=0.0, sell_pct=0.0,
            reason=f"仓位上限 {pos_pct:.0%}",
            factor_score=buy_score, nav_change_pct=nav_change_pct,
        )

    if position.consecutive_down >= config.max_consecutive_down:
        return DailySignal(
            code=code, date=date, action="stop", amount=0.0, sell_pct=0.0,
            reason=f"连续跌{position.consecutive_down}天",
            factor_score=buy_score, nav_change_pct=nav_change_pct,
        )

    if pnl_pct <= config.max_loss_pct:
        return DailySignal(
            code=code, date=date, action="stop", amount=0.0, sell_pct=0.0,
            reason=f"亏损过大 {pnl_pct:+.1%}",
            factor_score=buy_score, nav_change_pct=nav_change_pct,
        )

    # ── 买入：buy_score 高且 sell_score 不高 ──

    if buy_score >= config.buy_threshold and sell_score < 0.4:
        amount = calc_buy_amount(
            config.base_buy_amount, buy_score, nav_change_pct,
            config.dip_buy_multiplier, pos_pct, config.max_position_pct,
            portfolio_value,
        )
        if amount > 0:
            return DailySignal(
                code=code, date=date, action="buy", amount=amount, sell_pct=0.0,
                reason=f"加仓 buy={buy_score:.2f} sell={sell_score:.2f}",
                factor_score=buy_score, nav_change_pct=nav_change_pct,
            )

    return DailySignal(
        code=code, date=date, action="hold", amount=0.0, sell_pct=0.0,
        reason=f"持有 buy={buy_score:.2f} sell={sell_score:.2f}",
        factor_score=buy_score, nav_change_pct=nav_change_pct,
    )


# ── Walk-Forward 引擎 ────────────────────────────────────────────────────────


def run_walkforward(
    fund_codes: list[str],
    date_range: tuple[str, str],
    config: TradingConfig,
    train_days: int = 150,
    test_days: int = 30,
    initial_cash: float = 100000.0,
    top_n: int = 4,
    min_ir: float = 0.1,
) -> WFResult:
    """运行 walk-forward 回测（IR选因子 + 双信号）。

    Args:
        fund_codes: 基金代码列表。
        date_range: (start_date, end_date)。
        config: 交易配置。
        train_days: 训练窗口天数。
        test_days: 测试窗口天数。
        initial_cash: 初始资金。
        top_n: 每方向取前N个因子。
        min_ir: 最小 |IR| 阈值。

    Returns:
        WFResult。
    """
    start_dt = pd.Timestamp(date_range[0])
    end_dt = pd.Timestamp(date_range[1])

    return_nav_series: dict[str, pd.Series] = {}
    execution_nav_series: dict[str, pd.Series] = {}
    return_basis_by_code: dict[str, str] = {}
    execution_basis_by_code: dict[str, str] = {}
    return_nav_metadata_by_code: dict[str, dict[str, object]] = {}
    execution_nav_metadata_by_code: dict[str, dict[str, object]] = {}
    exclusion_reasons: dict[str, str] = {}
    for code in fund_codes:
        df = load_fund_nav(code)
        if df is not None:
            attrs = df.attrs if isinstance(df.attrs, dict) else {}
            selection_meta = dict(attrs.get("return_nav_selection") or {})
            declared = str(selection_meta.get("return_basis") or "")
            declared = {
                "adjusted_nav": "adjusted_nav_research_candidate",
                "acc_nav": "acc_nav_research_only",
                "unit_nav_unadjusted": "unit_nav_unadjusted_research_only",
                "unit_nav_unadjusted_research_only": "unit_nav_unadjusted_research_only",
            }.get(declared, declared)
            if not declared:
                exclusion_reasons[str(code)] = "missing_nav_resolution_metadata"
                continue
            source_metadata = dict(attrs.get("source_metadata") or {})
            if not source_metadata.get("source_id") or not source_metadata.get("source_version"):
                exclusion_reasons[str(code)] = "missing_nav_source_identity_or_version"
                continue
            source_metadata["return_basis"] = declared
            gate_snapshot = attrs.get("gate_snapshot")
            if not isinstance(gate_snapshot, dict):
                exclusion_reasons[str(code)] = "missing_nav_gate_snapshot"
                continue
            try:
                return_resolution = resolve_nav_basis(
                    df,
                    purpose="factor_research",
                    mode="research_only",
                    source_metadata=source_metadata,
                    gate_snapshot=gate_snapshot,
                    code=str(code),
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
                    code=str(code),
                )
            except (NavBasisError, ValueError, TypeError) as exc:
                exclusion_reasons[str(code)] = str(exc)
                continue
            return_nav_series[str(code)] = return_resolution.series
            execution_nav_series[str(code)] = execution_resolution.series
            return_basis_by_code[str(code)] = str(return_resolution.metadata["return_basis"])
            execution_basis_by_code[str(code)] = str(execution_resolution.metadata["return_basis"])
            return_nav_metadata_by_code[str(code)] = return_resolution.to_metadata()
            execution_nav_metadata_by_code[str(code)] = execution_resolution.to_metadata()

    if not return_nav_series:
        log.error("无有效NAV数据")
        return WFResult([], [], [], fund_codes, {
            "status": "no_usable_nav",
            "return_basis_by_code": return_basis_by_code,
            "execution_basis_by_code": execution_basis_by_code,
            "return_nav_metadata_by_code": return_nav_metadata_by_code,
            "execution_nav_metadata_by_code": execution_nav_metadata_by_code,
            "exclusion_reasons": exclusion_reasons,
            "gate_snapshot": dict(_GATE_SNAPSHOT),
            "research_only": True,
            "production_allowed": False,
        })
    if len(set(return_basis_by_code.values())) > 1:
        exclusion_reasons["aggregate"] = "mixed_return_nav_basis"
        return WFResult([], [], [], fund_codes, {
            "status": "mixed_nav_basis_rejected",
            "return_basis_by_code": return_basis_by_code,
            "execution_basis_by_code": execution_basis_by_code,
            "return_nav_metadata_by_code": return_nav_metadata_by_code,
            "execution_nav_metadata_by_code": execution_nav_metadata_by_code,
            "exclusion_reasons": exclusion_reasons,
            "gate_snapshot": dict(_GATE_SNAPSHOT),
            "research_only": True,
            "production_allowed": False,
        })

    all_dates: set[str] = set()
    for s in execution_nav_series.values():
        for dt in s.index:
            d = dt.strftime("%Y-%m-%d")
            if start_dt.strftime("%Y-%m-%d") <= d <= end_dt.strftime("%Y-%m-%d"):
                all_dates.add(d)
    trading_days = sorted(all_dates)

    if len(trading_days) < train_days + 10:
        log.error("交易日不足: %d < %d + 10", len(trading_days), train_days)
        return WFResult([], [], [], fund_codes, {"status": "insufficient_trading_dates", "return_basis_by_code": return_basis_by_code, "execution_basis_by_code": execution_basis_by_code, "return_nav_metadata_by_code": return_nav_metadata_by_code, "execution_nav_metadata_by_code": execution_nav_metadata_by_code, "exclusion_reasons": exclusion_reasons, "gate_snapshot": dict(_GATE_SNAPSHOT), "research_only": True, "production_allowed": False})

    # 生成周期
    periods: list[WFPeriod] = []
    step = 0
    while True:
        train_start_idx = step * test_days
        train_end_idx = train_start_idx + train_days
        test_start_idx = train_end_idx
        test_end_idx = test_start_idx + test_days

        if train_end_idx >= len(trading_days):
            break
        if test_start_idx >= len(trading_days):
            break

        train_start = trading_days[train_start_idx]
        train_end = trading_days[min(train_end_idx - 1, len(trading_days) - 1)]
        test_start = trading_days[test_start_idx]
        test_end = trading_days[min(test_end_idx - 1, len(trading_days) - 1)]

        weights = select_dual_weights(
            list(return_nav_series), return_nav_series, train_start, train_end, top_n, min_ir,
        )
        period_metadata = {
            "return_basis": next(iter(return_basis_by_code.values()), None),
            "execution_basis": "execution_price_unit_nav",
            "train_end": train_end,
            "test_start": test_start,
            "test_end": test_end,
            "cash_policy": "hold_cash_no_valid_factor" if not weights.buy_weights and not weights.sell_weights else "strategy_signals",
        }
        if not weights.buy_weights and not weights.sell_weights:
            exclusion_reasons[f"period:{train_start}~{train_end}"] = "no_valid_factor"

        periods.append(WFPeriod(
            train_start=train_start, train_end=train_end,
            test_start=test_start, test_end=test_end,
            weights=weights,
            metadata=period_metadata,
        ))

        step += 1

    if not periods:
        log.error("无法生成walk-forward周期")
        return WFResult([], [], [], fund_codes, {"status": "no_walkforward_period", "return_basis_by_code": return_basis_by_code, "execution_basis_by_code": execution_basis_by_code, "return_nav_metadata_by_code": return_nav_metadata_by_code, "execution_nav_metadata_by_code": execution_nav_metadata_by_code, "exclusion_reasons": exclusion_reasons, "gate_snapshot": dict(_GATE_SNAPSHOT), "research_only": True, "production_allowed": False})

    log.info("Walk-forward: %d 个周期, 训练%d天, 测试%d天", len(periods), train_days, test_days)

    # 执行交易
    portfolio = Portfolio(cash=initial_cash, initial_cash=initial_cash)
    all_daily_values: list[tuple[str, float]] = []
    all_trades: list[Trade] = []

    for period in periods:
        test_dates = [d for d in trading_days if period.test_start <= d <= period.test_end]
        has_valid_factor = bool(period.weights.buy_weights or period.weights.sell_weights)

        for date_str in test_dates:
            dt = pd.Timestamp(date_str)

            raw_buy: dict[str, float] = {}
            raw_sell: dict[str, float] = {}
            signals: list[DailySignal] = []
            if has_valid_factor:
                # 1. 因子只使用 execution_date 之前已可见的 return NAV。
                for code in fund_codes:
                    s = return_nav_series.get(code)
                    if s is None:
                        continue
                    visible = s[s.index < dt]
                    if period.weights.buy_weights:
                        buy_score = compute_daily_factor_score(
                            visible, dt, period.weights.buy_weights, min_days=120,
                        )
                        if buy_score is not None:
                            raw_buy[code] = buy_score
                    if period.weights.sell_weights:
                        sell_score = compute_daily_factor_score(
                            visible, dt, period.weights.sell_weights, min_days=120,
                        )
                        if sell_score is not None:
                            raw_sell[code] = sell_score

                buy_scores = normalize_factor_scores(raw_buy)
                sell_scores = normalize_factor_scores(raw_sell)

                # 2. 为信号提供最后一条已可见的 execution/unit NAV，不能使用
                # 当日 NAV；该口径与 core.trading.engine.run_trading() 一致。
                signal_navs: dict[str, float] = {}
                nav_changes: dict[str, float] = {}
                for code in fund_codes:
                    s = execution_nav_series.get(code)
                    if s is None:
                        continue
                    signal_nav, _, nav_change_pct = _visible_nav_context(s, dt)
                    if signal_nav is None:
                        continue
                    signal_navs[code] = signal_nav
                    nav_changes[code] = nav_change_pct

                for code in fund_codes:
                    nav = signal_navs.get(code)
                    if nav is None or nav <= 0:
                        continue
                    sig = generate_dual_signal(
                        position=portfolio.get_position(code),
                        nav=nav,
                        nav_change_pct=nav_changes.get(code, 0.0),
                        buy_score=buy_scores.get(code, 0.0),
                        sell_score=sell_scores.get(code, 0.0),
                        date=date_str,
                        code=code,
                        portfolio_value=portfolio.total_value,
                        config=config,
                    )
                    signals.append(sig)

            # 3. 仅以 execution_date 当天实际公布的 NAV 成交。
            execution_navs: dict[str, float] = {}
            for code in fund_codes:
                s = execution_nav_series.get(code)
                if s is None:
                    continue
                current = _nav_on_date(s, dt)
                if current is not None:
                    execution_navs[code] = current[0]
            for code in list(portfolio.positions.keys()):
                nav = execution_navs.get(code)
                if nav is not None:
                    portfolio.update_nav(code, nav)
            if has_valid_factor:
                trades = execute_daily(
                    portfolio,
                    [sig for sig in signals if sig.code in execution_navs],
                    config,
                    navs=execution_navs,
                    initial_cash=portfolio.initial_cash,
                )
                all_trades.extend(trades)

            # 4. 记录
            all_daily_values.append((date_str, portfolio.total_value))

    return WFResult(
        periods=periods,
        daily_values=all_daily_values,
        trades=all_trades,
        fund_codes=fund_codes,
        metadata={
            "status": "research_only",
            "return_basis_by_code": return_basis_by_code,
            "execution_basis_by_code": execution_basis_by_code,
            "return_nav_metadata_by_code": return_nav_metadata_by_code,
            "execution_nav_metadata_by_code": execution_nav_metadata_by_code,
            "exclusion_reasons": exclusion_reasons,
            "gate_snapshot": dict(_GATE_SNAPSHOT),
            "research_only": True,
            "production_allowed": False,
        },
    )


# ── 报告 ─────────────────────────────────────────────────────────────────────


def print_wf_report(result: WFResult, initial_cash: float = 100000.0) -> None:
    """打印 walk-forward 报告。"""
    if not result.daily_values:
        print("无结果")
        return

    print()
    print("=" * 70)
    print("  Walk-Forward 回测报告 (IR选因子 + 双信号)")
    print("=" * 70)

    # 周期明细
    print()
    print("  ── 因子权重演变 ──")
    for i, p in enumerate(result.periods):
        w = p.weights
        buy_str = ", ".join(f"{f}({v:+.2f})" for f, v in sorted(w.buy_weights.items(), key=lambda x: -x[1]))
        sell_str = ", ".join(
            f"{f}({v:+.2f})"
            for f, v in sorted(w.sell_weights.items(), key=lambda x: -x[1])
        )
        print(f"  周期{i + 1}: {p.train_start}~{p.train_end} → {p.test_start}~{p.test_end}")
        print(f"    买入因子: {buy_str}")
        print(f"    卖出因子: {sell_str}")

    # 因子IR明细（最后一个周期）
    if result.periods:
        last = result.periods[-1]
        print()
        print(f"  ── 因子IR明细 (最后训练期 {last.train_start}~{last.train_end}) ──")
        print(f"  {'因子':<20} {'IC均值':>8} {'IC标准差':>8} {'IR':>8} {'方向':>4} {'有效IR':>8}")
        print(f"  {'-' * 60}")
        for fir in sorted(last.weights.factor_irs, key=lambda x: -abs(x.effective_ir)):
            marker = "★" if fir.name in last.weights.buy_factors else ("▼" if fir.name in last.weights.sell_factors else " ")
            print(
                f"  {marker} {fir.name:<18} {fir.ic_mean:>+7.3f} {fir.ic_std:>7.3f} "
                f"{fir.ir:>+7.3f} {fir.direction:>+4d} {fir.effective_ir:>+7.3f}"
            )

    # 收益统计
    values = [v for _, v in result.daily_values]
    dates = [d for d, _ in result.daily_values]
    daily_rets = [values[0] / initial_cash - 1.0]
    daily_rets.extend(
        values[i] / values[i - 1] - 1.0 for i in range(1, len(values))
    )
    arr = np.array(daily_rets)

    total_return = values[-1] / initial_cash - 1.0
    sharpe = calc_sharpe(arr)
    nw_sharpe = calc_newey_west_sharpe(arr)
    max_dd = calc_max_drawdown(values)

    print()
    print("  ── 样本外绩效 ──")
    print(f"  期间:          {dates[0]} ~ {dates[-1]} ({len(values)} 交易日)")
    print(f"  初始资金:      {initial_cash:,.0f}")
    print(f"  最终资产:      {values[-1]:,.0f}")
    print(f"  累计收益:      {total_return:+.2%}")
    print(f"  Sharpe(简单):  {sharpe:+.2f}")
    print(f"  Sharpe(NW):    {nw_sharpe:+.2f}")
    print(f"  最大回撤:      {max_dd:+.2%}")
    print(f"  交易次数:      {len(result.trades)}")

    print()
    print("=" * 70)
