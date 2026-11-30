"""Auditable GP candidate review and research registration.

The GP runner is allowed to discover expressions, but discovery is not
promotion.  This module keeps those two states separate and makes the
evidence needed for a human review explicit.

The output of this module is research metadata only.  It never changes the
formal Gate or grants production permission.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from core.gp_parser import extract_factor_names


PROMOTION_SCHEMA = "gp_factor_promotion_v1"
REGISTRY_SCHEMA = "gp_research_registry_v1"
PENDING = "pending"
APPROVED = "approved"
REJECTED = "rejected"


def _canonical_expression(expression: object) -> str:
    return " ".join(str(expression or "").split())


def stable_candidate_id(expression: object) -> str:
    """Return a deterministic ID; rerunning GP must not renumber factors."""

    canonical = _canonical_expression(expression)
    if not canonical:
        raise ValueError("GP expression must not be empty")
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    return f"gp_{digest}"


def artifact_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _finite(value: object) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) else None


def _run_parts(payload: Mapping[str, Any]) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
    result = payload.get("result")
    if isinstance(result, Mapping):
        return payload, result
    # gp_factor_mine's legacy artifact stores candidates under ``results``.
    return payload, payload


def _expression_rows(payload: Mapping[str, Any], result: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    rows = result.get("top_expressions")
    if isinstance(rows, list):
        return [row for row in rows if isinstance(row, Mapping)]
    rows = result.get("results")
    if isinstance(rows, list):
        return [row for row in rows if isinstance(row, Mapping)]
    return []


def _source_factors(expression: str, result: Mapping[str, Any]) -> list[str]:
    try:
        names = extract_factor_names(expression)
    except (TypeError, ValueError):
        names = []
    if names:
        return names
    fallback = result.get("factor_names", [])
    if isinstance(fallback, list):
        return sorted({str(value) for value in fallback if str(value).strip()})
    return []


def _ics(row: Mapping[str, Any]) -> list[float]:
    raw = row.get("ics")
    if not isinstance(raw, list):
        return []
    return [value for value in (_finite(item) for item in raw) if value is not None]


def _screen_candidate(
    row: Mapping[str, Any],
    *,
    result: Mapping[str, Any],
    min_oos_windows: int,
    min_abs_oos_ic: float,
    min_positive_pct: float,
    max_complexity: int,
) -> tuple[str, list[str], dict[str, Any]]:
    expression = _canonical_expression(row.get("expression"))
    ics = _ics(row)
    avg_oos = _finite(row.get("avg_oos_ic"))
    if avg_oos is None:
        avg_oos = 0.0
    complexity = int(row.get("complexity") or expression.count("("))
    direction = 1 if avg_oos >= 0 else -1
    positive_pct = (
        sum(value * direction > 0 for value in ics) / len(ics)
        if ics else 0.0
    )
    windows = len(ics)
    reasons: list[str] = []
    if not expression:
        reasons.append("empty_expression")
    if windows < min_oos_windows:
        reasons.append("oos_windows_below_minimum")
    if abs(avg_oos) < min_abs_oos_ic:
        reasons.append("oos_ic_below_minimum")
    if positive_pct < min_positive_pct:
        reasons.append("oos_positive_ratio_below_minimum")
    if complexity > max_complexity:
        reasons.append("expression_too_complex")
    # A GP artifact without an explicit OOS series is an in-sample result,
    # even if it contains a multi-method IC summary.
    if not ics:
        reasons.append("oos_evidence_missing")
    status = "pass" if not reasons else "blocked"
    stats = {
        "avg_oos_ic": round(avg_oos, 6),
        "oos_windows": windows,
        "oos_positive_pct": round(positive_pct, 6),
        "direction": direction,
        "complexity": complexity,
        "train_fitness": _finite(row.get("avg_train_fitness")) or 0.0,
        "oos_decay": _finite(row.get("oos_decay")) or 0.0,
        "ics": [round(value, 6) for value in ics],
        "source_factors": _source_factors(expression, result),
    }
    return status, reasons, stats


def build_review_manifest(
    payload: Mapping[str, Any],
    *,
    source_path: Path | None = None,
    min_oos_windows: int = 3,
    min_abs_oos_ic: float = 0.01,
    min_positive_pct: float = 0.5,
    max_complexity: int = 12,
) -> dict[str, Any]:
    """Convert one GP artifact into a human-reviewable candidate manifest."""

    if not isinstance(payload, Mapping):
        raise ValueError("GP artifact must be a JSON object")
    root, result = _run_parts(payload)
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in _expression_rows(payload, result):
        expression = _canonical_expression(row.get("expression"))
        if not expression:
            continue
        candidate_id = stable_candidate_id(expression)
        if candidate_id in seen:
            continue
        seen.add(candidate_id)
        screen_status, reasons, stats = _screen_candidate(
            row,
            result=result,
            min_oos_windows=min_oos_windows,
            min_abs_oos_ic=min_abs_oos_ic,
            min_positive_pct=min_positive_pct,
            max_complexity=max_complexity,
        )
        direction = int(stats["direction"])
        candidates.append({
            "candidate_id": candidate_id,
            "name": candidate_id,
            "expression": expression,
            "direction": direction,
            "screen_status": screen_status,
            "screen_reasons": reasons,
            "decision": PENDING,
            "approved_by": "",
            "approved_at": "",
            "decision_note": "",
            **stats,
        })

    source = {
        "path": str(source_path) if source_path else "",
        "sha256": artifact_sha256(source_path) if source_path and source_path.exists() else "",
    }
    params = root.get("params")
    return {
        "schema": PROMOTION_SCHEMA,
        "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source_artifact": source,
        "run_params": dict(params) if isinstance(params, Mapping) else {},
        "candidate_count": len(candidates),
        "candidates": candidates,
        "screen": {
            "min_oos_windows": min_oos_windows,
            "min_abs_oos_ic": min_abs_oos_ic,
            "min_positive_pct": min_positive_pct,
            "max_complexity": max_complexity,
        },
        "status": "pending_review",
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
    }


def validate_review_manifest(
    manifest: Mapping[str, Any], *, source_path: Path | None = None
) -> list[str]:
    """Return all contract violations; an empty list means structurally valid."""

    errors: list[str] = []
    if manifest.get("schema") != PROMOTION_SCHEMA:
        errors.append("invalid_schema")
    if manifest.get("research_only") is not True:
        errors.append("research_only_required")
    if manifest.get("production_allowed") is not False:
        errors.append("production_must_remain_disabled")
    if manifest.get("gate_unlock") is not False:
        errors.append("gate_unlock_must_remain_false")
    candidates = manifest.get("candidates")
    if not isinstance(candidates, list):
        return [*errors, "candidates_must_be_list"]
    seen: set[str] = set()
    for candidate in candidates:
        if not isinstance(candidate, Mapping):
            errors.append("candidate_must_be_object")
            continue
        candidate_id = str(candidate.get("candidate_id") or "")
        if not candidate_id or candidate_id in seen:
            errors.append("duplicate_or_missing_candidate_id")
        seen.add(candidate_id)
        expression = _canonical_expression(candidate.get("expression"))
        if candidate_id:
            try:
                expected_id = stable_candidate_id(expression)
            except ValueError:
                expected_id = ""
            if candidate_id != expected_id:
                errors.append(f"candidate_id_mismatch:{candidate_id}")
        decision = candidate.get("decision")
        if decision not in {PENDING, APPROVED, REJECTED}:
            errors.append(f"invalid_decision:{candidate_id}")
        if decision == APPROVED:
            for field in ("approved_by", "approved_at", "decision_note"):
                if not str(candidate.get(field) or "").strip():
                    errors.append(f"approved_field_missing:{candidate_id}:{field}")
            if candidate.get("screen_status") != "pass":
                errors.append(f"blocked_candidate_approved:{candidate_id}")
    source = manifest.get("source_artifact")
    if not isinstance(source, Mapping):
        errors.append("source_artifact_missing")
    elif source_path and source_path.exists() and source.get("sha256") != artifact_sha256(source_path):
        errors.append("source_artifact_hash_mismatch")
    return errors


def build_research_registry(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Build a research registry from explicitly approved candidates only."""

    errors = validate_review_manifest(manifest)
    if errors:
        raise ValueError("invalid review manifest: " + ", ".join(errors))
    factors = []
    source = manifest.get("source_artifact", {})
    for candidate in manifest["candidates"]:
        if candidate.get("decision") != APPROVED:
            continue
        factors.append({
            "name": candidate["name"],
            "expression": candidate["expression"],
            "direction": int(candidate["direction"]),
            "oos_ic": candidate["avg_oos_ic"],
            "oos_windows": candidate["oos_windows"],
            "oos_positive_pct": candidate["oos_positive_pct"],
            "source_factors": candidate["source_factors"],
            "candidate_id": candidate["candidate_id"],
            "source_artifact": source.get("path", ""),
            "source_artifact_sha256": source.get("sha256", ""),
            "research_approved": True,
            "approved_by": candidate["approved_by"],
            "approved_at": candidate["approved_at"],
            "decision_note": candidate["decision_note"],
            "lifecycle": "candidate",
            "validation_status": "validated",
            "oos_validation_status": "validated",
            "selection_status": "research_only",
            "version_frozen": False,
            "selection_eligible": False,
        })
    return {
        "schema": REGISTRY_SCHEMA,
        "updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source_review_schema": PROMOTION_SCHEMA,
        "source_review_created_at": manifest.get("created_at", ""),
        "count": len(factors),
        "factors": factors,
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
    }
