"""Prepare the exact recovery set for an interrupted policy probe batch.

This manifest-only step combines immutable raw probe outputs, keeps every
candidate that has no completed result, and selects only from the original
500-candidate batch.  Existing outputs are never rewritten.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SELECTED = ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "batch_500" / "policy_candidates.v8.batch500.jsonl"
DEFAULT_OUTPUTS = (
    ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "batch_500" / "official_policy_gpt56_luna.v8.batch500.jsonl",
    ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "batch_500" / "official_policy_gpt56_luna.v8.part2of4.jsonl",
    ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "batch_500" / "official_policy_gpt56_luna.v8.part3of4.jsonl",
    ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "batch_500" / "official_policy_gpt56_luna.v8.part4of4.jsonl",
)
DEFAULT_OUTPUT = ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "batch_500" / "policy_candidates.v8.recovery.jsonl"
DEFAULT_STATS = ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "batch_500" / "policy_candidates.v8.recovery.stats.json"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number} must contain an object")
        records.append(value)
    return records


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _file_sha256(path: Path) -> str:
    return _sha256(path.read_bytes())


def _write_if_unchanged(path: Path, content: bytes) -> None:
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError(f"refusing to overwrite a different artifact: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def _jsonl_content(records: Iterable[Mapping[str, Any]]) -> bytes:
    return b"".join(
        (json.dumps(dict(record), ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        for record in records
    )


def prepare_recovery(
    *,
    selected_manifest: Path,
    output_manifests: Iterable[Path],
    output: Path,
    stats_output: Path,
) -> dict[str, Any]:
    selected = _read_jsonl(selected_manifest)
    selected_by_id: dict[str, dict[str, Any]] = {}
    for record in selected:
        candidate_id = str(record.get("candidate_id") or "").strip()
        if not candidate_id:
            raise ValueError("selected manifest contains a missing candidate_id")
        if candidate_id in selected_by_id:
            raise ValueError(f"duplicate candidate_id in selected manifest: {candidate_id}")
        selected_by_id[candidate_id] = record

    records_by_id: dict[str, list[tuple[Path, dict[str, Any]]]] = {}
    file_stats: list[dict[str, Any]] = []
    for manifest in output_manifests:
        rows = _read_jsonl(manifest) if manifest.exists() else []
        statuses: dict[str, int] = {}
        for record in rows:
            candidate_id = str(record.get("candidate_id") or "").strip()
            if not candidate_id:
                raise ValueError(f"probe output contains a missing candidate_id: {manifest}")
            records_by_id.setdefault(candidate_id, []).append((manifest, record))
            status = str(record.get("status") or "")
            statuses[status] = statuses.get(status, 0) + 1
        file_stats.append({
            "path": str(manifest),
            "sha256": _file_sha256(manifest) if manifest.exists() else None,
            "record_count": len(rows),
            "status_counts": statuses,
        })

    completed_ids = {
        candidate_id
        for candidate_id, records in records_by_id.items()
        if any(record.get("status") == "completed" for _, record in records)
    }
    attempted_ids = set(records_by_id)
    missing_ids = set(selected_by_id) - attempted_ids
    failed_only_ids = {
        candidate_id
        for candidate_id in attempted_ids & set(selected_by_id)
        if candidate_id not in completed_ids
    }
    recovery_ids = missing_ids | failed_only_ids
    recovery = [
        dict(selected_by_id[candidate_id])
        for candidate_id in sorted(
            recovery_ids,
            key=lambda value: (
                str(selected_by_id[value].get("published_at") or ""),
                str(selected_by_id[value].get("source_id") or ""),
                str(selected_by_id[value].get("document_url") or ""),
                value,
            ),
        )
    ]
    content = _jsonl_content(recovery)
    _write_if_unchanged(output, content)
    stats = {
        "schema_version": 1,
        "recovery_version": "policy-probe-recovery-v1",
        "selected_manifest": str(selected_manifest),
        "selected_manifest_sha256": _file_sha256(selected_manifest),
        "selected_count": len(selected),
        "output_manifests": file_stats,
        "attempted_unique_candidate_count": len(attempted_ids & set(selected_by_id)),
        "completed_unique_candidate_count": len(completed_ids & set(selected_by_id)),
        "missing_candidate_count": len(missing_ids),
        "failed_only_candidate_count": len(failed_only_ids),
        "recovery_count": len(recovery),
        "recovery_candidate_ids_sha256": _sha256(
            ("\n".join(str(record["candidate_id"]) for record in recovery) + "\n").encode("utf-8")
        ) if recovery else None,
        "output_sha256": _sha256(content),
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
    }
    _write_if_unchanged(stats_output, (json.dumps(stats, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selected-manifest", type=Path, default=DEFAULT_SELECTED)
    parser.add_argument("--output-manifest", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--stats-output", type=Path, default=DEFAULT_STATS)
    parser.add_argument("--probe-output", type=Path, action="append", default=list(DEFAULT_OUTPUTS))
    args = parser.parse_args()
    stats = prepare_recovery(
        selected_manifest=args.selected_manifest,
        output_manifests=args.probe_output,
        output=args.output_manifest,
        stats_output=args.stats_output,
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
