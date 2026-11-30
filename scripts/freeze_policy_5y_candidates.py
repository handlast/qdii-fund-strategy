"""Freeze a deduplicated, research-only five-year official-policy input set.

This is a manifest operation only.  It combines existing candidate and
snapshot manifests, filters by an inclusive publication-date window, and
deduplicates detail URLs/snapshot IDs without changing raw bodies.  Conflicts
are reported as a hard error so a changed page or inconsistent manifest cannot
silently enter the next extraction round.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


VERSION = "policy-5y-candidates-v1"
DEFAULT_OUTPUT_DIR = _ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "frozen"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(path)
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number} must contain an object")
        records.append(value)
    return records


def _date(value: Any) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _canonical(value: Mapping[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _candidate_identity(value: Mapping[str, Any]) -> tuple[str, ...]:
    """Fields that identify a candidate independently of retrieval metadata."""

    return tuple(
        str(value.get(field) or "")
        for field in ("candidate_id", "document_snapshot_id", "document_url", "published_at")
    )


def _snapshot_identity(value: Mapping[str, Any]) -> tuple[str, ...]:
    """Stable snapshot fields; retrieval time may differ on an idempotent retry."""

    return tuple(
        str(value.get(field) or "")
        for field in (
            "snapshot_id",
            "source_id",
            "issuer",
            "requested_url",
            "final_url",
            "content_hash",
            "byte_count",
            "media_type",
            "http_status",
            "raw_path",
        )
    )


def freeze_candidates(
    manifest_paths: Iterable[Path],
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return sorted unique candidate records and any URL conflicts."""

    if end < start:
        raise ValueError("end must not be before start")
    by_url: dict[str, dict[str, Any]] = {}
    conflicts: list[dict[str, Any]] = []
    for manifest_path in manifest_paths:
        for record in _read_jsonl(manifest_path):
            published = _date(record.get("published_at"))
            url = str(record.get("document_url") or "").strip()
            candidate_id = str(record.get("candidate_id") or "").strip()
            if published is None or not start <= published <= end or not url or not candidate_id:
                continue
            prior = by_url.get(url)
            if prior is None:
                by_url[url] = dict(record)
                continue
            if _candidate_identity(prior) != _candidate_identity(record):
                conflicts.append(
                    {
                        "document_url": url,
                        "prior_candidate_id": prior.get("candidate_id"),
                        "new_candidate_id": record.get("candidate_id"),
                        "prior_snapshot_id": prior.get("document_snapshot_id"),
                        "new_snapshot_id": record.get("document_snapshot_id"),
                    }
                )
    rows = []
    for record in sorted(
        by_url.values(),
        key=lambda row: (
            str(row.get("published_at") or ""),
            str(row.get("source_id") or ""),
            str(row.get("document_url") or ""),
        ),
    ):
        frozen = dict(record)
        frozen["candidate_set_version"] = VERSION
        frozen["research_only"] = True
        frozen["official_evidence"] = False
        rows.append(frozen)
    return rows, conflicts


def freeze_snapshots(
    manifest_paths: Iterable[Path],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return sorted unique snapshot records and any ID conflicts."""

    by_id: dict[str, dict[str, Any]] = {}
    conflicts: list[dict[str, Any]] = []
    for manifest_path in manifest_paths:
        for record in _read_jsonl(manifest_path):
            snapshot_id = str(record.get("snapshot_id") or "").strip()
            if not snapshot_id:
                raise ValueError(f"snapshot without snapshot_id: {manifest_path}")
            prior = by_id.get(snapshot_id)
            if prior is None:
                by_id[snapshot_id] = dict(record)
            elif _snapshot_identity(prior) != _snapshot_identity(record):
                conflicts.append(
                    {
                        "snapshot_id": snapshot_id,
                        "prior_content_hash": prior.get("content_hash"),
                        "new_content_hash": record.get("content_hash"),
                    }
                )
    rows = sorted(by_id.values(), key=lambda row: str(row.get("snapshot_id") or ""))
    return rows, conflicts


def _write_jsonl(path: Path, records: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(dict(record), ensure_ascii=False, sort_keys=True))
            handle.write("\n")


def freeze(
    candidate_manifests: Iterable[Path],
    snapshot_manifests: Iterable[Path],
    *,
    start: date,
    end: date,
    output_dir: Path | str = DEFAULT_OUTPUT_DIR,
) -> dict[str, Any]:
    candidates, candidate_conflicts = freeze_candidates(candidate_manifests, start, end)
    snapshots, snapshot_conflicts = freeze_snapshots(snapshot_manifests)
    conflicts = candidate_conflicts + snapshot_conflicts
    if conflicts:
        raise ValueError(f"manifest conflicts detected: {len(conflicts)}")

    output_path = Path(output_dir)
    candidate_output = output_path / "policy_5y_candidates.v1.jsonl"
    snapshot_output = output_path / "policy_5y_snapshots.v1.jsonl"
    conflict_output = output_path / "policy_5y_conflicts.v1.jsonl"
    _write_jsonl(candidate_output, candidates)
    _write_jsonl(snapshot_output, snapshots)
    _write_jsonl(conflict_output, [])

    referenced = {str(row.get("document_snapshot_id") or row.get("candidate_id") or "") for row in candidates}
    missing_snapshots = sorted(referenced - {str(row.get("snapshot_id")) for row in snapshots})
    stats = {
        "schema_version": 1,
        "candidate_set_version": VERSION,
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "candidate_input_count": sum(1 for path in candidate_manifests for _ in _read_jsonl(path)),
        "candidate_count": len(candidates),
        "candidate_duplicate_count": 0,
        "snapshot_input_count": sum(1 for path in snapshot_manifests for _ in _read_jsonl(path)),
        "snapshot_count": len(snapshots),
        "candidate_conflict_count": len(candidate_conflicts),
        "snapshot_conflict_count": len(snapshot_conflicts),
        "missing_referenced_snapshots": missing_snapshots,
        "research_only": True,
        "official_evidence": False,
        "source_manifests": [str(path) for path in candidate_manifests],
        "snapshot_manifests": [str(path) for path in snapshot_manifests],
    }
    stats["candidate_duplicate_count"] = stats["candidate_input_count"] - len(candidates)
    stats_path = output_path / "policy_5y_candidates.v1.stats.json"
    stats_path.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if missing_snapshots:
        raise ValueError(f"candidate references missing snapshots: {len(missing_snapshots)}")
    return stats


def _date_arg(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must be YYYY-MM-DD") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-manifest", type=Path, action="append", required=True)
    parser.add_argument("--snapshot-manifest", type=Path, action="append", required=True)
    parser.add_argument("--start", type=_date_arg, required=True)
    parser.add_argument("--end", type=_date_arg, required=True)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args(argv)
    stats = freeze(
        args.candidate_manifest,
        args.snapshot_manifest,
        start=args.start,
        end=args.end,
        output_dir=args.output_dir,
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
