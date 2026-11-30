"""Persist a policy cluster-control result as research-only views."""

from __future__ import annotations

import argparse
import json
import sys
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
    POLICY_FACTOR_VIEW_TYPE,
    latest_view,
    latest_view_paths,
)
from scripts.persist_policy_research import (  # noqa: E402
    FileSpec,
    _ensure_observation,
    _persist_view,
    _register_round,
    _round_id,
)


DEFAULT_CONTROL_DIR = ROOT / "tmp" / "policy_cluster_control_20260831_full403_scope_v4"
DEFAULT_DATASET_ID = "policy_factor_full403_scope_20260831_v4_claimlevel"
SOURCE_ID = "local_policy_cluster_control"
SOURCE_VERSION = "policy-cluster-control-v1"
AUTHORIZATION_REF = "user_request:policy_factor_research_20260831"
CODE_VERSION = "policy-cluster-control-persistence-v1"


class PolicyClusterPersistenceError(RuntimeError):
    """Raised when a cluster-control result cannot be persisted."""


def _specs(control_dir: Path) -> list[FileSpec]:
    files = {
        "periods": ("cluster_ic_periods.jsonl", "periods", ("event_date", "horizon", "ic")),
        "summary": ("research_summary.json", "summary", ("summary",)),
        "manifest": ("manifest.json", "manifest", ("manifest",)),
    }
    return [
        FileSpec(
            logical_name=f"policy.cluster_control.{key}",
            path=control_dir / filename,
            view_type=POLICY_FACTOR_VIEW_TYPE,
            entity_type="policy_cluster_control",
            entity_key=entity_key,
            fields=fields,
            window_start="2021-12-22",
            window_end="2025-07-10",
            as_of="2026-08-31",
        )
        for key, (filename, entity_key, fields) in files.items()
    ]


def _source_dependencies(store: LocalResearchStore, dataset_id: str) -> list[str]:
    relation = latest_view(
        store.root,
        view_type=POLICY_FACTOR_VIEW_TYPE,
        logical_name="policy.fund_applicability.relations",
        dataset_id=dataset_id,
    )
    if relation is None:
        return []
    dependencies = list(relation["input_observation_ids"])
    rows = [
        json.loads(line)
        for line in Path(relation["output_path"]).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    fund_codes = sorted(
        {
            str(row.get("fund_code") or "").strip()
            for row in rows
            if str(row.get("fund_code") or "").strip()
        }
    )
    nav_views = latest_view_paths(
        store.root,
        view_type="fund_nav_input",
        logical_prefix="fund.nav.",
        logical_names=[f"fund.nav.{code}" for code in fund_codes],
        dataset_id=dataset_id,
        require_complete=True,
        require_common_round=True,
    )
    for logical_name in sorted(nav_views):
        nav_view = latest_view(
            store.root,
            view_type="fund_nav_input",
            logical_name=logical_name,
            dataset_id=dataset_id,
        )
        if nav_view is not None:
            dependencies.extend(nav_view["input_observation_ids"])
    return sorted(set(dependencies))


def persist_cluster_control(
    *,
    control_dir: Path,
    store_root: Path = DEFAULT_STORE_ROOT,
    dataset_id: str = DEFAULT_DATASET_ID,
) -> dict[str, Any]:
    specs = _specs(control_dir)
    missing = [str(spec.path) for spec in specs if not spec.path.is_file()]
    if missing:
        raise PolicyClusterPersistenceError("missing control artifacts: " + ", ".join(missing))
    store = LocalResearchStore(store_root)
    round_id = _round_id("policy-cluster-control", specs)
    _register_round(
        store,
        round_id,
        specs,
        source_id=SOURCE_ID,
        source_version=SOURCE_VERSION,
        license_status="unknown",
    )
    observations = {}
    for spec in specs:
        observation, _ = _ensure_observation(
            store,
            round_id,
            spec,
            source_id=SOURCE_ID,
            source_version=SOURCE_VERSION,
        )
        observations[spec.logical_name] = observation
    if store.get_round(round_id)["status"] == "open":
        store.close_round(round_id)
    dependencies = [
        *[observation.observation_id for observation in observations.values()],
        *_source_dependencies(store, dataset_id),
    ]
    views = {
        spec.logical_name: _persist_view(
            store,
            round_id,
            spec,
            observations[spec.logical_name],
            dependencies,
            dataset_id=dataset_id,
        )
        for spec in specs
    }
    errors = store.verify()
    if errors:
        raise PolicyClusterPersistenceError(
            "persistent store verification failed: " + "; ".join(errors)
        )
    return {
        "schema": CODE_VERSION,
        "dataset_id": dataset_id,
        "round_id": round_id,
        "view_count": len(views),
        "views": views,
        "counts": store.counts(),
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control-dir", type=Path, default=DEFAULT_CONTROL_DIR)
    parser.add_argument("--store-root", type=Path, default=DEFAULT_STORE_ROOT)
    parser.add_argument("--dataset-id", default=DEFAULT_DATASET_ID)
    args = parser.parse_args(argv)
    try:
        report = persist_cluster_control(
            control_dir=args.control_dir,
            store_root=args.store_root,
            dataset_id=args.dataset_id,
        )
    except (OSError, LocalResearchStoreError, PolicyClusterPersistenceError) as exc:
        print(f"policy cluster persistence blocked: {exc}")
        return 2
    print(
        "policy cluster control persisted: "
        f"dataset={report['dataset_id']}, views={report['view_count']}, "
        "research_only=true, production_allowed=false, gate_unlock=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
