"""Research-only target normalization for official-policy probe claims.

Reads a probe manifest and the hand-curated target dictionary
(target_dictionary.v1.yaml), matches each observed claim's policy object
(target_raw first, then action/instrument) against subset keywords, and
emits per-claim normalization records plus coverage stats.  Nothing is
written to ``policy_store``; no factor is registered; no signal or backtest
is produced.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.official_policy_probe import (  # noqa: E402
    PROBE_DIR,
    _KNOWN_INDUSTRIES,
)

NORMALIZATION_VERSION = "target-normalization-v2"
DEFAULT_MANIFEST = PROBE_DIR / "official_policy_gpt56_luna.v7.jsonl"
DEFAULT_DICTIONARY = PROBE_DIR / "target_dictionary.v2.yaml"

_REQUIRED_SUBSET_FIELDS = (
    "subset_id",
    "name",
    "sw_industry",
    "keywords",
)
_OPTIONAL_SUBSET_FIELDS = ("sw_secondary", "concepts", "notes")


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def load_dictionary(path: Path) -> dict[str, Any]:
    """Load and schema-validate the target dictionary YAML."""
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - dependency present in repo
        raise RuntimeError("PyYAML is required to load the target dictionary") from exc

    if not path.exists():
        raise FileNotFoundError(f"target dictionary does not exist: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("subsets"), list):
        raise ValueError(f"invalid target dictionary schema at {path}: top-level subsets list required")
    if not raw.get("subsets"):
        raise ValueError(f"target dictionary has no subsets: {path}")

    seen_ids: set[str] = set()
    for subset in raw["subsets"]:
        if not isinstance(subset, dict):
            raise ValueError(f"subset must be a mapping: {subset!r}")
        for field in _REQUIRED_SUBSET_FIELDS:
            if field not in subset:
                raise ValueError(f"subset missing required field {field!r}: {subset.get('subset_id')}")
        subset_id = subset["subset_id"]
        if not isinstance(subset_id, str) or not subset_id.strip():
            raise ValueError("subset_id must be a non-empty string")
        if subset_id in seen_ids:
            raise ValueError(f"duplicate subset_id: {subset_id}")
        seen_ids.add(subset_id)

        if not isinstance(subset["name"], str) or not subset["name"].strip():
            raise ValueError(f"subset {subset_id}: name must be a non-empty string")
        industries = subset["sw_industry"]
        if not isinstance(industries, list) or not industries:
            raise ValueError(f"subset {subset_id}: sw_industry must be a non-empty list")
        unknown = sorted(set(industries) - set(_KNOWN_INDUSTRIES))
        if unknown:
            raise ValueError(f"subset {subset_id}: sw_industry outside _KNOWN_INDUSTRIES: {unknown}")
        keywords = subset["keywords"]
        if not isinstance(keywords, list) or not keywords:
            raise ValueError(f"subset {subset_id}: keywords must be a non-empty list")
        if len(set(keywords)) != len(keywords):
            raise ValueError(f"subset {subset_id}: keywords must be unique")
        for keyword in keywords:
            if not isinstance(keyword, str) or not keyword.strip():
                raise ValueError(f"subset {subset_id}: keyword must be a non-empty string")
        for field in _OPTIONAL_SUBSET_FIELDS:
            if field in subset and not isinstance(subset[field], (str, list)):
                raise ValueError(f"subset {subset_id}: field {field!r} has invalid type")
    return raw


def _subset_match(
    claim: dict[str, Any],
    subset: dict[str, Any],
    *,
    target_only: bool = False,
) -> dict[str, Any] | None:
    """Match one claim against one subset; None when no keyword hits."""
    keywords = subset["keywords"]
    fields: list[tuple[str, str]] = [("target_raw", "high")]
    if not target_only:
        fields.extend((("action", "medium"), ("instrument", "medium")))
    for field, confidence in fields:
        text = claim.get(field)
        if not isinstance(text, str) or not text.strip():
            continue
        matched = [keyword for keyword in keywords if keyword in text]
        if matched:
            return {
                "subset_id": subset["subset_id"],
                "name": subset["name"],
                "sw_industry": list(subset["sw_industry"]),
                "sw_secondary": list(subset.get("sw_secondary") or []),
                "concepts": list(subset.get("concepts") or []),
                "matched_keywords": matched,
                "confidence": confidence,
                "match_field": field,
            }
    return None


def match_claim(
    claim: dict[str, Any],
    dictionary: dict[str, Any],
    *,
    target_only: bool = False,
) -> list[dict[str, Any]]:
    """Return subset matches for one claim, ordered by dictionary order."""
    matches: list[dict[str, Any]] = []
    for subset in dictionary["subsets"]:
        match = _subset_match(claim, subset, target_only=target_only)
        if match is not None:
            matches.append(match)
    return matches


def _record_id(claim_id: str, matches: list[dict[str, Any]], version: str) -> str:
    identity = f"{version}\x1f{claim_id}\x1f{_canonical_json(matches)}"
    return "tnorm:" + hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _read_manifest(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"probe manifest does not exist: {path}")
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid probe JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise ValueError(f"probe record at {path}:{line_number} must be an object")
        records.append(value)
    return records


def build_normalization_records(
    records: list[dict[str, Any]],
    dictionary: dict[str, Any],
    *,
    version: str = NORMALIZATION_VERSION,
    target_only: bool = False,
) -> list[dict[str, Any]]:
    """Build per-claim normalization records for observed claims."""
    out: list[dict[str, Any]] = []
    for record in records:
        for claim in record.get("claims") or []:
            if claim.get("status") != "observed":
                continue
            matches = match_claim(claim, dictionary, target_only=target_only)
            out.append(
                {
                    "record_id": _record_id(str(claim.get("claim_id") or ""), matches, version),
                    "schema_version": 1,
                    "normalization_version": version,
                    "source_manifest": record.get("record_id"),
                    "claim_id": claim.get("claim_id"),
                    "doc_id": claim.get("doc_id"),
                    "target_raw": claim.get("target_raw"),
                    "target_type": claim.get("target_type"),
                    "target_status": claim.get("target_status"),
                    "actor_claim": claim.get("target_type") == "actor",
                    "match_mode": "target_only" if target_only else "target_and_context",
                    "matched_subsets": matches,
                }
            )
    return out


def compute_stats(
    records: list[dict[str, Any]],
    dictionary: dict[str, Any],
    *,
    version: str = NORMALIZATION_VERSION,
    target_only: bool = False,
) -> dict[str, Any]:
    """Aggregate coverage statistics over normalization records."""
    total = len(records)
    actor = sum(1 for record in records if record["actor_claim"])
    matched = sum(
        1
        for record in records
        if not record["actor_claim"] and record["matched_subsets"]
    )
    high = sum(
        1
        for record in records
        if not record["actor_claim"]
        and any(m["confidence"] == "high" for m in record["matched_subsets"])
    )
    medium_only = matched - high
    unmatched = (total - actor) - matched

    per_subset: dict[str, Any] = {}
    for subset in dictionary["subsets"]:
        subset_id = subset["subset_id"]
        hits = [
            record
            for record in records
            if not record["actor_claim"]
            and any(m["subset_id"] == subset_id for m in record["matched_subsets"])
        ]
        keyword_counter: Counter[str] = Counter()
        confidence_counter: Counter[str] = Counter()
        for record in hits:
            for match in record["matched_subsets"]:
                if match["subset_id"] != subset_id:
                    continue
                confidence_counter[match["confidence"]] += 1
                for keyword in match["matched_keywords"]:
                    keyword_counter[keyword] += 1
        per_subset[subset_id] = {
            "name": subset["name"],
            "claim_count": len(hits),
            "unique_targets": len({record["target_raw"] for record in hits}),
            "confidence": dict(sorted(confidence_counter.items())),
            "top_keywords": [keyword for keyword, _ in keyword_counter.most_common(8)],
        }

    eligible = total - actor
    coverage_pct = round(100.0 * matched / eligible, 1) if eligible else 0.0
    unmatched_counter = Counter(
        str(record["target_raw"] or "<None>") for record in records
        if not record["actor_claim"] and not record["matched_subsets"]
    )
    return {
        "normalization_version": version,
        "match_mode": "target_only" if target_only else "target_and_context",
        "dictionary": dictionary.get("source_manifest"),
        "total_claims": total,
        "actor_claims": actor,
        "matched_claims": matched,
        "high_confidence_claims": high,
        "medium_only_claims": medium_only,
        "unmatched_claims": unmatched,
        "coverage_pct": coverage_pct,
        "per_subset": per_subset,
        "top_unmatched_targets": [
            {"target_raw": target, "count": count}
            for target, count in unmatched_counter.most_common(15)
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--dictionary", type=Path, default=DEFAULT_DICTIONARY)
    parser.add_argument("--output-prefix", type=Path, default=None)
    parser.add_argument(
        "--version",
        default=NORMALIZATION_VERSION,
        help="normalization version tag recorded in outputs (default: target-normalization-v2)",
    )
    parser.add_argument(
        "--target-only",
        action="store_true",
        help="map only from target_raw; do not treat action/instrument as target evidence",
    )
    args = parser.parse_args(argv)

    dictionary = load_dictionary(args.dictionary)
    records = _read_manifest(args.manifest)
    normalized = build_normalization_records(
        records,
        dictionary,
        version=args.version,
        target_only=args.target_only,
    )
    stats = compute_stats(
        normalized,
        dictionary,
        version=args.version,
        target_only=args.target_only,
    )

    version_suffix = args.version.rsplit("-", 1)[-1]
    prefix = args.output_prefix or args.manifest.with_name(
        f"{args.manifest.stem}.target_normalization.{version_suffix}"
    )
    jsonl_path = Path(f"{prefix}.jsonl")
    stats_path = Path(f"{prefix}.stats.json")

    with jsonl_path.open("w", encoding="utf-8", newline="\n") as handle:
        for record in normalized:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    with stats_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(stats, ensure_ascii=False, indent=2) + "\n")

    print(f"claims: total={stats['total_claims']} actor={stats['actor_claims']} "
          f"matched={stats['matched_claims']} unmatched={stats['unmatched_claims']} "
          f"coverage={stats['coverage_pct']}%")
    for subset_id, subset in stats["per_subset"].items():
        print(f"  {subset_id:<16} claims={subset['claim_count']:>3} "
              f"targets={subset['unique_targets']:>3} {subset['confidence']}")
    print(f"wrote {len(normalized)} records -> {jsonl_path}")
    print(f"wrote stats -> {stats_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
