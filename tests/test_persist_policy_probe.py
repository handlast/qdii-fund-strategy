from __future__ import annotations

import json
from pathlib import Path

from core.local_research_store import LocalResearchStore
from core.policy_persistence import latest_view_path
from scripts.persist_policy_probe import persist_policy_probe


_FILENAMES = (
    "red_head_luna_pilot_50.v1.jsonl",
    "red_head_luna_pilot_50_speed.v1.jsonl",
    "red_head_luna_recovery_smoke_direct.v1.jsonl",
    "red_head_luna_recovery_28_direct.v1.jsonl",
    "red_head_failed_29_candidates.jsonl",
    "red_head_failed_remaining_28_candidates.jsonl",
    "red_head_pilot_50_candidates.jsonl",
    "red_head_pilot_50_unique_mixed.v1.jsonl",
    "red_head_pilot_50_unique_mixed.stats.json",
    "red_head_pilot_50_unique_mixed.conflicts.jsonl",
    "red_head_pilot_50_unique_mixed.derived_features.v5.jsonl",
    "red_head_pilot_50_unique_mixed.derived_features.v5.jsonl.stats.json",
    "red_head_pilot_50_unique_mixed.target_normalization.v2.jsonl",
    "red_head_pilot_50_unique_mixed.target_normalization.v2.stats.json",
    "red_head_pilot_50_unique_mixed.review_queue.v1.jsonl",
    "red_head_pilot_50_unique_mixed.review_queue.v1.stats.json",
)


def _write_probe_artifacts(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for index, filename in enumerate(_FILENAMES):
        path = root / filename
        if filename.endswith(".json"):
            path.write_text(json.dumps({"index": index}) + "\n", encoding="utf-8")
        else:
            path.write_text(
                json.dumps({"event_date": "2024-01-05", "index": index}) + "\n",
                encoding="utf-8",
            )


def test_probe_artifacts_are_persisted_as_one_dataset(tmp_path: Path) -> None:
    expansion = tmp_path / "expansion"
    _write_probe_artifacts(expansion)
    store_root = tmp_path / "store"
    dataset_id = "pilot-test"

    first = persist_policy_probe(
        expansion_dir=expansion,
        store_root=store_root,
        dataset_id=dataset_id,
    )
    second = persist_policy_probe(
        expansion_dir=expansion,
        store_root=store_root,
        dataset_id=dataset_id,
    )

    assert first["round_id"] == second["round_id"]
    assert first["view_count"] == len(_FILENAMES)
    assert second["view_count"] == len(_FILENAMES)
    assert first["research_only"] is True
    assert first["production_allowed"] is False
    assert first["gate_unlock"] is False
    selected = latest_view_path(
        store_root,
        view_type="policy_input",
        logical_name="policy.expansion.pilot50.unique_view",
        dataset_id=dataset_id,
    )
    assert selected is not None and selected.is_file()
    assert LocalResearchStore(store_root).verify() == []
