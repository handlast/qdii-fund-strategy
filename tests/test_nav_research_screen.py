from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from core.nav_research_catalog import (
    ScreeningConfig,
    screen_nav_directory,
)


def _dates(start: str, count: int) -> list[str]:
    first = date.fromisoformat(start)
    return [(first + timedelta(days=index)).isoformat() for index in range(count)]


def _write_nav(
    directory: Path,
    code: str,
    dates: list[str],
    *,
    columns: tuple[str, ...] = ("unit_nav",),
    values: dict[str, list[object]] | None = None,
    sidecar: dict[str, object] | None = None,
    sidecar_name: str | None = None,
) -> tuple[Path, Path]:
    values = values or {}
    path = directory / f"{code}.csv"
    lines = [",".join(("date", *columns))]
    for index, raw_date in enumerate(dates):
        fields = [raw_date]
        for column in columns:
            fields.append(str(values.get(column, [1.0] * len(dates))[index]))
        lines.append(",".join(fields))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    metadata = dict(sidecar or {})
    metadata.setdefault("sha256", hashlib.sha256(path.read_bytes()).hexdigest())
    metadata_path = directory / (sidecar_name or f"{code}.metadata.json")
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    return path, metadata_path


def test_unit_acc_and_adjusted_lanes_stay_separate(tmp_path: Path) -> None:
    dates = _dates("2020-01-01", 252)
    _write_nav(tmp_path, "000001", dates, columns=("unit_nav",))
    _write_nav(tmp_path, "000002", dates, columns=("acc_nav",))
    _write_nav(tmp_path, "000003", dates, columns=("unit_nav", "acc_nav"))

    result = screen_nav_directory(
        tmp_path,
        config=ScreeningConfig(min_history_years=3),
    )
    rows = {row["code"]: row for row in result.catalog}

    assert all(row["status"] in {"RESEARCH_CANDIDATE", "ADVANCED_AUDIT_QUEUE"} for row in rows.values())
    assert rows["000001"]["unit_nav_lane"] == "PASS"
    assert rows["000001"]["acc_nav_lane"] == "UNAVAILABLE"
    assert rows["000002"]["unit_nav_lane"] == "UNAVAILABLE"
    assert rows["000002"]["acc_nav_lane"] == "PASS"
    assert rows["000003"]["unit_nav_lane"] == "PASS"
    assert rows["000003"]["acc_nav_lane"] == "PASS"
    assert rows["000002"]["selected_basis"] == "acc_nav_research_only"
    assert all(row["adjusted_nav_lane"] == "UNAVAILABLE" for row in rows.values())
    assert all(row["adjusted_nav_semantics_proven"] is False for row in rows.values())


def test_unit_nav_does_not_fallback_to_legacy_nav_when_unit_column_exists(tmp_path: Path) -> None:
    dates = _dates("2020-01-01", 252)
    _write_nav(
        tmp_path,
        "000004",
        dates,
        columns=("nav", "unit_nav"),
        values={"nav": [1.0] * len(dates), "unit_nav": [0.0] * len(dates)},
    )
    blocked = screen_nav_directory(tmp_path)
    row = blocked.catalog[0]
    assert row["unit_nav_column"] == "unit_nav"
    assert row["unit_nav_lane"] == "BLOCKED"
    assert row["status"] == "BLOCKED"

    tmp_path.joinpath("000004.csv").write_text(
        "date,nav\n" + "\n".join(f"{raw_date},1.0" for raw_date in dates) + "\n",
        encoding="utf-8",
    )
    metadata_path = tmp_path / "000004.metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["sha256"] = hashlib.sha256((tmp_path / "000004.csv").read_bytes()).hexdigest()
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    legacy = screen_nav_directory(tmp_path)
    row = legacy.catalog[0]
    assert row["unit_nav_column"] == "nav"
    assert row["unit_nav_lane"] == "PASS"


