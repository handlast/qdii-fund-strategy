"""持仓状态管理：单只基金持仓 + 组合管理。

做T场景：已有持仓的基础上，根据信号决定每日加仓/减仓。
"""

from __future__ import annotations

import logging
from datetime import date as Date
from dataclasses import dataclass, field

import pandas as pd

log = logging.getLogger(__name__)

_EPS = 1e-12


def _holding_days(buy_date: str, sell_date: str) -> int:
    try:
        return (
            Date.fromisoformat(str(sell_date)[:10])
            - Date.fromisoformat(str(buy_date)[:10])
        ).days
    except ValueError:
        return 0


def _is_empty_cell(value: object) -> bool:
    return value is None or bool(pd.isna(value))


def _as_float_or_none(value: object) -> float | None:
    if _is_empty_cell(value):
        return None
    return float(value)


def _interval_contains(value: float, min_value: object, max_value: object) -> bool:
    lower = _as_float_or_none(min_value)
    upper = _as_float_or_none(max_value)
    if lower is not None and value < lower:
        return False
    if upper is not None and value >= upper:
        return False
    return True


def _schedule_date_matches(row: pd.Series, execution_date: str) -> bool:
    date = pd.to_datetime(execution_date, errors="coerce")
    effective_from = pd.to_datetime(row.get("effective_from"), errors="coerce")
    effective_to = pd.to_datetime(row.get("effective_to"), errors="coerce")

    if pd.isna(date) or pd.isna(effective_from):
        return False

    date = pd.Timestamp(date).normalize()
    effective_from = pd.Timestamp(effective_from).normalize()
    if date < effective_from:
        return False

    if not pd.isna(effective_to) and date >= pd.Timestamp(effective_to).normalize():
        return False
    return True


def _find_fee_schedule_row(
    fee_schedule: pd.DataFrame | None,
    *,
    code: str,
    side: str,
    execution_date: str,
    amount: float | None = None,
    holding_days: int | None = None,
) -> tuple[float, float] | None:
    if fee_schedule is None or fee_schedule.empty:
        return None

    for _, row in fee_schedule.iterrows():
        if str(row.get("fund_code", "")) != str(code):
            continue
        if str(row.get("side", "")).strip().lower() != side:
            continue
        if not _schedule_date_matches(row, execution_date):
            continue
        if side == "subscribe":
            if amount is None:
                continue
            if not _interval_contains(amount, row.get("amount_min"), row.get("amount_max")):
                continue
        elif side == "redeem":
            if holding_days is None:
                continue
            if not _interval_contains(
                float(holding_days),
                row.get("holding_days_min"),
                row.get("holding_days_max"),
            ):
                continue

        fee_bps = _as_float_or_none(row.get("fee_bps")) or 0.0
        fixed_fee = _as_float_or_none(row.get("fixed_fee")) or 0.0
        return fee_bps, fixed_fee

    return None


# ── 数据结构 ─────────────────────────────────────────────────────────────────


@dataclass
class PositionLot:
    """单笔买入形成的持仓 lot。"""
    buy_date: str
    shares: float
    cost_basis: float
    nav: float


@dataclass
class PendingSubscription:
    """待确认申购。"""
    confirm_date: str
    code: str
    name: str
    amount: float
    net_amount: float
    shares: float
    nav: float
    cost: float


@dataclass
class PendingRedemption:
    """待结算赎回现金。"""
    settlement_date: str
    code: str
    amount: float


