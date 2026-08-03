"""持仓管理与做T策略 CLI 入口。

模块已拆分：
- strategies.ledger     — 账本读写、持仓计算、手续费
- strategies.t_signal   — 做T信号计算
- strategies.snapshot    — 快照更新、因子记录
- strategies.recommendation — 投资建议
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

_LEGACY_DCA_DISABLED_MESSAGE = (
    "record-dca is disabled: legacy daily_strategy CSV cannot write the ledger."
)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="QDII基金做T策略")
    sub = p.add_subparsers(dest="command")

    dca = sub.add_parser("record-dca", help="已停用：旧 daily_strategy CSV 不可写账")
    dca.add_argument("--prefix", help="完整输出前缀，如 yfd_global_growth_c_012922")
    dca.add_argument("--output-prefix", help="输出前缀（不含基金代码）")
    dca.add_argument("--fund", help="基金代码")
    dca.add_argument("--date", type=str, default=None, help="记账日期 YYYY-MM-DD（默认CSV日期）")

    rec = sub.add_parser("recommend", help="基于近期数据生成投资建议")
    rec.add_argument("--fund", default="021842", help="基金代码")
    rec.add_argument("--days", type=int, default=14, help="回看天数（默认14天）")

    snap = sub.add_parser("snapshot", help="从daily_strategy CSV更新DB快照（只更新NAV和评分，不动持仓）")
    snap.add_argument("--fund", default=None, help="基金代码（不指定则扫描全部）")

    p.add_argument("--fund", default="021842", help="基金代码")
    p.add_argument("--score", type=float, help="当日执行评分")
    p.add_argument("--nav", type=float, help="当日净值")
    p.add_argument("--dca-amount", type=float, default=0.0, help="今日DCA已买入金额")
    p.add_argument("--date", type=str, default=None, help="交易日期 YYYY-MM-DD")
    p.add_argument("--execute", action="store_true", help="实际记录交易（默认dry-run）")
    return p.parse_args()


_DIRECT_CLI_ARGS: argparse.Namespace | None = None

# Parse before project imports so every valid record-dca CLI form fails closed.
if __name__ == "__main__":
    _DIRECT_CLI_ARGS = parse_args()
    if _DIRECT_CLI_ARGS.command == "record-dca":
        print(_LEGACY_DCA_DISABLED_MESSAGE, file=sys.stderr)
        raise SystemExit(2)

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import FUND_CODE_TO_NAME
from core.db import init_db

# ── 向后兼容 re-export ──────────────────────────────────────────────────────
# dashboard.py / macro_monitor.py 通过 position_tracker 导入这些符号

from strategies.ledger import (  # noqa: F401
    POSITIONS_DIR, REDEMPTION_FEE_TABLE,
    load_ledger, save_ledger, calc_position,
    redemption_fee_rate, calc_sell_fee,
    record_trade, save_position_snapshot, save_t_recommendation, save_position_history,
    record_dca_from_csv,
)
from strategies.t_signal import (  # noqa: F401
    T_BUY_SCORE, T_SELL_SCORE, T_TAKE_PROFIT_PCT, T_STOP_LOSS_PCT,
    T_MIN_SELL_AMOUNT, T_MIN_BUY_AMOUNT, MIN_PROTECT_SHARES,
    compute_t_signal,
)
from strategies.snapshot import snapshot_from_csv, record_snapshot_from_signal  # noqa: F401


# Keep the record-dca rejection path free of recommendation import side effects.
def generate_recommendation(
    fund_code: str,
    lookback_days: int = 14,
) -> dict[str, object]:
    from strategies.recommendation import generate_recommendation as generate

    return generate(fund_code, lookback_days=lookback_days)


def print_recommendation(rec: dict[str, object]) -> None:
    from strategies.recommendation import print_recommendation as print_rec

    print_rec(rec)


# ── 主入口：做T策略编排 ─────────────────────────────────────────────────────

def run_t_strategy(
    fund_code: str,
    execution_score: float,
    current_nav: float,
    dca_amount: float = 0.0,
    trade_date: date | None = None,
    dry_run: bool = True,
) -> dict[str, object]:
    """执行做T策略并返回建议。"""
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
    record_snapshot_from_signal(fund_code, signal)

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


def main() -> None:
    args = _DIRECT_CLI_ARGS if _DIRECT_CLI_ARGS is not None else parse_args()

    if args.command == "record-dca":
        print(_LEGACY_DCA_DISABLED_MESSAGE, file=sys.stderr)
        raise SystemExit(2)

    init_db()
    from core.db import migrate_csv_to_db
    migrate_csv_to_db()

    if args.command == "recommend":
        rec = generate_recommendation(args.fund, lookback_days=args.days)
        print_recommendation(rec)
        return

    if args.command == "snapshot":
        print("从策略 CSV 更新 DB 快照（只更新 NAV 和评分，不动持仓）...")
        updated = snapshot_from_csv(fund_code=args.fund)
        if updated:
            print(f"\n已更新 {len(updated)} 只基金快照。")
        return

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

    rec = generate_recommendation(args.fund)
    print_recommendation(rec)


if __name__ == "__main__":
    main()
