"""Persist a policy event-study control as research-only views."""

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
from core.policy_persistence import POLICY_FACTOR_VIEW_TYPE, latest_view  # noqa: E402
from scripts.persist_policy_research import (  # noqa: E402
    FileSpec,
    _ensure_observation,
    _persist_view,
    _register_round,
    _round_id,
)


DEFAULT_STUDY_DIR = ROOT / "tmp" / "policy_event_study_20260831_full403_scope_v4_v2"
DEFAULT_DATASET_ID = "policy_factor_full403_scope_20260831_v4_claimlevel_v2"
SOURCE_ID = "local_policy_event_study"
SOURCE_VERSION = "policy-event-study-v2"
CODE_VERSION = "policy-event-study-persistence-v2"


class PolicyEventStudyPersistenceError(RuntimeError):
    """Raised when an event-study result cannot be persisted."""


def _specs(study_dir: Path) -> list[FileSpec]:
    files = {
        "periods": ("event_study_periods.jsonl", "periods", ("event_date", "horizon", "treatment_effect")),
        "summary": ("research_summary.json", "summary", ("summary",)),
        "manifest": ("manifest.json", "manifest", ("manifest",)),
    }
    return [
        FileSpec(
            logical_name=f"policy.event_study.{key}",
            path=study_dir / filename,
            view_type=POLICY_FACTOR_VIEW_TYPE,
            entity_type="policy_event_study",
            entity_key=entity_key,
            fields=fields,
            window_start="2023-01-03",
            window_end="2023-07-10",
            as_of="2026-08-31",
        )
        for key, (filename, entity_key, fields) in files.items()
    ]


def _source_dependencies(store: LocalResearchStore, dataset_id: str) -> list[str]:
    factor_view = latest_view(
        store.root,
        view_type=POLICY_FACTOR_VIEW_TYPE,
        logical_name="policy.factor.panel",
        dataset_id=dataset_id,
    )
    if factor_view is None:
        return []
    return sorted(set(factor_view["input_observation_ids"]))


def persist_event_study(
    *,
    study_dir: Path,
    store_root: Path = DEFAULT_STORE_ROOT,
    dataset_id: str = DEFAULT_DATASET_ID,
) -> dict[str, Any]:
    specs = _specs(study_dir)
    missing = [str(spec.path) for spec in specs if not spec.path.is_file()]
    if missing:
        raise PolicyEventStudyPersistenceError("missing event-study artifacts: " + ", ".join(missing))
    store = LocalResearchStore(store_root)
    round_id = _round_id("policy-event-study", specs)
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
    views = {}
    for spec in specs:
        views[spec.logical_name] = _persist_view(
            store,
            round_id,
            spec,
            observations[spec.logical_name],
            dependencies,
            dataset_id=dataset_id,
        )
    errors = store.verify()
    if errors:
        raise PolicyEventStudyPersistenceError(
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
    parser.add_argument("--study-dir", type=Path, default=DEFAULT_STUDY_DIR)
    parser.add_argument("--store-root", type=Path, default=DEFAULT_STORE_ROOT)
    parser.add_argument("--dataset-id", default=DEFAULT_DATASET_ID)
    args = parser.parse_args(argv)
    try:
        report = persist_event_study(
            study_dir=args.study_dir,
            store_root=args.store_root,
            dataset_id=args.dataset_id,
        )
    except (OSError, LocalResearchStoreError, PolicyEventStudyPersistenceError) as exc:
        print(f"policy event-study persistence blocked: {exc}")
        return 2
    print(
        "policy event study persisted: "
        f"dataset={report['dataset_id']}, views={report['view_count']}, "
        "research_only=true, production_allowed=false, gate_unlock=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
