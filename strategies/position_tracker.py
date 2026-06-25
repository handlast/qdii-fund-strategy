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

def _ledger_path(fund_code: str) -> Path:
    return POSITIONS_DIR / f"{fund_code}_ledger.csv"


def _position_path(fund_code: str) -> Path:
    return POSITIONS_DIR / f"{fund_code}_position.csv"


# ── 账本读写 ─────────────────────────────────────────────────────────────────

def load_ledger(fund_code: str) -> pd.DataFrame:
    path = _ledger_path(fund_code)
    if not path.exists():
        return pd.DataFrame(columns=[
            "date", "action", "amount", "nav", "shares", "fee", "fee_rate", "note"
        ])
    df = pd.read_csv(path)
    df["date"] = pd.to_datetime(df["date"])
    for col in ("amount", "nav", "shares", "fee", "fee_rate"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    return df


def save_ledger(fund_code: str, df: pd.DataFrame) -> None:
    path = _ledger_path(fund_code)
    df = df.sort_values("date").reset_index(drop=True)
    df.to_csv(path, index=False, encoding="utf-8-sig")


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
    ledger = load_ledger(fund_code)
    new_row = pd.DataFrame([{
        "date": pd.Timestamp(trade_date),
        "action": action,
        "amount": round(amount, 2),
        "nav": round(nav, 6),
        "shares": round(shares, 4),
        "fee": round(fee, 4),
        "fee_rate": 0.0,
        "note": note,
    }])
    ledger = pd.concat([ledger, new_row], ignore_index=True)
    save_ledger(fund_code, ledger)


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

    return signal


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


# ── CLI ──────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="QDII基金做T策略")
    p.add_argument("--fund", default="021842", help="基金代码")
    p.add_argument("--score", type=float, required=True, help="当日执行评分")
    p.add_argument("--nav", type=float, required=True, help="当日净值")
    p.add_argument("--dca-amount", type=float, default=0.0, help="今日DCA已买入金额")
    p.add_argument("--date", type=str, default=None, help="交易日期 YYYY-MM-DD")
    p.add_argument("--execute", action="store_true", help="实际记录交易（默认dry-run）")
    return p.parse_args()


def main() -> None:
    args = parse_args()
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


if __name__ == "__main__":
    main()
