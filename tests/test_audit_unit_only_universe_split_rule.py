from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from scripts import audit_unit_only_universe_split_rule as audit
from scripts import check_acc_nav_backfill_guard as guard
from scripts import check_backtest_credibility as credibility


def _codes(prefix: str, count: int) -> list[str]:
    return [f"{prefix}{index:03d}" for index in range(count)]


def _fixture_codes() -> tuple[list[str], list[str], list[str], list[str]]:
    manual = sorted(audit.MANUAL_IDENTITY_CODES)
    known = sorted(audit.KNOWN_NO_EXACT_QDII_CODES)
    exact = _codes("90", 60)
    filler_no = _codes("91", 48)
    no_exact = known + filler_no
    all_codes = manual + exact + no_exact
    assert len(all_codes) == 127
    return manual, exact, no_exact, all_codes


def _coverage_row(code: str, fund_name: str) -> dict[str, object]:
    return {
        "code": code,
        "fund_name": fund_name,
        "in_universe": True,
        "nav_basis_used": "nav",
        "degraded": True,
        "degraded_reason": audit.UNIT_ONLY_DEGRADED_REASON,
        "has_nav_file": True,
        "adjusted_nav_complete_positive": False,
        "acc_nav_complete_positive": False,
        "production_allowed": False,
        "research_only": True,
    }


def _summary_inputs() -> tuple[
    list[dict[str, object]],
    dict[str, dict[str, str]],
    list[guard.PolicyRow],
    dict[str, object],
]:
    manual, exact, no_exact, all_codes = _fixture_codes()
    universe: dict[str, dict[str, str]] = {}
    rows: list[dict[str, object]] = []

    for code in manual:
        name = f"Manual Identity {code}"
        universe[code] = {"code": code, "name": name, "type": "fixture"}
        rows.append(_coverage_row(code, name))
    for code in exact:
        name = f"Exact QDII Fund {code}"
        universe[code] = {"code": code, "name": name, "type": "fixture"}
        rows.append(_coverage_row(code, name))
    for code in no_exact:
        name = f"No Exact Fund {code}"
        universe[code] = {"code": code, "name": name, "type": "fixture"}
        rows.append(_coverage_row(code, name))

    gate_summary = {
        "adjusted_nav_complete_count": 0,
        "status": credibility.STATUS_BLOCKED,
        "factor_mining_allowed": False,
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
    }
    assert {str(row["code"]) for row in rows} == set(all_codes)
    return rows, universe, [], gate_summary


def _write_csv(path: Path, fields: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_nav(path: Path) -> None:
    _write_csv(
        path,
        ["date", "nav", "daily_return_pct"],
        [
            {"date": "2026-01-01", "nav": "1.0000", "daily_return_pct": "0"},
            {"date": "2026-01-02", "nav": "1.0100", "daily_return_pct": "1"},
        ],
    )


def _write_cli_fixture(tmp_path: Path) -> dict[str, Path]:
    rows, universe, _, _ = _summary_inputs()
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    for row in rows:
        _write_nav(nav_dir / f"{row['code']}.csv")

    manifest = tmp_path / "manifest.csv"
    _write_csv(manifest, ["code", "path"], [])

    universe_path = tmp_path / "funds_universe.csv"
    _write_csv(
        universe_path,
        ["code", "name", "type"],
        [
            {"code": code, "name": item["name"], "type": item["type"]}
            for code, item in sorted(universe.items())
        ],
    )

    names = tmp_path / "fund_names.json"
    names.write_text("{}", encoding="utf-8")

    policy = tmp_path / "allowlist.csv"
    _write_csv(
        policy,
        [
            "code",
            "fund_name",
            "universe_status",
            "status",
            "approved_for_backfill_dry_run",
            "approved_for_production",
            "expected_nav_basis",
            "reason",
        ],
        [],
    )

    return {
        "manifest": manifest,
        "nav_dir": nav_dir,
        "universe": universe_path,
        "names": names,
        "policy": policy,
    }


def _cli_args(paths: dict[str, Path], *extra: str) -> list[str]:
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
        *extra,
    ]


def test_build_summary_counts_and_known_exclusions_pass() -> None:
    rows, universe, policy_rows, gate_summary = _summary_inputs()

    summary = audit.build_audit_summary_from_rows(rows, universe, policy_rows, gate_summary)

    assert summary["status"] == audit.STATUS_PASS
    assert summary["unit_only_in_universe"] == 127
    assert summary["manual_identity"] == 16
    assert summary["remaining"] == 111
    assert summary["exact_qdii"] == 60
    assert summary["no_exact_qdii"] == 51
    assert summary["known_no_exact_qdii"] == ["005963", "007942", "020357"]
    assert summary["allowlist_overlap"] == 0
    assert summary["gate_status"] == credibility.STATUS_BLOCKED


