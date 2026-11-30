"""Persist one local policy-probe expansion into the research store.

The probe files are already immutable local artifacts.  This command only
imports them into the content-addressed store and registers research views;
it performs no network or LLM call and never changes policy-factor Gates.
"""

from __future__ import annotations

import argparse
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
from core.policy_persistence import POLICY_INPUT_VIEW_TYPE  # noqa: E402
from scripts.persist_policy_research import (  # noqa: E402
    FileSpec,
    _ensure_observation,
    _persist_view,
    _register_round,
    _round_id,
)


DEFAULT_EXPANSION_DIR = ROOT / "tmp" / "policy_factor_expansion_20260830_r01"
DEFAULT_DATASET_ID = "policy_factor_expansion_20260831_pilot50"
SOURCE_ID = "local_policy_probe_expansion"
SOURCE_VERSION = "official-policy-luna-pilot-v1"
AUTHORIZATION_REF = "user_request:policy_factor_expansion_20260831"
WINDOW_START = "2024-01-05"
WINDOW_END = "2026-08-03"
AS_OF = "2026-08-31"
CODE_VERSION = "policy-probe-persistence-v1"


class PolicyProbePersistenceError(RuntimeError):
    """Raised when the probe artifact set cannot be imported safely."""


def _specs(expansion_dir: Path) -> list[FileSpec]:
    files = {
        "pilot_proxy": ("red_head_luna_pilot_50.v1.jsonl", "probe_proxy"),
        "pilot_speed": ("red_head_luna_pilot_50_speed.v1.jsonl", "probe_speed"),
        "recovery_smoke": (
            "red_head_luna_recovery_smoke_direct.v1.jsonl",
            "probe_recovery_smoke",
        ),
        "recovery_28": (
            "red_head_luna_recovery_28_direct.v1.jsonl",
            "probe_recovery_28",
        ),
        "failed_candidates": (
            "red_head_failed_29_candidates.jsonl",
            "failed_candidates",
        ),
        "remaining_candidates": (
            "red_head_failed_remaining_28_candidates.jsonl",
            "remaining_candidates",
        ),
        "selected_candidates": (
            "red_head_pilot_50_candidates.jsonl",
            "selected_candidates",
        ),
        "unique_view": (
            "red_head_pilot_50_unique_mixed.v1.jsonl",
            "unique_view",
        ),
        "unique_stats": (
            "red_head_pilot_50_unique_mixed.stats.json",
            "unique_stats",
        ),
        "unique_conflicts": (
            "red_head_pilot_50_unique_mixed.conflicts.jsonl",
            "unique_conflicts",
        ),
        "derived_features": (
            "red_head_pilot_50_unique_mixed.derived_features.v5.jsonl",
            "derived_features",
        ),
        "derived_stats": (
            "red_head_pilot_50_unique_mixed.derived_features.v5.jsonl.stats.json",
            "derived_stats",
        ),
        "target_normalization": (
            "red_head_pilot_50_unique_mixed.target_normalization.v2.jsonl",
            "target_normalization",
        ),
        "normalization_stats": (
            "red_head_pilot_50_unique_mixed.target_normalization.v2.stats.json",
            "normalization_stats",
        ),
        "review_queue": (
            "red_head_pilot_50_unique_mixed.review_queue.v1.jsonl",
            "review_queue",
        ),
        "review_queue_stats": (
            "red_head_pilot_50_unique_mixed.review_queue.v1.stats.json",
            "review_queue_stats",
        ),
    }
    specs: list[FileSpec] = []
    for key, (filename, entity_key) in files.items():
        path = expansion_dir / filename
        specs.append(
            FileSpec(
                logical_name=f"policy.expansion.pilot50.{key}",
                path=path,
                view_type=POLICY_INPUT_VIEW_TYPE,
                entity_type="policy_probe_expansion",
                entity_key=entity_key,
                fields=("raw_bytes", "row_count"),
                window_start=WINDOW_START,
                window_end=WINDOW_END,
                as_of=AS_OF,
            )
        )
    return specs


def persist_policy_probe(
    *,
    expansion_dir: Path,
    store_root: Path = DEFAULT_STORE_ROOT,
    dataset_id: str = DEFAULT_DATASET_ID,
) -> dict[str, Any]:
    specs = _specs(expansion_dir)
    missing = [str(spec.path) for spec in specs if not spec.path.is_file()]
    if missing:
        raise PolicyProbePersistenceError("missing probe artifacts: " + ", ".join(missing))

    store = LocalResearchStore(store_root)
    round_id = _round_id("policy-probe-expansion", specs)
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

    views: dict[str, dict[str, Any]] = {}
    dependencies = [
        observations[spec.logical_name].observation_id for spec in specs
    ]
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
        raise PolicyProbePersistenceError(
            "persistent store verification failed: " + "; ".join(errors)
        )
    return {
        "schema": CODE_VERSION,
        "dataset_id": dataset_id,
        "round_id": round_id,
        "view_count": len(views),
        "store_root": str(store.root),
        "counts": store.counts(),
        "views": views,
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expansion-dir", type=Path, default=DEFAULT_EXPANSION_DIR)
    parser.add_argument("--store-root", type=Path, default=DEFAULT_STORE_ROOT)
    parser.add_argument("--dataset-id", default=DEFAULT_DATASET_ID)
    args = parser.parse_args(argv)
    try:
        report = persist_policy_probe(
            expansion_dir=args.expansion_dir,
            store_root=args.store_root,
            dataset_id=args.dataset_id,
        )
    except (OSError, LocalResearchStoreError, PolicyProbePersistenceError) as exc:
        print(f"policy probe persistence blocked: {exc}")
        return 2
    print(
        "policy probe persisted: "
        f"dataset={report['dataset_id']}, views={report['view_count']}, "
        f"round={report['round_id']}, research_only=true, "
        "production_allowed=false, gate_unlock=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
