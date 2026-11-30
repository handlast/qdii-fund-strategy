#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Research-only bridge from lagged DCA execution scores to T-trading scores.

This module is intentionally outside the production daily_strategy path.
It only tests whether already-lagged daily DCA execution scores can be
explicitly transformed before feeding the T backtest engine.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.trading.engine import DayResult, load_fund_nav, run_t_trading

DEFAULT_RESEARCH_DIR = Path("D:/tmp/research_dca_t_bridge")
DEFAULT_T_BUY_SCORE = 35.0
DEFAULT_T_SELL_SCORE = 65.0
DEFAULT_BUY_GRID = (50.0, 52.0, 55.0, 58.0)
DEFAULT_SELL_GRID = (60.0, 62.0, 65.0, 68.0)
DEFAULT_CASH_GRID = (10000.0, 100000.0, 1000000.0)
DEFAULT_BUY_AMOUNT_GRID = (10.0, 100.0, 1000.0)
DEFAULT_COST_BPS_GRID = (0.0, 20.0, 50.0)
DEFAULT_SCALE_THRESHOLDS = ((50.0, 62.0), (55.0, 65.0), (58.0, 60.0))
_RESEARCH_SAFETY_METADATA = {
    "research_only": True,
    "backtest_credibility": "blocked",
    "source_approval_status": "not_approved",
    "gate_unlock": False,
    "production_allowed": False,
}


def dca_execution_score_to_research_t_score(dca_execution_score: float) -> float:
    """Convert lagged DCA execution score into research-only T score.

    DCA polarity: high dca_execution_score means buy more.
    T polarity: low research_t_score means buy/add; high means sell/reduce.
    """
    score = pd.to_numeric(pd.Series([dca_execution_score]), errors="coerce").fillna(50.0).iloc[0]
    return float(max(0.0, min(100.0, 100.0 - float(score))))


def _prepare_score_rows(
    scored: pd.DataFrame,
    *,
    date_col: str = "date",
    score_col: str = "execution_score",
) -> pd.DataFrame:
    """Normalize scored daily rows to one lagged DCA score per date."""
    required = {date_col, score_col}
    missing = required - set(scored.columns)
    if missing:
        raise ValueError(f"missing required columns for research bridge: {sorted(missing)}")

    rows = scored[[date_col, score_col]].copy()
    rows = rows.rename(columns={date_col: "date", score_col: "dca_execution_score"})
    rows["date"] = pd.to_datetime(rows["date"], errors="coerce")
    rows["dca_execution_score"] = pd.to_numeric(rows["dca_execution_score"], errors="coerce")
    rows = rows.dropna(subset=["date"]).sort_values("date")
    rows = rows.drop_duplicates(subset=["date"], keep="last")
    rows["date"] = rows["date"].dt.normalize()
    rows["date_str"] = rows["date"].dt.strftime("%Y-%m-%d")
    rows["research_t_score"] = rows["dca_execution_score"].apply(dca_execution_score_to_research_t_score)
    return rows[["date", "date_str", "dca_execution_score", "research_t_score"]]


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
    rows = _prepare_score_rows(scored, date_col=date_col, score_col=score_col)
    return {fund_code: dict(zip(rows["date_str"], rows["research_t_score"], strict=False))}


def _nav_date_strings(nav_df: pd.DataFrame | None) -> set[str]:
    if nav_df is None or "date" not in nav_df.columns:
        return set()
    dates = pd.to_datetime(nav_df["date"], errors="coerce").dropna()
    return set(dates.dt.normalize().dt.strftime("%Y-%m-%d"))


def _score_distribution(values: pd.Series) -> dict[str, float | int | None]:
    values = pd.to_numeric(values, errors="coerce").dropna()
    if values.empty:
        return {
            "count": 0,
            "min": None,
            "p10": None,
            "p25": None,
            "median": None,
            "p75": None,
            "p90": None,
            "max": None,
            "mean": None,
            "std": None,
        }

    return {
        "count": int(values.count()),
        "min": float(values.min()),
        "p10": float(values.quantile(0.10)),
        "p25": float(values.quantile(0.25)),
        "median": float(values.median()),
        "p75": float(values.quantile(0.75)),
        "p90": float(values.quantile(0.90)),
        "max": float(values.max()),
        "mean": float(values.mean()),
        "std": float(values.std()) if values.count() > 1 else 0.0,
    }


def _trigger_coverage(df: pd.DataFrame) -> dict[str, float | int]:
    count = int(len(df))
    buy_count = int(df["buy_trigger"].sum()) if count else 0
    sell_count = int(df["sell_trigger"].sum()) if count else 0
    return {
        "score_count": count,
        "buy_trigger_count": buy_count,
        "buy_trigger_ratio": buy_count / count if count else 0.0,
        "sell_trigger_count": sell_count,
        "sell_trigger_ratio": sell_count / count if count else 0.0,
    }


def parse_float_grid(raw: str, *, label: str = "grid") -> tuple[float, ...]:
    """Parse a comma-separated numeric grid."""
    values = tuple(float(x.strip()) for x in raw.split(",") if x.strip())
    if not values:
        raise ValueError(f"{label} must contain at least one value")
    return values


