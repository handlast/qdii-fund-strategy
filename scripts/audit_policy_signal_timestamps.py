"""Cross-check policy publication dates against local source snapshots.

This is a read-only evidence audit.  A matching page ``PubDate`` supports the
publication-date field, but it is intentionally not promoted to a historical
signal-availability timestamp: the local snapshot was retrieved later.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.official_policy_probe import parse_official_policy_html  # noqa: E402
from core.local_research_store import LocalResearchStore  # noqa: E402


DEFAULT_RECORDS = ROOT / "tmp" / "policy_factor_union_20260830_r01" / "clean_records.jsonl"
DEFAULT_SNAPSHOTS = (
    ROOT / "data" / "raw" / "policy" / "official" / "official_snapshots.v1.jsonl"
)
DEFAULT_OUTPUT_DIR = ROOT / "tmp" / "policy_signal_timestamp_audit_20260830_r01"


class TimestampAuditError(RuntimeError):
    """Raised when timestamp audit inputs violate their local contract."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _date_only(value: object) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        return None


def _retrieval_date(value: object) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return _date_only(text)


def compare_publication_dates(
    record_published_at: object,
    page_published_at: object,
) -> str:
    record_date = _date_only(record_published_at)
    page_date = _date_only(page_published_at)
    if record_date is None and page_date is None:
        return "both_missing"
    if record_date is None:
        return "record_missing"
    if page_date is None:
        return "page_missing"
    return "match" if record_date == page_date else "mismatch"


