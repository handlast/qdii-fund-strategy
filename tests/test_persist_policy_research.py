from __future__ import annotations

from pathlib import Path

import pytest

from core.local_research_store import (
    LocalResearchStore,
    LocalResearchStoreError,
    sha256_bytes,
)
from core.policy_persistence import latest_view_path, latest_view_paths
from scripts.persist_policy_research import FileSpec, _ensure_observation, _persist_view


def test_persisted_view_is_content_addressed_and_discoverable(tmp_path: Path) -> None:
    store = LocalResearchStore(tmp_path / "store")
    store.register_round(
        "round-1",
        source_id="local",
        source_version="v1",
        provider="test",
        retrieval_method="local_import",
        authorization_ref="test",
        license_status="not_applicable",
        scope={"logical_name": "policy.event_panel.events"},
        field_schema={"event_date": {"type": "date"}},
    )
    source = tmp_path / "events.jsonl"
    body = b'{"event_date":"2023-01-03"}\n'
    source.write_bytes(body)
    observation = store.record_observation(
        "round-1",
        entity_type="policy_event_panel",
        entity_key="events",
        field_set=("event_date",),
        status="success",
        body=body,
    )
    spec = FileSpec(
        logical_name="policy.event_panel.events",
        path=source,
        view_type="policy_event_panel",
        entity_type="policy_event_panel",
        entity_key="events",
        fields=("event_date",),
    )

    first = _persist_view(
        store,
        "round-1",
        spec,
        observation,
        [observation.observation_id],
    )
    second = _persist_view(
        store,
        "round-1",
        spec,
        observation,
        [observation.observation_id],
    )

    assert first == second
    assert first["sha256"] == sha256_bytes(body)
    assert latest_view_path(
        store.root,
        view_type="policy_event_panel",
        logical_name="policy.event_panel.events",
    ) == Path(first["path"])
    assert latest_view_paths(
        store.root,
        view_type="policy_event_panel",
        logical_prefix="policy.event_panel.",
    ) == {"policy.event_panel.events": Path(first["path"])}
    assert len(store.list_views(view_type="policy_event_panel")) == 1
    assert store.verify() == []


def _register_round(store: LocalResearchStore, round_id: str) -> None:
    store.register_round(
        round_id,
        source_id="local",
        source_version="v1",
        provider="test",
        retrieval_method="local_import",
        authorization_ref="test",
        license_status="not_applicable",
        scope={"round": round_id},
        field_schema={"event_date": {"type": "date"}},
    )


def _persist_dataset_view(
    store: LocalResearchStore,
    tmp_path: Path,
    round_id: str,
    logical_name: str,
    value: str,
    dataset_id: str | None = None,
) -> None:
    source = tmp_path / f"{value}.jsonl"
    body = f'{{"event_date":"2023-01-03","value":"{value}"}}\n'.encode()
    source.write_bytes(body)
    observation = store.record_observation(
        round_id,
        entity_type="dataset",
        entity_key=logical_name,
        field_set=("event_date", "value"),
        status="success",
        body=body,
    )
    spec = FileSpec(
        logical_name=logical_name,
        path=source,
        view_type="policy_event_panel",
        entity_type="dataset",
        entity_key=logical_name,
        fields=("event_date", "value"),
    )
    _persist_view(
        store,
        round_id,
        spec,
        observation,
        [observation.observation_id],
        dataset_id=dataset_id,
    )


def test_view_set_resolver_rejects_mixed_acquisition_rounds(tmp_path: Path) -> None:
    store = LocalResearchStore(tmp_path / "store")
    _register_round(store, "round-1")
    _register_round(store, "round-2")
    _persist_dataset_view(store, tmp_path, "round-1", "dataset.a", "a-v1", "same")
    _persist_dataset_view(store, tmp_path, "round-1", "dataset.b", "b-v1", "same")
    _persist_dataset_view(store, tmp_path, "round-2", "dataset.a", "a-v2", "same")

    with pytest.raises(LocalResearchStoreError, match="mixed acquisition rounds"):
        latest_view_paths(
            store.root,
            view_type="policy_event_panel",
            logical_prefix="dataset.",
            logical_names=("dataset.a", "dataset.b"),
            dataset_id="same",
            require_complete=True,
            require_common_round=True,
        )


