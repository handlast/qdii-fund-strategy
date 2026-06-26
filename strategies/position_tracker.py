"""持仓管理与做T策略：低买高卖、手续费跟踪、止盈止损、本地账本。"""

from __future__ import annotations

import argparse
import math
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR, FUND_CODE_TO_NAME, RESULTS_DIR
from core.db import (
    init_db, insert_trade as db_insert_trade, load_trades, export_ledger_to_csv,
    record_daily_snapshot, load_daily_snapshots, get_latest_snapshot,
    record_daily_factors, load_daily_factors,
)
from core.utils import write_csv

POSITIONS_DIR = DATA_DIR / "positions"
POSITIONS_DIR.mkdir(parents=True, exist_ok=True)

# ── 做T参数 ──────────────────────────────────────────────────────────────────

T_BUY_SCORE = 35.0       # 低于此分加仓
T_SELL_SCORE = 65.0       # 高于此分减仓
T_TAKE_PROFIT_PCT = 0.08  # 浮盈8%触发止盈
T_STOP_LOSS_PCT = -0.12   # 浮亏12%触发止损（保守）
T_MIN_SELL_AMOUNT = 10.0  # 最小卖出金额
T_MIN_BUY_AMOUNT = 10.0   # 最小买入金额
MIN_PROTECT_SHARES = 0.0  # 最低保底份额（0=可清仓）

# QDII基金赎回费率（按持有天数）
REDEMPTION_FEE_TABLE: list[tuple[int, float]] = [
    (7, 0.015),     # 0-7天: 1.5%
    (30, 0.005),    # 7-30天: 0.5%
    (365, 0.0025),  # 30-365天: 0.25%
    (99999, 0.0),   # >365天: 免费
]


# ── 账本路径 ─────────────────────────────────────────────────────────────────

def _position_path(fund_code: str) -> Path:
    return POSITIONS_DIR / f"{fund_code}_position.csv"


# ── 账本读写 ─────────────────────────────────────────────────────────────────

def load_ledger(fund_code: str) -> pd.DataFrame:
    return load_trades(fund_code)


def save_ledger(fund_code: str, df: pd.DataFrame) -> None:
    # ponytail: DB 自动持久化，此函数仅用于 CSV 导出兼容
    export_ledger_to_csv(fund_code)


# ── 持仓计算 ─────────────────────────────────────────────────────────────────

def calc_position(ledger: pd.DataFrame) -> dict[str, float]:
    if ledger.empty:
        return {"total_shares": 0.0, "total_cost": 0.0, "avg_cost": 0.0}

    buy = ledger[ledger["action"] == "买入"]
    sell = ledger[ledger["action"] == "卖出"]

    total_buy_shares = float(buy["shares"].sum())
    total_sell_shares = float(sell["shares"].sum())
    total_shares = total_buy_shares - total_sell_shares

    total_buy_cost = float((buy["amount"] + buy["fee"]).sum())
    total_sell_cost = float((sell["amount"] - sell["fee"]).sum())
    total_cost = total_buy_cost - total_sell_cost

    avg_cost = total_cost / total_shares if total_shares > 0 else 0.0

    return {
        "total_shares": total_shares,
        "total_cost": total_cost,
        "avg_cost": avg_cost,
    }


# ── 手续费计算 ───────────────────────────────────────────────────────────────

def redemption_fee_rate(buy_date: date, sell_date: date) -> float:
    hold_days = (sell_date - buy_date).days
    for threshold, rate in REDEMPTION_FEE_TABLE:
        if hold_days <= threshold:
            return rate
    return 0.0


def calc_sell_fee(ledger: pd.DataFrame, sell_date: date, sell_shares: float) -> float:
    """用FIFO计算卖出手续费：按买入时间顺序卖出，持有天数决定费率。"""
    buys = ledger[ledger["action"] == "买入"].copy()
    if buys.empty:
        return 0.0

    remaining = sell_shares
    total_fee = 0.0
    for _, row in buys.iterrows():
        if remaining <= 0:
            break
        avail = float(row["shares"])
        take = min(avail, remaining)
        fee_rate = redemption_fee_rate(row["date"].date(), sell_date)
        total_fee += take * float(row["nav"]) * fee_rate
        remaining -= take

    return total_fee


# ── 做T信号 ──────────────────────────────────────────────────────────────────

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
        # 先尝试卖出盈利部分的一半；若不够最低卖出额则卖出全部盈利部分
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


