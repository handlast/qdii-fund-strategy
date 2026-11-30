from __future__ import annotations

import pytest

from core.factor_registry import FactorDef, build_registry, selection_eligible_factors
from core.policy_contracts import (
    ContractValidationError,
    FactorProposal,
    PolicyClaim,
    PolicyDocument,
    claim_can_enter_fund_mapping,
)
from core.policy_store import (
    EvidenceReferenceError,
    FactorProposalStore,
    PolicyClaimStore,
    PolicyDocumentStore,
    RecordConflictError,
)


def _document(doc_id: str = "doc-1") -> PolicyDocument:
    return PolicyDocument(
        doc_id=doc_id,
        issuer="国务院",
        document_type="notice",
        document_status="published",
        published_at="2026-01-01",
        available_at="2026-01-01T10:00:00+08:00",
        effective_from="2026-01-01",
        content_hash=f"sha256:{doc_id}",
        source_ref=f"https://example.test/{doc_id}",
        retrieved_at="2026-01-02T10:00:00+08:00",
    )


def _claim(target_id: str, target_raw: str) -> PolicyClaim:
    return PolicyClaim(
        claim_id=f"claim-{target_id}",
        doc_id="doc-1",
        target_type="industry",
        target_id=target_id,
        target_raw=target_raw,
        target_status="normalized",
        action="support",
        direction="positive",
        instrument="subsidy",
        scope="national",
        quant_value=10,
        quant_unit="亿元",
        deadline="2026-12-31",
        implementation_stage="announced",
        funding_source=None,
        evidence_spans=({"text": f"支持{target_raw}发展", "page": 1},),
        extraction_confidence=0.95,
        extractor_version="test-1",
        status="observed",
    )


def _proposal(
    proposal_id: str = "proposal-1",
    factor_name: str = "policy.support_breadth",
    *,
    target_id: str = "industry.agriculture",
    **overrides,
) -> FactorProposal:
    data = {
        "proposal_id": proposal_id,
        "factor_name": factor_name,
        "version": 1,
        "domain": "policy",
        "family": "event",
        "entity_level": "industry",
        "inputs": ["quant_value"],
        "operator_spec": {"operator": "sum", "input": "quant_value"},
        "parameters": {"window": 30},
        "target_selector": {"target_type": "industry", "target_id": target_id},
        "availability_rule": {"field": "available_at"},
        "expected_direction": 1,
        "origin": "llm_document",
        "conversation_ref": None,
        "claim_refs": ["claim-industry.agriculture"],
        "rationale": "directly tied to observed document evidence",
        "model_version": "model-1",
        "prompt_version": "prompt-1",
    }
    data.update(overrides)
    return FactorProposal(**data)


def test_policy_document_and_claim_require_evidence_and_keep_dynamic_targets():
    document = PolicyDocument(
        doc_id="doc-1",
        issuer="国务院",
        document_type="notice",
        document_status="published",
        published_at="2026-01-01",
        available_at="2026-01-01T10:00:00+08:00",
        effective_from="2026-01-01",
        content_hash="sha256:document",
        source_ref="https://example.test/doc-1",
        retrieved_at="2026-01-02T10:00:00+08:00",
    )
    document.validate()

    agriculture = _claim("industry.agriculture", "农业")
    automobile = _claim("industry.automobile", "汽车")
    agriculture.validate()
    automobile.validate()
    assert agriculture.target_type == automobile.target_type == "industry"
    assert agriculture.target_id != automobile.target_id
    assert "industry" not in PolicyClaim.__dataclass_fields__
    temporary = PolicyClaim(**{**agriculture.__dict__, "target_status": "temporary"})
    assert claim_can_enter_fund_mapping(agriculture) is True
    assert claim_can_enter_fund_mapping(temporary) is False

    with pytest.raises(ContractValidationError, match="evidence_spans"):
        PolicyClaim(**{**agriculture.__dict__, "status": "observed", "evidence_spans": ()}).validate()


def test_ambiguous_claim_and_hypothesis_proposal_never_become_selection_eligible():
    proposal = _proposal(
        proposal_id="hypothesis-1",
        claim_refs=[],
        research_hypothesis=True,
        origin="llm_conversation",
        conversation_ref="chat-1",
    )
    proposal.validate(for_submission=True)
    assert selection_eligible_factors({}) == {}


def test_restricted_dsl_rejects_unknown_fields_and_python():
    with pytest.raises(ContractValidationError, match="registered policy claim field"):
        _proposal(inputs=["unknown_generated_column"]).validate(for_submission=True)
    with pytest.raises(ContractValidationError, match="one of"):
        _proposal(operator_spec={"operator": "python", "code": "import os"}).validate(for_submission=True)


