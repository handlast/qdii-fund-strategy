"""Convert a persisted Laya ``t-signals`` report into research-only T plans.

The input is the JSON produced by:

    python scripts/research_laya.py t-signals --input signals.csv --output laya.json

This bridge never calls Laya and never writes production data.  It maps Laya's
``buy``/``sell``/``hold`` decision into the T engine's low-buy/high-sell score
polarity, buys at most one ``x`` percent base position, sells ``n`` percent on
a sell signal, and lets the existing T engine execute on the next available
NAV date.
"""

from __future__ import annotations

import argparse
from datetime import date
import json
import math
from pathlib import Path
import sys
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.trading.engine import run_t_trading  # noqa: E402
from core.trading.signal import laya_action_to_t_score  # noqa: E402

RESEARCH_FLAGS = {
    "research_only": True,
    "production_allowed": False,
    "gate_unlock": False,
}


def _validated_fraction(value: float, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric") from exc
    if not math.isfinite(number) or not 0.0 < number <= 1.0:
        raise ValueError(f"{name} must satisfy 0 < value <= 1")
    return number


def _date_value(row: dict[str, Any]) -> str:
    raw = row.get("date") or row.get("id")
    if raw is None:
        raise ValueError("Laya T row is missing date")
    text = str(raw)
    if ":" in text:
        text = text.rsplit(":", 1)[-1]
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError as exc:
        raise ValueError(f"invalid Laya T date: {raw!r}") from exc


def _row_action(row: dict[str, Any], action_source: str) -> str:
    answers = row.get("answers")
    raw = (
        row.get("baseline_action")
        if action_source == "baseline"
        else row.get("filtered_action")
        or (
            answers.get("action", {}).get("choice")
            if isinstance(answers, dict)
            else None
        )
        or "hold"
    )
    action = str(raw).strip().lower()
    if action not in {"buy", "sell", "hold"}:
        raise ValueError(f"unsupported Laya T action: {action!r}")
    return action


def _row_uncertainty(row: dict[str, Any]) -> float:
    answers = row.get("answers")
    probabilities = (
        answers.get("action", {}).get("probabilities", {})
        if isinstance(answers, dict)
        else {}
    )
    if not isinstance(probabilities, dict) or not probabilities:
        return 1.0
    values = []
    for value in probabilities.values():
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number) and 0.0 <= number <= 1.0:
            values.append(number)
    if not values:
        return 1.0
    return max(0.0, 1.0 - max(values))


def _total_return(results: list[Any], initial_cash: float) -> float | None:
    if not results:
        return None
    return round(results[-1].portfolio_value / initial_cash - 1.0, 6)


def _max_drawdown(results: list[Any], initial_cash: float) -> float | None:
    if not results:
        return None
    peak = initial_cash
    worst = 0.0
    for day in results:
        peak = max(peak, day.portfolio_value)
        if peak > 0:
            worst = min(worst, day.portfolio_value / peak - 1.0)
    return round(worst, 6)


def _average_exposure(results: list[Any]) -> float | None:
    if not results:
        return None
    values = []
    for day in results:
        total = day.portfolio_value
        if total <= 0:
            values.append(0.0)
            continue
        invested = sum(position.market_value for position in day.positions.values())
        values.append(invested / total)
    return round(sum(values) / len(values), 6)


