"""Build a research-only event panel for official policy claims.

This is the construction layer only.  It joins the clean policy records with
strict target-only mappings, splits a claim's signed strength across direct
target matches, and deduplicates by document/target/date.  It does not load
returns, calculate IC/OOS, register a factor, or change any source artifact.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.policy_persistence import (  # noqa: E402
    DEFAULT_POLICY_DATASET_ID,
    POLICY_INPUT_VIEW_TYPE,
    latest_view_path,
    latest_view_paths,
)


POLICY_ROOT = ROOT / "tmp" / "policy_5y_backfill_20260827_r01"
DEFAULT_STORE_ROOT = ROOT / "data" / "research" / "persistent_store"
DEFAULT_CLEAN_FALLBACK = POLICY_ROOT / "red_head_reuse_20260830_r01" / "red_head_clean_403.jsonl"
DEFAULT_NORMALIZATION_FALLBACK = (
    POLICY_ROOT
    / "offline_layers_20260830_r01"
    / "red_head_clean_403.target_only.v2.2.jsonl"
)
DEFAULT_MAPPING_FALLBACK = (
    POLICY_ROOT
    / "target_gap_triage_20260830_r02"
    / "mapping_v3_candidates.target_only.jsonl"
)
DEFAULT_DERIVED_FALLBACK = (
    POLICY_ROOT
    / "offline_layers_20260830_r01"
    / "red_head_clean_403.derived_features.v5.jsonl"
)
DEFAULT_OUTPUT_DIR = POLICY_ROOT / "policy_event_factor_panel_20260830_r02"

_DIRECTION_SIGN = {
    "positive": 1.0,
    "正向": 1.0,
    "negative": -1.0,
    "负向": -1.0,
    "neutral": 0.0,
    "中性": 0.0,
}

# ``snapshot.retrieved_at`` is the time at which this repository fetched an
# old document.  It is not the time at which the document became visible to a
# historical strategy.  Only an explicitly declared historical capture/source
# timestamp with a verification flag and evidence reference may enter a formal
# signal chronology; unknown or unverified sources fail closed.
_HISTORICAL_AVAILABILITY_SOURCES = frozenset(
    {
        "historical_realtime_capture",
        "historical_source_timestamp",
        "official_page_timestamp",
    }
)


class PolicyEventPanelError(RuntimeError):
    """Raised when the event panel cannot be built without guessing."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise PolicyEventPanelError(f"missing JSONL input: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PolicyEventPanelError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise PolicyEventPanelError(f"JSONL row must be an object at {path}:{line_number}")
        rows.append(value)
    return rows


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.write_text(
        "".join(_canonical(dict(row)) + "\n" for row in rows),
        encoding="utf-8",
        newline="\n",
    )


def _safe_output_dir(path: Path) -> bool:
    try:
        path.resolve().relative_to((ROOT / "tmp").resolve())
    except ValueError:
        return False
    return path.name.startswith("policy_event_factor_panel_")


def _input_hashes(paths: Mapping[str, Path]) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for name, path in paths.items():
        if not path.is_file():
            raise PolicyEventPanelError(f"missing panel input: {path}")
        hashes[name] = _sha256(path)
    return hashes


def _default_output_dir(
    base: Path,
    input_paths: Mapping[str, Path],
) -> Path:
    """Avoid replacing an existing panel when its input lineage changes."""

    manifest_path = base / "manifest.json"
    if not manifest_path.is_file():
        return base
    try:
        prior = json.loads(manifest_path.read_text(encoding="utf-8"))
        prior_inputs = prior.get("inputs") or {}
        prior_hashes = {
            name: str(item.get("sha256") or "")
            for name, item in prior_inputs.items()
            if isinstance(item, Mapping)
        }
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyEventPanelError(f"existing panel manifest is unreadable: {manifest_path}") from exc
    current_hashes = _input_hashes(input_paths)
    if prior_hashes == current_hashes:
        return base
    fingerprint = hashlib.sha256(_canonical(current_hashes).encode("utf-8")).hexdigest()[:16]
    return base.with_name(f"{base.name}_{fingerprint}")


