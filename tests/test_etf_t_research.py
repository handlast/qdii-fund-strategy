from __future__ import annotations

import pandas as pd
import pytest

from scripts.etf_t_research import (
    _public_metadata,
    _public_frame,
    load_etf_close,
    run_one,
    run_research,
)


def test_etf_close_is_explicit_and_never_index_metadata(tmp_path) -> None:
    path = tmp_path / "510050.csv"
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03"],
            "etf_close": [2.5, 2.51],
            "volume": [1, 1],
        }
    ).to_csv(path, index=False)

    etf_close = load_etf_close(path, symbol="510050")

    assert list(etf_close.columns) == ["date", "etf_close"]
    assert etf_close.attrs["instrument_type"] == "etf"
    assert etf_close.attrs["input_price_basis"] == "etf_close"
    assert etf_close.attrs["price_adjustment"] == "unadjusted_close"
    assert etf_close.attrs["research_only"] is True
    assert "index_close" not in etf_close.attrs


def test_etf_close_loader_rejects_index_close_only_input(tmp_path) -> None:
    path = tmp_path / "wrong.csv"
    pd.DataFrame({"date": ["2024-01-02"], "index_close": [100]}).to_csv(
        path, index=False
    )

    with pytest.raises(ValueError, match="etf_close"):
        load_etf_close(path)


def test_etf_close_loader_rejects_duplicate_dates(tmp_path) -> None:
    path = tmp_path / "duplicate.csv"
    pd.DataFrame(
        {"date": ["2024-01-02", "2024-01-02"], "etf_close": [2.5, 2.51]}
    ).to_csv(path, index=False)

    with pytest.raises(ValueError, match="duplicate dates"):
        load_etf_close(path)


def test_fixed_v1_to_v4_replay_uses_only_observed_future_rows() -> None:
    dates = pd.bdate_range("2020-01-01", periods=320)
    etf_close = pd.DataFrame(
        {
            "date": dates,
            "etf_close": 2.0 + pd.Series(range(len(dates)), dtype=float) / 100.0,
        }
    )

    for strategy in ("v1", "v2", "v3", "v4", "v5"):
        replay = run_one(etf_close, strategy=strategy)
        assert replay["result"]["assumptions"]["uses_same_day_execution"] is False
        assert replay["result"]["assumptions"]["fills_missing_nav"] is False
        for trade in replay["result"]["ledger"]:
            if trade.get("status") == "executed":
                assert trade["execution_date"] > trade["signal_date"]


def test_public_artifacts_keep_etf_price_names() -> None:
    frame = pd.DataFrame(
        {
            "unit_nav": [2.5],
            "execution_nav": [2.51],
        }
    )

    public = _public_frame(frame, ledger=True)

    assert list(public.columns) == ["etf_close", "execution_etf_close"]
    assert "index_close" not in public.columns


def test_public_metadata_uses_etf_labels() -> None:
    metadata = _public_metadata(
        {
            "column": "unit_nav",
            "execution": "signal_date_then_first_real_nav_strictly_later",
        }
    )

    assert metadata == {
        "column": "etf_close",
        "execution": "signal_date_then_first_observed_etf_close_strictly_later",
    }


def test_research_report_is_scoped_and_has_cost_model(tmp_path) -> None:
    input_dir = tmp_path / "input"
    output_root = tmp_path / "output"
    input_dir.mkdir()
    dates = pd.bdate_range("2020-01-01", periods=320)
    pd.DataFrame(
        {"date": dates, "etf_close": 2.0 + pd.Series(range(len(dates))) / 100.0}
    ).to_csv(input_dir / "510050.csv", index=False)

    report = run_research(
        input_dir=input_dir,
        output_root=output_root,
        run_id="test_run",
        symbols=["510050"],
        strategies=["v1"],
    )

    assert report["schema"] == "etf_t_research/1"
    assert report["price_basis"] == "etf_close"
    assert report["research_only"] is True
    assert report["gate_unlock"] is False
    assert report["production_allowed"] is False
    assert report["cost_scenarios"]["base_cost"]["effective_buy_drag_bps"] == 5.0
    assert (output_root / "test_run" / "510050" / "etf_close.csv").exists()
    assert not (output_root / "test_run" / "510050" / "index_close.csv").exists()
