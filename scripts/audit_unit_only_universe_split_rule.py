"""Read-only audit for the unit-only universe QDII literal split rule.

This checker verifies the documented governance facts for the current local
NAV/backtest credibility state. It reads existing local metadata only, prints
to stdout, and never fetches, backfills, or writes data/results artifacts.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, TextIO


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts import check_acc_nav_backfill_guard as acc_guard
from scripts import check_backtest_credibility as credibility
from scripts import check_nav_basis_coverage as coverage


MANUAL_IDENTITY_CODES = frozenset(
    {
        "000043",
        "002393",
        "003385",
        "003387",
        "004998",
        "012228",
        "022888",
        "024773",
        "025662",
        "050015",
        "070012",
        "160141",
        "164906",
        "241001",
        "501029",
        "501300",
    }
)
KNOWN_NO_EXACT_QDII_CODES = frozenset({"005963", "007942", "020357"})

EXPECTED_COUNTS = {
    "unit_only_in_universe": 127,
    "manual_identity": 16,
    "remaining": 111,
    "exact_qdii": 60,
    "no_exact_qdii": 51,
    "allowlist_overlap": 0,
    "adjusted_nav_complete_count": 0,
}

UNIT_ONLY_NAV_BASES = {"nav", "unit_nav"}
UNIT_ONLY_DEGRADED_REASON = "legacy_nav_column_unit_nav_unadjusted"
STATUS_PASS = "PASS"
STATUS_FAIL = "FAIL"

SUMMARY_FIELDS = (
    "status",
    "unit_only_in_universe",
    "manual_identity",
    "remaining",
    "exact_qdii",
    "no_exact_qdii",
    "known_no_exact_qdii",
    "allowlist_overlap",
    "adjusted_nav_complete_count",
    "gate_status",
    "factor_mining_allowed",
    "optimization_allowed",
    "shadow_allowed",
    "production_allowed",
    "failures",
)


class AuditInputError(RuntimeError):
    """Raised when local audit inputs are missing required fields."""


def _truthy(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _code(value: object) -> str:
    return coverage._normalize_code(value)


def _codes(rows: list[dict[str, Any]]) -> list[str]:
    return sorted(code for row in rows if (code := _code(row.get("code"))))


def _require_row_fields(rows: list[dict[str, Any]], required_fields: tuple[str, ...]) -> None:
    for row in rows:
        missing = [field for field in required_fields if field not in row]
        if missing:
            code = _code(row.get("code")) or "<unknown>"
            raise AuditInputError(
                f"coverage row {code} missing required fields: {','.join(missing)}"
            )


def _require_mapping_fields(
    mapping: dict[str, Any],
    required_fields: tuple[str, ...],
    *,
    label: str,
) -> None:
    missing = [field for field in required_fields if field not in mapping]
    if missing:
        raise AuditInputError(f"{label} missing required fields: {','.join(missing)}")


def _universe_names_by_code(universe_rows: dict[str, dict[str, str]]) -> dict[str, str]:
    names: dict[str, str] = {}
    missing: list[str] = []
    for raw_code, row in universe_rows.items():
        code = _code(row.get("code") or raw_code)
        name = str(row.get("name") or row.get("fund_name") or "").strip()
        if not name:
            missing.append(code)
        names[code] = name
    if missing:
        raise AuditInputError(
            "funds universe rows missing name/fund_name: " + ",".join(sorted(missing))
        )
    return names


def _check_equal(
    failures: list[str],
    field: str,
    actual: object,
    expected: object,
) -> None:
    if actual != expected:
        failures.append(f"{field}: expected {expected!r}, got {actual!r}")


def _check_false_flags(failures: list[str], gate_summary: dict[str, Any]) -> None:
    for field in (
        "factor_mining_allowed",
        "optimization_allowed",
        "shadow_allowed",
        "production_allowed",
    ):
        if gate_summary.get(field) is not False:
            failures.append(f"{field}: expected False, got {gate_summary.get(field)!r}")


def build_audit_summary_from_rows(
    coverage_rows: list[dict[str, Any]],
    universe_rows: dict[str, dict[str, str]],
    policy_rows: list[acc_guard.PolicyRow],
    gate_summary: dict[str, Any],
) -> dict[str, Any]:
    """Build the audit summary from already-read local rows."""
    _require_row_fields(
        coverage_rows,
        (
            "code",
            "fund_name",
            "in_universe",
            "nav_basis_used",
            "degraded",
            "degraded_reason",
        ),
    )
    _require_mapping_fields(
        gate_summary,
        (
            "adjusted_nav_complete_count",
            "status",
            "factor_mining_allowed",
            "optimization_allowed",
            "shadow_allowed",
            "production_allowed",
        ),
        label="gate summary",
    )
    universe_names = _universe_names_by_code(universe_rows)

    unit_only_rows = [
        row
        for row in coverage_rows
        if _truthy(row.get("in_universe"))
        and str(row.get("nav_basis_used") or "") in UNIT_ONLY_NAV_BASES
        and _truthy(row.get("degraded"))
        and str(row.get("degraded_reason") or "") == UNIT_ONLY_DEGRADED_REASON
    ]
    unit_only_codes = set(_codes(unit_only_rows))

    missing_universe_names = sorted(code for code in unit_only_codes if code not in universe_names)
    if missing_universe_names:
        raise AuditInputError(
            "unit-only rows missing universe fund_name source: "
            + ",".join(missing_universe_names)
        )

    manual_codes_in_unit = sorted(MANUAL_IDENTITY_CODES & unit_only_codes)
    remaining_rows = [
        row for row in unit_only_rows if _code(row.get("code")) not in MANUAL_IDENTITY_CODES
    ]
    exact_qdii_rows = [
        row
        for row in remaining_rows
        if "QDII" in universe_names[_code(row.get("code"))]
    ]
    no_exact_qdii_rows = [
        row
        for row in remaining_rows
        if "QDII" not in universe_names[_code(row.get("code"))]
    ]
    exact_qdii_codes = _codes(exact_qdii_rows)
    no_exact_qdii_codes = _codes(no_exact_qdii_rows)
    known_no_exact_qdii = sorted(KNOWN_NO_EXACT_QDII_CODES & set(no_exact_qdii_codes))
    allowlist_codes = {row.code for row in policy_rows}
    allowlist_overlap_codes = sorted(allowlist_codes & unit_only_codes)

    failures: list[str] = []
    _check_equal(
        failures,
        "unit_only_in_universe",
        len(unit_only_rows),
        EXPECTED_COUNTS["unit_only_in_universe"],
    )
    _check_equal(
        failures,
        "manual_identity",
        len(manual_codes_in_unit),
        EXPECTED_COUNTS["manual_identity"],
    )
    missing_manual = sorted(MANUAL_IDENTITY_CODES - unit_only_codes)
    if missing_manual:
        failures.append("manual identity codes missing from 127: " + ",".join(missing_manual))
    _check_equal(failures, "remaining", len(remaining_rows), EXPECTED_COUNTS["remaining"])
    _check_equal(failures, "exact_qdii", len(exact_qdii_rows), EXPECTED_COUNTS["exact_qdii"])
    _check_equal(
        failures,
        "no_exact_qdii",
        len(no_exact_qdii_rows),
        EXPECTED_COUNTS["no_exact_qdii"],
    )
    missing_known = sorted(KNOWN_NO_EXACT_QDII_CODES - set(no_exact_qdii_codes))
    if missing_known:
        failures.append("known no-exact-QDII codes misclassified: " + ",".join(missing_known))
    _check_equal(
        failures,
        "allowlist_overlap",
        len(allowlist_overlap_codes),
        EXPECTED_COUNTS["allowlist_overlap"],
    )
    _check_equal(
        failures,
        "adjusted_nav_complete_count",
        gate_summary.get("adjusted_nav_complete_count"),
        EXPECTED_COUNTS["adjusted_nav_complete_count"],
    )
    _check_equal(
        failures,
        "gate_status",
        gate_summary.get("status"),
        credibility.STATUS_BLOCKED,
    )
    _check_false_flags(failures, gate_summary)

    status = STATUS_FAIL if failures else STATUS_PASS
    return {
        "status": status,
        "unit_only_in_universe": len(unit_only_rows),
        "manual_identity": len(manual_codes_in_unit),
        "remaining": len(remaining_rows),
        "exact_qdii": len(exact_qdii_rows),
        "no_exact_qdii": len(no_exact_qdii_rows),
        "known_no_exact_qdii": known_no_exact_qdii,
        "allowlist_overlap": len(allowlist_overlap_codes),
        "allowlist_overlap_codes": allowlist_overlap_codes,
        "adjusted_nav_complete_count": gate_summary.get("adjusted_nav_complete_count"),
        "gate_status": gate_summary.get("status"),
        "factor_mining_allowed": gate_summary.get("factor_mining_allowed"),
        "optimization_allowed": gate_summary.get("optimization_allowed"),
        "shadow_allowed": gate_summary.get("shadow_allowed"),
        "production_allowed": gate_summary.get("production_allowed"),
        "exact_qdii_codes": exact_qdii_codes,
        "no_exact_qdii_codes": no_exact_qdii_codes,
        "manual_identity_codes": manual_codes_in_unit,
        "failures": failures,
    }


def build_audit_summary(
    *,
    manifest_path: Path = coverage.DEFAULT_MANIFEST_PATH,
    nav_dir: Path = coverage.DEFAULT_NAV_DIR,
    funds_universe_path: Path = coverage.DEFAULT_FUNDS_UNIVERSE_PATH,
    fund_names_path: Path = coverage.DEFAULT_FUND_NAMES_PATH,
    allowlist_policy_path: Path = acc_guard.DEFAULT_POLICY_PATH,
) -> dict[str, Any]:
    coverage_rows = coverage.build_coverage_rows(
        manifest_path=manifest_path,
        nav_dir=nav_dir,
        funds_universe_path=funds_universe_path,
        fund_names_path=fund_names_path,
    )
    universe_rows = coverage.read_funds_universe(funds_universe_path)
    policy_rows = acc_guard.read_policy(allowlist_policy_path)
    gate_summary = credibility.build_credibility_summary(
        manifest_path=manifest_path,
        nav_dir=nav_dir,
        funds_universe_path=funds_universe_path,
        fund_names_path=fund_names_path,
        allowlist_policy_path=allowlist_policy_path,
    )
    return build_audit_summary_from_rows(
        coverage_rows,
        universe_rows,
        policy_rows,
        gate_summary,
    )


def _format_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ",".join(map(str, value)) if value else "<none>"
    if value is None:
        return ""
    return str(value)


def write_json(summary: dict[str, Any], stream: TextIO) -> None:
    json.dump(
        {field: summary.get(field) for field in SUMMARY_FIELDS},
        stream,
        ensure_ascii=False,
        indent=2,
    )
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only audit for the unit-only universe QDII literal split rule. "
            "Prints to stdout and never writes files or fetches data."
        )
    )
    parser.add_argument("--manifest", type=Path, default=coverage.DEFAULT_MANIFEST_PATH)
    parser.add_argument("--nav-dir", type=Path, default=coverage.DEFAULT_NAV_DIR)
    parser.add_argument("--funds-universe", type=Path, default=coverage.DEFAULT_FUNDS_UNIVERSE_PATH)
    parser.add_argument("--fund-names", type=Path, default=coverage.DEFAULT_FUND_NAMES_PATH)
    parser.add_argument("--allowlist-policy", type=Path, default=acc_guard.DEFAULT_POLICY_PATH)
    parser.add_argument("--json", action="store_true", help="Print JSON to stdout.")
    args = parser.parse_args(argv)

    try:
        summary = build_audit_summary(
            manifest_path=args.manifest,
            nav_dir=args.nav_dir,
            funds_universe_path=args.funds_universe,
            fund_names_path=args.fund_names,
            allowlist_policy_path=args.allowlist_policy,
        )
        write_summary(summary, args.json, sys.stdout)
        return 0 if summary["status"] == STATUS_PASS else 1
    except (AuditInputError, coverage.CoverageError, acc_guard.GuardError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
