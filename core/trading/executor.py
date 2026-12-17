"""交易执行器：配置 + 执行逻辑。

TradingConfig 控制所有参数，execute_daily 执行每日交易。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from core.trading.position import Portfolio, Trade
from core.trading.signal import DailySignal, generate_signal

log = logging.getLogger(__name__)


@dataclass
class TradingConfig:
    """交易配置。

    所有比例参数均为小数形式（如 0.20 = 20%）。
    """
    # 买入
    base_buy_amount: float = 10000.0   # 单次基础买入金额（元）
    max_position_pct: float = 0.30     # 单只最大仓位占比
    dip_buy_multiplier: float = 1.5    # 下跌加仓倍数（跌>1%时）
    max_consecutive_down: int = 5      # 最大连续下跌天数（停止买入）
    max_loss_pct: float = -0.15        # 最大允许亏损（停止买入）

    # 卖出
    take_profit_pct: float = 0.20      # 止盈线
    stop_loss_pct: float = -0.10       # 止损线
    trailing_stop_pct: float = 0.50    # 跟踪止盈回撤比例

    # 因子阈值
    buy_threshold: float = 0.5         # 因子买入阈值
    stop_threshold: float = 0.3        # 停止买入阈值
    exit_threshold: float = 0.2        # 退出阈值

    # 风控
    max_portfolio_drawdown: float = -0.20  # 组合最大回撤（触发后停止买入）
    max_funds: int = 10                # 最大持仓基金数
    # 交易成本参考（基点）:
    #   场外基金申购: 150bp (1.5%, 常有折扣至0.15%)
    #   场外基金赎回: 50bp (0.5%, 持有<7天 150bp惩罚)
    #   ETF买卖: 5bp (0.05%, 券商佣金)
    #   货币基金: 0bp
    cost_bps: float = 20.0             # 申购/买入成本（基点），折扣后的OTC基金默认
    redeem_cost_bps: float = 50.0      # 赎回/卖出成本（基点），OTC基金默认
    short_redemption_days: int = 0     # 短赎惩罚持有天数阈值，0表示关闭
    short_redemption_cost_bps: float | None = None  # 短赎费率（基点）
    min_buy_amount: float = 100.0      # 最低买入金额（做T场景传10）
    subscribe_confirm_lag_days: int = 0  # 申购确认滞后天数，0表示立即确认
    redeem_settlement_lag_days: int = 0  # 赎回现金结算滞后天数，0表示立即可用

    def validate(self) -> list[str]:
        """校验配置，返回错误列表。"""
        errors: list[str] = []
        if self.base_buy_amount <= 0:
            errors.append(f"base_buy_amount 必须 > 0: {self.base_buy_amount}")
        if not 0 < self.max_position_pct <= 1:
            errors.append(f"max_position_pct 必须在 (0, 1]: {self.max_position_pct}")
        if self.dip_buy_multiplier < 1:
            errors.append(f"dip_buy_multiplier 必须 >= 1: {self.dip_buy_multiplier}")
        if self.max_consecutive_down < 1:
            errors.append(f"max_consecutive_down 必须 >= 1: {self.max_consecutive_down}")
        if self.max_loss_pct >= 0:
            errors.append(f"max_loss_pct 必须 < 0: {self.max_loss_pct}")
        if self.take_profit_pct <= 0:
            errors.append(f"take_profit_pct 必须 > 0: {self.take_profit_pct}")
        if self.stop_loss_pct >= 0:
            errors.append(f"stop_loss_pct 必须 < 0: {self.stop_loss_pct}")
        if not 0 < self.trailing_stop_pct <= 1:
            errors.append(f"trailing_stop_pct 必须在 (0, 1]: {self.trailing_stop_pct}")
        if not 0 < self.buy_threshold <= 1:
            errors.append(f"buy_threshold 必须在 (0, 1]: {self.buy_threshold}")
        if not 0 <= self.exit_threshold < self.stop_threshold:
            errors.append("exit_threshold 必须 < stop_threshold")
        if not 0 <= self.stop_threshold < self.buy_threshold:
            errors.append("stop_threshold 必须 < buy_threshold")
        if self.max_funds < 1:
            errors.append(f"max_funds 必须 >= 1: {self.max_funds}")
        if self.cost_bps < 0:
            errors.append(f"cost_bps 必须 >= 0: {self.cost_bps}")
        if self.redeem_cost_bps < 0:
            errors.append(f"redeem_cost_bps 必须 >= 0: {self.redeem_cost_bps}")
        if self.short_redemption_days < 0:
            errors.append(f"short_redemption_days 必须 >= 0: {self.short_redemption_days}")
        if self.subscribe_confirm_lag_days < 0:
            errors.append(
                f"subscribe_confirm_lag_days 必须 >= 0: {self.subscribe_confirm_lag_days}"
            )
        if self.redeem_settlement_lag_days < 0:
            errors.append(
                f"redeem_settlement_lag_days 必须 >= 0: {self.redeem_settlement_lag_days}"
            )
        if (
            self.short_redemption_cost_bps is not None
            and self.short_redemption_cost_bps < 0
        ):
            errors.append(
                f"short_redemption_cost_bps 必须 >= 0: {self.short_redemption_cost_bps}"
            )
        if self.max_portfolio_drawdown >= 0 or self.max_portfolio_drawdown <= -1:
            errors.append(f"max_portfolio_drawdown 必须在 (-1, 0): {self.max_portfolio_drawdown}")
        return errors


def execute_daily(
    portfolio: Portfolio,
    signals: list[DailySignal],
    config: TradingConfig,
    navs: dict[str, float] | None = None,
    initial_cash: float | None = None,
    subscribe_confirm_dates: dict[str, str] | None = None,
    redeem_settlement_dates: dict[str, str] | None = None,
) -> list[Trade]:
    """执行每日交易。

    Args:
        portfolio: 当前组合。
        signals: 当日信号列表（每只基金一个）。
        config: 交易配置。
        navs: {code: 当日净值}。卖出/买入时使用。
        initial_cash: 初始资金（用于组合回撤检查）。None则跳过检查。
        subscribe_confirm_dates: {code: 申购份额确认日期}。
        redeem_settlement_dates: {code: 赎回现金结算日期}。

    Returns:
        当日成交的交易列表。
    """
    if navs is None:
        navs = {}
    if subscribe_confirm_dates is None:
        subscribe_confirm_dates = {}
    if redeem_settlement_dates is None:
        redeem_settlement_dates = {}

    trades: list[Trade] = []

    # 组合回撤检查：以历史最高总资产为基准，避免盈利后回撤被初始本金
    # 掩盖。峰值挂在同一 Portfolio 实例上，以跨交易日持续生效。
    skip_buys = False
    peak_baseline = (
        initial_cash
        if initial_cash is not None and initial_cash > 0
        else portfolio.initial_cash
    )
    peak_value = max(
        float(getattr(portfolio, "_peak_value", peak_baseline)),
        peak_baseline,
        portfolio.total_value,
    )
    setattr(portfolio, "_peak_value", peak_value)
    if initial_cash is not None and initial_cash > 0:
        drawdown = portfolio.total_value / peak_value - 1.0
        if drawdown < config.max_portfolio_drawdown:
            skip_buys = True
            log.warning(
                "组合回撤超限: %.2f%% < %.2f%%, 停止买入",
                drawdown * 100, config.max_portfolio_drawdown * 100,
            )

    # 先处理卖出（释放现金）
    sell_signals = [s for s in signals if s.action == "sell"]
    for sig in sell_signals:
        pos = portfolio.get_position(sig.code)
        if pos is None or pos.is_empty:
            continue
        nav = navs.get(sig.code, pos.current_nav)
        trade = portfolio.sell(
            code=sig.code, pct=sig.sell_pct, nav=nav,
            date=sig.date, cost_bps=config.redeem_cost_bps, reason=sig.reason,
            short_redemption_days=config.short_redemption_days,
            short_redemption_cost_bps=config.short_redemption_cost_bps,
            settlement_date=redeem_settlement_dates.get(sig.code),
        )
        if trade:
            trades.append(trade)

    # 再处理买入（受现金约束）
    buy_signals = sorted(
        [s for s in signals if s.action == "buy"] if not skip_buys else [],
        key=lambda s: s.factor_score,
        reverse=True,  # 因子分高的优先买
    )
    for sig in buy_signals:
        # 检查持仓数量上限
        if len(portfolio.positions) >= config.max_funds:
            if sig.code not in portfolio.positions:
                continue

        nav = navs.get(sig.code, 0.0)
        if nav <= 0:
            continue

        trade = portfolio.buy(
            code=sig.code, name=sig.code,
            amount=sig.amount, nav=nav,
            date=sig.date, cost_bps=config.cost_bps,
            min_buy_amount=config.min_buy_amount,
            confirm_date=subscribe_confirm_dates.get(sig.code),
        )
        if trade:
            trades.append(trade)

    return trades


def run_daily_signals(
    portfolio: Portfolio,
    fund_codes: list[str],
    navs: dict[str, float],
    nav_changes: dict[str, float],
    factor_scores: dict[str, float],
    date: str,
    config: TradingConfig,
    initial_cash: float | None = None,
    allow_same_day_naive_execution: bool = False,
) -> list[Trade]:
    """生成信号 + 执行交易（一日）。

    Args:
        portfolio: 当前组合。
        fund_codes: 要处理的基金代码。
        navs: {code: 当日净值}。
        nav_changes: {code: 当日涨跌幅}。
        factor_scores: {code: 因子评分}。
        date: 日期。
        config: 交易配置。
        initial_cash: 初始资金（用于组合回撤检查）。None则跳过。
        allow_same_day_naive_execution: 仅用于复现旧研究结果。默认拒绝用
            当日未知收盘净值生成并成交；新回测应使用带 T/T+1 语义的引擎。

    Returns:
        当日成交列表。
    """
    if not allow_same_day_naive_execution:
        raise ValueError(
            "run_daily_signals uses same-day NAV for signal and execution; "
            "use the T/T+1 engine, or explicitly pass "
            "allow_same_day_naive_execution=True for legacy research replay"
        )
    signals: list[DailySignal] = []

    for code in fund_codes:
        nav = navs.get(code, 0.0)
        if nav <= 0:
            continue

        nav_chg = nav_changes.get(code, 0.0)
        fs = factor_scores.get(code, 0.0)
        pos = portfolio.get_position(code)

        sig = generate_signal(
            position=pos,
            nav=nav,
            nav_change_pct=nav_chg,
            factor_score=fs,
            date=date,
            code=code,
            portfolio_value=portfolio.total_value,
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
        signals.append(sig)

    return execute_daily(portfolio, signals, config, navs=navs, initial_cash=initial_cash)