@dataclass
class Position:
    """单只基金的持仓状态。"""
    code: str
    name: str
    shares: float = 0.0               # 持有份额
    cost_basis: float = 0.0           # 加权平均成本价
    current_nav: float = 0.0          # 当前净值
    total_invested: float = 0.0       # 累计投入金额
    total_redeemed: float = 0.0       # 累计赎回金额
    buy_count: int = 0                # 累计买入次数
    sell_count: int = 0               # 累计卖出次数
    last_buy_date: str = ""           # 最后买入日期
    last_sell_date: str = ""          # 最后卖出日期
    consecutive_down: int = 0         # 连续下跌天数
    max_nav: float = 0.0              # 持仓期间最高净值（跟踪止盈用）
    first_buy_date: str = ""          # 首次买入日期
    lots: list[PositionLot] = field(default_factory=list)

    @property
    def market_value(self) -> float:
        """当前市值。"""
        return self.shares * self.current_nav

    @property
    def unrealized_pnl(self) -> float:
        """浮动盈亏（金额）。"""
        return self.market_value - self.cost_basis * self.shares

    @property
    def unrealized_pnl_pct(self) -> float:
        """浮动盈亏比例。"""
        if self.cost_basis <= 0 or self.shares <= 0:
            return 0.0
        return self.current_nav / self.cost_basis - 1.0

    @property
    def is_empty(self) -> bool:
        """是否空仓。"""
        return self.shares <= 0

    def refresh_cost_basis_from_lots(self) -> None:
        """用剩余 lots 刷新加权成本价。"""
        self.lots = [lot for lot in self.lots if lot.shares > _EPS]
        lot_shares = sum(lot.shares for lot in self.lots)
        if lot_shares > _EPS:
            self.cost_basis = (
                sum(lot.shares * lot.cost_basis for lot in self.lots) / lot_shares
            )
        elif self.shares <= _EPS:
            self.cost_basis = 0.0


@dataclass
class Trade:
    """单笔交易记录。"""
    date: str
    code: str
    action: str           # "buy" | "sell"
    amount: float         # 交易金额
    shares: float         # 交易份额
    nav: float            # 成交净值
    cost: float           # 交易成本
    reason: str           # 交易原因


