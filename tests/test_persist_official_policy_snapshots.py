from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.local_research_store import LocalResearchStore, sha256_bytes
from core.official_policy_sources import OfficialPolicySnapshot
from scripts.persist_official_policy_snapshots import (
    SnapshotPersistenceError,
    persist_snapshots,
)


def _snapshot(root: Path, snapshot_id: str, body: bytes) -> OfficialPolicySnapshot:
    raw = root / "moa_policy" / f"{snapshot_id}.htm"
    raw.parent.mkdir(parents=True, exist_ok=True)
    raw.write_bytes(body)
    return OfficialPolicySnapshot(
        snapshot_id=snapshot_id,
        source_id="moa_policy",
        issuer="农业农村部",
        requested_url=f"https://www.moa.gov.cn/govpublic/test/{snapshot_id}.htm",
        final_url=f"https://www.moa.gov.cn/govpublic/test/{snapshot_id}.htm",
        content_hash=sha256_bytes(body),
        byte_count=len(body),
        media_type="text/html",
        http_status=200,
        retrieved_at="2026-08-30T00:00:00+00:00",
        raw_path=f"moa_policy/{snapshot_id}.htm",
    )


def test_local_official_snapshot_archive_is_idempotent(tmp_path: Path) -> None:
    raw_root = tmp_path / "official"
    snapshots = [
        _snapshot(raw_root, "snap-1", b"<html>one</html>"),
        _snapshot(raw_root, "snap-2", b"<html>two</html>"),
    ]
    manifest = raw_root / "official_snapshots.v1.jsonl"
    manifest.write_text(
        "".join(json.dumps(item.to_dict(), ensure_ascii=False) + "\n" for item in snapshots),
        encoding="utf-8",
    )

    first = persist_snapshots(
        manifest_path=manifest,
        store_root=tmp_path / "store",
        dataset_id="official-test",
    )
    second = persist_snapshots(
        manifest_path=manifest,
        store_root=tmp_path / "store",
        dataset_id="official-test",
    )

    assert first["snapshot_count"] == 2
    assert first["source_count"] == 1
    assert first["view_count"] == 3
    assert second["counts"] == first["counts"]
    store = LocalResearchStore(tmp_path / "store")
    assert store.counts() == {
        "acquisition_rounds": 2,
        "acquisition_attempts": 2,
        "raw_objects": 3,
        "observations": 3,
        "facts": 18,
        "research_views": 3,
    }
    assert store.verify() == []


def test_local_official_snapshot_archive_rejects_changed_raw_bytes(tmp_path: Path) -> None:
    raw_root = tmp_path / "official"
    snapshot = _snapshot(raw_root, "snap-1", b"original")
    manifest = raw_root / "official_snapshots.v1.jsonl"
    manifest.write_text(
        json.dumps(snapshot.to_dict(), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (raw_root / snapshot.raw_path).write_bytes(b"changed")

    with pytest.raises(SnapshotPersistenceError, match="content hash mismatch"):
        persist_snapshots(
            manifest_path=manifest,
            store_root=tmp_path / "store",
            dataset_id="official-test",
        )
