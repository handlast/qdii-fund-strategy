from __future__ import annotations

import pytest

from scripts.audit_policy_signal_timestamps import (
    TimestampAuditError,
    _normalise_snapshot_dataset_ids,
    compare_publication_dates,
    resolve_snapshot,
)


def test_publication_date_comparison_is_explicit() -> None:
    assert compare_publication_dates("2024-01-02T08:00:00+08:00", "2024-01-02") == "match"
    assert compare_publication_dates("2024-01-03", "2024-01-02") == "mismatch"
    assert compare_publication_dates("", "2024-01-02") == "record_missing"
    assert compare_publication_dates("2024-01-02", "") == "page_missing"


def test_snapshot_resolution_falls_back_to_unique_document_url() -> None:
    snapshot = {
        "snapshot_id": "source-id",
        "final_url": "https://www.moa.gov.cn/doc.htm",
        "content_hash": "a" * 64,
    }

    resolved, method = resolve_snapshot(
        {"snapshot_id": "model-id", "document_url": snapshot["final_url"]},
        {"source-id": snapshot},
        {snapshot["final_url"]: [snapshot]},
    )

    assert resolved == snapshot
    assert method == "document_url"


def test_snapshot_dataset_ids_support_multiple_sources_without_duplicates() -> None:
    assert _normalise_snapshot_dataset_ids(None, ["a", "b"]) == ["a", "b"]
    assert _normalise_snapshot_dataset_ids("a", None) == ["a"]

    with pytest.raises(TimestampAuditError, match="unique"):
        _normalise_snapshot_dataset_ids(None, ["a", "a"])
