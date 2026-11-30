"""Archive local official-policy snapshots into ``LocalResearchStore``.

This command is deliberately offline.  It validates the existing snapshot
manifest against its local raw files, then stores each response as an
immutable observation and research-only view.  It never downloads, approves a
source, or changes a policy-factor dataset.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.official_policy_sources import (  # noqa: E402
    OfficialDownloadError,
    OfficialPolicySnapshot,
    get_official_source,
    validate_official_url,
)
from core.local_research_store import (  # noqa: E402
    DEFAULT_STORE_ROOT,
    LocalResearchStore,
    LocalResearchStoreError,
    canonical_json,
    sha256_bytes,
)


DEFAULT_MANIFEST = (
    ROOT / "data" / "raw" / "policy" / "official" / "official_snapshots.v1.jsonl"
)
DEFAULT_DATASET_ID = "official_policy_snapshots_20260830_r01"
DEFAULT_AUTHORIZATION = "user_request:local_official_snapshot_persistence_20260830"
PERSISTENCE_VERSION = "official-policy-snapshot-persistence-v1"
SNAPSHOT_VIEW_TYPE = "policy_official_snapshot"
MANIFEST_VIEW_TYPE = "policy_official_manifest"


class SnapshotPersistenceError(RuntimeError):
    """Raised when the local snapshot archive cannot be verified safely."""


def _safe_name(value: str) -> str:
    return "".join(char if char.isalnum() or char in "._-" else "_" for char in value)


def _read_manifest(
    manifest_path: Path,
) -> tuple[list[tuple[OfficialPolicySnapshot, Path, bytes]], bytes, str]:
    if not manifest_path.is_file():
        raise SnapshotPersistenceError(f"snapshot manifest is missing: {manifest_path}")
    manifest_body = manifest_path.read_bytes()
    manifest_hash = sha256_bytes(manifest_body)
    raw_root = manifest_path.parent.resolve()
    records: list[tuple[OfficialPolicySnapshot, Path, bytes]] = []
    seen: set[str] = set()
    try:
        lines = manifest_body.decode("utf-8").splitlines()
    except UnicodeDecodeError as exc:
        raise SnapshotPersistenceError(
            f"snapshot manifest is not UTF-8: {manifest_path}"
        ) from exc
    for line_number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            snapshot = OfficialPolicySnapshot.from_dict(json.loads(line))
        except (
            json.JSONDecodeError,
            OfficialDownloadError,
            SnapshotPersistenceError,
        ) as exc:
            raise SnapshotPersistenceError(
                f"invalid snapshot manifest at {manifest_path}:{line_number}"
            ) from exc
        if snapshot.snapshot_id in seen:
            raise SnapshotPersistenceError(
                f"duplicate snapshot_id in manifest: {snapshot.snapshot_id}"
            )
        seen.add(snapshot.snapshot_id)
        if snapshot.research_only is not True or snapshot.official_evidence is not False:
            raise SnapshotPersistenceError(
                f"snapshot has unsafe permission flags: {snapshot.snapshot_id}"
            )
        if not snapshot.retrieved_at.strip():
            raise SnapshotPersistenceError(
                f"snapshot retrieved_at is missing: {snapshot.snapshot_id}"
            )
        if not re.fullmatch(r"[0-9a-fA-F]{64}", str(snapshot.content_hash)):
            raise SnapshotPersistenceError(
                f"snapshot content_hash is invalid: {snapshot.snapshot_id}"
            )
        try:
            expected_byte_count = int(snapshot.byte_count)
        except (TypeError, ValueError) as exc:
            raise SnapshotPersistenceError(
                f"snapshot byte_count is invalid: {snapshot.snapshot_id}"
            ) from exc
        if expected_byte_count < 0:
            raise SnapshotPersistenceError(
                f"snapshot byte_count is negative: {snapshot.snapshot_id}"
            )
        try:
            get_official_source(snapshot.source_id)
            validate_official_url(snapshot.requested_url, source_id=snapshot.source_id)
            validate_official_url(snapshot.final_url, source_id=snapshot.source_id)
        except (KeyError, ValueError) as exc:
            raise SnapshotPersistenceError(
                f"snapshot source metadata is invalid: {snapshot.snapshot_id}"
            ) from exc
        relative = Path(snapshot.raw_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise SnapshotPersistenceError(
                f"snapshot raw_path escapes manifest root: {snapshot.snapshot_id}"
            )
        raw_path = (raw_root / relative).resolve()
        try:
            raw_path.relative_to(raw_root)
        except ValueError as exc:
            raise SnapshotPersistenceError(
                f"snapshot raw_path escapes manifest root: {snapshot.snapshot_id}"
            ) from exc
        if not raw_path.is_file():
            raise SnapshotPersistenceError(
                f"snapshot raw file is missing: {snapshot.snapshot_id}: {raw_path}"
            )
        body = raw_path.read_bytes()
        if sha256_bytes(body) != snapshot.content_hash.lower():
            raise SnapshotPersistenceError(
                f"snapshot content hash mismatch: {snapshot.snapshot_id}"
            )
        if len(body) != expected_byte_count:
            raise SnapshotPersistenceError(
                f"snapshot byte count mismatch: {snapshot.snapshot_id}"
            )
        records.append((snapshot, raw_path, body))
    if not records:
        raise SnapshotPersistenceError(f"snapshot manifest is empty: {manifest_path}")
    return records, manifest_body, manifest_hash


def _atomic_write(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as handle:
            temporary = Path(handle.name)
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def _view_output(
    store: LocalResearchStore,
    *,
    snapshot_id: str,
    digest: str,
    body: bytes,
    suffix: str,
) -> Path:
    extension = suffix.lower() if re.fullmatch(r"\.[a-z0-9]{1,8}", suffix.lower()) else ".blob"
    relative = (
        Path("views")
        / SNAPSHOT_VIEW_TYPE
        / f"{_safe_name(snapshot_id)}.{digest[:16]}{extension}"
    )
    target = store.root / relative
    if target.is_file():
        if sha256_bytes(target.read_bytes()) != digest:
            raise SnapshotPersistenceError(f"immutable view content conflict: {target}")
    else:
        _atomic_write(target, body)
    return relative


def _record_snapshot(
    store: LocalResearchStore,
    *,
    round_id: str,
    snapshot: OfficialPolicySnapshot,
    raw_path: Path,
    body: bytes,
    dataset_id: str,
) -> str | None:
    digest = sha256_bytes(body)
    round_info = store.get_round(round_id)
    reusable = store.find_reusable_observations(
        source_id=round_info["source_id"],
        source_version=round_info["source_version"],
        entity_type="official_policy_snapshot",
        entity_key=snapshot.snapshot_id,
    )
    observation_id = next(
        (
            str(item["observation_id"])
            for item in reusable
            if str(item.get("raw_sha256") or "").lower() == digest
        ),
        None,
    )
    status = (
        "success"
        if snapshot.http_status is None or 200 <= int(snapshot.http_status) < 400
        else "http_error"
    )
    if observation_id is None:
        request = {
            "source_id": snapshot.source_id,
            "snapshot_id": snapshot.snapshot_id,
            "requested_url": snapshot.requested_url,
            "final_url": snapshot.final_url,
            "content_hash": digest,
        }
        request_fingerprint = sha256_bytes(canonical_json(request).encode("utf-8"))
        store.record_attempt(
            round_id,
            entity_type="official_policy_snapshot",
            entity_key=snapshot.snapshot_id,
            request_fingerprint=request_fingerprint,
            status=status,
            endpoint=snapshot.requested_url,
            method="GET",
            requested_at=snapshot.retrieved_at,
        )
        observation = store.record_observation(
            round_id,
            entity_type="official_policy_snapshot",
            entity_key=snapshot.snapshot_id,
            field_set=(
                "snapshot_id",
                "source_id",
                "requested_url",
                "final_url",
                "retrieved_at",
                "content_hash",
                "byte_count",
                "media_type",
                "http_status",
                "raw_bytes",
            ),
            endpoint=snapshot.requested_url,
            method="GET",
            status=status,
            body=body,
            media_type=snapshot.media_type,
            http_status=snapshot.http_status,
            retrieved_at=snapshot.retrieved_at,
            response_meta={
                "snapshot_id": snapshot.snapshot_id,
                "source_id": snapshot.source_id,
                "issuer": snapshot.issuer,
                "requested_url": snapshot.requested_url,
                "final_url": snapshot.final_url,
                "retrieved_at": snapshot.retrieved_at,
                "manifest_raw_path": str(raw_path),
                "content_hash": digest,
                "byte_count": len(body),
                "media_type": snapshot.media_type,
                "http_status": snapshot.http_status,
                "official_evidence": False,
                "research_only": True,
                "production_allowed": False,
                "gate_unlock": False,
            },
        )
        observation_id = observation.observation_id
    if status != "success":
        return None
    for field, value in {
        "snapshot.id": snapshot.snapshot_id,
        "snapshot.source_id": snapshot.source_id,
        "snapshot.requested_url": snapshot.requested_url,
        "snapshot.final_url": snapshot.final_url,
        "snapshot.retrieved_at": snapshot.retrieved_at,
        "snapshot.content_hash": digest,
        "snapshot.byte_count": len(body),
        "snapshot.media_type": snapshot.media_type,
        "snapshot.http_status": snapshot.http_status,
    }.items():
        store.record_fact(
            observation_id,
            field_name=field,
            value=value,
            parser_id="persist_official_policy_snapshots",
            parser_version=PERSISTENCE_VERSION,
            locator=str(raw_path),
        )
    relative = _view_output(
        store,
        snapshot_id=snapshot.snapshot_id,
        digest=digest,
        body=body,
        suffix=raw_path.suffix,
    )
    view_id = (
        f"{SNAPSHOT_VIEW_TYPE}:{snapshot.snapshot_id}:{digest[:16]}"
        f":dataset:{_safe_name(dataset_id)}"
    )
    store.register_view(
        view_id,
        view_type=SNAPSHOT_VIEW_TYPE,
        selector={
            "logical_name": f"policy.official_snapshot.{snapshot.snapshot_id}",
            "dataset_id": dataset_id,
            "source_id": snapshot.source_id,
            "requested_url": snapshot.requested_url,
            "retrieved_at": snapshot.retrieved_at,
            "content_sha256": digest,
        },
        input_observation_ids=[observation_id],
        field_set=("raw_bytes", "snapshot_metadata"),
        code_version=PERSISTENCE_VERSION,
        output_relative_path=relative,
        output_sha256=digest,
        status="research_only",
    )
    return observation_id


def persist_snapshots(
    *,
    manifest_path: Path,
    store_root: Path | str = DEFAULT_STORE_ROOT,
    dataset_id: str = DEFAULT_DATASET_ID,
    authorization_ref: str = DEFAULT_AUTHORIZATION,
) -> dict[str, Any]:
    records, manifest_body, manifest_hash = _read_manifest(manifest_path)
    dataset_id = str(dataset_id or "").strip()
    if not dataset_id:
        raise SnapshotPersistenceError("dataset_id is required")
    store = LocalResearchStore(store_root)
    groups: dict[str, list[tuple[OfficialPolicySnapshot, Path, bytes]]] = defaultdict(list)
    for record in records:
        groups[record[0].source_id].append(record)

    manifest_round_id = f"official-snapshot-manifest-{manifest_hash[:16]}"
    store.register_round(
        manifest_round_id,
        source_id="official_policy_snapshot_manifest",
        source_version=f"{PERSISTENCE_VERSION}:{manifest_hash[:16]}",
        provider="local_snapshot_manifest",
        retrieval_method="local_manifest_import",
        authorization_ref=authorization_ref,
        license_status="not_applicable",
        scope={
            "manifest_path": str(manifest_path.resolve()),
            "manifest_sha256": manifest_hash,
            "snapshot_count": len(records),
            "dataset_id": dataset_id,
        },
        field_schema={"snapshot_manifest": {"type": "jsonl", "semantics": "source_metadata"}},
    )
    manifest_round = store.get_round(manifest_round_id)
    reusable_manifest = store.find_reusable_observations(
        source_id=manifest_round["source_id"],
        source_version=manifest_round["source_version"],
        entity_type="official_policy_snapshot_manifest",
        entity_key=manifest_path.name,
    )
    manifest_observation_id = next(
        (
            str(item["observation_id"])
            for item in reusable_manifest
            if str(item.get("raw_sha256") or "").lower() == manifest_hash
        ),
        None,
    )
    if manifest_observation_id is None:
        manifest_observation = store.record_observation(
            manifest_round_id,
            entity_type="official_policy_snapshot_manifest",
            entity_key=manifest_path.name,
            field_set=("snapshot_id", "source_id", "raw_path", "content_hash"),
            endpoint=str(manifest_path.resolve()),
            method="FILE",
            status="success",
            body=manifest_body,
            media_type="application/jsonl",
            retrieved_at=records[0][0].retrieved_at,
            response_meta={
                "manifest_path": str(manifest_path.resolve()),
                "manifest_sha256": manifest_hash,
                "snapshot_count": len(records),
                "dataset_id": dataset_id,
                "official_evidence": False,
                "research_only": True,
                "production_allowed": False,
                "gate_unlock": False,
            },
        )
        manifest_observation_id = manifest_observation.observation_id
    manifest_relative = _view_output(
        store,
        snapshot_id=f"manifest-{manifest_hash[:24]}",
        digest=manifest_hash,
        body=manifest_body,
        suffix=".jsonl",
    )
    store.register_view(
        f"{MANIFEST_VIEW_TYPE}:{manifest_hash[:16]}:dataset:{_safe_name(dataset_id)}",
        view_type=MANIFEST_VIEW_TYPE,
        selector={
            "logical_name": "policy.official_snapshot_manifest",
            "dataset_id": dataset_id,
            "content_sha256": manifest_hash,
        },
        input_observation_ids=[manifest_observation_id],
        field_set=("raw_bytes", "snapshot_manifest"),
        code_version=PERSISTENCE_VERSION,
        output_relative_path=manifest_relative,
        output_sha256=manifest_hash,
        status="research_only",
    )
    store.close_round(manifest_round_id)

    source_rounds: dict[str, str] = {}
    observation_count = 0
    view_count = 1
    for source_id, source_records in sorted(groups.items()):
        source_round_id = f"official-snapshots-{_safe_name(source_id)}-{manifest_hash[:16]}"
        source_rounds[source_id] = source_round_id
        source = get_official_source(source_id)
        store.register_round(
            source_round_id,
            source_id=source_id,
            source_version=f"{PERSISTENCE_VERSION}:{manifest_hash[:16]}",
            provider=source.issuer,
            retrieval_method="local_snapshot_import",
            authorization_ref=authorization_ref,
            license_status="unknown",
            license_locator=source.landing_url,
            scope={
                "manifest_sha256": manifest_hash,
                "dataset_id": dataset_id,
                "snapshot_ids": sorted(item[0].snapshot_id for item in source_records),
                "snapshot_count": len(source_records),
                "official_evidence": False,
            },
            field_schema={
                "raw_bytes": {"type": "bytes", "semantics": "immutable_response_body"},
                "snapshot_metadata": {"type": "manifest_record", "semantics": "transport_metadata"},
            },
        )
        for snapshot, raw_path, body in source_records:
            if _record_snapshot(
                store,
                round_id=source_round_id,
                snapshot=snapshot,
                raw_path=raw_path,
                body=body,
                dataset_id=dataset_id,
            ):
                observation_count += 1
                view_count += 1
        store.close_round(source_round_id)

    errors = store.verify()
    if errors:
        raise SnapshotPersistenceError(
            "persistent source snapshot verification failed: " + "; ".join(errors)
        )
    return {
        "schema": PERSISTENCE_VERSION,
        "dataset_id": dataset_id,
        "manifest": str(manifest_path.resolve()),
        "manifest_sha256": manifest_hash,
        "snapshot_count": len(records),
        "source_count": len(groups),
        "source_rounds": source_rounds,
        "success_observation_count": observation_count,
        "view_count": view_count,
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "network_calls": 0,
        "llm_calls": 0,
        "store_root": str(store.root),
        "counts": store.counts(),
        "verify_errors": [],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--store-root", type=Path, default=DEFAULT_STORE_ROOT)
    parser.add_argument("--dataset-id", default=DEFAULT_DATASET_ID)
    parser.add_argument("--authorization-ref", default=DEFAULT_AUTHORIZATION)
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        report = persist_snapshots(
            manifest_path=args.manifest,
            store_root=args.store_root,
            dataset_id=args.dataset_id,
            authorization_ref=args.authorization_ref,
        )
    except (OSError, ValueError, LocalResearchStoreError, SnapshotPersistenceError) as exc:
        print(f"official policy snapshot persistence blocked: {exc}")
        return 2
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    print(
        "official policy snapshots persisted: "
        f"snapshots={report['snapshot_count']}, sources={report['source_count']}, "
        f"views={report['view_count']}, network_calls=0, llm_calls=0, "
        "research_only=true, production_allowed=false, gate_unlock=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
