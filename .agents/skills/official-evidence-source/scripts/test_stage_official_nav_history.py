from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from stage_official_nav_history import _select_payload_family, stage_official_history


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _history_rows(count: int = 1_260) -> list[dict[str, str]]:
    first = date(2018, 1, 1)
    return [
        {
            "date": (first + timedelta(days=index * 2)).isoformat(),
            "unit_nav": "1.0000",
            "acc_nav": "1.1000",
            "row_locator": f"page=1; row={index + 2}",
        }
        for index in range(count)
    ]


def test_stage_selects_one_valid_route_family_without_concatenating_alternatives() -> None:
    valid_rows = _history_rows()
    selected, reasons = _select_payload_family([
        {
            "route_id": "download-descending",
            "scope": "official_nav_download_candidate",
            "nav_rows": list(reversed(valid_rows)),
        },
        {
            "route_id": "history-ascending",
            "scope": "official_nav_history_script_candidate",
            "nav_rows": valid_rows,
        },
    ])

    assert reasons == []
    assert [item["route_id"] for item in selected] == ["history-ascending"]
    assert selected[0]["nav_rows"][0]["date"] == "2018-01-01"


def test_stage_rejects_young_fund_before_using_full_payload(tmp_path: Path) -> None:
    round_root = tmp_path / "round"
    body_path = round_root / "observations" / "bodies" / "old.body"
    body_path.parent.mkdir(parents=True)
    body_path.write_bytes(b"old immutable body")
    body_hash = hashlib.sha256(body_path.read_bytes()).hexdigest()

    manifest = round_root / "manifest.json"
    official = round_root / "official.json"
    payload = round_root / "payload.json"
    transport = round_root / "transport.json"
    _write_json(manifest, {"targets": [
        {"fund_code": "012922", "catalog_name": "Young QDII"},
        {"fund_code": "000001", "catalog_name": "Old QDII"},
    ]})
    _write_json(official, [
        {
            "fund_code": "012922",
            "inception_date": "2022-01-11",
            "inception_evidence_locator": "detail:成立日期",
        },
        {
            "fund_code": "000001",
            "inception_date": "2018-01-01",
            "inception_evidence_locator": "detail:成立日期",
        },
    ])
    _write_json(payload, [{
        "fund_code": "000001",
        "route_id": "old-history-page-1",
        "format": "html_table",
        "parse_status": "PASS",
        "raw_body_path": "observations/bodies/old.body",
        "raw_body_sha256": body_hash,
        "field_observations": [
            {"semantic": "unit_nav", "locator": "header:unit"},
            {"semantic": "acc_nav", "locator": "header:acc"},
        ],
        "nav_rows": _history_rows(),
    }])
    _write_json(transport, [{"fund_code": "000001", "status": "PASS"}])
    output_root = tmp_path / "output"
    output_root.mkdir()

    summary = stage_official_history(
        manifest_path=manifest,
        payload_records_path=payload,
        official_records_path=official,
        transport_records_path=transport,
        output_root=output_root,
        body_root=round_root,
    )

    assert summary["staged_count"] == 1
    assert summary["qualified_count"] == 1
    rejected = json.loads((output_root / "rejected.json").read_text(encoding="utf-8"))
    assert rejected["012922"]["reasons"] == ["HISTORY_SHORTER_THAN_THRESHOLD"]
    assert (output_root / "staging" / "000001.csv").read_text(encoding="utf-8").splitlines()[0] == (
        "date,unit_nav,acc_nav"
    )
    assert not (output_root / "staging" / "012922.csv").exists()


def test_stage_rejects_codes_outside_frozen_manifest(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.json"
    official = tmp_path / "official.json"
    payload = tmp_path / "payload.json"
    _write_json(manifest, {"targets": [{"fund_code": "000001", "catalog_name": "QDII"}]})
    _write_json(official, [{"fund_code": "999999", "inception_date": "2018-01-01"}])
    _write_json(payload, [])
    output_root = tmp_path / "output"
    output_root.mkdir()

    with pytest.raises(ValueError, match="outside fixed manifest list"):
        stage_official_history(
            manifest_path=manifest,
            payload_records_path=payload,
            official_records_path=official,
            output_root=output_root,
        )


def test_stage_requires_explicit_inception_date(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.json"
    official = tmp_path / "official.json"
    payload = tmp_path / "payload.json"
    _write_json(manifest, {"targets": [{"fund_code": "000001", "catalog_name": "QDII"}]})
    _write_json(official, [{"fund_code": "000001"}])
    _write_json(payload, [])
    output_root = tmp_path / "output"
    output_root.mkdir()

    summary = stage_official_history(
        manifest_path=manifest,
        payload_records_path=payload,
        official_records_path=official,
        output_root=output_root,
    )
    assert summary["staged_count"] == 0
    rejected = json.loads((output_root / "rejected.json").read_text(encoding="utf-8"))
    assert rejected["000001"]["reasons"] == ["INCEPTION_DATE_NOT_PROVEN"]


def test_stage_requires_inception_evidence_locator(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.json"
    official = tmp_path / "official.json"
    payload = tmp_path / "payload.json"
    _write_json(manifest, {"targets": [{"fund_code": "000001", "catalog_name": "QDII"}]})
    _write_json(official, [{"fund_code": "000001", "inception_date": "2018-01-01"}])
    _write_json(payload, [])
    output_root = tmp_path / "output"
    output_root.mkdir()

    summary = stage_official_history(
        manifest_path=manifest,
        payload_records_path=payload,
        official_records_path=official,
        output_root=output_root,
    )
    assert summary["staged_count"] == 0
    rejected = json.loads((output_root / "rejected.json").read_text(encoding="utf-8"))
    assert rejected["000001"]["reasons"] == ["INCEPTION_EVIDENCE_LOCATOR_MISSING"]


def test_stage_rejects_missing_explicit_pagination_page(tmp_path: Path) -> None:
    round_root = tmp_path / "round"
    body_path = round_root / "observations" / "bodies" / "history.body"
    body_path.parent.mkdir(parents=True)
    body_path.write_bytes(b"history")
    body_hash = hashlib.sha256(body_path.read_bytes()).hexdigest()
    manifest = round_root / "manifest.json"
    official = round_root / "official.json"
    payload = round_root / "payload.json"
    _write_json(manifest, {"targets": [{"fund_code": "000001", "catalog_name": "QDII"}]})
    _write_json(official, [{
        "fund_code": "000001",
        "inception_date": "2018-01-01",
        "inception_evidence_locator": "official detail:成立日期",
    }])
    _write_json(payload, [{
        "fund_code": "000001",
        "route_id": "history-page-1",
        "format": "html_table",
        "parse_status": "PASS",
        "raw_body_path": "observations/bodies/history.body",
        "raw_body_sha256": body_hash,
        "pagination": {
            "total_pages": 2,
            "current_page": 1,
            "page_locator": "page=1",
            "total_pages_locator": "共 2 页",
        },
        "nav_rows": _history_rows(),
    }])
    output_root = tmp_path / "output"
    output_root.mkdir()

    summary = stage_official_history(
        manifest_path=manifest,
        payload_records_path=payload,
        official_records_path=official,
        output_root=output_root,
        body_root=round_root,
    )
    assert summary["staged_count"] == 0
    rejected = json.loads((output_root / "rejected.json").read_text(encoding="utf-8"))
    assert "PAGINATION_PAGE_MISSING" in rejected["000001"]["reasons"]
