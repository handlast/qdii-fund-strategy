"""做T信号计算：基于评分和持仓状态生成买卖建议。"""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from strategies.ledger import calc_sell_fee

# ── 做T参数 ──────────────────────────────────────────────────────────────────

T_BUY_SCORE = 35.0       # 低于此分加仓
T_SELL_SCORE = 65.0       # 高于此分减仓
T_TAKE_PROFIT_PCT = 0.08  # 浮盈8%触发止盈
T_STOP_LOSS_PCT = -0.12   # 浮亏12%触发止损（保守）
T_MIN_SELL_AMOUNT = 10.0  # 最小卖出金额
T_MIN_BUY_AMOUNT = 10.0   # 最小买入金额
MIN_PROTECT_SHARES = 0.0  # 最低保底份额（0=可清仓）


def compute_t_signal(
    execution_score: float,
    current_nav: float,
    position: dict[str, float],
    dca_amount: float = 0.0,
) -> dict[str, object]:
    """基于执行评分和持仓状态，计算做T建议。

    Parameters
    ----------
    execution_score : float
        当日执行评分（0-100）。
    current_nav : float
        当日基金净值。
    position : dict
        calc_position() 返回的持仓信息。
    dca_amount : float
        今日DCA已买入金额（做T在此基础上加减）。
    """
    total_shares = position["total_shares"]
    total_cost = position["total_cost"]
    avg_cost = position["avg_cost"]

    current_value = total_shares * current_nav
    unrealized_pnl = current_value - total_cost
    pnl_pct = unrealized_pnl / total_cost if total_cost > 0 else 0.0

    result: dict[str, object] = {
        "execution_score": execution_score,
        "current_nav": current_nav,
        "total_shares": round(total_shares, 4),
        "total_cost": round(total_cost, 2),
        "avg_cost": round(avg_cost, 6),
        "current_value": round(current_value, 2),
        "unrealized_pnl": round(unrealized_pnl, 2),
        "pnl_pct": pnl_pct,
        "t_action": "持有",
        "t_amount": 0.0,
        "t_shares": 0.0,
        "t_fee": 0.0,
        "t_reason": "",
    }

    # 无持仓时只允许买入
    if total_shares <= 0:
        if execution_score < T_BUY_SCORE and current_nav > 0:
            buy_amount = max(T_MIN_BUY_AMOUNT, 10.0)
            shares = buy_amount / current_nav
            result["t_action"] = "T买"
            result["t_amount"] = buy_amount
            result["t_shares"] = shares
            result["t_fee"] = 0.0
            result["t_reason"] = f"首次建仓，评分{execution_score:.1f}<{T_BUY_SCORE}"
        return result

    # ── 止损 ──────────────────────────────────────────────────────────────
    if pnl_pct <= T_STOP_LOSS_PCT and total_shares > MIN_PROTECT_SHARES:
        sell_shares = total_shares - MIN_PROTECT_SHARES
        sell_amount = sell_shares * current_nav
        if sell_amount >= T_MIN_SELL_AMOUNT:
            fee = sell_shares * current_nav * 0.005  # 简化费率
            result["t_action"] = "T止损"
            result["t_amount"] = -sell_amount
            result["t_shares"] = -sell_shares
            result["t_fee"] = fee
            result["t_reason"] = f"浮亏{pnl_pct:.1%}触及止损线{T_STOP_LOSS_PCT:.0%}"
            return result

    # ── 止盈 ──────────────────────────────────────────────────────────────
    if pnl_pct >= T_TAKE_PROFIT_PCT and total_shares > MIN_PROTECT_SHARES:
        profit_shares = unrealized_pnl / current_nav / 2
        sell_shares = min(profit_shares, total_shares - MIN_PROTECT_SHARES)
        if sell_shares * current_nav < T_MIN_SELL_AMOUNT:
            profit_shares = unrealized_pnl / current_nav
            sell_shares = min(profit_shares, total_shares - MIN_PROTECT_SHARES)
        sell_amount = sell_shares * current_nav
        if sell_amount >= T_MIN_SELL_AMOUNT:
            fee = calc_sell_fee(pd.DataFrame([{"date": datetime.now(), "action": "买入", "shares": total_shares, "nav": avg_cost}]),
                                date.today(), sell_shares)
            result["t_action"] = "T止盈"
            result["t_amount"] = -sell_amount
            result["t_shares"] = -sell_shares
            result["t_fee"] = fee
            result["t_reason"] = f"浮盈{pnl_pct:.1%}触及止盈线{T_TAKE_PROFIT_PCT:.0%}"
            return result

    # ── 高分减仓 ──────────────────────────────────────────────────────────
    if execution_score > T_SELL_SCORE and total_shares > MIN_PROTECT_SHARES:
        sell_shares = min(
            (total_shares - MIN_PROTECT_SHARES) * 0.3,
            total_shares - MIN_PROTECT_SHARES,
        )
        sell_amount = sell_shares * current_nav
        if sell_amount >= T_MIN_SELL_AMOUNT:
            fee = calc_sell_fee(pd.DataFrame([{"date": datetime.now(), "action": "买入", "shares": total_shares, "nav": avg_cost}]),
                                date.today(), sell_shares)
            result["t_action"] = "T卖"
            result["t_amount"] = -sell_amount
            result["t_shares"] = -sell_shares
            result["t_fee"] = fee
            result["t_reason"] = f"评分{execution_score:.1f}>{T_SELL_SCORE}，高估减仓30%"
            return result

    # ── 低分加仓 ──────────────────────────────────────────────────────────
    if execution_score < T_BUY_SCORE and current_nav > 0:
        buy_amount = max(T_MIN_BUY_AMOUNT, 10.0)
        shares = buy_amount / current_nav
        result["t_action"] = "T买"
        result["t_amount"] = buy_amount
        result["t_shares"] = shares
        result["t_fee"] = 0.0
        result["t_reason"] = f"评分{execution_score:.1f}<{T_BUY_SCORE}，低位加仓"

    return result
