"""Build a strict, research-only target-gap triage and mapping candidates.

The baseline triage was produced from the older target-and-context matcher.
This script overlays the target-only normalization result without changing the
baseline artifact, so context-only matches become explicit unresolved gaps.
It also joins the existing local THS definition snapshot for review only.

No LLM, network, dictionary mutation, target-id assignment, factor registration,
or production output is allowed here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_NORMALIZATION = (
    ROOT
    / "tmp"
    / "policy_5y_backfill_20260827_r01"
    / "offline_layers_20260830_r01"
    / "red_head_clean_403.target_only.v2.2.jsonl"
)
DEFAULT_NORMALIZATION_STATS = DEFAULT_NORMALIZATION.with_name(
    "red_head_clean_403.target_only.v2.2.stats.json"
)
DEFAULT_CLEAN_RECORDS = (
    ROOT
    / "tmp"
    / "policy_5y_backfill_20260827_r01"
    / "red_head_reuse_20260830_r01"
    / "red_head_clean_403.jsonl"
)
DEFAULT_BASELINE_TRIAGE = (
    ROOT
    / "tmp"
    / "policy_5y_backfill_20260827_r01"
    / "target_gap_triage_20260830_r01"
    / "target_gap_triage.jsonl"
)
DEFAULT_DICTIONARY = ROOT / "data/raw/policy/official/research_probe/target_dictionary.v2.yaml"
DEFAULT_THS_MAP = ROOT / "data/reports/industry_ths_map.json"
DEFAULT_THS_LIST = ROOT / "data/reports/ths_industry_list.json"
DEFAULT_OUTPUT_DIR = (
    ROOT
    / "tmp"
    / "policy_5y_backfill_20260827_r01"
    / "target_gap_triage_20260830_r02"
)


class TargetGapError(RuntimeError):
    """Raised when the strict overlay cannot be built safely."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise TargetGapError(f"missing JSON input: {path}")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise TargetGapError(f"JSON input must be an object: {path}")
    return value


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise TargetGapError(f"missing JSONL input: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise TargetGapError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise TargetGapError(f"JSONL row must be an object at {path}:{line_number}")
        rows.append(value)
    return rows


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    payload = "".join(_canonical(dict(row)) + "\n" for row in rows)
    path.write_text(payload, encoding="utf-8", newline="\n")


def _output_dir_is_safe(path: Path) -> bool:
    try:
        path.resolve().relative_to((ROOT / "tmp").resolve())
    except ValueError:
        return False
    return path.name.startswith("target_gap_triage_")


def _strict_category(baseline: Mapping[str, Any], normalization: Mapping[str, Any]) -> tuple[str, list[str]]:
    """Overlay direct target-only matches on the old diagnostic category."""

    reasons = list(baseline.get("triage_reasons") or [])
    actor_claim = bool(baseline.get("actor_claim")) or bool(normalization.get("actor_claim"))
    matches = list(normalization.get("matched_subsets") or [])
    if actor_claim:
        category = "actor_or_administrative"
    elif matches:
        category = "mapped_existing_subset"
    elif baseline.get("triage_category") == "mapped_existing_subset":
        category = "unmapped_after_target_only"
        if "target_only_removed_context_match" not in reasons:
            reasons.append("target_only_removed_context_match")
    else:
        category = str(baseline.get("triage_category") or "unresolved_target")
    return category, reasons


def _load_ths_definitions(ths_map_path: Path, ths_list_path: Path) -> dict[str, dict[str, str]]:
    """Return exact-name candidates from the existing local THS snapshots."""

    mapping = _read_json(ths_map_path).get("mapping") or {}
    industry_list = _read_json(ths_list_path).get("industries") or {}
    by_name: dict[str, dict[str, str]] = {}
    for code, name in industry_list.items():
        if str(name).strip():
            by_name.setdefault(str(name).strip(), {"ths_code": str(code), "ths_name": str(name)})
    for name, value in mapping.items():
        if not isinstance(value, Mapping):
            continue
        code = str(value.get("ths_code") or "").strip()
        ths_name = str(value.get("ths_name") or name).strip()
        if code and str(name).strip():
            by_name[str(name).strip()] = {"ths_code": code, "ths_name": ths_name}
    for name, value in tuple(by_name.items()):
        normalized = re.sub(r"[ⅠⅡⅢⅣⅤ]+$", "", name)
        if normalized and normalized not in by_name:
            by_name[normalized] = dict(value)
    return by_name


def _claim_record_index(clean_rows: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Map each claim to its immutable source record and event dates."""

    result: dict[str, dict[str, Any]] = {}
    for record in clean_rows:
        record_id = str(record.get("record_id") or "").strip()
        if not record_id:
            raise TargetGapError("clean record_id is required")
        for claim in record.get("claims") or []:
            if claim.get("status") != "observed":
                continue
            claim_id = str(claim.get("claim_id") or "").strip()
            if not claim_id:
                raise TargetGapError(f"clean claim_id is missing in {record_id}")
            previous = result.get(claim_id)
            if previous is not None and previous["record_id"] != record_id:
                raise TargetGapError(f"claim belongs to multiple clean records: {claim_id}")
            result[claim_id] = {
                "record_id": record_id,
                "published_at": record.get("published_at"),
                "effective_from": record.get("effective_from"),
            }
    return result


def _ths_candidates(match: Mapping[str, Any], ths_by_name: Mapping[str, Mapping[str, str]]) -> list[dict[str, str]]:
    def _definition(name: str) -> Mapping[str, str] | None:
        exact = ths_by_name.get(name)
        if exact is not None:
            return exact
        normalized = re.sub(r"[ⅠⅡⅢⅣⅤ]+$", "", name)
        aliases = [
            item
            for key, item in ths_by_name.items()
            if re.sub(r"[ⅠⅡⅢⅣⅤ]+$", "", str(key)) == normalized
        ]
        return aliases[0] if len(aliases) == 1 else None

    names: list[str] = []
    for field in ("sw_secondary", "sw_industry"):
        for value in match.get(field) or []:
            text = str(value).strip()
            if text and text not in names:
                names.append(text)
    result: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for name in names:
        definition = _definition(name)
        if not definition:
            continue
        item = (str(definition.get("ths_code") or ""), str(definition.get("ths_name") or ""))
        if not item[0] or item in seen:
            continue
        seen.add(item)
        result.append({"source_name": name, "ths_code": item[0], "ths_name": item[1]})
    return result


def _candidate_id(target_raw: str, subset_id: str) -> str:
    identity = f"policy-target-mapping-v3-target-only\x1f{target_raw}\x1f{subset_id}"
    return "mapping-v3:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _build_overlay(
    baseline_rows: list[dict[str, Any]],
    normalization_rows: list[dict[str, Any]],
    claim_record_ids: Mapping[str, str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    baseline_by_claim: dict[str, dict[str, Any]] = {}
    for row in baseline_rows:
        claim_id = str(row.get("claim_id") or "").strip()
        if not claim_id or claim_id in baseline_by_claim:
            raise TargetGapError(f"baseline claim_id is missing or duplicated: {claim_id!r}")
        baseline_by_claim[claim_id] = row

    normalization_by_claim: dict[str, dict[str, Any]] = {}
    for row in normalization_rows:
        claim_id = str(row.get("claim_id") or "").strip()
        if not claim_id or claim_id in normalization_by_claim:
            raise TargetGapError(f"normalization claim_id is missing or duplicated: {claim_id!r}")
        normalization_by_claim[claim_id] = row

    if set(baseline_by_claim) != set(normalization_by_claim):
        missing_in_normalization = sorted(set(baseline_by_claim) - set(normalization_by_claim))
        extra_in_normalization = sorted(set(normalization_by_claim) - set(baseline_by_claim))
        raise TargetGapError(
            "baseline/strict claim sets differ: "
            f"missing_in_normalization={missing_in_normalization[:3]}, "
            f"extra_in_normalization={extra_in_normalization[:3]}"
        )

    overlay: list[dict[str, Any]] = []
    for baseline in baseline_rows:
        claim_id = str(baseline["claim_id"])
        normalization = normalization_by_claim[claim_id]
        category, reasons = _strict_category(baseline, normalization)
        actor_claim = bool(baseline.get("actor_claim")) or bool(normalization.get("actor_claim"))
        row = dict(baseline)
        row["baseline_triage_category"] = baseline.get("triage_category")
        row["baseline_normalization_record_id"] = baseline.get("normalization_record_id")
        row["normalization_record_id"] = normalization.get("record_id")
        source = claim_record_ids.get(claim_id) or {}
        row["source_record_id"] = source.get("record_id")
        row["published_at"] = row.get("published_at") or source.get("published_at")
        row["effective_from"] = row.get("effective_from") or source.get("effective_from")
        row["normalization_version"] = normalization.get("normalization_version")
        row["match_mode"] = "target_only"
        row["matched_subsets"] = list(normalization.get("matched_subsets") or [])
        row["strict_matched_subsets"] = list(normalization.get("matched_subsets") or [])
        row["triage_category"] = category
        row["triage_reasons"] = reasons
        row["actor_claim"] = actor_claim
        row["target_mapping_status"] = (
            "direct_target_mapped" if row["strict_matched_subsets"] and not actor_claim else "unknown"
        )
        row["mapping_changes_applied"] = False
        row["target_id_assigned"] = False
        row["research_only"] = True
        row["factor_ready"] = False
        overlay.append(row)

    # Aggregate candidates by the exact target_raw/subset relation.  This is a
    # review ledger, not a claim-level admission list.
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for row in overlay:
        if row.get("actor_claim") or row.get("triage_category") != "mapped_existing_subset":
            continue
        target_raw = str(row.get("target_raw") or "").strip()
        for match in row.get("strict_matched_subsets") or []:
            subset_id = str(match.get("subset_id") or "").strip()
            if not target_raw or not subset_id:
                continue
            key = (target_raw, subset_id)
            candidate = grouped.setdefault(
                key,
                {
                    "schema_version": 1,
                    "candidate_id": _candidate_id(target_raw, subset_id),
                    "candidate_version": "policy-target-mapping-v3-target-only",
                    "target_raw": target_raw,
                    "target_type": row.get("target_type"),
                    "target_status": row.get("target_status"),
                    "subset_id": subset_id,
                    "subset_name": match.get("name"),
                    "sw_industry": list(match.get("sw_industry") or []),
                    "sw_secondary": list(match.get("sw_secondary") or []),
                    "concepts": list(match.get("concepts") or []),
                    "matched_keywords": list(match.get("matched_keywords") or []),
                    "match_field": "target_raw",
                    "confidence": "high",
                    "ths_candidates": [],
                    "claim_ids": [],
                    "doc_ids": [],
                    "record_ids": [],
                    "source_manifests": [],
                    "published_at": [],
                    "effective_from": [],
                    "evidence_span_count": 0,
                    "candidate_status": "candidate_only",
                    "mapping_changes_applied": False,
                    "target_id_assigned": False,
                    "factor_ready": False,
                    "research_only": True,
                },
            )
            candidate["matched_keywords"] = sorted(
                set(candidate["matched_keywords"]) | set(match.get("matched_keywords") or [])
            )
            for field, value in (
                ("claim_ids", row.get("claim_id")),
                ("doc_ids", row.get("doc_id")),
                ("record_ids", row.get("source_record_id")),
                ("source_manifests", row.get("source_manifest")),
                ("published_at", row.get("published_at")),
                ("effective_from", row.get("effective_from")),
            ):
                if value and value not in candidate[field]:
                    candidate[field].append(value)
            candidate["evidence_span_count"] += int(row.get("evidence_span_count") or 0)
    return overlay, sorted(grouped.values(), key=lambda item: (item["target_raw"], item["subset_id"]))


def _top_targets(rows: Iterable[Mapping[str, Any]], category: str) -> list[dict[str, Any]]:
    counts = Counter(
        str(row.get("target_raw") or "")
        for row in rows
        if row.get("triage_category") == category and str(row.get("target_raw") or "")
    )
    return [{"target_raw": target, "count": count} for target, count in counts.most_common(20)]


def build_artifacts(
    normalization_path: Path,
    normalization_stats_path: Path,
    baseline_triage_path: Path,
    clean_records_path: Path,
    dictionary_path: Path,
    ths_map_path: Path,
    ths_list_path: Path,
    output_dir: Path,
) -> dict[str, Any]:
    if not _output_dir_is_safe(output_dir):
        raise TargetGapError(f"output must be a target_gap_triage_* directory under tmp: {output_dir}")
    normalization_rows = _read_jsonl(normalization_path)
    baseline_rows = _read_jsonl(baseline_triage_path)
    clean_rows = _read_jsonl(clean_records_path)
    normalization_stats = _read_json(normalization_stats_path)
    dictionary_text = dictionary_path.read_text(encoding="utf-8")
    # YAML is kept as a hashed input and is deliberately not edited here.
    if not dictionary_text.strip():
        raise TargetGapError(f"dictionary is empty: {dictionary_path}")
    ths_by_name = _load_ths_definitions(ths_map_path, ths_list_path)
    claim_record_ids = _claim_record_index(clean_rows)
    if set(claim_record_ids) != {str(row.get("claim_id") or "") for row in baseline_rows}:
        raise TargetGapError("clean records and baseline triage claim sets differ")
    overlay, candidates = _build_overlay(baseline_rows, normalization_rows, claim_record_ids)

    category_counts = Counter(str(row.get("triage_category") or "") for row in overlay)
    actor_count = sum(bool(row.get("actor_claim")) for row in overlay)
    nonactor_count = len(overlay) - actor_count
    direct_nonactor_count = sum(
        bool(row.get("strict_matched_subsets")) and not row.get("actor_claim") for row in overlay
    )
    removed_context_count = sum(
        row.get("triage_category") == "unmapped_after_target_only" for row in overlay
    )
    for candidate in candidates:
        match = next(
            (
                match
                for row in overlay
                if row.get("claim_id") in candidate["claim_ids"]
                for match in row.get("strict_matched_subsets") or []
                if match.get("subset_id") == candidate["subset_id"]
            ),
            {},
        )
        candidate["ths_candidates"] = _ths_candidates(match, ths_by_name)

    summary = {
        "artifact_type": "official_policy_target_gap_triage",
        "artifact_version": "r02",
        "normalization_version": normalization_stats.get("normalization_version"),
        "match_mode": "target_only",
        "total_observed_claims": len(overlay),
        "actor_claims": actor_count,
        "nonactor_claims": nonactor_count,
        "direct_target_mapped_nonactor_claims": direct_nonactor_count,
        "unmatched_nonactor_claims": nonactor_count - direct_nonactor_count,
        "effective_nonactor_mapping_coverage_pct": round(
            100 * direct_nonactor_count / nonactor_count, 1
        )
        if nonactor_count
        else 0.0,
        "context_only_matches_removed": removed_context_count,
        "category_counts": dict(sorted(category_counts.items())),
        "top_targets_by_category": {
            category: _top_targets(overlay, category)
            for category in sorted(category_counts)
        },
        "mapping_candidate_count": len(candidates),
        "mapping_candidate_claim_relation_count": sum(
            len(candidate["claim_ids"]) for candidate in candidates
        ),
        "research_only": True,
        "official_evidence": False,
        "llm_calls": 0,
        "network_calls": 0,
        "mapping_changes_applied": False,
        "factor_registration": False,
        "factor_ready": False,
        "decision": {
            "status": "diagnostic_not_factor_ready",
            "direct_target_matches_are_candidates_only": True,
            "context_matches_are_not_target_evidence": True,
            "actor_and_administrative_targets_excluded": True,
            "unknown_targets_remain_unknown": True,
        },
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    triage_path = output_dir / "target_gap_triage.v2.2.jsonl"
    candidates_path = output_dir / "mapping_v3_candidates.target_only.jsonl"
    summary_path = output_dir / "target_gap_summary.v2.2.json"
    manifest_path = output_dir / "manifest.json"
    _write_jsonl(triage_path, overlay)
    _write_jsonl(candidates_path, candidates)
    _write_json(summary_path, summary)
    manifest = {
        "artifact_type": "official_policy_target_gap_triage_manifest",
        "artifact_version": "r02",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "scope": "3907 observed claims overlaid with target-only v2.2 normalization",
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "mapping_changes_applied": False,
        "dictionary_modified": False,
        "factor_registration": False,
        "inputs": {
            "strict_normalization": {
                "path": str(normalization_path.resolve()),
                "bytes": normalization_path.stat().st_size,
                "sha256": _sha256(normalization_path),
            },
            "strict_normalization_stats": {
                "path": str(normalization_stats_path.resolve()),
                "bytes": normalization_stats_path.stat().st_size,
                "sha256": _sha256(normalization_stats_path),
            },
            "baseline_triage": {
                "path": str(baseline_triage_path.resolve()),
                "bytes": baseline_triage_path.stat().st_size,
                "sha256": _sha256(baseline_triage_path),
            },
            "clean_records": {
                "path": str(clean_records_path.resolve()),
                "bytes": clean_records_path.stat().st_size,
                "sha256": _sha256(clean_records_path),
            },
            "dictionary": {
                "path": str(dictionary_path.resolve()),
                "bytes": dictionary_path.stat().st_size,
                "sha256": _sha256(dictionary_path),
            },
            "ths_map": {
                "path": str(ths_map_path.resolve()),
                "bytes": ths_map_path.stat().st_size,
                "sha256": _sha256(ths_map_path),
            },
            "ths_list": {
                "path": str(ths_list_path.resolve()),
                "bytes": ths_list_path.stat().st_size,
                "sha256": _sha256(ths_list_path),
            },
        },
        "summary": summary,
        "outputs": {
            "triage": {
                "path": str(triage_path.resolve()),
                "bytes": triage_path.stat().st_size,
                "sha256": _sha256(triage_path),
            },
            "mapping_candidates": {
                "path": str(candidates_path.resolve()),
                "bytes": candidates_path.stat().st_size,
                "sha256": _sha256(candidates_path),
            },
            "summary": {
                "path": str(summary_path.resolve()),
                "bytes": summary_path.stat().st_size,
                "sha256": _sha256(summary_path),
            },
        },
    }
    _write_json(manifest_path, manifest)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normalization", type=Path, default=DEFAULT_NORMALIZATION)
    parser.add_argument("--normalization-stats", type=Path, default=DEFAULT_NORMALIZATION_STATS)
    parser.add_argument("--baseline-triage", type=Path, default=DEFAULT_BASELINE_TRIAGE)
    parser.add_argument("--clean-records", type=Path, default=DEFAULT_CLEAN_RECORDS)
    parser.add_argument("--dictionary", type=Path, default=DEFAULT_DICTIONARY)
    parser.add_argument("--ths-map", type=Path, default=DEFAULT_THS_MAP)
    parser.add_argument("--ths-list", type=Path, default=DEFAULT_THS_LIST)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    manifest = build_artifacts(
        args.normalization,
        args.normalization_stats,
        args.baseline_triage,
        args.clean_records,
        args.dictionary,
        args.ths_map,
        args.ths_list,
        args.output_dir,
    )
    summary = manifest["summary"]
    print(
        "target-gap triage r02: "
        f"{summary['direct_target_mapped_nonactor_claims']}/{summary['nonactor_claims']} direct nonactor, "
        f"{summary['mapping_candidate_count']} mapping candidates, "
        "research_only=true, llm_calls=0, network_calls=0"
    )


if __name__ == "__main__":
    main()
