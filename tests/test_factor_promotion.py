from __future__ import annotations

import json

from core.factor_promotion import (
    APPROVED,
    build_research_registry,
    build_review_manifest,
    stable_candidate_id,
    validate_review_manifest,
)
from core.factor_registry import _register_gp, selection_eligible_factors


def _gp_payload() -> dict:
    return {
        "mode": "gp",
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
        "params": {"train_months": 24, "test_months": 6, "seeds": [7, 42]},
        "result": {
            "factor_names": ["mom_1m", "sharpe"],
            "top_expressions": [
                {
                    "expression": "add(mom_1m, sharpe)",
                    "avg_oos_ic": 0.03,
                    "avg_train_fitness": 0.05,
                    "oos_decay": 0.4,
                    "complexity": 1,
                    "ics": [0.02, 0.03, 0.04],
                },
                {
                    "expression": "mul(mom_1m, volatility)",
                    "avg_oos_ic": 0.04,
                    "complexity": 1,
                    "ics": [],
                },
            ],
        },
    }


def test_review_manifest_uses_stable_ids_and_blocks_missing_oos(tmp_path) -> None:
    source = tmp_path / "gp.json"
    source.write_text(json.dumps(_gp_payload()), encoding="utf-8")

    manifest = build_review_manifest(_gp_payload(), source_path=source)

    assert manifest["research_only"] is True
    assert manifest["production_allowed"] is False
    assert manifest["candidates"][0]["candidate_id"] == stable_candidate_id(
        "add(mom_1m, sharpe)"
    )
    assert manifest["candidates"][0]["screen_status"] == "pass"
    blocked = manifest["candidates"][1]
    assert blocked["screen_status"] == "blocked"
    assert "oos_evidence_missing" in blocked["screen_reasons"]
    assert validate_review_manifest(manifest, source_path=source) == []


def test_only_explicitly_approved_candidates_enter_research_registry(tmp_path) -> None:
    source = tmp_path / "gp.json"
    source.write_text(json.dumps(_gp_payload()), encoding="utf-8")
    manifest = build_review_manifest(_gp_payload(), source_path=source)
    candidate = manifest["candidates"][0]
    candidate.update({
        "decision": APPROVED,
        "approved_by": "researcher",
        "approved_at": "2026-08-21",
        "decision_note": "通过首轮 OOS 复核",
    })

    registry = build_research_registry(manifest)

    assert registry["count"] == 1
    factor = registry["factors"][0]
    assert factor["name"] == candidate["candidate_id"]
    assert factor["source_factors"] == ["mom_1m", "sharpe"]
    assert factor["lifecycle"] == "candidate"
    assert factor["selection_eligible"] is False
    assert registry["production_allowed"] is False


def test_approval_requires_reviewer_fields_and_source_hash(tmp_path) -> None:
    source = tmp_path / "gp.json"
    source.write_text(json.dumps(_gp_payload()), encoding="utf-8")
    manifest = build_review_manifest(_gp_payload(), source_path=source)
    candidate = manifest["candidates"][0]
    candidate["decision"] = APPROVED

    errors = validate_review_manifest(manifest, source_path=source)

    assert "approved_field_missing:gp_" in "|".join(errors)
    assert "approved_field_missing" in "|".join(errors)

    source.write_text("changed", encoding="utf-8")
    assert "source_artifact_hash_mismatch" in validate_review_manifest(
        manifest, source_path=source
    )


def test_research_registry_is_visible_but_not_formally_selectable(tmp_path) -> None:
    path = tmp_path / "gp_factors.json"
    path.write_text(
        json.dumps({
            "schema": "gp_research_registry_v1",
            "factors": [{
                "name": "gp_demo",
                "expression": "add(mom_1m, sharpe)",
                "direction": 1,
                "oos_ic": 0.03,
                "source_factors": ["mom_1m", "sharpe"],
                "lifecycle": "candidate",
                "validation_status": "validated",
                "oos_validation_status": "validated",
                "selection_status": "research_only",
                "selection_eligible": False,
                "version_frozen": False,
            }],
        }),
        encoding="utf-8",
    )

    registry = _register_gp(path)

    assert registry["gp_demo"].inputs == ("mom_1m", "sharpe")
    assert registry["gp_demo"].lifecycle == "candidate"
    assert "gp_demo" not in selection_eligible_factors(registry)
