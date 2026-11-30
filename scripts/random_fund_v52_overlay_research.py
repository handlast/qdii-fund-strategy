#!/usr/bin/env python3
"""Research-only exposure matrix and core/overlay replay on local funds."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.candidate_t_strategy import (  # noqa: E402
    CANDIDATE_V5_RULE,
    CANDIDATE_V5_STRATEGY_ID,
    CANDIDATE_V51_RULE,
    CANDIDATE_V51_STRATEGY_ID,
    generate_candidate_v5_signals,
    generate_candidate_v51_signals,
)
from core.pure_indicator import (  # noqa: E402
    _metrics,
    compute_pure_indicators,
    execute_next_real_nav,
    normalize_unit_nav,
    summarize_periods,
)
from scripts.random_fund_v5_research import (  # noqa: E402
    COST_SCENARIOS,
    DEFAULT_NAV_DIR,
    DEFAULT_SEED,
    DEFAULT_SAMPLE_SIZE,
    DEFAULT_UNIVERSE_FILE,
    MIN_OBSERVATIONS,
    PERFORMANCE_PERIODS,
    load_local_unit_nav,
    select_random_codes,
)


CORE_EXPOSURE = 0.50
FIXED_EXPOSURES: dict[str, float] = {
    "fixed_25": 0.25,
    "fixed_50": 0.50,
    "fixed_75": 0.75,
    "fixed_100": 1.00,
}
STRATEGY_NAMES = tuple(FIXED_EXPOSURES) + (
    "v5",
    "v5.1",
    "core50_v51_overlay50",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, value: Any) -> str:
    payload = (
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


def _write_frame(frame: pd.DataFrame, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, encoding="utf-8-sig")
    return _sha256(path)


def fixed_exposure_portfolio(
    nav: pd.DataFrame,
    *,
    initial_cash: float,
    exposure: float,
    buy_cost_bps: float,
) -> dict[str, Any]:
    """Hold a fixed gross exposure from the first real NAV, with one buy fee."""

    if not 0 <= exposure <= 1:
        raise ValueError("exposure must be between 0 and 1")
    prices = normalize_unit_nav(nav)
    first_date = prices["date"].iloc[0]
    first_price = float(prices["unit_nav"].iloc[0])
    budget = float(initial_cash) * exposure
    notional = budget / (1.0 + buy_cost_bps / 10_000.0)
    fee = notional * buy_cost_bps / 10_000.0
    shares = notional / first_price
    cash = float(initial_cash) - budget
    history = pd.DataFrame(
        {
            "date": prices["date"].dt.strftime("%Y-%m-%d"),
            "cash": cash,
            "shares": shares,
            "unit_nav": prices["unit_nav"].astype(float),
            "portfolio_value": cash + shares * prices["unit_nav"].astype(float),
        }
    )
    ledger = [
        {
            "signal_date": first_date.strftime("%Y-%m-%d"),
            "action": "buy",
            "signal_score": 0,
            "execution_date": first_date.strftime("%Y-%m-%d"),
            "execution_nav": first_price,
            "trade_fraction": exposure,
            "status": "executed",
            "shares": shares,
            "fee": fee,
            "pnl": None,
        }
    ]
    return {
        "portfolio": history,
        "ledger": ledger,
        "metrics": _metrics(history, ledger, float(initial_cash)),
        "assumptions": {
            "strategy_type": "fixed_exposure_buy_and_hold",
            "exposure": exposure,
            "buy_cost_bps": buy_cost_bps,
            "sell_cost_bps": 0.0,
            "execution_rule": "first_real_nav",
            "uses_same_day_execution": False,
            "fills_missing_nav": False,
        },
    }


def combine_core_overlay(
    nav: pd.DataFrame,
    *,
    overlay: dict[str, Any],
    initial_cash: float,
    core_exposure: float,
    buy_cost_bps: float,
) -> dict[str, Any]:
    """Combine two independently funded sleeves without double-counting cash."""

    core = fixed_exposure_portfolio(
        nav,
        initial_cash=initial_cash * core_exposure,
        exposure=1.0,
        buy_cost_bps=buy_cost_bps,
    )
    core_history = core["portfolio"]
    overlay_history = overlay["portfolio"]
    if not core_history["date"].equals(overlay_history["date"]):
        raise ValueError("core and overlay histories must share observed dates")
    history = pd.DataFrame(
        {
            "date": core_history["date"],
            "cash": core_history["cash"] + overlay_history["cash"],
            "shares": core_history["shares"] + overlay_history["shares"],
            "unit_nav": core_history["unit_nav"],
            "portfolio_value": core_history["portfolio_value"]
            + overlay_history["portfolio_value"],
        }
    )
    return {
        "portfolio": history,
        "ledger": core["ledger"] + overlay["ledger"],
        "metrics": _metrics(history, core["ledger"] + overlay["ledger"], initial_cash),
        "assumptions": {
            "strategy_type": "fixed_core_plus_v51_overlay",
            "core_exposure": core_exposure,
            "overlay_exposure_budget": 1.0 - core_exposure,
            "overlay_strategy_id": CANDIDATE_V51_STRATEGY_ID,
            "buy_cost_bps": buy_cost_bps,
            "sell_cost_bps": overlay["assumptions"]["sell_cost_bps"],
            "execution_rule": "core_first_real_nav_plus_overlay_next_real_nav",
            "uses_same_day_execution": False,
            "fills_missing_nav": False,
        },
    }


def _simulate(
    nav: pd.DataFrame,
    *,
    strategy: str,
    indicators: pd.DataFrame,
    v5_signals: pd.DataFrame,
    v51_signals: pd.DataFrame,
    initial_cash: float,
    buy_cost_bps: float,
    sell_cost_bps: float,
) -> dict[str, Any]:
    if strategy in FIXED_EXPOSURES:
        return fixed_exposure_portfolio(
            nav,
            initial_cash=initial_cash,
            exposure=FIXED_EXPOSURES[strategy],
            buy_cost_bps=buy_cost_bps,
        )
    if strategy == "v5":
        return execute_next_real_nav(
            nav,
            v5_signals,
            initial_cash=initial_cash,
            buy_cost_bps=buy_cost_bps,
            sell_cost_bps=sell_cost_bps,
        )
    if strategy == "v5.1":
        return execute_next_real_nav(
            nav,
            v51_signals,
            initial_cash=initial_cash,
            buy_cost_bps=buy_cost_bps,
            sell_cost_bps=sell_cost_bps,
        )
    if strategy == "core50_v51_overlay50":
        overlay = execute_next_real_nav(
            nav,
            v51_signals,
            initial_cash=initial_cash * (1.0 - CORE_EXPOSURE),
            buy_cost_bps=buy_cost_bps,
            sell_cost_bps=sell_cost_bps,
        )
        return combine_core_overlay(
            nav,
            overlay=overlay,
            initial_cash=initial_cash,
            core_exposure=CORE_EXPOSURE,
            buy_cost_bps=buy_cost_bps,
        )
    raise ValueError(f"unsupported strategy: {strategy}")


def _period_return(periods: dict[str, Any], name: str) -> float | None:
    metrics = periods[name]["metrics"]
    return None if metrics is None else float(metrics["total_return"])


def _fund_row(
    *,
    code: str,
    strategy: str,
    scenario: str,
    result: dict[str, Any],
) -> dict[str, Any]:
    periods = summarize_periods(
        result["portfolio"], result["ledger"], PERFORMANCE_PERIODS
    )
    metrics = result["metrics"]
    return {
        "code": code,
        "strategy": strategy,
        "scenario": scenario,
        "total_return": metrics["total_return"],
        "max_drawdown": metrics["max_drawdown"],
        "trade_count": metrics["trade_count"],
        "sell_trade_count": metrics["sell_trade_count"],
        "win_rate": metrics["win_rate"],
        "validation_return": _period_return(periods, "validation"),
        "holdout_return": _period_return(periods, "holdout"),
    }


def _aggregate(frame: pd.DataFrame) -> dict[str, Any]:
    returns = pd.to_numeric(frame["total_return"], errors="coerce")
    validation = pd.to_numeric(frame["validation_return"], errors="coerce")
    holdout = pd.to_numeric(frame["holdout_return"], errors="coerce")
    drawdown = pd.to_numeric(frame["max_drawdown"], errors="coerce")
    return {
        "fund_count": int(len(frame)),
        "mean_return": float(returns.mean()),
        "median_return": float(returns.median()),
        "positive_return_fraction": float((returns > 0).mean()),
        "mean_validation_return": float(validation.mean()),
        "mean_holdout_return": float(holdout.mean()),
        "mean_max_drawdown": float(drawdown.mean()),
        "median_max_drawdown": float(drawdown.median()),
        "mean_trade_count": float(frame["trade_count"].mean()),
        "mean_sell_trade_count": float(frame["sell_trade_count"].mean()),
    }


def run_overlay_research(
    *,
    nav_dir: Path,
    universe_file: Path,
    output_root: Path,
    run_id: str,
    sample_size: int = DEFAULT_SAMPLE_SIZE,
    seed: int = DEFAULT_SEED,
    initial_cash: float = 100_000.0,
) -> dict[str, Any]:
    """Run the exposure matrix on one reproducible local-fund sample."""

    selected, selection = select_random_codes(
        nav_dir=nav_dir,
        universe_file=universe_file,
        sample_size=sample_size,
        seed=seed,
        min_observations=MIN_OBSERVATIONS,
    )
    output_dir = output_root / run_id
    output_dir.mkdir(parents=True, exist_ok=False)
    selection_hash = _write_json(output_dir / "sample_selection.json", selection)
    rows: list[dict[str, Any]] = []

    for code in selected:
        nav = load_local_unit_nav(nav_dir / f"{code}.csv")
        indicators = compute_pure_indicators(nav)
        v5_signals = generate_candidate_v5_signals(indicators)
        v51_signals = generate_candidate_v51_signals(indicators)
        for scenario, (buy_bps, sell_bps) in COST_SCENARIOS.items():
            for strategy in STRATEGY_NAMES:
                result = _simulate(
                    nav,
                    strategy=strategy,
                    indicators=indicators,
                    v5_signals=v5_signals,
                    v51_signals=v51_signals,
                    initial_cash=initial_cash,
                    buy_cost_bps=buy_bps,
                    sell_cost_bps=sell_bps,
                )
                rows.append(
                    _fund_row(
                        code=code,
                        strategy=strategy,
                        scenario=scenario,
                        result=result,
                    )
                )

    fund_frame = (
        pd.DataFrame(rows)
        .sort_values(["scenario", "strategy", "code"])
        .reset_index(drop=True)
    )
    fund_hash = _write_frame(fund_frame, output_dir / "fund_summary.csv")
    summary_rows: list[dict[str, Any]] = []
    strategy_stats: dict[str, dict[str, Any]] = {}
    for scenario in COST_SCENARIOS:
        scenario_frame = fund_frame[fund_frame["scenario"] == scenario]
        strategy_stats[scenario] = {}
        for strategy in STRATEGY_NAMES:
            stats = _aggregate(
                scenario_frame[scenario_frame["strategy"] == strategy]
            )
            strategy_stats[scenario][strategy] = stats
            summary_rows.append(
                {"scenario": scenario, "strategy": strategy, **stats}
            )
    summary_frame = pd.DataFrame(summary_rows).sort_values(
        ["scenario", "strategy"]
    )
    summary_hash = _write_frame(
        summary_frame, output_dir / "strategy_summary.csv"
    )

    report = {
        "schema": "random_fund_v52_overlay_research/1",
        "run_id": run_id,
        "strategy_matrix": list(STRATEGY_NAMES),
        "core_exposure": CORE_EXPOSURE,
        "overlay_strategy_id": CANDIDATE_V51_STRATEGY_ID,
        "strategy_rules": {
            "v5": CANDIDATE_V5_RULE,
            "v5.1": CANDIDATE_V51_RULE,
            "core50_v51_overlay50": {
                "core_exposure": CORE_EXPOSURE,
                "overlay_exposure_budget": 1.0 - CORE_EXPOSURE,
                "overlay_strategy_id": CANDIDATE_V51_STRATEGY_ID,
                "research_only": True,
            },
            "fixed_exposure": {
                name: {"exposure": exposure, "research_only": True}
                for name, exposure in FIXED_EXPOSURES.items()
            },
        },
        "nav_basis": "unit_nav_unadjusted_research_only",
        "execution_rule": "signal_date_then_first_real_nav_strictly_later",
        "cost_scenarios_bps": {
            name: {"buy": buy, "sell": sell}
            for name, (buy, sell) in COST_SCENARIOS.items()
        },
        "performance_periods": {
            name: {"start": start, "end": end}
            for name, (start, end) in PERFORMANCE_PERIODS.items()
        },
        "sample_selection": selection,
        "sample_selection_sha256": selection_hash,
        "fund_summary_sha256": fund_hash,
        "strategy_summary_sha256": summary_hash,
        "strategy_stats": strategy_stats,
        "data_source": {
            "type": "local_historical_nav_catalog_intersection",
            "official_source_approval": False,
            "adjusted_nav_evidence": False,
        },
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }
    report_hash = _write_json(output_dir / "research_report.json", report)
    report["report_sha256"] = report_hash
    _write_json(output_dir / "research_report.with_hash.json", report)
    return report


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nav-dir", type=Path, default=DEFAULT_NAV_DIR)
    parser.add_argument("--universe-file", type=Path, default=DEFAULT_UNIVERSE_FILE)
    parser.add_argument("--output-root", type=Path, default=Path(r"D:\tmp"))
    parser.add_argument(
        "--run-id",
        default=f"random_fund_v52_overlay_{pd.Timestamp.now().strftime('%Y%m%d_%H%M%S')}",
    )
    parser.add_argument("--sample-size", type=int, default=DEFAULT_SAMPLE_SIZE)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    report = run_overlay_research(
        nav_dir=args.nav_dir,
        universe_file=args.universe_file,
        output_root=args.output_root,
        run_id=args.run_id,
        sample_size=args.sample_size,
        seed=args.seed,
    )
    print(
        json.dumps(
            {
                "run_id": report["run_id"],
                "report": str(
                    args.output_root / args.run_id / "research_report.with_hash.json"
                ),
                "sample_size": report["sample_selection"]["sample_size"],
                "eligible_count": report["sample_selection"]["eligible_count"],
                "research_only": report["research_only"],
                "gate_unlock": report["gate_unlock"],
                "production_allowed": report["production_allowed"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
