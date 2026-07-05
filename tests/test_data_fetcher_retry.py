from __future__ import annotations

import time

import pytest
import pandas as pd

from core.data_fetcher import _with_retry, merge_optional_market_data


def test_with_retry_timeout_returns_before_worker_finishes() -> None:
    started = time.monotonic()

    def slow_call() -> str:
        time.sleep(10)
        return "late"

    with pytest.raises(TimeoutError, match="slow_call"):
        _with_retry(slow_call, retries=0, timeout_sec=1, label="slow_call")

    assert time.monotonic() - started < 2.5


def test_merge_optional_market_data_drops_stale_valuation() -> None:
    market = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-01-31", "2026-04-30", "2026-07-05"]),
            "sp500_close": [4800.0, 5000.0, 5200.0],
        }
    )
    valuation = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-01-31"]),
            "sp500_pe": [24.0],
            "sp500_cape": [35.0],
        }
    )

    merged = merge_optional_market_data(market, valuation, max_staleness_days=95)

    assert merged.loc[0, "sp500_pe"] == 24.0
    assert merged.loc[1, "sp500_cape"] == 35.0
    assert pd.isna(merged.loc[2, "sp500_pe"])
    assert pd.isna(merged.loc[2, "sp500_cape"])


def test_merge_optional_market_data_drops_stale_breadth() -> None:
    market = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-01", "2026-07-08", "2026-07-10"]),
            "sp500_close": [5200.0, 5210.0, 5220.0],
        }
    )
    breadth = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-01"]),
            "sp500_above_50dma_pct": [61.0],
            "sp500_above_200dma_pct": [54.0],
        }
    )

    merged = merge_optional_market_data(market, breadth, max_staleness_days=7)

    assert merged.loc[0, "sp500_above_50dma_pct"] == 61.0
    assert merged.loc[1, "sp500_above_200dma_pct"] == 54.0
    assert pd.isna(merged.loc[2, "sp500_above_50dma_pct"])
    assert pd.isna(merged.loc[2, "sp500_above_200dma_pct"])
