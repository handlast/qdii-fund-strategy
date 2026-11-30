from __future__ import annotations

import json
from pathlib import Path

from core.local_research_store import LocalResearchStore
from core.policy_persistence import latest_view_path
from scripts.persist_policy_cluster_control import persist_cluster_control


def _write_control_files(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / "cluster_ic_periods.jsonl").write_text(
        json.dumps({"event_date": "2024-01-01", "horizon": 1, "ic": 0.1}) + "\n",
        encoding="utf-8",
    )
    for filename in ("research_summary.json", "manifest.json"):
        (root / filename).write_text(json.dumps({"research_only": True}) + "\n", encoding="utf-8")


def test_cluster_control_persists_idempotently(tmp_path: Path) -> None:
    control = tmp_path / "control"
    _write_control_files(control)
    first = persist_cluster_control(
        control_dir=control,
        store_root=tmp_path / "store",
        dataset_id="cluster-test",
    )
    second = persist_cluster_control(
        control_dir=control,
        store_root=tmp_path / "store",
        dataset_id="cluster-test",
    )

    assert first["round_id"] == second["round_id"]
    assert first["view_count"] == 3
    path = latest_view_path(
        tmp_path / "store",
        view_type="policy_factor_research",
        logical_name="policy.cluster_control.periods",
        dataset_id="cluster-test",
    )
    assert path is not None and path.is_file()
    assert LocalResearchStore(tmp_path / "store").verify() == []