# ── 记录交易 ─────────────────────────────────────────────────────────────────

def record_trade(
    fund_code: str,
    trade_date: date,
    action: str,
    amount: float,
    nav: float,
    shares: float,
    fee: float,
    note: str = "",
) -> None:
    db_insert_trade(
        fund_code=fund_code,
        trade_date=trade_date.isoformat(),
        action=action,
        amount=amount,
        nav=nav,
        shares=shares,
        fee=fee,
        note=note,
    )


# ── 输出 ─────────────────────────────────────────────────────────────────────

def save_position_snapshot(fund_code: str, signal: dict[str, object]) -> None:
    path = _position_path(fund_code)
    rows = [{k: v for k, v in signal.items()}]
    write_csv(path, rows)


def save_t_recommendation(fund_code: str, signal: dict[str, object]) -> None:
    path = RESULTS_DIR / f"{fund_code}_t_recommendation.csv"
    rows = [{k: v for k, v in signal.items()}]
    write_csv(path, rows)


def save_position_history(fund_code: str, ledger: pd.DataFrame) -> None:
    path = RESULTS_DIR / f"{fund_code}_position_history.csv"
    if not ledger.empty:
        ledger.to_csv(path, index=False, encoding="utf-8-sig")


# ── 主入口 ───────────────────────────────────────────────────────────────────

def run_t_strategy(
    fund_code: str,
    execution_score: float,
    current_nav: float,
    dca_amount: float = 0.0,
    trade_date: date | None = None,
    dry_run: bool = True,
) -> dict[str, object]:
    """执行做T策略并返回建议。

    Parameters
    ----------
    fund_code : str
        基金代码。
    execution_score : float
        当日执行评分。
    current_nav : float
        当日净值。
    dca_amount : float
        今日DCA已买入金额。
    trade_date : date
        交易日期，默认今天。
    dry_run : bool
        True=只输出建议不记录交易，False=实际记录。
    """
    if trade_date is None:
        trade_date = date.today()

    ledger = load_ledger(fund_code)
    position = calc_position(ledger)

    signal = compute_t_signal(execution_score, current_nav, position, dca_amount)

    fund_name = FUND_CODE_TO_NAME.get(fund_code, fund_code)
    signal["fund_code"] = fund_code
    signal["fund_name"] = fund_name
    signal["trade_date"] = trade_date.isoformat()
    signal["dca_amount"] = dca_amount
    signal["is_dry_run"] = dry_run

    # 自动记录交易（非dry_run时）
    if not dry_run and signal["t_action"] != "持有":
        t_amount = float(signal["t_amount"])
        t_shares = float(signal["t_shares"])
        t_fee = float(signal["t_fee"])
        action = "买入" if t_amount > 0 else "卖出"
        record_trade(
            fund_code=fund_code,
            trade_date=trade_date,
            action=action,
            amount=abs(t_amount),
            nav=current_nav,
            shares=abs(t_shares),
            fee=t_fee,
            note=str(signal["t_reason"]),
        )
        # 重新计算持仓
        ledger = load_ledger(fund_code)
        position = calc_position(ledger)
        signal["total_shares"] = position["total_shares"]
        signal["total_cost"] = position["total_cost"]
        signal["avg_cost"] = position["avg_cost"]
        signal["current_value"] = round(position["total_shares"] * current_nav, 2)
        signal["unrealized_pnl"] = round(signal["current_value"] - position["total_cost"], 2)

    save_position_snapshot(fund_code, signal)
    save_t_recommendation(fund_code, signal)
    save_position_history(fund_code, ledger)

    # 记录每日快照到 SQLite
    _record_snapshot_from_signal(fund_code, signal)

    return signal


