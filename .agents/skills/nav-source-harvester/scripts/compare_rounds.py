#!/usr/bin/env python3
"""Compare two bounded NAV harvest rounds and emit a transport-only action plan.

This is an offline companion to ``batch_fetch.py``. It reads only
``run_manifest.json`` and ``fetch_records.json`` from one or two completed
rounds. It deliberately ignores retrieval timestamps and retry counts, and
it never reads or promotes response bodies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping


SUCCESS_OUTCOMES = frozenset({"FETCHED_HOST_VERIFIED", "FETCHED_HOST_UNVERIFIED"})
TRANSIENT_HTTP_STATUSES = frozenset({429, 500, 502, 503, 504})
SCHEMA = "nav-source-harvester/1"


@dataclass(frozen=True)
class RunInput:
    root: Path
    manifest: dict[str, Any]
    records: dict[str, dict[str, Any]]


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read JSON {path}: {exc}") from exc


def _resolve_run_root(value: str | Path) -> Path:
    path = Path(value).resolve()
    if path.is_dir():
        root = path
    elif path.is_file() and path.name.lower() in {
        "run_manifest.json",
        "fetch_records.json",
    }:
        root = path.parent
    else:
        raise ValueError(
            "run input must be a directory or run_manifest.json/fetch_records.json: "
            f"{path}"
        )
    for required in ("run_manifest.json", "fetch_records.json"):
        if not (root / required).is_file():
            raise ValueError(f"run root is missing {required}: {root}")
    return root


def _validate_manifest(manifest: Any, root: Path) -> dict[str, Any]:
    if not isinstance(manifest, dict):
        raise ValueError(f"run manifest must be an object: {root}")
    if manifest.get("schema") != SCHEMA:
        raise ValueError(f"unsupported run manifest schema: {manifest.get('schema')!r}")
    for key in ("run_id", "input_manifest_sha256", "stable_evidence_sha256"):
        if not str(manifest.get(key) or "").strip():
            raise ValueError(f"run manifest missing {key}: {root}")
    if manifest.get("research_only") is not True:
        raise ValueError(f"run manifest must be research_only=true: {root}")
    if manifest.get("gate_unlock") is not False:
        raise ValueError(f"run manifest must keep gate_unlock=false: {root}")
    for control in ("optimization_allowed", "shadow_allowed"):
        if control in manifest and manifest.get(control) is not False:
            raise ValueError(f"run manifest must keep {control}=false: {root}")
    if manifest.get("production_allowed") is not False:
        raise ValueError(f"run manifest must keep production_allowed=false: {root}")
    if manifest.get("repo_writes") != []:
        raise ValueError(f"run manifest must declare repo_writes=[]: {root}")
    if "scorecard" not in manifest:
        # Early bounded rounds predate the transport scorecard. Keep them
        # comparable at target level, but never invent their counters.
        manifest = dict(manifest)
        manifest["scorecard"] = {}
        manifest["scorecard_status"] = "LEGACY_SCORECARD_NOT_DECLARED"
    elif not isinstance(manifest.get("scorecard"), dict):
        raise ValueError(f"run manifest scorecard must be an object: {root}")
    else:
        manifest = dict(manifest)
        manifest["scorecard_status"] = "DECLARED"
    return manifest


def _load_records(value: Any, root: Path) -> dict[str, dict[str, Any]]:
    if not isinstance(value, list):
        raise ValueError(f"fetch_records.json must contain a list: {root}")
    records: dict[str, dict[str, Any]] = {}
    for record in value:
        if not isinstance(record, dict):
            raise ValueError(f"fetch record must be an object: {root}")
        target_id = str(record.get("target_id") or "").strip()
        if not target_id:
            raise ValueError(f"fetch record missing target_id: {root}")
        if target_id in records:
            raise ValueError(f"duplicate target_id in fetch_records.json: {target_id}")
        records[target_id] = record
    return records


def load_run(value: str | Path) -> RunInput:
    """Load and fail closed on one bounded fetcher run."""

    root = _resolve_run_root(value)
    manifest = _validate_manifest(_read_json(root / "run_manifest.json"), root)
    records = _load_records(_read_json(root / "fetch_records.json"), root)
    declared_count = manifest.get("target_count")
    if declared_count is not None:
        try:
            normalized_count = int(declared_count)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"run manifest target_count is not an integer: {root}") from exc
        if normalized_count != len(records):
            raise ValueError(
                f"target_count does not match fetch records in {root}: "
                f"{declared_count} != {len(records)}"
            )
    return RunInput(root=root, manifest=manifest, records=records)


def _is_success(record: Mapping[str, Any] | None) -> bool:
    return bool(record and record.get("outcome") in SUCCESS_OUTCOMES)


def _http_status(record: Mapping[str, Any]) -> int | None:
    value = record.get("http_status")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def failure_class(record: Mapping[str, Any] | None) -> str:
    """Classify transport state without asserting page or field semantics."""

    if record is None:
        return "MISSING_RECORD"
    outcome = str(record.get("outcome") or "UNKNOWN")
    if outcome in SUCCESS_OUTCOMES:
        return "SUCCESS_BODY_RETAINED"
    if outcome == "NOT_FETCHED_DRY_RUN":
        return "DRY_RUN_NOT_FETCHED"
    if outcome == "BODY_ROUTE_REJECTED":
        return "BODY_ROUTE_REJECTED"
    if outcome == "NETWORK_ERROR":
        return "NETWORK_ERROR"
    if outcome == "FINAL_HOST_NOT_ALLOWED":
        return "FINAL_HOST_NOT_ALLOWED"
    if outcome == "RESPONSE_TOO_LARGE":
        return "RESPONSE_TOO_LARGE"
    status = _http_status(record)
    if outcome in {"HTTP_ERROR", "HTTP_ERROR_NO_BODY"}:
        if status in {401, 403}:
            return "HTTP_ACCESS_BLOCK"
        if status == 404:
            return "HTTP_NOT_FOUND"
        if status in TRANSIENT_HTTP_STATUSES:
            return "HTTP_TRANSIENT"
        return "HTTP_ERROR"
    return outcome


def _stable_attempts(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    keys = (
        "candidate_index",
        "requested_url",
        "final_url",
        "final_host",
        "http_status",
        "host_check",
        "outcome",
        "body_route_reason",
    )
    return [
        {key: attempt.get(key) for key in keys}
        for attempt in (record.get("candidate_attempts") or [])
        if isinstance(attempt, dict)
    ]


def _route_signature(record: Mapping[str, Any] | None) -> tuple[Any, ...]:
    if record is None:
        return ()
    return (
        record.get("selected_candidate_index"),
        record.get("selected_url"),
        record.get("final_url"),
        record.get("final_host"),
        record.get("http_status"),
        record.get("host_check"),
    )


def _transition(baseline: Mapping[str, Any] | None, current: Mapping[str, Any] | None) -> str:
    if baseline is None:
        return "NEW_TARGET"
    if current is None:
        return "REMOVED_TARGET"
    baseline_success = _is_success(baseline)
    current_success = _is_success(current)
    if not baseline_success and current_success:
        return "IMPROVED"
    if baseline_success and not current_success:
        return "REGRESSED"
    if baseline_success and current_success:
        if baseline.get("body_sha256") != current.get("body_sha256"):
            return "SUCCESS_BODY_CHANGED"
        if _route_signature(baseline) != _route_signature(current):
            return "SUCCESS_ROUTE_CHANGED"
        return "UNCHANGED_SUCCESS"
    if failure_class(baseline) != failure_class(current):
        return "FAILURE_CLASS_CHANGED"
    if _route_signature(baseline) != _route_signature(current):
        return "FAILURE_ROUTE_CHANGED"
    return "UNCHANGED_FAILURE"


ACTION_TEMPLATES: dict[str, dict[str, str]] = {
    "BODY_ROUTE_REJECTED": {
        "action_code": "BROWSER_OR_DECLARED_API_REVIEW",
        "reason": "The body matched a generic error/WAF shell; no field or identity claim is allowed.",
        "next_step": "After browser recovery, inspect the visible official route or use an already-known same-origin API; otherwise keep the candidate trail frozen.",
        "do_not": "Do not add arbitrary paths, submit a challenge, call an unobserved POST, or retain the rejected body.",
    },
    "NETWORK_ERROR": {
        "action_code": "RETRY_KNOWN_ROUTE_AFTER_TRANSPORT_RECOVERY",
        "reason": "The known route did not produce a transport response.",
        "next_step": "Retry the same declared URL only after the browser/transport state changes, with the existing bounded retry budget.",
        "do_not": "Do not interpret status 000 as a page absence and do not silently replace the official route with an aggregator.",
    },
    "HTTP_ACCESS_BLOCK": {
        "action_code": "OFFICIAL_ACCESS_REVIEW",
        "reason": "The known official route returned an access-block status.",
        "next_step": "Review the route through the available browser or a documented public variant; preserve the access blocker if no public path is shown.",
        "do_not": "Do not log in, send credentials, bypass the block, or treat a secondary page as official evidence.",
    },
    "HTTP_NOT_FOUND": {
        "action_code": "VERIFY_EXPLICIT_OFFICIAL_ROUTE_VARIANT",
        "reason": "The declared candidate returned 404 and did not establish fund identity or fields.",
        "next_step": "Check only a finite, documented route variant on the declared host, or stop and record the gap.",
        "do_not": "Do not crawl the host, infer that the fund is absent, or broaden the allowlist without a ledger entry.",
    },
    "HTTP_TRANSIENT": {
        "action_code": "BOUNDED_RETRY_OR_DEFER",
        "reason": "The route returned a retryable HTTP status.",
        "next_step": "Use the configured bounded retry/backoff budget once, then defer to a later round if it remains transient.",
        "do_not": "Do not increase retries without recording the change or treat a retry as a stronger source.",
    },
    "FINAL_HOST_NOT_ALLOWED": {
        "action_code": "FIX_HOST_ALLOWLIST",
        "reason": "The redirect ended on a host outside the declared allowlist.",
        "next_step": "Verify legal-operator continuity and explicitly update the manifest only if the host is in scope.",
        "do_not": "Do not retain or merge the redirected body before host identity is established.",
    },
    "RESPONSE_TOO_LARGE": {
        "action_code": "MANUAL_SIZE_BOUNDARY_REVIEW",
        "reason": "The response exceeded the transport helper body bound.",
        "next_step": "Use a documented smaller public representation or manual review; keep the current route bounded.",
        "do_not": "Do not raise the body limit merely to increase non-empty response counts.",
    },
    "DRY_RUN_NOT_FETCHED": {
        "action_code": "RUN_BOUNDED_FETCH",
        "reason": "This record was intentionally not sent to the network.",
        "next_step": "Run the explicit manifest when an actual transport round is authorized.",
        "do_not": "Do not compare a dry-run count as if it were evidence coverage.",
    },
    "SUCCESS_BODY_RETAINED": {
        "action_code": "PARSE_IDENTITY_AND_FIELD_SEMANTICS",
        "reason": "Transport succeeded, but transport success is not source or field proof.",
        "next_step": "Run the declared parser/review for identity, unit/accumulated/adjusted semantics, and as-of coverage.",
        "do_not": "Do not promote a body, row count, or HTTP 200 into adjusted-NAV or official admission.",
    },
}


def _action_for(record: Mapping[str, Any]) -> dict[str, str]:
    category = failure_class(record)
    template = ACTION_TEMPLATES.get(
        category,
        {
            "action_code": "MANUAL_TRANSPORT_REVIEW",
            "reason": "The transport outcome is not covered by the bounded action table.",
            "next_step": "Record the exact outcome and review the known route without widening scope.",
            "do_not": "Do not infer field semantics or source approval from the outcome.",
        },
    )
    return {"failure_class": category, **template}


def _counter_delta(baseline: Mapping[str, Any], current: Mapping[str, Any]) -> dict[str, int | float]:
    keys = set(baseline) | set(current)
    result: dict[str, int | float] = {}
    for key in sorted(keys, key=str):
        old = baseline.get(key, 0)
        new = current.get(key, 0)
        if isinstance(old, bool) or isinstance(new, bool):
            continue
        if isinstance(old, (int, float)) and isinstance(new, (int, float)):
            result[str(key)] = new - old
    return result


def _scorecard_delta(baseline: Mapping[str, Any], current: Mapping[str, Any]) -> dict[str, Any]:
    scalar = _counter_delta(baseline, current)
    nested: dict[str, dict[str, int | float]] = {}
    for key in (
        "candidate_attempts_by_outcome",
        "candidate_attempts_by_http_status",
        "final_outcome_counts",
        "http_status_counts",
        "interface_response_hash_status_counts",
        "interface_observation_nav_field_counts",
    ):
        old = baseline.get(key)
        new = current.get(key)
        if isinstance(old, dict) and isinstance(new, dict):
            nested[key] = _counter_delta(old, new)
    return {"scalar": scalar, "counters": nested}


def _identity(run: RunInput) -> dict[str, Any]:
    manifest = run.manifest
    return {
        "run_id": manifest["run_id"],
        "input_manifest_sha256": manifest["input_manifest_sha256"],
        "stable_evidence_sha256": manifest["stable_evidence_sha256"],
        "target_count": manifest.get("target_count", len(run.records)),
        "status": manifest.get("status", "UNKNOWN"),
        "scorecard_status": manifest.get("scorecard_status", "DECLARED"),
    }


def _build_action_plan(records: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for target_id in sorted(records):
        action = _action_for(records[target_id])
        code = action["action_code"]
        group = grouped.setdefault(
            code,
            {
                "action_code": code,
                "failure_classes": set(),
                "target_ids": [],
                "reason": action["reason"],
                "next_step": action["next_step"],
                "do_not": action["do_not"],
            },
        )
        group["failure_classes"].add(action["failure_class"])
        group["target_ids"].append(target_id)
    result = []
    for code in sorted(grouped):
        group = grouped[code]
        result.append(
            {
                "action_code": group["action_code"],
                "failure_classes": sorted(group["failure_classes"]),
                "target_ids": group["target_ids"],
                "target_count": len(group["target_ids"]),
                "reason": group["reason"],
                "next_step": group["next_step"],
                "do_not": group["do_not"],
            }
        )
    return result


def compare_runs(baseline: RunInput | None, current: RunInput) -> dict[str, Any]:
    """Return a deterministic transport comparison and bounded action plan."""

    baseline_records = baseline.records if baseline is not None else {}
    all_ids = sorted(set(baseline_records) | set(current.records))
    transitions: list[dict[str, Any]] = []
    for target_id in all_ids:
        old = baseline_records.get(target_id)
        new = current.records.get(target_id)
        transitions.append(
            {
                "target_id": target_id,
                "classification": _transition(old, new),
                "baseline_outcome": old.get("outcome") if old else None,
                "current_outcome": new.get("outcome") if new else None,
                "baseline_failure_class": failure_class(old),
                "current_failure_class": failure_class(new),
                "baseline_selected_url": old.get("selected_url") if old else None,
                "current_selected_url": new.get("selected_url") if new else None,
            }
        )

    transition_counts = Counter(item["classification"] for item in transitions)
    current_failure_counts = Counter(failure_class(record) for record in current.records.values())
    baseline_failure_counts = (
        Counter(failure_class(record) for record in baseline.records.values())
        if baseline
        else Counter()
    )
    if baseline is None:
        comparison_status = "BASELINE_NOT_PROVIDED"
    elif transition_counts.get("REGRESSED", 0):
        comparison_status = "REGRESSION_OBSERVED"
    elif transition_counts.get("IMPROVED", 0):
        comparison_status = "IMPROVEMENT_OBSERVED"
    else:
        comparison_status = "NO_TRANSPORT_IMPROVEMENT"

    result: dict[str, Any] = {
        "schema": "nav-source-harvester/round-comparison/1",
        "baseline": _identity(baseline) if baseline else None,
        "current": _identity(current),
        "comparison_status": comparison_status,
        "transition_counts": dict(sorted(transition_counts.items())),
        "baseline_failure_class_counts": dict(sorted(baseline_failure_counts.items())),
        "current_failure_class_counts": dict(sorted(current_failure_counts.items())),
        "scorecard_delta": (
            _scorecard_delta(baseline.manifest["scorecard"], current.manifest["scorecard"])
            if baseline
            else {"scalar": {}, "counters": {}}
        ),
        "transitions": transitions,
        "next_round_actions": _build_action_plan(current.records),
        "field_semantics_status": "NOT_PARSED_BY_COMPARATOR",
        "as_of_coverage_status": "NOT_PARSED_BY_COMPARATOR",
        "controls": {
            "research_only": True,
            "optimization_allowed": False,
            "shadow_allowed": False,
            "gate_unlock": False,
            "production_allowed": False,
            "source_approval": False,
        },
    }
    result["comparison_sha256"] = _sha256(_canonical_json(result))
    return result


def _validate_output_root(path: Path) -> Path:
    resolved = path.resolve()
    if os.name == "nt":
        allowed = Path(r"D:\tmp").resolve()
        try:
            resolved.relative_to(allowed)
        except ValueError as exc:
            raise ValueError(f"output root must be below {allowed}") from exc
    if resolved.exists():
        if any(resolved.iterdir()):
            raise ValueError(f"output root must be new and empty: {resolved}")
    else:
        resolved.mkdir(parents=True, exist_ok=False)
    return resolved


def write_comparison(result: Mapping[str, Any], output_root: Path) -> Path:
    output = _validate_output_root(output_root) / "round_comparison.json"
    output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "current_run", help="current fetcher run directory or manifest/records JSON"
    )
    parser.add_argument("--baseline-run", help="optional previous fetcher run directory")
    parser.add_argument("--output-root", required=True, help="new output directory below D:\\tmp")
    args = parser.parse_args()
    try:
        current = load_run(args.current_run)
        baseline = load_run(args.baseline_run) if args.baseline_run else None
        result = compare_runs(baseline, current)
        output_path = write_comparison(result, Path(args.output_root))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.exit(2, f"nav-source-harvester compare: {exc}\n")
    print(
        json.dumps(
            {
                "output_path": str(output_path),
                "comparison_sha256": result["comparison_sha256"],
                "comparison_status": result["comparison_status"],
                "target_count": result["current"]["target_count"],
                "research_only": True,
                "gate_unlock": False,
                "production_allowed": False,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
