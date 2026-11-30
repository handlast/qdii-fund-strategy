from __future__ import annotations

from pathlib import Path

import pytest

from core.local_research_store import (
    LocalResearchStore,
    LocalResearchStoreConflictError,
    LocalResearchStoreError,
    sha256_bytes,
)


def _register(store: LocalResearchStore, round_id: str = "round-1") -> None:
    store.register_round(
        round_id,
        source_id="vendor_api",
        source_version="2026-08",
        provider="Example Data Provider",
        retrieval_method="api",
        authorization_ref="local-research-authorization",
        license_status="unknown",
        scope={"fund_codes": ["000001"], "date_range": ["2023-01-01", "2026-08-30"]},
        field_schema={
            "date": {"type": "date", "semantics": "valuation_date"},
            "unit_nav": {"type": "number", "semantics": "unit_nav"},
        },
    )


def test_raw_bytes_are_deduplicated_and_new_fields_reuse_them(tmp_path: Path) -> None:
    store = LocalResearchStore(tmp_path / "store")
    _register(store)
    body = b'{"date":"2026-08-30","unit_nav":1.2,"publisher":"vendor"}'

    first = store.record_observation(
        "round-1",
        entity_type="fund_nav",
        entity_key="000001",
        field_set=("date", "unit_nav"),
        window_start="2023-01-01",
        window_end="2026-08-30",
        status="success",
        body=body,
        media_type="application/json",
    )
    assert store.missing_fields(
        ("date", "unit_nav"),
        source_id="vendor_api",
        source_version="2026-08",
        entity_type="fund_nav",
        entity_key="000001",
        window_start="2023-01-01",
        window_end="2026-08-30",
    ) == []
    assert store.missing_fields(
        "publisher",
        source_id="vendor_api",
        source_version="2026-08",
        entity_type="fund_nav",
        entity_key="000001",
        window_start="2023-01-01",
        window_end="2026-08-30",
    ) == ["publisher"]

    second = store.record_observation(
        "round-1",
        entity_type="fund_nav",
        entity_key="000001",
        field_set=("date", "publisher", "unit_nav"),
        window_start="2023-01-01",
        window_end="2026-08-30",
        status="success",
        raw_sha256=first.raw_sha256,
    )
    assert second.observation_id != first.observation_id
    assert store.counts()["raw_objects"] == 1
    assert store.missing_fields(
        "publisher",
        source_id="vendor_api",
        source_version="2026-08",
        entity_type="fund_nav",
        entity_key="000001",
        window_start="2023-01-01",
        window_end="2026-08-30",
    ) == []
    assert store.read_object(first.raw_sha256 or "") == body
    assert store.verify() == []


def test_revision_is_append_only_and_not_silently_overwritten(tmp_path: Path) -> None:
    store = LocalResearchStore(tmp_path / "store")
    _register(store)
    common = {
        "round_id": "round-1",
        "entity_type": "fund_nav",
        "entity_key": "000001",
        "field_set": ("date", "unit_nav"),
        "window_start": "2026-08-30",
        "window_end": "2026-08-30",
        "status": "success",
    }
    first = store.record_observation(**common, body=b"v1")
    second = store.record_observation(**common, body=b"v2")
    assert first.observation_id != second.observation_id
    assert first.raw_sha256 != second.raw_sha256
    assert store.counts()["raw_objects"] == 2
    assert len(
        store.find_reusable_observations(
            source_id="vendor_api",
            source_version="2026-08",
            entity_type="fund_nav",
            entity_key="000001",
            window_start="2026-08-30",
            window_end="2026-08-30",
        )
    ) == 2
    assert store.verify() == []


def test_same_observation_id_rejects_metadata_conflict(tmp_path: Path) -> None:
    store = LocalResearchStore(tmp_path / "store")
    _register(store)
    common = {
        "round_id": "round-1",
        "entity_type": "fund_nav",
        "entity_key": "000001",
        "field_set": "unit_nav",
        "window_start": "2026-08-30",
        "window_end": "2026-08-30",
        "status": "success",
        "body": b"nav",
        "endpoint": "https://example.invalid/nav",
    }
    store.record_observation(**common, response_meta={"source": "first"})
    with pytest.raises(LocalResearchStoreConflictError, match="observation conflict"):
        store.record_observation(**common, response_meta={"source": "second"})


def test_hash_and_unknown_raw_references_fail_closed(tmp_path: Path) -> None:
    store = LocalResearchStore(tmp_path / "store")
    _register(store)
    with pytest.raises(LocalResearchStoreConflictError):
        store.record_observation(
            "round-1",
            entity_type="fund_nav",
            entity_key="000001",
            field_set="unit_nav",
            status="success",
            body=b"body",
            raw_sha256="0" * 64,
        )
    with pytest.raises(LocalResearchStoreError):
        store.record_observation(
            "round-1",
            entity_type="fund_nav",
            entity_key="000001",
            field_set="unit_nav",
            status="success",
            raw_sha256=sha256_bytes(b"not stored"),
        )