def _index_unique(rows: Iterable[Mapping[str, Any]], field: str, label: str) -> dict[str, Mapping[str, Any]]:
    indexed: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        value = str(row.get(field) or "").strip()
        if not value:
            raise PolicyEventPanelError(f"{label} row has no {field}")
        if value in indexed:
            raise PolicyEventPanelError(f"duplicate {label} {field}: {value}")
        indexed[value] = row
    return indexed


def _date_text(value: Any) -> str | None:
    if value in (None, ""):
        return None
    raw = str(value).strip()
    try:
        return date.fromisoformat(raw[:10]).isoformat()
    except ValueError:
        return None


def _record_availability(record: Mapping[str, Any]) -> tuple[str | None, str, str | None]:
    """Return only a historically trustworthy signal timestamp.

    Probe records currently use ``snapshot.retrieved_at`` for ``available_at``.
    That value is deliberately excluded: it describes retrospective
    extraction, not historical public visibility.  A later research lane may
    provide one of the explicit historical sources above together with an
    explicit verification flag and evidence reference.
    """

    timestamps = record.get("document_timestamps")
    timestamps = timestamps if isinstance(timestamps, Mapping) else {}
    value = record.get("available_at") or timestamps.get("available_at")
    source = record.get("available_at_source") or timestamps.get("available_at_source")
    source_text = str(source).strip() if source not in (None, "") else None
    if value in (None, ""):
        return None, "missing", source_text
    if source_text in {"snapshot.retrieved_at", "retrieved_at"}:
        return None, "retrospective_retrieval_only", source_text
    verified = record.get("availability_verified") is True or timestamps.get("availability_verified") is True
    evidence = record.get("availability_evidence") or timestamps.get("availability_evidence")
    if (
        source_text not in _HISTORICAL_AVAILABILITY_SOURCES
        or not verified
        or evidence in (None, "", [], {}, ())
    ):
        return None, "unverified_source", source_text
    return str(value), "historical_timestamp", source_text


def _record_available_at(record: Mapping[str, Any]) -> str | None:
    """Compatibility helper returning only a trusted historical timestamp."""

    return _record_availability(record)[0]


def _availability_summary(statuses: Iterable[str]) -> str:
    values = {str(value) for value in statuses if value}
    if values == {"historical_timestamp"}:
        return "historical_timestamp"
    if values == {"retrospective_retrieval_only"}:
        return "retrospective_retrieval_only"
    if values == {"unverified_source"}:
        return "unverified_source"
    if values == {"missing"} or not values:
        return "missing"
    return "mixed"


def _resolve_input_path(
    store_root: Path,
    logical_name: str,
    fallback: Path,
    *,
    allow_fallback: bool = True,
    dataset_id: str | None = None,
) -> Path:
    resolved = latest_view_path(
        store_root,
        view_type=POLICY_INPUT_VIEW_TYPE,
        logical_name=logical_name,
        dataset_id=dataset_id,
    )
    if resolved is not None:
        return resolved
    if not allow_fallback:
        raise PolicyEventPanelError(
            f"persistent policy input is missing: {logical_name}"
        )
    return fallback


def _record_is_eligible(record: Mapping[str, Any]) -> bool:
    """Check document-level processing state before claim-level admission."""

    if record.get("status") != "completed":
        return False
    if record.get("json_parse_ok", True) is not True:
        return False
    return record.get("research_only") is True and record.get("production_allowed") is False


def _claim_is_eligible(claim: Mapping[str, Any]) -> bool:
    """Admit only an observed claim with at least one bound evidence span."""

    return claim.get("status") == "observed" and bool(claim.get("evidence_spans"))


