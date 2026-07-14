from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from scripts import check_backtest_eligibility as eligibility


def _write_csv(path: Path, fields: list[str], rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_nav(path: Path, rows: list[dict[str, object]]) -> None:
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    _write_csv(path, fields, rows)


def _manifest_row(
    code: str,
    *,
    basis: str,
    return_basis: str,
    has_acc_nav: bool = False,
    has_adjusted_nav: bool = False,
    acc_complete: bool = False,
    adjusted_complete: bool = False,
    production_allowed: bool = False,
    degraded: bool = True,
    degraded_reason: str = "",
) -> dict[str, object]:
    return {
        "code": code,
        "path": f"data/historical/nav/{code}.csv",
        "has_acc_nav": str(has_acc_nav).lower(),
        "has_adjusted_nav": str(has_adjusted_nav).lower(),
        "acc_nav_complete_positive": str(acc_complete).lower(),
        "adjusted_nav_complete_positive": str(adjusted_complete).lower(),
        "nav_basis_used": basis,
        "return_basis": return_basis,
        "research_only": "true",
        "production_allowed": str(production_allowed).lower(),
        "degraded": str(degraded).lower(),
        "degraded_reason": degraded_reason,
    }


def _write_manifest(path: Path, rows: list[dict[str, object]] | None = None) -> None:
    _write_csv(path, list(eligibility.MANIFEST_REQUIRED_FIELDS), rows or [])


def _write_universe(path: Path, rows: list[dict[str, object]] | None = None) -> None:
    _write_csv(path, ["code", "name", "type"], rows or [])


def _write_policy(path: Path, rows: list[dict[str, object]] | None = None) -> None:
    _write_csv(
        path,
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
        rows or [],
    )


def _paths(tmp_path: Path) -> dict[str, Path]:
    paths = {
        "manifest": tmp_path / "manifest.csv",
        "nav_dir": tmp_path / "nav",
        "universe": tmp_path / "funds_universe.csv",
        "policy": tmp_path / "allowlist.csv",
    }
    paths["nav_dir"].mkdir()
    _write_manifest(paths["manifest"])
    _write_universe(paths["universe"])
    _write_policy(paths["policy"])
    return paths


def _cli_args(paths: dict[str, Path], *extra: str) -> list[str]:
    return [
        "--manifest",
        str(paths["manifest"]),
        "--nav-dir",
        str(paths["nav_dir"]),
        "--funds-universe",
        str(paths["universe"]),
        "--allowlist-policy",
        str(paths["policy"]),
        *extra,
    ]


def test_fixture_blocked_status_and_exit_1(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    paths = _paths(tmp_path)

    rc = eligibility.main(_cli_args(paths, "--json"))

    parsed = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert parsed["status"] == eligibility.STATUS_BLOCKED
    assert parsed["eligible_for_research_backtest"] is False
    assert parsed["eligible_for_production_backtest"] is False
    assert parsed["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert parsed["adjusted_nav_complete_count"] == 0
    assert "missing_adjusted_nav_source" in parsed["blockers"]


def test_adjusted_nav_count_zero_blocks_production_eligibility(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000001.csv",
        [
            {"date": "2026-01-01", "unit_nav": "1.00", "acc_nav": "1.00"},
            {"date": "2026-01-02", "unit_nav": "0.99", "acc_nav": "1.02"},
        ],
    )

    summary = eligibility.build_eligibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["adjusted_nav_complete_count"] == 0
    assert summary["acc_nav_complete_count"] == 1
    assert summary["eligible_for_production_backtest"] is False
    assert "no_approved_adjusted_nav_source_contract" in summary["blockers"]


def test_acc_nav_is_research_only_and_not_adjusted_nav(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000002.csv",
        [
            {"date": "2026-01-01", "unit_nav": "1.00", "acc_nav": "1.00"},
            {"date": "2026-01-02", "unit_nav": "0.99", "acc_nav": "1.03"},
        ],
    )

    summary = eligibility.build_eligibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["nav_basis_summary"]["return_basis_counts"] == {"acc_nav_research_only": 1}
    assert summary["status"] == eligibility.STATUS_RESEARCH_ELIGIBLE
    assert summary["eligible_for_research_backtest"] is True
    assert summary["eligible_for_production_backtest"] is False
    assert "acc_nav_research_basis_only_not_adjusted_nav" in summary["warnings"]
    assert "acc_nav_impersonates_adjusted_nav" not in summary["blockers"]
    assert "missing_adjusted_nav_source" in summary["credibility_blockers"]
    assert summary["research_blockers"] == []
    assert "no_new_data_or_results_artifacts_without_explicit_write_authorization" in summary[
        "research_only_constraints"
    ]


def test_unrecognized_nav_basis_blocks_research_only_scope(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000003.csv",
        [{"date": "2026-01-01", "unrecognized_value": "1.00"}],
    )

    summary = eligibility.build_eligibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["eligible_for_research_backtest"] is False
    assert "research_inputs_missing_explicit_labels" in summary["research_blockers"]


def test_acc_nav_impersonating_adjusted_nav_blocks() -> None:
    row = {
        "code": "000003",
        "has_nav_file": True,
        "has_acc_nav": True,
        "acc_nav_complete_positive": True,
        "has_adjusted_nav": False,
        "adjusted_nav_complete_positive": False,
        "nav_basis_used": "adjusted_nav",
        "return_basis": "adjusted_nav_research_candidate",
        "research_only": True,
        "production_allowed": False,
        "degraded": False,
        "degraded_reason": "",
        "in_universe": False,
    }
    summary = eligibility.build_eligibility_summary_from_inputs(
        coverage_rows=[row],
        policy_rows=[],
        gate_summary={
            "status": "RESEARCH_ONLY",
            "adjusted_nav_complete_count": 1,
            "acc_nav_complete_count": 1,
            "unit_only_in_universe": 0,
            "unit_only_out_universe": 0,
            "missing_nav_file_count": 0,
            "unit_only_degraded_count": 0,
            "production_allowed_count": 0,
            "research_only_count": 1,
            "qdii_universe_missing_nav_codes": [],
            "blockers": [],
            "factor_mining_allowed": False,
            "optimization_allowed": False,
            "shadow_allowed": False,
            "production_allowed": False,
        },
        audit_summary={"status": "PASS"},
        manifest_summary={
            "path": "<fixture>",
            "row_count": 0,
            "code_count": 0,
            "missing_required_fields": [],
            "duplicate_codes": [],
            "unexplained_nav_basis_codes": [],
        },
    )

    assert summary["status"] == eligibility.STATUS_BLOCKED
    assert "acc_nav_impersonates_adjusted_nav" in summary["blockers"]


def test_unit_only_in_universe_blocks(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000004.csv",
        [{"date": "2026-01-01", "nav": "1.00"}],
    )
    _write_universe(
        paths["universe"],
        [{"code": "000004", "name": "Unit Only QDII", "type": "qdii"}],
    )

    summary = eligibility.build_eligibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["unit_only_in_universe"] == 1
    assert "unit_only_in_universe_blocker" in summary["blockers"]
    assert summary["eligible_for_research_backtest"] is True
    assert summary["research_blockers"] == []


def test_missing_universe_nav_codes_block(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_universe(
        paths["universe"],
        [{"code": "000005", "name": "Missing QDII", "type": "qdii"}],
    )
    _write_policy(
        paths["policy"],
        [
            {
                "code": "000005",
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

    summary = eligibility.build_eligibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["missing_universe_nav_codes"] == ["000005"]
    assert "missing_universe_nav_codes" in summary["blockers"]


def test_allowlist_overlap_blocks(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000006.csv",
        [{"date": "2026-01-01", "nav": "1.00"}],
    )
    _write_universe(
        paths["universe"],
        [{"code": "000006", "name": "Unit Only QDII", "type": "qdii"}],
    )
    _write_policy(
        paths["policy"],
        [
            {
                "code": "000006",
                "fund_name": "Unit Only QDII",
                "universe_status": "frozen_universe",
                "status": "unit_only_degraded",
                "approved_for_backfill_dry_run": "false",
                "approved_for_production": "false",
                "expected_nav_basis": "nav",
                "reason": "fixture",
            }
        ],
    )

    summary = eligibility.build_eligibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        allowlist_policy_path=paths["policy"],
    )

    assert "allowlist_blocker_queue_overlap" in summary["blockers"]
    assert "allowlist_overlap_codes=000006" in summary["warnings"]


def test_malformed_manifest_schema_returns_exit_2(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    paths = _paths(tmp_path)
    _write_csv(paths["manifest"], ["code", "path"], [])

    rc = eligibility.main(_cli_args(paths))

    captured = capsys.readouterr()
    assert rc == 2
    assert "manifest schema missing required fields" in captured.err


def test_json_output_has_stable_schema(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    paths = _paths(tmp_path)

    rc = eligibility.main(_cli_args(paths, "--json"))

    parsed = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert list(parsed) == list(eligibility.SUMMARY_FIELDS)
    assert parsed["factor_mining_allowed"] is False
    assert parsed["optimization_allowed"] is False
    assert parsed["shadow_allowed"] is False
    assert parsed["production_allowed"] is False


def test_table_output_has_key_fields(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    paths = _paths(tmp_path)

    rc = eligibility.main(_cli_args(paths))

    output = capsys.readouterr().out
    assert rc == 1
    for field in (
        "status",
        "gate_status",
        "adjusted_nav_complete_count",
        "acc_nav_complete_count",
        "unit_only_in_universe",
        "unit_only_out_universe",
        "missing_universe_nav_codes",
        "eligible_for_research_backtest",
        "eligible_for_production_backtest",
        "blockers",
        "credibility_blockers",
        "research_blockers",
        "research_only_constraints",
    ):
        assert field in output


@pytest.mark.parametrize(
    "flag",
    ["--output", "--write", "--fetch", "--backfill", "--optimize", "--run-backtest"],
)
def test_parser_rejects_write_fetch_backtest_flags(flag: str) -> None:
    with pytest.raises(SystemExit) as exc:
        eligibility.build_parser().parse_args([flag, "x"])

    assert exc.value.code == 2


def test_checker_does_not_call_fetch_backfill_or_network_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paths = _paths(tmp_path)

    try:
        from core import data_fetcher
    except ImportError:
        data_fetcher = None
    if data_fetcher is not None:
        for name in ("fetch_fund_nav_from_akshare", "fetch_all_fund_nav"):
            if hasattr(data_fetcher, name):
                monkeypatch.setattr(
                    data_fetcher,
                    name,
                    lambda *args, **kwargs: pytest.fail(f"{name} must not be called"),
                )

    try:
        from scripts import backfill_acc_nav
    except ImportError:
        backfill_acc_nav = None
    if backfill_acc_nav is not None:
        for name in ("run_backfill", "backfill_one"):
            if hasattr(backfill_acc_nav, name):
                monkeypatch.setattr(
                    backfill_acc_nav,
                    name,
                    lambda *args, **kwargs: pytest.fail(f"{name} must not be called"),
                )

    assert eligibility.main(_cli_args(paths, "--json")) == 1
    assert not (tmp_path / "data").exists()
    assert not (tmp_path / "results").exists()


def test_manifest_unexplained_basis_blocks(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_manifest(
        paths["manifest"],
        [
            _manifest_row(
                "000007",
                basis="mystery_nav",
                return_basis="mystery_return",
                degraded_reason="fixture",
            )
        ],
    )

    summary = eligibility.build_eligibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        allowlist_policy_path=paths["policy"],
    )

    assert "nav_basis_unexplained" in summary["blockers"]


def test_blocked_output_explains_forbidden_gate_progression(tmp_path: Path) -> None:
    paths = _paths(tmp_path)
    _write_nav(
        paths["nav_dir"] / "000401.csv",
        [{"date": "2026-01-01", "nav": "1.00"}],
    )
    _write_manifest(
        paths["manifest"],
        [
            _manifest_row(
                "000401",
                basis="unit_nav",
                return_basis="unit_nav_unadjusted",
            )
        ],
    )
    _write_universe(
        paths["universe"],
        [
            {"code": "000401", "name": "Unit Only QDII", "type": "qdii"},
            {"code": "000402", "name": "Missing QDII", "type": "qdii"},
        ],
    )
    _write_policy(
        paths["policy"],
        [
            {
                "code": "000402",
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

    summary = eligibility.build_eligibility_summary(
        manifest_path=paths["manifest"],
        nav_dir=paths["nav_dir"],
        funds_universe_path=paths["universe"],
        allowlist_policy_path=paths["policy"],
    )

    assert summary["status"] == eligibility.STATUS_RESEARCH_ELIGIBLE
    assert summary["eligible_for_research_backtest"] is True
    assert summary["eligible_for_production_backtest"] is False
    assert summary["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert summary["adjusted_nav_complete_count"] == 0
    assert summary["unit_only_in_universe"] == 1
    assert summary["missing_universe_nav_codes"] == ["000402"]
    assert {
        "gate_status_blocked",
        "missing_adjusted_nav_source",
        "no_approved_adjusted_nav_source_contract",
        "unit_only_in_universe_blocker",
        "missing_universe_nav_codes",
    } <= set(summary["credibility_blockers"])
    assert summary["research_blockers"] == []
    assert "research_backtest_with_explicit_research_only_basis_and_scope" in summary["allowed_actions"]
    assert "unit_only_split_audit_non_passing_for_current_inputs" in summary["warnings"]
    assert summary["factor_mining_allowed"] is False
    assert summary["optimization_allowed"] is False
    assert summary["shadow_allowed"] is False
    assert summary["production_allowed"] is False
    assert {
        "factor_mining",
        "optimization",
        "shadow_mode",
        "production_backtest",
        "production_trading",
        "nav_backfill",
        "network_fetch",
        "treat_acc_nav_as_adjusted_nav",
        "treat_unit_nav_as_production_return_basis",
    } <= set(summary["forbidden_actions"])
    assert {
        "approved_adjusted_nav_source_contract",
        "complete_positive_adjusted_nav_coverage",
        "no_unit_only_in_universe_blocker",
        "no_missing_universe_nav_codes",
        "no_acc_nav_adjusted_impersonation",
    } <= set(summary["evidence_requirements"])
