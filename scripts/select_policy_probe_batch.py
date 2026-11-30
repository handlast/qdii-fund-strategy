"""Freeze an immutable batch of not-yet-probed policy candidates.

The five-year probe entry point samples the full candidate universe.  This
small manifest tool is used when a request is for an exact number of new
records: it removes every candidate already present in the prior probe
manifest, orders the remainder deterministically, and writes a new input
manifest without changing either source manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any, Mapping


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CANDIDATES = (
    ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "frozen" / "policy_5y_candidates.v1.jsonl"
)
DEFAULT_DONE = ROOT / "data" / "raw" / "policy" / "official" / "research_probe" / "official_policy_gpt56_luna.v8.jsonl"
DEFAULT_OUTPUT = ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "batch_500" / "policy_candidates.v8.batch500.jsonl"
DEFAULT_STATS = ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "batch_500" / "policy_candidates.v8.batch500.stats.json"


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


def _date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _canonical_jsonl(records: list[Mapping[str, Any]]) -> bytes:
    return b"".join(
        (json.dumps(dict(record), ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        for record in records
    )


def _write_immutable(path: Path, content: bytes) -> None:
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError(f"refusing to overwrite an existing different artifact: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def select_batch(
    *,
    candidate_manifest: Path,
    done_manifest: Path,
    output: Path,
    stats_output: Path,
    limit: int,
    offset: int,
    start: date,
    end: date,
) -> dict[str, Any]:
    if limit <= 0:
        raise ValueError("limit must be positive")
    if offset < 0:
        raise ValueError("offset must be non-negative")
    if end < start:
        raise ValueError("end must not be before start")

    candidates = _read_jsonl(candidate_manifest)
    done_records = _read_jsonl(done_manifest) if done_manifest.exists() else []

    candidate_ids: set[str] = set()
    for record in candidates:
        candidate_id = str(record.get("candidate_id") or "").strip()
        if not candidate_id:
            raise ValueError("candidate manifest contains a missing candidate_id")
        if candidate_id in candidate_ids:
            raise ValueError(f"duplicate candidate_id in candidate manifest: {candidate_id}")
        candidate_ids.add(candidate_id)

    done_ids: set[str] = set()
    for record in done_records:
        candidate_id = str(record.get("candidate_id") or "").strip()
        if not candidate_id:
            raise ValueError("prior probe manifest contains a missing candidate_id")
        if candidate_id in done_ids:
            raise ValueError(f"duplicate candidate_id in prior probe manifest: {candidate_id}")
        done_ids.add(candidate_id)

    eligible: list[dict[str, Any]] = []
    for record in candidates:
        published = _date(record.get("published_at"))
        if published is None or not start <= published <= end:
            continue
        if record["candidate_id"] in done_ids:
            continue
        eligible.append(dict(record))
    eligible.sort(
        key=lambda record: (
            str(record.get("published_at") or ""),
            str(record.get("source_id") or ""),
            str(record.get("document_url") or ""),
            str(record["candidate_id"]),
        )
    )
    if len(eligible) < limit:
        raise ValueError(f"need {limit} unprocessed candidates, found {len(eligible)}")
    selected = eligible[offset:offset + limit]
    if len(selected) < limit:
        raise ValueError(
            f"need {limit} candidates at offset {offset}, found {len(selected)}"
        )
    if done_ids.intersection(str(record["candidate_id"]) for record in selected):
        raise AssertionError("selected batch overlaps prior probe records")

    content = _canonical_jsonl(selected)
    _write_immutable(output, content)
    selected_ids = "\n".join(str(record["candidate_id"]) for record in selected).encode("utf-8") + b"\n"
    stats = {
        "schema_version": 1,
        "selection_version": "policy-probe-batch-v1",
        "batch_id": output.stem,
        "candidate_manifest": str(candidate_manifest),
        "candidate_manifest_sha256": _sha256_file(candidate_manifest),
        "prior_probe_manifest": str(done_manifest),
        "prior_probe_manifest_sha256": _sha256_file(done_manifest) if done_manifest.exists() else None,
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "candidate_count": len(candidates),
        "prior_probe_record_count": len(done_records),
        "prior_probe_unique_candidate_count": len(done_ids),
        "remaining_candidate_count": len(eligible),
        "selection_offset": offset,
        "selected_count": len(selected),
        "selected_candidate_ids_sha256": _sha256_bytes(selected_ids),
        "selected_first_candidate_id": selected[0]["candidate_id"],
        "selected_last_candidate_id": selected[-1]["candidate_id"],
        "selected_first_published_at": str(selected[0].get("published_at")),
        "selected_last_published_at": str(selected[-1].get("published_at")),
        "output_sha256": _sha256_bytes(content),
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
    }
    stats_content = (json.dumps(stats, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    _write_immutable(stats_output, stats_content)
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-manifest", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--done-manifest", type=Path, default=DEFAULT_DONE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--stats-output", type=Path, default=DEFAULT_STATS)
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2021, 8, 27))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 8, 27))
    args = parser.parse_args()
    stats = select_batch(
        candidate_manifest=args.candidate_manifest,
        done_manifest=args.done_manifest,
        output=args.output,
        stats_output=args.stats_output,
        limit=args.limit,
        offset=args.offset,
        start=args.start,
        end=args.end,
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
