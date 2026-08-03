import hashlib
import json
import sys
import types

import pandas as pd
import pytest

from core.data_fetcher import (
    fetch_fund_nav_from_akshare,
    load_nav_csv_with_metadata,
    write_nav_metadata_sidecar,
    write_nav_csv_with_metadata,
)
from core.metrics import NavBasisError, load_nav_source_metadata, validate_nav_aggregation_contract


def _source_metadata() -> dict[str, str]:
    return {
        "source_id": "fixture-source",
        "source_family": "fixture",
        "source_version": "2026-07-31",
        "currency": "CNY",
        "timezone": "Asia/Shanghai",
        "date_semantics": "fund_nav_date",
        "sha256": "0" * 64,
    }


def _install_fake_akshare(monkeypatch, *, partial_acc: bool = False) -> None:
    dates = ["2024-01-01", "2024-01-02", "2024-01-03"]

    def fund_open_fund_info_em(*, symbol: str, indicator: str, period: str) -> pd.DataFrame:
        assert symbol == "012922"
        assert period == "成立来"
        if indicator == "单位净值走势":
            return pd.DataFrame(
                {
                    "净值日期": dates,
                    "单位净值": [1.0, 1.1, 1.2],
                    "日增长率": ["0.0%", "10.0%", "9.1%"],
                }
            )
        if indicator == "累计净值走势":
            acc_dates = dates[:2] if partial_acc else dates
            return pd.DataFrame(
                {
                    "净值日期": acc_dates,
                    "累计净值": [1.0, 1.1][: len(acc_dates)]
                    if partial_acc
                    else [1.0, 1.1, 1.2],
                }
            )
        raise AssertionError(f"unexpected indicator: {indicator}")

    monkeypatch.setitem(
        sys.modules,
        "akshare",
        types.SimpleNamespace(fund_open_fund_info_em=fund_open_fund_info_em),
    )


def test_fetch_keeps_unit_and_acc_and_attaches_explicit_metadata(monkeypatch) -> None:
    _install_fake_akshare(monkeypatch)

    frame = fetch_fund_nav_from_akshare(
        "012922",
        source_metadata=_source_metadata(),
    )

    assert list(frame.columns) == ["date", "nav", "unit_nav", "daily_return_pct", "acc_nav"]
    assert frame.attrs["execution_nav_basis"] == "unit_nav"
    assert frame.attrs["return_basis"] == "acc_nav"
    assert frame.attrs["source_metadata"]["source_version"] == "2026-07-31"


def test_write_sidecar_uses_actual_csv_sha_and_round_trips_metadata(tmp_path) -> None:
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-02"]),
            "nav": [1.0, 1.1],
            "unit_nav": [1.0, 1.1],
            "acc_nav": [1.0, 1.1],
        }
    )
    path = tmp_path / "012922.csv"

    metadata = write_nav_csv_with_metadata(frame, path, source_metadata=_source_metadata())
    expected_sha = hashlib.sha256(path.read_bytes()).hexdigest()
    sidecar_path = path.with_suffix(".metadata.json")
    csv_bytes = path.read_bytes()
    sidecar_bytes = sidecar_path.read_bytes()
    payload = json.loads(sidecar_bytes.decode("utf-8"))
    loaded = load_nav_csv_with_metadata(path, parse_dates=["date"])
    loaded_metadata = load_nav_source_metadata("012922", path)

    write_nav_csv_with_metadata(frame, path, source_metadata=_source_metadata())

    assert metadata["sha256"] == expected_sha
    assert payload["sha256"] == expected_sha
    assert payload["source_metadata_complete"] is True
    assert payload["return_basis"] == "acc_nav_research_only"
    assert payload["adjusted_nav_semantics_proven"] is False
    assert loaded.attrs["source_metadata"]["sha256_verified"] is True
    assert loaded_metadata["source_version"] == "2026-07-31"
    assert loaded_metadata["sha256_verified"] is True
    assert path.read_bytes() == csv_bytes
    assert sidecar_path.read_bytes() == sidecar_bytes


