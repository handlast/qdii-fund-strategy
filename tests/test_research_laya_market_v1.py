from __future__ import annotations

import pandas as pd
import pytest

from scripts import research_laya_market_v1 as market


def test_percentile_rank_is_deterministic_and_bounded() -> None:
    ranked = market.percentile_rank(pd.Series([3.0, 1.0, 2.0], index=list("abc")))

    assert ranked.to_dict() == pytest.approx({"a": 1.0, "b": 0.0, "c": 0.5})


def test_metric_summary_uses_compounded_returns() -> None:
    result = market.metric_summary(pd.Series([0.10, -0.05, 0.02]))

    assert result["months"] == 3
    assert result["cumulative_return"] == pytest.approx(1.1 * 0.95 * 1.02 - 1)
    assert result["max_drawdown"] <= 0


def test_entry_dates_are_strictly_after_month_end() -> None:
    calendar = pd.DatetimeIndex(
        ["2023-01-31", "2023-02-01", "2023-02-28", "2023-03-01"]
    )

    entries = market.entry_dates(calendar)

    assert entries[pd.Period("2023-01", freq="M")] == pd.Timestamp("2023-02-01")
    assert entries[pd.Period("2023-02", freq="M")] == pd.Timestamp("2023-03-01")
