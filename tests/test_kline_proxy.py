from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from core.kline_proxy import (
    KLINE_PROXY_FACTORS,
    benchmark_spec,
    compute_kline_proxy_factors,
    normalize_ohlcv,
    proxy_coverage,
)


def ohlcv(count: int = 100) -> pd.DataFrame:
    dates = pd.date_range("2020-01-01", periods=count, freq="D")
    close = 100.0 + np.arange(count, dtype=float) * 0.2 + np.sin(np.arange(count) / 3.0)
    open_ = close - 0.2
    high = close + 1.0
    low = close - 1.0
    return pd.DataFrame(
        {
            "date": dates,
            "open": open_,
            "high": high,
            "low": low,
            "close": close,
            "volume": np.arange(count, dtype=float) + 1000.0,
        }
    )


def test_normalize_ohlcv_is_strict_and_does_not_fill() -> None:
    frame = ohlcv(3).iloc[[2, 0, 1]].copy()
    normalized = normalize_ohlcv(frame)
    assert normalized["date"].is_monotonic_increasing
    assert len(normalized) == 3

    bad = ohlcv(3)
    bad.loc[1, "high"] = bad.loc[1, "close"] - 1
    with pytest.raises(ValueError, match="high must cover"):
        normalize_ohlcv(bad)


def test_proxy_computes_the_three_missing_kline_dimensions() -> None:
    result = compute_kline_proxy_factors(
        ohlcv(),
        proxy_for="121002",
        proxy_id="000300",
        source="test.ohlcv",
    )
    assert list(result.columns) == ["date", *KLINE_PROXY_FACTORS]
    assert result.attrs["proxy_for"] == "121002"
    assert result.attrs["proxy_kind"] == "benchmark_index"
    assert result.attrs["research_only"] is True
    assert result.attrs["gate_unlock"] is False
    assert result.attrs["production_allowed"] is False
    assert result["atr_pct_14"].iloc[20] > 0
    assert result["adx_14"].iloc[40] >= 0
    assert result["obv_ratio_60"].iloc[-1] > 0


def test_future_ohlcv_does_not_change_past_proxy_factors() -> None:
    base = ohlcv(100)
    changed = pd.concat([base, ohlcv(20).assign(date=pd.date_range("2020-04-10", periods=20))], ignore_index=True)
    changed.loc[changed.index >= 100, "close"] += 500
    changed.loc[changed.index >= 100, "high"] += 500
    changed.loc[changed.index >= 100, "low"] += 500
    changed.loc[changed.index >= 100, "open"] += 500

    before = compute_kline_proxy_factors(
        base, proxy_for="121002", proxy_id="000300", source="test"
    )
    after = compute_kline_proxy_factors(
        changed, proxy_for="121002", proxy_id="000300", source="test"
    )
    pd.testing.assert_frame_equal(
        before[list(KLINE_PROXY_FACTORS)].iloc[:80].reset_index(drop=True),
        after[list(KLINE_PROXY_FACTORS)].iloc[:80].reset_index(drop=True),
    )


def test_benchmark_coverage_does_not_renormalize_missing_components() -> None:
    assert benchmark_spec("121002").total_weight == pytest.approx(1.0)
    coverage = proxy_coverage("121002", {"000300"})
    assert coverage["covered_weight"] == pytest.approx(0.75)
    assert coverage["uncovered_weight"] == pytest.approx(0.25)
    assert proxy_coverage("162201", set())["covered_weight"] == pytest.approx(0.0)


def test_proxy_factors_are_registered_as_market_research_candidates() -> None:
    from core.factor_registry import _register_kline_proxy

    registry = _register_kline_proxy()
    assert set(registry) == {
        "kline_proxy.atr_pct_14",
        "kline_proxy.adx_14",
        "kline_proxy.obv_ratio_60",
    }
    assert all(item.entity_level == "market" for item in registry.values())
    assert all(item.kind == "diagnostic" for item in registry.values())
    assert all(item.lifecycle == "candidate" for item in registry.values())
    assert all(item.selection_eligible is False for item in registry.values())
