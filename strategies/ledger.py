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
    POSITIONS_DIR.mkdir(parents=True, exist_ok=True)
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
    POSITIONS_DIR.mkdir(parents=True, exist_ok=True)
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


# ── Legacy DCA CSV cutoff ────────────────────────────────────────────────────

def record_dca_from_csv(
    prefix: str | None = None,
    fund_code: str | None = None,
    output_prefix: str | None = None,
    trade_date: date | None = None,
) -> dict[str, object] | None:
    """Fail closed: legacy daily_strategy CSV cannot authorize ledger writes."""
    raise RuntimeError(
        "legacy daily_strategy CSV ledger autowrite is disabled"
    )