def _record_snapshot_from_signal(fund_code: str, signal: dict[str, object]) -> None:
    """从做T信号中提取数据，记录每日快照。"""
    trade_date = str(signal.get("trade_date", date.today().isoformat()))
    total_shares = float(signal.get("total_shares", 0))
    total_cost = float(signal.get("total_cost", 0))
    market_value = float(signal.get("current_value", 0))
    nav = float(signal.get("current_nav", 0))
    pnl = float(signal.get("unrealized_pnl", 0))
    pnl_pct = float(signal.get("pnl_pct", 0))
    execution_score = float(signal.get("execution_score", 50))
    t_action = str(signal.get("t_action", "持有"))

    # 计算累计收益率（成本 vs 市值）
    cumulative_return_pct = (market_value / total_cost - 1) if total_cost > 0 else 0.0

    # 从 DB 取前一天快照算日收益
    prev = get_latest_snapshot(fund_code)
    if prev and prev.get("snapshot_date"):
        prev_date = str(prev["snapshot_date"])[:10]
        if prev_date < trade_date:
            prev_mv = float(prev.get("market_value", 0))
            daily_pnl = market_value - prev_mv if prev_mv > 0 else 0.0
            daily_return_pct = (market_value / prev_mv - 1) if prev_mv > 0 else 0.0
        else:
            daily_pnl = pnl
            daily_return_pct = pnl_pct
    else:
        daily_pnl = pnl
        daily_return_pct = pnl_pct

    record_daily_snapshot(
        fund_code=fund_code,
        snapshot_date=trade_date,
        nav=nav,
        total_shares=total_shares,
        total_cost=total_cost,
        market_value=market_value,
        daily_pnl=daily_pnl,
        daily_return_pct=daily_return_pct,
        cumulative_pnl=pnl,
        cumulative_return_pct= cumulative_return_pct,
        execution_score=execution_score,
        t_action=t_action,
    )


# ── 投资建议 ──────────────────────────────────────────────────────────────────

def generate_recommendation(fund_code: str, lookback_days: int = 14) -> dict[str, object]:
    """基于近期 DB 快照数据生成投资建议。

    分析维度：
    1. 收益率趋势（近期日收益是改善还是恶化）
    2. 评分走势（执行评分是上升还是下降）
    3. 持仓成本变化（是否有持续加仓/减仓）
    4. 当前盈亏状态
    """
    fund_name = FUND_CODE_TO_NAME.get(fund_code, fund_code)
    snapshots = load_daily_snapshots(fund_code, days=lookback_days)

    result: dict[str, object] = {
        "fund_code": fund_code,
        "fund_name": fund_name,
        "suggestion": "",
        "confidence": 0.0,
        "reasons": [],
    }

    if snapshots.empty or len(snapshots) < 2:
        result["suggestion"] = "数据不足，维持当前策略"
        result["confidence"] = 0.3
        result["reasons"] = ["快照数据不足2天，无法分析趋势"]
        return result

    latest = snapshots.iloc[-1]
    reasons: list[str] = []

    # 1. 收益率趋势
    recent_returns = snapshots["daily_return_pct"].tail(7)
    avg_return = float(recent_returns.mean()) if len(recent_returns) >= 3 else 0.0
    return_trend = "改善" if avg_return > 0 else "恶化" if avg_return < -0.001 else "平稳"

    # 2. 评分走势
    recent_scores = snapshots["execution_score"].tail(7)
    score_now = float(latest["execution_score"])
    score_7d_ago = float(snapshots["execution_score"].iloc[max(0, len(snapshots) - 7)])
    score_trend = "上升" if score_now > score_7d_ago + 3 else "下降" if score_now < score_7d_ago - 3 else "平稳"

    # 3. 持仓成本变化
    cost_now = float(latest["total_cost"])
    cost_7d_ago = float(snapshots["total_cost"].iloc[max(0, len(snapshots) - 7)])
    cost_change = cost_now - cost_7d_ago
    if cost_change > 10:
        cost_action = "持续加仓"
    elif cost_change < -10:
        cost_action = "持续减仓"
    else:
        cost_action = "仓位稳定"

    # 4. 盈亏状态
    pnl_pct = float(latest.get("cumulative_return_pct", 0))
    market_value = float(latest["market_value"])
    total_cost = float(latest["total_cost"])

    # 综合判断
    bullish_signals = 0
    bearish_signals = 0

    if return_trend == "改善":
        bullish_signals += 1
        reasons.append(f"近7日收益率趋势改善（均值{avg_return:+.2%}）")
    elif return_trend == "恶化":
        bearish_signals += 1
        reasons.append(f"近7日收益率趋势恶化（均值{avg_return:+.2%}）")

    if score_trend == "上升":
        bullish_signals += 1
        reasons.append(f"执行评分上升（{score_7d_ago:.0f}→{score_now:.0f}）")
    elif score_trend == "下降":
        bearish_signals += 1
        reasons.append(f"执行评分下降（{score_7d_ago:.0f}→{score_now:.0f}）")

    if pnl_pct < -0.05:
        reasons.append(f"当前浮亏{pnl_pct:.1%}，注意风险")
        bearish_signals += 1
    elif pnl_pct > 0.05:
        reasons.append(f"当前浮盈{pnl_pct:.1%}，可考虑部分止盈")
        bullish_signals += 1

    if cost_action == "持续加仓":
        reasons.append(f"近7日净加仓{cost_change:+.0f}元")
    elif cost_action == "持续减仓":
        reasons.append(f"近7日净减仓{cost_change:+.0f}元")

    # 生成建议
    net_signal = bullish_signals - bearish_signals
    if net_signal >= 2:
        suggestion = "积极：市场信号向好，可适度增加投入"
        confidence = 0.7
    elif net_signal >= 1:
        suggestion = "偏多：信号偏正面，维持或小幅加仓"
        confidence = 0.6
    elif net_signal <= -2:
        suggestion = "防御：多重风险信号，建议减少投入或观望"
        confidence = 0.7
    elif net_signal <= -1:
        suggestion = "偏空：信号偏负面，维持最低定投或暂停"
        confidence = 0.6
    else:
        suggestion = "中性：信号混杂，维持当前策略"
        confidence = 0.5

    # 根据评分微调
    if score_now < 30:
        suggestion += "（评分极低，恐慌区间可能是加仓机会）"
    elif score_now > 75:
        suggestion += "（评分过高，注意估值风险）"

    result["suggestion"] = suggestion
    result["confidence"] = confidence
    result["reasons"] = reasons
    result["latest_score"] = score_now
    result["latest_pnl_pct"] = pnl_pct
    result["return_trend"] = return_trend
    result["score_trend"] = score_trend
    result["cost_action"] = cost_action
    result["market_value"] = market_value
    result["total_cost"] = total_cost
    return result


