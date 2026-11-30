from __future__ import annotations

import pytest

from scripts.extend_policy_mapping_candidates import build_scope_mapping_candidates


def test_scope_mapping_uses_existing_candidate_routes_and_excludes_actors() -> None:
    rows = [
        {
            "claim_id": "claim-1",
            "target_raw": "农机装备",
            "actor_claim": False,
            "matched_subsets": [
                {
                    "subset_id": "agri_machinery",
                    "name": "农机",
                    "sw_industry": ["机械设备"],
                    "sw_secondary": ["专用设备"],
                    "concepts": ["农机"],
                    "matched_keywords": ["农机"],
                    "confidence": "high",
                    "match_field": "target_raw",
                }
            ],
        },
        {"claim_id": "claim-actor", "target_raw": "各地部门", "actor_claim": True, "matched_subsets": []},
    ]

    candidates, summary = build_scope_mapping_candidates(rows, {"881118": "专用设备"})

    assert len(candidates) == 1
    assert candidates[0]["ths_candidates"] == [
        {
            "source_name": "POLICY_SUBSET_TO_INDUSTRY_CODES:agri_machinery",
            "ths_code": "881118",
            "ths_name": "专用设备",
        }
    ]
    assert candidates[0]["candidate_status"] == "candidate_only"
    assert candidates[0]["target_id_assigned"] is False
    assert summary["actor_claim_count"] == 1
    assert summary["ths_relation_count"] == 1


def test_scope_mapping_is_deterministic_and_rejects_unknown_route_code() -> None:
    rows = [
        {
            "claim_id": "claim-1",
            "target_raw": "肥料",
            "actor_claim": False,
            "matched_subsets": [
                {
                    "subset_id": "fertilizer",
                    "name": "农资肥料",
                    "sw_industry": ["基础化工"],
                    "sw_secondary": ["农化制品"],
                    "matched_keywords": ["肥料"],
                    "confidence": "high",
                    "match_field": "target_raw",
                }
            ],
        }
    ]

    first, _ = build_scope_mapping_candidates(rows, {"881263": "农化制品", "881108": "化学原料", "881109": "化学制品"})
    second, _ = build_scope_mapping_candidates(rows, {"881263": "农化制品", "881108": "化学原料", "881109": "化学制品"})
    assert first == second
    with pytest.raises(RuntimeError, match="unknown THS code"):
        build_scope_mapping_candidates(rows, {})