def _finite_strength(claim: Mapping[str, Any]) -> float | None:
    value = claim.get("strength_score")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) and 0 <= number <= 10 else None


def _signed_strength(claim: Mapping[str, Any]) -> float | None:
    strength = _finite_strength(claim)
    sign = _DIRECTION_SIGN.get(str(claim.get("direction") or "").strip())
    if strength is None or sign is None:
        return None
    return strength * sign


def _direct_target_matches(
    claim: Mapping[str, Any],
    normalization: Mapping[str, Any] | None,
) -> list[Mapping[str, Any]]:
    if normalization is None:
        return []
    if normalization.get("actor_claim") is True or claim.get("target_type") == "actor":
        return []
    matches: list[Mapping[str, Any]] = []
    for match in normalization.get("matched_subsets") or []:
        if not isinstance(match, Mapping):
            continue
        if match.get("match_field") != "target_raw" or match.get("confidence") != "high":
            continue
        if str(match.get("subset_id") or "").strip():
            matches.append(match)
    return matches


def _candidate_key(target_raw: str, match: Mapping[str, Any]) -> tuple[str, str]:
    return target_raw, str(match.get("subset_id") or "").strip()


def _event_id(event_date: str, doc_id: str, subset_id: str) -> str:
    identity = f"policy-event-panel-v1\x1f{event_date}\x1f{doc_id}\x1f{subset_id}"
    return "policy-event:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _daily_id(event_date: str, subset_id: str) -> str:
    identity = f"policy-target-daily-panel-v1\x1f{event_date}\x1f{subset_id}"
    return "policy-target-day:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _append_unique(row: dict[str, Any], field: str, value: Any) -> None:
    if value not in (None, "") and value not in row[field]:
        row[field].append(value)


def _new_event(
    event_date: str,
    record: Mapping[str, Any],
    match: Mapping[str, Any],
) -> dict[str, Any]:
    doc_id = str(record.get("candidate_id") or "").strip()
    subset_id = str(match.get("subset_id") or "").strip()
    if not doc_id or not subset_id:
        raise PolicyEventPanelError("event requires candidate_id and subset_id")
    return {
        "schema_version": 1,
        "event_id": _event_id(event_date, doc_id, subset_id),
        "event_version": "policy-event-panel-v1",
        "event_date": event_date,
        "published_at": event_date,
        "effective_from": [],
        "signal_available_at": [],
        "signal_availability_statuses": [],
        "signal_availability_sources": [],
        "doc_id": doc_id,
        "document_url": record.get("document_url"),
        "subset_id": subset_id,
        "subset_name": match.get("name"),
        "target_raw_values": [],
        "sw_industry": list(match.get("sw_industry") or []),
        "sw_secondary": list(match.get("sw_secondary") or []),
        "concepts": list(match.get("concepts") or []),
        "ths_candidates": [],
        "claim_ids": [],
        "source_record_ids": [],
        "source_manifests": [],
        "evidence_span_count": 0,
        "claim_relation_count": 0,
        "scored_claim_relation_count": 0,
        "signed_strength_sum": 0.0,
        "policy_delta_sum": 0.0,
        "policy_delta_claim_relation_count": 0,
        "candidate_intensity": None,
        "candidate_delta": None,
        "dedup_key": f"{doc_id}|{subset_id}|{event_date}",
        "candidate_status": "candidate_only",
        "target_id_assigned": False,
        "mapping_changes_applied": False,
        "factor_ready": False,
        "research_only": True,
    }


