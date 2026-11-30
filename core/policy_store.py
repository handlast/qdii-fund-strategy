"""Append-only JSONL stores for policy claims and factor proposals."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Generic, TypeVar

from core.config import DATA_DIR
from core.policy_contracts import (
    FactorProposal,
    PolicyDocument,
    PolicyClaim,
    ContractValidationError,
    content_digest,
)


POLICY_CLAIMS_PATH = DATA_DIR / "policy" / "claims" / "policy_claims.v1.jsonl"
POLICY_DOCUMENTS_PATH = DATA_DIR / "policy" / "documents" / "policy_documents.v1.jsonl"
FACTOR_PROPOSALS_PATH = DATA_DIR / "factor" / "proposals" / "factor_proposals.v1.jsonl"
FACTOR_EVALUATIONS_PATH = DATA_DIR / "factor" / "evaluations" / "factor_evaluations.v1.jsonl"
FACTOR_SELECTIONS_PATH = DATA_DIR / "factor" / "selections" / "factor_selections.v1.jsonl"
# Singular aliases keep call sites readable while the filenames remain the
# versioned plural resources described by the storage contract.
POLICY_CLAIMS_FILE = POLICY_CLAIMS_PATH
POLICY_DOCUMENTS_FILE = POLICY_DOCUMENTS_PATH
FACTOR_PROPOSALS_FILE = FACTOR_PROPOSALS_PATH


class RecordConflictError(ValueError):
    """Raised when an existing record ID or definition has different content."""


class EvidenceReferenceError(ValueError):
    """Raised when a claim points to a document that is not persisted."""


RecordT = TypeVar("RecordT")


@dataclass(frozen=True)
class StoreResult(Generic[RecordT]):
    record: RecordT
    created: bool
    idempotent: bool


def _read_lines(path: Path, parser: Callable[[dict[str, Any]], Any]) -> list[Any]:
    if not path.exists():
        return []
    records: list[Any] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise OSError(f"cannot read JSONL store: {path}") from exc
    for line_number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ContractValidationError(f"invalid JSONL at {path}:{line_number}: {exc}") from exc
        if not isinstance(raw, dict):
            raise ContractValidationError(f"JSONL record at {path}:{line_number} must be an object")
        records.append(parser(raw))
    return records


def _append(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        handle.write("\n")


class PolicyDocumentStore:
    """Append-only store for immutable document metadata and content hashes."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else POLICY_DOCUMENTS_PATH

    def list(
        self,
        *,
        doc_id: str | None = None,
        document_status: str | None = None,
        issuer: str | None = None,
        source: str | None = None,
    ) -> list[PolicyDocument]:
        documents = _read_lines(self.path, PolicyDocument.from_dict)
        result: list[PolicyDocument] = []
        for document in documents:
            if doc_id and document.doc_id != doc_id:
                continue
            if document_status and document.document_status != document_status:
                continue
            if issuer and document.issuer != issuer:
                continue
            if source and source not in {document.source_ref, document.issuer}:
                continue
            result.append(document)
        return result

    def get(self, doc_id: str) -> PolicyDocument | None:
        return next((document for document in self.list(doc_id=doc_id)), None)

    def append(self, document: PolicyDocument | dict[str, Any]) -> StoreResult[PolicyDocument]:
        value = document if isinstance(document, PolicyDocument) else PolicyDocument.from_dict(document)
        value.validate()
        existing = self.list()
        value_hash = content_digest(value.to_dict())
        for prior in existing:
            if prior.doc_id != value.doc_id:
                continue
            if content_digest(prior.to_dict()) == value_hash:
                return StoreResult(prior, created=False, idempotent=True)
            raise RecordConflictError(f"doc_id content conflict: {value.doc_id}")
        _append(
            self.path,
            value.to_dict() | {"record_hash": value_hash},
        )
        return StoreResult(value, created=True, idempotent=False)

    add = append