def print_recommendation(rec: dict[str, object]) -> None:
    """打印投资建议。"""
    fund_name = rec.get("fund_name", "")
    fund_code = rec.get("fund_code", "")
    print(f"\n{'='*50}")
    print(f"投资建议 | {fund_name}（{fund_code}）")
    print(f"{'='*50}")
    print(f"  建议: {rec.get('suggestion', '')}")
    print(f"  信心度: {rec.get('confidence', 0):.0%}")
    print(f"{'─'*50}")
    print(f"  最新评分: {rec.get('latest_score', 0):.1f}")
    print(f"  累计盈亏: {rec.get('latest_pnl_pct', 0):+.2%}")
    print(f"  收益趋势: {rec.get('return_trend', '未知')}")
    print(f"  评分趋势: {rec.get('score_trend', '未知')}")
    print(f"  仓位变化: {rec.get('cost_action', '未知')}")
    print(f"  当前市值: {rec.get('market_value', 0):.2f} 元")
    print(f"  持仓成本: {rec.get('total_cost', 0):.2f} 元")
    print(f"{'─'*50}")
    print(f"  分析依据:")
    for r in rec.get("reasons", []):
        print(f"    - {r}")
    print(f"{'='*50}\n")


def print_t_summary(signal: dict[str, object]) -> None:
    fund_name = signal.get("fund_name", "")
    fund_code = signal.get("fund_code", "")
    action = signal.get("t_action", "")
    reason = signal.get("t_reason", "无")

    print(f"\n{'='*50}")
    print(f"做T建议 | {fund_name}（{fund_code}）")
    print(f"{'='*50}")
    print(f"  交易日期:   {signal.get('trade_date', '')}")
    print(f"  当日净值:   {signal.get('current_nav', 0):.4f}")
    print(f"  执行评分:   {signal.get('execution_score', 0):.1f}")
    print(f"  DCA已买:    {signal.get('dca_amount', 0):.0f} 元")
    print(f"{'─'*50}")
    print(f"  持仓份额:   {signal.get('total_shares', 0):.4f}")
    print(f"  持仓成本:   {signal.get('total_cost', 0):.2f} 元")
    print(f"  均价:       {signal.get('avg_cost', 0):.6f}")
    print(f"  当前市值:   {signal.get('current_value', 0):.2f} 元")
    pnl = float(signal.get("unrealized_pnl", 0))
    pnl_pct = float(signal.get("pnl_pct", 0))
    print(f"  浮动盈亏:   {pnl:+.2f} 元（{pnl_pct:+.2%}）")
    print(f"{'─'*50}")
    print(f"  做T动作:    {action}")
    if action != "持有":
        t_amount = float(signal.get("t_amount", 0))
        t_shares = float(signal.get("t_shares", 0))
        t_fee = float(signal.get("t_fee", 0))
        print(f"  T金额:      {t_amount:+.2f} 元")
        print(f"  T份额:      {t_shares:+.4f}")
        print(f"  T手续费:    {t_fee:.4f} 元")
    print(f"  原因:       {reason}")
    print(f"{'='*50}\n")