def _finalize_event(row: dict[str, Any]) -> dict[str, Any]:
    row["effective_from"] = sorted(row["effective_from"])
    row["signal_available_at"] = sorted(row["signal_available_at"])
    row["target_raw_values"] = sorted(row["target_raw_values"])
    row["claim_ids"] = sorted(row["claim_ids"])
    row["source_record_ids"] = sorted(row["source_record_ids"])
    row["source_manifests"] = sorted(row["source_manifests"])
    row["signal_availability_status"] = _availability_summary(
        row.pop("signal_availability_statuses", [])
    )
    row["signal_availability_sources"] = sorted(
        row.pop("signal_availability_sources", [])
    )
    row["signal_availability_known"] = row["signal_availability_status"] == "historical_timestamp"
    row["ths_candidates"] = sorted(
        row["ths_candidates"], key=lambda item: (item["ths_code"], item["source_name"])
    )
    if row["scored_claim_relation_count"]:
        row["candidate_intensity"] = round(float(row["signed_strength_sum"]), 8)
    if row["policy_delta_claim_relation_count"]:
        row["candidate_delta"] = round(float(row["policy_delta_sum"]), 8)
    row["signed_strength_sum"] = round(float(row["signed_strength_sum"]), 8)
    row["policy_delta_sum"] = round(float(row["policy_delta_sum"]), 8)
    return row


def _new_daily(event_date: str, event: Mapping[str, Any]) -> dict[str, Any]:
    subset_id = str(event["subset_id"])
    return {
        "schema_version": 1,
        "daily_id": _daily_id(event_date, subset_id),
        "panel_version": "policy-target-daily-panel-v1",
        "event_date": event_date,
        "target_id": None,
        "subset_id": subset_id,
        "subset_name": event.get("subset_name"),
        "target_raw_values": [],
        "document_ids": [],
        "event_ids": [],
        "source_record_ids": [],
        "source_manifests": [],
        "effective_from": [],
        "signal_available_at": [],
        "signal_availability_statuses": [],
        "signal_availability_sources": [],
        "ths_candidates": [],
        "event_count": 0,
        "claim_relation_count": 0,
        "scored_claim_relation_count": 0,
        "evidence_span_count": 0,
        "signed_strength_sum": 0.0,
        "policy_delta_sum": 0.0,
        "policy_delta_claim_relation_count": 0,
        "candidate_intensity": None,
        "candidate_delta": None,
        "candidate_status": "candidate_only",
        "target_id_assigned": False,
        "mapping_changes_applied": False,
        "factor_ready": False,
        "research_only": True,
    }


def _finalize_daily(row: dict[str, Any]) -> dict[str, Any]:
    for field in (
        "target_raw_values",
        "document_ids",
        "event_ids",
        "source_record_ids",
        "source_manifests",
        "effective_from",
        "signal_available_at",
    ):
        row[field] = sorted(row[field])
    row["signal_availability_status"] = _availability_summary(
        row.pop("signal_availability_statuses", [])
    )
    row["signal_availability_sources"] = sorted(
        row.pop("signal_availability_sources", [])
    )
    row["signal_availability_known"] = row["signal_availability_status"] == "historical_timestamp"
    row["ths_candidates"] = sorted(
        row["ths_candidates"], key=lambda item: (item["ths_code"], item["source_name"])
    )
    row["signed_strength_sum"] = round(float(row["signed_strength_sum"]), 8)
    if row["scored_claim_relation_count"]:
        row["candidate_intensity"] = row["signed_strength_sum"]
    row["policy_delta_sum"] = round(float(row["policy_delta_sum"]), 8)
    if row["policy_delta_claim_relation_count"]:
        row["candidate_delta"] = row["policy_delta_sum"]
    return row


