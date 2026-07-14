from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from scripts import check_backtest_credibility as credibility


def _write_nav(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_manifest(path: Path, codes: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["code", "path"], lineterminator="\n")
        writer.writeheader()
        for code in codes:
            writer.writerow({"code": code, "path": f"data/historical/nav/{code}.csv"})


def _write_universe(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["code", "name", "type"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_policy(path: Path, rows: list[dict[str, object]]) -> None:
    fields = [
        "code",
        "fund_name",
        "universe_status",
        "status",
        "approved_for_backfill_dry_run",
        "approved_for_production",
        "expected_nav_basis",
        "reason",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_names(path: Path) -> None:
    path.write_text("{}", encoding="utf-8")


def _paths(tmp_path: Path) -> dict[str, Path]:
    paths = {
        "manifest": tmp_path / "manifest.csv",
        "nav_dir": tmp_path / "nav",
        "universe": tmp_path / "funds_universe.csv",
        "names": tmp_path / "fund_names.json",
        "policy": tmp_path / "allowlist.csv",
    }
    paths["nav_dir"].mkdir()
    _write_manifest(paths["manifest"], [])
    _write_universe(paths["universe"], [])
    _write_names(paths["names"])
    _write_policy(paths["policy"], [])
    return paths


def _summary(tmp_path: Path) -> dict[str, object]:
    paths = _paths(tmp_path)
    return credibility.build_credibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        fund_names_path=paths["names"],
        allowlist_policy_path=paths["policy"],
    )


def _cli_args(paths: dict[str, Path], output_format: str) -> list[str]:
    return [
        "--manifest",
        str(paths["manifest"]),
        "--nav-dir",
        str(paths["nav_dir"]),
        "--funds-universe",
        str(paths["universe"]),
        "--fund-names",
        str(paths["names"]),
        "--allowlist-policy",
        str(paths["policy"]),
        "--format",
        output_format,
    ]


def test_unit_only_nav_creates_blocker(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000001.csv",
        [
            {"date": "2026-01-01", "unit_nav": "1.00"},
            {"date": "2026-01-02", "unit_nav": "1.01"},
        ],
    )

    summary = credibility.build_credibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        fund_names_path=paths["names"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["unit_only_degraded_count"] == 1
    assert "unit_only_degraded_nav" in summary["blockers"]
    assert summary["status"] == credibility.STATUS_BLOCKED


def test_detailed_blockers_preserve_legacy_blockers(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000101.csv",
        [{"date": "2026-01-01", "unit_nav": "1.00"}],
    )
    _write_universe(
        paths["universe"],
        [
            {"code": "000101", "name": "Unit Universe", "type": "qdii"},
            {"code": "000102", "name": "Missing Universe", "type": "qdii"},
        ],
    )
    _write_policy(
        paths["policy"],
        [
            {
                "code": "000102",
                "fund_name": "Missing Universe",
                "universe_status": "frozen_universe_missing_nav",
                "status": "universe_missing_nav",
                "approved_for_backfill_dry_run": "false",
                "approved_for_production": "false",
                "expected_nav_basis": "missing_nav_file",
                "reason": "fixture",
            }
        ],
    )

    summary = credibility.build_credibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        fund_names_path=paths["names"],
        allowlist_policy_path=paths["policy"],
    )

    assert {
        "missing_adjusted_nav_source",
        "unit_only_degraded_nav",
        "qdii_universe_missing_nav",
    } <= set(summary["blockers"])
    assert {
        "no_approved_adjusted_nav_source",
        "unit_only_in_universe_remediation_queue",
        "frozen_universe_missing_nav_policy",
    } <= set(summary["detailed_blockers"])
    assert summary["status"] == credibility.STATUS_BLOCKED


def test_adjusted_nav_missing_creates_blocker(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000002.csv",
        [
            {"date": "2026-01-01", "nav": "1.00", "unit_nav": "1.00", "acc_nav": "1.00"},
            {"date": "2026-01-02", "nav": "1.01", "unit_nav": "1.01", "acc_nav": "1.02"},
        ],
    )

    summary = credibility.build_credibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        fund_names_path=paths["names"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["adjusted_nav_complete_count"] == 0
    assert "missing_adjusted_nav_source" in summary["blockers"]
    assert summary["status"] == credibility.STATUS_BLOCKED


def test_zero_adjusted_nav_adds_no_approved_source_detail(tmp_path: Path) -> None:
    summary = _summary(tmp_path)

    assert summary["adjusted_nav_complete_count"] == 0
    assert "missing_adjusted_nav_source" in summary["blockers"]
    assert "no_approved_adjusted_nav_source" in summary["detailed_blockers"]
    assert summary["status"] == credibility.STATUS_BLOCKED


def test_acc_nav_complete_without_adjusted_nav_does_not_pass_production(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000003.csv",
        [
            {"date": "2026-01-01", "unit_nav": "1.00", "acc_nav": "1.00"},
            {"date": "2026-01-02", "unit_nav": "0.99", "acc_nav": "1.03"},
        ],
    )

    summary = credibility.build_credibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        fund_names_path=paths["names"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["acc_nav_complete_count"] == 1
    assert summary["production_allowed_count"] == 0
    assert "missing_adjusted_nav_source" in summary["blockers"]
    assert summary["status"] != "PRODUCTION_PASS"


def test_acc_nav_complete_adds_research_only_detail_not_production(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000103.csv",
        [
            {"date": "2026-01-01", "unit_nav": "1.00", "acc_nav": "1.00"},
            {"date": "2026-01-02", "unit_nav": "0.99", "acc_nav": "1.02"},
        ],
    )

    summary = credibility.build_credibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        fund_names_path=paths["names"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["acc_nav_complete_count"] == 1
    assert "acc_nav_research_basis_only" in summary["detailed_blockers"]
    assert summary["factor_mining_allowed"] is False
    assert summary["optimization_allowed"] is False
    assert summary["shadow_allowed"] is False
    assert summary["production_allowed"] is False
    assert summary["production_allowed_count"] == 0
    assert summary["status"] == credibility.STATUS_BLOCKED


def test_universe_missing_nav_creates_blocker(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_universe(
        paths["universe"],
        [{"code": "000004", "name": "Missing QDII", "type": "qdii"}],
    )
    _write_policy(
        paths["policy"],
        [
            {
                "code": "000004",
                "fund_name": "Missing QDII",
                "universe_status": "frozen_universe_missing_nav",
                "status": "universe_missing_nav",
                "approved_for_backfill_dry_run": "false",
                "approved_for_production": "false",
                "expected_nav_basis": "missing_nav_file",
                "reason": "fixture",
            }
        ],
    )

    summary = credibility.build_credibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        fund_names_path=paths["names"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["missing_nav_file_count"] == 1
    assert summary["qdii_universe_missing_nav_codes"] == ["000004"]
    assert "qdii_universe_missing_nav" in summary["blockers"]
    assert summary["status"] == credibility.STATUS_BLOCKED


def test_frozen_universe_missing_nav_adds_policy_detail(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_universe(
        paths["universe"],
        [{"code": "000104", "name": "Missing QDII", "type": "qdii"}],
    )
    _write_policy(
        paths["policy"],
        [
            {
                "code": "000104",
                "fund_name": "Missing QDII",
                "universe_status": "frozen_universe_missing_nav",
                "status": "universe_missing_nav",
                "approved_for_backfill_dry_run": "false",
                "approved_for_production": "false",
                "expected_nav_basis": "missing_nav_file",
                "reason": "fixture",
            }
        ],
    )

    summary = credibility.build_credibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        fund_names_path=paths["names"],
        allowlist_policy_path=paths["policy"],
    )

    assert "qdii_universe_missing_nav" in summary["blockers"]
    assert "frozen_universe_missing_nav_policy" in summary["detailed_blockers"]
    assert summary["qdii_universe_missing_nav_codes"] == ["000104"]
    assert summary["status"] == credibility.STATUS_BLOCKED


def test_frozen_universe_missing_nav_cannot_be_silently_excluded_without_policy(
    tmp_path: Path,
) -> None:
    paths = _paths(tmp_path)
    _write_universe(
        paths["universe"],
        [{"code": "000204", "name": "Missing QDII Without Policy", "type": "qdii"}],
    )

    summary = credibility.build_credibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        fund_names_path=paths["names"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["total_codes"] == 1
    assert summary["universe_codes"] == 1
    assert summary["missing_nav_file_count"] == 1
    assert summary["qdii_universe_missing_nav_codes"] == ["000204"]
    assert "qdii_universe_missing_nav" in summary["blockers"]
    assert summary["status"] == credibility.STATUS_BLOCKED
    assert summary["factor_mining_allowed"] is False
    assert summary["optimization_allowed"] is False
    assert summary["shadow_allowed"] is False
    assert summary["production_allowed"] is False


def test_in_universe_unit_only_manual_qdii_without_allowlist_cannot_promote(
    tmp_path: Path,
) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000043.csv",
        [
            {"date": "2026-01-01", "nav": "1.00"},
            {"date": "2026-01-02", "nav": "1.01"},
        ],
    )
    _write_universe(
        paths["universe"],
        [{"code": "000043", "name": "Manual Identity QDII Fixture", "type": "qdii"}],
    )

    summary = credibility.build_credibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        fund_names_path=paths["names"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["universe_codes"] == 1
    assert summary["unit_only_degraded_count"] == 1
    assert summary["unit_only_in_universe"] == 1
    assert summary["adjusted_nav_complete_count"] == 0
    assert summary["acc_nav_complete_count"] == 0
    assert summary["production_allowed_count"] == 0
    assert "unit_only_degraded_nav" in summary["blockers"]
    assert "missing_adjusted_nav_source" in summary["blockers"]
    assert summary["status"] == credibility.STATUS_BLOCKED
    assert summary["factor_mining_allowed"] is False
    assert summary["optimization_allowed"] is False
    assert summary["shadow_allowed"] is False
    assert summary["production_allowed"] is False


def test_production_allowed_true_directly_blocks() -> None:
    coverage_rows = [
        {
            "code": "000005",
            "in_universe": True,
            "has_nav_file": True,
            "adjusted_nav_complete_positive": True,
            "acc_nav_complete_positive": True,
            "nav_basis_used": "adjusted_nav",
            "research_only": True,
            "production_allowed": True,
            "degraded": False,
        }
    ]

    summary = credibility.build_credibility_summary_from_rows(coverage_rows, [])

    assert summary["factor_mining_allowed"] is False
    assert summary["optimization_allowed"] is False
    assert summary["shadow_allowed"] is False
    assert summary["production_allowed"] is False
    assert summary["production_allowed_count"] == 1
    assert "production_allowed_true" in summary["blockers"]
    assert summary["status"] == credibility.STATUS_BLOCKED


def test_research_only_adjusted_candidate_is_not_production_pass(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000006.csv",
        [
            {"date": "2026-01-01", "unit_nav": "1.00", "adjusted_nav": "1.00"},
            {"date": "2026-01-02", "unit_nav": "0.99", "adjusted_nav": "1.02"},
        ],
    )

    summary = credibility.build_credibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        fund_names_path=paths["names"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["adjusted_nav_complete_count"] == 1
    assert summary["production_allowed_count"] == 0
    assert summary["status"] == credibility.STATUS_RESEARCH_ONLY
    assert summary["status"] != "PRODUCTION_PASS"


def test_credibility_summary_is_deterministic_for_same_fixture(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000301.csv",
        [
            {"date": "2026-01-01", "unit_nav": "1.00", "acc_nav": "1.00"},
            {"date": "2026-01-02", "unit_nav": "0.99", "acc_nav": "1.02"},
        ],
    )
    _write_nav(
        paths["nav_dir"] / "000302.csv",
        [{"date": "2026-01-01", "nav": "1.00"}],
    )
    _write_universe(
        paths["universe"],
        [
            {"code": "000302", "name": "Unit Only QDII", "type": "qdii"},
            {"code": "000303", "name": "Missing QDII", "type": "qdii"},
        ],
    )

    first = credibility.build_credibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        fund_names_path=paths["names"],
        allowlist_policy_path=paths["policy"],
    )
    second = credibility.build_credibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        fund_names_path=paths["names"],
        allowlist_policy_path=paths["policy"],
    )

    assert first == second
    assert first["status"] == credibility.STATUS_BLOCKED
    assert first["acc_nav_complete_count"] == 1
    assert first["unit_only_in_universe"] == 1
    assert first["qdii_universe_missing_nav_codes"] == ["000303"]
    assert first["factor_mining_allowed"] is False
    assert first["optimization_allowed"] is False
    assert first["shadow_allowed"] is False
    assert first["production_allowed"] is False


def test_cli_json_and_table_stdout_only(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000007.csv",
        [{"date": "2026-01-01", "unit_nav": "1.00", "adjusted_nav": "1.00"}],
    )

    rc_json = credibility.main(_cli_args(paths, "json"))
    json_output = capsys.readouterr().out
    parsed = json.loads(json_output)

    rc_table = credibility.main(_cli_args(paths, "table"))
    table_output = capsys.readouterr().out
    table_fields = {line.split()[0] for line in table_output.splitlines()[2:] if line.strip()}

    assert rc_json == 0
    assert parsed["status"] == credibility.STATUS_RESEARCH_ONLY
    assert parsed["factor_mining_allowed"] is False
    assert parsed["optimization_allowed"] is False
    assert parsed["shadow_allowed"] is False
    assert parsed["production_allowed"] is False
    assert parsed["production_allowed_count"] == 0
    assert rc_table == 0
    assert "total_codes" in table_output
    assert "factor_mining_allowed" in table_fields
    assert "optimization_allowed" in table_fields
    assert "shadow_allowed" in table_fields
    assert "production_allowed" in table_fields
    assert "production_allowed_count" in table_fields
    assert "status" in table_output
    assert not (tmp_path / "data").exists()
    assert not (tmp_path / "results").exists()


def test_checker_does_not_call_fetchers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    try:
        from core import data_fetcher
    except ImportError:
        data_fetcher = None

    if data_fetcher is not None and hasattr(data_fetcher, "fetch_fund_nav_from_akshare"):
        monkeypatch.setattr(
            data_fetcher,
            "fetch_fund_nav_from_akshare",
            lambda *args, **kwargs: pytest.fail("fetch_fund_nav_from_akshare must not be called"),
        )

    summary = _summary(tmp_path)

    assert summary["total_codes"] == 0
    assert summary["status"] == credibility.STATUS_BLOCKED
    assert "missing_adjusted_nav_source" in summary["blockers"]