def build_laya_t_plan(
    report: dict[str, Any],
    *,
    default_fund_code: str = "",
    max_uncertainty: float = 0.55,
    base_buy_pct: float = 0.20,
    sell_pct: float = 0.30,
    action_source: str = "filtered",
) -> dict[str, Any]:
    """Build explicit daily intents and a per-fund T-score mapping."""
    if report.get("schema") != "laya-research-v1":
        raise ValueError("unsupported Laya report schema")
    if report.get("mode") != "t-signals":
        raise ValueError("Laya report mode must be t-signals")
    for key, expected in RESEARCH_FLAGS.items():
        if report.get(key) is not expected:
            raise ValueError(f"Laya report must set {key}={expected!r}")
    base_pct = _validated_fraction(base_buy_pct, "base_buy_pct")
    sell_fraction = _validated_fraction(sell_pct, "sell_pct")
    uncertainty_limit = float(max_uncertainty)
    if not math.isfinite(uncertainty_limit) or not 0.0 <= uncertainty_limit <= 1.0:
        raise ValueError("max_uncertainty must be in [0, 1]")
    if action_source not in {"filtered", "baseline"}:
        raise ValueError("action_source must be 'filtered' or 'baseline'")

    scores: dict[str, dict[str, float]] = {}
    decisions: list[dict[str, Any]] = []
    holding: dict[str, bool] = {}
    raw_rows = report.get("rows", [])
    if not isinstance(raw_rows, list) or not all(
        isinstance(row, dict) for row in raw_rows
    ):
        raise ValueError("Laya T rows must be a list of objects")
    rows = sorted(
        raw_rows,
        key=lambda row: (
            str(row.get("fund_code") or default_fund_code),
            _date_value(row),
        ),
    )
    for row in rows:
        fund_code = str(row.get("fund_code") or default_fund_code).strip()
        if not fund_code:
            raise ValueError("every Laya T row needs fund_code or --fund-code")
        signal_date = _date_value(row)
        model_action = _row_action(row, action_source)
        uncertainty = _row_uncertainty(row)
        if action_source == "baseline":
            uncertainty = 0.0
            effective_action = model_action
        else:
            effective_action = (
                "hold"
                if bool(row.get("model_truncated")) or uncertainty > uncertainty_limit
                else model_action
            )
        has_position = holding.get(fund_code, False)
        if effective_action == "buy" and has_position:
            effective_action = "hold"
        elif effective_action == "sell" and not has_position:
            effective_action = "hold"
        t_score = laya_action_to_t_score(
            effective_action,
            uncertainty,
            max_uncertainty=uncertainty_limit,
        )
        per_fund = scores.setdefault(fund_code, {})
        if signal_date in per_fund:
            raise ValueError(f"duplicate Laya T row for {fund_code} {signal_date}")
        per_fund[signal_date] = t_score
        if effective_action == "buy":
            holding[fund_code] = True
        elif effective_action == "sell" and sell_fraction >= 1.0:
            holding[fund_code] = False
        decisions.append(
            {
                "date": signal_date,
                "fund_code": fund_code,
                "model_action": model_action,
                "effective_action": effective_action,
                "uncertainty": round(uncertainty, 6),
                "t_score": t_score,
                "buy_pct": base_pct if effective_action == "buy" else 0.0,
                "sell_pct": sell_fraction if effective_action == "sell" else 0.0,
                "model_truncated": bool(row.get("model_truncated")),
            }
        )
    if not decisions:
        raise ValueError("Laya T report has no rows")
    return {
        "scores": scores,
        "decisions": decisions,
        "fund_codes": sorted(scores),
        "date_range": {
            "start": min(row["date"] for row in decisions),
            "end": max(row["date"] for row in decisions),
        },
        "policy": {
            "base_buy_pct": base_pct,
            "sell_pct": sell_fraction,
            "max_uncertainty": uncertainty_limit,
            "base_position_only": True,
            "score_polarity": "low=buy, high=sell",
            "action_source": action_source,
            **RESEARCH_FLAGS,
        },
    }