@dataclass
class Portfolio:
    """投资组合。"""
    cash: float = 100000.0
    positions: dict[str, Position] = field(default_factory=dict)
    trades: list[Trade] = field(default_factory=list)
    initial_cash: float = 100000.0
    fee_schedule: pd.DataFrame | None = None
    pending_subscriptions: list[PendingSubscription] = field(default_factory=list)
    pending_redemptions: list[PendingRedemption] = field(default_factory=list)

    @property
    def total_market_value(self) -> float:
        """总市值。"""
        return sum(p.market_value for p in self.positions.values())

    @property
    def pending_redemption_value(self) -> float:
        """待结算赎回应收。"""
        return sum(r.amount for r in self.pending_redemptions)

    @property
    def total_value(self) -> float:
        """总资产 = 可用现金 + 市值 + 待结算赎回应收。"""
        return self.cash + self.total_market_value + self.pending_redemption_value

    @property
    def total_return_pct(self) -> float:
        """总收益率。"""
        if self.initial_cash <= 0:
            return 0.0
        return self.total_value / self.initial_cash - 1.0

    def position_pct(self, code: str) -> float:
        """单只基金占总资产比例。"""
        total = self.total_value
        if total <= 0:
            return 0.0
        pos = self.positions.get(code)
        if pos is None:
            return 0.0
        return pos.market_value / total

    def update_nav(self, code: str, nav: float) -> None:
        """更新基金净值和连续下跌天数。

        Args:
            code: 基金代码。
            nav: 最新净值。
        """
        pos = self.positions.get(code)
        if pos is None:
            return

        old_nav = pos.current_nav
        if old_nav > 0 and nav < old_nav:
            pos.consecutive_down += 1
        elif nav > old_nav:
            pos.consecutive_down = 0

        pos.current_nav = nav
        pos.max_nav = max(pos.max_nav, nav)

    def confirm_subscriptions(
        self,
        date: str,
        navs: dict[str, float] | None = None,
    ) -> None:
        """将到期申购份额转为已确认持仓。"""
        if navs is None:
            navs = {}
        remaining: list[PendingSubscription] = []
        for sub in self.pending_subscriptions:
            if sub.confirm_date > date:
                remaining.append(sub)
                continue

            current_nav = navs.get(sub.code, sub.nav)
            pos = self.positions.get(sub.code)
            if pos is None:
                pos = Position(
                    code=sub.code,
                    name=sub.name,
                    current_nav=current_nav,
                    max_nav=current_nav,
                )
                self.positions[sub.code] = pos

            old_total = pos.cost_basis * pos.shares
            pos.shares += sub.shares
            pos.cost_basis = (
                (old_total + sub.net_amount) / pos.shares if pos.shares > 0 else 0.0
            )
            pos.current_nav = current_nav
            pos.max_nav = max(pos.max_nav, current_nav)
            pos.total_invested += sub.amount
            pos.buy_count += 1
            pos.last_buy_date = sub.confirm_date
            if not pos.first_buy_date:
                pos.first_buy_date = sub.confirm_date
            pos.lots.append(PositionLot(
                buy_date=sub.confirm_date,
                shares=sub.shares,
                cost_basis=sub.nav,
                nav=sub.nav,
            ))

        self.pending_subscriptions = remaining

    def settle_redemptions(self, date: str) -> None:
        """将到期赎回现金转入可用现金。"""
        remaining: list[PendingRedemption] = []
        for redemption in self.pending_redemptions:
            if redemption.settlement_date > date:
                remaining.append(redemption)
                continue
            self.cash += redemption.amount
        self.pending_redemptions = remaining

    def buy(
        self,
        code: str,
        name: str,
        amount: float,
        nav: float,
        date: str,
        cost_bps: float = 20.0,
        min_buy_amount: float = 100.0,
        fee_schedule: pd.DataFrame | None = None,
        confirm_date: str | None = None,
    ) -> Trade | None:
        """买入基金。

        Args:
            code: 基金代码。
            name: 基金名称。
            amount: 买入金额。
            nav: 买入净值。
            date: 日期。
            cost_bps: 交易成本（基点）。
            min_buy_amount: 最低买入金额（默认100，做T场景可传10）。
            fee_schedule: 申购费率表。None时使用组合级费率表，再无匹配则回退cost_bps。
            confirm_date: 份额确认日期。None或当日表示立即确认。

        Returns:
            Trade 记录，或 None（现金不足或参数无效）。
        """
        if amount <= 0 or nav <= 0:
            return None
        if amount > self.cash:
            amount = self.cash  # 有多少买多少
        if amount < min_buy_amount:
            return None

        schedule = fee_schedule if fee_schedule is not None else self.fee_schedule
        scheduled_fee = _find_fee_schedule_row(
            schedule,
            code=code,
            side="subscribe",
            execution_date=date,
            amount=amount,
        )
        if scheduled_fee is None:
            cost = amount * cost_bps / 10000
        else:
            fee_bps, fixed_fee = scheduled_fee
            cost = amount * fee_bps / 10000 + fixed_fee
        net_amount = amount - cost
        shares = net_amount / nav

        self.cash -= amount
        if confirm_date is not None and confirm_date > date:
            self.pending_subscriptions.append(PendingSubscription(
                confirm_date=confirm_date,
                code=code,
                name=name,
                amount=amount,
                net_amount=net_amount,
                shares=shares,
                nav=nav,
                cost=cost,
            ))
        else:
            pos = self.positions.get(code)
            if pos is None:
                pos = Position(code=code, name=name, current_nav=nav, max_nav=nav)
                self.positions[code] = pos

            # 更新成本价（加权平均）
            old_total = pos.cost_basis * pos.shares
            pos.shares += shares
            pos.cost_basis = (old_total + net_amount) / pos.shares if pos.shares > 0 else 0
            pos.total_invested += amount
            pos.buy_count += 1
            pos.last_buy_date = date
            if not pos.first_buy_date:
                pos.first_buy_date = date
            pos.lots.append(PositionLot(
                buy_date=date,
                shares=shares,
                cost_basis=nav,
                nav=nav,
            ))

        trade = Trade(
            date=date, code=code, action="buy",
            amount=amount, shares=shares, nav=nav,
            cost=cost, reason="",
        )
        self.trades.append(trade)
        return trade

    def sell(
        self,
        code: str,
        pct: float,
        nav: float,
        date: str,
        cost_bps: float = 20.0,
        reason: str = "",
        short_redemption_days: int = 0,
        short_redemption_cost_bps: float | None = None,
        fee_schedule: pd.DataFrame | None = None,
        settlement_date: str | None = None,
    ) -> Trade | None:
        """卖出基金（按比例）。

        Args:
            code: 基金代码。
            pct: 卖出比例（0~1）。
            nav: 卖出净值。
            date: 日期。
            cost_bps: 交易成本（基点）。
            reason: 卖出原因。
            short_redemption_days: 短赎持有天数阈值，0表示禁用。
            short_redemption_cost_bps: 短赎费率（基点）。
            fee_schedule: 赎回费率表。None时使用组合级费率表，再无匹配则回退旧标量规则。
            settlement_date: 赎回现金结算日期。None或当日表示立即可用。

        Returns:
            Trade 记录，或 None（无持仓或参数无效）。
        """
        pos = self.positions.get(code)
        if pos is None or pos.is_empty:
            return None
        if pct <= 0 or pct > 1:
            return None
        if nav <= 0:
            return None

        sell_shares = pos.shares * pct
        sell_amount = sell_shares * nav

        if not pos.lots and pos.shares > _EPS:
            lot_date = pos.first_buy_date or pos.last_buy_date or date
            pos.lots.append(PositionLot(
                buy_date=lot_date,
                shares=pos.shares,
                cost_basis=pos.cost_basis,
                nav=pos.cost_basis or nav,
            ))

        remaining = sell_shares
        cost = 0.0
        schedule = fee_schedule if fee_schedule is not None else self.fee_schedule
        for lot in pos.lots:
            if remaining <= _EPS:
                break
            lot_shares = min(lot.shares, remaining)
            if lot_shares <= _EPS:
                continue
            holding_days = _holding_days(lot.buy_date, date)
            scheduled_fee = _find_fee_schedule_row(
                schedule,
                code=code,
                side="redeem",
                execution_date=date,
                holding_days=holding_days,
            )
            if scheduled_fee is None:
                lot_cost_bps = cost_bps
                fixed_fee = 0.0
                if (
                    short_redemption_days > 0
                    and short_redemption_cost_bps is not None
                    and holding_days < short_redemption_days
                ):
                    lot_cost_bps = short_redemption_cost_bps
            else:
                lot_cost_bps, fixed_fee = scheduled_fee
            cost += lot_shares * nav * lot_cost_bps / 10000 + fixed_fee
            lot.shares -= lot_shares
            remaining -= lot_shares

        if remaining > _EPS:
            cost += remaining * nav * cost_bps / 10000

        net_amount = sell_amount - cost

        pos.shares = max(0.0, pos.shares - sell_shares)
        pos.total_redeemed += net_amount
        pos.sell_count += 1
        pos.last_sell_date = date

        if settlement_date is not None and settlement_date > date:
            self.pending_redemptions.append(PendingRedemption(
                settlement_date=settlement_date,
                code=code,
                amount=net_amount,
            ))
        else:
            self.cash += net_amount

        if pos.shares <= _EPS:
            pos.shares = 0.0
            pos.lots.clear()
            pos.cost_basis = 0.0
            del self.positions[code]
        else:
            pos.refresh_cost_basis_from_lots()

        trade = Trade(
            date=date, code=code, action="sell",
            amount=net_amount, shares=sell_shares, nav=nav,
            cost=cost, reason=reason,
        )
        self.trades.append(trade)
        return trade

    def get_position(self, code: str) -> Position | None:
        """获取持仓。"""
        return self.positions.get(code)
