#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Research-only bridge from lagged DCA execution scores to T-trading scores.

This module is intentionally outside the production daily_strategy path.
It only tests whether already-lagged daily DCA execution scores can be
explicitly transformed before feeding the T backtest engine.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.trading.engine import DayResult, run_t_trading

DEFAULT_RESULTS_DIR = _ROOT / "results"
DEFAULT_RESEARCH_DIR = DEFAULT_RESULTS_DIR / "research" / "dca_t_bridge"


def dca_execution_score_to_research_t_score(dca_execution_score: float) -> float:
    """Convert lagged DCA execution score into research-only T score.

    DCA polarity: high dca_execution_score means buy more.
    T polarity: low research_t_score means buy/add; high means sell/reduce.
    """
    score = pd.to_numeric(pd.Series([dca_execution_score]), errors="coerce").fillna(50.0).iloc[0]
    return float(max(0.0, min(100.0, 100.0 - float(score))))


def build_research_t_scores_from_scored(
    scored: pd.DataFrame,
    fund_code: str,
    *,
    date_col: str = "date",
    score_col: str = "execution_score",
) -> dict[str, dict[str, float]]:
    """Build {fund_code: {date: research_t_score}} from lagged DCA output.

    The input column must be the already-lagged DCA execution score. This
    function does not create same-day scores from NAV or market data.
    """
    required = {date_col, score_col}
    missing = required - set(scored.columns)
    if missing:
        raise ValueError(f"missing required columns for research bridge: {sorted(missing)}")

    rows = scored[[date_col, score_col]].copy()
    rows[date_col] = pd.to_datetime(rows[date_col], errors="coerce")
    rows[score_col] = pd.to_numeric(rows[score_col], errors="coerce")
    rows = rows.dropna(subset=[date_col])

    scores: dict[str, float] = {}
    for row in rows.itertuples(index=False):
        date_str = getattr(row, date_col).strftime("%Y-%m-%d")
        dca_execution_score = getattr(row, score_col)
        scores[date_str] = dca_execution_score_to_research_t_score(dca_execution_score)

    return {fund_code: scores}


def load_daily_suggestion(path: Path, fund_code: str) -> pd.DataFrame:
    """Load an existing daily suggestion CSV as research input."""
    df = pd.read_csv(path)
    score_col = "execution_score"
    if score_col not in df.columns and "执行评分_滞后" in df.columns:
        score_col = "执行评分_滞后"
    if score_col != "execution_score":
        df = df.rename(columns={score_col: "execution_score"})
    df["fund_code"] = fund_code
    return df


def summarize_results(results: list[DayResult], initial_cash: float) -> pd.DataFrame:
    """Return a compact research-only summary for the T backtest."""
    if not results:
        return pd.DataFrame(
            [
                {
                    "research_only": True,
                    "n_days": 0,
                    "start_date": "",
                    "end_date": "",
                    "initial_cash": initial_cash,
                    "final_value": initial_cash,
                    "total_return": 0.0,
                    "n_trades": 0,
                }
            ]
        )

    final_value = float(results[-1].portfolio_value)
    return pd.DataFrame(
        [
            {
                "research_only": True,
                "n_days": len(results),
                "start_date": results[0].date,
                "end_date": results[-1].date,
                "initial_cash": initial_cash,
                "final_value": final_value,
                "total_return": final_value / initial_cash - 1.0 if initial_cash else 0.0,
                "n_trades": sum(len(r.trades) for r in results),
            }
        ]
    )


def save_research_outputs(
    out_dir: Path,
    fund_code: str,
    scored: pd.DataFrame,
    research_t_scores: dict[str, dict[str, float]],
    results: list[DayResult],
    initial_cash: float,
) -> tuple[Path, Path, Path]:
    """Save bridge input scores, daily T results, and summary CSVs."""
    out_dir.mkdir(parents=True, exist_ok=True)

    scores_rows = []
    for date_str, research_t_score in sorted(research_t_scores.get(fund_code, {}).items()):
        dca_rows = scored[pd.to_datetime(scored["date"], errors="coerce").dt.strftime("%Y-%m-%d").eq(date_str)]
        dca_execution_score = (
            pd.to_numeric(dca_rows["execution_score"], errors="coerce").iloc[-1]
            if not dca_rows.empty and "execution_score" in dca_rows.columns
            else pd.NA
        )
        scores_rows.append(
            {
                "fund_code": fund_code,
                "date": date_str,
                "dca_execution_score": dca_execution_score,
                "research_t_score": research_t_score,
                "research_only": True,
            }
        )
    scores_path = out_dir / f"{fund_code}_research_t_scores.csv"
    pd.DataFrame(scores_rows).to_csv(scores_path, index=False, encoding="utf-8-sig")

    daily_path = out_dir / f"{fund_code}_t_daily_nav.csv"
    pd.DataFrame(
        [
            {
                "date": r.date,
                "portfolio_value": r.portfolio_value,
                "cash": r.cash,
                "daily_return": r.daily_return,
                "n_positions": len(r.positions),
                "n_trades": len(r.trades),
            }
            for r in results
        ]
    ).to_csv(daily_path, index=False, encoding="utf-8-sig")

    summary_path = out_dir / f"{fund_code}_summary.csv"
    summarize_results(results, initial_cash).to_csv(summary_path, index=False, encoding="utf-8-sig")
    return scores_path, daily_path, summary_path


def run_research_bridge(
    scored: pd.DataFrame,
    fund_code: str,
    date_range: tuple[str, str],
    *,
    initial_cash: float = 100000.0,
    base_buy_amount: float = 10.0,
    out_dir: Path | None = None,
) -> tuple[list[DayResult], dict[str, dict[str, float]]]:
    """Run the offline DCA execution score -> research T score -> T backtest bridge."""
    research_t_scores = build_research_t_scores_from_scored(scored, fund_code)
    results = run_t_trading(
        [fund_code],
        date_range,
        initial_cash=initial_cash,
        base_buy_amount=base_buy_amount,
        t_scores=research_t_scores,
    )
    if out_dir is not None:
        save_research_outputs(out_dir, fund_code, scored, research_t_scores, results, initial_cash)
    return results, research_t_scores


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Research-only DCA execution score to T score bridge")
    parser.add_argument("--daily-suggestion", required=True, help="Existing *_daily_suggestion.csv with lagged execution_score")
    parser.add_argument("--fund", required=True, help="Fund code")
    parser.add_argument("--start", required=True, help="Backtest start date YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="Backtest end date YYYY-MM-DD")
    parser.add_argument("--cash", type=float, default=100000.0, help="Initial cash")
    parser.add_argument("--buy-amount", type=float, default=10.0, help="T base buy amount")
    parser.add_argument("--out-dir", default=str(DEFAULT_RESEARCH_DIR), help="Research-only output directory")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    scored = load_daily_suggestion(Path(args.daily_suggestion), args.fund)
    results, _ = run_research_bridge(
        scored,
        args.fund,
        (args.start, args.end),
        initial_cash=args.cash,
        base_buy_amount=args.buy_amount,
        out_dir=Path(args.out_dir),
    )
    summary = summarize_results(results, args.cash)
    print("research-only DCA->T bridge complete")
    print(summary.to_string(index=False))


if __name__ == "__main__":
    main()