# ── DCA 自动记账 ─────────────────────────────────────────────────────────────

def record_dca_from_csv(
    prefix: str | None = None,
    fund_code: str | None = None,
    output_prefix: str | None = None,
    trade_date: date | None = None,
) -> dict[str, object] | None:
    """读取 daily_strategy 输出的 today_buy_amount.csv，记录DCA买入到账本。

    前缀规则：daily_strategy 输出文件名是 {output_prefix}_{fund_code}_today_buy_amount.csv。
    可以直接传 prefix，或传 output_prefix + fund_code 自动拼接。
    """
    if prefix is None:
        if output_prefix and fund_code:
            prefix = f"{output_prefix}_{fund_code}"
        elif fund_code:
            # 从已有文件中匹配
            matches = list(RESULTS_DIR.glob(f"*_{fund_code}_today_buy_amount.csv"))
            if matches:
                csv_path = matches[0]
                prefix = csv_path.name.replace("_today_buy_amount.csv", "")
            else:
                print(f"未找到 fund_code={fund_code} 的 today_buy_amount CSV")
                return None
        else:
            print("需要 --prefix 或 --fund 参数")
            return None

    if prefix is not None:
        csv_path = RESULTS_DIR / f"{prefix}_today_buy_amount.csv"
    if not csv_path.exists():
        print(f"未找到 {csv_path}，请先运行 daily_strategy.py")
        return None

    df = pd.read_csv(csv_path)
    if df.empty:
        print("CSV 为空，跳过")
        return None

    row = df.iloc[-1]  # 取最新一行
    fund_code = str(row["fund_code"]).strip().zfill(6)
    buy_amount = float(row["buy_amount"])
    nav = float(row["nav"])
    execution_score = float(row["execution_score"])
    csv_date = str(row["date"]).strip()

    if trade_date is None:
        trade_date = date.fromisoformat(csv_date)

    # 查重：同一天同基金是否已记过DCA
    ledger = load_ledger(fund_code)
    if not ledger.empty:
        same_day = ledger[
            (ledger["date"].dt.date == trade_date) & (ledger["note"].str.contains("DCA定投"))
        ]
        if not same_day.empty:
            print(f"{fund_code} {trade_date} 已有DCA记录，跳过")
            return None

    if buy_amount <= 0:
        print(f"{fund_code} {trade_date} 买入金额为 {buy_amount}，跳过记录")
        return None

    shares = buy_amount / nav if nav > 0 else 0.0

    record_trade(
        fund_code=fund_code,
        trade_date=trade_date,
        action="买入",
        amount=buy_amount,
        nav=nav,
        shares=shares,
        fee=0.0,  # DCA买入无手续费
        note=f"DCA定投 评分{execution_score:.1f}",
    )

    print(f"已记录：{fund_code} {trade_date} DCA买入 {buy_amount:.0f}元 "
          f"净值{nav:.4f} 份额{shares:.4f}")

    return {
        "fund_code": fund_code,
        "trade_date": trade_date.isoformat(),
        "action": "买入",
        "amount": buy_amount,
        "nav": nav,
        "shares": shares,
        "execution_score": execution_score,
    }


# ── 快照更新（从策略CSV） ────────────────────────────────────────────────────

