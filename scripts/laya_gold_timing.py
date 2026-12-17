"""Research-only Laya gold timing system with a frozen chronological holdout.

The module separates policy fitting from test evaluation:

* fit: uses reports and prices ending 2024-12-31 only;
* evaluate: loads the frozen policy and evaluates 2025-01-02..2026-11-27;
* recommend: turns the latest available signal into an actionable order amount.

Reports have date-only timestamps. A same-day report is therefore treated as
unavailable until the next calendar day. Decisions are made after Friday's
close and execute at the next available trading-day close.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
PREDICTIONS = ROOT / "reports/laya_gold_timing/base_laya_predictions.jsonl"
PRICES = ROOT / "data/research/etf_global_hfq_2019_2026/close.csv"
OUTPUT = ROOT / "reports/laya_gold_timing"
POLICY_PATH = OUTPUT / "policy.json"

TRAIN_START = pd.Timestamp("2023-01-03")
TRAIN_END = pd.Timestamp("2024-12-31")
TEST_START = pd.Timestamp("2025-01-02")
TEST_END = pd.Timestamp("2026-11-27")

GOLD_RE = re.compile(r"黄金|金价|贵金属|COMEX|伦敦金", re.I)
EXCLUDE_RE = re.compile(r"黄金珠宝|黄金窗口|黄金发展期|黄金期|黄金十年|黄金坑|金九")


@dataclass(frozen=True)
class TimingPolicy:
    lookback_days: int
    min_reports: int
    risk_weight: float
    threshold: float
    invert_signal: bool
    max_gold_weight: float = 0.15
    rebalance_band: float = 0.05
    buy_fee: float = 0.0006
    sell_fee: float = 0.0010
    min_trade_amount: float = 100.0
    decision_weekday: int = 4

    def __post_init__(self) -> None:
        if self.lookback_days <= 0 or self.min_reports <= 0:
            raise ValueError("lookback_days and min_reports must be positive")
        if self.risk_weight < 0:
            raise ValueError("risk_weight cannot be negative")
        if not 0 <= self.max_gold_weight <= 1 or not 0 <= self.rebalance_band <= 1:
            raise ValueError("weights and bands must be in [0, 1]")
        if min(self.buy_fee, self.sell_fee, self.min_trade_amount) < 0:
            raise ValueError("fees and minimum trade amount cannot be negative")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_reports(
    path: Path = PREDICTIONS, until: pd.Timestamp | None = None
) -> pd.DataFrame:
    if not path.is_file():
        raise FileNotFoundError(
            f"missing frozen Laya predictions: {path}; "
            "regenerate them with the base-Laya inference entrypoint"
        )
    rows: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            title = str(value.get("title") or "")
            if not GOLD_RE.search(title) or EXCLUDE_RE.search(title):
                continue
            published = pd.Timestamp(value["published_at"]).normalize()
            if until is not None and published > until:
                continue
            predicted = value.get("predicted") or {}
            probabilities = predicted.get("trend_probabilities") or {}
            required = ("改善", "持平", "恶化")
            if any(label not in probabilities for label in required):
                raise ValueError(f"invalid trend probabilities at line {line_number}")
            bull = float(probabilities["改善"]) - float(probabilities["恶化"])
            risk = float(predicted["risk_true_probability"])
            evidence = float(predicted["evidence_raw_score"])
            if not all(np.isfinite([bull, risk, evidence])):
                raise ValueError(f"non-finite Laya features at line {line_number}")
            rows.append(
                {
                    "report_id": str(value["report_id"]),
                    "published_at": published,
                    "title": title,
                    "sw_name": value.get("sw_name"),
                    "bull_score": bull,
                    "risk_probability": min(max(risk, 0.0), 1.0),
                    "evidence_score": min(max(evidence, 1.0), 5.0),
                }
            )
    result = pd.DataFrame(rows)
    if result.empty:
        raise ValueError(f"no gold-related reports found in {path}")
    result = result.drop_duplicates("report_id").sort_values("published_at")
    return result.reset_index(drop=True)


def load_prices(path: Path = PRICES) -> pd.DataFrame:
    frame = pd.read_csv(path, index_col="date", parse_dates=True)
    required = ["518880", "511010"]
    missing = [column for column in required if column not in frame]
    if missing:
        raise ValueError(f"missing price columns: {missing}")
    result = frame[required].rename(
        columns={"518880": "gold_price", "511010": "safe_price"}
    )
    result = result.apply(pd.to_numeric, errors="raise").sort_index()
    if result.empty or not result.index.is_monotonic_increasing:
        raise ValueError("price calendar must be non-empty and increasing")
    if result.isna().any().any() or (result <= 0).any().any():
        raise ValueError("prices must be complete and positive")
    return result


def build_signal_frame(
    reports: pd.DataFrame,
    prices: pd.DataFrame,
    policy: TimingPolicy,
) -> pd.DataFrame:
    """Build a causal daily signal using only reports visible before each close."""
    report_dates = reports["published_at"].to_numpy(dtype="datetime64[ns]")
    bull = reports["bull_score"].to_numpy(dtype=float)
    risk = reports["risk_probability"].to_numpy(dtype=float)
    evidence = reports["evidence_score"].to_numpy(dtype=float)
    scores: list[float] = []
    risks: list[float] = []
    counts: list[int] = []
    stale_days: list[int] = []
    for date in prices.index:
        age_days = (np.datetime64(date, "ns") - report_dates) / np.timedelta64(1, "D")
        available = (age_days > 0) & (age_days <= policy.lookback_days)
        count = int(available.sum())
        counts.append(count)
        if not count:
            scores.append(float("nan"))
            risks.append(float("nan"))
            stale_days.append(-1)
            continue
        decay = np.exp(-age_days[available] / max(policy.lookback_days / 2.0, 1.0))
        weights = decay * evidence[available]
        sentiment = float(np.average(bull[available], weights=weights))
        weighted_risk = float(np.average(risk[available], weights=weights))
        raw = sentiment - policy.risk_weight * weighted_risk
        scores.append(-raw if policy.invert_signal else raw)
        risks.append(weighted_risk)
        stale_days.append(int(np.min(age_days[available])))
    result = prices.copy()
    result["lookback_report_count"] = counts
    result["risk_probability"] = risks
    result["timing_score"] = scores
    result["last_report_age_days"] = stale_days
    result["support"] = result["lookback_report_count"].ge(policy.min_reports) & result[
        "timing_score"
    ].ge(policy.threshold)
    return result


def _execution_map(
    frame: pd.DataFrame,
    start: pd.Timestamp,
    end: pd.Timestamp,
    weekday: int,
) -> dict[int, dict[str, Any]]:
    decisions: dict[int, dict[str, Any]] = {}
    eligible = np.flatnonzero(
        (frame.index >= start)
        & (frame.index <= end)
        & (frame.index.dayofweek == weekday)
    )
    for location in eligible:
        execution = int(location + 1)
        if execution >= len(frame) or frame.index[execution] > end:
            continue
        source = frame.iloc[int(location)]
        decisions[execution] = {
            "signal_date": frame.index[int(location)],
            "execution_date": frame.index[execution],
            "timing_score": source["timing_score"],
            "support": bool(source["support"]),
            "report_count": int(source["lookback_report_count"]),
        }
    return decisions


def run_policy(
    frame: pd.DataFrame,
    policy: TimingPolicy,
    start: pd.Timestamp,
    end: pd.Timestamp,
    initial_cash: float = 10_000.0,
    max_gold_weight: float | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Run next-day-close execution for a long-gold/otherwise-safe portfolio."""
    if initial_cash <= 0:
        raise ValueError("initial_cash must be positive")
    target_max = (
        policy.max_gold_weight if max_gold_weight is None else float(max_gold_weight)
    )
    if not 0 <= target_max <= 1:
        raise ValueError("max_gold_weight must be in [0, 1]")
    indices = np.flatnonzero((frame.index >= start) & (frame.index <= end))
    if not len(indices):
        raise ValueError("empty backtest range")
    first_location = int(indices[0])
    last_location = int(indices[-1])
    decisions = _execution_map(frame, start, end, policy.decision_weekday)
    safe_units = initial_cash / float(frame["safe_price"].iloc[first_location])
    gold_units = 0.0
    entry_price: float | None = None
    entry_date: pd.Timestamp | None = None
    ledger: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []
    decisions_log: list[dict[str, Any]] = []
    for location in range(first_location, last_location + 1):
        date = frame.index[location]
        gold_price = float(frame["gold_price"].iloc[location])
        safe_price = float(frame["safe_price"].iloc[location])
        decision = decisions.get(location)
        if decision is not None:
            safe_units_before = safe_units
            gold_units_before = gold_units
            portfolio_value = safe_units * safe_price + gold_units * gold_price
            gold_value = gold_units * gold_price
            target_weight = target_max if decision["support"] else 0.0
            target_value = portfolio_value * target_weight
            current_weight = gold_value / portfolio_value
            delta = target_value - gold_value
            action = "HOLD"
            reason = "signal_hold"
            traded_amount = 0.0
            fee = 0.0
            if decision["support"]:
                if abs(current_weight - target_weight) > policy.rebalance_band:
                    minimum = max(
                        policy.min_trade_amount,
                        portfolio_value * policy.rebalance_band,
                    )
                    if delta > minimum:
                        available = safe_units * safe_price
                        traded_amount = min(delta, available / (1.0 + policy.buy_fee))
                        if gold_units == 0.0:
                            entry_price = gold_price
                            entry_date = date
                        gold_units += traded_amount / gold_price
                        fee = traded_amount * policy.buy_fee
                        safe_units -= (traded_amount + fee) / safe_price
                        action = "BUY"
                        reason = "signal_entry"
                    elif delta < -minimum and gold_units > 0:
                        traded_amount = min(-delta, gold_units * gold_price)
                        fee = traded_amount * policy.sell_fee
                        safe_units += (traded_amount - fee) / safe_price
                        gold_units -= traded_amount / gold_price
                        action = "SELL"
                        reason = "rebalance_trim"
            elif gold_units > 0:
                traded_amount = gold_units * gold_price
                gain = gold_price / entry_price - 1.0 if entry_price else 0.0
                fee = traded_amount * policy.sell_fee
                safe_units += (traded_amount - fee) / safe_price
                gold_units = 0.0
                action = "SELL"
                reason = "take_profit" if gain > 0 else "defensive_exit"
                trades.append(
                    {
                        "entry_date": entry_date,
                        "exit_date": date,
                        "amount": traded_amount,
                        "fee": fee,
                        "return_at_exit": gain,
                        "reason": reason,
                    }
                )
                entry_price = None
                entry_date = None
            if action == "BUY":
                trades.append(
                    {
                        "entry_date": date,
                        "exit_date": pd.NaT,
                        "amount": traded_amount,
                        "fee": fee,
                        "return_at_exit": np.nan,
                        "reason": reason,
                    }
                )
            decisions_log.append(
                {
                    **decision,
                    "portfolio_value": portfolio_value,
                    "safe_value_before": portfolio_value - gold_value,
                    "safe_units_before": safe_units_before,
                    "gold_units_before": gold_units_before,
                    "gold_value_before": gold_value,
                    "target_value": target_value,
                    "safe_value_after": safe_units * safe_price,
                    "gold_value_after": gold_units * gold_price,
                    "safe_units_after": safe_units,
                    "gold_units_after": gold_units,
                    "action": action,
                    "trade_amount": traded_amount,
                    "buy_amount": traded_amount if action == "BUY" else 0.0,
                    "sell_amount": traded_amount if action == "SELL" else 0.0,
                    "fee": fee,
                    "reason": reason,
                }
            )
        nav = safe_units * safe_price + gold_units * gold_price
        ledger.append(
            {
                "date": date,
                "nav": nav,
                "gold_value": gold_units * gold_price,
                "gold_weight": (gold_units * gold_price) / nav,
                "support": bool(frame["support"].iloc[location]),
                "timing_score": float(frame["timing_score"].iloc[location])
                if pd.notna(frame["timing_score"].iloc[location])
                else np.nan,
            }
        )
    return (
        pd.DataFrame(ledger).set_index("date"),
        pd.DataFrame(trades),
        pd.DataFrame(decisions_log),
    )


