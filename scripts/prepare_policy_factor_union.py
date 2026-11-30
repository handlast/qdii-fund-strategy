"""Prepare a research-only union of the persisted v7 and v8 policy lanes.

The union is an immutable-derived working input.  It keeps only records that
already passed the existing quality contract, filters derived rows to the
surviving claim IDs, and creates candidate-only THS mappings from the existing
local definition snapshots.  No LLM, network request, target assignment, or
source approval is performed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


ROOT = Path(__file__).resolve().parent.parent
POLICY_ROOT = ROOT / "tmp" / "policy_5y_backfill_20260827_r01"
V7_ROOT = ROOT / "data" / "raw" / "policy" / "official" / "research_probe"
V8_ROOT = POLICY_ROOT / "batch_500"
DEFAULT_OUTPUT_DIR = ROOT / "tmp" / "policy_factor_union_20260830_r01"
THS_MAP = ROOT / "data" / "reports" / "industry_ths_map.json"
THS_LIST = ROOT / "data" / "reports" / "ths_industry_list.json"


class PolicyUnionError(RuntimeError):
    """Raised when the union cannot be built without guessing."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise PolicyUnionError(f"missing JSONL input: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PolicyUnionError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(row, dict):
            raise PolicyUnionError(f"JSONL row must be an object at {path}:{line_number}")
        rows.append(row)
    return rows


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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
    return path.name.startswith("policy_factor_union_")


def _date_text(value: object) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        return None


