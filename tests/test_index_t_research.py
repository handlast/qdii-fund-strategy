from __future__ import annotations

import pandas as pd
import pytest

from scripts.index_t_research import _strategy_frame, load_index_close, run_one


def test_index_close_is_explicitly_adapted_without_becoming_nav(tmp_path) -> None:
    path = tmp_path / "sh000300.csv"
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03"],
            "open": [100, 101],
            "close": [100, 101],
            "high": [101, 102],
            "low": [99, 100],
            "volume": [1, 1],
        }
    ).to_csv(path, index=False)

    index_close = load_index_close(path, symbol="sh000300")
    adapted = _strategy_frame(index_close)

    assert list(index_close.columns) == ["date", "index_close"]
    assert list(adapted.columns) == ["date", "unit_nav"]
    assert adapted.attrs["input_price_basis"] == "index_close"
    assert adapted.attrs["index_close_is_not_fund_nav"] is True
    assert adapted.attrs["tradable_proxy_required"] is True


def test_index_close_loader_rejects_duplicate_dates(tmp_path) -> None:
    path = tmp_path / "duplicate.csv"
    pd.DataFrame(
        {"date": ["2024-01-02", "2024-01-02"], "close": [100, 101]}
    ).to_csv(path, index=False)

    with pytest.raises(ValueError, match="duplicate dates"):
        load_index_close(path)


def test_fixed_v1_to_v4_replay_uses_only_observed_future_rows() -> None:
    dates = pd.bdate_range("2020-01-01", periods=320)
    index_close = pd.DataFrame(
        {"date": dates, "index_close": 100.0 + pd.Series(range(len(dates)), dtype=float)}
    )

    for strategy in ("v1", "v2", "v3", "v4", "v5"):
        replay = run_one(index_close, strategy=strategy)
        assert replay["result"]["assumptions"]["uses_same_day_execution"] is False
        assert replay["result"]["assumptions"]["fills_missing_nav"] is False
        for trade in replay["result"]["ledger"]:
            if trade.get("status") == "executed":
                assert trade["execution_date"] > trade["signal_date"]