def performance(ledger: pd.DataFrame) -> dict[str, float | int]:
    nav = ledger["nav"].astype(float)
    daily = nav.pct_change().dropna()
    total = float(nav.iloc[-1] / nav.iloc[0] - 1.0)
    years = len(nav) / 252.0
    annual = float((1.0 + total) ** (1.0 / years) - 1.0)
    std = float(daily.std(ddof=1))
    drawdown = float((nav / nav.cummax() - 1.0).min())
    return {
        "total_return": total,
        "annualized_return": annual,
        "annualized_log_growth": float(np.log1p(daily).mean() * 252.0),
        "annualized_volatility": std * math.sqrt(252.0),
        "sharpe": float(daily.mean() / std * math.sqrt(252.0)) if std else 0.0,
        "max_drawdown": drawdown,
        "calmar": annual / abs(drawdown) if drawdown < 0 else None,
        "average_gold_weight": float(ledger["gold_weight"].mean()),
    }


def year_returns(ledger: pd.DataFrame) -> dict[str, float]:
    result: dict[str, float] = {}
    for year in sorted(set(ledger.index.year)):
        part = ledger.loc[ledger.index.year == year]
        location = ledger.index.get_loc(part.index[0])
        prior = (
            float(ledger["nav"].iloc[location - 1])
            if location
            else float(part["nav"].iloc[0])
        )
        result[str(year)] = float(part["nav"].iloc[-1] / prior - 1.0)
    return result


