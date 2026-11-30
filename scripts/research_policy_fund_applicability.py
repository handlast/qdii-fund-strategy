"""Build a research-only fund applicability proxy for the policy factor.

This is the fund-routing layer only.  It uses the current static industry fund
pool as a labelled proxy, averages a fund's active industry components, and
does not claim historical membership, fund returns, or factor eligibility.
Unknown/empty pools are retained in the summary and never broadcast to the
whole fund universe.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.local_research_store import LocalResearchStoreError  # noqa: E402
from core.policy_persistence import (  # noqa: E402
    DEFAULT_POLICY_DATASET_ID,
    POLICY_FACTOR_VIEW_TYPE,
    latest_view_path,
)


DEFAULT_STORE_ROOT = ROOT / "data" / "research" / "persistent_store"
DEFAULT_FACTOR_PANEL_FALLBACK = (
    ROOT / "tmp" / "policy_factor_research_20260830_r02" / "policy_factor_panel.jsonl"
)
DEFAULT_POOL = ROOT / "data" / "research" / "industry_fund_pool.json"
DEFAULT_OUTPUT_DIR = ROOT / "tmp" / "policy_fund_factor_research_20260830_r01"
ROUTING_VERSION = "factor-fund-scope-v1"
MEMBERSHIP_BASIS = "industry_fund_pool_name_keyword_static_research_proxy"
FACTOR_NAME = "policy.event_signed_strength"
VERSION = "policy-fund-applicability-v1"


class PolicyFundApplicabilityError(RuntimeError):
    """Raised when the static routing proxy violates its contract."""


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
        raise PolicyFundApplicabilityError(f"missing factor panel: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PolicyFundApplicabilityError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise PolicyFundApplicabilityError(f"JSONL row is not an object at {path}:{line_number}")
        rows.append(value)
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
    return path.name.startswith("policy_fund_factor_research_")


def _input_hashes(factor_panel_path: Path, pool_path: Path) -> dict[str, str]:
    return {
        "factor_panel": _sha256(factor_panel_path),
        "fund_pool": _sha256(pool_path),
    }


def _default_output_dir(base: Path, input_hashes: Mapping[str, str]) -> Path:
    manifest_path = base / "manifest.json"
    if not manifest_path.is_file():
        return base
    try:
        prior = json.loads(manifest_path.read_text(encoding="utf-8"))
        inputs = prior.get("inputs") or {}
        prior_hashes = {
            "factor_panel": str((inputs.get("factor_panel") or {}).get("sha256") or ""),
            "fund_pool": str((inputs.get("fund_pool") or {}).get("sha256") or ""),
        }
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyFundApplicabilityError(
            f"existing fund applicability manifest is unreadable: {manifest_path}"
        ) from exc
    if prior_hashes == dict(input_hashes):
        return base
    fingerprint = hashlib.sha256(_canonical(input_hashes).encode("utf-8")).hexdigest()[:16]
    return base.with_name(f"{base.name}_{fingerprint}")


def _code6(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text.isdigit() or len(text) > 6:
        return None
    return text.zfill(6)


def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _load_pool(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        raise PolicyFundApplicabilityError(f"missing static fund pool: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyFundApplicabilityError(f"invalid static fund pool: {path}") from exc
    if not isinstance(payload, dict):
        raise PolicyFundApplicabilityError("static fund pool must be an object")
    result: dict[str, dict[str, Any]] = {}
    for raw_code, raw_entry in payload.items():
        code = _code6(raw_code)
        if code is None or not isinstance(raw_entry, Mapping):
            continue
        funds = sorted(
            {
                normalized
                for value in raw_entry.get("funds") or []
                if (normalized := _code6(value)) is not None
            }
        )
        result[code] = {
            "name": str(raw_entry.get("name") or ""),
            "funds": funds,
        }
    return result


def _unique_text(values: Iterable[Any]) -> list[str]:
    return sorted({str(value).strip() for value in values if str(value).strip()})


def build_applicability(
    factor_rows: Sequence[Mapping[str, Any]],
    pool: Mapping[str, Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Build relation rows and equal-weight fund/date candidate values."""

    relations: list[dict[str, Any]] = []
    skipped: Counter[str] = Counter()
    coverage: dict[str, dict[str, Any]] = {}
    by_fund_date: dict[tuple[str, str], dict[str, Any]] = {}
    for factor in factor_rows:
        if factor.get("research_only") is not True:
            raise PolicyFundApplicabilityError("factor row is not research_only")
        event_date = str(factor.get("event_date") or "").strip()
        code = _code6(factor.get("ths_code"))
        value = _finite(factor.get("factor_value"))
        if not event_date or code is None:
            skipped["invalid_factor_identity"] += 1
            continue
        if value is None:
            skipped["invalid_factor_value"] += 1
            continue
        entry = pool.get(code)
        funds = [] if entry is None else list(entry.get("funds") or [])
        stats = coverage.setdefault(
            code,
            {
                "ths_code": code,
                "industry_name": str(entry.get("name") or "") if entry else None,
                "factor_row_count": 0,
                "fund_count": len(funds),
                "relation_count": 0,
                "pool_status": "resolved" if funds else "unknown",
            },
        )
        stats["factor_row_count"] += 1
        if not funds:
            skipped["industry_pool_missing_or_empty"] += 1
            continue
        event_ids = _unique_text(factor.get("event_ids") or [])
        doc_ids = _unique_text(factor.get("doc_ids") or [])
        for fund_code in funds:
            relation = {
                "schema_version": 1,
                "factor_name": FACTOR_NAME,
                "factor_version": VERSION,
                "event_date": event_date,
                "fund_code": fund_code,
                "ths_code": code,
                "factor_value": round(value, 8),
                "event_ids": event_ids,
                "doc_ids": doc_ids,
                "routing_version": ROUTING_VERSION,
                "membership_basis": MEMBERSHIP_BASIS,
                "as_of_status": "not_established",
                "historical_membership_available": False,
                "candidate_status": "candidate_only",
                "research_only": True,
                "production_allowed": False,
                "gate_unlock": False,
            }
            relations.append(relation)
            stats["relation_count"] += 1
            aggregate = by_fund_date.setdefault(
                (event_date, fund_code),
                {
                    "event_date": event_date,
                    "fund_code": fund_code,
                    "values": [],
                    "ths_codes": [],
                    "event_ids": [],
                    "doc_ids": [],
                },
            )
            aggregate["values"].append(value)
            aggregate["ths_codes"].append(code)
            aggregate["event_ids"].extend(event_ids)
            aggregate["doc_ids"].extend(doc_ids)

    fund_rows: list[dict[str, Any]] = []
    for key in sorted(by_fund_date):
        aggregate = by_fund_date[key]
        values = aggregate["values"]
        fund_rows.append(
            {
                "schema_version": 1,
                "factor_name": FACTOR_NAME,
                "factor_version": VERSION,
                "event_date": aggregate["event_date"],
                "fund_code": aggregate["fund_code"],
                "factor_value": round(sum(values) / len(values), 8),
                "component_count": len(values),
                "component_ths_codes": _unique_text(aggregate["ths_codes"]),
                "event_ids": _unique_text(aggregate["event_ids"]),
                "doc_ids": _unique_text(aggregate["doc_ids"]),
                "aggregation": "equal_weight_across_active_industry_components",
                "routing_version": ROUTING_VERSION,
                "membership_basis": MEMBERSHIP_BASIS,
                "as_of_status": "not_established",
                "historical_membership_available": False,
                "candidate_status": "candidate_only",
                "research_only": True,
                "production_allowed": False,
                "gate_unlock": False,
            }
        )
    return relations, fund_rows, {
        "factor_row_count": len(factor_rows),
        "relation_count": len(relations),
        "fund_factor_row_count": len(fund_rows),
        "fund_count": len({row["fund_code"] for row in fund_rows}),
        "industry_code_count": len(coverage),
        "coverage": [coverage[code] for code in sorted(coverage)],
        "skipped_factor_reasons": dict(sorted(skipped.items())),
    }