def build_panel(
    clean_records: Sequence[Mapping[str, Any]],
    normalization_rows: Sequence[Mapping[str, Any]],
    mapping_rows: Sequence[Mapping[str, Any]],
    derived_rows: Sequence[Mapping[str, Any]] = (),
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Build event and target-day candidate panels without loading returns."""

    normalized = _index_unique(normalization_rows, "claim_id", "normalization")
    derived = _index_unique(derived_rows, "claim_id", "derived") if derived_rows else {}
    mapping: dict[tuple[str, str], Mapping[str, Any]] = {}
    for row in mapping_rows:
        target_raw = str(row.get("target_raw") or "").strip()
        subset_id = str(row.get("subset_id") or "").strip()
        key = (target_raw, subset_id)
        if not target_raw or not subset_id:
            raise PolicyEventPanelError("mapping candidate requires target_raw and subset_id")
        if row.get("candidate_status") != "candidate_only" or row.get("target_id_assigned") is not False:
            raise PolicyEventPanelError(f"mapping candidate is not strictly candidate-only: {key}")
        if key in mapping:
            raise PolicyEventPanelError(f"duplicate mapping candidate relation: {key}")
        mapping[key] = row

    records = _index_unique(clean_records, "record_id", "clean record")
    events_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    skip_reasons: Counter[str] = Counter()
    observed_claim_count = 0
    included_claim_ids: set[str] = set()
    claim_relation_count = 0

    for record in records.values():
        observed_claims = [
            claim
            for claim in record.get("claims") or []
            if isinstance(claim, Mapping) and claim.get("status") == "observed"
        ]
        if not _record_is_eligible(record):
            skip_reasons["record_not_eligible"] += len(observed_claims)
            continue
        event_date = _date_text(record.get("published_at"))
        if event_date is None:
            skip_reasons["missing_published_date"] += len(observed_claims)
            continue
        for claim in observed_claims:
            observed_claim_count += 1
            if not _claim_is_eligible(claim):
                skip_reasons["claim_not_eligible"] += 1
                continue
            claim_id = str(claim.get("claim_id") or "").strip()
            normalization = normalized.get(claim_id)
            matches = _direct_target_matches(claim, normalization)
            if not matches:
                skip_reasons["no_direct_target_match"] += 1
                continue
            valid_matches = [
                match
                for match in matches
                if _candidate_key(str(claim.get("target_raw") or "").strip(), match) in mapping
            ]
            if not valid_matches:
                skip_reasons["mapping_candidate_missing"] += 1
                continue
            allocation_weight = 1.0 / len(valid_matches)
            signed = _signed_strength(claim)
            derived_row = derived.get(claim_id)
            policy_delta = None if derived_row is None else derived_row.get("policy_delta")
            if isinstance(policy_delta, bool) or not isinstance(policy_delta, (int, float)):
                policy_delta = None
            elif not math.isfinite(float(policy_delta)):
                policy_delta = None
            record_id = str(record.get("record_id") or "")
            available_at, availability_status, availability_source = _record_availability(record)
            effective_from = _date_text(record.get("effective_from"))
            for match in valid_matches:
                subset_id = str(match.get("subset_id") or "").strip()
                event_key = (str(record.get("candidate_id") or ""), subset_id, event_date)
                event = events_by_key.setdefault(event_key, _new_event(event_date, record, match))
                _append_unique(event, "target_raw_values", claim.get("target_raw"))
                _append_unique(event, "claim_ids", claim_id)
                _append_unique(event, "source_record_ids", record_id)
                _append_unique(event, "source_manifests", normalization.get("source_manifest"))
                _append_unique(event, "signal_available_at", available_at)
                _append_unique(event, "signal_availability_statuses", availability_status)
                _append_unique(event, "signal_availability_sources", availability_source)
                _append_unique(event, "effective_from", effective_from)
                event["evidence_span_count"] += len(claim.get("evidence_spans") or [])
                event["claim_relation_count"] += 1
                claim_relation_count += 1
                if signed is not None:
                    event["signed_strength_sum"] += signed * allocation_weight
                    event["scored_claim_relation_count"] += 1
                if policy_delta is not None:
                    event["policy_delta_sum"] += float(policy_delta) * allocation_weight
                    event["policy_delta_claim_relation_count"] += 1
                candidate = mapping[_candidate_key(str(claim.get("target_raw") or "").strip(), match)]
                for ths in candidate.get("ths_candidates") or []:
                    if ths not in event["ths_candidates"]:
                        event["ths_candidates"].append(dict(ths))
                included_claim_ids.add(claim_id)

    event_rows = [_finalize_event(row) for row in events_by_key.values()]
    event_rows.sort(key=lambda row: (row["event_date"], row["subset_id"], row["doc_id"]))

    review_record_count = sum(
        record.get("status") == "completed"
        and (
            record.get("validation_ok") is False
            or int(record.get("evidence_mismatch_count", 0) or 0) > 0
        )
        for record in records.values()
    )

    daily_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for event in event_rows:
        key = (str(event["event_date"]), str(event["subset_id"]))
        daily = daily_by_key.setdefault(key, _new_daily(key[0], event))
        daily["event_count"] += 1
        daily["claim_relation_count"] += int(event["claim_relation_count"])
        daily["scored_claim_relation_count"] += int(event["scored_claim_relation_count"])
        daily["evidence_span_count"] += int(event["evidence_span_count"])
        daily["signed_strength_sum"] += float(event["signed_strength_sum"])
        daily["policy_delta_sum"] += float(event["policy_delta_sum"])
        daily["policy_delta_claim_relation_count"] += int(event["policy_delta_claim_relation_count"])
        for field, value in (
            ("target_raw_values", event.get("target_raw_values")),
            ("document_ids", event.get("doc_id")),
            ("event_ids", event.get("event_id")),
            ("source_record_ids", event.get("source_record_ids")),
            ("source_manifests", event.get("source_manifests")),
            ("signal_availability_statuses", event.get("signal_availability_status")),
            ("signal_availability_sources", event.get("signal_availability_sources")),
            ("effective_from", event.get("effective_from")),
            ("signal_available_at", event.get("signal_available_at")),
        ):
            values = value if isinstance(value, list) else [value]
            for item in values:
                _append_unique(daily, field, item)
        for ths in event.get("ths_candidates") or []:
            if ths not in daily["ths_candidates"]:
                daily["ths_candidates"].append(dict(ths))
    daily_rows = [_finalize_daily(row) for row in daily_by_key.values()]
    daily_rows.sort(key=lambda row: (row["event_date"], row["subset_id"]))

    summary = {
        "artifact_type": "official_policy_event_factor_panel",
        "artifact_version": "r01",
        "construction_version": "policy-event-panel-v1",
        "observed_claim_count": observed_claim_count,
        "included_claim_count": len(included_claim_ids),
        "included_claim_relation_count": claim_relation_count,
        "event_count": len(event_rows),
        "target_day_count": len(daily_rows),
        "review_record_count": review_record_count,
        "claim_admission": "status=observed with at least one exact-bound evidence span",
        "skip_reasons": dict(sorted(skip_reasons.items())),
        "event_key": "doc_id|subset_id|published_date",
        "target_allocation": "split signed claim strength equally across direct target-only matches",
        "deduplication": "one event per document/target/date; one target-day row per target/date",
        "event_date_source": "record.published_at",
        "availability_field": "record.available_at",
        "availability_source_contract": (
            "only explicit historical capture/source timestamps are trusted; "
            "source label alone is insufficient; availability_verified and "
            "availability_evidence are required; snapshot.retrieved_at is "
            "retrospective and excluded"
        ),
        "signal_availability_status_counts": dict(
            sorted(Counter(row["signal_availability_status"] for row in event_rows).items())
        ),
        "historical_signal_availability_proven": bool(event_rows)
        and all(row["signal_availability_known"] for row in event_rows),
        "return_data_loaded": False,
        "ic_oos_run": False,
        "research_only": True,
        "official_evidence": False,
        "llm_calls": 0,
        "network_calls": 0,
        "mapping_changes_applied": False,
        "factor_registration": False,
        "factor_ready": False,
        "analysis_eligible": False,
        "eligibility_blockers": [
            "mapping_candidates_are_not_formally_approved",
            "historical_signal_availability_not_proven",
            "official_evidence_and_return_source_gate_not_closed",
            "backtest_credibility_gate_blocked",
        ],
    }
    if review_record_count:
        summary["eligibility_blockers"].append("review_records_remain_unclosed")
    return event_rows, daily_rows, summary


def build_artifacts(
    clean_path: Path,
    normalization_path: Path,
    mapping_path: Path,
    derived_path: Path | None,
    output_dir: Path,
) -> dict[str, Any]:
    if not _safe_output_dir(output_dir):
        raise PolicyEventPanelError(
            f"output must be a policy_event_factor_panel_* directory under tmp: {output_dir}"
        )
    input_paths = {
        "clean_records": clean_path,
        "normalization": normalization_path,
        "mapping_candidates": mapping_path,
    }
    if derived_path is not None:
        input_paths["derived_features"] = derived_path
    current_input_hashes = _input_hashes(input_paths)
    existing_manifest = output_dir / "manifest.json"
    if existing_manifest.is_file():
        try:
            prior = json.loads(existing_manifest.read_text(encoding="utf-8"))
            prior_hashes = {
                name: str(item.get("sha256") or "")
                for name, item in (prior.get("inputs") or {}).items()
                if isinstance(item, Mapping)
            }
        except (OSError, json.JSONDecodeError) as exc:
            raise PolicyEventPanelError(
                f"existing panel manifest is unreadable: {existing_manifest}"
            ) from exc
        if prior_hashes != current_input_hashes:
            raise PolicyEventPanelError(
                "output directory contains a different input lineage; choose a new output directory"
            )
    clean = _read_jsonl(clean_path)
    normalization = _read_jsonl(normalization_path)
    mapping = _read_jsonl(mapping_path)
    derived = _read_jsonl(derived_path) if derived_path is not None else []
    events, daily, summary = build_panel(clean, normalization, mapping, derived)

    output_dir.mkdir(parents=True, exist_ok=True)
    event_path = output_dir / "policy_event_candidates.jsonl"
    daily_path = output_dir / "policy_target_daily_panel.jsonl"
    summary_path = output_dir / "panel_summary.json"
    manifest_path = output_dir / "manifest.json"
    _write_jsonl(event_path, events)
    _write_jsonl(daily_path, daily)
    _write_json(summary_path, summary)
    manifest = {
        "artifact_type": "official_policy_event_factor_panel_manifest",
        "artifact_version": "r01",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": "403 red-head clean records; direct target-only mappings only",
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "mapping_changes_applied": False,
        "factor_registration": False,
        "return_data_loaded": False,
        "ic_oos_run": False,
        "inputs": {},
        "summary": summary,
        "construction_contract": {
            "event_date": "published_at date",
            "signal_availability": (
                "accept only explicit historical capture/source timestamps; "
                "require availability_verified=true and evidence; "
                "snapshot.retrieved_at is retained as retrospective audit context and excluded"
            ),
            "target_scope": "non-actor high-confidence target_raw matches with candidate-only mapping",
            "score": "strength_score times direction sign; split equally across direct target matches",
            "deduplication": "document/target/date",
            "no_lookahead": "no return, threshold, or OOS calculation in this construction run",
        },
        "outputs": {},
    }
    for name, path in input_paths.items():
        manifest["inputs"][name] = {
            "path": str(path.resolve()),
            "bytes": path.stat().st_size,
            "sha256": _sha256(path),
        }
    for name, path in {
        "events": event_path,
        "daily": daily_path,
        "summary": summary_path,
    }.items():
        manifest["outputs"][name] = {
            "path": str(path.resolve()),
            "bytes": path.stat().st_size,
            "sha256": _sha256(path),
        }
    _write_json(manifest_path, manifest)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store-root", type=Path, default=DEFAULT_STORE_ROOT)
    parser.add_argument("--clean", type=Path, default=None)
    parser.add_argument("--normalization", type=Path, default=None)
    parser.add_argument("--mapping", type=Path, default=None)
    parser.add_argument("--derived", type=Path, default=None)
    parser.add_argument("--no-derived", action="store_true")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="require the complete policy input set from the persistent store",
    )
    parser.add_argument("--dataset-id", default=DEFAULT_POLICY_DATASET_ID)
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args()
    if args.offline and any(
        value is not None
        for value in (args.clean, args.normalization, args.mapping, args.derived)
    ):
        raise PolicyEventPanelError(
            "--offline cannot be combined with explicit input paths"
        )
    required_names = {
        "policy.clean_records",
        "policy.normalization.target_only_v2_2",
        "policy.mapping.candidate_v3",
    }
    if not args.no_derived:
        required_names.add("policy.derived_features.v5")
    if not any(value is not None for value in (args.clean, args.normalization, args.mapping, args.derived)):
        persisted = latest_view_paths(
            args.store_root,
            view_type=POLICY_INPUT_VIEW_TYPE,
            logical_prefix="policy.",
            logical_names=sorted(required_names),
            dataset_id=args.dataset_id,
            require_complete=args.offline,
        )
        if persisted:
            if set(persisted) != required_names:
                missing = sorted(required_names - set(persisted))
                raise PolicyEventPanelError(
                    "persistent policy input set is incomplete: " + ", ".join(missing)
                )
            clean = persisted["policy.clean_records"]
            normalization = persisted["policy.normalization.target_only_v2_2"]
            mapping = persisted["policy.mapping.candidate_v3"]
            derived = (
                None
                if args.no_derived
                else persisted["policy.derived_features.v5"]
            )
        else:
            clean = DEFAULT_CLEAN_FALLBACK
            normalization = DEFAULT_NORMALIZATION_FALLBACK
            mapping = DEFAULT_MAPPING_FALLBACK
            derived = None if args.no_derived else DEFAULT_DERIVED_FALLBACK
    else:
        clean = args.clean or _resolve_input_path(
            args.store_root,
            "policy.clean_records",
            DEFAULT_CLEAN_FALLBACK,
            allow_fallback=not args.offline,
            dataset_id=args.dataset_id,
        )
        normalization = args.normalization or _resolve_input_path(
            args.store_root,
            "policy.normalization.target_only_v2_2",
            DEFAULT_NORMALIZATION_FALLBACK,
            allow_fallback=not args.offline,
            dataset_id=args.dataset_id,
        )
        mapping = args.mapping or _resolve_input_path(
            args.store_root,
            "policy.mapping.candidate_v3",
            DEFAULT_MAPPING_FALLBACK,
            allow_fallback=not args.offline,
            dataset_id=args.dataset_id,
        )
        derived = None if args.no_derived else (
            args.derived or _resolve_input_path(
                args.store_root,
                "policy.derived_features.v5",
                DEFAULT_DERIVED_FALLBACK,
                allow_fallback=not args.offline,
                dataset_id=args.dataset_id,
            )
        )
    input_paths = {
        "clean_records": clean,
        "normalization": normalization,
        "mapping_candidates": mapping,
    }
    if derived is not None:
        input_paths["derived_features"] = derived
    output_dir = args.output_dir or _default_output_dir(DEFAULT_OUTPUT_DIR, input_paths)
    manifest = build_artifacts(
        clean,
        normalization,
        mapping,
        derived,
        output_dir,
    )
    summary = manifest["summary"]
    print(
        "policy event panel: "
        f"events={summary['event_count']}, target_days={summary['target_day_count']}, "
        f"included_claims={summary['included_claim_count']}, output={output_dir}, "
        "research_only=true, ic_oos_run=false, llm_calls=0, network_calls=0"
    )


if __name__ == "__main__":
    main()
