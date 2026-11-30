"""每日信号生成：根据因子评分和持仓状态决定买/卖/持有/停止。

信号逻辑：
- 买入：因子分 > buy_threshold，金额随因子强度和跌幅放大
- 卖出：止盈/止损/跟踪止盈/因子退出
- 停止：仓位过大/连续下跌/因子恶化/亏损过大
- 持有：不满足以上任何条件
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass

from core.trading.position import Position

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class DailySignal:
    """单日交易信号。"""

    code: str
    date: str
    action: str  # "buy" | "sell" | "hold" | "stop"
    amount: float  # 买入金额（action=buy 时 > 0）
    sell_pct: float  # 卖出比例（action=sell 时 > 0，0~1）
    reason: str  # 信号原因
    factor_score: float  # 当日因子评分
    nav_change_pct: float  # 当日涨跌幅


@dataclass(frozen=True)
class FactorFilterDecision:
    """因子 T 分数对一个交易意图的独立过滤结果。"""

    passed: bool
    reason: str
    reasons: tuple[str, ...]
    factor_t_score: float | None
    detail: str | None = None

    def as_dict(self) -> dict[str, object]:
        """Return a JSON-friendly diagnostic payload."""
        return {
            "passed": self.passed,
            "reason": self.reason,
            "reasons": list(self.reasons),
            "factor_t_score": self.factor_t_score,
            "detail": self.detail,
        }


def evaluate_factor_t_filter(
    action: str,
    factor_t_score: object,
    *,
    factor_buy_max: float = 35.0,
    factor_sell_min: float = 65.0,
) -> FactorFilterDecision:
    """Filter a T trade intent with an externally frozen 0-100 T score.

    The original ``t_score`` remains the source of the trade intent.  This
    function only confirms or rejects that intent and is intentionally not
    called by the legacy signal path.
    """
    try:
        buy_max = float(factor_buy_max)
        sell_min = float(factor_sell_min)
    except (TypeError, ValueError) as exc:
        raise ValueError("factor thresholds must be numeric") from exc
    if (
        not math.isfinite(buy_max)
        or not math.isfinite(sell_min)
        or not 0.0 <= buy_max < sell_min <= 100.0
    ):
        raise ValueError("factor thresholds must satisfy 0 <= buy < sell <= 100")

    normalized_action = str(action).strip().lower()
    is_sell_action = normalized_action in {
        "sell",
        "stop",
        "stop_loss",
        "take_profit",
        "trailing_stop",
    }
    if normalized_action != "buy" and not is_sell_action:
        return FactorFilterDecision(
            passed=True,
            reason="factor_not_required",
            reasons=("factor_not_required",),
            factor_t_score=None,
        )

    if factor_t_score is None:
        return FactorFilterDecision(
            passed=False,
            reason="factor_missing",
            reasons=("factor_missing",),
            factor_t_score=None,
            detail="missing",
        )
    try:
        score = float(factor_t_score)
    except (TypeError, ValueError):
        return FactorFilterDecision(
            passed=False,
            reason="factor_missing",
            reasons=("factor_missing", "factor_invalid"),
            factor_t_score=None,
            detail="invalid",
        )
    if not math.isfinite(score):
        return FactorFilterDecision(
            passed=False,
            reason="factor_missing",
            reasons=("factor_missing", "factor_invalid"),
            factor_t_score=None,
            detail="non_finite",
        )
    if not 0.0 <= score <= 100.0:
        return FactorFilterDecision(
            passed=False,
            reason="factor_missing",
            reasons=("factor_missing", "factor_invalid", "factor_out_of_range"),
            factor_t_score=None,
            detail="out_of_range",
        )

    if normalized_action == "buy":
        passed = score < buy_max
        reason = "factor_pass" if passed else "factor_buy_not_confirmed"
    else:
        passed = score > sell_min
        reason = "factor_pass" if passed else "factor_sell_not_confirmed"
    return FactorFilterDecision(
        passed=passed,
        reason=reason,
        reasons=(reason,),
        factor_t_score=score,
    )


def laya_action_to_t_score(
    action: str,
    uncertainty: float,
    *,
    max_uncertainty: float = 0.55,
) -> float:
    """Convert one Laya trading action to the T system's 0-100 polarity.

    Laya emits ``buy``/``sell``/``hold``.  The T engine uses low scores for
    buys and high scores for sells.  High model uncertainty fails closed to a
    neutral score before the action is consumed by the executor.
    """
    normalized_action = str(action).strip().lower()
    if normalized_action not in {"buy", "sell", "hold"}:
        raise ValueError(f"unsupported Laya T action: {action!r}")
    try:
        uncertainty_value = float(uncertainty)
        uncertainty_limit = float(max_uncertainty)
    except (TypeError, ValueError) as exc:
        raise ValueError("Laya uncertainty values must be numeric") from exc
    if (
        not math.isfinite(uncertainty_value)
        or not math.isfinite(uncertainty_limit)
        or not 0.0 <= uncertainty_value <= 1.0
        or not 0.0 <= uncertainty_limit <= 1.0
    ):
        raise ValueError("Laya uncertainty values must be finite values in [0, 1]")
    if uncertainty_value > uncertainty_limit:
        return 50.0
    return {"buy": 0.0, "sell": 100.0, "hold": 50.0}[normalized_action]


# ── 信号生成 ─────────────────────────────────────────────────────────────────


def generate_signal(
    position: Position | None,
    nav: float,
    nav_change_pct: float,
    factor_score: float,
    date: str,
    code: str,
    portfolio_value: float,
    *,
    base_buy_amount: float = 10000.0,
    max_position_pct: float = 0.30,
    dip_buy_multiplier: float = 1.5,
    max_consecutive_down: int = 5,
    max_loss_pct: float = -0.15,
    buy_threshold: float = 0.5,
    stop_threshold: float = 0.3,
    exit_threshold: float = 0.2,
    take_profit_pct: float = 0.20,
    stop_loss_pct: float = -0.10,
    trailing_stop_pct: float = 0.50,
) -> DailySignal:
    """生成单日交易信号。

    Args:
        position: 当前持仓（None 表示空仓）。
        nav: 当日净值。
        nav_change_pct: 当日涨跌幅（如 +0.02 = 涨2%）。
        factor_score: 因子评分（0~1，越高越好）。
        date: 日期。
        code: 基金代码。
        portfolio_value: 组合总资产。
        base_buy_amount: 单次基础买入金额。
        max_position_pct: 单只最大仓位占比。
        dip_buy_multiplier: 下跌加仓倍数。
        max_consecutive_down: 最大连续下跌天数。
        max_loss_pct: 最大允许亏损比例。
        buy_threshold: 因子买入阈值。
        stop_threshold: 停止买入阈值。
        exit_threshold: 退出阈值。
        take_profit_pct: 止盈线。
        stop_loss_pct: 止损线。
        trailing_stop_pct: 跟踪止盈回撤比例。

    Returns:
        DailySignal。
    """
    is_empty = position is None or position.is_empty

    # ── 空仓：买入 or 等待 ──
    if is_empty:
        if factor_score >= buy_threshold:
            amount = calc_buy_amount(
                base_buy_amount,
                factor_score,
                nav_change_pct,
                dip_buy_multiplier,
                0.0,
                max_position_pct,
                portfolio_value,
            )
            return DailySignal(
                code=code,
                date=date,
                action="buy",
                amount=amount,
                sell_pct=0.0,
                reason=f"空仓建仓 因子={factor_score:.2f}",
                factor_score=factor_score,
                nav_change_pct=nav_change_pct,
            )
        return DailySignal(
            code=code,
            date=date,
            action="hold",
            amount=0.0,
            sell_pct=0.0,
            reason=f"空仓等待 因子={factor_score:.2f}<{buy_threshold}",
            factor_score=factor_score,
            nav_change_pct=nav_change_pct,
        )

    # ── 有持仓 ──
    pnl_pct = position.unrealized_pnl_pct
    pos_pct = position.market_value / portfolio_value if portfolio_value > 0 else 0

    # ── 卖出检查（优先级从高到低）──

    # 1. 止损
    if pnl_pct <= stop_loss_pct:
        return DailySignal(
            code=code,
            date=date,
            action="sell",
            amount=0.0,
            sell_pct=1.0,
            reason=f"止损 亏损={pnl_pct:+.1%}<={stop_loss_pct:+.0%}",
            factor_score=factor_score,
            nav_change_pct=nav_change_pct,
        )

    # 2. 跟踪止盈：最高净值回撤过大
    if position.max_nav > 0 and position.cost_basis > 0:
        peak_pnl = position.max_nav / position.cost_basis - 1.0
        if peak_pnl > 0:  # 有任何盈利即启用跟踪止盈保护
            drawdown_from_peak = (
                position.current_nav - position.max_nav
            ) / position.max_nav
            if drawdown_from_peak < -trailing_stop_pct * peak_pnl:
                sell_pct = min(
                    0.5
                    + abs(drawdown_from_peak) / (trailing_stop_pct * peak_pnl) * 0.3,
                    1.0,
                )
                return DailySignal(
                    code=code,
                    date=date,
                    action="sell",
                    amount=0.0,
                    sell_pct=sell_pct,
                    reason=f"跟踪止盈 峰值回撤={drawdown_from_peak:+.1%}",
                    factor_score=factor_score,
                    nav_change_pct=nav_change_pct,
                )

    # 3. 止盈：收益越大卖出越多，最低30%最高80%
    if pnl_pct >= take_profit_pct:
        sell_pct = min(0.3 + pnl_pct / take_profit_pct * 0.3, 0.8)
        return DailySignal(
            code=code,
            date=date,
            action="sell",
            amount=0.0,
            sell_pct=sell_pct,
            reason=f"止盈 收益={pnl_pct:+.1%}>={take_profit_pct:+.0%}",
            factor_score=factor_score,
            nav_change_pct=nav_change_pct,
        )

    # 4. 因子退出
    if factor_score < exit_threshold:
        return DailySignal(
            code=code,
            date=date,
            action="sell",
            amount=0.0,
            sell_pct=0.5,
            reason=f"因子退出 因子={factor_score:.2f}<{exit_threshold}",
            factor_score=factor_score,
            nav_change_pct=nav_change_pct,
        )

    # ── 停止买入检查 ──

    # 5. 仓位过大
    if pos_pct >= max_position_pct:
        return DailySignal(
            code=code,
            date=date,
            action="hold",
            amount=0.0,
            sell_pct=0.0,
            reason=f"仓位上限 {pos_pct:.0%}>={max_position_pct:.0%}",
            factor_score=factor_score,
            nav_change_pct=nav_change_pct,
        )

    # 6. 连续下跌过多
    if position.consecutive_down >= max_consecutive_down:
        return DailySignal(
            code=code,
            date=date,
            action="stop",
            amount=0.0,
            sell_pct=0.0,
            reason=f"连续下跌{position.consecutive_down}天>={max_consecutive_down}",
            factor_score=factor_score,
            nav_change_pct=nav_change_pct,
        )

    # 7. 因子恶化
    if factor_score < stop_threshold:
        return DailySignal(
            code=code,
            date=date,
            action="stop",
            amount=0.0,
            sell_pct=0.0,
            reason=f"因子恶化 因子={factor_score:.2f}<{stop_threshold}",
            factor_score=factor_score,
            nav_change_pct=nav_change_pct,
        )

    # 8. 亏损过大
    if pnl_pct <= max_loss_pct:
        return DailySignal(
            code=code,
            date=date,
            action="stop",
            amount=0.0,
            sell_pct=0.0,
            reason=f"亏损过大 {pnl_pct:+.1%}<={max_loss_pct:+.0%}",
            factor_score=factor_score,
            nav_change_pct=nav_change_pct,
        )

    # ── 买入 ──
    if factor_score >= buy_threshold:
        amount = calc_buy_amount(
            base_buy_amount,
            factor_score,
            nav_change_pct,
            dip_buy_multiplier,
            pos_pct,
            max_position_pct,
            portfolio_value,
        )
        if amount > 0:
            return DailySignal(
                code=code,
                date=date,
                action="buy",
                amount=amount,
                sell_pct=0.0,
                reason=f"加仓 因子={factor_score:.2f} 跌幅={nav_change_pct:+.1%}",
                factor_score=factor_score,
                nav_change_pct=nav_change_pct,
            )

    # ── 默认：持有 ──
    return DailySignal(
        code=code,
        date=date,
        action="hold",
        amount=0.0,
        sell_pct=0.0,
        reason=f"持有 因子={factor_score:.2f}",
        factor_score=factor_score,
        nav_change_pct=nav_change_pct,
    )


# ── 工具函数 ─────────────────────────────────────────────────────────────────


def calc_buy_amount(
    base: float,
    factor_score: float,
    nav_change_pct: float,
    dip_multiplier: float,
    current_pos_pct: float,
    max_pos_pct: float,
    portfolio_value: float,
) -> float:
    """计算买入金额。

    Args:
        base: 基础买入金额（必须 > 0）。
        factor_score: 因子评分（0~1）。
        nav_change_pct: 当日涨跌幅。
        dip_multiplier: 下跌加仓倍数。
        current_pos_pct: 当前仓位占比。
        max_pos_pct: 最大仓位占比。
        portfolio_value: 组合总资产（必须 > 0）。

    Returns:
        买入金额（≥0）。
    """
    if base <= 0 or portfolio_value <= 0:
        return 0.0
    # 因子强度系数：因子分越高买越多，范围[0.5, 1.0]，最差与最优比2:1
    factor_strength = 0.5 + 0.5 * factor_score

    # 下跌加仓系数：跌幅越大加仓越多，从dip_multiplier线性放大到1.5x，封顶
    dip_factor = 1.0
    if nav_change_pct < -0.01:
        dip_factor = dip_multiplier * (1.0 + min(abs(nav_change_pct) / 0.02, 1.0) * 0.5)

    amount = base * factor_strength * dip_factor

    # 不超过仓位上限
    remaining_capacity = (max_pos_pct - current_pos_pct) * portfolio_value
    amount = min(amount, remaining_capacity)

    return max(amount, 0.0)


# ── 做T策略适配器 ────────────────────────────────────────────────────────────


def generate_t_signal(
    position: Position | None,
    nav: float,
    nav_change_pct: float,
    t_score: float,
    date: str,
    code: str,
    portfolio_value: float,
    *,
    base_buy_amount: float = 10.0,
    t_buy_score: float = 35.0,
    t_sell_score: float = 65.0,
    stop_loss_pct: float = -0.12,
    take_profit_pct: float = 0.08,
    sell_pct: float = 0.30,
    min_sell_amount: float = 10.0,
    max_position_pct: float = 0.30,
    base_position_only: bool = False,
) -> DailySignal:
    """做T策略信号适配器。

    将做T专用0-100评分驱动策略适配为系统B的DailySignal格式。

    Args:
        position: 当前持仓（None 表示空仓）。
        nav: 当日净值。
        nav_change_pct: 当日涨跌幅。
        t_score: 做T评分（0~100，越低越该买，越高越该卖）。
        date: 日期。
        code: 基金代码。
        portfolio_value: 组合总资产。
        base_buy_amount: 单次买入金额。
        t_buy_score: 买入阈值（评分低于此值买入）。
        t_sell_score: 卖出阈值（评分高于此值卖出）。
        stop_loss_pct: 止损线。
        take_profit_pct: 止盈线。
        sell_pct: 高分减仓比例。
        min_sell_amount: 最小卖出金额。
        max_position_pct: 最大仓位占比。
        base_position_only: 为 True 时仅在空仓时建立一次底仓，已有持仓不再加仓。

    Returns:
        DailySignal。
    """
    # ponytail: t_score/100 → factor_score 映射，保持接口统一
    # 注意：做T逻辑里评分越低越该买，而factor_score越高越该买
    # 所以这里取反：factor_score = 1 - t_score/100
    factor_score = max(0.0, min(1.0, 1.0 - t_score / 100.0))

    is_empty = position is None or position.is_empty

    # ── 空仓：评分<35 → 买入 ──
    if is_empty:
        if t_score < t_buy_score:
            return DailySignal(
                code=code,
                date=date,
                action="buy",
                amount=base_buy_amount,
                sell_pct=0.0,
                reason=f"T建仓 评分={t_score:.1f}<{t_buy_score:.0f}",
                factor_score=factor_score,
                nav_change_pct=nav_change_pct,
            )
        return DailySignal(
            code=code,
            date=date,
            action="hold",
            amount=0.0,
            sell_pct=0.0,
            reason=f"T空仓等待 评分={t_score:.1f}>={t_buy_score:.0f}",
            factor_score=factor_score,
            nav_change_pct=nav_change_pct,
        )

    # ── 有持仓 ──
    pnl_pct = position.unrealized_pnl_pct

    # 1. 止损：浮亏<=-12%
    if pnl_pct <= stop_loss_pct:
        return DailySignal(
            code=code,
            date=date,
            action="sell",
            amount=0.0,
            sell_pct=1.0,
            reason=f"T止损 浮亏={pnl_pct:+.1%}<={stop_loss_pct:+.0%}",
            factor_score=factor_score,
            nav_change_pct=nav_change_pct,
        )

    # 2. 止盈：浮盈>=8%
    if pnl_pct >= take_profit_pct:
        return DailySignal(
            code=code,
            date=date,
            action="sell",
            amount=0.0,
            sell_pct=0.5,
            reason=f"T止盈 浮盈={pnl_pct:+.1%}>={take_profit_pct:+.0%}",
            factor_score=factor_score,
            nav_change_pct=nav_change_pct,
        )

    # 3. 高分减仓：评分>65 → 卖30%
    if t_score > t_sell_score:
        pos_pct = position.market_value / portfolio_value if portfolio_value > 0 else 0
        if position.market_value * sell_pct >= min_sell_amount:
            return DailySignal(
                code=code,
                date=date,
                action="sell",
                amount=0.0,
                sell_pct=sell_pct,
                reason=f"T卖 评分={t_score:.1f}>{t_sell_score:.0f} 减仓{sell_pct:.0%}",
                factor_score=factor_score,
                nav_change_pct=nav_change_pct,
            )

    # 4. 低分加仓：评分<35 → 买10元
    if t_score < t_buy_score:
        if base_position_only:
            return DailySignal(
                code=code,
                date=date,
                action="hold",
                amount=0.0,
                sell_pct=0.0,
                reason=f"T已有底仓 评分={t_score:.1f} 不再加仓",
                factor_score=factor_score,
                nav_change_pct=nav_change_pct,
            )
        pos_pct = position.market_value / portfolio_value if portfolio_value > 0 else 0
        if pos_pct < max_position_pct:
            return DailySignal(
                code=code,
                date=date,
                action="buy",
                amount=base_buy_amount,
                sell_pct=0.0,
                reason=f"T买 评分={t_score:.1f}<{t_buy_score:.0f} 加仓{base_buy_amount:.0f}元",
                factor_score=factor_score,
                nav_change_pct=nav_change_pct,
            )

    # 5. 默认持有
    return DailySignal(
        code=code,
        date=date,
        action="hold",
        amount=0.0,
        sell_pct=0.0,
        reason=f"T持有 评分={t_score:.1f}",
        factor_score=factor_score,
        nav_change_pct=nav_change_pct,
    )
