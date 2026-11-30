"""Build a deterministic, unique research view from append-only probe outputs.

The probe workers may overlap, and repeated LLM calls can produce different
records for the same candidate.  This script leaves those raw records intact
and writes one selected completed record per frozen candidate, plus a separate
conflict audit.  It never promotes records to an official or production lane.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ROOT = ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "batch_500"
DEFAULT_SELECTED = DEFAULT_ROOT / "policy_candidates.v8.batch500.jsonl"
DEFAULT_OUTPUTS = (
    DEFAULT_ROOT / "official_policy_gpt56_luna.v8.batch500.jsonl",
    DEFAULT_ROOT / "official_policy_gpt56_luna.v8.part2of4.jsonl",
    DEFAULT_ROOT / "official_policy_gpt56_luna.v8.part3of4.jsonl",
    DEFAULT_ROOT / "official_policy_gpt56_luna.v8.part4of4.jsonl",
    DEFAULT_ROOT / "official_policy_gpt56_luna.v8.recovery.part1.jsonl",
    DEFAULT_ROOT / "official_policy_gpt56_luna.v8.recovery.part2.jsonl",
)
DEFAULT_OUTPUT = DEFAULT_ROOT / "official_policy_gpt56_luna.v8.batch500.unique.jsonl"
DEFAULT_STATS = DEFAULT_ROOT / "official_policy_gpt56_luna.v8.batch500.unique.stats.json"
DEFAULT_CONFLICTS = DEFAULT_ROOT / "official_policy_gpt56_luna.v8.batch500.unique.conflicts.jsonl"

SELECTION_POLICY = (
    "completed status, validation_ok=true, evidence_mismatch_count=0, "
    "json_parse_ok=true, empty validation_errors, then declared input order"
)


class MergeError(ValueError):
    """Raised when the frozen batch cannot be merged safely."""


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise MergeError(f"JSONL does not exist: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise MergeError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise MergeError(f"JSONL record at {path}:{line_number} must be an object")
        rows.append(value)
    return rows


def _canonical(value: Mapping[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _file_sha256(path: Path) -> str:
    return _sha256(path.read_bytes())


def _write_if_unchanged(path: Path, content: bytes) -> None:
    if path.exists():
        if path.read_bytes() != content:
            raise MergeError(f"refusing to overwrite a different artifact: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def _jsonl_content(records: Iterable[Mapping[str, Any]]) -> bytes:
    return b"".join(
        (json.dumps(dict(record), ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        for record in records
    )


def _int_field(record: Mapping[str, Any], field: str, default: int = 0) -> int:
    value = record.get(field, default)
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise MergeError(f"{field} must be an integer for {record.get('candidate_id')}") from exc


def _quality_key(source_index: int, row_index: int, record: Mapping[str, Any]) -> tuple[int, ...]:
    """Return a max-sort key implementing the documented fail-closed choice."""

    return (
        int(record.get("status") == "completed"),
        int(record.get("validation_ok") is True),
        int(_int_field(record, "evidence_mismatch_count") == 0),
        int(record.get("json_parse_ok") is True),
        int(not bool(record.get("validation_errors"))),
        -source_index,
        -row_index,
    )


def _claim_status_counts(records: Iterable[Mapping[str, Any]]) -> Counter[str]:
    return Counter(
        str(claim.get("status") or "missing")
        for record in records
        for claim in record.get("claims", [])
        if isinstance(claim, Mapping)
    )


def merge_probe_outputs(
    *,
    selected_manifest: Path,
    output_manifests: Iterable[Path],
    output: Path,
    stats_output: Path,
    conflicts_output: Path,
) -> dict[str, Any]:
    """Write one completed record per frozen candidate and an audit summary."""

    selected = _read_jsonl(selected_manifest)
    selected_by_id: dict[str, dict[str, Any]] = {}
    selected_ids: list[str] = []
    for record in selected:
        candidate_id = str(record.get("candidate_id") or "").strip()
        if not candidate_id:
            raise MergeError("selected manifest contains a missing candidate_id")
        if candidate_id in selected_by_id:
            raise MergeError(f"selected manifest contains duplicate candidate_id: {candidate_id}")
        selected_by_id[candidate_id] = record
        selected_ids.append(candidate_id)

    rows_by_id: dict[str, list[tuple[int, int, Path, dict[str, Any]]]] = {}
    file_stats: list[dict[str, Any]] = []
    total_records = 0
    for source_index, manifest in enumerate(output_manifests):
        rows = _read_jsonl(manifest)
        status_counts = Counter(str(row.get("status") or "") for row in rows)
        file_stats.append(
            {
                "path": str(manifest),
                "sha256": _file_sha256(manifest),
                "record_count": len(rows),
                "status_counts": dict(sorted(status_counts.items())),
            }
        )
        total_records += len(rows)
        for row_index, record in enumerate(rows):
            candidate_id = str(record.get("candidate_id") or "").strip()
            if not candidate_id:
                raise MergeError(f"probe output contains a missing candidate_id: {manifest}:{row_index + 1}")
            rows_by_id.setdefault(candidate_id, []).append(
                (source_index, row_index, manifest, record)
            )

    unknown_ids = sorted(set(rows_by_id) - set(selected_by_id))
    if unknown_ids:
        raise MergeError(f"probe output contains {len(unknown_ids)} candidate_id values outside the frozen batch")

    missing_ids = [candidate_id for candidate_id in selected_ids if candidate_id not in rows_by_id]
    incomplete_ids = [
        candidate_id
        for candidate_id in selected_ids
        if not any(record.get("status") == "completed" for *_, record in rows_by_id.get(candidate_id, []))
    ]
    if missing_ids or incomplete_ids:
        raise MergeError(
            f"cannot build complete unique view: missing={len(missing_ids)}, "
            f"without_completed={len(incomplete_ids)}"
        )

    chosen: list[dict[str, Any]] = []
    conflict_rows: list[dict[str, Any]] = []
    selected_source_counts: Counter[str] = Counter()
    for candidate_id in selected_ids:
        candidates = rows_by_id[candidate_id]
        completed = [item for item in candidates if item[3].get("status") == "completed"]
        selected_item = max(completed, key=lambda item: _quality_key(item[0], item[1], item[3]))
        source_index, row_index, source_path, selected_record = selected_item
        if (
            selected_record.get("research_only") is not True
            or selected_record.get("official_evidence") is not False
            or selected_record.get("production_allowed") is not False
        ):
            raise MergeError(f"selected record is outside the research-only lane: {candidate_id}")
        expected_snapshot = str(
            selected_by_id[candidate_id].get("document_snapshot_id") or candidate_id
        )
        if str(selected_record.get("snapshot_id") or "") != expected_snapshot:
            raise MergeError(f"snapshot mismatch for candidate: {candidate_id}")
        expected_url = str(selected_by_id[candidate_id].get("document_url") or "")
        if str(selected_record.get("document_url") or "") != expected_url:
            raise MergeError(f"document_url mismatch for candidate: {candidate_id}")

        chosen.append(dict(selected_record))
        selected_source_counts[str(source_path)] += 1

        hashes = {
            _sha256(_canonical(record).encode("utf-8"))
            for _, _, _, record in candidates
        }
        if len(candidates) > 1:
            conflict_rows.append(
                {
                    "schema_version": 1,
                    "candidate_id": candidate_id,
                    "record_count": len(candidates),
                    "conflicting_record_count": len(hashes),
                    "sources": [
                        {
                            "path": str(path),
                            "line": row_index + 1,
                            "status": record.get("status"),
                            "validation_ok": record.get("validation_ok"),
                            "evidence_mismatch_count": record.get("evidence_mismatch_count"),
                            "record_id": record.get("record_id"),
                        }
                        for _, row_index, path, record in candidates
                    ],
                    "selected_source": str(source_path),
                    "selected_line": row_index + 1,
                    "selected_record_id": selected_record.get("record_id"),
                    "selection_key": list(_quality_key(source_index, row_index, selected_record)),
                    "research_only": True,
                    "official_evidence": False,
                    "production_allowed": False,
                }
            )

    output_content = _jsonl_content(chosen)
    conflict_content = _jsonl_content(conflict_rows)
    _write_if_unchanged(output, output_content)
    _write_if_unchanged(conflicts_output, conflict_content)

    selected_validation = Counter(str(record.get("validation_ok")) for record in chosen)
    selected_status = Counter(str(record.get("status") or "") for record in chosen)
    selected_mismatches = sum(_int_field(record, "evidence_mismatch_count") for record in chosen)
    selected_claim_count = sum(_int_field(record, "claim_count") for record in chosen)
    selected_claim_statuses = _claim_status_counts(chosen)
    stats = {
        "schema_version": 1,
        "merge_version": "policy-probe-unique-view-v1",
        "selected_manifest": str(selected_manifest),
        "selected_manifest_sha256": _file_sha256(selected_manifest),
        "selected_count": len(selected),
        "input_manifests": file_stats,
        "input_record_count": total_records,
        "input_unique_candidate_count": len(rows_by_id),
        "input_duplicate_candidate_count": sum(len(rows) > 1 for rows in rows_by_id.values()),
        "input_duplicate_record_count": total_records - len(rows_by_id),
        "completed_unique_candidate_count": sum(
            any(record.get("status") == "completed" for *_, record in rows)
            for rows in rows_by_id.values()
        ),
        "selected_status_counts": dict(sorted(selected_status.items())),
        "selected_validation_ok_counts": dict(sorted(selected_validation.items())),
        "selected_evidence_mismatch_count": selected_mismatches,
        "selected_claim_count": selected_claim_count,
        "selected_claim_status_counts": dict(sorted(selected_claim_statuses.items())),
        "conflict_candidate_count": len(conflict_rows),
        "conflict_output": str(conflicts_output),
        "conflict_output_sha256": _sha256(conflict_content),
        "output": str(output),
        "output_sha256": _sha256(output_content),
        "selected_source_counts": dict(sorted(selected_source_counts.items())),
        "selection_policy": SELECTION_POLICY,
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_status": "pause_expansion",
    }
    _write_if_unchanged(
        stats_output,
        (json.dumps(stats, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selected-manifest", type=Path, default=DEFAULT_SELECTED)
    parser.add_argument("--probe-output", type=Path, action="append", default=list(DEFAULT_OUTPUTS))
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--stats-output", type=Path, default=DEFAULT_STATS)
    parser.add_argument("--conflicts-output", type=Path, default=DEFAULT_CONFLICTS)
    args = parser.parse_args()
    stats = merge_probe_outputs(
        selected_manifest=args.selected_manifest,
        output_manifests=args.probe_output,
        output=args.output,
        stats_output=args.stats_output,
        conflicts_output=args.conflicts_output,
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
