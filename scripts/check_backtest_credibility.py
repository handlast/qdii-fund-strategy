"""Read-only backtest credibility gate for local NAV return basis.

This checker decides whether current local backtest return evidence is
credible enough to trust. It does not fetch data, run backfills, create
directories, or write data/results artifacts.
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
from scripts import check_nav_basis_coverage as coverage


DEFAULT_POLICY_PATH = acc_guard.DEFAULT_POLICY_PATH

STATUS_BLOCKED = "BACKTEST_CREDIBILITY_BLOCKED"
STATUS_RESEARCH_ONLY = "RESEARCH_ONLY"

SUMMARY_FIELDS = (
    "total_codes",
    "universe_codes",
    "missing_nav_file_count",
    "adjusted_nav_complete_count",
    "acc_nav_complete_count",
    "unit_only_degraded_count",
    "unit_only_in_universe",
    "unit_only_out_universe",
    "factor_mining_allowed",
    "optimization_allowed",
    "shadow_allowed",
    "production_allowed",
    "production_allowed_count",
    "research_only_count",
    "qdii_universe_missing_nav_codes",
    "approved_acc_nav_pilot_codes",
    "out_of_universe_candidate_codes",
    "detailed_blockers",
    "blockers",
    "status",
)


class CredibilityError(RuntimeError):
    """Raised when the credibility checker cannot read local inputs."""


def _truthy(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _code(row: dict[str, Any]) -> str:
    return coverage._normalize_code(row.get("code"))


def _codes(rows: list[dict[str, Any]]) -> list[str]:
    return sorted(code for row in rows if (code := _code(row)))


def _policy_codes(policy_rows: list[acc_guard.PolicyRow], status: str) -> list[str]:
    return sorted(row.code for row in policy_rows if row.status == status)


def build_credibility_summary_from_rows(
    coverage_rows: list[dict[str, Any]],
    policy_rows: list[acc_guard.PolicyRow],
    *,
    policy_error: str | None = None,
    guard_errors: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Build the credibility summary from already-read local coverage/policy rows."""
    universe_rows = [row for row in coverage_rows if _truthy(row.get("in_universe"))]
    missing_nav_rows = [row for row in coverage_rows if not _truthy(row.get("has_nav_file"))]
    adjusted_complete_rows = [
        row for row in coverage_rows if _truthy(row.get("adjusted_nav_complete_positive"))
    ]
    acc_complete_rows = [
        row for row in coverage_rows if _truthy(row.get("acc_nav_complete_positive"))
    ]
    production_allowed_rows = [
        row for row in coverage_rows if _truthy(row.get("production_allowed"))
    ]
    research_only_rows = [row for row in coverage_rows if _truthy(row.get("research_only"))]
    unit_only_degraded_rows = [
        row
        for row in coverage_rows
        if str(row.get("nav_basis_used") or "") in {"unit_nav", "nav"}
        and _truthy(row.get("degraded"))
    ]
    universe_missing_nav_rows = [
        row
        for row in universe_rows
        if not _truthy(row.get("has_nav_file"))
    ]
    coverage_summary = coverage.build_coverage_summary(coverage_rows)

    blockers: list[str] = []
    detailed_blockers: list[str] = []
    if production_allowed_rows:
        blockers.append("production_allowed_true")
    if not adjusted_complete_rows:
        blockers.append("missing_adjusted_nav_source")
        detailed_blockers.append("no_approved_adjusted_nav_source")
    if acc_complete_rows and not adjusted_complete_rows:
        detailed_blockers.append("acc_nav_research_basis_only")
    if unit_only_degraded_rows:
        blockers.append("unit_only_degraded_nav")
    if int(coverage_summary["unit_only_in_universe"]) > 0:
        detailed_blockers.append("unit_only_in_universe_remediation_queue")
    if int(coverage_summary["unit_only_out_universe"]) > 0:
        detailed_blockers.append("unit_only_out_of_universe_legacy_observed")
    if universe_missing_nav_rows:
        blockers.append("qdii_universe_missing_nav")
        detailed_blockers.append("frozen_universe_missing_nav_policy")
    if policy_error:
        blockers.append("allowlist_policy_invalid")
    elif guard_errors:
        blockers.append("acc_nav_backfill_guard_failed")

    return {
        "total_codes": len(coverage_rows),
        "universe_codes": len(universe_rows),
        "missing_nav_file_count": len(missing_nav_rows),
        "adjusted_nav_complete_count": len(adjusted_complete_rows),
        "acc_nav_complete_count": len(acc_complete_rows),
        "unit_only_degraded_count": len(unit_only_degraded_rows),
        "unit_only_in_universe": coverage_summary["unit_only_in_universe"],
        "unit_only_out_universe": coverage_summary["unit_only_out_universe"],
        "factor_mining_allowed": False,
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
        "production_allowed_count": len(production_allowed_rows),
        "research_only_count": len(research_only_rows),
        "qdii_universe_missing_nav_codes": _codes(universe_missing_nav_rows),
        "approved_acc_nav_pilot_codes": _policy_codes(policy_rows, "approved_acc_nav_pilot"),
        "out_of_universe_candidate_codes": _policy_codes(policy_rows, "out_of_universe_candidate"),
        "detailed_blockers": sorted(set(detailed_blockers)),
        "blockers": blockers,
        "status": STATUS_BLOCKED if blockers else STATUS_RESEARCH_ONLY,
    }