def resolve_snapshot(
    record: Mapping[str, Any],
    snapshots_by_id: Mapping[str, Mapping[str, Any]],
    snapshots_by_url: Mapping[str, list[Mapping[str, Any]]],
) -> tuple[Mapping[str, Any] | None, str]:
    """Resolve model records to source snapshots without guessing."""

    snapshot_id = str(record.get("snapshot_id") or "").strip()
    direct = snapshots_by_id.get(snapshot_id)
    if direct is not None:
        return direct, "snapshot_id"
    url = str(record.get("document_url") or "").strip()
    candidates = list(snapshots_by_url.get(url, ()))
    if len(candidates) == 1:
        return candidates[0], "document_url"
    expected_hashes = {
        str(record.get(field) or "").strip().lower()
        for field in ("snapshot_content_hash", "body_hash")
        if str(record.get(field) or "").strip()
    }
    hashed = [
        candidate
        for candidate in candidates
        if str(candidate.get("content_hash") or "").lower() in expected_hashes
    ]
    if len(hashed) == 1:
        return hashed[0], "document_url+content_hash"
    if len(candidates) > 1:
        return None, "ambiguous_document_url"
    return None, "unresolved"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise TimestampAuditError(f"missing JSONL input: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise TimestampAuditError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise TimestampAuditError(f"JSONL row is not an object at {path}:{line_number}")
        rows.append(value)
    return rows


def audit_timestamps(
    records_path: Path,
    snapshot_manifest_path: Path,
    *,
    snapshot_body_paths: Mapping[str, Path] | None = None,
) -> dict[str, Any]:
    records = _read_jsonl(records_path)
    snapshots = _read_jsonl(snapshot_manifest_path)
    snapshot_by_id: dict[str, dict[str, Any]] = {}
    for row in snapshots:
        snapshot_id = str(row.get("snapshot_id") or "").strip()
        if not snapshot_id or snapshot_id in snapshot_by_id:
            raise TimestampAuditError(f"missing or duplicate snapshot_id: {snapshot_id!r}")
        snapshot_by_id[snapshot_id] = row
    snapshots_by_url: dict[str, list[dict[str, Any]]] = {}
    for snapshot in snapshots:
        for url in {
            str(snapshot.get(field) or "").strip()
            for field in ("requested_url", "final_url")
        }:
            if url:
                snapshots_by_url.setdefault(url, []).append(snapshot)

    raw_root = snapshot_manifest_path.parent.resolve()
    audit_rows: list[dict[str, Any]] = []
    status_counts: Counter[str] = Counter()
    for record in records:
        snapshot_id = str(record.get("snapshot_id") or "").strip()
        snapshot, snapshot_match_method = resolve_snapshot(
            record, snapshot_by_id, snapshots_by_url
        )
        row: dict[str, Any] = {
            "record_id": record.get("record_id"),
            "candidate_id": record.get("candidate_id"),
            "snapshot_id": snapshot_id,
            "snapshot_match_method": snapshot_match_method,
            "document_url": record.get("document_url"),
            "record_published_at": record.get("published_at"),
            "availability_status": "publication_date_candidate_only",
            "historical_availability_verified": False,
            "research_only": True,
            "official_evidence": False,
            "production_allowed": False,
            "gate_unlock": False,
        }
        if snapshot is None:
            row["status"] = (
                "snapshot_ambiguous"
                if snapshot_match_method == "ambiguous_document_url"
                else "snapshot_missing"
            )
            status_counts[row["status"]] += 1
            audit_rows.append(row)
            continue
        if snapshot_body_paths is None:
            relative = Path(str(snapshot.get("raw_path") or ""))
            raw_path = (raw_root / relative).resolve()
            try:
                raw_path.relative_to(raw_root)
            except ValueError as exc:
                raise TimestampAuditError(
                    f"snapshot path escapes root: {snapshot_id}"
                ) from exc
        else:
            raw_path = snapshot_body_paths.get(snapshot_id)
            if raw_path is None:
                row["status"] = "snapshot_missing"
                status_counts[row["status"]] += 1
                audit_rows.append(row)
                continue
        if not raw_path.is_file():
            row["status"] = "raw_file_missing"
            status_counts[row["status"]] += 1
            audit_rows.append(row)
            continue
        body = raw_path.read_bytes()
        body_hash = hashlib.sha256(body).hexdigest()
        row["snapshot_content_hash"] = snapshot.get("content_hash")
        row["raw_hash_matches_manifest"] = body_hash == str(snapshot.get("content_hash") or "").lower()
        parsed = parse_official_policy_html(body.decode("utf-8", errors="replace"))
        page_date = parsed.pub_date
        record_date = record.get("published_at") or (
            record.get("document_extraction") or {}
        ).get("published_at")
        comparison = compare_publication_dates(record_date, page_date)
        row.update(
            {
                "page_published_at": page_date,
                "publication_comparison": comparison,
                "snapshot_retrieved_at": snapshot.get("retrieved_at"),
                "retrieval_after_page_publication": (
                    _retrieval_date(snapshot.get("retrieved_at")) is None
                    or page_date is None
                    or _retrieval_date(snapshot.get("retrieved_at")) >= page_date
                ),
                "raw_path": str(raw_path),
            }
        )
        row["status"] = {
            "match": "page_pubdate_matches",
            "mismatch": "published_date_mismatch",
            "page_missing": "page_pubdate_missing",
            "record_missing": "record_published_date_missing",
            "both_missing": "both_publication_dates_missing",
        }[comparison]
        if not row["raw_hash_matches_manifest"]:
            row["status"] = "snapshot_hash_mismatch"
        status_counts[row["status"]] += 1
        audit_rows.append(row)

    return {
        "schema": "policy-signal-timestamp-audit-v1",
        "records_path": str(records_path.resolve()),
        "records_sha256": _sha256(records_path),
        "snapshot_manifest_path": str(snapshot_manifest_path.resolve()),
        "snapshot_manifest_sha256": _sha256(snapshot_manifest_path),
        "record_count": len(records),
        "snapshot_manifest_count": len(snapshots),
        "status_counts": dict(sorted(status_counts.items())),
        "publication_date_match_count": status_counts["page_pubdate_matches"],
        "publication_date_mismatch_count": status_counts["published_date_mismatch"],
        "snapshot_hash_mismatch_count": status_counts["snapshot_hash_mismatch"],
        "availability_contract": {
            "historical_signal_availability_verified": False,
            "reason": "local snapshot retrieval time is retrospective; page PubDate is only a publication-date candidate",
        },
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "rows": audit_rows,
    }


def _checked_view_path(root: Path, view: Mapping[str, Any]) -> Path:
    path = (root / str(view["output_relative_path"])).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise TimestampAuditError(
            f"persisted view escapes store root: {view.get('view_id')}"
        ) from exc
    if not path.is_file():
        raise TimestampAuditError(f"persisted view output is missing: {path}")
    if _sha256(path) != str(view.get("output_sha256") or "").lower():
        raise TimestampAuditError(f"persisted view hash mismatch: {view.get('view_id')}")
    return path


def _persisted_view_index(
    store_root: Path,
    *,
    view_type: str,
    dataset_id: str,
) -> dict[str, Path]:
    root = store_root.resolve()
    if not (root / "catalog.sqlite3").is_file():
        raise TimestampAuditError(f"persistent store catalog not found: {root / 'catalog.sqlite3'}")
    store = LocalResearchStore(root)
    selected: dict[str, dict[str, Any]] = {}
    for view in store.list_views(view_type=view_type):
        selector = view.get("selector")
        if not isinstance(selector, Mapping) or selector.get("dataset_id") != dataset_id:
            continue
        logical_name = str(selector.get("logical_name") or "").strip()
        if not logical_name:
            continue
        prior = selected.get(logical_name)
        if prior is None or (str(view.get("created_at", "")), view["view_id"]) > (
            str(prior.get("created_at", "")), prior["view_id"]
        ):
            selected[logical_name] = view
    return {name: _checked_view_path(root, view) for name, view in selected.items()}


def _normalise_snapshot_dataset_ids(
    snapshot_dataset_id: str | None,
    snapshot_dataset_ids: Sequence[str] | None,
) -> list[str]:
    if snapshot_dataset_id and snapshot_dataset_ids:
        raise TimestampAuditError(
            "supply snapshot_dataset_id or snapshot_dataset_ids, not both"
        )
    values = (
        [snapshot_dataset_id]
        if snapshot_dataset_id
        else [str(value).strip() for value in snapshot_dataset_ids or []]
    )
    values = [str(value).strip() for value in values if str(value).strip()]
    if not values:
        raise TimestampAuditError("at least one snapshot dataset is required")
    if len(values) != len(set(values)):
        raise TimestampAuditError("snapshot dataset IDs must be unique")
    return values


def audit_persisted_timestamps(
    *,
    records_store_root: Path,
    records_dataset_id: str,
    snapshot_store_root: Path,
    snapshot_dataset_id: str | None = None,
    snapshot_dataset_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    dataset_ids = _normalise_snapshot_dataset_ids(
        snapshot_dataset_id, snapshot_dataset_ids
    )
    records_index = _persisted_view_index(
        records_store_root,
        view_type="policy_input",
        dataset_id=records_dataset_id,
    )
    try:
        records_path = records_index["policy.clean_records"]
    except KeyError as exc:
        raise TimestampAuditError(f"required persisted timestamp input is missing: {exc}") from exc
    snapshots_by_id: dict[str, dict[str, Any]] = {}
    body_paths: dict[str, Path] = {}
    for dataset_id in dataset_ids:
        snapshot_manifest_index = _persisted_view_index(
            snapshot_store_root,
            view_type="policy_official_manifest",
            dataset_id=dataset_id,
        )
        snapshot_index = _persisted_view_index(
            snapshot_store_root,
            view_type="policy_official_snapshot",
            dataset_id=dataset_id,
        )
        try:
            manifest_path = snapshot_manifest_index["policy.official_snapshot_manifest"]
        except KeyError as exc:
            raise TimestampAuditError(
                f"required persisted timestamp input is missing for dataset {dataset_id}: {exc}"
            ) from exc
        dataset_snapshot_ids: set[str] = set()
        for row in _read_jsonl(manifest_path):
            snapshot_id = str(row.get("snapshot_id") or "").strip()
            if not snapshot_id:
                continue
            if snapshot_id in dataset_snapshot_ids:
                raise TimestampAuditError(
                    f"duplicate snapshot manifests in dataset {dataset_id}: {snapshot_id}"
                )
            dataset_snapshot_ids.add(snapshot_id)
            prior = snapshots_by_id.get(snapshot_id)
            if prior is not None and prior != row:
                raise TimestampAuditError(
                    f"conflicting snapshot manifests across datasets: {snapshot_id}"
                )
            snapshots_by_id[snapshot_id] = row
        for logical_name, path in snapshot_index.items():
            snapshot_id = logical_name.split("policy.official_snapshot.", 1)[-1]
            prior_path = body_paths.get(snapshot_id)
            if prior_path is not None and _sha256(prior_path) != _sha256(path):
                raise TimestampAuditError(
                    f"conflicting snapshot bodies across datasets: {snapshot_id}"
                )
            body_paths[snapshot_id] = path

    merged_hash = hashlib.sha256(
        _canonical(
            [snapshots_by_id[snapshot_id] for snapshot_id in sorted(snapshots_by_id)]
        ).encode("utf-8")
    ).hexdigest()
    merge_root = Path(r"D:\tmp") / f"policy_timestamp_snapshot_union_{merged_hash[:16]}"
    merge_root.mkdir(parents=True, exist_ok=True)
    manifest_path = merge_root / "merged_snapshot_manifest.jsonl"
    manifest_path.write_text(
        "".join(
            _canonical(snapshots_by_id[snapshot_id]) + "\n"
            for snapshot_id in sorted(snapshots_by_id)
        ),
        encoding="utf-8",
        newline="\n",
    )
    report = audit_timestamps(
        records_path,
        manifest_path,
        snapshot_body_paths=body_paths,
    )
    report["records_source"] = "persistent_store_view"
    report["snapshot_source"] = "persistent_store_view"
    report["records_dataset_id"] = records_dataset_id
    report["snapshot_dataset_id"] = dataset_ids[0] if len(dataset_ids) == 1 else None
    report["snapshot_dataset_ids"] = dataset_ids
    report["snapshot_dataset_union"] = len(dataset_ids) > 1
    report["merged_snapshot_manifest_path"] = str(manifest_path.resolve())
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--records", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument("--snapshots", type=Path, default=DEFAULT_SNAPSHOTS)
    parser.add_argument("--records-store-root", type=Path, default=None)
    parser.add_argument("--records-dataset-id", default=None)
    parser.add_argument("--snapshot-store-root", type=Path, default=None)
    parser.add_argument(
        "--snapshot-dataset-id",
        action="append",
        dest="snapshot_dataset_ids",
        default=None,
        help="snapshot dataset ID; repeat to combine immutable snapshot datasets",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args(argv)
    try:
        if bool(args.records_store_root) != bool(args.records_dataset_id):
            raise TimestampAuditError(
                "--records-store-root and --records-dataset-id must be supplied together"
            )
        if bool(args.snapshot_store_root) != bool(args.snapshot_dataset_ids):
            raise TimestampAuditError(
                "--snapshot-store-root and --snapshot-dataset-id must be supplied together"
            )
        if args.records_store_root is not None and args.snapshot_store_root is not None:
            report = audit_persisted_timestamps(
                records_store_root=args.records_store_root,
                records_dataset_id=args.records_dataset_id,
                snapshot_store_root=args.snapshot_store_root,
                snapshot_dataset_ids=args.snapshot_dataset_ids,
            )
        elif args.records_store_root is not None or args.snapshot_store_root is not None:
            raise TimestampAuditError(
                "persistent records and snapshot inputs must be supplied together"
            )
        else:
            report = audit_timestamps(args.records, args.snapshots)
        args.output_dir.mkdir(parents=True, exist_ok=True)
        (args.output_dir / "timestamp_audit.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except (OSError, ValueError, TimestampAuditError) as exc:
        print(f"policy signal timestamp audit blocked: {exc}")
        return 2
    print(
        "policy signal timestamp audit: "
        f"records={report['record_count']}, matches={report['publication_date_match_count']}, "
        f"mismatches={report['publication_date_mismatch_count']}, "
        "historical_availability_verified=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
