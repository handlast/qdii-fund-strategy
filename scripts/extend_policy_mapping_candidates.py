"""Build candidate-only policy mappings from the existing subset routing map.

This is a deterministic, zero-network L3 operation.  It expands coverage for
research diagnostics only; it never assigns a target_id or approves a mapping.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.factor_scope import POLICY_SUBSET_TO_INDUSTRY_CODES  # noqa: E402


DEFAULT_NORMALIZATION = (
    ROOT
    / "tmp"
    / "policy_factor_expansion_20260830_r01"
    / "red_head_pilot_50_unique_mixed.target_normalization.v2.jsonl"
)
DEFAULT_THS_LIST = ROOT / "data" / "reports" / "ths_industry_list.json"
DEFAULT_OUTPUT = (
    ROOT
    / "tmp"
    / "policy_factor_expansion_20260830_r01"
    / "mapping_v4_scope_candidates.generated.jsonl"
)
MAPPING_VERSION = "policy-target-mapping-v4-scope-candidate"


class MappingExtensionError(RuntimeError):
    """Raised when candidate mapping inputs are malformed."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise MappingExtensionError(f"missing normalization input: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise MappingExtensionError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise MappingExtensionError(f"JSONL row is not an object at {path}:{line_number}")
        rows.append(value)
    return rows


def _industry_names(path: Path) -> dict[str, str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MappingExtensionError(f"invalid THS industry list: {path}") from exc
    values = payload.get("industries") if isinstance(payload, Mapping) else None
    if not isinstance(values, Mapping):
        raise MappingExtensionError("THS industry list must contain an industries mapping")
    result = {str(code): str(name) for code, name in values.items() if str(name).strip()}
    if not result:
        raise MappingExtensionError("THS industry list is empty")
    return result


def build_scope_mapping_candidates(
    normalization_rows: Sequence[Mapping[str, Any]],
    industry_names: Mapping[str, str],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    grouped: dict[tuple[str, str], dict[str, Any]] = defaultdict(dict)
    actor_claim_count = 0
    high_match_count = 0
    for row in normalization_rows:
        if row.get("actor_claim") is True:
            actor_claim_count += 1
            continue
        target_raw = str(row.get("target_raw") or "").strip()
        for match in row.get("matched_subsets") or []:
            if not isinstance(match, Mapping):
                continue
            if match.get("confidence") != "high" or match.get("match_field") != "target_raw":
                continue
            subset_id = str(match.get("subset_id") or "").strip()
            route_codes = tuple(POLICY_SUBSET_TO_INDUSTRY_CODES.get(subset_id, ()))
            if not target_raw or not subset_id or not route_codes:
                continue
            high_match_count += 1
            entry = grouped.setdefault(
                (target_raw, subset_id),
                {
                    "name": match.get("name"),
                    "sw_industry": list(match.get("sw_industry") or []),
                    "sw_secondary": list(match.get("sw_secondary") or []),
                    "concepts": list(match.get("concepts") or []),
                    "claim_ids": set(),
                    "matched_keywords": set(),
                    "route_codes": route_codes,
                },
            )
            claim_id = str(row.get("claim_id") or "").strip()
            if claim_id:
                entry["claim_ids"].add(claim_id)
            entry["matched_keywords"].update(match.get("matched_keywords") or [])

    output: list[dict[str, Any]] = []
    for (target_raw, subset_id), entry in sorted(grouped.items()):
        identity = f"{MAPPING_VERSION}\x1f{target_raw}\x1f{subset_id}"
        ths_candidates = [
            {
                "source_name": f"POLICY_SUBSET_TO_INDUSTRY_CODES:{subset_id}",
                "ths_code": code,
                "ths_name": industry_names.get(code),
            }
            for code in entry["route_codes"]
        ]
        if any(not item["ths_name"] for item in ths_candidates):
            raise MappingExtensionError(
                f"candidate route contains an unknown THS code: {target_raw}/{subset_id}"
            )
        output.append(
            {
                "schema_version": 1,
                "candidate_id": "mapping-v4:" + hashlib.sha256(identity.encode("utf-8")).hexdigest(),
                "candidate_version": MAPPING_VERSION,
                "target_raw": target_raw,
                "target_type": "industry",
                "target_status": "temporary",
                "subset_id": subset_id,
                "subset_name": entry["name"],
                "sw_industry": entry["sw_industry"],
                "sw_secondary": entry["sw_secondary"],
                "concepts": entry["concepts"],
                "matched_keywords": sorted(entry["matched_keywords"]),
                "match_field": "target_raw",
                "confidence": "high",
                "ths_candidates": ths_candidates,
                "claim_ids": sorted(entry["claim_ids"]),
                "candidate_status": "candidate_only",
                "mapping_changes_applied": False,
                "target_id_assigned": False,
                "factor_ready": False,
                "research_only": True,
                "official_evidence": False,
                "production_allowed": False,
                "gate_unlock": False,
                "mapping_basis": "existing factor_scope research routing; no formal approval",
            }
        )
    summary = {
        "schema": "policy-target-mapping-v4-scope-candidate",
        "normalization_row_count": len(normalization_rows),
        "actor_claim_count": actor_claim_count,
        "high_target_match_count": high_match_count,
        "mapping_candidate_count": len(output),
        "ths_relation_count": sum(len(row["ths_candidates"]) for row in output),
        "route_version": MAPPING_VERSION,
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "target_id_assigned": False,
        "mapping_changes_applied": False,
    }
    return output, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normalization", type=Path, default=DEFAULT_NORMALIZATION)
    parser.add_argument("--ths-list", type=Path, default=DEFAULT_THS_LIST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)
    try:
        rows = _read_jsonl(args.normalization)
        candidates, summary = build_scope_mapping_candidates(rows, _industry_names(args.ths_list))
        output = args.output.resolve()
        output.relative_to((ROOT / "tmp").resolve())
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(
            "".join(_canonical(row) + "\n" for row in candidates),
            encoding="utf-8",
            newline="\n",
        )
        stats_path = Path(f"{output}.stats.json")
        stats_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, MappingExtensionError, ValueError) as exc:
        print(f"policy mapping extension blocked: {exc}")
        return 2
    print(
        "policy mapping candidates: "
        f"rows={summary['mapping_candidate_count']}, relations={summary['ths_relation_count']}, "
        "candidate_only=true, target_id_assigned=false, research_only=true"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
