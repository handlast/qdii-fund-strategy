"""Organize policy-probe records into a research-only review queue.

This module does not promote claims, create signals, or write factor artifacts.
It only makes the existing probe output easier to review deterministically.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from core.official_policy_probe import PROBE_MANIFEST


TRIAGE_SCHEMA_VERSION = 1
TRIAGE_VERSION = "official-policy-probe-triage-v1"
TRIAGE_MANIFEST = PROBE_MANIFEST.with_name(
    f"{PROBE_MANIFEST.stem}.review_queue.v1.jsonl"
)


class TriageError(RuntimeError):
    """Raised when a probe review queue cannot be built safely."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise TriageError(f"probe manifest does not exist: {path}")
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise TriageError(f"invalid probe JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise TriageError(f"probe record at {path}:{line_number} must be an object")
        records.append(value)
    return records


def _forbidden_output(path: Path) -> bool:
    parts = {part.lower() for part in path.parts}
    return (
        "research_probe" not in parts
        or ("factor" in parts and "daily" in parts)
        or bool({"factor_proposals", "signals", "backtest", "selection"} & parts)
    )


def _triage_record_id(source_record_id: str) -> str:
    identity = f"{TRIAGE_VERSION}\x1f{source_record_id}"
    return "triage:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _claim_summaries(claims: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for claim in claims:
        summaries.append(
            {
                "claim_id": claim.get("claim_id"),
                "target_raw": claim.get("target_raw"),
                "target_status": claim.get("target_status"),
                "target_id": claim.get("target_id"),
                "status": claim.get("status"),
                "action": claim.get("action"),
                "direction": claim.get("direction"),
                "instrument": claim.get("instrument"),
                "scope": claim.get("scope"),
                "quant_value": claim.get("quant_value"),
                "quant_unit": claim.get("quant_unit"),
                "deadline": claim.get("deadline"),
                "implementation_stage": claim.get("implementation_stage"),
                "explicitness": claim.get("explicitness"),
                "evidence_span_count": len(claim.get("evidence_spans") or []),
            }
        )
    return summaries


def _reason_and_lane(
    record: Mapping[str, Any],
    claims: list[Mapping[str, Any]],
) -> tuple[list[str], str, str]:
    reasons: list[str] = []
    if record.get("status") != "completed":
        reasons.append("processing_failure")
    else:
        if int(record.get("evidence_mismatch_count", 0)) > 0:
            reasons.append("evidence_binding_review")
        if record.get("validation_errors"):
            reasons.append("claim_contract_review")
        if claims and any(
            claim.get("target_status") != "normalized" or not claim.get("target_id")
            for claim in claims
        ):
            reasons.append("target_normalization_review")
        if not claims:
            reasons.append("empty_claim_set_review")

    if not reasons:
        reasons.append("semantic_review")

    priority = (
        "processing_failure",
        "evidence_binding_review",
        "claim_contract_review",
        "target_normalization_review",
        "empty_claim_set_review",
        "semantic_review",
    )
    primary = next(reason for reason in priority if reason in reasons)
    next_actions = {
        "processing_failure": "manual_retry_same_fixed_model",
        "evidence_binding_review": "review_exact_original_evidence",
        "claim_contract_review": "review_or_reprompt_claim_fields",
        "target_normalization_review": "map_target_to_registered_taxonomy",
        "empty_claim_set_review": "confirm_no_policy_claim_or_reprocess",
        "semantic_review": "human_semantic_review_before_signal",
    }
    return reasons, primary, next_actions[primary]


def _signal_promotion_eligible(record: Mapping[str, Any], claims: list[Mapping[str, Any]]) -> bool:
    """Check strict research eligibility without creating a signal."""

    return bool(
        record.get("status") == "completed"
        and record.get("json_parse_ok") is True
        and record.get("validation_ok") is True
        and int(record.get("evidence_mismatch_count", 0)) == 0
        and record.get("research_only") is True
        and record.get("production_allowed") is False
        and record.get("policy_signal_created") is not True
        and record.get("factor_proposal_created") is not True
        and claims
        and all(
            claim.get("status") == "observed"
            and claim.get("target_status") == "normalized"
            and bool(claim.get("target_id"))
            for claim in claims
        )
    )


def organize_probe_records(records: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Return a deterministic, document-level research review queue."""

    queue: list[dict[str, Any]] = []
    seen_record_ids: set[str] = set()
    for raw in records:
        if not isinstance(raw, Mapping):
            raise TriageError("probe record must be an object")
        record = dict(raw)
        source_record_id = str(record.get("record_id", "")).strip()
        if not source_record_id:
            raise TriageError("probe record_id is required")
        if source_record_id in seen_record_ids:
            raise TriageError(f"duplicate source record_id: {source_record_id}")
        seen_record_ids.add(source_record_id)
        raw_claims = record.get("claims") or []
        claims = [claim for claim in raw_claims if isinstance(claim, Mapping)]
        reasons, primary_lane, next_action = _reason_and_lane(record, claims)
        eligible = _signal_promotion_eligible(record, claims)
        status_counts = Counter(str(claim.get("status")) for claim in claims)
        target_counts = Counter(str(claim.get("target_status")) for claim in claims)
        queue.append(
            {
                "schema_version": TRIAGE_SCHEMA_VERSION,
                "triage_version": TRIAGE_VERSION,
                "triage_record_id": _triage_record_id(source_record_id),
                "source_record_id": source_record_id,
                "candidate_id": record.get("candidate_id"),
                "snapshot_id": record.get("snapshot_id"),
                "body_hash": record.get("body_hash"),
                "document_url": record.get("document_url"),
                "document": record.get("document"),
                "published_at": record.get("published_at"),
                "available_at": record.get("available_at"),
                "available_at_source": record.get("available_at_source"),
                "effective_from": record.get("effective_from"),
                "effective_from_source": record.get("effective_from_source"),
                "provider": record.get("provider"),
                "model": record.get("model"),
                "prompt_version": record.get("prompt_version"),
                "status": record.get("status"),
                "review_reasons": reasons,
                "primary_lane": primary_lane,
                "next_action": next_action,
                "signal_promotion_eligible": eligible,
                "policy_signal_created": False,
                "factor_proposal_created": False,
                "production_allowed": False,
                "raw_claim_count": int(record.get("raw_claim_count", 0)),
                "claim_count": len(claims),
                "claim_status_counts": dict(sorted(status_counts.items())),
                "target_status_counts": dict(sorted(target_counts.items())),
                "evidence_mismatch_count": int(record.get("evidence_mismatch_count", 0)),
                "validation_errors": list(record.get("validation_errors") or []),
                "failure_reason": record.get("failure_reason"),
                "claim_summaries": _claim_summaries(claims),
                "research_only": True,
            }
        )
    return sorted(queue, key=lambda item: (str(item.get("published_at") or ""), str(item["candidate_id"])))


def summarize_triage(queue: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Summarize the review queue without changing promotion state."""

    records = [dict(item) for item in queue]
    return {
        "schema_version": TRIAGE_SCHEMA_VERSION,
        "triage_version": TRIAGE_VERSION,
        "record_count": len(records),
        "primary_lane_counts": dict(
            sorted(Counter(str(item.get("primary_lane")) for item in records).items())
        ),
        "reason_counts": dict(
            sorted(
                Counter(
                    reason
                    for item in records
                    for reason in item.get("review_reasons", [])
                ).items()
            )
        ),
        "signal_promotion_eligible_count": sum(
            bool(item.get("signal_promotion_eligible")) for item in records
        ),
        "policy_signal_created_count": sum(bool(item.get("policy_signal_created")) for item in records),
        "factor_proposal_created_count": sum(bool(item.get("factor_proposal_created")) for item in records),
        "production_allowed_count": sum(bool(item.get("production_allowed")) for item in records),
        "research_only": all(item.get("research_only") is True for item in records),
    }


def write_triage_manifest(
    input_path: Path | str,
    output_path: Path | str = TRIAGE_MANIFEST,
) -> tuple[dict[str, Any], bool]:
    """Write an idempotent research-only queue; refuse formal output paths."""

    output = Path(output_path)
    if _forbidden_output(output):
        raise TriageError(f"triage output is outside the research-only lane: {output}")
    queue = organize_probe_records(_read_jsonl(Path(input_path)))
    payload = "".join(_canonical(item) + "\n" for item in queue)
    if output.exists():
        if output.read_text(encoding="utf-8") != payload:
            raise TriageError(f"triage output conflict: {output}")
        created = False
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(payload, encoding="utf-8", newline="\n")
        created = True
    return summarize_triage(queue), created