def test_unproven_adjusted_nav_is_not_selected(tmp_path: Path) -> None:
    dates = _dates("2020-01-01", 252)
    _write_nav(
        tmp_path,
        "000010",
        dates,
        columns=("unit_nav", "adjusted_nav"),
        sidecar={"adjusted_nav_semantics_proven": False},
    )

    both = screen_nav_directory(tmp_path, config=ScreeningConfig())
    row = both.catalog[0]
    assert row["status"] == "ADVANCED_AUDIT_QUEUE"
    assert row["unit_nav_lane"] == "PASS"
    assert row["adjusted_nav_lane"] == "BLOCKED"
    assert "ADJUSTED_NAV_SEMANTICS_NOT_PROVEN" in row["warning_reasons"]
    assert row["selected_basis"] == "unit_nav_unadjusted_research_only"

    adjusted = screen_nav_directory(tmp_path, config=ScreeningConfig(basis="adjusted"))
    assert adjusted.catalog[0]["status"] == "BLOCKED"
    assert any("SEMANTICS_NOT_PROVEN" in reason for reason in adjusted.catalog[0]["block_reasons"])

    _write_nav(
        tmp_path,
        "000011",
        dates,
        columns=("adjusted_nav",),
        sidecar={"adjusted_nav_semantics_proven": True},
    )
    adjusted = screen_nav_directory(tmp_path, config=ScreeningConfig(basis="adjusted"))
    rows = {row["code"]: row for row in adjusted.catalog}
    assert rows["000011"]["status"] == "ADVANCED_AUDIT_QUEUE"
    assert rows["000011"]["adjusted_nav_lane"] == "PASS"


@pytest.mark.parametrize(
    ("code", "dates", "values", "expected"),
    [
        ("000020", ["2020-01-01", "2020-01-02", "2020-01-02"], None, "DATE_DUPLICATE"),
        ("000021", ["2020-01-02", "2020-01-01", "2020-01-03"], None, "DATE_NOT_STRICTLY_INCREASING"),
        ("000022", ["2020-01-01", "not-a-date"], None, "DATE_INVALID_OR_MISSING"),
        ("000023", ["2020-01-01", "2020-01-02"], [1.0, 0.0], "NAV_NOT_COMPLETE_POSITIVE"),
    ],
)
def test_hard_date_and_nav_integrity_blocks(
    tmp_path: Path,
    code: str,
    dates: list[str],
    values: list[object] | None,
    expected: str,
) -> None:
    _write_nav(
        tmp_path,
        code,
        dates,
        values={"unit_nav": values} if values is not None else None,
    )
    result = screen_nav_directory(tmp_path, config=ScreeningConfig(min_observations=2))
    row = result.catalog[0]
    assert row["status"] == "BLOCKED"
    assert any(expected in reason for reason in row["block_reasons"])


def test_short_history_and_large_gap_are_warnings_only(tmp_path: Path) -> None:
    dates = _dates("2018-01-01", 1100)
    dates[600:] = [
        (date.fromisoformat(raw) + timedelta(days=60)).isoformat() for raw in dates[600:]
    ]
    _write_nav(tmp_path, "000030", dates)
    result = screen_nav_directory(tmp_path, config=ScreeningConfig(max_gap_days=45))
    row = result.catalog[0]
    assert row["status"] == "ADVANCED_AUDIT_QUEUE"
    assert row["local_data_quality"] == "WARN"
    assert row["max_gap_days"] >= 60
    assert row["calendar_gap_status"] == "UNKNOWN"
    assert "MAX_DATE_GAP_EXCEEDS_THRESHOLD" in row["warning_reasons"]