def snapshot_from_csv(fund_code: str | None = None) -> list[dict[str, object]]:
    """从 daily_strategy 输出的 suggestion CSV 更新 DB 快照 + 因子。

    只更新 nav / execution_score / market_value，不动 shares 和 cost。
    同时写入每日因子评分和市场指标（判断牛熊市）。
    每只基金只取最新修改的 CSV。
    """
    # 优先读 suggestion CSV（含全部因子），回退到 today_buy_amount
    if fund_code:
        suggestion_files = list(RESULTS_DIR.glob(f"*_{fund_code}_daily_suggestion.csv"))
        buy_files = list(RESULTS_DIR.glob(f"*_{fund_code}_today_buy_amount.csv"))
    else:
        suggestion_files = list(RESULTS_DIR.glob("*_daily_suggestion.csv"))
        buy_files = list(RESULTS_DIR.glob("*_today_buy_amount.csv"))

    if not suggestion_files and not buy_files:
        print("未找到策略 CSV，请先运行 daily_strategy.py")
        return []

    def _code_from_suggestion(p: Path) -> str:
        return p.stem.replace("_daily_suggestion", "").split("_")[-1]

    def _code_from_buy(p: Path) -> str:
        return p.stem.replace("_today_buy_amount", "").split("_")[-1]

    # 每只基金只保留最新 CSV
    latest_suggestion: dict[str, Path] = {}
    for p in suggestion_files:
        c = _code_from_suggestion(p)
        prev = latest_suggestion.get(c)
        if prev is None or p.stat().st_mtime > prev.stat().st_mtime:
            latest_suggestion[c] = p

    latest_buy: dict[str, Path] = {}
    for p in buy_files:
        c = _code_from_buy(p)
        prev = latest_buy.get(c)
        if prev is None or p.stat().st_mtime > prev.stat().st_mtime:
            latest_buy[c] = p

    # 合并所有基金代码
    all_codes = set(latest_suggestion.keys()) | set(latest_buy.keys())

    # 因子列名映射
    FACTOR_COLS = [
        "fund_nav_score", "price_position_score", "trend_score", "kline_score",
        "flow_score", "risk_appetite_score", "vix_risk_score", "credit_spread_score",
        "valuation_rate_score", "real_rate_score", "currency_score",
        "growth_relative_score", "market_width_score", "fund_premium_score",
    ]
    MARKET_COLS = ["usdcny", "vix_close", "hy_credit_spread", "sp500_close", "dxy_close", "us10y_real_yield"]

    results: list[dict[str, object]] = []
    for code in sorted(all_codes):
        # 读取 suggestion CSV（有完整因子）
        sug_path = latest_suggestion.get(code)
        buy_path = latest_buy.get(code)

        if sug_path is not None:
            sug_df = pd.read_csv(sug_path)
            if sug_df.empty:
                continue
            sug_row = sug_df.iloc[-1]
            csv_date = str(sug_row["date"]).strip()[:10]
            nav = float(sug_row["nav"])
            score = float(sug_row["score"])
            execution_score = float(sug_row.get("execution_score", score))
            score_regime = str(sug_row.get("score_regime", "normal"))
            factors = {col: sug_row.get(col) for col in FACTOR_COLS}
            market = {col: sug_row.get(col) for col in MARKET_COLS}
        else:
            sug_row = None
            factors = {}
            market = {}

        # 从 buy CSV 补充（如果 suggestion 没有）
        if buy_path is not None:
            buy_df = pd.read_csv(buy_path)
            if buy_df.empty:
                continue
            buy_row = buy_df.iloc[-1]
            if sug_row is None:
                csv_date = str(buy_row["date"]).strip()[:10]
                nav = float(buy_row["nav"])
                score = float(buy_row["score"])
                execution_score = float(buy_row.get("execution_score", score))
                score_regime = "normal"
            strategy = str(buy_row.get("strategy", ""))
        else:
            strategy = ""

        # 读取已有快照，保留 shares / cost
        prev = get_latest_snapshot(code)
        if prev:
            total_shares = float(prev.get("total_shares", 0))
            total_cost = float(prev.get("total_cost", 0))
            prev_date = str(prev.get("snapshot_date", ""))[:10]
            prev_mv = float(prev.get("market_value", 0))
        else:
            ledger = load_ledger(code)
            pos = calc_position(ledger)
            total_shares = pos["total_shares"]
            total_cost = pos["total_cost"]
            prev_date = ""
            prev_mv = 0.0

        market_value = round(total_shares * nav, 2)
        cumulative_pnl = round(market_value - total_cost, 2)
        cumulative_return_pct = (market_value / total_cost - 1) if total_cost > 0 else 0.0

        if prev_date and prev_date < csv_date and prev_mv > 0:
            daily_pnl = round(market_value - prev_mv, 2)
            daily_return_pct = (market_value / prev_mv - 1)
        else:
            daily_pnl = 0.0
            daily_return_pct = 0.0

        # 写快照
        record_daily_snapshot(
            fund_code=code,
            snapshot_date=csv_date,
            nav=nav,
            total_shares=total_shares,
            total_cost=total_cost,
            market_value=market_value,
            daily_pnl=daily_pnl,
            daily_return_pct=daily_return_pct,
            cumulative_pnl=cumulative_pnl,
            cumulative_return_pct=cumulative_return_pct,
            strategy=strategy,
            execution_score=execution_score,
            t_action="持有",
        )

        # 写因子
        if factors:
            record_daily_factors(
                fund_code=code,
                snapshot_date=csv_date,
                score_regime=score_regime,
                **factors,
                **market,
            )

        fund_name = FUND_CODE_TO_NAME.get(code, code)
        regime_label = {"normal": "震荡", "strong_bull": "牛市", "panic": "恐慌"}.get(score_regime, score_regime)
        print(
            f"  {fund_name}（{code}）: NAV {nav:.4f} | 评分 {execution_score:.1f} | "
            f"市值 {market_value:.2f} | {regime_label}"
        )
        results.append({
            "fund_code": code,
            "fund_name": fund_name,
            "snapshot_date": csv_date,
            "nav": nav,
            "execution_score": execution_score,
            "market_value": market_value,
            "total_shares": total_shares,
            "score_regime": score_regime,
        })

    return results