class PolicyClaimStore:
    """Append-only store with claim-id/content-hash idempotency."""

    def __init__(
        self,
        path: Path | str | None = None,
        *,
        document_path: Path | str | None = None,
        require_document: bool = False,
    ) -> None:
        self.path = Path(path) if path is not None else POLICY_CLAIMS_PATH
        self.document_path = Path(document_path) if document_path is not None else POLICY_DOCUMENTS_PATH
        self.require_document = require_document

    def list(
        self,
        *,
        status: str | None = None,
        doc_id: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        source: str | None = None,
        version: int | None = None,
    ) -> list[PolicyClaim]:
        claims = _read_lines(self.path, PolicyClaim.from_dict)
        result: list[PolicyClaim] = []
        for claim in claims:
            if status and claim.status != status:
                continue
            if doc_id and claim.doc_id != doc_id:
                continue
            if target_type and claim.target_type != target_type:
                continue
            if target_id and claim.target_id != target_id:
                continue
            if version is not None and claim.cluster_version != str(version):
                continue
            if source:
                attrs = claim.attributes if isinstance(claim.attributes, dict) else {}
                if source not in {str(attrs.get("source", "")), str(attrs.get("source_ref", "")), claim.doc_id}:
                    continue
            result.append(claim)
        return result

    def get(self, claim_id: str) -> PolicyClaim | None:
        return next((claim for claim in self.list() if claim.claim_id == claim_id), None)

    def append(self, claim: PolicyClaim | dict[str, Any]) -> StoreResult[PolicyClaim]:
        value = claim if isinstance(claim, PolicyClaim) else PolicyClaim.from_dict(claim)
        value.validate()
        if self.require_document and PolicyDocumentStore(self.document_path).get(value.doc_id) is None:
            raise EvidenceReferenceError(f"claim doc_id not found in document store: {value.doc_id}")
        existing = self.list()
        for prior in existing:
            if prior.claim_id != value.claim_id:
                continue
            if content_digest(prior.to_dict()) == content_digest(value.to_dict()):
                return StoreResult(prior, created=False, idempotent=True)
            raise RecordConflictError(f"claim_id content conflict: {value.claim_id}")
        _append(self.path, value.to_dict() | {"content_hash": content_digest(value.to_dict())})
        return StoreResult(value, created=True, idempotent=False)

    add = append


class FactorProposalStore:
    """Append-only proposal store enforcing versioned definition identity."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else FACTOR_PROPOSALS_PATH

    def list(
        self,
        *,
        status: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        origin: str | None = None,
        source: str | None = None,
        version: int | None = None,
    ) -> list[FactorProposal]:
        proposals = _read_lines(self.path, FactorProposal.from_dict)
        result: list[FactorProposal] = []
        for proposal in proposals:
            if status and proposal.status != status:
                continue
            if origin and proposal.origin != origin:
                continue
            if source and proposal.origin != source:
                continue
            if version is not None and proposal.version != version:
                continue
            selector = proposal.target_selector if isinstance(proposal.target_selector, dict) else {}
            if target_type and selector.get("target_type") != target_type:
                continue
            if target_id and selector.get("target_id") != target_id:
                continue
            result.append(proposal)
        return result

    def get(self, proposal_id: str) -> FactorProposal | None:
        return next((proposal for proposal in self.list() if proposal.proposal_id == proposal_id), None)

    def append(self, proposal: FactorProposal | dict[str, Any]) -> StoreResult[FactorProposal]:
        value = proposal if isinstance(proposal, FactorProposal) else FactorProposal.from_dict(proposal)
        value.validate(for_submission=True)
        existing = self.list()
        value_hash = value.content_hash
        for prior in existing:
            if prior.proposal_id == value.proposal_id:
                if prior.content_hash == value_hash:
                    return StoreResult(prior, created=False, idempotent=True)
                raise RecordConflictError(f"proposal_id content conflict: {value.proposal_id}")
            if prior.factor_name == value.factor_name and prior.version == value.version:
                if prior.content_hash == value_hash:
                    return StoreResult(prior, created=False, idempotent=True)
                raise RecordConflictError(
                    f"factor_name/version definition conflict: {value.factor_name} v{value.version}; "
                    "create a new version or factor ID"
                )
        _append(self.path, value.to_dict(include_content_hash=True))
        return StoreResult(value, created=True, idempotent=False)

    add = append


def load_policy_claims(path: Path | str | None = None) -> list[PolicyClaim]:
    return PolicyClaimStore(path).list()


def load_policy_documents(path: Path | str | None = None) -> list[PolicyDocument]:
    return PolicyDocumentStore(path).list()


def load_factor_proposals(path: Path | str | None = None) -> list[FactorProposal]:
    return FactorProposalStore(path).list()