def run_laya_t_bridge(
    report: dict[str, Any],
    *,
    default_fund_code: str = "",
    initial_cash: float = 100_000.0,
    base_buy_pct: float = 0.20,
    sell_pct: float = 0.30,
    max_uncertainty: float = 0.55,
    action_source: str = "filtered",
    cost_bps: float = 20.0,
    redeem_cost_bps: float = 50.0,
    start: str | None = None,
    end: str | None = None,
    nav_data: dict[str, pd.DataFrame] | None = None,
    nav_dir: Path | None = None,
) -> dict[str, Any]:
    """Run the research-only Laya-to-T decision and execution bridge."""
    if not math.isfinite(initial_cash) or initial_cash <= 0:
        raise ValueError("initial_cash must be positive and finite")
    if not math.isfinite(cost_bps) or cost_bps < 0:
        raise ValueError("cost_bps must be non-negative and finite")
    if not math.isfinite(redeem_cost_bps) or redeem_cost_bps < 0:
        raise ValueError("redeem_cost_bps must be non-negative and finite")
    plan = build_laya_t_plan(
        report,
        default_fund_code=default_fund_code,
        max_uncertainty=max_uncertainty,
        base_buy_pct=base_buy_pct,
        sell_pct=sell_pct,
        action_source=action_source,
    )
    start_value = start or plan["date_range"]["start"]
    end_value = end or plan["date_range"]["end"]
    date.fromisoformat(start_value[:10])
    date.fromisoformat(end_value[:10])
    if start_value > end_value:
        raise ValueError("start must be on or before end")
    if nav_data is not None and nav_dir is not None:
        raise ValueError("provide nav_data or nav_dir, not both")
    if nav_dir is not None:
        nav_data = {}
        for code in plan["fund_codes"]:
            candidates = [
                nav_dir / f"{code}.csv",
                nav_dir / code / "unit_nav.csv",
            ]
            if len(plan["fund_codes"]) == 1:
                candidates.append(nav_dir / "unit_nav.csv")
            path = next(
                (candidate for candidate in candidates if candidate.is_file()),
                candidates[0],
            )
            if not path.is_file():
                raise ValueError(f"missing NAV file: {path}")
            frame = pd.read_csv(path)
            if not {"date", "unit_nav"}.issubset(frame.columns):
                raise ValueError(f"NAV file must contain date,unit_nav: {path}")
            dates = pd.to_datetime(frame["date"], errors="coerce")
            frame = frame.loc[
                (dates >= pd.Timestamp(start_value))
                & (dates <= pd.Timestamp(end_value))
            ].copy()
            if frame.empty:
                raise ValueError(f"NAV file has no rows in requested range: {path}")
            nav_data[code] = frame
    base_amount = initial_cash * plan["policy"]["base_buy_pct"]
    warnings = []
    nominal_base = len(plan["fund_codes"]) * plan["policy"]["base_buy_pct"]
    if nominal_base > 1.0:
        warnings.append(
            "Nominal base positions exceed 100% of cash; executor cash cap may "
            "leave later funds unfunded."
        )
    results = run_t_trading(
        plan["fund_codes"],
        (start_value, end_value),
        initial_cash=initial_cash,
        base_buy_amount=base_amount,
        sell_pct=plan["policy"]["sell_pct"],
        max_position_pct=plan["policy"]["base_buy_pct"],
        base_position_only=True,
        cost_bps=cost_bps,
        redeem_cost_bps=redeem_cost_bps,
        t_scores=plan["scores"],
        nav_data=nav_data,
    )
    trades = [
        {
            "date": trade.date,
            "fund_code": trade.code,
            "action": trade.action,
            "amount": round(trade.amount, 6),
            "shares": round(trade.shares, 6),
            "nav": trade.nav,
            "cost": round(trade.cost, 6),
            "reason": trade.reason,
        }
        for day in results
        for trade in day.trades
    ]
    final = results[-1] if results else None
    if not results:
        warnings.append(
            "No trading-day results were available for the requested range."
        )
    return {
        "schema": "laya-t-bridge-v1",
        "source_schema": report.get("schema"),
        "source_model_revision": report.get("model_revision"),
        "source_weights_sha256": report.get("weights_sha256"),
        "date_range": {"start": start_value, "end": end_value},
        "execution": "next_available_unit_nav",
        "nav_dir": str(nav_dir) if nav_dir is not None else None,
        "policy": plan["policy"],
        "cost_assumptions": {
            "subscribe_bps": cost_bps,
            "redeem_bps": redeem_cost_bps,
        },
        "warnings": warnings,
        "decisions": plan["decisions"],
        "trades": trades,
        "summary": {
            "signal_days": len(plan["decisions"]),
            "fund_count": len(plan["fund_codes"]),
            "trade_count": len(trades),
            "final_value": round(final.portfolio_value, 6) if final else None,
            "cash": round(final.cash, 6) if final else None,
            "total_return": _total_return(results, initial_cash),
            "max_drawdown": _max_drawdown(results, initial_cash),
            "average_exposure": _average_exposure(results),
        },
        "run_status": "completed" if results else "no_results",
        **RESEARCH_FLAGS,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--laya-report", type=Path, required=True)
    parser.add_argument("--fund-code", default="")
    parser.add_argument("--initial-cash", type=float, default=100_000.0)
    parser.add_argument("--base-buy-pct", type=float, default=0.20)
    parser.add_argument("--sell-pct", type=float, default=0.30)
    parser.add_argument("--max-uncertainty", type=float, default=0.55)
    parser.add_argument(
        "--action-source",
        choices=("filtered", "baseline"),
        default="filtered",
    )
    parser.add_argument("--cost-bps", type=float, default=20.0)
    parser.add_argument("--redeem-cost-bps", type=float, default=50.0)
    parser.add_argument("--start")
    parser.add_argument("--end")
    parser.add_argument("--nav-dir", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    output_path = args.output.resolve()
    for protected in (ROOT / "data", ROOT / "results"):
        try:
            output_path.relative_to(protected.resolve())
        except ValueError:
            continue
        parser.error(f"output must not be under {protected}")
    if args.output.exists():
        parser.error(f"output already exists: {args.output}")
    report = json.loads(args.laya_report.read_text(encoding="utf-8"))
    result = run_laya_t_bridge(
        report,
        default_fund_code=args.fund_code,
        initial_cash=args.initial_cash,
        base_buy_pct=args.base_buy_pct,
        sell_pct=args.sell_pct,
        max_uncertainty=args.max_uncertainty,
        action_source=args.action_source,
        cost_bps=args.cost_bps,
        redeem_cost_bps=args.redeem_cost_bps,
        start=args.start,
        end=args.end,
        nav_dir=args.nav_dir,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(result["summary"], ensure_ascii=False, sort_keys=True))
    return 0 if result["run_status"] == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