# ── CLI ──────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="QDII基金做T策略")
    sub = p.add_subparsers(dest="command")

    # 子命令：record-dca（自动记账）
    dca = sub.add_parser("record-dca", help="从daily_strategy CSV记录DCA到账本")
    dca.add_argument("--prefix", help="完整输出前缀，如 yfd_global_growth_c_012922")
    dca.add_argument("--output-prefix", help="输出前缀（不含基金代码）")
    dca.add_argument("--fund", help="基金代码")
    dca.add_argument("--date", type=str, default=None, help="记账日期 YYYY-MM-DD（默认CSV日期）")

    # 子命令：recommend（投资建议）
    rec = sub.add_parser("recommend", help="基于近期数据生成投资建议")
    rec.add_argument("--fund", default="021842", help="基金代码")
    rec.add_argument("--days", type=int, default=14, help="回看天数（默认14天）")

    # 子命令：snapshot（从策略CSV更新DB快照，不动持仓）
    snap = sub.add_parser("snapshot", help="从daily_strategy CSV更新DB快照（只更新NAV和评分，不动持仓）")
    snap.add_argument("--fund", default=None, help="基金代码（不指定则扫描全部）")

    # 默认模式：做T策略
    p.add_argument("--fund", default="021842", help="基金代码")
    p.add_argument("--score", type=float, help="当日执行评分")
    p.add_argument("--nav", type=float, help="当日净值")
    p.add_argument("--dca-amount", type=float, default=0.0, help="今日DCA已买入金额")
    p.add_argument("--date", type=str, default=None, help="交易日期 YYYY-MM-DD")
    p.add_argument("--execute", action="store_true", help="实际记录交易（默认dry-run）")
    return p.parse_args()


def main() -> None:
    init_db()
    from core.db import migrate_csv_to_db
    migrate_csv_to_db()
    args = parse_args()

    # 子命令：record-dca
    if args.command == "record-dca":
        trade_date = date.fromisoformat(args.date) if args.date else None
        record_dca_from_csv(
            prefix=getattr(args, "prefix", None),
            fund_code=getattr(args, "fund", None),
            output_prefix=getattr(args, "output_prefix", None),
            trade_date=trade_date,
        )
        return

    # 子命令：recommend
    if args.command == "recommend":
        rec = generate_recommendation(args.fund, lookback_days=args.days)
        print_recommendation(rec)
        return

    # 子命令：snapshot
    if args.command == "snapshot":
        print("从策略 CSV 更新 DB 快照（只更新 NAV 和评分，不动持仓）...")
        updated = snapshot_from_csv(fund_code=args.fund)
        if updated:
            print(f"\n已更新 {len(updated)} 只基金快照。")
        return

    # 默认：做T策略
    if args.score is None or args.nav is None:
        p = argparse.ArgumentParser()
        p.print_help()
        return

    trade_date = date.fromisoformat(args.date) if args.date else date.today()
    signal = run_t_strategy(
        fund_code=args.fund,
        execution_score=args.score,
        current_nav=args.nav,
        dca_amount=args.dca_amount,
        trade_date=trade_date,
        dry_run=not args.execute,
    )
    print_t_summary(signal)

    # 基于本地持仓数据生成投资建议
    rec = generate_recommendation(args.fund)
    print_recommendation(rec)


if __name__ == "__main__":
    main()
