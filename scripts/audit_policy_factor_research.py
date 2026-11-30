"""Audit one persisted policy-factor dataset without fetching or recomputing.

The audit is deliberately read-only with respect to research inputs.  It
checks that every stage resolves to an intact view in the requested dataset,
that input groups are complete and round-coherent, and that stored artifacts
keep the research-only permission boundary.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.local_research_store import (  # noqa: E402
    DEFAULT_STORE_ROOT,
    LocalResearchStore,
    LocalResearchStoreError,
)
from core.policy_persistence import (  # noqa: E402
    DEFAULT_POLICY_DATASET_ID,
    FUND_NAV_VIEW_TYPE,
    POLICY_FACTOR_VIEW_TYPE,
    POLICY_INPUT_VIEW_TYPE,
    POLICY_PANEL_VIEW_TYPE,
    latest_view,
    latest_view_paths,
)


REQUIRED_VIEWS = (
    (POLICY_INPUT_VIEW_TYPE, "policy.clean_records"),
    (POLICY_INPUT_VIEW_TYPE, "policy.normalization.target_only_v2_2"),
    (POLICY_INPUT_VIEW_TYPE, "policy.mapping.candidate_v3"),
    (POLICY_INPUT_VIEW_TYPE, "policy.derived_features.v5"),
    (POLICY_INPUT_VIEW_TYPE, "policy.probe.v7_results"),
    (POLICY_INPUT_VIEW_TYPE, "policy.probe.v8_unique_results"),
    (POLICY_PANEL_VIEW_TYPE, "policy.event_panel.events"),
    (POLICY_PANEL_VIEW_TYPE, "policy.event_panel.daily"),
    (POLICY_PANEL_VIEW_TYPE, "policy.event_panel.summary"),
    (POLICY_PANEL_VIEW_TYPE, "policy.event_panel.manifest"),
    (POLICY_FACTOR_VIEW_TYPE, "policy.factor.panel"),
    (POLICY_FACTOR_VIEW_TYPE, "policy.factor.event_observations"),
    (POLICY_FACTOR_VIEW_TYPE, "policy.factor.ic_periods"),
    (POLICY_FACTOR_VIEW_TYPE, "policy.factor.summary"),
    (POLICY_FACTOR_VIEW_TYPE, "policy.factor.manifest"),
    (POLICY_FACTOR_VIEW_TYPE, "policy.fund_applicability.relations"),
    (POLICY_FACTOR_VIEW_TYPE, "policy.fund_applicability.panel"),
    (POLICY_FACTOR_VIEW_TYPE, "policy.fund_applicability.summary"),
    (POLICY_FACTOR_VIEW_TYPE, "policy.fund_applicability.manifest"),
    (POLICY_FACTOR_VIEW_TYPE, "policy.fund_returns.observations"),
    (POLICY_FACTOR_VIEW_TYPE, "policy.fund_returns.ic_periods"),
    (POLICY_FACTOR_VIEW_TYPE, "policy.fund_returns.summary"),
    (POLICY_FACTOR_VIEW_TYPE, "policy.fund_returns.manifest"),
)


def _read_artifact(path: Path) -> tuple[Any, int]:
    if path.suffix.lower() == ".jsonl":
        rows = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if not all(isinstance(row, Mapping) for row in rows):
            raise ValueError(f"JSONL rows must be objects: {path}")
        return rows, len(rows)
    value = json.loads(path.read_text(encoding="utf-8"))
    return value, 1


def _permission_errors(value: Any, location: str) -> list[str]:
    errors: list[str] = []
    if isinstance(value, Mapping):
        if "research_only" in value and value["research_only"] is not True:
            errors.append(f"{location}.research_only is not true")
        if "production_allowed" in value and value["production_allowed"] is not False:
            errors.append(f"{location}.production_allowed is not false")
        if "gate_unlock" in value and value["gate_unlock"] is not False:
            errors.append(f"{location}.gate_unlock is not false")
        for key, child in value.items():
            errors.extend(_permission_errors(child, f"{location}.{key}"))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            errors.extend(_permission_errors(child, f"{location}[{index}]"))
    return errors


def _add_view(
    report: dict[str, Any],
    store: LocalResearchStore,
    *,
    view_type: str,
    logical_name: str,
    dataset_id: str,
) -> Path | None:
    key = f"{view_type}::{logical_name}"
    try:
        view = latest_view(
            store.root,
            view_type=view_type,
            logical_name=logical_name,
            dataset_id=dataset_id,
        )
        if view is None:
            raise LocalResearchStoreError("view is missing")
        value, row_count = _read_artifact(Path(view["output_path"]))
        errors = _permission_errors(value, logical_name)
        report["views"][key] = {
            "view_id": view["view_id"],
            "path": str(view["output_path"]),
            "sha256": view["output_sha256"],
            "row_count": row_count,
            "errors": errors,
        }
        report["errors"].extend(f"{key}: {error}" for error in errors)
        return Path(view["output_path"])
    except (OSError, ValueError, KeyError, LocalResearchStoreError) as exc:
        report["views"][key] = {"status": "missing_or_invalid", "error": str(exc)}
        report["errors"].append(f"{key}: {exc}")
        return None


def audit_dataset(
    store_root: Path | str = DEFAULT_STORE_ROOT,
    *,
    dataset_id: str = DEFAULT_POLICY_DATASET_ID,
) -> dict[str, Any]:
    root = Path(store_root).resolve()
    report: dict[str, Any] = {
        "schema": "policy-factor-persistence-audit-v1",
        "dataset_id": dataset_id,
        "store_root": str(root),
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
        "errors": [],
        "views": {},
        "groups": {},
        "summaries": {},
    }
    if not (root / "catalog.sqlite3").is_file():
        report["errors"] = [
            f"persistent store catalog not found: {root / 'catalog.sqlite3'}"
        ]
        report["blockers"] = ["persistent_store_catalog_missing"]
        report["store_counts"] = {}
        report["store_verify_errors"] = []
        report["status"] = "blocked"
        return report
    store = LocalResearchStore(root)
    report["store_counts"] = store.counts()
    report["store_verify_errors"] = store.verify()
    report["errors"].extend(
        f"persistent_store: {error}" for error in report["store_verify_errors"]
    )

    try:
        policy_inputs = latest_view_paths(
            store.root,
            view_type=POLICY_INPUT_VIEW_TYPE,
            logical_prefix="policy.",
            logical_names=[name for kind, name in REQUIRED_VIEWS if kind == POLICY_INPUT_VIEW_TYPE],
            dataset_id=dataset_id,
            require_complete=True,
        )
        report["groups"]["policy_inputs"] = {
            "count": len(policy_inputs),
            "paths": {name: str(path) for name, path in policy_inputs.items()},
        }
    except LocalResearchStoreError as exc:
        report["groups"]["policy_inputs"] = {"status": "invalid", "error": str(exc)}
        report["errors"].append(f"policy_inputs: {exc}")

    try:
        industries = latest_view_paths(
            store.root,
            view_type="industry_input",
            logical_prefix="industry.close.",
            dataset_id=dataset_id,
            require_complete=True,
            require_common_round=True,
        )
        report["groups"]["industry_inputs"] = {"count": len(industries)}
        if len(industries) != 90:
            report["errors"].append(
                f"industry_inputs: expected 90 views, found {len(industries)}"
            )
    except LocalResearchStoreError as exc:
        report["groups"]["industry_inputs"] = {"status": "invalid", "error": str(exc)}
        report["errors"].append(f"industry_inputs: {exc}")

    for view_type, logical_name in REQUIRED_VIEWS:
        path = _add_view(
            report,
            store,
            view_type=view_type,
            logical_name=logical_name,
            dataset_id=dataset_id,
        )
        if path is not None and logical_name.endswith("summary"):
            try:
                value, _ = _read_artifact(path)
                if isinstance(value, Mapping):
                    report["summaries"][logical_name] = {
                        "formal_status": value.get("formal_status"),
                        "signal_availability": value.get("signal_availability"),
                        "routing": value.get("routing"),
                    }
                    blockers = (value.get("formal_status") or {}).get(
                        "eligibility_blockers", []
                    )
                    report.setdefault("blockers", []).extend(
                        str(item) for item in blockers if str(item).strip()
                    )
            except (OSError, ValueError, TypeError):
                pass

    fund_panel = report["views"].get(
        f"{POLICY_FACTOR_VIEW_TYPE}::policy.fund_applicability.panel", {}
    )
    fund_codes: set[str] = set()
    if fund_panel.get("path"):
        try:
            rows, _ = _read_artifact(Path(fund_panel["path"]))
            fund_codes = {
                str(row.get("fund_code"))
                for row in rows
                if isinstance(row, Mapping) and str(row.get("fund_code") or "").strip()
            }
        except (OSError, ValueError, TypeError):
            pass
    try:
        nav_views = latest_view_paths(
            store.root,
            view_type=FUND_NAV_VIEW_TYPE,
            logical_prefix="fund.nav.",
            logical_names=[f"fund.nav.{code}" for code in sorted(fund_codes)],
            dataset_id=dataset_id,
            require_complete=bool(fund_codes),
            require_common_round=True,
        )
        report["groups"]["fund_nav_inputs"] = {
            "expected_count": len(fund_codes),
            "count": len(nav_views),
        }
    except LocalResearchStoreError as exc:
        report["groups"]["fund_nav_inputs"] = {"status": "invalid", "error": str(exc)}
        report["errors"].append(f"fund_nav_inputs: {exc}")

    report["blockers"] = sorted(set(report.get("blockers", [])))
    report["errors"] = sorted(set(report["errors"]))
    report["status"] = "pass" if not report["errors"] else "blocked"
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store-root", type=Path, default=DEFAULT_STORE_ROOT)
    parser.add_argument("--dataset-id", default=DEFAULT_POLICY_DATASET_ID)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    report = audit_dataset(args.store_root, dataset_id=args.dataset_id)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(
        "policy factor persistence audit: "
        f"status={report['status']}, dataset={args.dataset_id}, "
        f"errors={len(report['errors'])}, blockers={len(report['blockers'])}"
    )
    return 0 if report["status"] == "pass" else 2


if __name__ == "__main__":
    raise SystemExit(main())
