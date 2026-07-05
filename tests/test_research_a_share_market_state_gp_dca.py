from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import research_a_share_market_state_gp_dca as gp


def _baseline() -> dict[str, float]:
    return {
        "total_return": 0.10,
        "invested_return": 0.10,
        "invested_ratio": 1.0,
        "max_drawdown": -0.20,
        "return_drawdown": 0.50,
        "annualized_return": 0.10,
        "calmar": 0.50,
    }


def test_fitness_hard_rejects_low_invested_ratio() -> None:
    candidate = {
        **_baseline(),
        "total_return": 0.12,
        "invested_return": 0.14,
        "invested_ratio": 0.949,
        "calmar": 0.70,
    }

    assert gp.fitness_from_metrics(candidate, _baseline(), complexity=1, switch_count=0, n_days=252) <= gp.HARD_REJECT_FITNESS / 2


def test_fitness_hard_rejects_total_return_below_baseline() -> None:
    candidate = {
        **_baseline(),
        "total_return": 0.09,
        "invested_return": 0.16,
        "invested_ratio": 0.99,
        "calmar": 0.80,
    }

    assert gp.fitness_from_metrics(candidate, _baseline(), complexity=1, switch_count=0, n_days=252) <= gp.HARD_REJECT_FITNESS / 2


def test_cash_cushion_flags_invested_return_without_total_alpha() -> None:
    baseline = _baseline()
    candidate = {
        **baseline,
        "total_return": 0.09,
        "invested_return": 0.16,
        "invested_ratio": 0.97,
        "calmar": 0.55,
        "max_drawdown": -0.18,
    }

    breakdown = gp.cash_cushion_breakdown(baseline, candidate)

    assert breakdown["cash_cushion_suspect"] is True
    assert breakdown["total_return_alpha"] < 0
    assert "总收益低于 baseline" in gp.infer_cash_cushion(baseline, candidate)


def test_acceptance_requires_95_percent_invested_ratio_and_theme_stability() -> None:
    base_row = {
        "segment": "test_2025_2026",
        "strategy": "baseline_fixed",
        "theme": "ALL_THEME_EQUAL",
        "total_return": 0.10,
        "max_drawdown": -0.20,
        "return_drawdown": 0.50,
        "invested_ratio": 1.0,
        "invested_return": 0.10,
        "annualized_return": 0.10,
        "calmar": 0.50,
        "win_rate_vs_baseline": 1.0,
        "n_funds": 3,
    }
    gp_row = {
        **base_row,
        "strategy": "gp_best_rule",
        "total_return": 0.12,
        "max_drawdown": -0.18,
        "return_drawdown": 0.67,
        "invested_ratio": 0.94,
        "invested_return": 0.16,
        "annualized_return": 0.12,
        "calmar": 0.70,
    }
    overall = pd.DataFrame([base_row, gp_row])
    theme_rows = []
    for theme in gp.STABILITY_THEMES:
        theme_rows.append({**base_row, "theme": theme})
        theme_rows.append({**gp_row, "theme": theme})
    theme = pd.DataFrame(theme_rows)
    rule = gp.Rule(gp.GPNode("feature", "style_score"), "high", 1.0, 0.0)

    acc = gp.acceptance(overall, theme, rule)

    assert acc["passed"] is False
    assert acc["checks"]["invested_ratio_at_least_95"] is False
    assert acc["checks"]["not_cash_cushion_only"] is False


def test_theme_stability_does_not_count_noop_as_stable() -> None:
    base_row = {
        "segment": "validation_2024",
        "strategy": "baseline_fixed",
        "theme": "新能源",
        "total_return": 0.10,
        "max_drawdown": -0.20,
        "return_drawdown": 0.50,
        "invested_ratio": 1.0,
        "invested_return": 0.10,
        "annualized_return": 0.10,
        "calmar": 0.50,
        "win_rate_vs_baseline": 1.0,
        "n_funds": 1,
    }
    candidate_row = {**base_row, "strategy": "candidate"}

    rows = gp.theme_stability_rows(pd.DataFrame([base_row, candidate_row]), "validation_2024", "candidate")

    assert rows == [
        {
            "theme": "新能源",
            "stable": False,
            "total_return_alpha": 0.0,
            "calmar_alpha": 0.0,
            "invested_ratio": 1.0,
        }
    ]