def parse_score_grid(raw: str) -> tuple[float, ...]:
    """Parse a comma-separated threshold grid."""
    return parse_float_grid(raw, label="threshold grid")


def parse_threshold_pairs(raw: str) -> tuple[tuple[float, float], ...]:
    """Parse comma-separated buy:sell T threshold pairs."""
    pairs: list[tuple[float, float]] = []
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        parts = item.split(":")
        if len(parts) != 2:
            raise ValueError(f"threshold pair must be BUY:SELL, got {item!r}")
        pairs.append((float(parts[0].strip()), float(parts[1].strip())))
    if not pairs:
        raise ValueError("scale thresholds must contain at least one BUY:SELL pair")
    return tuple(pairs)


def build_threshold_grid(
    buy_grid: tuple[float, ...] = DEFAULT_BUY_GRID,
    sell_grid: tuple[float, ...] = DEFAULT_SELL_GRID,
) -> list[tuple[float, float]]:
    """Return legal research-only T threshold pairs."""
    return [(buy, sell) for buy in buy_grid for sell in sell_grid if buy < sell]


def build_scale_sanity_grid(
    cash_grid: tuple[float, ...] = DEFAULT_CASH_GRID,
    buy_amount_grid: tuple[float, ...] = DEFAULT_BUY_AMOUNT_GRID,
    cost_bps_grid: tuple[float, ...] = DEFAULT_COST_BPS_GRID,
    scale_thresholds: tuple[tuple[float, float], ...] = DEFAULT_SCALE_THRESHOLDS,
) -> list[dict[str, float]]:
    """Return legal research-only cash/buy/cost/threshold combinations."""
    rows: list[dict[str, float]] = []
    for cash in cash_grid:
        for buy_amount in buy_amount_grid:
            for cost_bps in cost_bps_grid:
                for t_buy_score, t_sell_score in scale_thresholds:
                    if cash <= 0 or buy_amount <= 0 or cost_bps < 0 or t_buy_score >= t_sell_score:
                        continue
                    rows.append(
                        {
                            "cash": float(cash),
                            "buy_amount": float(buy_amount),
                            "cost_bps": float(cost_bps),
                            "buy_amount_to_cash_pct": float(buy_amount / cash),
                            "t_buy_score": float(t_buy_score),
                            "t_sell_score": float(t_sell_score),
                        }
                    )
    return rows