def test_table_stdout_pass_and_no_data_results_writes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    paths = _write_cli_fixture(tmp_path)

    rc = audit.main(_cli_args(paths))

    output = capsys.readouterr().out
    assert rc == 0
    assert "status" in output
    assert "PASS" in output
    assert "unit_only_in_universe" in output
    assert "gate_status" in output
    assert not (tmp_path / "data").exists()
    assert not (tmp_path / "results").exists()


def test_json_stdout_pass_and_no_data_results_writes(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    paths = _write_cli_fixture(tmp_path)

    rc = audit.main(_cli_args(paths, "--json"))

    output = capsys.readouterr().out
    parsed = json.loads(output)
    assert rc == 0
    assert parsed["status"] == audit.STATUS_PASS
    assert parsed["unit_only_in_universe"] == 127
    assert parsed["manual_identity"] == 16
    assert parsed["remaining"] == 111
    assert parsed["exact_qdii"] == 60
    assert parsed["no_exact_qdii"] == 51
    assert parsed["known_no_exact_qdii"] == ["005963", "007942", "020357"]
    assert parsed["gate_status"] == credibility.STATUS_BLOCKED
    assert parsed["factor_mining_allowed"] is False
    assert parsed["optimization_allowed"] is False
    assert parsed["shadow_allowed"] is False
    assert parsed["production_allowed"] is False
    assert not (tmp_path / "data").exists()
    assert not (tmp_path / "results").exists()


def test_count_drift_returns_failure() -> None:
    rows, universe, policy_rows, gate_summary = _summary_inputs()
    rows = rows[:-1]

    summary = audit.build_audit_summary_from_rows(rows, universe, policy_rows, gate_summary)

    assert summary["status"] == audit.STATUS_FAIL
    assert any("unit_only_in_universe" in failure for failure in summary["failures"])


def test_allowlist_overlap_returns_failure() -> None:
    rows, universe, _, gate_summary = _summary_inputs()
    policy_rows = [
        guard.PolicyRow(
            code="005963",
            fund_name="Overlap",
            universe_status="fixture",
            status="unit_only_degraded",
            approved_for_backfill_dry_run=False,
            approved_for_production=False,
            expected_nav_basis="nav",
            reason="fixture",
        )
    ]

    summary = audit.build_audit_summary_from_rows(rows, universe, policy_rows, gate_summary)

    assert summary["status"] == audit.STATUS_FAIL
    assert summary["allowlist_overlap"] == 1
    assert any("allowlist_overlap" in failure for failure in summary["failures"])


def test_known_exclusion_misclassification_returns_failure() -> None:
    rows, universe, policy_rows, gate_summary = _summary_inputs()
    universe["007942"] = {**universe["007942"], "name": "Wrong QDII Name"}

    summary = audit.build_audit_summary_from_rows(rows, universe, policy_rows, gate_summary)

    assert summary["status"] == audit.STATUS_FAIL
    assert any("known no-exact-QDII" in failure for failure in summary["failures"])


@pytest.mark.parametrize(
    "field",
    ["fund_name", "in_universe", "nav_basis_used", "degraded_reason"],
)
def test_missing_required_coverage_fields_are_input_failures(field: str) -> None:
    rows, universe, policy_rows, gate_summary = _summary_inputs()
    rows[0] = {key: value for key, value in rows[0].items() if key != field}

    with pytest.raises(audit.AuditInputError):
        audit.build_audit_summary_from_rows(rows, universe, policy_rows, gate_summary)


def test_missing_universe_fund_name_is_input_failure() -> None:
    rows, universe, policy_rows, gate_summary = _summary_inputs()
    universe["005963"] = {"code": "005963", "type": "fixture"}

    with pytest.raises(audit.AuditInputError):
        audit.build_audit_summary_from_rows(rows, universe, policy_rows, gate_summary)


def test_gate_drift_returns_failure() -> None:
    rows, universe, policy_rows, gate_summary = _summary_inputs()
    gate_summary = {**gate_summary, "status": "RESEARCH_ONLY"}

    summary = audit.build_audit_summary_from_rows(rows, universe, policy_rows, gate_summary)

    assert summary["status"] == audit.STATUS_FAIL
    assert any("gate_status" in failure for failure in summary["failures"])


def test_cli_schema_error_returns_2(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    paths = _write_cli_fixture(tmp_path)
    _write_csv(paths["universe"], ["code", "type"], [{"code": "005963", "type": "fixture"}])

    rc = audit.main(_cli_args(paths))

    captured = capsys.readouterr()
    assert rc == 2
    assert "error:" in captured.err


def test_audit_does_not_call_fetchers(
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

    paths = _write_cli_fixture(tmp_path)

    assert audit.main(_cli_args(paths, "--json")) == 0
