"""Prepare an unprocessed official-policy expansion manifest.

This command is preparation only: it reads existing candidate/snapshot/result
files, writes a difference manifest under ``tmp``, and performs no network or
LLM call.  A later extraction run must use the frozen manifest, the already
fixed v7 model/prompt contract, and a separately communicated authorization.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import date
from pathlib import Path
import sys
from typing import Any, Iterable, Mapping, Sequence


ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.official_policy_probe import select_red_head_candidates  # noqa: E402


POLICY_ROOT = ROOT / "data" / "raw" / "policy" / "official"
PROBE_ROOT = POLICY_ROOT / "research_probe"
BACKFILL_ROOT = ROOT / "tmp" / "policy_5y_backfill_20260827_r01"
DEFAULT_CANDIDATES = POLICY_ROOT / "official_policy_candidates.v1.jsonl"
DEFAULT_SNAPSHOTS = POLICY_ROOT / "official_snapshots.v1.jsonl"
DEFAULT_V7 = PROBE_ROOT / "official_policy_gpt56_luna.v7.jsonl"
DEFAULT_V8_UNIQUE = (
    BACKFILL_ROOT / "batch_500" / "official_policy_gpt56_luna.v8.batch500.unique.jsonl"
)
DEFAULT_OUTPUT_DIR = ROOT / "tmp" / "policy_factor_expansion_20260830_r01"
PROMPT_VERSION = "official-policy-policy-claim-v7"
MODEL = "gpt-5.6-luna"
PROVIDER = "openai"


class PolicyExpansionError(RuntimeError):
    """Raised when an expansion manifest cannot be frozen safely."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise PolicyExpansionError(f"missing JSONL input: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PolicyExpansionError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise PolicyExpansionError(f"JSONL row must be an object at {path}:{line_number}")
        rows.append(value)
    return rows


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.write_text(
        "".join(_canonical(dict(row)) + "\n" for row in rows),
        encoding="utf-8",
        newline="\n",
    )


def _safe_output_dir(path: Path) -> bool:
    try:
        path.resolve().relative_to((ROOT / "tmp").resolve())
    except ValueError:
        return False
    return path.name.startswith("policy_factor_expansion_")


def _candidate_id(row: Mapping[str, Any]) -> str:
    value = str(row.get("candidate_id") or "").strip()
    if not value:
        raise PolicyExpansionError("candidate row has no candidate_id")
    return value


