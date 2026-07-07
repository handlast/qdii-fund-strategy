from __future__ import annotations

import csv
from pathlib import Path

import pytest

from scripts import check_acc_nav_backfill_guard as guard


MISSING_NAV_CODES = ["026207", "026247", "026292", "026439", "026647", "026704"]


def _coverage_row(
    code: str,
    *,
    fund_name: str = "",
    in_universe: bool = True,
    has_nav_file: bool = True,
    nav_basis_used: str = "acc_nav",
    acc_complete: bool = True,
    adjusted_complete: bool = False,
    production_allowed: bool = False,
    degraded_reason: str = "missing_adjusted_nav",
) -> dict[str, object]:
    return {
        "code": code,
        "source": "nav_file+universe" if in_universe and has_nav_file else "universe",
        "rows": 2 if has_nav_file else 0,
        "date_start": "2026-01-01" if has_nav_file else "",
        "date_end": "2026-01-02" if has_nav_file else "",
        "has_unit_nav": has_nav_file,
        "has_acc_nav": acc_complete,
        "acc_nav_complete_positive": acc_complete,
        "has_adjusted_nav": adjusted_complete,
        "adjusted_nav_complete_positive": adjusted_complete,
        "nav_basis_used": nav_basis_used if has_nav_file else "",
        "return_basis": "acc_nav_research_only" if nav_basis_used == "acc_nav" else "unit_nav_unadjusted_research_only",
        "research_only": True,
        "production_allowed": production_allowed,
        "degraded": True,
        "degraded_reason": degraded_reason if has_nav_file else "missing_nav_file",
        "in_manifest": False,
        "has_nav_file": has_nav_file,
        "in_universe": in_universe,
        "fund_name": fund_name,
    }


def _policy(
    code: str,
    status: str,
    *,
    fund_name: str = "",
    in_universe: bool = True,
    approved: bool = False,
    production: bool = False,
    expected: str = "acc_nav",
    reason: str = "fixture",
) -> guard.PolicyRow:
    return guard.PolicyRow(
        code=code,
        fund_name=fund_name,
        universe_status="frozen_universe" if in_universe else "out_of_universe_observed",
        status=status,
        approved_for_backfill_dry_run=approved,
        approved_for_production=production,
        expected_nav_basis=expected,
        reason=reason,
    )


def _policy_rows() -> list[guard.PolicyRow]:
    rows = [
        _policy("012922", "approved_acc_nav_pilot", fund_name="YFD", approved=True),
        _policy("021842", "approved_acc_nav_pilot", fund_name="Guofu", approved=True),
        _policy("017641", "out_of_universe_candidate", fund_name="Candidate", in_universe=False),
    ]
    rows.extend(
        _policy(code, "universe_missing_nav", expected="missing_nav_file")
        for code in MISSING_NAV_CODES
    )
    return rows


def _coverage_rows() -> list[dict[str, object]]:
    rows = [
        _coverage_row("012922", fund_name="YFD"),
        _coverage_row("021842", fund_name="Guofu"),
        _coverage_row("017641", fund_name="Candidate", in_universe=False),
    ]
    rows.extend(
        _coverage_row(code, has_nav_file=False, acc_complete=False)
        for code in MISSING_NAV_CODES
    )
    return rows


