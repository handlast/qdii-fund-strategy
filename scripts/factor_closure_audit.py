"""Produce one read-only audit of the policy/industry/fund factor closure.

This report does not promote factors, write a registry, or unlock a Gate.  It
only joins the existing catalog, registry snapshots, research artifacts, and
the shared fail-closed Gate into one auditable status document.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.backtest.contract import research_gate_snapshot
from core.config import DATA_DIR
from core.factor_registry import build_registry, selection_eligible_factors


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _latest(directory: Path, pattern: str) -> Path:
    candidates = sorted(
        (
            path for path in directory.glob(pattern)
            if "before_fix" not in path.name and "checkpoint" not in path.name
        ),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    return candidates[0] if candidates else directory / pattern.replace("*", "latest")


def _factor_map(path: Path) -> dict[str, dict[str, Any]]:
    payload = _read_json(path)
    factors = payload.get("factors", payload)
    if not isinstance(factors, dict):
        raise ValueError(f"factor snapshot must contain an object: {path}")
    return {str(name): value for name, value in factors.items() if isinstance(value, dict)}


def _catalog_factors(path: Path) -> list[dict[str, Any]]:
    payload = _read_json(path)
    factors = payload.get("factors", [])
    if not isinstance(factors, list):
        raise ValueError(f"factor catalog must contain a list: {path}")
    return [item for item in factors if isinstance(item, dict) and item.get("name")]


def _gp_status(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"status": "missing", "path": str(path), "reason": "artifact_missing"}
    payload = _read_json(path)
    params = payload.get("params", {})
    result = payload.get("result", {})
    seeds = params.get("seeds") or result.get("seeds") or []
    fixed_selection = result.get("window_selection") == (
        "train_fitness_only_oos_evaluation_only"
    )
    complete = (
        "before_fix" not in path.name
        and int(params.get("pop", 0) or 0) >= 1000
        and int(params.get("gen", 0) or 0) >= 20
        and len(seeds) >= 3
        and int(result.get("n_windows", 0) or 0) >= 40
        and fixed_selection
    )
    return {
        "status": "complete" if complete else "incomplete",
        "path": str(path),
        "params": params,
        "n_windows": result.get("n_windows", 0),
        "avg_oos_ic": result.get("avg_oos_ic"),
        "pct_positive_oos": result.get("pct_positive_oos"),
        "window_selection": result.get("window_selection"),
        "reason": "" if complete else "fixed_official_artifact_not_available",
    }


def build_closure_audit(
    *,
    catalog_path: Path = ROOT / "config" / "factor_catalog.json",
    fund_registry_path: Path = DATA_DIR / "factor" / "registered_factors.json",
    industry_registry_path: Path = DATA_DIR / "factor" / "registered_industry_factors.json",
    gp_path: Path | None = None,
    ga_path: Path | None = None,
    formal_eligible_names: set[str] | None = None,
) -> dict[str, Any]:
    ic_dir = DATA_DIR / "factor" / "ic"
    gp_path = gp_path or _latest(ic_dir, "gp_evolve_*.json")
    ga_path = ga_path or _latest(ic_dir, "ga_combine_*.json")
    catalog = _catalog_factors(catalog_path)
    fund_factors = _factor_map(fund_registry_path)
    industry_factors = _factor_map(industry_registry_path)

    if formal_eligible_names is None:
        formal_eligible_names = set(selection_eligible_factors(build_registry()))

    domain_counts = Counter(str(item.get("domain") or "") for item in catalog)
    entity_counts = Counter(str(item.get("entity_level") or "") for item in catalog)
    industry_status = Counter(
        str(item.get("oos_validation_status") or "untested")
        for item in industry_factors.values()
    )
    industry_eligible = [
        name for name, item in industry_factors.items()
        if item.get("selection_eligible") is True
    ]

    gate = research_gate_snapshot()
    gp = _gp_status(gp_path)
    ga_exists = ga_path.exists()
    blockers: list[str] = []
    if gp["status"] != "complete":
        blockers.append("gp_fixed_official_artifact_incomplete")
    if not formal_eligible_names:
        blockers.append("no_formal_selection_eligible_factors")
    if industry_eligible:
        blockers.append("industry_factor_eligibility_requires_independent_approval")
    if gate["gate_unlock"] is not True or gate["production_allowed"] is not True:
        blockers.append("formal_gate_blocked")

    return {
        "schema_version": 1,
        "audit_date": date.today().isoformat(),
        "status": "closed" if not blockers else "blocked",
        "blockers": blockers,
        "layers": {
            "policy": {
                "entity_level": "market",
                "catalog_count": domain_counts.get("policy", 0),
                "route": "market_layer_only",
            },
            "industry": {
                "entity_level": "industry",
                "catalog_count": entity_counts.get("industry", 0),
                "snapshot_count": len(industry_factors),
                "oos_status": dict(industry_status),
                "selection_eligible": sorted(industry_eligible),
                "route": "industry_layer_only",
            },
            "fund": {
                "snapshot_count": len(fund_factors),
                "formal_registry_eligible_count": len(formal_eligible_names),
                "formal_registry_eligible": sorted(formal_eligible_names),
                "route": "fund_selection_layer",
            },
        },
        "catalog_counts": {
            "total": len(catalog),
            "domain": dict(domain_counts),
            "entity_level": dict(entity_counts),
        },
        "ga": {
            "status": "present" if ga_exists else "missing",
            "path": str(ga_path),
        },
        "gp": gp,
        "gate": gate,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="审计政策/行业/基金因子闭环状态")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "results" / "research" / f"factor_closure_audit_{date.today()}.json",
    )
    args = parser.parse_args()
    result = build_closure_audit()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"saved: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