def _date_text(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        return None


def _result_ids(rows: Sequence[Mapping[str, Any]]) -> set[str]:
    result: set[str] = set()
    for row in rows:
        value = _candidate_id(row)
        if value in result:
            raise PolicyExpansionError(f"duplicate existing result candidate_id: {value}")
        result.add(value)
    return result


def build_expansion(
    candidate_rows: Sequence[Mapping[str, Any]],
    snapshot_rows: Sequence[Mapping[str, Any]],
    v7_rows: Sequence[Mapping[str, Any]],
    v8_rows: Sequence[Mapping[str, Any]],
    *,
    raw_root: Path = POLICY_ROOT,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return the candidate/result difference and an auditable summary."""

    candidate_by_id: dict[str, Mapping[str, Any]] = {}
    for row in candidate_rows:
        candidate_id = _candidate_id(row)
        if candidate_id in candidate_by_id:
            raise PolicyExpansionError(f"duplicate candidate_id: {candidate_id}")
        candidate_by_id[candidate_id] = row
    snapshot_by_id: dict[str, Mapping[str, Any]] = {}
    for row in snapshot_rows:
        snapshot_id = str(row.get("snapshot_id") or "").strip()
        if not snapshot_id:
            continue
        if snapshot_id in snapshot_by_id:
            raise PolicyExpansionError(f"duplicate snapshot_id: {snapshot_id}")
        snapshot_by_id[snapshot_id] = row

    v7_ids = _result_ids(v7_rows)
    v8_ids = _result_ids(v8_rows)
    processed_ids = v7_ids | v8_ids
    remaining: list[dict[str, Any]] = []
    snapshot_status = Counter()
    dates: list[str] = []
    issuers: Counter[str] = Counter()
    for candidate_id in sorted(candidate_by_id):
        if candidate_id in processed_ids:
            continue
        candidate = candidate_by_id[candidate_id]
        snapshot_id = str(candidate.get("document_snapshot_id") or candidate_id).strip()
        snapshot = snapshot_by_id.get(snapshot_id)
        raw_path = None if snapshot is None else str(snapshot.get("raw_path") or "").strip()
        raw_exists = bool(raw_path) and (raw_root / raw_path).is_file()
        status = "available" if snapshot is not None and raw_exists else "missing_or_unverified"
        snapshot_status[status] += 1
        published_at = _date_text(candidate.get("published_at"))
        if published_at:
            dates.append(published_at)
        issuer = str(candidate.get("issuer") or "").strip()
        if issuer:
            issuers[issuer] += 1
        remaining.append(
            {
                "schema_version": 1,
                "candidate_id": candidate_id,
                "document_snapshot_id": snapshot_id,
                "source_id": candidate.get("source_id"),
                "issuer": candidate.get("issuer"),
                "title": candidate.get("title"),
                "published_at": candidate.get("published_at"),
                "document_url": candidate.get("document_url"),
                "index_url": candidate.get("index_url"),
                "snapshot_id": snapshot.get("snapshot_id") if snapshot else None,
                "snapshot_content_hash": snapshot.get("content_hash") if snapshot else None,
                "snapshot_raw_path": raw_path,
                "snapshot_retrieved_at": snapshot.get("retrieved_at") if snapshot else None,
                "snapshot_status": status,
                "research_only": True,
                "official_evidence": False,
                "production_allowed": False,
                "llm_extracted": False,
            }
        )
    summary = {
        "schema": "policy-factor-expansion-v1",
        "candidate_total": len(candidate_by_id),
        "processed_v7_count": len(v7_ids),
        "processed_v8_count": len(v8_ids),
        "processed_overlap_count": len(v7_ids & v8_ids),
        "unprocessed_count": len(remaining),
        "unprocessed_date_start": min(dates) if dates else None,
        "unprocessed_date_end": max(dates) if dates else None,
        "issuer_counts": dict(sorted(issuers.items())),
        "snapshot_status_counts": dict(sorted(snapshot_status.items())),
        "fixed_extraction_contract": {
            "provider": PROVIDER,
            "model": MODEL,
            "prompt_version": PROMPT_VERSION,
            "reasoning_effort": "high",
            "output_lane": "research_only_append_only",
        },
        "preparation_only": True,
        "llm_calls": 0,
        "network_calls": 0,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
    }
    return remaining, summary


def build_artifacts(output_dir: Path) -> dict[str, Any]:
    if not _safe_output_dir(output_dir):
        raise PolicyExpansionError(
            f"output must be a policy_factor_expansion_* directory under tmp: {output_dir}"
        )
    input_paths = {
        "candidates": DEFAULT_CANDIDATES,
        "snapshots": DEFAULT_SNAPSHOTS,
        "v7_results": DEFAULT_V7,
        "v8_unique_results": DEFAULT_V8_UNIQUE,
    }
    for path in input_paths.values():
        if not path.is_file():
            raise PolicyExpansionError(f"missing expansion input: {path}")
    current_hashes = {name: _sha256(path) for name, path in input_paths.items()}
    existing_manifest = output_dir / "manifest.json"
    if existing_manifest.is_file():
        try:
            prior = json.loads(existing_manifest.read_text(encoding="utf-8"))
            prior_hashes = {
                name: str(item.get("sha256") or "")
                for name, item in (prior.get("inputs") or {}).items()
                if isinstance(item, Mapping)
            }
        except (OSError, json.JSONDecodeError) as exc:
            raise PolicyExpansionError(
                f"existing expansion manifest is unreadable: {existing_manifest}"
            ) from exc
        if prior_hashes != current_hashes:
            raise PolicyExpansionError(
                "output directory contains a different input lineage; choose a new expansion directory"
            )
    candidates = _read_jsonl(DEFAULT_CANDIDATES)
    snapshots = _read_jsonl(DEFAULT_SNAPSHOTS)
    v7 = _read_jsonl(DEFAULT_V7)
    v8 = _read_jsonl(DEFAULT_V8_UNIQUE)
    remaining, summary = build_expansion(candidates, snapshots, v7, v8)
    date_start = _date_text(summary.get("unprocessed_date_start"))
    date_end = _date_text(summary.get("unprocessed_date_end"))
    if remaining and (date_start is None or date_end is None):
        raise PolicyExpansionError("unprocessed candidates have no usable date range")
    red_head, decisions = select_red_head_candidates(
        remaining,
        snapshots,
        snapshot_root=DEFAULT_SNAPSHOTS.parent,
        start=date.fromisoformat(date_start) if date_start else date(1970, 1, 1),
        end=date.fromisoformat(date_end) if date_end else date(2100, 1, 1),
    )
    decision_counts = Counter(str(row.get("decision") or "") for row in decisions.values())
    summary = {
        **summary,
        "red_head_eligible_count": len(red_head),
        "red_head_excluded_count": len(remaining) - len(red_head),
        "red_head_decision_counts": dict(sorted(decision_counts.items())),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    candidate_path = output_dir / "expansion_candidates.jsonl"
    red_head_path = output_dir / "red_head_candidates.jsonl"
    decision_path = output_dir / "red_head_decisions.jsonl"
    summary_path = output_dir / "expansion_summary.json"
    manifest_path = output_dir / "manifest.json"
    _write_jsonl(candidate_path, remaining)
    _write_jsonl(red_head_path, red_head)
    _write_jsonl(
        decision_path,
        [{"candidate_id": candidate_id, **decisions[candidate_id]} for candidate_id in sorted(decisions)],
    )
    _write_json(summary_path, summary)
    manifest = {
        "artifact_type": "policy_factor_expansion_manifest",
        "artifact_version": "r01",
        "preparation_only": True,
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "inputs": {
            name: {"path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": current_hashes[name]}
            for name, path in input_paths.items()
        },
        "outputs": {
            "candidates": {
                "path": str(candidate_path.resolve()),
                "bytes": candidate_path.stat().st_size,
                "sha256": _sha256(candidate_path),
            },
            "red_head_candidates": {
                "path": str(red_head_path.resolve()),
                "bytes": red_head_path.stat().st_size,
                "sha256": _sha256(red_head_path),
            },
            "red_head_decisions": {
                "path": str(decision_path.resolve()),
                "bytes": decision_path.stat().st_size,
                "sha256": _sha256(decision_path),
            },
            "summary": {
                "path": str(summary_path.resolve()),
                "bytes": summary_path.stat().st_size,
                "sha256": _sha256(summary_path),
            },
        },
        "summary": summary,
    }
    _write_json(manifest_path, manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args(argv)
    try:
        manifest = build_artifacts(args.output_dir)
    except (OSError, PolicyExpansionError) as exc:
        print(f"policy factor expansion blocked: {exc}")
        return 2
    summary = manifest["summary"]
    print(
        "policy factor expansion prepared: "
        f"unprocessed={summary['unprocessed_count']}, "
        f"red_head_eligible={summary['red_head_eligible_count']}, "
        f"range={summary['unprocessed_date_start']}..{summary['unprocessed_date_end']}, "
        "preparation_only=true, llm_calls=0, network_calls=0"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
