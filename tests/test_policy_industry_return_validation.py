from __future__ import annotations

import pandas as pd

from scripts.research_policy_industry_return_validation import (
    cluster_positions,
    compute_stats,
    turnover_between,
)


def test_compute_stats_reports_negative_drawdown() -> None:
    idx = pd.date_range("2025-01-01", periods=3, freq="D")
    portfolio = pd.Series([0.10, -0.20, 0.10], index=idx)
    benchmark = pd.Series([0.0, 0.0, 0.0], index=idx)

    result = compute_stats(portfolio, benchmark)

    assert result is not None
    assert result["port"]["max_dd"] == -0.2
    assert result["bench"]["max_dd"] == 0.0


def test_turnover_between_equal_weight_sets() -> None:
    assert turnover_between({"a", "b"}, {"b", "c"}) == 0.5
    assert turnover_between(set(), {"a", "b"}) == 1.0


def test_cluster_positions_removes_overlapping_events() -> None:
    assert cluster_positions([1, 2, 11, 19, 30], min_gap=10) == [1, 11, 30]
