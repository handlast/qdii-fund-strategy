"""Contracts for policy evidence and research-only factor proposals.

This module deliberately contains no document extraction, model calls, or
factor execution.  It is the boundary between evidence that was observed in
an official document and ideas that are still research candidates.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Mapping


SCHEMA_VERSION = 1

POLICY_CLAIM_STATUSES = frozenset({"observed", "ambiguous", "rejected"})
CLAIM_STATUSES = POLICY_CLAIM_STATUSES
PROPOSAL_ORIGINS = frozenset({"llm_document", "llm_conversation", "human"})
PROPOSAL_SOURCES = PROPOSAL_ORIGINS
PROPOSAL_STATUSES = frozenset(
    {
        "research_candidate",
        "rejected",
        "retired",
        "active",
        "selection_eligible",
        "selected",
    }
)
SUBMISSION_STATUSES = frozenset({"research_candidate", "rejected", "retired"})
TARGET_STATUSES = frozenset({"normalized", "temporary", "ambiguous", "unresolved"})
ALLOWED_DSL_OPERATORS = frozenset(
    {
        "count",
        "sum",
        "mean",
        "max",
        "ema",
        "decay_sum",
        "novelty",
        "breadth",
        "exposure",
        "zscore",
    }
)

# These are the only claim fields that a proposal DSL may reference.  The
# list is intentionally explicit: attributes are evidence metadata, not a
# free-form feature namespace.
REGISTERED_POLICY_CLAIM_FIELDS = frozenset(
    {
        "claim_id",
        "doc_id",
        "target_type",
        "target_id",
        "target_raw",
        "target_status",
        "action",
        "direction",
        "instrument",
        "scope",
        "quant_value",
        "quant_unit",
        "deadline",
        "implementation_stage",
        "extraction_confidence",
        "funding_source",
        "strength_score",
        "status",
    }
)
POLICY_CLAIM_FIELDS = REGISTERED_POLICY_CLAIM_FIELDS
ALLOWED_OPERATORS = ALLOWED_DSL_OPERATORS


class ContractValidationError(ValueError):
    """Raised when an evidence or proposal object violates its contract."""

    def __init__(self, errors: str | list[str]) -> None:
        self.errors = [errors] if isinstance(errors, str) else list(errors)
        super().__init__("; ".join(self.errors))


def _jsonable(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(item) for item in value]
    return value


def canonical_json(value: Any) -> str:
    """Return deterministic JSON used for content identity."""
    return json.dumps(
        _jsonable(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def content_digest(value: Any, *, exclude: frozenset[str] = frozenset()) -> str:
    """Return a SHA-256 digest for a JSON-compatible record."""
    if isinstance(value, Mapping):
        value = {key: item for key, item in value.items() if key not in exclude}
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _is_nonempty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        try:
            return datetime.combine(date.fromisoformat(raw), datetime.min.time())
        except ValueError:
            return None


def _timestamp_error(name: str, value: Any) -> str | None:
    return None if _timestamp(value) is not None else f"{name} must be an ISO date or datetime"


def _evidence_errors(spans: Any, name: str = "evidence_spans") -> list[str]:
    errors: list[str] = []
    if not isinstance(spans, (list, tuple)):
        return [f"{name} must be a non-empty list"]
    for index, span in enumerate(spans):
        if isinstance(span, str):
            if not span.strip():
                errors.append(f"{name}[{index}] text must not be empty")
            continue
        if not isinstance(span, Mapping):
            errors.append(f"{name}[{index}] must be a string or object")
            continue
        text = span.get("text") or span.get("quote")
        if not _is_nonempty_string(text):
            errors.append(f"{name}[{index}] must include non-empty text")
        start = span.get("start")
        end = span.get("end")
        if start is not None and (not isinstance(start, int) or start < 0):
            errors.append(f"{name}[{index}].start must be a non-negative integer")
        if end is not None and (not isinstance(end, int) or end < 0):
            errors.append(f"{name}[{index}].end must be a non-negative integer")
        if isinstance(start, int) and isinstance(end, int) and end < start:
            errors.append(f"{name}[{index}].end must not be before start")
    if not spans:
        errors.append(f"{name} must not be empty")
    return errors


def _field_reference(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    for prefix in ("claim.", "policy_claim.", "policy_claims."):
        if value.startswith(prefix):
            value = value[len(prefix) :]
            break
    return value if value in REGISTERED_POLICY_CLAIM_FIELDS else None


def _references(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return list(value)
    return [value]


def _dsl_errors(spec: Any, name: str = "operator_spec") -> list[str]:
    """Validate a small declarative operator tree without executing it."""
    errors: list[str] = []
    if not isinstance(spec, Mapping):
        return [f"{name} must be an object using the restricted DSL"]
    forbidden_keys = {"code", "python", "source_code", "exec", "eval", "lambda"}
    for key in spec:
        if str(key).lower() in forbidden_keys:
            errors.append(f"{name} cannot contain executable field {key!r}")

    op = spec.get("operator", spec.get("op", spec.get("name")))
    if not isinstance(op, str) or op not in ALLOWED_DSL_OPERATORS:
        errors.append(f"{name}.operator must be one of {sorted(ALLOWED_DSL_OPERATORS)}")

    refs = spec.get("inputs", spec.get("input", spec.get("field")))
    if refs is None and isinstance(spec.get("args"), (list, tuple)):
        # In the compact form args may contain numeric parameters.  Every
        # string argument is still a field reference and is checked.
        refs = [item for item in spec["args"] if isinstance(item, str)]
    if refs is not None:
        for index, ref in enumerate(_references(refs)):
            if _field_reference(ref) is None:
                errors.append(f"{name}.inputs[{index}] is not a registered policy claim field")

    args = spec.get("args")
    if isinstance(args, Mapping):
        for key, value in args.items():
            if isinstance(value, Mapping) and any(
                marker in value for marker in ("operator", "op", "name")
            ):
                errors.extend(_dsl_errors(value, f"{name}.args.{key}"))
            elif str(key).lower() in forbidden_keys:
                errors.append(f"{name}.args cannot contain executable field {key!r}")
    elif isinstance(args, (list, tuple)):
        for index, value in enumerate(args):
            if isinstance(value, Mapping):
                if "field" in value and _field_reference(value.get("field")) is None:
                    errors.append(f"{name}.args[{index}].field is not a registered policy claim field")
                elif any(marker in value for marker in ("operator", "op", "name")):
                    errors.extend(_dsl_errors(value, f"{name}.args[{index}]"))

    # Nested nodes are optional, but if supplied they are still DSL nodes.
    for key in ("operand", "operands", "children", "terms", "expression"):
        nested = spec.get(key)
        if nested is None:
            continue
        if key == "expression":
            # Expressions are deliberately not part of the first version.
            errors.append(f"{name}.expression is not allowed; use operator/input nodes")
            continue
        nodes = nested if isinstance(nested, (list, tuple)) else [nested]
        for index, node in enumerate(nodes):
            errors.extend(_dsl_errors(node, f"{name}.{key}[{index}]"))

    for key, value in spec.items():
        if isinstance(value, str) and any(
            marker in value for marker in ("import ", "def ", "lambda ", "__")
        ):
            errors.append(f"{name}.{key} contains executable Python-like text")
    return errors


@dataclass(frozen=True)
class PolicyDocument:
    doc_id: str
    issuer: str
    document_type: str
    document_status: str
    published_at: str | date | datetime
    available_at: str | date | datetime
    effective_from: str | date | datetime
    content_hash: str
    source_ref: str
    retrieved_at: str | date | datetime
    effective_to: str | date | datetime | None = None
    schema_version: int = SCHEMA_VERSION

    def validation_errors(self) -> list[str]:
        errors: list[str] = []
        for name in ("doc_id", "issuer", "document_type", "document_status", "content_hash", "source_ref"):
            if not _is_nonempty_string(getattr(self, name)):
                errors.append(f"{name} must be a non-empty string")
        for name in ("published_at", "available_at", "effective_from", "retrieved_at"):
            error = _timestamp_error(name, getattr(self, name))
            if error:
                errors.append(error)
        if self.effective_to is not None:
            error = _timestamp_error("effective_to", self.effective_to)
            if error:
                errors.append(error)
        start = _timestamp(self.effective_from)
        end = _timestamp(self.effective_to)
        if start is not None and end is not None and end < start:
            errors.append("effective_to must not be before effective_from")
        if self.schema_version != SCHEMA_VERSION:
            errors.append(f"schema_version must be {SCHEMA_VERSION}")
        return errors

    def validate(self) -> None:
        errors = self.validation_errors()
        if errors:
            raise ContractValidationError(errors)

    def to_dict(self) -> dict[str, Any]:
        return _jsonable({
            "schema_version": self.schema_version,
            "doc_id": self.doc_id,
            "issuer": self.issuer,
            "document_type": self.document_type,
            "document_status": self.document_status,
            "published_at": self.published_at,
            "available_at": self.available_at,
            "effective_from": self.effective_from,
            "effective_to": self.effective_to,
            "content_hash": self.content_hash,
            "source_ref": self.source_ref,
            "retrieved_at": self.retrieved_at,
        })

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "PolicyDocument":
        if not isinstance(value, Mapping):
            raise ContractValidationError("PolicyDocument must be an object")
        try:
            document = cls(**{key: value[key] for key in (
                "doc_id", "issuer", "document_type", "document_status", "published_at",
                "available_at", "effective_from", "content_hash", "source_ref", "retrieved_at",
            )}, effective_to=value.get("effective_to"), schema_version=value.get("schema_version", SCHEMA_VERSION))
        except (KeyError, TypeError) as exc:
            raise ContractValidationError(f"invalid PolicyDocument fields: {exc}") from exc
        document.validate()
        return document


@dataclass(frozen=True)
class PolicyClaim:
    claim_id: str
    doc_id: str
    target_type: str
    target_id: str | None
    target_raw: str
    target_status: str
    action: str
    direction: str | int
    instrument: str
    scope: str
    quant_value: float | int | None
    quant_unit: str | None
    deadline: str | date | datetime | None
    implementation_stage: str
    strength_score: float | None = None
    funding_source: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)
    evidence_spans: tuple[Any, ...] = ()
    extraction_confidence: float = 0.0
    extractor_version: str = ""
    cluster_id: str | None = None
    cluster_version: str | None = None
    status: str = "ambiguous"
    schema_version: int = SCHEMA_VERSION

    def validation_errors(self) -> list[str]:
        errors: list[str] = []
        for name in (
            "claim_id", "doc_id", "target_type", "target_raw", "action", "instrument",
            "scope", "implementation_stage", "extractor_version",
        ):
            if not _is_nonempty_string(getattr(self, name)):
                errors.append(f"{name} must be a non-empty string")
        if self.target_status not in TARGET_STATUSES:
            errors.append(f"target_status must be one of {sorted(TARGET_STATUSES)}")
        if self.target_status == "normalized" and not _is_nonempty_string(self.target_id):
            errors.append("normalized target must have target_id")
        if self.status not in POLICY_CLAIM_STATUSES:
            errors.append(f"status must be one of {sorted(POLICY_CLAIM_STATUSES)}")
        if self.direction not in {-1, 0, 1, "positive", "negative", "neutral", "mixed", "unknown"}:
            errors.append("direction must be -1/0/1 or a supported direction label")
        if self.quant_value is not None and (
            isinstance(self.quant_value, bool) or not isinstance(self.quant_value, (int, float))
        ):
            errors.append("quant_value must be numeric or null")
        if self.quant_value is not None and not _is_nonempty_string(self.quant_unit):
            errors.append("quant_unit is required when quant_value is present")
        if self.strength_score is not None and (
            isinstance(self.strength_score, bool)
            or not isinstance(self.strength_score, (int, float))
            or not 0 <= float(self.strength_score) <= 10
        ):
            errors.append("strength_score must be a number between 0 and 10 or null")
        if self.deadline is not None and _timestamp(self.deadline) is None:
            errors.append("deadline must be an ISO date or datetime")
        if not isinstance(self.attributes, Mapping):
            errors.append("attributes must be an object")
        if not isinstance(self.extraction_confidence, (int, float)) or isinstance(self.extraction_confidence, bool):
            errors.append("extraction_confidence must be numeric")
        elif not 0 <= float(self.extraction_confidence) <= 1:
            errors.append("extraction_confidence must be between 0 and 1")
        if self.evidence_spans:
            errors.extend(_evidence_errors(self.evidence_spans))
        if self.status == "observed" and not self.evidence_spans:
            errors.append("observed claims must include original-text evidence_spans")
        if self.schema_version != SCHEMA_VERSION:
            errors.append(f"schema_version must be {SCHEMA_VERSION}")
        return errors

    def validate(self) -> None:
        errors = self.validation_errors()
        if errors:
            raise ContractValidationError(errors)

    def to_dict(self) -> dict[str, Any]:
        return _jsonable({
            "schema_version": self.schema_version,
            "claim_id": self.claim_id,
            "doc_id": self.doc_id,
            "target_type": self.target_type,
            "target_id": self.target_id,
            "target_raw": self.target_raw,
            "target_status": self.target_status,
            "action": self.action,
            "direction": self.direction,
            "instrument": self.instrument,
            "scope": self.scope,
            "quant_value": self.quant_value,
            "quant_unit": self.quant_unit,
            "deadline": self.deadline,
            "implementation_stage": self.implementation_stage,
            "strength_score": self.strength_score,
            "funding_source": self.funding_source,
            "attributes": self.attributes,
            "evidence_spans": list(self.evidence_spans),
            "extraction_confidence": self.extraction_confidence,
            "extractor_version": self.extractor_version,
            "cluster_id": self.cluster_id,
            "cluster_version": self.cluster_version,
            "status": self.status,
        })

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "PolicyClaim":
        if not isinstance(value, Mapping):
            raise ContractValidationError("PolicyClaim must be an object")
        try:
            claim = cls(
                **{key: value[key] for key in (
                    "claim_id", "doc_id", "target_type", "target_id", "target_raw",
                    "target_status", "action", "direction", "instrument", "scope",
                    "quant_value", "quant_unit", "deadline", "implementation_stage",
                )},
                funding_source=value.get("funding_source"),
                strength_score=value.get("strength_score"),
                attributes=dict(value.get("attributes") or {}),
                evidence_spans=tuple(value.get("evidence_spans") or ()),
                extraction_confidence=value.get("extraction_confidence", 0.0),
                extractor_version=value.get("extractor_version", ""),
                cluster_id=value.get("cluster_id"),
                cluster_version=value.get("cluster_version"),
                status=value.get("status", "ambiguous"),
                schema_version=value.get("schema_version", SCHEMA_VERSION),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ContractValidationError(f"invalid PolicyClaim fields: {exc}") from exc
        claim.validate()
        return claim


@dataclass(frozen=True)
class FactorProposal:
    proposal_id: str
    factor_name: str
    version: int
    domain: str
    family: str
    entity_level: str
    inputs: tuple[str, ...] | list[str]
    operator_spec: dict[str, Any]
    parameters: dict[str, Any]
    target_selector: dict[str, Any]
    availability_rule: dict[str, Any]
    expected_direction: int | None
    origin: str
    conversation_ref: str | None
    claim_refs: tuple[str, ...] | list[str]
    rationale: str
    model_version: str | None
    prompt_version: str | None
    status: str = "research_candidate"
    research_hypothesis: bool = False
    schema_version: int = SCHEMA_VERSION

    def validation_errors(self, *, for_submission: bool = False) -> list[str]:
        errors: list[str] = []
        for name in ("proposal_id", "factor_name", "domain", "family", "entity_level", "rationale"):
            if not _is_nonempty_string(getattr(self, name)):
                errors.append(f"{name} must be a non-empty string")
        if not isinstance(self.version, int) or isinstance(self.version, bool) or self.version < 1:
            errors.append("version must be a positive integer")
        if self.origin not in PROPOSAL_ORIGINS:
            errors.append(f"origin must be one of {sorted(PROPOSAL_ORIGINS)}")
        if self.status not in PROPOSAL_STATUSES:
            errors.append(f"status must be one of {sorted(PROPOSAL_STATUSES)}")
        if for_submission and self.status not in SUBMISSION_STATUSES:
            errors.append("API submissions may only use research_candidate, rejected, or retired status")
        if not isinstance(self.inputs, (list, tuple)) or not self.inputs:
            errors.append("inputs must be a non-empty list of registered policy claim fields")
        else:
            for index, value in enumerate(self.inputs):
                if _field_reference(value) is None:
                    errors.append(f"inputs[{index}] is not a registered policy claim field")
        errors.extend(_dsl_errors(self.operator_spec))
        if not isinstance(self.parameters, Mapping):
            errors.append("parameters must be an object")
        if not isinstance(self.target_selector, Mapping):
            errors.append("target_selector must be an object")
        if not isinstance(self.availability_rule, Mapping):
            errors.append("availability_rule must be an object")
        if self.expected_direction not in {-1, 0, 1, None}:
            errors.append("expected_direction must be -1, 0, 1, or null")
        if not isinstance(self.claim_refs, (list, tuple)):
            errors.append("claim_refs must be a list")
        else:
            for index, value in enumerate(self.claim_refs):
                if not _is_nonempty_string(value):
                    errors.append(f"claim_refs[{index}] must be a non-empty string")
        if self.origin == "llm_conversation" and not _is_nonempty_string(self.conversation_ref):
            errors.append("llm_conversation proposals require conversation_ref")
        if self.origin == "llm_document" and not self.claim_refs:
            errors.append("llm_document proposals require claim_refs bound to evidence")
        if not self.claim_refs and not self.research_hypothesis:
            errors.append("proposals without claim_refs must explicitly set research_hypothesis=true")
        if self.research_hypothesis and self.status != "research_candidate":
            errors.append("research hypotheses must remain research_candidate")
        if self.schema_version != SCHEMA_VERSION:
            errors.append(f"schema_version must be {SCHEMA_VERSION}")
        return errors

    def validate(self, *, for_submission: bool = False) -> None:
        errors = self.validation_errors(for_submission=for_submission)
        if errors:
            raise ContractValidationError(errors)

    def to_dict(self, *, include_content_hash: bool = False) -> dict[str, Any]:
        result = _jsonable({
            "schema_version": self.schema_version,
            "proposal_id": self.proposal_id,
            "factor_name": self.factor_name,
            "version": self.version,
            "domain": self.domain,
            "family": self.family,
            "entity_level": self.entity_level,
            "inputs": list(self.inputs),
            "operator_spec": self.operator_spec,
            "parameters": self.parameters,
            "target_selector": self.target_selector,
            "availability_rule": self.availability_rule,
            "expected_direction": self.expected_direction,
            "origin": self.origin,
            "conversation_ref": self.conversation_ref,
            "claim_refs": list(self.claim_refs),
            "rationale": self.rationale,
            "model_version": self.model_version,
            "prompt_version": self.prompt_version,
            "status": self.status,
            "research_hypothesis": self.research_hypothesis,
        })
        if include_content_hash:
            result["content_hash"] = content_digest(result)
        return result

    @property
    def content_hash(self) -> str:
        return content_digest(self.to_dict())

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "FactorProposal":
        if not isinstance(value, Mapping):
            raise ContractValidationError("FactorProposal must be an object")
        try:
            proposal = cls(
                **{key: value[key] for key in (
                    "proposal_id", "factor_name", "version", "domain", "family",
                    "entity_level", "inputs", "operator_spec", "parameters",
                    "target_selector", "availability_rule", "expected_direction",
                    "origin", "conversation_ref", "claim_refs", "rationale",
                    "model_version", "prompt_version",
                )},
                status=value.get("status", "research_candidate"),
                research_hypothesis=bool(value.get("research_hypothesis", False)),
                schema_version=value.get("schema_version", SCHEMA_VERSION),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ContractValidationError(f"invalid FactorProposal fields: {exc}") from exc
        proposal.validate()
        return proposal


def validate_policy_document(document: PolicyDocument | Mapping[str, Any]) -> PolicyDocument:
    """Validate and return a :class:`PolicyDocument`."""
    value = document if isinstance(document, PolicyDocument) else PolicyDocument.from_dict(document)
    value.validate()
    return value


def validate_policy_claim(claim: PolicyClaim | Mapping[str, Any]) -> PolicyClaim:
    """Validate and return a :class:`PolicyClaim`."""
    value = claim if isinstance(claim, PolicyClaim) else PolicyClaim.from_dict(claim)
    value.validate()
    return value


def validate_factor_proposal(
    proposal: FactorProposal | Mapping[str, Any],
    *,
    for_submission: bool = False,
) -> FactorProposal:
    """Validate and return a :class:`FactorProposal`."""
    value = proposal if isinstance(proposal, FactorProposal) else FactorProposal.from_dict(proposal)
    value.validate(for_submission=for_submission)
    return value


def claim_field_reference(value: str) -> str:
    """Normalize a DSL field reference or raise a contract error."""
    field_name = _field_reference(value)
    if field_name is None:
        raise ContractValidationError(f"unknown policy claim field: {value!r}")
    return field_name


def claim_can_enter_fund_mapping(claim: PolicyClaim | Mapping[str, Any]) -> bool:
    """Return whether a claim has enough normalized evidence for fund mapping.

    Temporary/ambiguous targets remain valid research records, but semantic
    clustering or a raw target string can never authorize a fund mapping.
    """
    value = claim if isinstance(claim, PolicyClaim) else PolicyClaim.from_dict(claim)
    value.validate()
    return value.status == "observed" and value.target_status == "normalized" and bool(value.target_id)


is_fund_mapping_eligible = claim_can_enter_fund_mapping
