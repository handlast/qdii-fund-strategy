from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.merge_policy_probe_batch import MergeError, merge_probe_outputs


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.write_text(
        "".join(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n" for record in records),
        encoding="utf-8",
    )


def _candidate(candidate_id: str) -> dict:
    return {
        "candidate_id": candidate_id,
        "document_snapshot_id": f"snapshot-{candidate_id}",
        "document_url": f"https://example.test/{candidate_id}.htm",
        "published_at": "2024-01-01",
    }


def _record(candidate_id: str, *, status: str = "completed", valid: bool = True, mismatch: int = 0, tag: str = "a") -> dict:
    return {
        "candidate_id": candidate_id,
        "snapshot_id": f"snapshot-{candidate_id}",
        "document_url": f"https://example.test/{candidate_id}.htm",
        "status": status,
        "validation_ok": valid,
        "validation_errors": [] if valid else ["review"],
        "evidence_mismatch_count": mismatch,
        "json_parse_ok": status == "completed",
        "claim_count": 1,
        "claims": [{"status": "observed", "tag": tag}],
        "record_id": f"record-{candidate_id}-{tag}",
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
    }


def test_merge_selects_best_completed_record_and_audits_conflicts(tmp_path: Path) -> None:
    selected_path = tmp_path / "selected.jsonl"
    first_path = tmp_path / "first.jsonl"
    second_path = tmp_path / "second.jsonl"
    output_path = tmp_path / "unique.jsonl"
    stats_path = tmp_path / "unique.stats.json"
    conflicts_path = tmp_path / "unique.conflicts.jsonl"
    _write_jsonl(selected_path, [_candidate("c1"), _candidate("c2"), _candidate("c3")])
    _write_jsonl(
        first_path,
        [
            _record("c1", tag="first"),
            _record("c2", status="failed", valid=False, tag="failed"),
            _record("c3", valid=False, mismatch=1, tag="bad"),
        ],
    )
    _write_jsonl(
        second_path,
        [
            _record("c1", tag="second"),
            _record("c2", tag="recovered"),
            _record("c3", tag="good"),
        ],
    )

    stats = merge_probe_outputs(
        selected_manifest=selected_path,
        output_manifests=[first_path, second_path],
        output=output_path,
        stats_output=stats_path,
        conflicts_output=conflicts_path,
    )

    rows = [json.loads(line) for line in output_path.read_text(encoding="utf-8").splitlines()]
    assert [row["record_id"] for row in rows] == [
        "record-c1-first",
        "record-c2-recovered",
        "record-c3-good",
    ]
    assert stats["selected_count"] == 3
    assert stats["input_record_count"] == 6
    assert stats["input_duplicate_candidate_count"] == 3
    assert stats["conflict_candidate_count"] == 3
    assert stats["selected_validation_ok_counts"] == {"True": 3}
    assert stats["selected_evidence_mismatch_count"] == 0
    conflicts = [json.loads(line) for line in conflicts_path.read_text(encoding="utf-8").splitlines()]
    assert [row["candidate_id"] for row in conflicts] == ["c1", "c2", "c3"]
    assert all(row["research_only"] is True for row in conflicts)


def test_merge_is_append_safe_and_rejects_incomplete_batch(tmp_path: Path) -> None:
    selected_path = tmp_path / "selected.jsonl"
    output_path = tmp_path / "output.jsonl"
    stats_path = tmp_path / "stats.json"
    conflicts_path = tmp_path / "conflicts.jsonl"
    source_path = tmp_path / "source.jsonl"
    _write_jsonl(selected_path, [_candidate("c1"), _candidate("c2")])
    _write_jsonl(source_path, [_record("c1")])

    with pytest.raises(MergeError, match="without_completed=1"):
        merge_probe_outputs(
            selected_manifest=selected_path,
            output_manifests=[source_path],
            output=output_path,
            stats_output=stats_path,
            conflicts_output=conflicts_path,
        )


def test_merge_reuses_identical_existing_artifacts(tmp_path: Path) -> None:
    selected_path = tmp_path / "selected.jsonl"
    source_path = tmp_path / "source.jsonl"
    output_path = tmp_path / "output.jsonl"
    stats_path = tmp_path / "stats.json"
    conflicts_path = tmp_path / "conflicts.jsonl"
    _write_jsonl(selected_path, [_candidate("c1")])
    _write_jsonl(source_path, [_record("c1")])

    first = merge_probe_outputs(
        selected_manifest=selected_path,
        output_manifests=[source_path],
        output=output_path,
        stats_output=stats_path,
        conflicts_output=conflicts_path,
    )
    second = merge_probe_outputs(
        selected_manifest=selected_path,
        output_manifests=[source_path],
        output=output_path,
        stats_output=stats_path,
        conflicts_output=conflicts_path,
    )
    assert first == second
