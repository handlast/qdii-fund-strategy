#!/usr/bin/env python3
"""Build a compact research report from a pure-indicator T run manifest.

This is a research-only formatter.  It reads the immutable run manifest and
does not alter NAV data, factor caches, Gate state, or production settings.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np


SCENARIOS = ("zero_cost", "base_cost", "stress_cost")
PERIOD_ORDER = ("holdout", "validation", "diagnostic")


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _quantile(values: list[float], probability: float) -> float:
    return float(np.quantile(np.asarray(values, dtype=float), probability))


def _cross_section_metrics(funds: dict[str, Any], scenario: str) -> dict[str, Any]:
    metrics = [
        fund["scenario_results"][scenario]["metrics"]
        for fund in funds.values()
        if fund.get("scenario_results", {}).get(scenario, {}).get("metrics") is not None
    ]
    result: dict[str, Any] = {}
    for name in ("total_return", "max_drawdown", "sharpe_zero_rf"):
        values = [float(item[name]) for item in metrics if item.get(name) is not None]
        result[name] = {
            "count": len(values),
            "mean": float(np.mean(values)) if values else None,
            "median": float(np.median(values)) if values else None,
            "p10": _quantile(values, 0.10) if values else None,
            "p90": _quantile(values, 0.90) if values else None,
            "positive_fraction": (
                float(np.mean(np.asarray(values) > 0)) if values else None
            ),
        }
    result["total_trade_count"] = int(
        sum(int(item.get("trade_count", 0)) for item in metrics)
    )
    return result


def _observed_period(performance: dict[str, Any]) -> dict[str, Any] | None:
    for name in PERIOD_ORDER:
        period = performance.get(name)
        if period and period.get("status") == "observed" and period.get("metrics"):
            return period
    return None


def _benchmark_metrics(
    benchmark: dict[str, Any],
    *,
    common_date_count: int,
) -> dict[str, Any]:
    period = _observed_period(benchmark["performance"])
    if period is None:
        return {
            "annualized_volatility": None,
            "final_value": None,
            "initial_value": None,
            "max_drawdown": None,
            "observed_date_count": 0,
            "observed_end": None,
            "observed_start": None,
            "sharpe_zero_rf": None,
            "total_return": None,
        }
    metrics = period["metrics"]
    return {
        "annualized_volatility": metrics["annualized_volatility"],
        "final_value": metrics["final_value"],
        "initial_value": metrics.get("initial_cash", metrics.get("period_start_value")),
        "max_drawdown": metrics["max_drawdown"],
        "observed_date_count": common_date_count,
        "observed_end": period["observed_end"],
        "observed_start": period["observed_start"],
        "sharpe_zero_rf": metrics["sharpe_zero_rf"],
        "total_return": metrics["total_return"],
    }


def _periods_for_report(
    manifest: dict[str, Any],
    scenario: str,
    buy_and_hold_return: float | None,
) -> dict[str, Any]:
    periods = manifest["equal_weight_performance"][scenario]
    strategy_period = periods.get("strategy", {})
    benchmark_period = periods.get("buy_and_hold", {})
    strategy_holdout = strategy_period.get("holdout", {})
    benchmark_holdout = benchmark_period.get("holdout", {})
    strategy_metrics = strategy_holdout.get("metrics")
    benchmark_metrics = benchmark_holdout.get("metrics")
    if strategy_metrics is not None and benchmark_metrics is not None:
        buy_and_hold_return = float(benchmark_metrics["total_return"])
    if strategy_metrics is None or buy_and_hold_return is None:
        delta = None
    else:
        delta = float(strategy_metrics["total_return"] - buy_and_hold_return)
    return {
        "metrics": manifest["equal_weight_scenarios"][scenario]["metrics"],
        "periods": periods,
        "strategy_minus_buy_and_hold_total_return": delta,
    }


def build_research_report(
    manifest: dict[str, Any],
    *,
    source_manifest_sha256: str,
    temporary_repair_overlay_count_excluded: int = 0,
) -> dict[str, Any]:
    funds = manifest.get("funds", {})
    aggregation = manifest.get("aggregation", {})
    scenarios = manifest["cost_scenarios_bps"]
    common_date_count = int(
        manifest["equal_weight_base_cost"]["metrics"].get("common_real_nav_date_count", 0)
    )
    equal_weight_benchmarks = manifest["equal_weight_benchmarks"]
    benchmarks = {
        "buy_and_hold_no_further_t": _benchmark_metrics(
            equal_weight_benchmarks["buy_and_hold"],
            common_date_count=common_date_count,
        ),
        "cash_no_position": _benchmark_metrics(
            equal_weight_benchmarks["cash"],
            common_date_count=common_date_count,
        ),
    }
    buy_and_hold_return = benchmarks["buy_and_hold_no_further_t"]["total_return"]
    equal_weight = {
        scenario: _periods_for_report(manifest, scenario, buy_and_hold_return)
        for scenario in SCENARIOS
    }
    warmup_not_ready_count = sum(
        not fund.get("quality", {}).get("baseline_ready_start") for fund in funds.values()
    )
    if aggregation.get("mode") == "explicit_stable_cohort":
        limitations = [
            (
                "Equal-weight aggregation uses an explicit stable cohort of "
                f"{aggregation.get('fund_count', common_date_count)} / "
                f"{aggregation.get('total_fund_count', len(manifest['fund_codes']))} funds; "
                "all per-fund results remain in the cross-section."
            ),
            "Missing NAV dates are not filled; the cohort aggregate retains only dates observed by every cohort fund.",
        ]
    else:
        limitations = [
            "Equal-weight aggregation uses only NAV dates observed by every included fund; per-fund cross-sectional statistics are also reported."
        ]
    limitations.extend([
        (
            f"The {temporary_repair_overlay_count_excluded} temporary repair funds have "
            "fewer than 252 observations and are excluded from this mature report."
            if temporary_repair_overlay_count_excluded
            else "No temporary repair overlay funds are included in this report."
        ),
        "These are research-only unit/legacy-NAV results and are not approved adjusted-NAV, Gate, Alpha, or production evidence.",
    ])
    strategy = manifest.get("schema", "").split("pure_indicator_t_")[-1].split("/", 1)[0]
    return {
        "assumptions": {
            "cost_scenarios_bps": scenarios,
            "execution_rule": manifest["execution_rule"],
            "portfolio_initial_cash": manifest["initial_cash"],
            "unit_nav_semantics": "local research input; legacy nav aliases are not proven formal unit NAV",
        },
        "benchmarks": benchmarks,
        "aggregation": aggregation,
        "cross_section": {
            scenario: _cross_section_metrics(funds, scenario) for scenario in SCENARIOS
        },
        "equal_weight": equal_weight,
        "limitations": limitations,
        "run_id": manifest["run_id"],
        "schema": "pure_indicator_t_research_report/1",
        "scope": {
            "common_real_nav_date_count": common_date_count,
            "strict_all_funds_common_real_nav_date_count": int(
                aggregation.get(
                    "strict_all_funds_common_real_nav_date_count",
                    common_date_count,
                )
            ),
            "aggregation_common_real_nav_date_count": int(
                aggregation.get("common_real_nav_date_count", common_date_count)
            ),
            "fund_count": len(manifest["fund_codes"]),
            "aggregation_fund_count": int(
                aggregation.get("fund_count", len(manifest["fund_codes"]))
            ),
            "aggregation_coverage_fraction": float(
                aggregation.get("coverage_fraction", 1.0)
            ),
            "aggregation_excluded_fund_count": int(
                aggregation.get("excluded_fund_count", 0)
            ),
            "gate_unlock": False,
            "mature_input_count": len(manifest["fund_codes"]),
            "production_allowed": False,
            "research_only": True,
            "temporary_repair_overlay_count_excluded": temporary_repair_overlay_count_excluded,
        },
        "source_run_manifest_sha256": source_manifest_sha256,
        "strategy": strategy,
        "warmup_not_ready_count": int(warmup_not_ready_count),
    }


def write_report(
    run_dir: Path,
    *,
    temporary_repair_overlay_count_excluded: int = 0,
) -> Path:
    manifest_path = run_dir / "run_manifest.json"
    manifest = _read_json(manifest_path)
    report = build_research_report(
        manifest,
        source_manifest_sha256=_sha256(manifest_path),
        temporary_repair_overlay_count_excluded=temporary_repair_overlay_count_excluded,
    )
    report_path = run_dir / "research_report.json"
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return report_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--temporary-repair-overlay-excluded", type=int, default=0)
    args = parser.parse_args()
    path = write_report(
        args.run_dir,
        temporary_repair_overlay_count_excluded=args.temporary_repair_overlay_excluded,
    )
    print(json.dumps({"report": str(path), "research_only": True, "gate_unlock": False}, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
