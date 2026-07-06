from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from scripts import backfill_acc_nav


def _valid_nav() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": ["2026-01-01", "2026-01-02", "2026-01-03"],
            "nav": [1.0, 1.01, 1.02],
            "unit_nav": [1.0, 1.01, 1.02],
            "daily_return_pct": [0.0, 1.0, 0.99],
            "acc_nav": [1.0, 1.11, 1.12],
        }
    )


def _patch_fetch(monkeypatch, df: pd.DataFrame) -> None:
    monkeypatch.setattr(backfill_acc_nav, "fetch_fund_nav_from_akshare", lambda code: df.copy())


def test_dry_run_is_default_and_does_not_write(tmp_path, monkeypatch) -> None:
    _patch_fetch(monkeypatch, _valid_nav())

    results = backfill_acc_nav.run_backfill(["012922"], nav_dir=tmp_path)

    assert len(results) == 1
    result = results[0]
    assert result.fund_code == "012922"
    assert result.fetched_rows == 3
    assert result.existing_rows == 0
    assert result.latest_date == "2026-01-03"
    assert result.has_acc_nav is True
    assert result.would_write is True
    assert result.skip_reason == ""
    assert result.wrote is False
    assert not (tmp_path / "012922.csv").exists()


def test_write_mode_writes_valid_acc_nav_without_daily_return(tmp_path, monkeypatch) -> None:
    _patch_fetch(monkeypatch, _valid_nav())

    result = backfill_acc_nav.run_backfill("012922", write=True, nav_dir=tmp_path)[0]

    assert result.wrote is True
    written = pd.read_csv(tmp_path / "012922.csv")
    assert list(written.columns) == ["date", "nav", "unit_nav", "daily_return_pct", "acc_nav"]
    assert "daily_return" not in written.columns
    assert "adjusted_nav" not in written.columns
    assert written["nav"].equals(written["unit_nav"])
    assert not written["acc_nav"].equals(written["unit_nav"])


@pytest.mark.parametrize(
    ("mutate", "reason"),
    [
        (lambda df: df.drop(columns=["unit_nav"]), "missing_required_columns:unit_nav"),
        (lambda df: df.drop(columns=["acc_nav"]), "missing_acc_nav"),
        (lambda df: df.assign(adjusted_nav=df["acc_nav"]), "adjusted_nav_not_allowed"),
        (lambda df: df.assign(date=["2026-01-01", "2026-01-01", "2026-01-03"]), "duplicate_date"),
        (lambda df: df.iloc[[1, 0, 2]].reset_index(drop=True), "date_not_ascending"),
        (lambda df: df.assign(nav=[1.0, 1.02, 1.02]), "nav_unit_nav_mismatch"),
        (lambda df: df.assign(acc_nav=[1.0, None, 1.12]), "acc_nav_incomplete"),
        (lambda df: df.assign(acc_nav=[1.0, 0.0, 1.12]), "acc_nav_non_positive"),
        (lambda df: df.assign(acc_nav=df["unit_nav"]), "acc_nav_matches_unit_nav"),
    ],
)
def test_invalid_frames_are_not_written(tmp_path, monkeypatch, mutate, reason) -> None:
    _patch_fetch(monkeypatch, mutate(_valid_nav()))

    result = backfill_acc_nav.run_backfill(["012922"], write=True, nav_dir=tmp_path)[0]

    assert result.would_write is False
    assert result.wrote is False
    assert result.skip_reason == reason
    assert not (tmp_path / "012922.csv").exists()


def test_rejects_fetch_with_fewer_rows_than_existing_file(tmp_path, monkeypatch) -> None:
    existing = pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=4).strftime("%Y-%m-%d"),
            "nav": [1.0, 1.01, 1.02, 1.03],
        }
    )
    existing.to_csv(tmp_path / "012922.csv", index=False)
    _patch_fetch(monkeypatch, _valid_nav())

    result = backfill_acc_nav.run_backfill(["012922"], write=True, nav_dir=tmp_path)[0]

    assert result.existing_rows == 4
    assert result.would_write is False
    assert result.wrote is False
    assert result.skip_reason == "fetched_rows_less_than_existing"
    after = pd.read_csv(tmp_path / "012922.csv")
    assert list(after.columns) == ["date", "nav"]


def test_all_equal_acc_nav_is_allowed_when_fetcher_marks_acc_nav_source(tmp_path, monkeypatch) -> None:
    df = _valid_nav().assign(acc_nav=lambda x: x["unit_nav"])
    df.attrs.update(
        {
            "acc_nav_available": True,
            "return_basis": "acc_nav",
            "acc_nav_source_indicator": "累计净值走势",
        }
    )
    _patch_fetch(monkeypatch, df)

    result = backfill_acc_nav.run_backfill(["012922"], write=True, nav_dir=tmp_path)[0]

    assert result.would_write is True
    assert result.wrote is True
    written = pd.read_csv(tmp_path / "012922.csv")
    assert written["acc_nav"].equals(written["unit_nav"])


def test_only_allows_initial_small_batch_codes() -> None:
    with pytest.raises(ValueError, match="只允许"):
        backfill_acc_nav.run_backfill(["000001"])
