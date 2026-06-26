"""快照管理：从策略 CSV 更新 DB 快照和因子记录。"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from core.config import FUND_CODE_TO_NAME, RESULTS_DIR
from core.db import (
    record_daily_snapshot, get_latest_snapshot,
    record_daily_factors,
)
from strategies.ledger import load_ledger, calc_position

FACTOR_COLS = [
    "fund_nav_score", "price_position_score", "trend_score", "kline_score",
    "flow_score", "risk_appetite_score", "vix_risk_score", "credit_spread_score",
    "valuation_rate_score", "real_rate_score", "currency_score",
    "growth_relative_score", "market_width_score", "fund_premium_score",
    "ssf_sentiment_score", "qdii_purity_score",
    "resonance_score", "xly_overlap_count", "ssf_overlap_count",
]
MARKET_COLS = ["usdcny", "vix_close", "hy_credit_spread", "sp500_close", "dxy_close", "us10y_real_yield"]


def record_snapshot_from_signal(fund_code: str, signal: dict[str, object]) -> None:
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

    cumulative_return_pct = (market_value / total_cost - 1) if total_cost > 0 else 0.0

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
        cumulative_return_pct=cumulative_return_pct,
        execution_score=execution_score,
        t_action=t_action,
    )


def snapshot_from_csv(fund_code: str | None = None) -> list[dict[str, object]]:
    """从 daily_strategy 输出的 suggestion CSV 更新 DB 快照 + 因子。

    快照：只更新最新一行（当前持仓状态），不动 shares / cost。
    因子：写入 CSV 全部历史行，用于日后复盘。
    """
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

    all_codes = set(latest_suggestion.keys()) | set(latest_buy.keys())

    results: list[dict[str, object]] = []
    for code in sorted(all_codes):
        sug_path = latest_suggestion.get(code)
        buy_path = latest_buy.get(code)

        # ── 写入全部历史因子 ──
        factors_written = 0
        if sug_path is not None:
            sug_df = pd.read_csv(sug_path)
            if not sug_df.empty:
                for _, row in sug_df.iterrows():
                    row_date = str(row["date"]).strip()[:10]
                    row_regime = str(row.get("score_regime", "normal"))
                    row_factors = {col: row.get(col) for col in FACTOR_COLS}
                    row_market = {col: row.get(col) for col in MARKET_COLS}
                    record_daily_factors(
                        fund_code=code,
                        snapshot_date=row_date,
                        score_regime=row_regime,
                        **row_factors,
                        **row_market,
                    )
                    factors_written += 1

                sug_row = sug_df.iloc[-1]
                csv_date = str(sug_row["date"]).strip()[:10]
                nav = float(sug_row["nav"])
                score = float(sug_row["score"])
                execution_score = float(sug_row.get("execution_score", score))
                score_regime = str(sug_row.get("score_regime", "normal"))
            else:
                sug_row = None
                csv_date = ""
        else:
            sug_row = None
            csv_date = ""

        if buy_path is not None:
            buy_df = pd.read_csv(buy_path)
            if not buy_df.empty:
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
        else:
            strategy = ""

        if not csv_date:
            continue

        # ── 写最新快照（不动持仓） ──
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

        fund_name = FUND_CODE_TO_NAME.get(code, code)
        regime_label = {"normal": "震荡", "strong_bull": "牛市", "panic": "恐慌"}.get(score_regime, score_regime)
        print(
            f"  {fund_name}（{code}）: NAV {nav:.4f} | 评分 {execution_score:.1f} | "
            f"市值 {market_value:.2f} | {regime_label} | 因子 {factors_written} 条"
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
            "factors_written": factors_written,
        })

    return results
