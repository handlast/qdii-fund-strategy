"""Read-only guard for future accumulated-NAV backfill dry-run eligibility.

This script validates a small policy allowlist against the local NAV basis
coverage inventory. It never fetches data, invokes backfill, creates
directories, or writes data/results artifacts.
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts import check_nav_basis_coverage as coverage


DEFAULT_POLICY_PATH = ROOT / "docs" / "qdii_nav_backfill_allowlist.csv"

POLICY_REQUIRED_FIELDS = (
    "code",
    "status",
    "approved_for_backfill_dry_run",
    "approved_for_production",
    "reason",
)

ALLOWED_STATUSES = {
    "approved_acc_nav_pilot",
    "universe_missing_nav",
    "unit_only_degraded",
    "out_of_universe_candidate",
    "blocked_no_adjusted_nav",
    "manual_confirm_required",
    "freeze_missing_nav",
    "exclude_candidate",
    "qdii_market_contract_unresolved",
}

ACC_OR_ADJUSTED = {"acc_nav", "adjusted_nav"}
NEVER_APPROVED_STATUSES = {
    "manual_confirm_required",
    "freeze_missing_nav",
    "exclude_candidate",
    "qdii_market_contract_unresolved",
}


class GuardError(RuntimeError):
    """Raised when the guard policy or local coverage violates the contract."""


@dataclass(frozen=True)
class PolicyRow:
    code: str
    fund_name: str
    universe_status: str
    status: str
    approved_for_backfill_dry_run: bool
    approved_for_production: bool
    expected_nav_basis: str
    reason: str
    notes: str = ""


@dataclass(frozen=True)
class GuardResult:
    errors: tuple[str, ...]
    summary: str

    @property
    def ok(self) -> bool:
        return not self.errors


def _normalize_code(value: object) -> str:
    return coverage._normalize_code(value)  # Keep CLI/code fixture parsing aligned.


def _truthy(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _format_bool(value: object) -> str:
    return "true" if _truthy(value) else "false"


def _parse_policy_bool(value: object, *, field: str, code: str) -> bool:
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "y"}:
        return True
    if text in {"false", "0", "no", "n", ""}:
        return False
    raise GuardError(f"policy row {code}: invalid boolean for {field}: {value!r}")


def _policy_from_csv_row(row: dict[str, str]) -> PolicyRow:
    code = _normalize_code(row.get("code"))
    if not code:
        raise GuardError("policy row has empty code")

    status = str(row.get("status") or row.get("allowlist_status") or "").strip()
    if status not in ALLOWED_STATUSES:
        raise GuardError(f"policy row {code}: unsupported status {status!r}")

    return PolicyRow(
        code=code,
        fund_name=str(row.get("fund_name") or "").strip(),
        universe_status=str(row.get("universe_status") or "").strip(),
        status=status,
        approved_for_backfill_dry_run=_parse_policy_bool(
            row.get("approved_for_backfill_dry_run"),
            field="approved_for_backfill_dry_run",
            code=code,
        ),
        approved_for_production=_parse_policy_bool(
            row.get("approved_for_production"),
            field="approved_for_production",
            code=code,
        ),
        expected_nav_basis=str(row.get("expected_nav_basis") or "").strip(),
        reason=str(row.get("reason") or "").strip(),
        notes=str(row.get("notes") or "").strip(),
    )


def read_policy(path: Path = DEFAULT_POLICY_PATH) -> list[PolicyRow]:
    if not path.exists():
        raise GuardError(f"policy file not found: {path}")
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            fields = set(reader.fieldnames or [])
            missing = [field for field in POLICY_REQUIRED_FIELDS if field not in fields]
            if missing:
                raise GuardError(f"policy schema missing required fields: {','.join(missing)}")
            rows = [_policy_from_csv_row(dict(row)) for row in reader]
    except OSError as exc:
        raise GuardError(f"failed to read policy file: {path}") from exc

    seen: set[str] = set()
    duplicates: list[str] = []
    production_rows: list[str] = []
    for row in rows:
        if row.code in seen:
            duplicates.append(row.code)
        seen.add(row.code)
        if row.approved_for_production:
            production_rows.append(row.code)
    if duplicates:
        raise GuardError(f"policy contains duplicate codes: {','.join(sorted(duplicates))}")
    if production_rows:
        raise GuardError(
            "policy must not approve production rows: "
            + ",".join(sorted(production_rows))
        )
    return rows


def _coverage_by_code(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        code = _normalize_code(row.get("code"))
        if code:
            result[code] = row
    return result


def _row_bool(row: dict[str, Any], field: str) -> bool:
    return _truthy(row.get(field))


def _nav_basis(row: dict[str, Any] | None) -> str:
    if row is None:
        return ""
    return str(row.get("nav_basis_used") or "")


def _display_name(policy: PolicyRow, row: dict[str, Any] | None) -> str:
    if policy.fund_name:
        return policy.fund_name
    if row is not None:
        return str(row.get("fund_name") or "")
    return ""


def _line_for_policy(policy: PolicyRow, row: dict[str, Any] | None) -> str:
    name = _display_name(policy, row)
    pieces = [
        policy.code,
        f"status={policy.status}",
        f"in_universe={_format_bool(row.get('in_universe') if row else False)}",
        f"has_nav_file={_format_bool(row.get('has_nav_file') if row else False)}",
        f"nav_basis={_nav_basis(row) or 'missing'}",
        f"approved_for_backfill_dry_run={_format_bool(policy.approved_for_backfill_dry_run)}",
        "approved_for_production=false",
    ]
    if name:
        pieces.append(f"name={name}")
    return "  " + " ".join(pieces)


def _line_for_missing(row: dict[str, Any], policy: PolicyRow | None) -> str:
    code = _normalize_code(row.get("code"))
    name = str(row.get("fund_name") or (policy.fund_name if policy else ""))
    status = policy.status if policy else "missing_policy"
    pieces = [
        code,
        f"status={status}",
        "has_nav_file=false",
        f"degraded_reason={row.get('degraded_reason') or ''}",
    ]
    if name:
        pieces.append(f"name={name}")
    return "  " + " ".join(pieces)


def _requested_codes(raw_codes: list[str] | tuple[str, ...] | None) -> list[str]:
    codes: list[str] = []
    for value in raw_codes or []:
        for part in str(value).split(","):
            code = _normalize_code(part)
            if code:
                codes.append(code)
    return codes


def evaluate_guard(
    coverage_rows: list[dict[str, Any]],
    policy_rows: list[PolicyRow],
    *,
    requested_codes: list[str] | tuple[str, ...] | None = None,
    production_grade_claim: bool = False,
    policy_path: Path | None = None,
) -> GuardResult:
    rows_by_code = _coverage_by_code(coverage_rows)
    policy_by_code = {row.code: row for row in policy_rows}
    request_codes = _requested_codes(requested_codes)
    errors: list[str] = []

    production_allowed_rows = [
        row for row in coverage_rows if _row_bool(row, "production_allowed")
    ]
    adjusted_complete_rows = [
        row for row in coverage_rows if _row_bool(row, "adjusted_nav_complete_positive")
    ]
    acc_complete_rows = [
        row for row in coverage_rows if _row_bool(row, "acc_nav_complete_positive")
    ]
    frozen_universe_rows = [
        row for row in coverage_rows if _row_bool(row, "in_universe")
    ]
    universe_missing_rows = [
        row
        for row in frozen_universe_rows
        if not _row_bool(row, "has_nav_file")
    ]
    unit_only_rows = [
        row
        for row in coverage_rows
        if _nav_basis(row) in {"unit_nav", "nav"}
    ]

    if production_allowed_rows:
        codes = ",".join(sorted(_normalize_code(row.get("code")) for row in production_allowed_rows))
        errors.append(f"coverage contains production_allowed=true rows: {codes}")

    policy_production_rows = [
        row.code for row in policy_rows if row.approved_for_production
    ]
    if policy_production_rows:
        errors.append(
            "policy contains approved_for_production=true rows: "
            + ",".join(sorted(policy_production_rows))
        )

    if production_grade_claim and not adjusted_complete_rows:
        errors.append(
            "production_grade claim rejected: adjusted_nav complete coverage is 0"
        )

    for code in request_codes:
        policy = policy_by_code.get(code)
        if policy is None:
            errors.append(f"requested code {code} is not in approved allowlist policy")
        elif not policy.approved_for_backfill_dry_run:
            errors.append(
                f"requested code {code} is not approved for backfill dry-run "
                f"(status={policy.status})"
            )

    for policy in policy_rows:
        row = rows_by_code.get(policy.code)
        basis = _nav_basis(row)

        if policy.status == "approved_acc_nav_pilot" and not policy.approved_for_backfill_dry_run:
            errors.append(f"{policy.code}: approved_acc_nav_pilot must be dry-run approved")
        if policy.status != "approved_acc_nav_pilot" and policy.approved_for_backfill_dry_run:
            errors.append(
                f"{policy.code}: only approved_acc_nav_pilot may be dry-run approved"
            )
        if policy.status in NEVER_APPROVED_STATUSES:
            if policy.approved_for_backfill_dry_run:
                errors.append(f"{policy.code}: {policy.status} cannot be dry-run approved")
            if policy.approved_for_production:
                errors.append(f"{policy.code}: {policy.status} cannot approve production")

        if policy.approved_for_backfill_dry_run:
            if row is None:
                errors.append(f"{policy.code}: approved pilot missing from coverage rows")
                continue
            if not _row_bool(row, "in_universe"):
                errors.append(f"{policy.code}: approved pilot is outside frozen universe")
            if not _row_bool(row, "has_nav_file"):
                errors.append(f"{policy.code}: approved pilot has no local NAV file")
            if policy.expected_nav_basis != "acc_nav":
                errors.append(
                    f"{policy.code}: approved pilot expected_nav_basis must be acc_nav"
                )
            if basis != "acc_nav" or not _row_bool(row, "acc_nav_complete_positive"):
                errors.append(
                    f"{policy.code}: approved pilot requires complete positive acc_nav coverage"
                )

        if policy.status == "out_of_universe_candidate":
            if policy.approved_for_backfill_dry_run:
                errors.append(f"{policy.code}: out-of-universe candidate cannot be dry-run approved")
            if row is not None and _row_bool(row, "in_universe"):
                errors.append(
                    f"{policy.code}: candidate is now in frozen universe; update policy explicitly"
                )

        if policy.status == "universe_missing_nav":
            if row is None:
                errors.append(f"{policy.code}: universe_missing_nav policy row is absent from coverage")
            elif not _row_bool(row, "in_universe"):
                errors.append(f"{policy.code}: universe_missing_nav row is not in frozen universe")
            elif _row_bool(row, "has_nav_file"):
                errors.append(f"{policy.code}: policy says missing NAV but coverage has a NAV file")
            elif str(row.get("degraded_reason") or "") != "missing_nav_file":
                errors.append(f"{policy.code}: missing NAV row must have degraded_reason=missing_nav_file")

        if (
            policy.expected_nav_basis in ACC_OR_ADJUSTED
            and row is not None
            and basis in {"unit_nav", "nav", ""}
        ):
            errors.append(
                f"{policy.code}: unit-only or missing NAV coverage is mislabeled as "
                f"{policy.expected_nav_basis}"
            )

        if policy.expected_nav_basis == "adjusted_nav" and row is not None:
            if not _row_bool(row, "adjusted_nav_complete_positive") or basis != "adjusted_nav":
                errors.append(f"{policy.code}: expected adjusted_nav but coverage is {basis or 'missing'}")

    for row in universe_missing_rows:
        code = _normalize_code(row.get("code"))
        policy = policy_by_code.get(code)
        if policy is None or policy.status != "universe_missing_nav":
            errors.append(
                f"{code}: frozen universe missing NAV file is not explicitly guarded in policy"
            )

    approved = [row for row in policy_rows if row.status == "approved_acc_nav_pilot"]
    candidates = [row for row in policy_rows if row.status == "out_of_universe_candidate"]
    missing_policy_codes = {row.code for row in policy_rows if row.status == "universe_missing_nav"}
    missing_sorted = sorted(universe_missing_rows, key=lambda row: _normalize_code(row.get("code")))

    lines = [
        "acc_nav backfill guard dry-run",
        f"policy: {policy_path if policy_path else '<in-memory>'}",
        "frozen_universe_scope: current local funds_universe.csv only",
        "keyword_and_broad_matches: candidate_observation_only",
        "writes: false",
        "network: false",
        "backfill_invoked: false",
        "production_return_allowed: false",
        f"coverage_rows: {len(coverage_rows)}",
        f"frozen_universe_rows: {len(frozen_universe_rows)}",
        f"adjusted_nav_complete_positive: {len(adjusted_complete_rows)}",
        f"acc_nav_complete_positive: {len(acc_complete_rows)}",
        f"unit_only_or_legacy_rows: {len(unit_only_rows)}",
        f"production_allowed_rows: {len(production_allowed_rows)}",
        f"policy_rows: {len(policy_rows)}",
        f"requested_codes: {','.join(request_codes) if request_codes else '<none>'}",
        "approved_acc_nav_pilot:",
    ]
    if approved:
        for policy in sorted(approved, key=lambda row: row.code):
            lines.append(_line_for_policy(policy, rows_by_code.get(policy.code)))
    else:
        lines.append("  <none>")

    lines.append("out_of_universe_observed:")
    if candidates:
        for policy in sorted(candidates, key=lambda row: row.code):
            lines.append(_line_for_policy(policy, rows_by_code.get(policy.code)))
    else:
        lines.append("  <none>")

    lines.append("universe_missing_nav:")
    if missing_sorted:
        for row in missing_sorted:
            code = _normalize_code(row.get("code"))
            lines.append(_line_for_missing(row, policy_by_code.get(code)))
    elif missing_policy_codes:
        for code in sorted(missing_policy_codes):
            lines.append(_line_for_policy(policy_by_code[code], rows_by_code.get(code)))
    else:
        lines.append("  <none>")

    if errors:
        lines.append("errors:")
        for error in errors:
            lines.append(f"  - {error}")
        lines.append("status: FAIL")
    else:
        lines.append("status: PASS")

    return GuardResult(errors=tuple(errors), summary="\n".join(lines) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only accumulated-NAV backfill guard. Prints a dry-run summary "
            "and never writes files or invokes backfill."
        )
    )
    parser.add_argument("--policy", type=Path, default=DEFAULT_POLICY_PATH)
    parser.add_argument("--manifest", type=Path, default=coverage.DEFAULT_MANIFEST_PATH)
    parser.add_argument("--nav-dir", type=Path, default=coverage.DEFAULT_NAV_DIR)
    parser.add_argument("--funds-universe", type=Path, default=coverage.DEFAULT_FUNDS_UNIVERSE_PATH)
    parser.add_argument("--fund-names", type=Path, default=coverage.DEFAULT_FUND_NAMES_PATH)
    parser.add_argument(
        "--request-codes",
        default="",
        help="Comma-separated codes to validate for future dry-run backfill eligibility.",
    )
    parser.add_argument(
        "--production-grade-claim",
        action="store_true",
        help="Reject a caller claim that the current coverage is production-grade.",
    )
    args = parser.parse_args(argv)

    try:
        policy_rows = read_policy(args.policy)
        coverage_rows = coverage.build_coverage_rows(
            manifest_path=args.manifest,
            nav_dir=args.nav_dir,
            funds_universe_path=args.funds_universe,
            fund_names_path=args.fund_names,
        )
        result = evaluate_guard(
            coverage_rows,
            policy_rows,
            requested_codes=[args.request_codes],
            production_grade_claim=args.production_grade_claim,
            policy_path=args.policy,
        )
        sys.stdout.write(result.summary)
        return 0 if result.ok else 1
    except (GuardError, coverage.CoverageError) as exc:
        sys.stdout.write(
            "acc_nav backfill guard dry-run\n"
            "writes: false\n"
            "network: false\n"
            "backfill_invoked: false\n"
            "errors:\n"
            f"  - {exc}\n"
            "status: FAIL\n"
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
