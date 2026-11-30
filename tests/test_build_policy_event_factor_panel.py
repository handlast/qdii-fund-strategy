from __future__ import annotations

import json

from scripts.build_policy_event_factor_panel import _default_output_dir, build_panel


def _panel_inputs(*, availability_source: str) -> tuple[list[dict], list[dict], list[dict]]:
    clean = [
        {
            "record_id": "record-1",
            "candidate_id": "document-1",
            "status": "completed",
            "validation_ok": True,
            "evidence_mismatch_count": 0,
            "research_only": True,
            "production_allowed": False,
            "published_at": "2023-01-03",
            "available_at": "2026-08-27T05:00:00+00:00",
            "available_at_source": availability_source,
            "availability_verified": availability_source == "historical_realtime_capture",
            "availability_evidence": (
                {"capture_id": "capture-1"}
                if availability_source == "historical_realtime_capture"
                else None
            ),
            "claims": [
                {
                    "claim_id": "claim-1",
                    "status": "observed",
                    "target_type": "industry",
                    "target_raw": "小麦",
                    "direction": "positive",
                    "strength_score": 8,
                    "evidence_spans": [{"text": "支持小麦"}],
                }
            ],
        }
    ]
    normalization = [
        {
            "claim_id": "claim-1",
            "source_manifest": "record-1",
            "actor_claim": False,
            "matched_subsets": [
                {
                    "match_field": "target_raw",
                    "confidence": "high",
                    "subset_id": "grain",
                    "name": "粮食",
                    "sw_industry": ["农林牧渔"],
                }
            ],
        }
    ]
    mapping = [
        {
            "target_raw": "小麦",
            "subset_id": "grain",
            "candidate_status": "candidate_only",
            "target_id_assigned": False,
            "ths_candidates": [
                {"ths_code": "881101", "ths_name": "种植业与林业", "source_name": "种植业"}
            ],
        }
    ]
    return clean, normalization, mapping


def test_retrieval_time_is_not_historical_signal_availability() -> None:
    inputs = _panel_inputs(availability_source="snapshot.retrieved_at")

    events, daily, summary = build_panel(*inputs)

    assert events[0]["signal_available_at"] == []
    assert events[0]["signal_availability_status"] == "retrospective_retrieval_only"
    assert events[0]["signal_availability_known"] is False
    assert daily[0]["signal_availability_status"] == "retrospective_retrieval_only"
    assert summary["historical_signal_availability_proven"] is False
    assert summary["signal_availability_status_counts"] == {
        "retrospective_retrieval_only": 1
    }
    assert "historical_signal_availability_not_proven" in summary["eligibility_blockers"]


def test_explicit_historical_capture_can_enter_signal_availability() -> None:
    inputs = _panel_inputs(availability_source="historical_realtime_capture")

    events, daily, summary = build_panel(*inputs)

    assert events[0]["signal_available_at"] == ["2026-08-27T05:00:00+00:00"]
    assert events[0]["signal_availability_status"] == "historical_timestamp"
    assert events[0]["signal_availability_known"] is True
    assert daily[0]["signal_availability_known"] is True
    assert summary["historical_signal_availability_proven"] is True


def test_historical_source_label_without_evidence_is_not_trusted() -> None:
    clean, normalization, mapping = _panel_inputs(
        availability_source="historical_source_timestamp"
    )
    clean[0]["availability_verified"] = False
    clean[0]["availability_evidence"] = None

    events, _, summary = build_panel(clean, normalization, mapping)

    assert events[0]["signal_available_at"] == []
    assert events[0]["signal_availability_status"] == "unverified_source"
    assert summary["historical_signal_availability_proven"] is False


def test_one_bad_claim_does_not_drop_other_exact_bound_claims() -> None:
    clean = [
        {
            "record_id": "record-mixed-quality",
            "candidate_id": "document-mixed-quality",
            "status": "completed",
            "json_parse_ok": True,
            "validation_ok": False,
            "evidence_mismatch_count": 1,
            "research_only": True,
            "production_allowed": False,
            "published_at": "2023-01-03",
            "claims": [
                {
                    "claim_id": "claim-good",
                    "status": "observed",
                    "target_type": "industry",
                    "target_raw": "小麦",
                    "direction": "positive",
                    "strength_score": 8,
                    "evidence_spans": [{"text": "支持小麦"}],
                },
                {
                    "claim_id": "claim-bad",
                    "status": "observed",
                    "target_type": "industry",
                    "target_raw": "小麦",
                    "direction": "positive",
                    "strength_score": 8,
                    "evidence_spans": [],
                },
            ],
        }
    ]
    normalization = [
        {
            "claim_id": "claim-good",
            "source_manifest": "record-mixed-quality",
            "actor_claim": False,
            "matched_subsets": [
                {
                    "match_field": "target_raw",
                    "confidence": "high",
                    "subset_id": "grain",
                    "name": "粮食",
                    "sw_industry": ["农林牧渔"],
                }
            ],
        },
        {
            "claim_id": "claim-bad",
            "source_manifest": "record-mixed-quality",
            "actor_claim": False,
            "matched_subsets": [],
        },
    ]
    mapping = [
        {
            "target_raw": "小麦",
            "subset_id": "grain",
            "candidate_status": "candidate_only",
            "target_id_assigned": False,
            "ths_candidates": [
                {"ths_code": "881101", "ths_name": "种植业与林业", "source_name": "种植业"}
            ],
        }
    ]

    events, _, summary = build_panel(clean, normalization, mapping)

    assert len(events) == 1
    assert events[0]["claim_ids"] == ["claim-good"]
    assert summary["included_claim_count"] == 1
    assert summary["skip_reasons"]["claim_not_eligible"] == 1
    assert summary["review_record_count"] == 1
    assert "review_records_remain_unclosed" in summary["eligibility_blockers"]
    assert "seven_review_records_remain_unclosed" not in summary["eligibility_blockers"]


def test_default_panel_output_changes_when_input_lineage_changes(tmp_path) -> None:
    base = tmp_path / "policy_event_factor_panel_base"
    base.mkdir()
    input_path = tmp_path / "clean.jsonl"
    input_path.write_text("current\n", encoding="utf-8")
    (base / "manifest.json").write_text(
        json.dumps({"inputs": {"clean_records": {"sha256": "0" * 64}}}),
        encoding="utf-8",
    )

    resolved = _default_output_dir(base, {"clean_records": input_path})

    assert resolved != base
    assert resolved.name.startswith("policy_event_factor_panel_base_")
    assert (base / "manifest.json").is_file()
