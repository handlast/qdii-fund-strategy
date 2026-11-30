from __future__ import annotations

from scripts.pure_indicator_t_report import build_research_report


SCENARIOS = ("zero_cost", "base_cost", "stress_cost")


def _period(total_return: float, *, initial: float = 100.0) -> dict:
    return {
        "status": "observed",
        "observed_start": "2025-01-01",
        "observed_end": "2025-12-31",
        "metrics": {
            "annualized_volatility": 0.1,
            "final_value": initial * (1 + total_return),
            "initial_cash": initial,
            "max_drawdown": -0.2,
            "period_start_value": initial,
            "sharpe_zero_rf": 1.0,
            "total_return": total_return,
            "trade_count": 2,
            "sell_trade_count": 0,
            "win_rate": None,
        },
    }


def _manifest() -> dict:
    funds = {
        code: {
            "quality": {"baseline_ready_start": "2020-01-01"},
            "scenario_results": {
                scenario: {
                    "metrics": {
                        "total_return": 0.1 + index * 0.1,
                        "max_drawdown": -0.2,
                        "sharpe_zero_rf": 1.0,
                        "trade_count": 2,
                    }
                }
                for index, scenario in enumerate(SCENARIOS)
            },
        }
        for code in ("000001", "000002")
    }
    performance = {
        "strategy": {"holdout": _period(0.2)},
        "buy_and_hold": {"holdout": _period(0.5)},
        "cash": {"holdout": _period(0.0)},
    }
    return {
        "schema": "pure_indicator_t_v3/1",
        "run_id": "fixture",
        "fund_codes": sorted(funds),
        "initial_cash": 1000.0,
        "execution_rule": "next_real_nav",
        "cost_scenarios_bps": {
            scenario: {"buy": 0.0, "sell": 0.0} for scenario in SCENARIOS
        },
        "funds": funds,
        "equal_weight_base_cost": {
            "metrics": {"common_real_nav_date_count": 10}
        },
        "equal_weight_benchmarks": {
            "buy_and_hold": {"performance": performance["buy_and_hold"]},
            "cash": {"performance": performance["cash"]},
        },
        "equal_weight_performance": {
            scenario: performance for scenario in SCENARIOS
        },
        "equal_weight_scenarios": {
            scenario: {"metrics": {"total_return": 0.2}}
            for scenario in SCENARIOS
        },
    }


def test_report_contains_all_costs_baselines_cross_section_and_delta() -> None:
    report = build_research_report(
        _manifest(),
        source_manifest_sha256="manifest-hash",
        temporary_repair_overlay_count_excluded=6,
    )

    assert report["strategy"] == "v3"
    assert set(report["cross_section"]) == set(SCENARIOS)
    assert report["cross_section"]["base_cost"]["total_return"]["count"] == 2
    assert set(report["equal_weight"]) == set(SCENARIOS)
    assert report["benchmarks"]["cash_no_position"]["total_return"] == 0.0
    assert report["equal_weight"]["base_cost"][
        "strategy_minus_buy_and_hold_total_return"
    ] == -0.3
    assert report["scope"]["temporary_repair_overlay_count_excluded"] == 6
    assert report["source_run_manifest_sha256"] == "manifest-hash"


def test_report_exposes_stable_cohort_scope() -> None:
    manifest = _manifest()
    manifest["aggregation"] = {
        "mode": "explicit_stable_cohort",
        "total_fund_count": 2,
        "fund_count": 1,
        "coverage_fraction": 0.5,
        "excluded_fund_count": 1,
        "strict_all_funds_common_real_nav_date_count": 3,
        "common_real_nav_date_count": 8,
        "policy": {"minimum_date_coverage": 0.95},
    }

    report = build_research_report(
        manifest,
        source_manifest_sha256="manifest-hash",
    )

    assert report["aggregation"]["mode"] == "explicit_stable_cohort"
    assert report["scope"]["fund_count"] == 2
    assert report["scope"]["aggregation_fund_count"] == 1
    assert report["scope"]["aggregation_common_real_nav_date_count"] == 8
    assert report["scope"]["strict_all_funds_common_real_nav_date_count"] == 3
    assert report["scope"]["aggregation_excluded_fund_count"] == 1
    assert any("stable cohort" in item for item in report["limitations"])
