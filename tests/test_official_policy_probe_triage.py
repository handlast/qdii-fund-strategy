from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.official_policy_probe_triage import (
    TriageError,
    organize_probe_records,
    summarize_triage,
    write_triage_manifest,
)


def _record(**overrides: object) -> dict[str, object]:
    record: dict[str, object] = {
        "record_id": "probe:one",
        "candidate_id": "candidate-one",
        "snapshot_id": "snapshot-one",
        "body_hash": "a" * 64,
        "status": "completed",
        "json_parse_ok": True,
        "validation_ok": True,
        "evidence_mismatch_count": 0,
        "claims": [
            {
                "claim_id": "claim-one",
                "target_raw": "电子",
                "target_status": "normalized",
                "target_id": "电子",
                "status": "observed",
                "action": "支持",
                "direction": "positive",
                "instrument": "通知",
                "scope": "行业",
                "quant_value": None,
                "quant_unit": None,
                "deadline": None,
                "implementation_stage": "发布",
                "evidence_spans": [{"text": "原文", "start": 0, "end": 2}],
            }
        ],
        "raw_claim_count": 1,
        "published_at": "2024-01-01",
        "available_at": "2026-08-08T00:00:00+00:00",
        "available_at_source": "snapshot.retrieved_at",
        "effective_from": "2024-01-01",
        "effective_from_source": "published_at_fallback",
        "research_only": True,
        "production_allowed": False,
        "factor_proposal_created": False,
    }
    record.update(overrides)
    return record


def test_organizer_marks_strictly_eligible_claims_without_creating_signal() -> None:
    queue = organize_probe_records([_record()])
    item = queue[0]
    assert item["primary_lane"] == "semantic_review"
    assert item["signal_promotion_eligible"] is True
    assert item["policy_signal_created"] is False
    assert item["factor_proposal_created"] is False
    assert item["production_allowed"] is False


def test_organizer_prioritizes_failure_evidence_and_target_lanes() -> None:
    records = [
        _record(record_id="probe:failed", status="failed", json_parse_ok=False, claims=[], failure_reason="timeout"),
        _record(record_id="probe:evidence", evidence_mismatch_count=1),
        _record(
            record_id="probe:target",
            claims=[{**_record()["claims"][0], "target_status": "temporary", "target_id": None}],
        ),
    ]
    queue = organize_probe_records(records)
    assert [item["primary_lane"] for item in queue] == [
        "processing_failure",
        "evidence_binding_review",
        "target_normalization_review",
    ]
    summary = summarize_triage(queue)
    assert summary["signal_promotion_eligible_count"] == 0
    assert summary["policy_signal_created_count"] == 0
    assert summary["factor_proposal_created_count"] == 0


def test_triage_output_is_idempotent_and_rejects_formal_lanes(tmp_path: Path) -> None:
    input_path = tmp_path / "probe.jsonl"
    input_path.write_text(json.dumps(_record(), ensure_ascii=False) + "\n", encoding="utf-8")
    output_path = tmp_path / "research_probe" / "review.jsonl"
    first, first_created = write_triage_manifest(input_path, output_path)
    second, second_created = write_triage_manifest(input_path, output_path)
    assert first == second
    assert first_created is True
    assert second_created is False
    with pytest.raises(TriageError):
        write_triage_manifest(input_path, tmp_path / "signals" / "review.jsonl")

