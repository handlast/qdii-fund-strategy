"""Read-only backtest eligibility checker for NAV/backtest credibility.

This checker composes the existing NAV basis coverage, credibility gate,
unit-only split audit, and allowlist policy reader. It does not fetch data,
run backfills, create output files, or enter any strategy/backtest path.
It reports research-only eligibility separately from the credibility gate.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, TextIO


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts import audit_unit_only_universe_split_rule as split_audit
from scripts import check_acc_nav_backfill_guard as acc_guard
from scripts import check_backtest_credibility as credibility
from scripts import check_nav_basis_coverage as coverage


STATUS_BLOCKED = "BACKTEST_ELIGIBILITY_BLOCKED"
STATUS_RESEARCH_ELIGIBLE = "RESEARCH_BACKTEST_ELIGIBLE"

# Runtime actions that require the formal credibility gate.  The permission
# names below are read from the existing credibility summary; this mapping
# does not create a second authorization state.
FORMAL_GATE_SCOPES = frozenset({
    "factor_mine",
    "gp_evolve",
    "walkforward",
    "ga_save",
    "gp_register",
    "factor_combine",
    "policy_backfill",
    "backtest_compare",
    "backtest_run",
    "backtest_unified",
    "backtest_dual",
    "daily_signal",
    "daily_pipeline",
    "daily_fetch",
    "ic_full",
    "ic_rolling",
    "alphalens",
    "ic_test",
    "factor_eval",
    "register",
    "industry_daily",
})
FORMAL_GATE_PERMISSION_FIELDS = (
    "factor_mining_allowed",
    "optimization_allowed",
    "shadow_allowed",
    "production_allowed",
)
FORMAL_GATE_BLOCKED_STATUS = "blocked"
FORMAL_GATE_BLOCKED_REASON = "formal_gate_blocked"

SUMMARY_FIELDS = (
    "status",
    "eligible_for_research_backtest",
    "eligible_for_production_backtest",
    "gate_status",
    "adjusted_nav_complete_count",
    "acc_nav_complete_count",
    "unit_only_in_universe",
    "unit_only_out_universe",
    "missing_universe_nav_codes",
    "factor_mining_allowed",
    "optimization_allowed",
    "shadow_allowed",
    "production_allowed",
    "nav_basis_summary",
    "blockers",
    "credibility_blockers",
    "research_blockers",
    "warnings",
    "allowed_actions",
    "forbidden_actions",
    "research_only_constraints",
    "evidence_requirements",
    "input_manifest_summary",
)


def evaluate_formal_gate(scope: str) -> dict[str, Any]:
    """Evaluate a runtime scope against the existing credibility checker.

    Restricted scopes require both a non-blocked credibility status and every
    existing permission flag.  Any checker error is fail-closed and returns a
    stable blocked decision without creating artifacts.
    """
    if scope not in FORMAL_GATE_SCOPES:
        return {
            "allowed": True,
            "status": "allowed",
            "reason": "",
            "scope": scope,
            "gate_status": "",
            "permissions": {},
            "adjusted_nav_source_approved": False,
            "gate_unlock": False,
            "blockers": [],
        }

    try:
        summary = build_eligibility_summary()
        gate_status = str(summary.get("gate_status") or credibility.STATUS_BLOCKED)
        permissions = {
            field: summary.get(field) is True
            for field in FORMAL_GATE_PERMISSION_FIELDS
        }
        blockers = [
            str(item) for item in (summary.get("credibility_blockers") or summary.get("blockers") or [])
        ]
        adjusted_nav_source_approved = (
            _as_int(summary.get("adjusted_nav_complete_count")) > 0
            and "no_approved_adjusted_nav_source_contract" not in blockers
            and "source_contract_not_approved" not in blockers
        )
        allowed = gate_status != credibility.STATUS_BLOCKED and all(permissions.values())
        if not allowed:
            blockers.append(FORMAL_GATE_BLOCKED_REASON)
        return {
            "allowed": allowed,
            "status": "allowed" if allowed else FORMAL_GATE_BLOCKED_STATUS,
            "reason": "" if allowed else FORMAL_GATE_BLOCKED_REASON,
            "scope": scope,
            "gate_status": gate_status,
            "permissions": permissions,
            "adjusted_nav_source_approved": adjusted_nav_source_approved,
            "gate_unlock": allowed,
            "blockers": list(dict.fromkeys(blockers)),
        }
    except Exception:
        return {
            "allowed": False,
            "status": FORMAL_GATE_BLOCKED_STATUS,
            "reason": FORMAL_GATE_BLOCKED_REASON,
            "scope": scope,
            "gate_status": credibility.STATUS_BLOCKED,
            "permissions": {field: False for field in FORMAL_GATE_PERMISSION_FIELDS},
            "adjusted_nav_source_approved": False,
            "gate_unlock": False,
            "blockers": ["formal_gate_check_failed", FORMAL_GATE_BLOCKED_REASON],
        }

MANIFEST_REQUIRED_FIELDS = (
    "code",
    "path",
    "has_acc_nav",
    "has_adjusted_nav",
    "acc_nav_complete_positive",
    "adjusted_nav_complete_positive",
    "nav_basis_used",
    "return_basis",
    "research_only",
    "production_allowed",
    "degraded",
    "degraded_reason",
)

COVERAGE_REQUIRED_FIELDS = (
    "code",
    "has_nav_file",
    "has_acc_nav",
    "acc_nav_complete_positive",
    "has_adjusted_nav",
    "adjusted_nav_complete_positive",
    "nav_basis_used",
    "return_basis",
    "research_only",
    "production_allowed",
    "degraded",
    "degraded_reason",
    "in_universe",
)

KNOWN_NAV_BASES = {"", "adjusted_nav", "acc_nav", "unit_nav", "nav"}
KNOWN_RETURN_BASES = {
    "",
    "adjusted_nav",
    "adjusted_nav_research_candidate",
    "acc_nav",
    "acc_nav_research_only",
    "unit_nav_unadjusted",
    "unit_nav_unadjusted_research_only",
    "no_usable_nav_research_only",
    "execution_price_unit_nav",
}


class EligibilityInputError(RuntimeError):
    """Raised when local checker inputs are missing or malformed."""


def _truthy(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _code(value: object) -> str:
    return coverage._normalize_code(value)


def _codes(rows: list[dict[str, Any]]) -> list[str]:
    return sorted(code for row in rows if (code := _code(row.get("code"))))


def _as_int(value: object) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _count_values(rows: list[dict[str, Any]], field: str) -> dict[str, int]:
    counter = Counter(str(row.get(field) or "<none>") for row in rows)
    return dict(sorted(counter.items()))


def _dedupe(items: list[str]) -> list[str]:
    return sorted(set(item for item in items if item))


def _validate_input_paths(
    *,
    manifest_path: Path,
    nav_dir: Path,
    funds_universe_path: Path,
) -> None:
    if not manifest_path.exists():
        raise EligibilityInputError(f"manifest file not found: {manifest_path}")
    if not nav_dir.exists():
        raise EligibilityInputError(f"NAV directory not found: {nav_dir}")
    if not nav_dir.is_dir():
        raise EligibilityInputError(f"NAV path is not a directory: {nav_dir}")
    if not funds_universe_path.exists():
        raise EligibilityInputError(f"funds universe file not found: {funds_universe_path}")


def _basis_issue(row: dict[str, Any]) -> bool:
    basis = str(row.get("nav_basis_used") or "").strip()
    return_basis = str(row.get("return_basis") or row.get("return_basis_candidate") or "").strip()
    has_nav_file = _truthy(row.get("has_nav_file", True))
    missing_file = str(row.get("degraded_reason") or "") == "missing_nav_file"

    if basis not in KNOWN_NAV_BASES or return_basis not in KNOWN_RETURN_BASES:
        return True
    if has_nav_file and not basis:
        return True
    if not has_nav_file and not missing_file and return_basis != "no_usable_nav_research_only":
        return True
    return False


def read_manifest_summary(path: Path = coverage.DEFAULT_MANIFEST_PATH) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = tuple(reader.fieldnames or ())
            missing = [field for field in MANIFEST_REQUIRED_FIELDS if field not in fields]
            if missing:
                raise EligibilityInputError(
                    "manifest schema missing required fields: " + ",".join(missing)
                )
            rows = [dict(row) for row in reader]
    except EligibilityInputError:
        raise
    except OSError as exc:
        raise EligibilityInputError(f"failed to read manifest: {path}") from exc

    codes = [_code(row.get("code") or row.get("path")) for row in rows]
    duplicates = sorted(code for code, count in Counter(codes).items() if code and count > 1)
    unexplained = sorted(
        _code(row.get("code") or row.get("path"))
        for row in rows
        if _basis_issue(row)
    )
    return {
        "path": str(path),
        "row_count": len(rows),
        "code_count": len([code for code in codes if code]),
        "missing_required_fields": [],
        "duplicate_codes": duplicates,
        "unexplained_nav_basis_codes": [code for code in unexplained if code],
    }


def _validate_coverage_rows(rows: list[dict[str, Any]]) -> dict[str, list[str]]:
    missing_field_errors: list[str] = []
    unexplained_basis_rows: list[dict[str, Any]] = []
    acc_impersonation_rows: list[dict[str, Any]] = []
    unit_production_rows: list[dict[str, Any]] = []

    for row in rows:
        code = _code(row.get("code")) or "<unknown>"
        missing = [field for field in COVERAGE_REQUIRED_FIELDS if field not in row]
        if missing:
            missing_field_errors.append(f"{code}: missing {','.join(missing)}")
            continue

        basis = str(row.get("nav_basis_used") or "").strip()
        return_basis = str(row.get("return_basis") or "").strip()
        has_adjusted = _truthy(row.get("has_adjusted_nav"))
        adjusted_complete = _truthy(row.get("adjusted_nav_complete_positive"))
        has_acc = _truthy(row.get("has_acc_nav"))
        acc_complete = _truthy(row.get("acc_nav_complete_positive"))

        if _basis_issue(row):
            unexplained_basis_rows.append(row)

        claims_adjusted = basis == "adjusted_nav" or return_basis in {
            "adjusted_nav",
            "adjusted_nav_research_candidate",
        }
        if claims_adjusted and not (has_adjusted and adjusted_complete):
            if has_acc or acc_complete:
                acc_impersonation_rows.append(row)
            else:
                unexplained_basis_rows.append(row)

        if basis in {"unit_nav", "nav"}:
            if _truthy(row.get("production_allowed")) or return_basis in {
                "adjusted_nav",
                "adjusted_nav_research_candidate",
                "acc_nav",
                "acc_nav_research_only",
            }:
                unit_production_rows.append(row)

    if missing_field_errors:
        raise EligibilityInputError(
            "coverage rows missing required fields: " + "; ".join(missing_field_errors)
        )

    return {
        "unexplained_nav_basis_codes": _codes(unexplained_basis_rows),
        "acc_nav_impersonation_codes": _codes(acc_impersonation_rows),
        "unit_nav_production_claim_codes": _codes(unit_production_rows),
    }


def _policy_unapproved_source_contract_codes(policy_rows: list[acc_guard.PolicyRow]) -> list[str]:
    return sorted(
        row.code
        for row in policy_rows
        if row.status == "qdii_market_contract_unresolved"
    )


def _nav_basis_summary(
    rows: list[dict[str, Any]],
    coverage_summary: dict[str, Any],
    gate_summary: dict[str, Any],
) -> dict[str, Any]:
    return {
        "total_codes": len(rows),
        "universe_codes": len([row for row in rows if _truthy(row.get("in_universe"))]),
        "missing_nav_file_count": _as_int(gate_summary.get("missing_nav_file_count")),
        "unit_only_degraded_count": _as_int(gate_summary.get("unit_only_degraded_count")),
        "production_allowed_count": _as_int(gate_summary.get("production_allowed_count")),
        "research_only_count": _as_int(gate_summary.get("research_only_count")),
        "nav_basis_used_counts": _count_values(rows, "nav_basis_used"),
        "return_basis_counts": _count_values(rows, "return_basis"),
        "adjusted_nav_complete_codes": coverage_summary.get("adjusted_nav_complete_codes", []),
        "acc_nav_complete_codes": coverage_summary.get("acc_nav_complete_codes", []),
    }


def build_eligibility_summary_from_inputs(
    *,
    coverage_rows: list[dict[str, Any]],
    policy_rows: list[acc_guard.PolicyRow],
    gate_summary: dict[str, Any],
    audit_summary: dict[str, Any],
    manifest_summary: dict[str, Any],
) -> dict[str, Any]:
    row_findings = _validate_coverage_rows(coverage_rows)
    coverage_summary = coverage.build_coverage_summary(coverage_rows)

    gate_status = str(gate_summary.get("status") or "")
    adjusted_count = _as_int(gate_summary.get("adjusted_nav_complete_count"))
    acc_count = _as_int(gate_summary.get("acc_nav_complete_count"))
    unit_only_in = _as_int(gate_summary.get("unit_only_in_universe"))
    unit_only_out = _as_int(gate_summary.get("unit_only_out_universe"))
    missing_codes = list(gate_summary.get("qdii_universe_missing_nav_codes") or [])
    allowlist_overlap = list(audit_summary.get("allowlist_overlap_codes") or [])
    unapproved_contract_codes = _policy_unapproved_source_contract_codes(policy_rows)

    blockers = list(gate_summary.get("blockers") or [])
    if gate_status == credibility.STATUS_BLOCKED:
        blockers.append("gate_status_blocked")
    if adjusted_count == 0:
        blockers.append("missing_adjusted_nav_source")
        blockers.append("no_approved_adjusted_nav_source_contract")
    if unit_only_in > 0:
        blockers.append("unit_only_in_universe_blocker")
    if missing_codes:
        blockers.append("missing_universe_nav_codes")
    if _as_int(gate_summary.get("production_allowed_count")) > 0:
        blockers.append("production_allowed_claim_present")
    if row_findings["acc_nav_impersonation_codes"]:
        blockers.append("acc_nav_impersonates_adjusted_nav")
    if row_findings["unit_nav_production_claim_codes"]:
        blockers.append("unit_nav_production_return_basis_claim")
    if row_findings["unexplained_nav_basis_codes"] or manifest_summary["unexplained_nav_basis_codes"]:
        blockers.append("nav_basis_unexplained")
    if allowlist_overlap:
        blockers.append("allowlist_blocker_queue_overlap")
    if unapproved_contract_codes:
        blockers.append("source_contract_not_approved")
    for field in (
        "factor_mining_allowed",
        "optimization_allowed",
        "shadow_allowed",
        "production_allowed",
    ):
        if gate_summary.get(field) is not False:
            blockers.append("forbidden_permission_flag_true")

    warnings: list[str] = []
    if acc_count > 0:
        warnings.append("acc_nav_research_basis_only_not_adjusted_nav")
    if unit_only_out > 0:
        warnings.append("unit_only_out_of_universe_legacy_observed")
    if audit_summary.get("status") == split_audit.STATUS_FAIL:
        warnings.append("unit_only_split_audit_non_passing_for_current_inputs")
    if row_findings["acc_nav_impersonation_codes"]:
        warnings.append(
            "acc_nav_impersonation_codes=" + ",".join(row_findings["acc_nav_impersonation_codes"])
        )
    if row_findings["unit_nav_production_claim_codes"]:
        warnings.append(
            "unit_nav_production_claim_codes="
            + ",".join(row_findings["unit_nav_production_claim_codes"])
        )
    if allowlist_overlap:
        warnings.append("allowlist_overlap_codes=" + ",".join(allowlist_overlap))
    if unapproved_contract_codes:
        warnings.append("unapproved_source_contract_codes=" + ",".join(unapproved_contract_codes))

    credibility_blockers = _dedupe(blockers)

    # ponytail: research mode is a labeled exploratory path; it never clears
    # the credibility blockers or permits a production-grade conclusion.
    research_basis_values = {
        "adjusted_nav",
        "adjusted_nav_research_candidate",
        "acc_nav",
        "acc_nav_research_only",
        "unit_nav_unadjusted",
        "unit_nav_unadjusted_research_only",
        "execution_price_unit_nav",
    }
    research_inputs = [
        row
        for row in coverage_rows
        if _truthy(row.get("research_only"))
        and _truthy(row.get("has_nav_file"))
        and str(row.get("return_basis") or "") in research_basis_values
    ]
    unlabeled_research_codes = [
        str(row.get("code") or "")
        for row in coverage_rows
        if _truthy(row.get("has_nav_file"))
        and (
            not _truthy(row.get("research_only"))
            or str(row.get("return_basis") or "") not in research_basis_values
        )
    ]
    research_blockers: list[str] = []
    if not research_inputs:
        research_blockers.append("no_research_only_nav_inputs")
    if unlabeled_research_codes:
        research_blockers.append("research_inputs_missing_explicit_labels")
    if row_findings["acc_nav_impersonation_codes"]:
        research_blockers.append("acc_nav_impersonates_adjusted_nav")
    if row_findings["unit_nav_production_claim_codes"]:
        research_blockers.append("unit_nav_production_return_basis_claim")
    if row_findings["unexplained_nav_basis_codes"] or manifest_summary["unexplained_nav_basis_codes"]:
        research_blockers.append("nav_basis_unexplained")
    if allowlist_overlap:
        research_blockers.append("allowlist_blocker_queue_overlap")
    if _as_int(gate_summary.get("production_allowed_count")) > 0:
        research_blockers.append("production_allowed_claim_present")
    if any(
        gate_summary.get(field) is not False
        for field in (
            "factor_mining_allowed",
            "optimization_allowed",
            "shadow_allowed",
            "production_allowed",
        )
    ):
        research_blockers.append("forbidden_permission_flag_true")
    for control_blocker in ("allowlist_policy_invalid", "acc_nav_backfill_guard_failed"):
        if control_blocker in credibility_blockers:
            research_blockers.append(control_blocker)

    if gate_status == credibility.STATUS_BLOCKED:
        warnings.append("research_only_does_not_clear_credibility_gate")
    if adjusted_count == 0:
        warnings.append("research_only_without_approved_adjusted_nav_source")
    if missing_codes:
        warnings.append("research_scope_must_explicitly_handle_missing_universe_codes")
    if unit_only_in > 0:
        warnings.append("research_scope_contains_unit_only_in_universe_rows")
    if unlabeled_research_codes:
        warnings.append(
            "research_inputs_missing_explicit_labels_codes="
            + ",".join(unlabeled_research_codes)
        )
    if research_blockers:
        warnings.append("research_blockers=" + ",".join(_dedupe(research_blockers)))

    research_blockers = _dedupe(research_blockers)
    eligible_for_research = not research_blockers

    return {
        "status": STATUS_RESEARCH_ELIGIBLE if eligible_for_research else STATUS_BLOCKED,
        "eligible_for_research_backtest": eligible_for_research,
        "eligible_for_production_backtest": False,
        "gate_status": gate_status,
        "adjusted_nav_complete_count": adjusted_count,
        "acc_nav_complete_count": acc_count,
        "unit_only_in_universe": unit_only_in,
        "unit_only_out_universe": unit_only_out,
        "missing_universe_nav_codes": missing_codes,
        "factor_mining_allowed": False,
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
        "nav_basis_summary": _nav_basis_summary(
            coverage_rows,
            coverage_summary,
            gate_summary,
        ),
        "blockers": credibility_blockers,
        "credibility_blockers": credibility_blockers,
        "research_blockers": research_blockers,
        "warnings": _dedupe(warnings),
        "allowed_actions": (
            [
                "research_backtest_with_explicit_research_only_basis_and_scope",
                "read_only_audit",
                "checker_fixture_tests",
            ]
            if eligible_for_research
            else ["documentation", "read_only_audit", "checker_fixture_tests"]
        ),
        "forbidden_actions": [
            "factor_mining",
            "optimization",
            "shadow_mode",
            "production_backtest",
            "production_trading",
            "allowlist_approval",
            "nav_backfill",
            "network_fetch",
            "treat_acc_nav_as_adjusted_nav",
            "treat_unit_nav_as_production_return_basis",
        ],
        "research_only_constraints": [
            "results_must_be_marked_research_only=true",
            "results_must_not_be_called_credible_total_return_or_production_grade",
            "fund_and_date_scope_must_be_explicit",
            "missing_or_unit_only_rows_must_be_reported_not_silently_dropped",
            "no_network_fetch_backfill_or_source_approval",
            "no_new_data_or_results_artifacts_without_explicit_write_authorization",
        ],
        "evidence_requirements": [
            "approved_adjusted_nav_source_contract",
            "complete_positive_adjusted_nav_coverage",
            "no_unit_only_in_universe_blocker",
            "no_missing_universe_nav_codes",
            "no_allowlist_blocker_queue_overlap",
            "no_acc_nav_adjusted_impersonation",
            "explicit_nav_basis_manifest_schema",
            "timing_cost_universe_reproducibility_manifest",
        ],
        "input_manifest_summary": manifest_summary,
    }


def build_eligibility_summary(
    *,
    manifest_path: Path = coverage.DEFAULT_MANIFEST_PATH,
    nav_dir: Path = coverage.DEFAULT_NAV_DIR,
    funds_universe_path: Path = coverage.DEFAULT_FUNDS_UNIVERSE_PATH,
    allowlist_policy_path: Path = acc_guard.DEFAULT_POLICY_PATH,
    fund_names_path: Path = coverage.DEFAULT_FUND_NAMES_PATH,
) -> dict[str, Any]:
    _validate_input_paths(
        manifest_path=manifest_path,
        nav_dir=nav_dir,
        funds_universe_path=funds_universe_path,
    )
    manifest_summary = read_manifest_summary(manifest_path)
    coverage_rows = coverage.build_coverage_rows(
        manifest_path=manifest_path,
        nav_dir=nav_dir,
        funds_universe_path=funds_universe_path,
        fund_names_path=fund_names_path,
    )
    policy_rows = acc_guard.read_policy(allowlist_policy_path)
    gate_summary = credibility.build_credibility_summary(
        manifest_path=manifest_path,
        nav_dir=nav_dir,
        funds_universe_path=funds_universe_path,
        fund_names_path=fund_names_path,
        allowlist_policy_path=allowlist_policy_path,
    )
    audit_summary = split_audit.build_audit_summary(
        manifest_path=manifest_path,
        nav_dir=nav_dir,
        funds_universe_path=funds_universe_path,
        fund_names_path=fund_names_path,
        allowlist_policy_path=allowlist_policy_path,
    )
    return build_eligibility_summary_from_inputs(
        coverage_rows=coverage_rows,
        policy_rows=policy_rows,
        gate_summary=gate_summary,
        audit_summary=audit_summary,
        manifest_summary=manifest_summary,
    )


def _format_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ",".join(map(str, value)) if value else "<none>"
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    if value is None:
        return ""
    return str(value)


def write_json(summary: dict[str, Any], stream: TextIO) -> None:
    json.dump({field: summary.get(field) for field in SUMMARY_FIELDS}, stream, ensure_ascii=False, indent=2)
    stream.write("\n")


def write_table(summary: dict[str, Any], stream: TextIO) -> None:
    rows = [(field, _format_value(summary.get(field))) for field in SUMMARY_FIELDS]
    key_width = max(len("field"), *(len(field) for field, _ in rows))
    value_width = max(len("value"), *(len(value) for _, value in rows))
    stream.write(f"{'field'.ljust(key_width)}  {'value'.ljust(value_width)}\n")
    stream.write(f"{('-' * key_width)}  {('-' * value_width)}\n")
    for field, value in rows:
        stream.write(f"{field.ljust(key_width)}  {value.ljust(value_width)}\n")


def write_summary(summary: dict[str, Any], output_json: bool, stream: TextIO) -> None:
    if output_json:
        write_json(summary, stream)
    else:
        write_table(summary, stream)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only backtest eligibility checker. Prints to stdout only and "
            "never fetches, backfills, writes artifacts, optimizes, or runs backtests."
        )
    )
    parser.add_argument("--json", action="store_true", help="Print JSON to stdout.")
    parser.add_argument("--manifest", type=Path, default=coverage.DEFAULT_MANIFEST_PATH)
    parser.add_argument("--nav-dir", type=Path, default=coverage.DEFAULT_NAV_DIR)
    parser.add_argument("--funds-universe", type=Path, default=coverage.DEFAULT_FUNDS_UNIVERSE_PATH)
    parser.add_argument("--allowlist-policy", type=Path, default=acc_guard.DEFAULT_POLICY_PATH)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        summary = build_eligibility_summary(
            manifest_path=args.manifest,
            nav_dir=args.nav_dir,
            funds_universe_path=args.funds_universe,
            allowlist_policy_path=args.allowlist_policy,
        )
        write_summary(summary, args.json, sys.stdout)
        return 0 if summary["eligible_for_research_backtest"] else 1
    except (
        EligibilityInputError,
        coverage.CoverageError,
        acc_guard.GuardError,
        split_audit.AuditInputError,
        credibility.CredibilityError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