def build_credibility_summary(
    *,
    manifest_path: Path = coverage.DEFAULT_MANIFEST_PATH,
    nav_dir: Path = coverage.DEFAULT_NAV_DIR,
    funds_universe_path: Path = coverage.DEFAULT_FUNDS_UNIVERSE_PATH,
    fund_names_path: Path = coverage.DEFAULT_FUND_NAMES_PATH,
    allowlist_policy_path: Path = DEFAULT_POLICY_PATH,
) -> dict[str, Any]:
    coverage_rows = coverage.build_coverage_rows(
        manifest_path=manifest_path,
        nav_dir=nav_dir,
        funds_universe_path=funds_universe_path,
        fund_names_path=fund_names_path,
    )

    policy_rows: list[acc_guard.PolicyRow] = []
    policy_error: str | None = None
    guard_errors: tuple[str, ...] = ()
    try:
        policy_rows = acc_guard.read_policy(allowlist_policy_path)
        guard_result = acc_guard.evaluate_guard(
            coverage_rows,
            policy_rows,
            policy_path=allowlist_policy_path,
        )
        guard_errors = guard_result.errors
    except acc_guard.GuardError as exc:
        policy_error = str(exc)

    return build_credibility_summary_from_rows(
        coverage_rows,
        policy_rows,
        policy_error=policy_error,
        guard_errors=guard_errors,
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


def write_summary(summary: dict[str, Any], output_format: str, stream: TextIO) -> None:
    if output_format == "json":
        write_json(summary, stream)
    elif output_format == "table":
        write_table(summary, stream)
    else:
        raise CredibilityError(f"unsupported output format: {output_format}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only backtest credibility gate. Prints a summary to stdout "
            "and never fetches, backfills, or writes data/results artifacts."
        )
    )
    parser.add_argument("--manifest", type=Path, default=coverage.DEFAULT_MANIFEST_PATH)
    parser.add_argument("--nav-dir", type=Path, default=coverage.DEFAULT_NAV_DIR)
    parser.add_argument("--funds-universe", type=Path, default=coverage.DEFAULT_FUNDS_UNIVERSE_PATH)
    parser.add_argument("--fund-names", type=Path, default=coverage.DEFAULT_FUND_NAMES_PATH)
    parser.add_argument("--allowlist-policy", type=Path, default=DEFAULT_POLICY_PATH)
    parser.add_argument("--format", choices=("table", "json"), default="table")
    args = parser.parse_args(argv)

    try:
        summary = build_credibility_summary(
            manifest_path=args.manifest,
            nav_dir=args.nav_dir,
            funds_universe_path=args.funds_universe,
            fund_names_path=args.fund_names,
            allowlist_policy_path=args.allowlist_policy,
        )
        write_summary(summary, args.format, sys.stdout)
        return 0
    except (CredibilityError, coverage.CoverageError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
