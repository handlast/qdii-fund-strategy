"""Read-only artifact contract checker for backtest result manifests.

This checker validates the shape of a supplied JSON manifest only. It does
not run a backtest, fetch data, create directories, write artifacts, or unlock
any gate.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, TextIO

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.backtest.contract import validate_result_gate


STATUS_REJECTED = "BACKTEST_RESULT_ARTIFACT_REJECTED"
STATUS_CONTRACT_ONLY = "BACKTEST_RESULT_ARTIFACT_CONTRACT_ONLY"

ELIGIBILITY_BLOCKED = "BACKTEST_ELIGIBILITY_BLOCKED"
CREDIBILITY_BLOCKED = "BACKTEST_CREDIBILITY_BLOCKED"

PERMISSION_FLAGS = (
    "factor_mining_allowed",
    "optimization_allowed",
    "shadow_allowed",
    "production_allowed",
)

TIMING_FIELDS = (
    "signal_date",
    "visible_date",
    "valuation_date",
    "publication_date",
    "execution_date",
    "confirmation_date",
    "settlement_date",
)

NAV_BASES = {"unit_nav", "acc_nav", "adjusted_nav"}

NON_PROMOTION_STATEMENT = (
    "This checker validates artifact contract shape only; it does not prove "
    "real backtest credibility and does not unlock factor mining, optimization, "
    "shadow mode, production, or any permission flag."
)

REQUIRED_SCALAR_FIELDS = (
    "strategy.strategy_id",
    "strategy.strategy_version",
    "command",
    "config.path",
    "config.checksum",
    "code.commit",
    "code.dirty_worktree",
    "universe.version",
    "universe.inclusion_reasons",
    "universe.exclusion_reasons",
    "return_basis.basis",
    "return_basis.research_only",
    "return_basis.degraded",
    "calendar.fund_rule_calendar_evidence",
    "calendar.qdii_calendar_evidence",
    "assumptions.fees",
    "assumptions.slippage",
    "assumptions.quota",
    "assumptions.suspension",
    "ledger.path",
    "ledger.checksum",
    "trades_orders.path",
    "trades_orders.checksum",
    "benchmark.benchmark_id",
    "benchmark.cash_flow_attribution_basis",
    "metrics.path",
    "metrics.checksum",
    "logs.stdout.path",
    "logs.stdout.checksum",
    "logs.stderr.path",
    "logs.stderr.checksum",
    "logs.log.path",
    "logs.log.checksum",
    "gate_snapshot.eligibility_status",
    "gate_snapshot.credibility_status",
    "gate_snapshot.blockers",
)

SUMMARY_FIELDS = (
    "status",
    "blockers",
    "missing_fields",
    "permission_flags",
    "factor_mining_allowed",
    "optimization_allowed",
    "shadow_allowed",
    "production_allowed",
    "production_grade_credible",
    "gate_status_snapshot",
    "explicit_non_promotion_statement",
)


class ArtifactInputError(RuntimeError):
    """Raised when the manifest file itself cannot be read as JSON."""


def _dedupe(items: list[str]) -> list[str]:
    return sorted(set(item for item in items if item))


def _get_path(value: dict[str, Any], dotted: str) -> Any:
    current: Any = value
    for part in dotted.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _missing_scalar_fields(manifest: dict[str, Any]) -> list[str]:
    return [field for field in REQUIRED_SCALAR_FIELDS if _is_missing(_get_path(manifest, field))]


def _list_items(manifest: dict[str, Any], field: str) -> list[Any]:
    value = manifest.get(field)
    return value if isinstance(value, list) else []


def _validate_data_sources(manifest: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    sources = _list_items(manifest, "data_sources")
    if not sources:
        return ["data_sources"]
    for index, source in enumerate(sources):
        if not isinstance(source, dict):
            missing.append(f"data_sources[{index}]")
            continue
        if _is_missing(source.get("name")):
            missing.append(f"data_sources[{index}].name")
        if _is_missing(source.get("identity")):
            missing.append(f"data_sources[{index}].identity")
    return missing


def _validate_raw_inputs(manifest: dict[str, Any]) -> tuple[list[str], bool]:
    missing: list[str] = []
    missing_checksum = False
    inputs = _list_items(manifest, "raw_inputs")
    if not inputs:
        return ["raw_inputs"], True
    for index, item in enumerate(inputs):
        if not isinstance(item, dict):
            missing.append(f"raw_inputs[{index}]")
            missing_checksum = True
            continue
        if _is_missing(item.get("path")):
            missing.append(f"raw_inputs[{index}].path")
        if _is_missing(item.get("checksum")):
            missing.append(f"raw_inputs[{index}].checksum")
            missing_checksum = True
    return missing, missing_checksum


def _validate_nav_basis(manifest: dict[str, Any]) -> tuple[list[str], bool]:
    missing: list[str] = []
    unknown_basis = False
    rows = _list_items(manifest, "fund_nav_basis")
    if not rows:
        return ["fund_nav_basis"], True
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            missing.append(f"fund_nav_basis[{index}]")
            unknown_basis = True
            continue
        if _is_missing(row.get("fund_code")):
            missing.append(f"fund_nav_basis[{index}].fund_code")
        basis = row.get("nav_basis")
        if _is_missing(basis):
            missing.append(f"fund_nav_basis[{index}].nav_basis")
            unknown_basis = True
        elif str(basis) not in NAV_BASES:
            unknown_basis = True
    return missing, unknown_basis


def _validate_timing(manifest: dict[str, Any]) -> list[str]:
    timing = manifest.get("timing")
    if not isinstance(timing, dict):
        return [f"timing.{field}" for field in TIMING_FIELDS]
    return [f"timing.{field}" for field in TIMING_FIELDS if _is_missing(timing.get(field))]


def _permission_snapshot(manifest: dict[str, Any]) -> dict[str, Any]:
    flags = manifest.get("permission_flags")
    if not isinstance(flags, dict):
        return {}
    return {field: flags.get(field) for field in PERMISSION_FLAGS}


def _gate_status_snapshot(manifest: dict[str, Any]) -> dict[str, Any]:
    gate = manifest.get("gate_snapshot")
    if not isinstance(gate, dict):
        return {}
    return {
        "eligibility_status": gate.get("eligibility_status"),
        "credibility_status": gate.get("credibility_status"),
        "blockers": gate.get("blockers"),
    }


def _has_summary_metrics_only(manifest: dict[str, Any]) -> bool:
    summary_keys = {"summary_metrics", "metrics_summary"}
    has_summary = any(key in manifest for key in summary_keys)
    has_audit_artifacts = any(
        key in manifest for key in ("raw_inputs", "ledger", "trades_orders", "gate_snapshot")
    )
    return has_summary and not has_audit_artifacts


def build_result_artifact_summary_from_manifest(manifest: Any) -> dict[str, Any]:
    blockers: list[str] = []
    missing_fields: list[str] = []

    if not isinstance(manifest, dict):
        manifest = {}
        blockers.append("manifest_not_object")

    try:
        result_gate = validate_result_gate(manifest)
    except ValueError as exc:
        raise ArtifactInputError(str(exc)) from exc

    missing_fields.extend(_missing_scalar_fields(manifest))
    missing_fields.extend(_validate_data_sources(manifest))
    raw_missing, raw_missing_checksum = _validate_raw_inputs(manifest)
    missing_fields.extend(raw_missing)
    nav_missing, unknown_nav_basis = _validate_nav_basis(manifest)
    missing_fields.extend(nav_missing)
    timing_missing = _validate_timing(manifest)
    missing_fields.extend(timing_missing)

    permission_flags = _permission_snapshot(manifest)
    for field in PERMISSION_FLAGS:
        if field not in permission_flags:
            missing_fields.append(f"permission_flags.{field}")

    gate_snapshot = _gate_status_snapshot(manifest)

    if missing_fields:
        blockers.append("missing_required_fields")
    if _has_summary_metrics_only(manifest):
        blockers.append("summary_metrics_only_not_credible")
    if any(field.startswith("ledger.") for field in missing_fields):
        blockers.append("missing_ledger")
    if raw_missing_checksum:
        blockers.append("missing_input_checksums")
    if unknown_nav_basis:
        blockers.append("unknown_nav_basis")
    if timing_missing:
        blockers.append("missing_timing_basis")
    if "gate_snapshot.eligibility_status" in missing_fields or "gate_snapshot.credibility_status" in missing_fields:
        blockers.append("missing_gate_snapshot")
    elif (
        gate_snapshot.get("eligibility_status") != ELIGIBILITY_BLOCKED
        or gate_snapshot.get("credibility_status") != CREDIBILITY_BLOCKED
    ):
        blockers.append("gate_snapshot_not_blocked")

    gate_blockers = gate_snapshot.get("blockers")
    if isinstance(gate_blockers, list) and not gate_blockers:
        blockers.append("gate_snapshot_missing_blockers")

    if any(permission_flags.get(field) is not False for field in PERMISSION_FLAGS):
        blockers.append("permission_flags_not_all_false")

    return_basis = manifest.get("return_basis") if isinstance(manifest, dict) else {}
    if not isinstance(return_basis, dict):
        return_basis = {}
    production_claimed = any(
        bool(return_basis.get(field))
        for field in ("production_grade_claimed", "production_grade_credible", "credible_for_production")
    )
    if production_claimed:
        blockers.append("production_grade_claim_not_allowed_by_contract_checker")
    if production_claimed and (
        bool(return_basis.get("research_only")) or bool(return_basis.get("degraded"))
    ):
        blockers.append("research_or_degraded_basis_impersonates_production")

    blockers = _dedupe(blockers)
    missing_fields = _dedupe(missing_fields)
    status = STATUS_REJECTED if blockers else STATUS_CONTRACT_ONLY

    return {
        "status": status,
        "blockers": blockers,
        "missing_fields": missing_fields,
        "permission_flags": permission_flags,
        "factor_mining_allowed": False,
        "optimization_allowed": False,
        "shadow_allowed": False,
        **result_gate,
        "production_grade_credible": False,
        "gate_status_snapshot": gate_snapshot,
        "explicit_non_promotion_statement": NON_PROMOTION_STATEMENT,
    }


def read_manifest(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except json.JSONDecodeError as exc:
        raise ArtifactInputError(f"manifest is not valid JSON: {path}") from exc
    except OSError as exc:
        raise ArtifactInputError(f"failed to read manifest: {path}") from exc


def build_result_artifact_summary(path: Path) -> dict[str, Any]:
    return build_result_artifact_summary_from_manifest(read_manifest(path))


def _format_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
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


def write_summary(summary: dict[str, Any], output_format: str, stream: TextIO) -> None:
    if output_format == "json":
        write_json(summary, stream)
    elif output_format == "table":
        write_table(summary, stream)
    else:
        raise ArtifactInputError(f"unsupported output format: {output_format}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Read-only backtest result artifact contract checker. Prints to "
            "stdout only and never runs backtests, fetches, backfills, writes "
            "artifacts, optimizes, or unlocks gates."
        )
    )
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--format", choices=("table", "json"), default="table")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        summary = build_result_artifact_summary(args.manifest)
        write_summary(summary, args.format, sys.stdout)
        return 0 if summary["status"] == STATUS_CONTRACT_ONLY else 1
    except ArtifactInputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
