"""Run the resumable mixed-equity fund classification research batch.

The command intentionally has no production or Gate side effects.  It calls
AKShare only through ``core.fund_classification.AKShareClassificationSource``
and writes only the independent research SQLite/manifest lane.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.fund_classification import (  # noqa: E402
    AKShareClassificationSource,
    ClassificationRepository,
    DEFAULT_DB_PATH,
    DEFAULT_MANIFEST_ROOT,
    FundRecord,
    response_hash,
    run_classification_batch,
)


def _load_frozen_roster(path: Path, *, allow_current_fallback: bool) -> list[FundRecord]:
    manifest_path = path.parent / "manifest.json"
    if not manifest_path.exists():
        raise ValueError(f"frozen roster manifest not found next to {path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    target = manifest.get("historical_target") or {}
    if not target.get("matched") and not allow_current_fallback:
        raise ValueError("frozen roster does not match the historical target; pass --allow-current-fallback explicitly")
    rows = list(csv.DictReader(path.open(encoding="utf-8", newline="")))
    candidate_key = "roster_all_exact_type" if path.name == "roster_all_exact_type.csv" else "roster_mixed_exact_type"
    expected = ((manifest.get("candidates") or {}).get(candidate_key) or {})
    codes = [str(row.get("fund_code") or "").strip() for row in rows]
    if len(rows) != int(expected.get("count", -1)) or response_hash(codes) != expected.get("code_hash"):
        raise ValueError(f"frozen roster does not match its manifest: {path}")
    artifacts = {item.get("path"): item for item in manifest.get("artifacts", [])}
    artifact = artifacts.get(path.name)
    if artifact is None or hashlib.sha256(path.read_bytes()).hexdigest() != artifact.get("sha256"):
        raise ValueError(f"frozen roster hash mismatch: {path}")
    roster_hash = response_hash({"snapshot_id": manifest.get("snapshot_id"), "roster": artifact.get("sha256")})
    records = [
        FundRecord(
            row["fund_code"],
            row["fund_name"],
            row["fund_type"],
            share_class=row.get("share_class") or None,
            rank=int(row["rank"]) if str(row.get("rank") or "").isdigit() else None,
            as_of=row.get("as_of") or None,
            source="akshare.current_roster_snapshot",
            response_hash=roster_hash,
        )
        for row in rows
    ]
    return records


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Freeze and classify mixed-equity funds in the research-only lane")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--manifest-root", type=Path, default=DEFAULT_MANIFEST_ROOT)
    parser.add_argument("--roster-file", type=Path, default=None, help="use a previously frozen roster CSV")
    parser.add_argument("--allow-current-fallback", action="store_true", help="allow a current roster whose count differs from the historical target")
    parser.add_argument("--lookback-years", type=int, default=3)
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--no-retry-failed", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repository = ClassificationRepository(args.db)
    source = AKShareClassificationSource(lookback_years=args.lookback_years)
    roster = None
    if args.roster_file is not None:
        roster = _load_frozen_roster(args.roster_file, allow_current_fallback=args.allow_current_fallback)
        manifest = json.loads((args.roster_file.parent / "manifest.json").read_text(encoding="utf-8"))
        artifact = next(item for item in manifest["artifacts"] if item["path"] == args.roster_file.name)
        source.last_roster_response_hash = response_hash({"snapshot_id": manifest["snapshot_id"], "roster": artifact["sha256"]})
        source.last_snapshots = [{
            "source": "akshare.current_roster_snapshot",
            "endpoint": str(args.roster_file.parent / "manifest.json"),
            "response_hash": response_hash(manifest),
            "payload": {
                "snapshot_id": manifest["snapshot_id"],
                "manifest_path": str(args.roster_file.parent / "manifest.json"),
                "roster_path": str(args.roster_file),
                "roster_sha256": artifact["sha256"],
            },
        }]
    summary = run_classification_batch(
        repository=repository,
        source=source,
        roster=roster,
        run_id=args.run_id,
        manifest_root=args.manifest_root,
        resume=not args.no_resume,
        retry_failed=not args.no_retry_failed,
    )
    print(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2))
    return 0 if summary.status == "completed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