def build_research_t_score_diagnostics(
    scored: pd.DataFrame,
    fund_code: str,
    date_range: tuple[str, str],
    *,
    t_buy_score: float = DEFAULT_T_BUY_SCORE,
    t_sell_score: float = DEFAULT_T_SELL_SCORE,
    nav_df: pd.DataFrame | None = None,
    date_col: str = "date",
    score_col: str = "execution_score",
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Build research-only trigger and date coverage diagnostics."""
    score_rows = _prepare_score_rows(scored, date_col=date_col, score_col=score_col)
    if nav_df is None:
        nav_df = load_fund_nav(fund_code)

    start_dt = pd.Timestamp(date_range[0]).normalize()
    end_dt = pd.Timestamp(date_range[1]).normalize()
    score_dates = set(score_rows["date_str"])
    nav_dates = _nav_date_strings(nav_df)
    trading_days = {d for d in nav_dates if date_range[0] <= d <= date_range[1]}
    all_dates = sorted(score_dates | trading_days)

    dca_by_date = dict(zip(score_rows["date_str"], score_rows["dca_execution_score"], strict=False))
    t_by_date = dict(zip(score_rows["date_str"], score_rows["research_t_score"], strict=False))

    diagnostic_rows: list[dict[str, Any]] = []
    for date_str in all_dates:
        dt = pd.Timestamp(date_str).normalize()
        score_available = date_str in t_by_date
        score_in_run_range = start_dt <= dt <= end_dt
        nav_available = date_str in nav_dates
        run_trading_day = date_str in trading_days
        research_t_score = t_by_date.get(date_str, pd.NA)
        buy_trigger = bool(score_available and float(research_t_score) < t_buy_score)
        sell_trigger = bool(score_available and float(research_t_score) > t_sell_score)
        diagnostic_rows.append(
            {
                "date": date_str,
                "fund_code": fund_code,
                "dca_execution_score": dca_by_date.get(date_str, pd.NA),
                "research_t_score": research_t_score,
                "buy_trigger": buy_trigger,
                "sell_trigger": sell_trigger,
                "nav_available": nav_available,
                "score_available": score_available,
                "score_in_run_range": score_in_run_range,
                "run_trading_day": run_trading_day,
            }
        )

    diagnostics = pd.DataFrame(diagnostic_rows)
    if diagnostics.empty:
        diagnostics = pd.DataFrame(
            columns=[
                "date",
                "fund_code",
                "dca_execution_score",
                "research_t_score",
                "buy_trigger",
                "sell_trigger",
                "nav_available",
                "score_available",
                "score_in_run_range",
                "run_trading_day",
            ]
        )

    score_diag = diagnostics[diagnostics["score_available"]].copy()
    effective_diag = score_diag[score_diag["run_trading_day"]].copy()
    score_in_range = score_diag[score_diag["score_in_run_range"]].copy()
    score_nav_missing = score_in_range[~score_in_range["nav_available"]].copy()

    summary: dict[str, Any] = {
        **_RESEARCH_SAFETY_METADATA,
        "fund_code": fund_code,
        "date_range": {"start": date_range[0], "end": date_range[1]},
        "thresholds": {"t_buy_score": t_buy_score, "t_sell_score": t_sell_score},
        "research_t_score_distribution": _score_distribution(score_diag["research_t_score"]),
        "effective_research_t_score_distribution": _score_distribution(effective_diag["research_t_score"]),
        "trigger_coverage": _trigger_coverage(score_diag),
        "effective_trigger_coverage": _trigger_coverage(effective_diag),
        "date_coverage": {
            "score_date_count": int(len(score_diag)),
            "score_date_min": str(score_diag["date"].min()) if not score_diag.empty else "",
            "score_date_max": str(score_diag["date"].max()) if not score_diag.empty else "",
            "score_dates_in_run_range_count": int(len(score_in_range)),
            "score_dates_outside_run_range_count": int(len(score_diag) - len(score_in_range)),
            "nav_trading_days_in_run_range_count": int(len(trading_days)),
            "effective_score_trading_day_count": int(len(effective_diag)),
            "nav_missing_count": int(len(score_nav_missing)),
            "nav_trading_days_without_score_count": int(
                len(diagnostics[diagnostics["run_trading_day"] & ~diagnostics["score_available"]])
            ),
        },
    }
    return diagnostics, summary


def add_trade_outcome_to_diagnostics(
    summary: dict[str, Any],
    results: list[DayResult],
) -> dict[str, Any]:
    """Add the direct no-trade diagnosis to a diagnostics summary."""
    n_trades = sum(len(r.trades) for r in results)
    date_coverage = summary["date_coverage"]
    effective = summary["effective_trigger_coverage"]
    cause = "trades_present"
    detail = "T backtest produced at least one trade."

    if n_trades == 0:
        if date_coverage["nav_trading_days_in_run_range_count"] == 0:
            cause = "no_nav_trading_days_in_run_range"
            detail = "run_t_trading had no NAV trading days in the requested date range."
        elif date_coverage["score_date_count"] == 0:
            cause = "no_scores"
            detail = "No lagged DCA execution scores were available for the bridge."
        elif date_coverage["score_dates_in_run_range_count"] == 0:
            cause = "score_dates_outside_run_range"
            detail = "Score dates did not overlap the run_t_trading date range."
        elif date_coverage["effective_score_trading_day_count"] == 0:
            cause = "score_nav_date_mismatch"
            detail = "Score dates inside the requested range did not match NAV trading dates."
        elif effective["buy_trigger_count"] == 0 and effective["sell_trigger_count"] > 0:
            cause = "no_entry_trigger_sell_only_empty_position"
            detail = "There were sell-score triggers but no low-score entry trigger, so an empty portfolio could not trade."
        elif effective["buy_trigger_count"] == 0:
            cause = "no_entry_trigger"
            detail = "No effective research_t_score was below the T buy threshold, so the empty portfolio never built a position."
        else:
            cause = "entry_trigger_present_but_no_trade"
            detail = "At least one effective entry trigger existed, but execution still produced no trade."

    summary["trade_outcome"] = {
        "n_days": int(len(results)),
        "n_trades": int(n_trades),
        "direct_cause": cause,
        "detail": detail,
    }
    return summary


def _annualized_return(total_return: float, n_days: int) -> float:
    """Annualize a research return using 252 trading days."""
    if n_days <= 0:
        return 0.0
    base = 1.0 + total_return
    return -1.0 if base <= 0 else float(base ** (252.0 / n_days) - 1.0)


def _summarize_result_metrics(
    results: list[DayResult],
    initial_cash: float,
) -> dict[str, Any]:
    """Return one consistent, research-only metric vocabulary for T results."""
    values = [float(day.portfolio_value) for day in results]
    trades = [trade for day in results for trade in day.trades]
    daily_returns = [float(day.daily_return) for day in results]

    if not values:
        return {
            "n_days": 0,
            "start_date": "",
            "end_date": "",
            "initial_cash": float(initial_cash),
            "final_value": float(initial_cash),
            "pnl": 0.0,
            "total_return": 0.0,
            "annualized_return": 0.0,
            "sharpe": 0.0,
            "calmar": 0.0,
            "max_drawdown": 0.0,
            "win_rate": 0.0,
            "positive_days": 0,
            "negative_days": 0,
            "flat_days": 0,
            "mean_exposure": 0.0,
            "mean_cash_ratio": 1.0,
            "exposure_days": 0,
            "position_days": 0,
            "total_trade_amount": 0.0,
            "turnover": 0.0,
            "total_cost": 0.0,
            "n_trades": 0,
            "buy_trades": 0,
            "sell_trades": 0,
        }

    final_value = values[-1]
    total_return = final_value / initial_cash - 1.0 if initial_cash else 0.0
    peak = values[0]
    drawdowns: list[float] = []
    for value in values:
        peak = max(peak, value)
        drawdowns.append(value / peak - 1.0 if peak else 0.0)
    max_drawdown = min(drawdowns)

    daily_std = (
        float(pd.Series(daily_returns, dtype=float).std(ddof=1))
        if len(daily_returns) > 1
        else 0.0
    )
    sharpe = (
        float(pd.Series(daily_returns, dtype=float).mean() / daily_std * (252.0 ** 0.5))
        if daily_std > 1e-12
        else 0.0
    )
    annualized = _annualized_return(total_return, len(values))

    exposure_ratios: list[float] = []
    cash_ratios: list[float] = []
    exposure_days = 0
    for day in results:
        invested = sum(
            float(getattr(position, "market_value", 0.0))
            for position in day.positions.values()
        )
        value = float(day.portfolio_value)
        exposure_ratios.append(invested / value if value > 0 else 0.0)
        cash_ratios.append(float(day.cash) / value if value > 0 else 1.0)
        if any(not position.is_empty for position in day.positions.values()):
            exposure_days += 1

    total_trade_amount = sum(abs(float(trade.amount)) for trade in trades)
    total_cost = sum(float(trade.cost) for trade in trades)
    positive_days = sum(ret > 0 for ret in daily_returns)
    negative_days = sum(ret < 0 for ret in daily_returns)

    return {
        "n_days": len(results),
        "start_date": results[0].date,
        "end_date": results[-1].date,
        "initial_cash": float(initial_cash),
        "final_value": final_value,
        "pnl": final_value - initial_cash,
        "total_return": total_return,
        "annualized_return": annualized,
        "sharpe": sharpe,
        "calmar": annualized / abs(max_drawdown) if abs(max_drawdown) > 1e-12 else 0.0,
        "max_drawdown": max_drawdown,
        "win_rate": positive_days / len(daily_returns) if daily_returns else 0.0,
        "positive_days": positive_days,
        "negative_days": negative_days,
        "flat_days": len(daily_returns) - positive_days - negative_days,
        "mean_exposure": sum(exposure_ratios) / len(exposure_ratios),
        "mean_cash_ratio": sum(cash_ratios) / len(cash_ratios),
        "exposure_days": exposure_days,
        "position_days": exposure_days,
        "total_trade_amount": total_trade_amount,
        "turnover": total_trade_amount / initial_cash if initial_cash else 0.0,
        "total_cost": total_cost,
        "n_trades": len(trades),
        "buy_trades": sum(trade.action == "buy" for trade in trades),
        "sell_trades": sum(trade.action == "sell" for trade in trades),
    }


def _metric_ranges(
    df: pd.DataFrame,
    columns: tuple[str, ...],
) -> dict[str, dict[str, float]]:
    """Return min/median/max ranges for comparable research-grid metrics."""
    ranges: dict[str, dict[str, float]] = {}
    for column in columns:
        if column not in df.columns:
            continue
        values = pd.to_numeric(df[column], errors="coerce").dropna()
        if values.empty:
            continue
        ranges[column] = {
            "min": float(values.min()),
            "median": float(values.median()),
            "max": float(values.max()),
        }
    return ranges


def summarize_grid_results(
    results: list[DayResult],
    diagnostics_summary: dict[str, Any],
    *,
    fund_code: str,
    date_range: tuple[str, str],
    initial_cash: float,
    t_buy_score: float,
    t_sell_score: float,
) -> dict[str, Any]:
    """Return one row for the research-only threshold grid."""
    metrics = _summarize_result_metrics(results, initial_cash)
    coverage = diagnostics_summary["effective_trigger_coverage"]
    outcome = diagnostics_summary["trade_outcome"]

    return {
        **_RESEARCH_SAFETY_METADATA,
        **metrics,
        "fund_code": fund_code,
        "start": date_range[0],
        "end": date_range[1],
        "t_buy_score": t_buy_score,
        "t_sell_score": t_sell_score,
        "score_count": coverage["score_count"],
        "buy_trigger_count": coverage["buy_trigger_count"],
        "buy_trigger_rate": coverage["buy_trigger_ratio"],
        "sell_trigger_count": coverage["sell_trigger_count"],
        "sell_trigger_rate": coverage["sell_trigger_ratio"],
        "no_trade_reason": "" if metrics["n_trades"] else outcome["direct_cause"],
        "diagnostic_reason": outcome["direct_cause"],
    }


def summarize_scale_sanity_results(
    results: list[DayResult],
    diagnostics_summary: dict[str, Any],
    *,
    fund_code: str,
    date_range: tuple[str, str],
    initial_cash: float,
    base_buy_amount: float,
    cost_bps: float,
    t_buy_score: float,
    t_sell_score: float,
) -> dict[str, Any]:
    """Return one row for the research-only scale sanity grid."""
    metrics = _summarize_result_metrics(results, initial_cash)
    outcome = diagnostics_summary.get("trade_outcome", {})
    no_trade_reason = "" if metrics["n_trades"] else str(outcome.get("direct_cause", ""))
    diagnostic_reason = str(
        outcome.get("direct_cause", "trades_present" if metrics["n_trades"] else "")
    )

    return {
        **_RESEARCH_SAFETY_METADATA,
        **metrics,
        "fund_code": fund_code,
        "start": date_range[0],
        "end": date_range[1],
        "cash": initial_cash,
        "buy_amount": base_buy_amount,
        "cost_bps": cost_bps,
        "buy_amount_to_cash_pct": base_buy_amount / initial_cash if initial_cash else 0.0,
        "t_buy_score": t_buy_score,
        "t_sell_score": t_sell_score,
        "return_per_trade": metrics["total_return"] / metrics["n_trades"]
        if metrics["n_trades"] and initial_cash
        else 0.0,
        "pnl_per_10k_cash": metrics["pnl"] / initial_cash * 10000.0 if initial_cash else 0.0,
        "no_trade_reason": no_trade_reason,
        "diagnostic_reason": diagnostic_reason,
    }


def summarize_scale_sanity_dataframe(df: pd.DataFrame) -> dict[str, Any]:
    """Summarize research-only scale/cost sensitivity diagnostics."""
    summary: dict[str, Any] = {
        **_RESEARCH_SAFETY_METADATA,
        "purpose": "scale_sanity_check_amount_size_and_cost_sensitivity",
        "legal_combinations": int(len(df)),
        "nonzero_trade_combinations": int((df["n_trades"] > 0).sum()) if not df.empty else 0,
        "zero_trade_combinations": int((df["n_trades"] == 0).sum()) if not df.empty else 0,
        "cost_sensitivity": [],
        "scale_sensitivity": [],
        "metric_ranges": {},
        "diagnostics": {
            "trade_count_varies_by_scale": False,
            "possible_min_buy_amount_nonlinearity": False,
            "possible_position_cap_nonlinearity": False,
        },
        "research_conclusion": {
            "production_candidate": False,
            "shadow_mode_candidate": False,
            "recommendation": "research_only",
        },
    }
    if df.empty:
        return summary

    summary["metric_ranges"] = _metric_ranges(
        df,
        (
            "total_return",
            "annualized_return",
            "sharpe",
            "calmar",
            "max_drawdown",
            "mean_exposure",
            "mean_cash_ratio",
            "turnover",
            "total_cost",
            "pnl_per_10k_cash",
        ),
    )

    threshold_cols = ["t_buy_score", "t_sell_score"]
    scale_cols = ["cash", "buy_amount", *threshold_cols]
    for keys, group in df.groupby(scale_cols, dropna=False):
        by_cost = group.sort_values("cost_bps")
        zero_cost = by_cost[by_cost["cost_bps"].eq(0)]
        base_return = float(zero_cost["total_return"].iloc[0]) if not zero_cost.empty else None
        base_pnl = float(zero_cost["pnl"].iloc[0]) if not zero_cost.empty else None
        for row in by_cost.to_dict("records"):
            summary["cost_sensitivity"].append(
                {
                    "cash": float(row["cash"]),
                    "buy_amount": float(row["buy_amount"]),
                    "t_buy_score": float(row["t_buy_score"]),
                    "t_sell_score": float(row["t_sell_score"]),
                    "cost_bps": float(row["cost_bps"]),
                    "total_return": float(row["total_return"]),
                    "pnl": float(row["pnl"]),
                    "total_cost": float(row["total_cost"]),
                    "return_delta_vs_0bps": (
                        float(row["total_return"]) - base_return if base_return is not None else None
                    ),
                    "pnl_delta_vs_0bps": float(row["pnl"]) - base_pnl if base_pnl is not None else None,
                }
            )

    for keys, group in df.groupby(["cost_bps", *threshold_cols], dropna=False):
        n_trade_counts = group.groupby(["cash", "buy_amount"], dropna=False)["n_trades"].first()
        pnl_per_10k = pd.to_numeric(group["pnl_per_10k_cash"], errors="coerce")
        summary["scale_sensitivity"].append(
            {
                "cost_bps": float(group["cost_bps"].iloc[0]),
                "t_buy_score": float(group["t_buy_score"].iloc[0]),
                "t_sell_score": float(group["t_sell_score"].iloc[0]),
                "unique_trade_counts": sorted(int(x) for x in group["n_trades"].dropna().unique()),
                "trade_count_varies": bool(n_trade_counts.nunique() > 1),
                "pnl_per_10k_cash_min": float(pnl_per_10k.min()) if not pnl_per_10k.empty else None,
                "pnl_per_10k_cash_max": float(pnl_per_10k.max()) if not pnl_per_10k.empty else None,
                "pnl_per_10k_cash_range": float(pnl_per_10k.max() - pnl_per_10k.min())
                if not pnl_per_10k.empty
                else None,
            }
        )

    trade_count_varies_by_scale = any(
        item["trade_count_varies"] for item in summary["scale_sensitivity"]
    )
    summary["diagnostics"]["trade_count_varies_by_scale"] = trade_count_varies_by_scale
    summary["diagnostics"]["possible_min_buy_amount_nonlinearity"] = bool(
        ((df["buy_amount"] <= 10.0) & (df["n_trades"].eq(0)) & (df["diagnostic_reason"].ne(""))).any()
    )
    summary["diagnostics"]["possible_position_cap_nonlinearity"] = bool(
        trade_count_varies_by_scale and not summary["diagnostics"]["possible_min_buy_amount_nonlinearity"]
    )
    return summary


def save_scale_sanity_outputs(
    out_dir: Path,
    fund_code: str,
    rows: list[dict[str, Any]],
) -> tuple[Path, Path, dict[str, Any]]:
    """Save scale sanity CSV and JSON summary."""
    out_dir.mkdir(parents=True, exist_ok=True)
    scale_path = out_dir / f"{fund_code}_scale_sanity.csv"
    scale_df = pd.DataFrame(rows)
    scale_df.to_csv(scale_path, index=False, encoding="utf-8-sig")

    summary = summarize_scale_sanity_dataframe(scale_df)
    summary["fund_code"] = fund_code
    summary_path = out_dir / f"{fund_code}_scale_sanity_summary.json"
    summary_path.write_text(
        json.dumps(_json_safe(summary), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return scale_path, summary_path, summary


def run_scale_sanity(
    scored: pd.DataFrame,
    fund_code: str,
    date_range: tuple[str, str],
    *,
    cash_grid: tuple[float, ...] = DEFAULT_CASH_GRID,
    buy_amount_grid: tuple[float, ...] = DEFAULT_BUY_AMOUNT_GRID,
    cost_bps_grid: tuple[float, ...] = DEFAULT_COST_BPS_GRID,
    scale_thresholds: tuple[tuple[float, float], ...] = DEFAULT_SCALE_THRESHOLDS,
    out_dir: Path | None = None,
) -> pd.DataFrame:
    """Run research-only scale/cost sanity checks over DCA->T outputs."""
    rows: list[dict[str, Any]] = []
    for combo in build_scale_sanity_grid(cash_grid, buy_amount_grid, cost_bps_grid, scale_thresholds):
        results, _, _, diagnostics_summary = run_research_bridge(
            scored,
            fund_code,
            date_range,
            initial_cash=combo["cash"],
            base_buy_amount=combo["buy_amount"],
            cost_bps=combo["cost_bps"],
            redeem_cost_bps=combo["cost_bps"],
            t_buy_score=combo["t_buy_score"],
            t_sell_score=combo["t_sell_score"],
            out_dir=None,
            diagnostics=True,
            return_diagnostics=True,
        )
        rows.append(
            summarize_scale_sanity_results(
                results,
                diagnostics_summary,
                fund_code=fund_code,
                date_range=date_range,
                initial_cash=combo["cash"],
                base_buy_amount=combo["buy_amount"],
                cost_bps=combo["cost_bps"],
                t_buy_score=combo["t_buy_score"],
                t_sell_score=combo["t_sell_score"],
            )
        )

    if out_dir is not None:
        save_scale_sanity_outputs(out_dir, fund_code, rows)
    return pd.DataFrame(rows)


def save_threshold_grid_outputs(
    out_dir: Path,
    fund_code: str,
    rows: list[dict[str, Any]],
) -> tuple[Path, Path]:
    """Save threshold grid CSV and JSON summary."""
    out_dir.mkdir(parents=True, exist_ok=True)
    grid_path = out_dir / f"{fund_code}_threshold_grid.csv"
    grid_df = pd.DataFrame(rows)
    grid_df.to_csv(grid_path, index=False, encoding="utf-8-sig")

    summary: dict[str, Any] = {
        **_RESEARCH_SAFETY_METADATA,
        "fund_code": fund_code,
        "legal_combinations": int(len(grid_df)),
        "nonzero_trade_combinations": int((grid_df["n_trades"] > 0).sum()) if not grid_df.empty else 0,
        "zero_trade_combinations": int((grid_df["n_trades"] == 0).sum()) if not grid_df.empty else 0,
        "metric_ranges": {},
    }
    if not grid_df.empty:
        summary["min_trade_count"] = int(grid_df["n_trades"].min())
        summary["max_trade_count"] = int(grid_df["n_trades"].max())
        summary["best_total_return"] = float(grid_df["total_return"].max())
        summary["worst_total_return"] = float(grid_df["total_return"].min())
        summary["metric_ranges"] = _metric_ranges(
            grid_df,
            (
                "total_return",
                "annualized_return",
                "sharpe",
                "calmar",
                "max_drawdown",
                "mean_exposure",
                "mean_cash_ratio",
                "turnover",
                "total_cost",
            ),
        )

    summary_path = out_dir / f"{fund_code}_threshold_grid_summary.json"
    summary_path.write_text(
        json.dumps(_json_safe(summary), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return grid_path, summary_path


def run_threshold_grid(
    scored: pd.DataFrame,
    fund_code: str,
    date_range: tuple[str, str],
    *,
    initial_cash: float = 100000.0,
    base_buy_amount: float = 10.0,
    buy_grid: tuple[float, ...] = DEFAULT_BUY_GRID,
    sell_grid: tuple[float, ...] = DEFAULT_SELL_GRID,
    out_dir: Path | None = None,
) -> pd.DataFrame:
    """Run a research-only threshold grid over transformed DCA->T scores."""
    rows: list[dict[str, Any]] = []
    for t_buy_score, t_sell_score in build_threshold_grid(buy_grid, sell_grid):
        results, _, _, diagnostics_summary = run_research_bridge(
            scored,
            fund_code,
            date_range,
            initial_cash=initial_cash,
            base_buy_amount=base_buy_amount,
            t_buy_score=t_buy_score,
            t_sell_score=t_sell_score,
            out_dir=None,
            diagnostics=True,
            return_diagnostics=True,
        )
        rows.append(
            summarize_grid_results(
                results,
                diagnostics_summary,
                fund_code=fund_code,
                date_range=date_range,
                initial_cash=initial_cash,
                t_buy_score=t_buy_score,
                t_sell_score=t_sell_score,
            )
        )

    if out_dir is not None:
        save_threshold_grid_outputs(out_dir, fund_code, rows)
    return pd.DataFrame(rows)


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        return value.item()
    return value


def save_diagnostics_outputs(
    out_dir: Path,
    fund_code: str,
    diagnostics: pd.DataFrame,
    summary: dict[str, Any],
) -> tuple[Path, Path]:
    """Save research-only diagnostics CSV and JSON summary."""
    out_dir.mkdir(parents=True, exist_ok=True)
    diagnostics_path = out_dir / f"{fund_code}_dca_t_bridge_diagnostics.csv"
    diagnostics.to_csv(diagnostics_path, index=False, encoding="utf-8-sig")

    summary_path = out_dir / f"{fund_code}_dca_t_bridge_diagnostics_summary.json"
    summary_path.write_text(
        json.dumps(_json_safe(summary), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return diagnostics_path, summary_path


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
    """Return a complete, research-only summary for the T backtest."""
    metrics = _summarize_result_metrics(results, initial_cash)
    return pd.DataFrame(
        [
            {
                **_RESEARCH_SAFETY_METADATA,
                **metrics,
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
    t_buy_score: float = DEFAULT_T_BUY_SCORE,
    t_sell_score: float = DEFAULT_T_SELL_SCORE,
    cost_bps: float = 20.0,
    redeem_cost_bps: float | None = None,
    out_dir: Path | None = None,
    diagnostics: bool = True,
    return_diagnostics: bool = False,
) -> tuple[list[DayResult], dict[str, dict[str, float]]] | tuple[
    list[DayResult],
    dict[str, dict[str, float]],
    pd.DataFrame,
    dict[str, Any],
]:
    """Run the offline DCA execution score -> research T score -> T backtest bridge."""
    research_t_scores = build_research_t_scores_from_scored(scored, fund_code)
    run_kwargs: dict[str, Any] = {
        "base_buy_amount": base_buy_amount,
        "t_buy_score": t_buy_score,
        "t_sell_score": t_sell_score,
        "cost_bps": cost_bps,
        "t_scores": research_t_scores,
    }
    if redeem_cost_bps is not None:
        run_kwargs["redeem_cost_bps"] = redeem_cost_bps
    results = run_t_trading(
        [fund_code],
        date_range,
        initial_cash=initial_cash,
        **run_kwargs,
    )
    diagnostics_df = pd.DataFrame()
    diagnostics_summary: dict[str, Any] = {}
    if diagnostics:
        diagnostics_df, diagnostics_summary = build_research_t_score_diagnostics(
            scored,
            fund_code,
            date_range,
            t_buy_score=t_buy_score,
            t_sell_score=t_sell_score,
        )
        diagnostics_summary = add_trade_outcome_to_diagnostics(diagnostics_summary, results)
    if out_dir is not None:
        save_research_outputs(out_dir, fund_code, scored, research_t_scores, results, initial_cash)
        if diagnostics:
            save_diagnostics_outputs(out_dir, fund_code, diagnostics_df, diagnostics_summary)
    if return_diagnostics:
        return results, research_t_scores, diagnostics_df, diagnostics_summary
    return results, research_t_scores


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Research-only DCA execution score to T score bridge")
    parser.add_argument("--daily-suggestion", required=True, help="Existing *_daily_suggestion.csv with lagged execution_score")
    parser.add_argument("--fund", required=True, help="Fund code")
    parser.add_argument("--start", required=True, help="Backtest start date YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="Backtest end date YYYY-MM-DD")
    parser.add_argument("--cash", type=float, default=100000.0, help="Initial cash")
    parser.add_argument("--buy-amount", type=float, default=10.0, help="T base buy amount")
    parser.add_argument("--t-buy-score", type=float, default=DEFAULT_T_BUY_SCORE, help="T buy trigger threshold")
    parser.add_argument("--t-sell-score", type=float, default=DEFAULT_T_SELL_SCORE, help="T sell trigger threshold")
    parser.add_argument("--grid", action="store_true", help="Run research-only T threshold grid")
    parser.add_argument("--scale-sanity", action="store_true", help="Run research-only scale/cost sanity grid")
    parser.add_argument(
        "--buy-grid",
        default=",".join(f"{x:g}" for x in DEFAULT_BUY_GRID),
        help="Comma-separated T buy thresholds for --grid",
    )
    parser.add_argument(
        "--sell-grid",
        default=",".join(f"{x:g}" for x in DEFAULT_SELL_GRID),
        help="Comma-separated T sell thresholds for --grid",
    )
    parser.add_argument(
        "--cash-grid",
        default=",".join(f"{x:g}" for x in DEFAULT_CASH_GRID),
        help="Comma-separated initial cash values for --scale-sanity",
    )
    parser.add_argument(
        "--buy-amount-grid",
        default=",".join(f"{x:g}" for x in DEFAULT_BUY_AMOUNT_GRID),
        help="Comma-separated base buy amounts for --scale-sanity",
    )
    parser.add_argument(
        "--cost-bps-grid",
        default=",".join(f"{x:g}" for x in DEFAULT_COST_BPS_GRID),
        help="Comma-separated buy/sell cost bps values for --scale-sanity",
    )
    parser.add_argument(
        "--scale-thresholds",
        default=",".join(f"{buy:g}:{sell:g}" for buy, sell in DEFAULT_SCALE_THRESHOLDS),
        help="Comma-separated BUY:SELL T threshold pairs for --scale-sanity",
    )
    parser.add_argument(
        "--diagnostics",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Write research-only trigger diagnostics (enabled by default)",
    )
    parser.add_argument("--out-dir", default=str(DEFAULT_RESEARCH_DIR), help="Research-only output directory")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    scored = load_daily_suggestion(Path(args.daily_suggestion), args.fund)
    if args.scale_sanity:
        scale = run_scale_sanity(
            scored,
            args.fund,
            (args.start, args.end),
            cash_grid=parse_float_grid(args.cash_grid, label="cash grid"),
            buy_amount_grid=parse_float_grid(args.buy_amount_grid, label="buy amount grid"),
            cost_bps_grid=parse_float_grid(args.cost_bps_grid, label="cost bps grid"),
            scale_thresholds=parse_threshold_pairs(args.scale_thresholds),
            out_dir=Path(args.out_dir),
        )
        print("research-only DCA->T scale sanity complete")
        print(f"scale_path={Path(args.out_dir) / f'{args.fund}_scale_sanity.csv'}")
        print(f"summary_path={Path(args.out_dir) / f'{args.fund}_scale_sanity_summary.json'}")
        print(f"legal_combinations={len(scale)}")
        if not scale.empty:
            print(f"nonzero_trade_combinations={int((scale['n_trades'] > 0).sum())}")
            print(
                scale[
                    [
                        "cash",
                        "buy_amount",
                        "cost_bps",
                        "t_buy_score",
                        "t_sell_score",
                        "n_trades",
                        "total_return",
                        "annualized_return",
                        "sharpe",
                        "calmar",
                        "mean_exposure",
                        "mean_cash_ratio",
                        "pnl_per_10k_cash",
                        "total_cost",
                        "turnover",
                    ]
                ].to_string(index=False)
            )
        return

    if args.grid:
        grid = run_threshold_grid(
            scored,
            args.fund,
            (args.start, args.end),
            initial_cash=args.cash,
            base_buy_amount=args.buy_amount,
            buy_grid=parse_score_grid(args.buy_grid),
            sell_grid=parse_score_grid(args.sell_grid),
            out_dir=Path(args.out_dir),
        )
        print("research-only DCA->T threshold grid complete")
        print(f"grid_path={Path(args.out_dir) / f'{args.fund}_threshold_grid.csv'}")
        print(f"legal_combinations={len(grid)}")
        if not grid.empty:
            nonzero = grid[grid["n_trades"] > 0]
            print(f"nonzero_trade_combinations={len(nonzero)}")
            if not nonzero.empty:
                print(
                    nonzero[
                        [
                            "t_buy_score",
                            "t_sell_score",
                            "n_trades",
                            "buy_trades",
                            "sell_trades",
                            "total_return",
                            "annualized_return",
                            "sharpe",
                            "calmar",
                            "max_drawdown",
                            "mean_exposure",
                            "mean_cash_ratio",
                            "total_cost",
                            "turnover",
                        ]
                    ].to_string(index=False)
                )
        return

    results, _ = run_research_bridge(
        scored,
        args.fund,
        (args.start, args.end),
        initial_cash=args.cash,
        base_buy_amount=args.buy_amount,
        t_buy_score=args.t_buy_score,
        t_sell_score=args.t_sell_score,
        cost_bps=20.0,
        out_dir=Path(args.out_dir),
        diagnostics=args.diagnostics,
    )
    summary = summarize_results(results, args.cash)
    print("research-only DCA->T bridge complete")
    print(summary.to_string(index=False))
    if args.diagnostics:
        diagnostics, diagnostics_summary = build_research_t_score_diagnostics(
            scored,
            args.fund,
            (args.start, args.end),
            t_buy_score=args.t_buy_score,
            t_sell_score=args.t_sell_score,
        )
        diagnostics_summary = add_trade_outcome_to_diagnostics(diagnostics_summary, results)
        dist = diagnostics_summary["effective_research_t_score_distribution"]
        coverage = diagnostics_summary["effective_trigger_coverage"]
        outcome = diagnostics_summary["trade_outcome"]
        print(f"diagnostics_dir={Path(args.out_dir)}")
        print(
            "effective_score_distribution "
            f"count={dist['count']} min={dist['min']} p10={dist['p10']} p25={dist['p25']} "
            f"median={dist['median']} p75={dist['p75']} p90={dist['p90']} max={dist['max']} "
            f"mean={dist['mean']} std={dist['std']}"
        )
        print(
            "effective_trigger_coverage "
            f"buy={coverage['buy_trigger_count']}/{coverage['score_count']} "
            f"({coverage['buy_trigger_ratio']:.2%}) "
            f"sell={coverage['sell_trigger_count']}/{coverage['score_count']} "
            f"({coverage['sell_trigger_ratio']:.2%})"
        )
        print(f"direct_cause={outcome['direct_cause']}: {outcome['detail']}")


if __name__ == "__main__":
    main()
