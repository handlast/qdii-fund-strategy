from __future__ import annotations

import json

import pytest

from core.policy_contracts import REGISTERED_POLICY_CLAIM_FIELDS
from scripts.mine_policy_factor_formulas import THEMES, build_proposal, match_theme_claims


def _claim(claim_id: str, target_raw: str, *, status: str = "observed", strength: float = 7.0) -> dict:
    return {
        "claim_id": claim_id,
        "doc_id": "doc-1",
        "target_raw": target_raw,
        "action": "支持",
        "instrument": "补贴",
        "target_type": "industry",
        "direction": "positive",
        "status": status,
        "strength_score": strength,
    }


def test_match_theme_claims_filters_by_keyword_and_status():
    claims = [
        _claim("c-1", "水稻抛秧机", strength=9.0),
        _claim("c-2", "渔政执法案卷", status="ambiguous"),
        _claim("c-3", "展会活动"),
    ]
    hits = match_theme_claims(claims, ["水稻抛秧机", "报废更新补贴"])
    assert [claim["claim_id"] for claim in hits] == ["c-1"]


def test_build_proposal_passes_submission_validation():
    theme = THEMES[0]
    claims = [
        _claim("c-1", "水稻抛秧机", strength=9.0),
        _claim("c-2", "采棉机", strength=9.0),
        _claim("c-3", "农用北斗辅助驾驶系统", strength=9.0),
    ]
    proposal = build_proposal(theme, claims=claims)
    proposal.validate(for_submission=True)
    payload = proposal.to_dict()
    assert payload["origin"] == "llm_document"
    assert payload["status"] == "research_candidate"
    assert set(payload["claim_refs"]) == {"c-1", "c-2", "c-3"}
    assert payload["prompt_version"] == "official-policy-policy-claim-v7"
    assert payload["expected_direction"] == 1


def test_proposal_inputs_are_registered_claim_fields():
    for theme in THEMES:
        proposal = build_proposal(theme, claims=[_claim(f"c-{theme['family']}", "水稻抛秧机")])
        proposal.validate(for_submission=True)
        assert set(proposal.inputs) <= set(REGISTERED_POLICY_CLAIM_FIELDS)


def test_theme_claim_output_is_round_trippable():
    theme = THEMES[0]
    proposal = build_proposal(theme, claims=[_claim("c-1", "水稻抛秧机")])
    payload = proposal.to_dict()
    assert json.loads(json.dumps(payload, ensure_ascii=False)) == payload