def test_view_set_resolver_allows_cross_round_derived_dependencies(tmp_path: Path) -> None:
    store = LocalResearchStore(tmp_path / "store")
    _register_round(store, "input-round")
    _register_round(store, "artifact-round")

    source_input = tmp_path / "input.jsonl"
    source_input.write_bytes(b'{"value":"input"}\n')
    input_observation = store.record_observation(
        "input-round",
        entity_type="input",
        entity_key="source",
        field_set=("value",),
        status="success",
        body=source_input.read_bytes(),
    )
    source_output = tmp_path / "derived.jsonl"
    source_output.write_bytes(b'{"value":"derived"}\n')
    output_observation = store.record_observation(
        "artifact-round",
        entity_type="derived",
        entity_key="output",
        field_set=("value",),
        status="success",
        body=source_output.read_bytes(),
    )
    spec = FileSpec(
        logical_name="dataset.derived",
        path=source_output,
        view_type="policy_event_panel",
        entity_type="derived",
        entity_key="output",
        fields=("value",),
    )
    _persist_view(
        store,
        "artifact-round",
        spec,
        output_observation,
        [input_observation.observation_id, output_observation.observation_id],
        dataset_id="cross-round",
    )

    selected = latest_view_paths(
        store.root,
        view_type="policy_event_panel",
        logical_prefix="dataset.",
        dataset_id="cross-round",
        require_complete=True,
        require_common_round=True,
    )
    assert selected == {"dataset.derived": Path(selected["dataset.derived"])}


def test_import_round_gets_new_observation_but_reuses_within_round(
    tmp_path: Path,
) -> None:
    store = LocalResearchStore(tmp_path / "store")
    _register_round(store, "round-1")
    _register_round(store, "round-2")
    source = tmp_path / "input.jsonl"
    source.write_bytes(b'{"value":1}\n')
    spec = FileSpec(
        logical_name="dataset.input",
        path=source,
        view_type="policy_input",
        entity_type="dataset",
        entity_key="input",
        fields=("value",),
    )

    first, _ = _ensure_observation(
        store,
        "round-1",
        spec,
        source_id="local",
        source_version="v1",
    )
    second, _ = _ensure_observation(
        store,
        "round-2",
        spec,
        source_id="local",
        source_version="v1",
    )
    second_repeat, _ = _ensure_observation(
        store,
        "round-2",
        spec,
        source_id="local",
        source_version="v1",
    )

    assert first.observation_id != second.observation_id
    assert second_repeat.observation_id == second.observation_id
    assert store.counts()["raw_objects"] == 1
    assert store.counts()["observations"] == 2
    assert store.verify() == []


def test_view_set_resolver_rejects_missing_offline_input(tmp_path: Path) -> None:
    store = LocalResearchStore(tmp_path / "store")
    _register_round(store, "round-1")
    _persist_dataset_view(store, tmp_path, "round-1", "dataset.a", "a-v1", "same")

    with pytest.raises(LocalResearchStoreError, match="view set is incomplete"):
        latest_view_paths(
            store.root,
            view_type="policy_event_panel",
            logical_prefix="dataset.",
            logical_names=("dataset.a", "dataset.b"),
            dataset_id="same",
            require_complete=True,
        )


def test_unqualified_view_resolution_rejects_multiple_datasets(tmp_path: Path) -> None:
    store = LocalResearchStore(tmp_path / "store")
    _register_round(store, "round-1")
    _register_round(store, "round-2")
    _persist_dataset_view(store, tmp_path, "round-1", "dataset.a", "a-v1", "lane-a")
    _persist_dataset_view(store, tmp_path, "round-2", "dataset.a", "a-v2", "lane-b")

    with pytest.raises(LocalResearchStoreError, match="multiple persisted view versions"):
        latest_view_path(
            store.root,
            view_type="policy_event_panel",
            logical_name="dataset.a",
        )
    selected = latest_view_path(
        store.root,
        view_type="policy_event_panel",
        logical_name="dataset.a",
        dataset_id="lane-a",
    )
    assert selected is not None
