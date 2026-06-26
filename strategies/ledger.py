"""账本管理：持仓计算、手续费、交易记录、DCA记账。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from core.config import DATA_DIR, RESULTS_DIR
from core.db import (
    insert_trade as db_insert_trade, load_trades, export_ledger_to_csv,
    get_latest_snapshot,
)
from core.utils import write_csv

POSITIONS_DIR = DATA_DIR / "positions"
POSITIONS_DIR.mkdir(parents=True, exist_ok=True)

# QDII基金赎回费率（按持有天数）
REDEMPTION_FEE_TABLE: list[tuple[int, float]] = [
    (7, 0.015),     # 0-7天: 1.5%
    (30, 0.005),    # 7-30天: 0.5%
    (365, 0.0025),  # 30-365天: 0.25%
    (99999, 0.0),   # >365天: 免费
]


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


# ── CSV 输出 ─────────────────────────────────────────────────────────────────

def _position_path(fund_code: str) -> Path:
    return POSITIONS_DIR / f"{fund_code}_position.csv"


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


# ── DCA 自动记账 ─────────────────────────────────────────────────────────────

def record_dca_from_csv(
    prefix: str | None = None,
    fund_code: str | None = None,
    output_prefix: str | None = None,
    trade_date: date | None = None,
) -> dict[str, object] | None:
    """读取 daily_strategy 输出的 today_buy_amount.csv，记录DCA买入到账本。"""
    if prefix is None:
        if output_prefix and fund_code:
            prefix = f"{output_prefix}_{fund_code}"
        elif fund_code:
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

    row = df.iloc[-1]
    fund_code = str(row["fund_code"]).strip().zfill(6)
    buy_amount = float(row["buy_amount"])
    nav = float(row["nav"])
    execution_score = float(row["execution_score"])
    csv_date = str(row["date"]).strip()

    if trade_date is None:
        trade_date = date.fromisoformat(csv_date)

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
        fee=0.0,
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
