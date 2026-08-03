from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from core.data_fetcher import write_nav_csv_with_metadata
from core.interface_observations import (
    INTERFACE_EXPLICIT_OBSERVED,
    INTERFACE_NOT_OBSERVED,
    UNKNOWN,
    audit_interface_observations,
)
from core.metrics import (
    NavBasisError,
    load_nav_source_metadata,
    validate_interface_observed_research_contract,
)
from core.nav_research_catalog import ScreeningConfig, screen_nav_directory
from scripts import research_factor_t_bridge as bridge

import sys

HARVESTER_SCRIPT_DIR = Path(__file__).resolve().parents[1] / ".agents" / "skills" / "nav-source-harvester" / "scripts"
if str(HARVESTER_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(HARVESTER_SCRIPT_DIR))
import batch_fetch  # noqa: E402


def _dates(count: int) -> list[str]:
    first = date(2020, 1, 1)
    return [(first + timedelta(days=index)).isoformat() for index in range(count)]


def _observations(
    dates: list[str],
    *,
    code: str = "000001",
    field: str = "unit_nav",
    values: list[float] | None = None,
    response_sha256: str = "a" * 64,
) -> list[dict[str, object]]:
    values = values or [1.0 + index / 1000 for index in range(len(dates))]
    return [
        {
            "observation_status": INTERFACE_EXPLICIT_OBSERVED,
            "fund_code": code,
            "target_fund_code": code,
            "fund_code_match": True,
            "date": raw_date,
            "date_raw": raw_date,
            "date_match": True,
            "nav_field": field,
            "raw_field_name": "DWJZ",
            "field_position": f"$.data[{index}].DWJZ",
            "raw_value": str(values[index]),
            "value": values[index],
            "request_url": "https://api.example.invalid/nav",
            "request_params": {"page": 1, "code": code},
            "request_params_fingerprint": hashlib.sha256(
                json.dumps(
                    {"page": 1, "code": code},
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            ).hexdigest(),
            "http_status": 200,
            "final_host": "api.example.invalid",
            "retrieved_at_utc": "2026-08-03T00:00:00Z",
            "response_sha256": response_sha256,
        }
        for index, raw_date in enumerate(dates)
    ]


def _write_nav_with_interface(
    directory: Path,
    code: str,
    count: int,
    *,
    field: str = "unit_nav",
    values: list[float] | None = None,
    observations: list[dict[str, object]] | None = None,
    semantics_proven: bool = False,
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    dates = _dates(count)
    values = values or [1.0 + index / 1000 for index in range(count)]
    frame = pd.DataFrame({"date": dates, field: values})
    path = directory / f"{code}.csv"
    metadata = {
        "interface_observation_status": INTERFACE_EXPLICIT_OBSERVED,
        "interface_observed_research_only": True,
        "interface_observations": observations or _observations(
            dates, code=code, field=field, values=values
        ),
        "adjusted_nav_semantics_proven": semantics_proven,
    }
    write_nav_csv_with_metadata(frame, path, source_metadata=metadata)
    return path


def test_interface_parser_distinguishes_exact_row_absence_and_failures() -> None:
    body = json.dumps(
        {"data": [{"fund_code": "1", "date": "2026-08-02T00:00:00Z", "DWJZ": "1.25"}]}
    ).encode("utf-8")
    observed = batch_fetch.parse_interface_response(
        body,
        target_code="000001",
        request_url="https://api.example.invalid/nav",
        request_params={"page": 1},
        http_status=200,
        final_host="api.example.invalid",
        retrieved_at_utc="2026-08-03T00:00:00Z",
        parser={"field_map": {"DWJZ": "unit_nav"}},
    )
    assert observed["interface_observation_status"] == INTERFACE_EXPLICIT_OBSERVED
    assert observed["observations"][0]["fund_code_match"] is True
    assert observed["observations"][0]["field_position"] == "$.data[0].DWJZ"
    expected_hash = hashlib.sha256(body).hexdigest()
    assert observed["observations"][0]["response_sha256"] == expected_hash

    absent = batch_fetch.parse_interface_response(
        b'{"data":[{"fund_code":"000002","date":"2026-08-02","DWJZ":"1.25"}]}',
        target_code="000001",
        request_url="https://api.example.invalid/nav",
        request_params={},
        http_status=200,
        final_host="api.example.invalid",
        retrieved_at_utc="2026-08-03T00:00:00Z",
    )
    assert absent["interface_observation_status"] == INTERFACE_NOT_OBSERVED

    for status, failed_body, http_status in (
        (UNKNOWN, b'{"message":"challenge"}', 200),
        (UNKNOWN, b"not-json", 200),
        (UNKNOWN, b'{"data":[]}', 403),
    ):
        result = batch_fetch.parse_interface_response(
            failed_body,
            target_code="000001",
            request_url="https://api.example.invalid/nav",
            request_params={},
            http_status=http_status,
            final_host="api.example.invalid",
            retrieved_at_utc="2026-08-03T00:00:00Z",
        )
        assert result["interface_observation_status"] == status
        assert result["observations"] == []


def test_interface_artifact_jsonl_and_index_round_trip_request_and_response_provenance(
    tmp_path: Path,
) -> None:
    dates = ["2026-08-01", "2026-08-02"]
    record = {
        "target_id": "target-000001",
        "fund_code": "000001",
        "requested_url": "https://api.example.invalid/nav",
        "selected_url": "https://api.example.invalid/nav?page=1",
        "http_status": 200,
        "final_host": "api.example.invalid",
        "retrieved_at_utc": "2026-08-03T00:00:00Z",
        "interface_request_params_fingerprint": "b" * 64,
        "interface_observation_status": INTERFACE_EXPLICIT_OBSERVED,
        "interface_observation_count": 2,
        "interface_unique_date_count": 2,
        "interface_date_start": dates[0],
        "interface_date_end": dates[-1],
        "interface_response_sha256": ["c" * 64],
        "interface_observations": _observations(
            dates, response_sha256="c" * 64
        ),
    }
    index, jsonl_hash, index_hash = batch_fetch._write_interface_artifacts(
        tmp_path, [record]
    )
    assert index["targets"][0]["jsonl_line_start"] == 1
    assert index["targets"][0]["jsonl_line_end"] == 2
    assert index["observation_file_sha256"] == jsonl_hash
    assert len(index_hash) == 64
    rows = [
        json.loads(line)
        for line in (tmp_path / "interface_observations.jsonl").read_text(
            encoding="utf-8"
        ).splitlines()
    ]
    assert [row["record_type"] for row in rows] == ["observation", "observation"]
    assert rows[0]["request_url"] == "https://api.example.invalid/nav"
    assert rows[0]["response_sha256"] == "c" * 64
    assert json.loads(
        (tmp_path / "interface_observation_index.json").read_text(encoding="utf-8")
    )["observation_file_sha256"] == jsonl_hash


def test_interface_observation_audit_keeps_unit_acc_and_adjusted_lanes_separate() -> None:
    dates = _dates(252)
    unit = _observations(dates, field="unit_nav")
    acc = _observations(dates, field="acc_nav")
    rows = [
        {"date": raw_date, "unit_nav": 1.0 + index / 1000, "acc_nav": 1.0 + index / 1000}
        for index, raw_date in enumerate(dates)
    ]
    unit_audit = audit_interface_observations(
        "000001", rows, unit, expected_field="unit_nav"
    )
    acc_audit = audit_interface_observations(
        "000001", rows, acc, expected_field="acc_nav"
    )
    assert unit_audit["valid"] is True
    assert acc_audit["valid"] is True

    adjusted = _observations(dates, field="adjusted_nav")
    adjusted_audit = audit_interface_observations(
        "000001",
        [{"date": raw_date, "adjusted_nav": 1.0 + index / 1000} for index, raw_date in enumerate(dates)],
        adjusted,
        expected_field="adjusted_nav",
    )
    assert adjusted_audit["valid"] is False
    assert "ADJUSTED_NAV_SEMANTICS_NOT_PROVEN" in adjusted_audit["reasons"]


def test_interface_contract_requires_hash_and_252_unique_positive_bound_rows() -> None:
    dates = _dates(252)
    frame = pd.DataFrame(
        {"date": dates, "unit_nav": [1.0 + index / 1000 for index in range(252)]}
    )
    metadata = {
        "sha256": "b" * 64,
        "sha256_verified": True,
        "interface_observation_status": INTERFACE_EXPLICIT_OBSERVED,
        "interface_observations": _observations(dates),
    }
    accepted = validate_interface_observed_research_contract(
        {"000001": frame}, metadata_by_code={"000001": metadata}
    )
    assert accepted["interface_observed_research_only"] is True
    assert accepted["source_credibility"] == "UNVERIFIED"
    assert accepted["gate_unlock"] is False
    assert accepted["production_allowed"] is False
    assert accepted["interface_provenance_by_code"]["000001"]["unique_date_count"] == 252

    with pytest.raises(NavBasisError, match="verified CSV sha256"):
        validate_interface_observed_research_contract(
            {"000001": frame},
            metadata_by_code={"000001": {**metadata, "sha256_verified": False}},
        )

    short_dates = _dates(251)
    short_frame = frame.iloc[:251].copy()
    with pytest.raises(NavBasisError, match="BELOW_MINIMUM"):
        validate_interface_observed_research_contract(
            {"000001": short_frame},
            metadata_by_code={
                "000001": {
                    **metadata,
                    "interface_observations": _observations(short_dates),
                }
            },
        )

    duplicate_rows = [{"date": "2020-01-01", "unit_nav": 1.0}, {"date": "2020-01-01", "unit_nav": 1.0}]
    duplicate_audit = audit_interface_observations(
        "000001",
        duplicate_rows,
        _observations(["2020-01-01"]),
        expected_field="unit_nav",
        minimum_observations=1,
    )
    assert duplicate_audit["valid"] is False
    assert "CSV_DATE_DUPLICATE" in duplicate_audit["reasons"]

    invalid_audit = audit_interface_observations(
        "000001",
        [{"date": "2020-01-01", "unit_nav": 0}],
        _observations(["2020-01-01"], values=[0.0]),
        expected_field="unit_nav",
        minimum_observations=1,
    )
    assert invalid_audit["valid"] is False
    assert "CSV_UNIT_NAV_INVALID" in invalid_audit["reasons"]


def test_sidecar_round_trip_preserves_observation_provenance_without_promoting_old_sidecars(
    tmp_path: Path,
) -> None:
    dates = _dates(252)
    path = _write_nav_with_interface(tmp_path, "000001", 252)
    payload = json.loads(path.with_suffix(".metadata.json").read_text(encoding="utf-8"))
    assert payload["interface_observation_status"] == INTERFACE_EXPLICIT_OBSERVED
    assert payload["interface_observed_research_only"] is True
    assert len(payload["interface_observations"]) == 252
    assert payload["interface_response_sha256"] == ["a" * 64]
    assert payload["interface_date_start"] == dates[0]
    assert payload["interface_date_end"] == dates[-1]

    old_path = tmp_path / "000002.csv"
    pd.DataFrame({"date": dates, "unit_nav": [1.0] * 252}).to_csv(old_path, index=False)
    old_metadata = load_nav_source_metadata("000002", old_path)
    assert old_metadata == {}


def test_catalog_marks_251_cold_start_and_252_as_interface_research_candidate(tmp_path: Path) -> None:
    _write_nav_with_interface(tmp_path, "000010", 251)
    _write_nav_with_interface(tmp_path, "000011", 252)
    result = screen_nav_directory(
        tmp_path,
        config=ScreeningConfig(
            basis="unit",
            min_history_years=0,
            research_input_lane="interface_observed_research_only",
        ),
    )
    rows = {row["code"]: row for row in result.catalog}
    assert rows["000010"]["status"] == "COLD_START_NOT_ADMITTED"
    assert rows["000010"]["interface_observed_research_only"] is False
    assert rows["000011"]["status"] in {"RESEARCH_CANDIDATE", "ADVANCED_AUDIT_QUEUE"}
    assert rows["000011"]["interface_observed_research_only"] is True
    assert rows["000011"]["source_credibility_status"] == "UNVERIFIED"
    assert rows["000011"]["gate_unlock"] is False
    assert rows["000011"]["production_allowed"] is False


def test_bridge_interface_lane_returns_cold_start_without_changing_gate_flags() -> None:
    dates = pd.date_range("2020-01-01", periods=251, freq="D")
    series = pd.Series(
        [1.0 + index / 1000 for index in range(251)], index=dates, name="unit_nav"
    )
    report = bridge.run_research(
        {"000001": series},
        config=bridge.BridgeConfig(
            required_cohort_size=1,
            research_input_lane="interface_observed_research_only",
        ),
        metadata_by_code={
            "000001": {
                "sha256": "c" * 64,
                "sha256_verified": True,
                "interface_observation_status": INTERFACE_EXPLICIT_OBSERVED,
                "interface_observed_research_only": True,
                "interface_observations": _observations(
                    [value.strftime("%Y-%m-%d") for value in dates]
                ),
            }
        },
    )
    assert report["status"] == "COLD_START_NOT_ADMITTED"
    assert report["research_only"] is True
    assert report["interface_observed_research_only"] is True
    assert report["gate_unlock"] is False
    assert report["optimization_allowed"] is False
    assert report["shadow_allowed"] is False
    assert report["production_allowed"] is False
    assert report["input_provenance"]["source_credibility"] == "UNVERIFIED"
