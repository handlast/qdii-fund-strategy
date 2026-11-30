from __future__ import annotations

import json
from pathlib import Path

from core.local_research_store import LocalResearchStore
from core.policy_persistence import latest_view_path
from scripts.persist_policy_event_study import persist_event_study


def test_event_study_persists_idempotently(tmp_path: Path) -> None:
    study = tmp_path / "study"
    study.mkdir()
    (study / "event_study_periods.jsonl").write_text(
        json.dumps({"event_date": "2023-01-03", "horizon": 1, "treatment_effect": 0.0}) + "\n",
        encoding="utf-8",
    )
    for filename in ("research_summary.json", "manifest.json"):
        (study / filename).write_text(json.dumps({"research_only": True}) + "\n", encoding="utf-8")

    first = persist_event_study(study_dir=study, store_root=tmp_path / "store", dataset_id="test")
    second = persist_event_study(study_dir=study, store_root=tmp_path / "store", dataset_id="test")

    assert first["round_id"] == second["round_id"]
    assert first["view_count"] == 3
    path = latest_view_path(
        tmp_path / "store",
        view_type="policy_factor_research",
        logical_name="policy.event_study.periods",
        dataset_id="test",
    )
    assert path is not None and path.is_file()
    assert LocalResearchStore(tmp_path / "store").verify() == []