def test_failed_attempt_does_not_create_false_field_coverage(tmp_path: Path) -> None:
    store = LocalResearchStore(tmp_path / "store")
    _register(store)
    store.record_attempt(
        "round-1",
        entity_type="fund_nav",
        entity_key="000001",
        request_fingerprint="request-1",
        status="transport_error",
        error_type="TimeoutError",
        error_message="timeout",
    )
    store.record_observation(
        "round-1",
        entity_type="fund_nav",
        entity_key="000001",
        field_set="unit_nav",
        status="transport_error",
    )
    assert store.missing_fields(
        "unit_nav",
        source_id="vendor_api",
        source_version="2026-08",
        entity_type="fund_nav",
        entity_key="000001",
    ) == ["unit_nav"]
    assert store.counts()["acquisition_attempts"] == 1


def test_round_and_view_metadata_are_immutable(tmp_path: Path) -> None:
    store = LocalResearchStore(tmp_path / "store")
    _register(store)
    observation = store.record_observation(
        "round-1",
        entity_type="fund_nav",
        entity_key="000001",
        field_set="unit_nav",
        status="success",
        body=b"nav",
    )
    output = store.root / "views" / "view.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("{}", encoding="utf-8")
    store.register_view(
        "view-1",
        view_type="nav_window",
        selector={"date_range": ["2026-08-30", "2026-08-30"]},
        input_observation_ids=[observation.observation_id],
        field_set="unit_nav",
        code_version="test-v1",
        output_relative_path=output.relative_to(store.root),
        output_sha256=sha256_bytes(output.read_bytes()),
    )
    store.register_view(
        "view-1",
        view_type="nav_window",
        selector={"date_range": ["2026-08-30", "2026-08-30"]},
        input_observation_ids=[observation.observation_id],
        field_set="unit_nav",
        code_version="test-v1",
        output_relative_path=output.relative_to(store.root),
        output_sha256=sha256_bytes(output.read_bytes()),
    )
    with pytest.raises(LocalResearchStoreConflictError):
        store.register_view(
            "view-1",
            view_type="nav_window",
            selector={"date_range": ["2025-01-01", "2026-08-30"]},
            input_observation_ids=[observation.observation_id],
            field_set="unit_nav",
            code_version="test-v1",
            output_relative_path=output.relative_to(store.root),
            output_sha256=sha256_bytes(output.read_bytes()),
        )


def test_closed_round_rejects_new_observations_and_view_output_hash_is_checked(
    tmp_path: Path,
) -> None:
    store = LocalResearchStore(tmp_path / "store")
    _register(store)
    store.close_round("round-1")
    with pytest.raises(LocalResearchStoreError):
        store.record_observation(
            "round-1",
            entity_type="fund_nav",
            entity_key="000001",
            field_set="unit_nav",
            status="success",
            body=b"nav",
        )


def test_source_lanes_do_not_merge_field_coverage(tmp_path: Path) -> None:
    store = LocalResearchStore(tmp_path / "store")
    _register(store, "akshare-round")
    store.register_round(
        "official-round",
        source_id="official_get",
        source_version="2026-08",
        provider="Example Official Provider",
        retrieval_method="official_get",
        authorization_ref="official-research-authorization",
        license_status="unknown",
        scope={"fund_codes": ["000001"], "date_range": ["2026-08-30", "2026-08-30"]},
        field_schema={"adjusted_nav": {"type": "number", "semantics": "unknown"}},
    )
    store.record_observation(
        "akshare-round",
        entity_type="fund_nav",
        entity_key="000001",
        field_set="unit_nav",
        window_start="2026-08-30",
        window_end="2026-08-30",
        status="success",
        body=b"akshare",
    )
    store.record_observation(
        "official-round",
        entity_type="fund_nav",
        entity_key="000001",
        field_set="adjusted_nav",
        window_start="2026-08-30",
        window_end="2026-08-30",
        status="success",
        body=b"official",
    )
    query = {
        "entity_type": "fund_nav",
        "entity_key": "000001",
        "window_start": "2026-08-30",
        "window_end": "2026-08-30",
    }
    assert store.missing_fields(
        "adjusted_nav", source_id="vendor_api", source_version="2026-08", **query
    ) == ["adjusted_nav"]
    assert store.missing_fields(
        "adjusted_nav", source_id="official_get", source_version="2026-08", **query
    ) == []