def test_missing_fields_are_recorded_as_missing_and_unknown_does_not_pass_contract(tmp_path) -> None:
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-02"]),
            "nav": [1.0, 1.1],
            "unit_nav": [1.0, 1.1],
        }
    )
    path = tmp_path / "unknown.csv"
    payload = write_nav_csv_with_metadata(frame, path)

    assert "source_id" in payload["missing_source_metadata"]
    assert payload["source_id"] is None
    assert payload["return_basis"] == "unit_nav_unadjusted_research_only"

    loaded = load_nav_csv_with_metadata(path, parse_dates=["date"])
    selected = loaded.set_index("date")["unit_nav"]
    selected.attrs["return_basis"] = "unit_nav_unadjusted_research_only"
    selected.attrs["source_metadata"] = {
        field: "UNKNOWN"
        for field in (
            "source_id",
            "source_family",
            "source_version",
            "currency",
            "timezone",
            "date_semantics",
        )
    }
    selected.attrs["source_metadata"]["sha256"] = payload["sha256"]
    with pytest.raises(NavBasisError, match="source metadata missing"):
        validate_nav_aggregation_contract({"unknown": selected}, context="fixture")


def test_partial_acc_coverage_falls_back_to_unit_without_promotion(monkeypatch, tmp_path) -> None:
    _install_fake_akshare(monkeypatch, partial_acc=True)
    frame = fetch_fund_nav_from_akshare("012922")

    assert "acc_nav" not in frame.columns
    assert frame.attrs["acc_nav_available"] is False
    path = tmp_path / "012922.csv"
    payload = write_nav_csv_with_metadata(frame, path)
    assert payload["nav_basis_used"] == "unit_nav"
    assert payload["return_basis"] == "unit_nav_unadjusted_research_only"
    assert payload["adjusted_nav_semantics_proven"] is False


def test_adjusted_column_requires_explicit_semantics_proof(tmp_path) -> None:
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-02"]),
            "unit_nav": [1.0, 1.1],
            "adjusted_nav": [1.0, 1.2],
        }
    )
    with pytest.raises(ValueError, match="semantics proof"):
        write_nav_csv_with_metadata(frame, tmp_path / "unproven.csv")

    metadata = _source_metadata()
    metadata["adjusted_nav_semantics_proven"] = True
    payload = write_nav_csv_with_metadata(frame, tmp_path / "proven.csv", source_metadata=metadata)
    assert payload["nav_basis_used"] == "adjusted_nav"
    assert payload["return_basis"] == "adjusted_nav_research_candidate"


def test_sidecar_only_preserves_existing_csv_and_keeps_research_boundary(tmp_path) -> None:
    frame = pd.DataFrame(
        {
            "date": ["2024-01-01", "2024-01-02"],
            "nav": [1.0, 1.1],
            "unit_nav": [1.0, 1.1],
            "daily_return_pct": [0.0, 10.0],
            "acc_nav": [1.0, 1.2],
        }
    )
    path = tmp_path / "sidecar-only.csv"
    frame.to_csv(path, index=False)
    before = path.read_bytes()

    metadata = write_nav_metadata_sidecar(path)

    assert path.read_bytes() == before
    assert metadata["sha256"] == hashlib.sha256(before).hexdigest()
    assert metadata["row_count"] == 2
    assert metadata["columns"] == ["date", "nav", "unit_nav", "daily_return_pct", "acc_nav"]
    assert metadata["coverage_start"] == "2024-01-01"
    assert metadata["coverage_end"] == "2024-01-02"
    assert metadata["return_basis"] == "acc_nav_research_only"
    assert metadata["acc_nav_basis"] == "acc_nav_research_only"
    assert metadata["adjusted_nav_semantics_proven"] is False
    assert metadata["research_only"] is True
    assert metadata["production_allowed"] is False
    assert metadata["gate_unlock"] is False
    assert metadata["source_metadata_complete"] is False
    assert set(metadata["missing_source_metadata"]) == {
        "source_id",
        "source_family",
        "source_version",
        "currency",
        "timezone",
        "date_semantics",
    }
    assert "adjusted_nav" not in metadata["columns"]
    assert path.with_suffix(".metadata.json").is_file()
