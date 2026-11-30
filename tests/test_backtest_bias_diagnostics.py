from __future__ import annotations

from math import isclose

from scripts.backtest_bias_diagnostics import (
    _delta_distribution,
    _per_fund_compounded,
    distribution,
)


def _row(
    code: str,
    fold_id: str,
    *,
    strategy: str = "factor_t",
    cost_scenario: str = "base",
    total_return: float = 0.0,
    holdout: bool = False,
) -> dict[str, object]:
    return {
        "code": code,
        "fold_id": fold_id,
        "strategy": strategy,
        "cost_scenario": cost_scenario,
        "holdout": holdout,
        "metrics": {
            "total_return": total_return,
            "annualized_return": total_return,
            "alpha_vs_hold": total_return,
            "exposure_matched_alpha": total_return,
            "trade_count": 1,
            "turnover": 0.1,
            "mean_exposure": 0.2,
            "total_cost": 2.0,
        },
    }


def test_distribution_is_deterministic_and_interpolated() -> None:
    summary = distribution([0.0, 0.1, -0.1, 0.2])

    assert summary["count"] == 4
    assert summary["mean"] == 0.05
    assert summary["median"] == 0.05
    assert summary["positive_ratio"] == 0.5
    assert summary["negative_ratio"] == 0.25


def test_metric_deltas_read_nested_bridge_metrics() -> None:
    left = [_row("000001", "oos_01", total_return=0.03)]
    right = [_row("000001", "oos_01", strategy="hold", total_return=0.01)]

    result = _delta_distribution(left, right, ("total_return", "trade_count"))

    assert result["matched_rows"] == 1
    assert isclose(result["distributions"]["total_return"]["mean"], 0.02)
    assert result["distributions"]["trade_count"]["mean"] == 0.0


def test_oos_compounding_is_per_fund_and_fold_ordered() -> None:
    rows = [
        _row("000002", "oos_02", total_return=0.10),
        _row("000002", "oos_01", total_return=0.20),
        _row("000001", "oos_01", total_return=-0.10),
    ]

    result = _per_fund_compounded(rows, strategy="factor_t", cost_scenario="base")

    assert [item["code"] for item in result] == ["000001", "000002"]
    assert isclose(result[0]["compounded_return"], -0.1)
    assert isclose(result[1]["compounded_return"], 0.32)