def run_research(
    factor_panel_path: Path,
    pool_path: Path,
    output_dir: Path,
) -> dict[str, Any]:
    if not _safe_output_dir(output_dir):
        raise PolicyFundApplicabilityError(
            f"output must be a policy_fund_factor_research_* directory under tmp: {output_dir}"
        )
    factors = _read_jsonl(factor_panel_path)
    pool = _load_pool(pool_path)
    relations, fund_rows, counts = build_applicability(factors, pool)
    current_input_hashes = _input_hashes(factor_panel_path, pool_path)
    existing_manifest = output_dir / "manifest.json"
    if existing_manifest.is_file():
        try:
            prior = json.loads(existing_manifest.read_text(encoding="utf-8"))
            inputs = prior.get("inputs") or {}
            prior_hashes = {
                "factor_panel": str((inputs.get("factor_panel") or {}).get("sha256") or ""),
                "fund_pool": str((inputs.get("fund_pool") or {}).get("sha256") or ""),
            }
        except (OSError, json.JSONDecodeError) as exc:
            raise PolicyFundApplicabilityError(
                f"existing fund applicability manifest is unreadable: {existing_manifest}"
            ) from exc
        if prior_hashes != current_input_hashes:
            raise PolicyFundApplicabilityError(
                "output directory contains a different input lineage; choose a new output directory"
            )
    summary = {
        "schema": "policy-fund-applicability-v1",
        "factor_name": FACTOR_NAME,
        "factor_version": VERSION,
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "inputs": {
            "factor_panel": str(factor_panel_path.resolve()),
            "fund_pool": str(pool_path.resolve()),
        },
        "routing": {
            "routing_version": ROUTING_VERSION,
            "membership_basis": MEMBERSHIP_BASIS,
            "as_of_status": "not_established",
            "historical_membership_available": False,
            "unknown_targets_not_broadcast": True,
            "aggregation": "equal_weight_across_active_industry_components",
        },
        "counts": counts,
        "formal_status": {
            "fund_factor_built": True,
            "fund_return_data_loaded": False,
            "formal_fund_validation_run": False,
            "factor_ready": False,
            "factor_registration": False,
            "selection_eligible": False,
            "eligibility_blockers": [
                "historical_fund_membership_not_proven",
                "historical_signal_availability_not_proven",
                "mapping_candidates_not_formally_approved",
                "fund_return_source_not_approved",
                "backtest_credibility_gate_blocked",
            ],
        },
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    relation_path = output_dir / "fund_factor_relations.jsonl"
    factor_path = output_dir / "fund_daily_factor_panel.jsonl"
    summary_path = output_dir / "research_summary.json"
    manifest_path = output_dir / "manifest.json"
    _write_jsonl(relation_path, relations)
    _write_jsonl(factor_path, fund_rows)
    _write_json(summary_path, summary)
    manifest = {
        "artifact_type": "policy_fund_applicability_manifest",
        "artifact_version": "r01",
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "factor_registration": False,
        "inputs": {
            "factor_panel": {
                "path": str(factor_panel_path.resolve()),
                "bytes": factor_panel_path.stat().st_size,
                "sha256": _sha256(factor_panel_path),
            },
            "fund_pool": {
                "path": str(pool_path.resolve()),
                "bytes": pool_path.stat().st_size,
                "sha256": _sha256(pool_path),
            },
        },
        "outputs": {
            name: {
                "path": str(path.resolve()),
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
            for name, path in {
                "relations": relation_path,
                "fund_factor": factor_path,
                "summary": summary_path,
            }.items()
        },
        "summary": summary,
    }
    _write_json(manifest_path, manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store-root", type=Path, default=DEFAULT_STORE_ROOT)
    parser.add_argument("--factor-panel", type=Path, default=None)
    parser.add_argument("--fund-pool", type=Path, default=DEFAULT_POOL)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--dataset-id", default=DEFAULT_POLICY_DATASET_ID)
    parser.add_argument(
        "--offline",
        action="store_true",
        help="require the factor panel and fund pool from the persistent store",
    )
    args = parser.parse_args(argv)
    try:
        if args.offline and args.factor_panel is not None:
            raise PolicyFundApplicabilityError(
                "--offline cannot be combined with --factor-panel"
            )
        factor_panel = args.factor_panel
        if factor_panel is None:
            factor_panel = latest_view_path(
                args.store_root,
                view_type=POLICY_FACTOR_VIEW_TYPE,
                logical_name="policy.factor.panel",
                dataset_id=args.dataset_id,
            )
            if factor_panel is None:
                if args.offline:
                    raise PolicyFundApplicabilityError(
                        "persistent policy factor panel is missing"
                    )
                factor_panel = DEFAULT_FACTOR_PANEL_FALLBACK
        fund_pool = latest_view_path(
            args.store_root,
            view_type="policy_input",
            logical_name="policy.fund_pool.static",
            dataset_id=args.dataset_id,
        )
        if fund_pool is None:
            if args.offline:
                raise PolicyFundApplicabilityError(
                    "persistent fund pool input is missing"
                )
            fund_pool = args.fund_pool
        output_dir = args.output_dir or _default_output_dir(
            DEFAULT_OUTPUT_DIR,
            _input_hashes(factor_panel, fund_pool),
        )
        manifest = run_research(factor_panel, fund_pool, output_dir)
    except (OSError, LocalResearchStoreError, PolicyFundApplicabilityError) as exc:
        print(f"policy fund applicability blocked: {exc}")
        return 2
    counts = manifest["summary"]["counts"]
    print(
        "policy fund applicability v1: "
        f"relations={counts['relation_count']}, fund_rows={counts['fund_factor_row_count']}, "
        f"funds={counts['fund_count']}, output={output_dir}, "
        "research_only=true, factor_ready=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