def test_proposal_store_is_append_only_idempotent_and_conflict_safe(tmp_path):
    path = tmp_path / "factor_proposals.v1.jsonl"
    store = FactorProposalStore(path)
    proposal = _proposal()

    first = store.append(proposal)
    second = store.append(proposal)
    assert first.created is True
    assert second.idempotent is True
    assert len(path.read_text(encoding="utf-8").splitlines()) == 1

    with pytest.raises(RecordConflictError, match="proposal_id content conflict"):
        store.append(_proposal(rationale="changed definition"))

    with pytest.raises(RecordConflictError, match="factor_name/version definition conflict"):
        store.append(_proposal(proposal_id="proposal-2", rationale="same version, different definition"))


def test_document_persistence_and_strict_claim_reference(tmp_path):
    document_store = PolicyDocumentStore(tmp_path / "documents.v1.jsonl")
    claim_store = PolicyClaimStore(
        tmp_path / "claims.v1.jsonl",
        document_path=tmp_path / "documents.v1.jsonl",
        require_document=True,
    )
    claim = _claim("industry.agriculture", "农业")

    with pytest.raises(EvidenceReferenceError, match="doc_id not found"):
        claim_store.append(claim)

    first = document_store.append(_document())
    repeated = document_store.append(_document())
    assert first.created is True
    assert repeated.idempotent is True
    assert claim_store.append(claim).created is True
    assert claim_store.append(claim).idempotent is True
    assert len(document_store.list()) == 1
    assert len(claim_store.list(doc_id="doc-1")) == 1


def test_registry_exposes_proposals_as_research_candidates_only(tmp_path):
    path = tmp_path / "factor_proposals.v1.jsonl"
    FactorProposalStore(path).append(_proposal())

    registry = build_registry(proposal_path=path)
    candidate = registry["policy.support_breadth"]
    assert candidate.lifecycle == "candidate"
    assert candidate.validation_status == "untested"
    assert candidate.timing_status == "not_established"
    assert candidate.selection_status == "research_only"
    assert candidate.selection_eligible is False
    assert selection_eligible_factors(registry) == {}


def test_selection_eligibility_requires_timing_oos_and_frozen_version():
    formal = FactorDef(
        name="policy.formal",
        source="policy",
        direction=1,
        computation="validated",
        lifecycle="active",
        validation_status="passed",
        oos_validation_status="passed",
        timing_status="validated",
        selection_status="selection_eligible",
        version_frozen=True,
    )
    assert selection_eligible_factors({formal.name: formal}) == {formal.name: formal}


def test_api_proposal_round_trip_and_no_direct_promotion(tmp_path, monkeypatch):
    import api.server as server

    monkeypatch.setattr(server, "DATA", tmp_path)
    server._cache.clear()

    missing_claim = server.api_policy_claim_create(_claim("industry.agriculture", "农业").to_dict())
    assert getattr(missing_claim, "status_code", None) == 409
    document = server.api_policy_document_create(_document().to_dict())
    assert document["created"] is True
    claim = server.api_policy_claim_create(_claim("industry.agriculture", "农业").to_dict())
    assert claim["created"] is True
    assert server.api_policy_documents(source="https://example.test/doc-1")["count"] == 1
    assert server.api_policy_claims(status="observed", doc_id="doc-1")["count"] == 1

    body = _proposal().to_dict()
    created = server.api_factor_proposal_create(body)
    assert created["schema_version"] == 1
    assert created["created"] is True
    assert created["status"] == "research_candidate"

    repeated = server.api_factor_proposal_create(body)
    assert repeated["idempotent"] is True

    listed = server.api_factor_proposals(source="llm_document")
    assert listed["schema_version"] == 1
    assert listed["count"] == 1
    assert listed["proposals"][0]["proposal_id"] == "proposal-1"
    candidates = server.api_factors(stage="research_candidate")
    assert candidates["count"] == 1
    assert candidates["factors"]["policy.support_breadth"]["selection_status"] == "research_only"
    ic = server.api_ic_factors()
    ic_entry = ic["factors"]["policy.support_breadth"]
    assert ic["schema_version"] == 1
    assert ic_entry["proposal_source"] == "llm_document"
    assert ic_entry["formal_selection_eligible"] is False

    blocked = server.api_factor_proposal_create({**body, "status": "active"})
    assert getattr(blocked, "status_code", None) == 400