def _write_nav(path: Path, rows: list[dict[str, object]]) -> None:
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_universe(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["code", "name", "type"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def test_allowlist_policy_schema_and_no_production_approval() -> None:
    rows = guard.read_policy(Path("docs/qdii_nav_backfill_allowlist.csv"))

    assert rows
    assert all(row.code for row in rows)
    assert all(row.status for row in rows)
    assert all(row.reason for row in rows)
    assert all(row.approved_for_production is False for row in rows)
    assert sorted(
        row.code for row in rows
        if row.status == "approved_acc_nav_pilot"
        and row.approved_for_backfill_dry_run
    ) == ["012922", "021842"]
    assert [
        row.code for row in rows
        if row.status == "out_of_universe_candidate"
    ] == ["017641"]
    missing_rows = [row for row in rows if row.code in MISSING_NAV_CODES]
    assert sorted(row.code for row in missing_rows) == MISSING_NAV_CODES
    assert all(row.status == "universe_missing_nav" for row in missing_rows)
    assert all(row.approved_for_backfill_dry_run is False for row in missing_rows)


def test_approved_pilots_pass_dry_run_guard() -> None:
    result = guard.evaluate_guard(
        _coverage_rows(),
        _policy_rows(),
        requested_codes=["012922", "021842"],
    )

    assert result.ok
    assert "approved_acc_nav_pilot:" in result.summary
    assert "012922" in result.summary
    assert "021842" in result.summary
    assert "production_allowed_rows: 0" in result.summary
    assert "production_return_allowed: false" in result.summary


def test_out_of_universe_candidate_is_observed_but_not_approved() -> None:
    result = guard.evaluate_guard(_coverage_rows(), _policy_rows())

    assert result.ok
    assert "out_of_universe_observed:" in result.summary
    assert "017641" in result.summary
    assert "status=out_of_universe_candidate" in result.summary
    assert "approved_for_backfill_dry_run=false" in result.summary


def test_missing_nav_universe_codes_are_listed() -> None:
    result = guard.evaluate_guard(_coverage_rows(), _policy_rows())

    assert result.ok
    assert "universe_missing_nav:" in result.summary
    for code in MISSING_NAV_CODES:
        assert code in result.summary
    assert result.summary.count("degraded_reason=missing_nav_file") == len(MISSING_NAV_CODES)


def test_unapproved_request_fails_clearly() -> None:
    result = guard.evaluate_guard(
        _coverage_rows(),
        _policy_rows(),
        requested_codes=["000001"],
    )

    assert not result.ok
    assert "requested code 000001 is not in approved allowlist policy" in result.summary
    assert "status: FAIL" in result.summary


def test_candidate_request_fails_even_when_policy_observes_it() -> None:
    result = guard.evaluate_guard(
        _coverage_rows(),
        _policy_rows(),
        requested_codes=["017641"],
    )

    assert not result.ok
    assert "requested code 017641 is not approved for backfill dry-run" in result.summary


@pytest.mark.parametrize(
    "status",
    [
        "manual_confirm_required",
        "freeze_missing_nav",
        "exclude_candidate",
        "qdii_market_contract_unresolved",
    ],
)
def test_new_policy_statuses_do_not_auto_approve_dry_run(status: str) -> None:
    rows = [_coverage_row("000020", nav_basis_used="", has_nav_file=False, acc_complete=False)]
    policies = [
        _policy(
            "000020",
            status,
            approved=True,
            expected="missing_nav_file",
        )
    ]

    result = guard.evaluate_guard(rows, policies)

    assert not result.ok
    assert "only approved_acc_nav_pilot may be dry-run approved" in result.summary
    assert f"{status} cannot be dry-run approved" in result.summary


@pytest.mark.parametrize(
    "status",
    [
        "manual_confirm_required",
        "freeze_missing_nav",
        "exclude_candidate",
        "qdii_market_contract_unresolved",
    ],
)
def test_new_policy_statuses_cannot_approve_production(status: str) -> None:
    rows = [_coverage_row("000021", nav_basis_used="", has_nav_file=False, acc_complete=False)]
    policies = [
        _policy(
            "000021",
            status,
            production=True,
            expected="missing_nav_file",
        )
    ]

    result = guard.evaluate_guard(rows, policies)

    assert not result.ok
    assert "policy contains approved_for_production=true rows: 000021" in result.summary
    assert f"{status} cannot approve production" in result.summary


def test_production_allowed_or_production_grade_claim_fails() -> None:
    rows = _coverage_rows()
    rows[0] = {**rows[0], "production_allowed": True}

    result = guard.evaluate_guard(rows, _policy_rows())

    assert not result.ok
    assert "production_allowed=true" in result.summary

    claim = guard.evaluate_guard(
        _coverage_rows(),
        _policy_rows(),
        production_grade_claim=True,
    )

    assert not claim.ok
    assert "production_grade claim rejected" in claim.summary
    assert "adjusted_nav complete coverage is 0" in claim.summary


def test_unit_only_cannot_be_marked_as_acc_nav_or_adjusted_nav() -> None:
    rows = [_coverage_row("012922", nav_basis_used="nav", acc_complete=False)]
    policies = [_policy("012922", "approved_acc_nav_pilot", approved=True)]

    result = guard.evaluate_guard(rows, policies)

    assert not result.ok
    assert "unit-only or missing NAV coverage is mislabeled as acc_nav" in result.summary


def test_cli_outputs_stdout_only_and_does_not_create_data_or_results(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    policy = tmp_path / "allowlist.csv"
    policy.write_text(
        "code,fund_name,universe_status,status,approved_for_backfill_dry_run,"
        "approved_for_production,expected_nav_basis,reason\n"
        "012922,YFD,frozen_universe,approved_acc_nav_pilot,true,false,acc_nav,fixture\n",
        encoding="utf-8",
    )
    manifest = tmp_path / "manifest.csv"
    manifest.write_text("code,path\n", encoding="utf-8")
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    _write_nav(
        nav_dir / "012922.csv",
        [
            {"date": "2026-01-01", "nav": "1.00", "unit_nav": "1.00", "acc_nav": "1.00"},
            {"date": "2026-01-02", "nav": "1.01", "unit_nav": "1.01", "acc_nav": "1.02"},
        ],
    )
    universe = tmp_path / "universe.csv"
    _write_universe(universe, [{"code": "012922", "name": "YFD", "type": "qdii"}])
    names = tmp_path / "fund_names.json"
    names.write_text("{}", encoding="utf-8")

    rc = guard.main(
        [
            "--policy",
            str(policy),
            "--manifest",
            str(manifest),
            "--nav-dir",
            str(nav_dir),
            "--funds-universe",
            str(universe),
            "--fund-names",
            str(names),
            "--request-codes",
            "012922",
        ]
    )

    output = capsys.readouterr().out
    assert rc == 0
    assert "acc_nav backfill guard dry-run" in output
    assert "writes: false" in output
    assert "backfill_invoked: false" in output
    assert "status: PASS" in output
    assert not (tmp_path / "data").exists()
    assert not (tmp_path / "results").exists()