def _train_only(
    reports: pd.DataFrame, prices: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    return (
        reports.loc[reports["published_at"] <= TRAIN_END].copy().reset_index(drop=True),
        prices.loc[:TRAIN_END].copy(),
    )


def fit_policy(
    reports: pd.DataFrame,
    prices: pd.DataFrame,
    initial_cash: float = 10_000.0,
) -> tuple[TimingPolicy, pd.DataFrame]:
    """Select parameters using training-period compound growth only."""
    train_reports, train_prices = _train_only(reports, prices)
    records: list[dict[str, Any]] = []
    cache: dict[tuple[int, int, float], pd.DataFrame] = {}
    for lookback in (30, 60, 90):
        for min_reports in (1, 2):
            for risk_weight in (0.0, 0.5, 1.0):
                key = (lookback, min_reports, risk_weight)
                candidate_policy = TimingPolicy(
                    lookback_days=lookback,
                    min_reports=min_reports,
                    risk_weight=risk_weight,
                    threshold=0.0,
                    invert_signal=False,
                    max_gold_weight=0.15,
                )
                cache[key] = build_signal_frame(
                    train_reports, train_prices, candidate_policy
                )
                frame = cache[key]
                for threshold in (0.0, 0.05, 0.10, 0.15):
                    for invert in (False, True):
                        policy = replace(
                            candidate_policy,
                            threshold=threshold,
                            invert_signal=invert,
                        )
                        ledger, trades, decisions = run_policy(
                            frame,
                            policy,
                            TRAIN_START,
                            TRAIN_END,
                            initial_cash=initial_cash,
                        )
                        result = performance(ledger)
                        years = year_returns(ledger)
                        buy_count = int((decisions["action"] == "BUY").sum())
                        sell_count = int((decisions["action"] == "SELL").sum())
                        records.append(
                            {
                                **asdict(policy),
                                **result,
                                **{
                                    f"return_{year}": value
                                    for year, value in years.items()
                                },
                                "trade_count": len(trades),
                                "buy_count": buy_count,
                                "sell_count": sell_count,
                                "train_start": TRAIN_START.date().isoformat(),
                                "train_end": TRAIN_END.date().isoformat(),
                            }
                        )
    grid = pd.DataFrame(records)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    grid.to_csv(OUTPUT / "training_grid.csv", index=False, encoding="utf-8")
    stable = grid[
        (grid["return_2023"] > 0)
        & (grid["return_2024"] > 0)
        & (grid["buy_count"] > 0)
        & (grid["sell_count"] > 0)
    ].copy()
    if stable.empty:
        raise ValueError("training did not produce an actionable positive policy")
    stable = stable.sort_values(
        ["annualized_log_growth", "max_drawdown", "trade_count"],
        ascending=[False, False, True],
    )
    selected = stable.iloc[0]
    policy = TimingPolicy(
        lookback_days=int(selected["lookback_days"]),
        min_reports=int(selected["min_reports"]),
        risk_weight=float(selected["risk_weight"]),
        threshold=float(selected["threshold"]),
        invert_signal=bool(selected["invert_signal"]),
        max_gold_weight=float(selected["max_gold_weight"]),
        rebalance_band=float(selected["rebalance_band"]),
        buy_fee=float(selected["buy_fee"]),
        sell_fee=float(selected["sell_fee"]),
        min_trade_amount=float(selected["min_trade_amount"]),
        decision_weekday=int(selected["decision_weekday"]),
    )
    return policy, grid


def recommendation(
    frame: pd.DataFrame,
    policy: TimingPolicy,
    portfolio_value: float,
    gold_value: float,
    current_gold_price: float | None = None,
    entry_price: float | None = None,
) -> dict[str, Any]:
    """Return an amount-bearing recommendation from the last signal row."""
    if portfolio_value <= 0 or gold_value < 0 or gold_value > portfolio_value + 1e-9:
        raise ValueError("invalid portfolio values")
    row = frame.iloc[-1]
    support = bool(row["support"])
    target_weight = policy.max_gold_weight if support else 0.0
    target_value = portfolio_value * target_weight
    delta = target_value - gold_value
    if (
        support
        and abs(gold_value / portfolio_value - target_weight) > policy.rebalance_band
    ):
        action = "BUY" if delta > 0 else "SELL"
        reason = "signal_entry" if delta > 0 else "rebalance_trim"
    elif not support and gold_value > 0:
        action = "SELL"
        reason = (
            "take_profit"
            if current_gold_price is not None
            and entry_price is not None
            and current_gold_price > entry_price
            else "defensive_exit"
        )
    else:
        action = "HOLD"
        reason = "no_action"
    amount = abs(delta) if action in {"BUY", "SELL"} else 0.0
    if action == "BUY" and amount < policy.min_trade_amount:
        action = "HOLD"
        reason = "below_minimum_trade"
        amount = 0.0
    return {
        "signal_date": frame.index[-1].date().isoformat(),
        "execution": "next available trading-day close",
        "action": action,
        "amount": round(amount, 2),
        "buy_amount": round(amount, 2) if action == "BUY" else 0.0,
        "sell_amount": round(amount, 2) if action == "SELL" else 0.0,
        "target_value": round(target_value, 2),
        "current_gold_value": round(gold_value, 2),
        "target_weight": target_weight,
        "timing_score": None
        if pd.isna(row["timing_score"])
        else round(float(row["timing_score"]), 6),
        "support": support,
        "reason": reason,
        "take_profit_rule": (
            "on a scheduled signal date, timing_score below threshold closes the "
            "gold sleeve at next trading-day close; label take_profit when the "
            "sale price is above entry price, otherwise defensive_exit"
        ),
    }


def _write_policy(
    policy: TimingPolicy, grid: pd.DataFrame, reports: pd.DataFrame
) -> None:
    OUTPUT.mkdir(parents=True, exist_ok=True)
    selected = asdict(policy)
    payload = {
        "schema": "laya-gold-timing-policy-v1",
        "research_only": True,
        "trade_execution": False,
        "status": "frozen",
        "train_start": TRAIN_START.date().isoformat(),
        "train_end": TRAIN_END.date().isoformat(),
        "test_start": TEST_START.date().isoformat(),
        "test_end": TEST_END.date().isoformat(),
        "objective": "maximize annualized mean log(1+r) after costs",
        "selection_rule": "positive 2023/2024 returns, then maximum log growth",
        "parameter_trials": len(grid),
        "policy": selected,
        "sources": {
            "laya_predictions": str(PREDICTIONS.relative_to(ROOT)),
            "laya_predictions_sha256": sha256(PREDICTIONS),
            "prices": str(PRICES.relative_to(ROOT)),
            "prices_sha256": sha256(PRICES),
        },
        "causality": {
            "same_day_report_visible": False,
            "decision": "Friday close",
            "execution": "next available trading-day close",
            "test_data_used_for_fit": False,
        },
        "train_report_count": int(len(reports)),
    }
    POLICY_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    grid.to_csv(OUTPUT / "training_grid.csv", index=False, encoding="utf-8")


def load_policy(path: Path = POLICY_PATH) -> TimingPolicy:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("status") != "frozen":
        raise ValueError("policy is not frozen")
    return TimingPolicy(**payload["policy"])


def _static_portfolio(
    frame: pd.DataFrame,
    start: pd.Timestamp,
    end: pd.Timestamp,
    gold_weight: float,
    cash: float,
) -> pd.DataFrame:
    part = frame.loc[start:end]
    gold_value = cash * gold_weight
    safe_value = cash - gold_value
    gold_units = gold_value / float(part["gold_price"].iloc[0])
    safe_units = safe_value / float(part["safe_price"].iloc[0])
    value = gold_units * part["gold_price"] + safe_units * part["safe_price"]
    return pd.DataFrame({"nav": value, "gold_weight": gold_weight}, index=part.index)


def evaluate() -> dict[str, Any]:
    policy = load_policy()
    reports = load_reports()
    prices = load_prices()
    frame = build_signal_frame(reports, prices, policy)
    train_ledger, train_trades, train_decisions = run_policy(
        frame, policy, TRAIN_START, TRAIN_END
    )
    test_ledger, test_trades, test_decisions = run_policy(
        frame, policy, TEST_START, TEST_END
    )
    sleeve_policy = replace(policy, max_gold_weight=1.0)
    _, sleeve_trades, _ = run_policy(
        frame,
        sleeve_policy,
        TEST_START,
        TEST_END,
        initial_cash=10_000.0,
        max_gold_weight=1.0,
    )
    sleeve_metrics = performance(
        run_policy(
            frame,
            sleeve_policy,
            TEST_START,
            TEST_END,
            initial_cash=10_000.0,
            max_gold_weight=1.0,
        )[0]
    )
    cases = {
        "laya_15pct": {
            **performance(test_ledger),
            "trade_count": len(test_trades),
            "yearly": year_returns(test_ledger),
        },
        "laya_full_sleeve": {**sleeve_metrics, "trade_count": len(sleeve_trades)},
        "gold_buy_hold": performance(
            _static_portfolio(frame, TEST_START, TEST_END, 1.0, 10_000)
        ),
        "bond_buy_hold": performance(
            _static_portfolio(frame, TEST_START, TEST_END, 0.0, 10_000)
        ),
        "static_gold_15pct": performance(
            _static_portfolio(frame, TEST_START, TEST_END, 0.15, 10_000)
        ),
    }
    train_ids = set(reports.loc[reports["published_at"] <= TRAIN_END, "report_id"])
    test_ids = set(
        reports.loc[
            (reports["published_at"] >= TEST_START)
            & (reports["published_at"] <= TEST_END),
            "report_id",
        ]
    )
    manifest = {
        "schema": "laya-gold-timing-split-manifest-v1",
        "train_start": TRAIN_START.date().isoformat(),
        "train_end": TRAIN_END.date().isoformat(),
        "test_start": TEST_START.date().isoformat(),
        "test_end": TEST_END.date().isoformat(),
        "train_report_count": len(train_ids),
        "test_report_count": len(test_ids),
        "report_id_overlap": len(train_ids & test_ids),
        "policy_sha256": sha256(POLICY_PATH),
        "prediction_sha256": sha256(PREDICTIONS),
        "price_sha256": sha256(PRICES),
        "test_used_for_fit": False,
        "same_day_report_allowed": False,
        "execution_lag": "next trading-day close",
    }
    if manifest["report_id_overlap"] != 0:
        raise ValueError("train/test report overlap detected")
    result = {
        "schema": "laya-gold-timing-evaluation-v1",
        "status": "verified",
        "research_only": True,
        "trade_execution": False,
        "policy": asdict(policy),
        "train": {
            **performance(train_ledger),
            "trade_count": len(train_trades),
            "yearly": year_returns(train_ledger),
        },
        "test": cases["laya_15pct"],
        "baselines": cases,
        "split_manifest": manifest,
        "acceptance": {
            "profitable_out_of_sample": cases["laya_15pct"]["total_return"] > 0,
            "beats_static_15pct_gold": (
                cases["laya_15pct"]["annualized_return"]
                > cases["static_gold_15pct"]["annualized_return"]
            ),
            "beats_bond": (
                cases["laya_15pct"]["annualized_return"]
                > cases["bond_buy_hold"]["annualized_return"]
            ),
            "recommended_for_live_trading": False,
            "reason": "positive holdout return is not sufficient evidence of durable alpha",
        },
    }
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "split_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    test_ledger.to_csv(OUTPUT / "test_ledger.csv", encoding="utf-8")
    test_trades.to_csv(OUTPUT / "test_trades.csv", index=False, encoding="utf-8")
    test_decisions.to_csv(OUTPUT / "test_decisions.csv", index=False, encoding="utf-8")
    (OUTPUT / "summary.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# Laya 黄金择时模块",
        "",
        "研究用途，仅输出人工复核信号，不连接券商或自动下单。",
        "",
        f"- 训练：{TRAIN_START.date()} 至 {TRAIN_END.date()}",
        f"- 测试：{TEST_START.date()} 至 {TEST_END.date()}",
        "- 信息规则：同日研报不可见；周五收盘决策；下一交易日收盘成交。",
        "- 优化目标：扣除买卖费后的年化 `mean(log(1+r))`。",
        "",
        "| 策略 | 总收益 | 年化 | 对数增长 | Sharpe | 最大回撤 | 交易数 | 平均黄金仓位 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    labels = {
        "laya_15pct": "Laya 15%上限",
        "laya_full_sleeve": "Laya 100%独立袖套",
        "gold_buy_hold": "黄金买入持有",
        "bond_buy_hold": "债券持有",
        "static_gold_15pct": "静态15%黄金",
    }
    for key, label in labels.items():
        row = cases[key]
        lines.append(
            f"| {label} | {row['total_return']:.2%} | {row['annualized_return']:.2%} | "
            f"{row['annualized_log_growth']:.2%} | {row['sharpe']:.3f} | "
            f"{row['max_drawdown']:.2%} | {row.get('trade_count', 0)} | "
            f"{row['average_gold_weight']:.2%} |"
        )
    lines.extend(
        [
            "",
            "止盈规则：Laya 风险调整后的反向支持分跌回阈值下方时，若当前持仓盈利则",
            "以 `take_profit` 全量卖出；若未盈利则以 `defensive_exit` 全量卖出。",
            "",
            "成交金额由 `目标市值 = 当前组合市值 × 黄金目标权重` 与当前黄金市值之差",
            "生成，并受最小交易额和再平衡带宽限制。",
            "",
            f"训练/测试研报 ID 交集：{manifest['report_id_overlap']}。",
            (
                "结论：测试期为正收益，"
                f"{'高于' if result['acceptance']['beats_static_15pct_gold'] else '低于'}"
                "静态15%黄金；"
                f"{'高于' if result['acceptance']['beats_bond'] else '低于'}债券基准。"
                "因此当前仅适合研究，不进入实盘自动交易。"
            ),
            "当前使用冻结基础 Laya 输出，未使用经过本地全量微调的 V2 权重；",
            "基础模型的预训练语料时间边界无法由本地材料证明，这是剩余泄漏风险。",
        ]
    )
    (OUTPUT / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result


def verify_outputs() -> dict[str, Any]:
    summary = json.loads((OUTPUT / "summary.json").read_text(encoding="utf-8"))
    manifest = json.loads((OUTPUT / "split_manifest.json").read_text(encoding="utf-8"))
    policy = load_policy()
    decisions = pd.read_csv(
        OUTPUT / "test_decisions.csv",
        parse_dates=["signal_date", "execution_date"],
    )
    ledger = pd.read_csv(OUTPUT / "test_ledger.csv", index_col="date", parse_dates=True)
    trades = pd.read_csv(OUTPUT / "test_trades.csv")
    if manifest["report_id_overlap"] != 0:
        raise ValueError("train/test report overlap is nonzero")
    if manifest["policy_sha256"] != sha256(POLICY_PATH):
        raise ValueError("frozen policy hash changed after evaluation")
    if (
        manifest["same_day_report_allowed"]
        or manifest["execution_lag"] != "next trading-day close"
    ):
        raise ValueError("invalid causality declaration")
    if (
        len(decisions)
        and not (decisions["execution_date"] > decisions["signal_date"]).all()
    ):
        raise ValueError("a decision executes no later than its signal")
    if not set(decisions["action"]).issubset({"BUY", "SELL", "HOLD"}):
        raise ValueError("unexpected trade action")
    active = decisions["action"].isin(["BUY", "SELL"])
    if (decisions.loc[~active, "trade_amount"].abs() > 1e-9).any():
        raise ValueError("HOLD decision has a nonzero amount")
    if (decisions.loc[active, "trade_amount"] <= 0).any():
        raise ValueError("BUY/SELL decision has a nonpositive amount")
    expected_fee = np.where(
        decisions["action"].eq("BUY"),
        decisions["trade_amount"] * policy.buy_fee,
        np.where(
            decisions["action"].eq("SELL"),
            decisions["trade_amount"] * policy.sell_fee,
            0.0,
        ),
    )
    if not np.allclose(decisions["fee"], expected_fee, atol=1e-9, rtol=0):
        raise ValueError("trade fee does not match the frozen policy")
    if not np.isfinite(ledger["nav"]).all() or (ledger["nav"] <= 0).any():
        raise ValueError("ledger contains invalid NAV values")
    total_return = float(ledger["nav"].iloc[-1] / ledger["nav"].iloc[0] - 1.0)
    if abs(total_return - summary["test"]["total_return"]) > 1e-10:
        raise ValueError("saved ledger does not reproduce test total return")
    if len(trades) != summary["test"]["trade_count"]:
        raise ValueError("saved trade count does not match summary")
    result = {
        "schema": "laya-gold-timing-verification-v1",
        "status": "verified",
        "policy_sha256": sha256(POLICY_PATH),
        "test_report_count": int(manifest["test_report_count"]),
        "train_test_report_overlap": int(manifest["report_id_overlap"]),
        "decision_count": int(len(decisions)),
        "trade_event_count": int(len(trades)),
        "execution_is_strictly_after_signal": True,
        "fee_recalculation_matches": True,
        "ledger_reproduces_total_return": True,
        "research_only": True,
        "trade_execution": False,
    }
    (OUTPUT / "verification.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=("fit", "evaluate", "verify", "recommend"),
        default="evaluate",
    )
    parser.add_argument("--capital", type=float, default=10_000.0)
    parser.add_argument("--gold-value", type=float, default=0.0)
    parser.add_argument("--current-gold-price", type=float, default=None)
    parser.add_argument("--entry-price", type=float, default=None)
    parser.add_argument("--refit", action="store_true")
    args = parser.parse_args(argv)
    if args.mode == "fit":
        if POLICY_PATH.exists() and not args.refit:
            raise ValueError(
                "a frozen policy already exists; pass --refit only in a disposable copy"
            )
        train_reports = load_reports(until=TRAIN_END)
        policy, grid = fit_policy(train_reports, load_prices())
        _write_policy(policy, grid, train_reports)
        print(json.dumps(asdict(policy), ensure_ascii=False))
        return 0
    if args.mode == "evaluate":
        print(json.dumps(evaluate(), ensure_ascii=False, indent=2))
        return 0
    if args.mode == "verify":
        print(json.dumps(verify_outputs(), ensure_ascii=False, indent=2))
        return 0
    policy = load_policy()
    reports = load_reports()
    frame = build_signal_frame(reports, load_prices(), policy)
    print(
        json.dumps(
            recommendation(
                frame,
                policy,
                portfolio_value=args.capital,
                gold_value=args.gold_value,
                current_gold_price=args.current_gold_price,
                entry_price=args.entry_price,
            ),
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