def _quality_clean(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for row in rows:
        if row.get("status") != "completed":
            continue
        if row.get("validation_ok") is not True:
            continue
        try:
            mismatch = int(row.get("evidence_mismatch_count", 0) or 0)
        except (TypeError, ValueError):
            continue
        if mismatch != 0:
            continue
        if row.get("research_only") is not True or row.get("production_allowed") is not False:
            continue
        output.append(dict(row))
    return output


def _claim_ids(records: Sequence[Mapping[str, Any]]) -> set[str]:
    result: set[str] = set()
    for record in records:
        for claim in record.get("claims") or []:
            if not isinstance(claim, Mapping) or claim.get("status") != "observed":
                continue
            claim_id = str(claim.get("claim_id") or "").strip()
            if not claim_id:
                raise PolicyUnionError("observed claim has no claim_id")
            if claim_id in result:
                raise PolicyUnionError(f"duplicate claim_id in union records: {claim_id}")
            result.add(claim_id)
    return result


def _filter_claim_rows(rows: Sequence[Mapping[str, Any]], claim_ids: set[str]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        claim_id = str(row.get("claim_id") or "").strip()
        if claim_id not in claim_ids:
            continue
        if claim_id in seen:
            raise PolicyUnionError(f"duplicate derived/normalization claim_id: {claim_id}")
        seen.add(claim_id)
        output.append(dict(row))
    missing = claim_ids - seen
    if missing:
        raise PolicyUnionError(f"missing derived/normalization rows: {len(missing)} claims")
    return output


def _candidate_id(target_raw: str, subset_id: str) -> str:
    identity = f"policy-factor-union-v1\x1f{target_raw}\x1f{subset_id}"
    return "mapping-union-v1:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _load_ths_definitions() -> dict[str, dict[str, str]]:
    mapping = json.loads(THS_MAP.read_text(encoding="utf-8")).get("mapping") or {}
    industries = json.loads(THS_LIST.read_text(encoding="utf-8")).get("industries") or {}
    by_name: dict[str, dict[str, str]] = {}
    for code, name in industries.items():
        text = str(name or "").strip()
        if text:
            by_name.setdefault(text, {"ths_code": str(code), "ths_name": text})
    for name, item in mapping.items():
        if not isinstance(item, Mapping):
            continue
        text = str(name or "").strip()
        code = str(item.get("ths_code") or "").strip()
        if text and code:
            by_name[text] = {"ths_code": code, "ths_name": str(item.get("ths_name") or text)}
    for name, item in tuple(by_name.items()):
        normalized = re.sub(r"[ⅠⅡⅢⅣⅤ]+$", "", name)
        if normalized and normalized not in by_name:
            by_name[normalized] = dict(item)
    return by_name


def _ths_candidates(
    match: Mapping[str, Any],
    ths_by_name: Mapping[str, Mapping[str, str]],
) -> list[dict[str, str]]:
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
            text = str(value or "").strip()
            if text and text not in names:
                names.append(text)
    output: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for name in names:
        item = _definition(name)
        if not item:
            continue
        pair = (str(item.get("ths_code") or ""), str(item.get("ths_name") or ""))
        if not pair[0] or pair in seen:
            continue
        seen.add(pair)
        output.append({"source_name": name, "ths_code": pair[0], "ths_name": pair[1]})
    return output


def _build_v7_mapping(
    normalization: Sequence[Mapping[str, Any]],
    ths_by_name: Mapping[str, Mapping[str, str]],
) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for row in normalization:
        claim_id = str(row.get("claim_id") or "").strip()
        target_raw = str(row.get("target_raw") or "").strip()
        for match in row.get("matched_subsets") or []:
            if not isinstance(match, Mapping):
                continue
            if match.get("match_field") != "target_raw" or match.get("confidence") != "high":
                continue
            subset_id = str(match.get("subset_id") or "").strip()
            if not target_raw or not subset_id:
                continue
            key = (target_raw, subset_id)
            candidate = grouped.setdefault(
                key,
                {
                    "schema_version": 1,
                    "candidate_id": _candidate_id(*key),
                    "candidate_version": "policy-target-mapping-v3-union-v1",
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
                    "ths_candidates": _ths_candidates(match, ths_by_name),
                    "claim_ids": [],
                    "candidate_status": "candidate_only",
                    "mapping_changes_applied": False,
                    "target_id_assigned": False,
                    "factor_ready": False,
                    "research_only": True,
                },
            )
            if claim_id and claim_id not in candidate["claim_ids"]:
                candidate["claim_ids"].append(claim_id)
            candidate["matched_keywords"] = sorted(
                set(candidate["matched_keywords"]) | set(match.get("matched_keywords") or [])
            )
            candidates = _ths_candidates(match, ths_by_name)
            existing_codes = {item["ths_code"] for item in candidate["ths_candidates"]}
            for item in candidates:
                if item["ths_code"] not in existing_codes:
                    candidate["ths_candidates"].append(item)
                    existing_codes.add(item["ths_code"])
    for candidate in grouped.values():
        candidate["claim_ids"] = sorted(candidate["claim_ids"])
        candidate["ths_candidates"] = sorted(
            candidate["ths_candidates"], key=lambda item: (item["ths_code"], item["source_name"])
        )
    return sorted(grouped.values(), key=lambda row: (row["target_raw"], row["subset_id"]))


def _merge_mappings(*mapping_sets: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for rows in mapping_sets:
        for raw in rows:
            row = dict(raw)
            key = (str(row.get("target_raw") or "").strip(), str(row.get("subset_id") or "").strip())
            if not key[0] or not key[1]:
                raise PolicyUnionError("mapping candidate missing target_raw or subset_id")
            if row.get("candidate_status") != "candidate_only" or row.get("target_id_assigned") is not False:
                raise PolicyUnionError(f"mapping is not candidate-only: {key}")
            prior = merged.get(key)
            if prior is None:
                merged[key] = row
                continue
            prior_codes = {str(item.get("ths_code")) for item in prior.get("ths_candidates") or []}
            row_codes = {str(item.get("ths_code")) for item in row.get("ths_candidates") or []}
            if prior_codes != row_codes:
                raise PolicyUnionError(f"conflicting THS candidates for mapping: {key}")
            for field in ("claim_ids", "doc_ids", "record_ids", "source_manifests", "published_at", "effective_from"):
                values = list(prior.get(field) or [])
                for value in row.get(field) or []:
                    if value not in values:
                        values.append(value)
                if values:
                    prior[field] = sorted(values)
    return sorted(merged.values(), key=lambda row: (row["target_raw"], row["subset_id"]))


def _range(records: Sequence[Mapping[str, Any]]) -> tuple[str | None, str | None]:
    values = [value for record in records if (value := _date_text(record.get("published_at"))) is not None]
    return (min(values), max(values)) if values else (None, None)


def _source_paths(*, v8_mapping_path: Path | None = None) -> dict[str, Path]:
    return {
        "v7_records": V7_ROOT / "official_policy_gpt56_luna.v7.jsonl",
        "v7_normalization": V7_ROOT / "official_policy_gpt56_luna.v7.target_normalization.v2.jsonl",
        "v7_derived": V7_ROOT / "official_policy_gpt56_luna.v7.derived_features.v5.jsonl",
        "v8_unique_records": V8_ROOT / "official_policy_gpt56_luna.v8.batch500.unique.jsonl",
        "v8_clean_records": POLICY_ROOT / "red_head_reuse_20260830_r01" / "red_head_clean_403.jsonl",
        "v8_normalization": POLICY_ROOT / "offline_layers_20260830_r01" / "red_head_clean_403.target_only.v2.2.jsonl",
        "v8_derived": POLICY_ROOT / "offline_layers_20260830_r01" / "red_head_clean_403.derived_features.v5.jsonl",
        "v8_mapping": v8_mapping_path
        or POLICY_ROOT / "target_gap_triage_20260830_r02" / "mapping_v3_candidates.target_only.jsonl",
    }


def build_union(
    output_dir: Path,
    *,
    v8_mapping_path: Path | None = None,
) -> dict[str, Any]:
    if not _safe_output_dir(output_dir):
        raise PolicyUnionError(f"output must be a policy_factor_union_* directory under tmp: {output_dir}")
    input_paths = _source_paths(v8_mapping_path=v8_mapping_path)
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
            raise PolicyUnionError(f"existing union manifest is unreadable: {existing_manifest}") from exc
        current_hashes = {name: _sha256(path) for name, path in input_paths.items()}
        if prior_hashes != current_hashes:
            raise PolicyUnionError(
                "output directory contains a different input lineage; choose a new union directory"
            )

    v7_path = input_paths["v7_records"]
    v7_norm_path = input_paths["v7_normalization"]
    v7_derived_path = input_paths["v7_derived"]
    v8_clean_path = input_paths["v8_clean_records"]
    v8_norm_path = input_paths["v8_normalization"]
    v8_derived_path = input_paths["v8_derived"]
    v8_mapping_path = input_paths["v8_mapping"]

    v7_clean = _quality_clean(_read_jsonl(v7_path))
    v8_clean = _quality_clean(_read_jsonl(v8_clean_path))
    if len(v7_clean) != 19:
        raise PolicyUnionError(f"unexpected v7 clean record count: {len(v7_clean)} != 19")
    if len(v8_clean) != 403:
        raise PolicyUnionError(f"unexpected v8 clean record count: {len(v8_clean)} != 403")
    records = [*v8_clean, *v7_clean]
    record_ids = [str(row.get("record_id") or "") for row in records]
    if not all(record_ids) or len(set(record_ids)) != len(record_ids):
        raise PolicyUnionError("union record IDs are missing or duplicated")
    claim_ids = _claim_ids(records)
    normalization = _filter_claim_rows(
        [*_read_jsonl(v8_norm_path), *_read_jsonl(v7_norm_path)],
        claim_ids,
    )
    derived = _filter_claim_rows(
        [*_read_jsonl(v8_derived_path), *_read_jsonl(v7_derived_path)],
        claim_ids,
    )
    v7_mapping = _build_v7_mapping(
        _filter_claim_rows(_read_jsonl(v7_norm_path), _claim_ids(v7_clean)),
        _load_ths_definitions(),
    )
    mappings = _merge_mappings(_read_jsonl(v8_mapping_path), v7_mapping)
    output_dir.mkdir(parents=True, exist_ok=True)
    clean_out = output_dir / "clean_records.jsonl"
    norm_out = output_dir / "normalization.target_only.v2.jsonl"
    mapping_out = output_dir / "mapping_candidates.target_only.jsonl"
    derived_out = output_dir / "derived_features.v5.jsonl"
    summary_out = output_dir / "union_summary.json"
    manifest_out = output_dir / "manifest.json"
    _write_jsonl(clean_out, records)
    _write_jsonl(norm_out, normalization)
    _write_jsonl(mapping_out, mappings)
    _write_jsonl(derived_out, derived)
    start, end = _range(records)
    summary = {
        "schema": "policy-factor-union-v1",
        "source_records": {"v8_clean": len(v8_clean), "v7_clean": len(v7_clean)},
        "record_count": len(records),
        "observed_claim_count": len(claim_ids),
        "date_start": start,
        "date_end": end,
        "normalization_count": len(normalization),
        "derived_count": len(derived),
        "mapping_candidate_count": len(mappings),
        "mapping_candidate_with_ths_count": sum(bool(row.get("ths_candidates")) for row in mappings),
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "target_ids_assigned": False,
    }
    _write_json(summary_out, summary)
    output_paths = {
        "clean": clean_out,
        "normalization": norm_out,
        "mapping": mapping_out,
        "derived": derived_out,
        "summary": summary_out,
    }
    manifest = {
        "artifact_type": "policy_factor_union_manifest",
        "artifact_version": "r01",
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "inputs": {
            name: {"path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": _sha256(path)}
            for name, path in input_paths.items()
        },
        "outputs": {
            name: {"path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": _sha256(path)}
            for name, path in output_paths.items()
        },
        "summary": summary,
    }
    _write_json(manifest_out, manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--v8-mapping", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        manifest = build_union(args.output_dir, v8_mapping_path=args.v8_mapping)
    except (OSError, PolicyUnionError) as exc:
        print(f"policy factor union blocked: {exc}")
        return 2
    summary = manifest["summary"]
    print(
        "policy factor union r01: "
        f"records={summary['record_count']}, claims={summary['observed_claim_count']}, "
        f"mappings={summary['mapping_candidate_count']}, "
        f"range={summary['date_start']}..{summary['date_end']}, "
        "research_only=true, llm_calls=0, network_calls=0"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