def test_sidecar_failures_or_missing_csv_are_diagnostic_blocks(tmp_path: Path) -> None:
    dates = _dates("2020-01-01", 252)
    csv_path, sidecar_path = _write_nav(tmp_path, "000040", dates)
    sidecar_path.unlink()
    _write_nav(tmp_path, "000041", dates)
    (tmp_path / "000041.metadata.json").write_text("{broken", encoding="utf-8")
    _write_nav(tmp_path, "000042", dates)
    (tmp_path / "000042.metadata.json").write_text(json.dumps({"sha256": "0" * 64}), encoding="utf-8")
    orphan = tmp_path / "000043.metadata.json"
    orphan.write_text(json.dumps({"sha256": "0" * 64}), encoding="utf-8")
    universe = tmp_path / "funds_universe.csv"
    universe.write_text("code,name\n000044,Missing CSV\n", encoding="utf-8")

    before = csv_path.read_bytes()
    result = screen_nav_directory(tmp_path, funds_universe_path=universe)
    rows = {row["code"]: row for row in result.catalog}
    assert rows["000040"]["hash_status"] == "MISSING_SIDECAR"
    assert rows["000041"]["hash_status"] == "INVALID_SIDECAR"
    assert rows["000042"]["hash_status"] == "MISMATCH"
    assert rows["000043"]["csv_exists"] is False
    assert rows["000044"]["csv_exists"] is False
    assert rows["000043"]["status"] == "BLOCKED"
    assert rows["000044"]["status"] == "BLOCKED"
    assert csv_path.read_bytes() == before


def test_unknown_identity_and_source_fields_are_not_guessed(tmp_path: Path) -> None:
    dates = _dates("2020-01-01", 252)
    _write_nav(tmp_path, "000050", dates)
    row = screen_nav_directory(tmp_path).catalog[0]
    assert row["name"] == "UNKNOWN"
    assert row["manager"] == "UNKNOWN"
    assert row["share_class"] == "UNKNOWN"
    assert row["currency"] == "UNKNOWN"
    assert row["timezone"] == "UNKNOWN"
    assert row["date_semantics"] == "UNKNOWN"
    assert row["license_status"] == "UNKNOWN"
    assert row["source_credibility_status"] == "UNVERIFIED"
    assert row["research_only"] is True
    assert row["backtest_credibility"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert row["gate_unlock"] is False
    assert row["production_allowed"] is False


def test_include_code_is_prioritized_but_queue_limit_is_hard(tmp_path: Path) -> None:
    dates = _dates("2020-01-01", 252)
    for code in ("000060", "000061", "000062"):
        _write_nav(tmp_path, code, dates)
    _write_nav(tmp_path, "000063", dates[:1])
    result = screen_nav_directory(
        tmp_path,
        config=ScreeningConfig(audit_limit=2, min_observations=2, include_codes=("000062", "000063")),
    )
    assert len(result.audit_queue) == 2
    assert result.audit_queue[0]["code"] == "000062"
    assert "000063" in result.summary["included_codes_blocked"]


def test_output_contract_and_input_bytes(tmp_path: Path) -> None:
    from scripts.screen_nav_research import main

    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    csv_path, sidecar_path = _write_nav(nav_dir, "000070", _dates("2020-01-01", 252))
    before = {csv_path: csv_path.read_bytes(), sidecar_path: sidecar_path.read_bytes()}
    output_root = tmp_path / "out"
    assert main([
        "--nav-dir", str(nav_dir),
        "--output-root", str(output_root),
        "--audit-limit", "1",
    ]) == 0
    run_dirs = sorted(path for path in output_root.iterdir() if path.is_dir())
    assert len(run_dirs) == 1
    run_dir = run_dirs[0]
    assert {path.name for path in run_dir.iterdir()} == {
        "catalog.csv",
        "catalog.json",
        "audit_queue.csv",
        "screening_summary.json",
        "run_manifest.json",
    }
    manifest = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["artifact_type"] == "NAV_RESEARCH_SCREENING_CATALOG"
    assert manifest["adjusted_nav_evidence_packet"] is False
    assert manifest["gate_unlock"] is False
    assert manifest["production_allowed"] is False
    assert {path: path.read_bytes() for path in before} == before
