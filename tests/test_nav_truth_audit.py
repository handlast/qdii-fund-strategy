from __future__ import annotations

import hashlib
import json
from pathlib import Path

from core.nav_truth_audit import (
    AuditConfig,
    _read_records,
    audit_nav_directory,
    audit_nav_file,
    classify_field_semantics,
    write_audit_report,
)


def test_cohort_selected_codes_are_accepted_as_target_list(tmp_path: Path) -> None:
    target_path = tmp_path / "cohort.json"
    target_path.write_text(
        json.dumps({"selected_codes": ["1", "000002"]}),
        encoding="utf-8",
    )

    records, errors = _read_records(target_path, "target_list")

    assert errors == []
    assert sorted(records) == ["000001", "000002"]


def _write_nav(
    directory: Path,
    code: str,
    *,
    columns: tuple[str, ...] = ("DWJZ", "LJJZ"),
    dates: tuple[str, ...] = (
        "2026-01-01",
        "2026-01-02",
        "2026-01-03",
        "2026-01-04",
    ),
    values: dict[str, tuple[str, ...]] | None = None,
    metadata: dict[str, object] | None = None,
    with_sidecar: bool = True,
) -> tuple[Path, Path]:
    values = values or {}
    csv_path = directory / f"{code}.csv"
    lines = [",".join(("FSRQ", *columns))]
    for index, date_value in enumerate(dates):
        fields = [date_value]
        for column in columns:
            fields.append(values.get(column, tuple("1.0" for _ in dates))[index])
        lines.append(",".join(fields))
    csv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    sidecar_path = directory / f"{code}.metadata.json"
    if with_sidecar:
        payload = dict(metadata or {})
        payload.setdefault("sha256", hashlib.sha256(csv_path.read_bytes()).hexdigest())
        sidecar_path.write_text(
            json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    return csv_path, sidecar_path


def _complete_metadata() -> dict[str, object]:
    return {
        "source_id": "official-manager-fixture",
        "source_family": "official_manager",
        "source_version": "2026-01",
        "currency": "CNY",
        "timezone": "Asia/Shanghai",
        "date_semantics": "valuation_date",
        "license_status": "permission_granted",
        "license_evidence_url": "https://manager.example/terms",
    }


def _complete_official() -> dict[str, object]:
    return {
        "fund_code": "000001",
        "name": "Fixture Fund",
        "share_class": "C (RMB)",
        "manager": "Fixture Manager",
        "official_url": "https://manager.example/fund/000001",
        "adjusted_nav_terms": "no explicit total-return NAV field in this fixture",
        "publication_date": "2026-01-02",
        "access_result": "HTTP 200 public official page",
        "evidence_locator": "page:nav-table:DWJZ/LJJZ",
        "source_type": "official_manager",
        "official_nav_fields": {"DWJZ": "unit_nav", "LJJZ": "acc_nav"},
        "first_visible_datetime": "2026-01-02T18:00:00+08:00",
        "revision_policy": "revisions are versioned by the official source",
        "official_samples": [
            {"FSRQ": "2026-01-02", "DWJZ": "1.0"},
            {"FSRQ": "2026-01-03", "DWJZ": "1.0"},
        ],
        "license_status": "permission_granted",
        "license_evidence_url": "https://manager.example/terms",
    }


def _complete_transport() -> dict[str, object]:
    return {
        "adapter": "akshare",
        "endpoint": "fund_open_fund_info_em",
        "params": {"基金代码": "000001"},
        "fetched_at": "2026-08-02T10:00:00+08:00",
        "upstream_host": "fund.eastmoney.com",
        "response_fields": ["FSRQ", "DWJZ", "LJJZ"],
        "http_status": 200,
        "sample_rows": [
            {"FSRQ": "2026-01-02", "DWJZ": "1.0"},
            {"FSRQ": "2026-01-03", "DWJZ": "1.0"},
        ],
    }


def _complete_coverage() -> dict[str, object]:
    return {
        "calendar": {
            "status": "PASS",
            "evidence_locator": "official calendar: fixture business-day rule",
        },
        "pagination": {
            "termination_status": "PASS",
            "total_pages": 1,
            "observed_pages": [1],
            "evidence_locator": "official history: one-page termination",
            "single_page": True,
        },
        "coverage": {
            "start": "2026-01-01",
            "end": "2026-01-04",
            "evidence_locator": "official history: fixture interval",
        },
    }


def test_raw_field_mapping_keeps_dwjz_ljjz_and_adjusted_strict() -> None:
    result = classify_field_semantics(["FSRQ", "DWJZ", "LJJZ", "adjusted_nav"])

    assert result["mapping"] == {
        "DWJZ": "unit_nav",
        "LJJZ": "acc_nav",
        "adjusted_nav": "adjusted_nav_candidate",
    }
    assert result["adjusted_nav_proven"] is False
    assert result["field_discipline"]["LJJZ"] == "acc_nav"


def test_official_field_conflict_cannot_promote_ljjz_to_adjusted(tmp_path: Path) -> None:
    csv_path, sidecar_path = _write_nav(
        tmp_path,
        "000009",
        metadata=_complete_metadata(),
    )
    official = _complete_official()
    official["fund_code"] = "000009"
    official["official_nav_fields"] = {"LJJZ": "adjusted_nav"}
    row = audit_nav_file(
        "000009",
        csv_path,
        sidecar_path=sidecar_path,
        official=official,
        config=AuditConfig(min_history_years=0),
    )

    assert row["field_semantics"]["status"] == "FAIL"
    assert row["field_semantics"]["reason"] == "LJJZ_CANNOT_BE_ADJUSTED_NAV"


def test_complete_offline_evidence_can_be_ready_without_network(tmp_path: Path) -> None:
    csv_path, sidecar_path = _write_nav(
        tmp_path,
        "000001",
        metadata=_complete_metadata(),
    )
    row = audit_nav_file(
        "000001",
        csv_path,
        sidecar_path=sidecar_path,
        official=_complete_official(),
        transport=_complete_transport(),
        as_of={"checks": [{"signal_date": "2026-01-03", "visible_nav_date": "2026-01-02"}]},
        coverage_record=_complete_coverage(),
        config=AuditConfig(min_history_years=0),
    )

    assert row["statuses"] == {
        "transport": "PASS",
        "identity": "PASS",
        "field_semantics": "PASS",
        "as_of": "PASS",
        "coverage": "PASS",
        "hash": "PASS",
        "license": "PASS",
    }
    assert row["overall_status"] == "READY_FOR_UNIT_NAV_RESEARCH"
    assert set(row["official_check"]) >= {
        "fund_code",
        "name",
        "share_class",
        "manager",
        "official_url",
        "official_nav_fields",
        "adjusted_nav_terms",
        "publication_date",
        "revision_policy",
        "access_result",
        "evidence_locator",
    }
    assert row["backtest_credibility"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert row["input_was_modified"] is False


def test_missing_metadata_duplicates_and_invalid_values_fail_closed(tmp_path: Path) -> None:
    missing_csv, missing_sidecar = _write_nav(tmp_path, "000002", with_sidecar=False)
    missing = audit_nav_file("000002", missing_csv, sidecar_path=missing_sidecar, config=AuditConfig(min_history_years=0))
    assert missing["hash"]["status"] == "FAIL"
    assert missing["identity"]["status"] == "UNKNOWN"

    bad_hash_csv, bad_hash_sidecar = _write_nav(tmp_path, "000003", metadata={"sha256": "0" * 64})
    bad_hash = audit_nav_file("000003", bad_hash_csv, sidecar_path=bad_hash_sidecar, config=AuditConfig(min_history_years=0))
    assert bad_hash["hash"]["reason"] == "CSV_SHA256_MISMATCH"

    duplicate_csv, duplicate_sidecar = _write_nav(
        tmp_path,
        "000004",
        dates=("2026-01-01", "2026-01-01", "2026-01-02", "2026-01-03"),
    )
    duplicate = audit_nav_file(
        "000004", duplicate_csv, sidecar_path=duplicate_sidecar, config=AuditConfig(min_history_years=0)
    )
    assert duplicate["coverage"]["status"] == "FAIL"
    assert "DATE_DUPLICATE" in duplicate["coverage"]["reason"]

    invalid_csv, invalid_sidecar = _write_nav(
        tmp_path,
        "000005",
        values={"DWJZ": ("1.0", "0", "1.0", "1.0")},
    )
    invalid = audit_nav_file(
        "000005", invalid_csv, sidecar_path=invalid_sidecar, config=AuditConfig(min_history_years=0)
    )
    assert invalid["local_field_semantics"]["local_status"] == "FAIL"
    assert invalid["coverage"]["status"] == "FAIL"


def test_coverage_stays_unknown_without_official_calendar_and_pagination_evidence(tmp_path: Path) -> None:
    csv_path, sidecar_path = _write_nav(tmp_path, "000010", metadata=_complete_metadata())
    missing = audit_nav_file(
        "000010",
        csv_path,
        sidecar_path=sidecar_path,
        config=AuditConfig(min_history_years=0),
    )
    assert missing["coverage"]["status"] == "UNKNOWN"
    assert "OFFICIAL_CALENDAR_NOT_PROVEN" in missing["coverage"]["reason"]
    assert "PAGINATION_TERMINATION_NOT_PROVEN" in missing["coverage"]["reason"]

    incomplete = audit_nav_file(
        "000010",
        csv_path,
        sidecar_path=sidecar_path,
        coverage_record={
            "calendar": {
                "status": "PASS",
                "evidence_locator": "official calendar fixture",
            },
            "pagination": {
                "termination_status": "PASS",
                "total_pages": 2,
                "observed_pages": [1],
                "evidence_locator": "only page 1",
            },
            "coverage": {
                "start": "2026-01-01",
                "end": "2026-01-04",
                "evidence_locator": "official interval fixture",
            },
        },
        config=AuditConfig(min_history_years=0),
    )
    assert incomplete["coverage"]["status"] == "UNKNOWN"
    assert "PAGINATION_TERMINATION_NOT_PROVEN" in incomplete["coverage"]["reason"]


def test_verified_official_calendar_explains_date_gaps(tmp_path: Path) -> None:
    csv_path, sidecar_path = _write_nav(tmp_path, "000010", metadata=_complete_metadata())
    coverage = _complete_coverage()
    coverage["calendar"]["status"] = "VERIFIED"
    result = audit_nav_file(
        "000010",
        csv_path,
        sidecar_path=sidecar_path,
        coverage_record=coverage,
        config=AuditConfig(min_history_years=0),
    )
    assert result["coverage"]["status"] == "PASS"
    assert "CALENDAR_GAPS_NOT_EXPLAINED" not in result["coverage"]["reason"]


def test_conflicting_aliases_are_reported_not_repaired(tmp_path: Path) -> None:
    csv_path, sidecar_path = _write_nav(
        tmp_path,
        "000006",
        columns=("unit_nav", "nav"),
        values={"unit_nav": ("1.0", "1.0", "1.0", "1.0"), "nav": ("1.0", "1.1", "1.0", "1.0")},
    )
    before = csv_path.read_bytes()
    row = audit_nav_file("000006", csv_path, sidecar_path=sidecar_path, config=AuditConfig(min_history_years=0))

    assert row["local_field_semantics"]["local_status"] == "FAIL"
    assert row["local_field_semantics"]["conflicts"]
    assert row["field_semantics"]["status"] == "UNKNOWN"
    assert csv_path.read_bytes() == before


def test_as_of_future_nav_is_a_conflict_and_missing_publication_rule_stays_unknown(tmp_path: Path) -> None:
    csv_path, sidecar_path = _write_nav(tmp_path, "000007", metadata=_complete_metadata())
    future = audit_nav_file(
        "000007",
        csv_path,
        sidecar_path=sidecar_path,
        official=_complete_official(),
        as_of={"checks": [{"signal_date": "2026-01-02", "visible_nav_date": "2026-01-02"}]},
        config=AuditConfig(min_history_years=0),
    )
    assert future["as_of"]["status"] == "FAIL"
    assert future["as_of"]["future_nav_not_used"] is False

    no_rule = _complete_official()
    no_rule.pop("first_visible_datetime")
    no_rule.pop("revision_policy")
    unknown = audit_nav_file(
        "000007",
        csv_path,
        sidecar_path=sidecar_path,
        official=no_rule,
        as_of={"checks": [{"signal_date": "2026-01-03", "visible_nav_date": "2026-01-02"}]},
        config=AuditConfig(min_history_years=0),
    )
    assert unknown["as_of"]["status"] == "UNKNOWN"
    assert unknown["as_of"]["future_nav_not_used"] is True


def test_directory_report_is_repeatable_and_writes_only_report_outputs(tmp_path: Path) -> None:
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    csv_path, sidecar_path = _write_nav(nav_dir, "000008", metadata=_complete_metadata())
    target_path = tmp_path / "targets.json"
    official_path = tmp_path / "official.json"
    transport_path = tmp_path / "transport.json"
    as_of_path = tmp_path / "as_of.json"
    coverage_path = tmp_path / "coverage.json"
    target_path.write_text(json.dumps([{"fund_code": "000008"}]), encoding="utf-8")
    official = _complete_official()
    official["fund_code"] = "000008"
    official_path.write_text(json.dumps([official]), encoding="utf-8")
    transport = _complete_transport()
    transport_path.write_text(json.dumps([dict(transport, fund_code="000008")]), encoding="utf-8")
    as_of_path.write_text(
        json.dumps([{"fund_code": "000008", "checks": [{"signal_date": "2026-01-03", "visible_nav_date": "2026-01-02"}]}]),
        encoding="utf-8",
    )
    coverage_path.write_text(
        json.dumps([dict(_complete_coverage(), fund_code="000008")]),
        encoding="utf-8",
    )
    before = {path: path.read_bytes() for path in (csv_path, sidecar_path)}

    kwargs = {
        "codes": [],
        "target_list_path": target_path,
        "official_records_path": official_path,
        "transport_records_path": transport_path,
        "as_of_records_path": as_of_path,
        "coverage_records_path": coverage_path,
        "config": AuditConfig(min_history_years=0, required_cohort_size=1),
    }
    first = audit_nav_directory(nav_dir, **kwargs)
    second = audit_nav_directory(nav_dir, **kwargs)
    assert first.result_hash == second.result_hash
    assert first.summary["cohort_status"] == "READY_FOR_RESEARCH"

    first_paths = write_audit_report(first, tmp_path / "out1")
    second_paths = write_audit_report(second, tmp_path / "out2")
    assert first_paths["audit_report"].read_bytes() == second_paths["audit_report"].read_bytes()
    assert first_paths["run_manifest"].read_bytes() == second_paths["run_manifest"].read_bytes()
    assert {path: path.read_bytes() for path in (csv_path, sidecar_path)} == before


def test_directory_rejects_evidence_code_outside_fixed_target_list(tmp_path: Path) -> None:
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    _write_nav(nav_dir, "000001", metadata=_complete_metadata())
    target_path = tmp_path / "targets.json"
    coverage_path = tmp_path / "coverage.json"
    target_path.write_text(json.dumps({"selected_codes": ["000001"]}), encoding="utf-8")
    coverage_path.write_text(
        json.dumps([dict(_complete_coverage(), fund_code="000002")]),
        encoding="utf-8",
    )
    report = audit_nav_directory(
        nav_dir,
        target_list_path=target_path,
        coverage_records_path=coverage_path,
        config=AuditConfig(min_history_years=0),
    )
    assert "coverage_records:CODE_OUTSIDE_FIXED_TARGET_LIST:000002" in report.summary["input_errors"]
