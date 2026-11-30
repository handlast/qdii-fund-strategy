"""CLI contract for re-extracting the frozen 500-item official policy lane.

The script is intentionally opt-in.  It requires ``AI_PIXEL_API_KEY`` and
never reads a SiliconFlow/LLM fallback key.  Every frozen record is audited,
but only raw documents proven to be red-head documents are sent to Luna.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.fund_classification import freeze_official_policy_claims  # noqa: E402
from core.official_policy_probe import (  # noqa: E402
    ProbeConfig,
    make_official_policy_chat,
    red_head_decision_from_snapshot,
    run_official_policy_probe,
)


DEFAULT_INPUT = ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "batch_500" / "policy_candidates.v8.batch500.jsonl"
DEFAULT_SNAPSHOT_MANIFEST = ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "frozen" / "policy_5y_snapshots.v1.jsonl"
DEFAULT_OUTPUT = ROOT / "data" / "raw" / "policy" / "official" / "research_probe" / "official_policy_gpt56_luna.red_head.v1.jsonl"
DEFAULT_START = date(2021, 8, 27)
DEFAULT_END = date(2026, 8, 27)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number} must contain JSON objects")
        records.append(value)
    return records


def _red_head_decisions(
    records: list[dict[str, Any]],
    snapshot_manifest: Path,
) -> dict[str, dict[str, Any]]:
    snapshots = _read_jsonl(snapshot_manifest)
    by_id: dict[str, dict[str, Any]] = {}
    for snapshot in snapshots:
        snapshot_id = str(snapshot.get("snapshot_id") or "")
        if not snapshot_id or snapshot_id in by_id:
            raise ValueError(f"snapshot manifest has a missing or duplicate snapshot_id: {snapshot_id}")
        by_id[snapshot_id] = snapshot
    decisions: dict[str, dict[str, Any]] = {}
    for record in records:
        record_id = str(record.get("claim_id") or record.get("candidate_id") or record.get("id") or "")
        snapshot_id = str(record.get("document_snapshot_id") or record_id)
        decision = red_head_decision_from_snapshot(
            record,
            by_id.get(snapshot_id),
            snapshot_root=snapshot_manifest.parent,
        )
        decisions[record_id] = decision.to_dict()
    return decisions


def _write_immutable_json(path: Path, payload: dict[str, Any]) -> None:
    content = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    if path.exists():
        if path.read_text(encoding="utf-8") != content:
            raise RuntimeError(f"refusing to overwrite a different red-head audit: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Re-extract exactly 500 official policy records")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="JSONL containing the frozen 500 records")
    parser.add_argument("--snapshot-manifest", type=Path, default=DEFAULT_SNAPSHOT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="append-only research output JSONL")
    parser.add_argument("--start", type=date.fromisoformat, default=DEFAULT_START)
    parser.add_argument("--end", type=date.fromisoformat, default=DEFAULT_END)
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--audit-only", action="store_true", help="only audit red-head decisions; do not call the model or write output")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    frozen = freeze_official_policy_claims(_read_jsonl(args.input))
    decisions = _red_head_decisions(frozen, args.snapshot_manifest)
    red_head_count = sum(bool(item.get("is_red_head")) for item in decisions.values())
    audit = {
        "schema_version": 1,
        "decision_version": next(iter(decisions.values())).get("decision_version") if decisions else None,
        "input_path": str(args.input),
        "snapshot_manifest": str(args.snapshot_manifest),
        "input_count": len(frozen),
        "red_head_count": red_head_count,
        "skipped_non_red_head_count": len(frozen) - red_head_count,
        "decisions": decisions,
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }
    if args.audit_only:
        audit_path = args.output.with_suffix(".red_head_audit.json")
        _write_immutable_json(audit_path, audit)
        print(json.dumps({
            "expected_count": len(frozen),
            "red_head_count": red_head_count,
            "skipped_non_red_head_count": len(frozen) - red_head_count,
            "decision_version": audit["decision_version"],
            "audit_path": str(audit_path),
            "reason_counts": {
                reason: sum(reason in item.get("reason_codes", []) for item in decisions.values())
                for reason in sorted({reason for item in decisions.values() for reason in item.get("reason_codes", [])})
            },
        }, ensure_ascii=False, indent=2))
        return 0
    if red_head_count <= 0:
        raise RuntimeError("no red-head documents were proven; refusing to start the Luna lane")
    config = ProbeConfig()
    summary = run_official_policy_probe(
        candidate_manifest=args.input,
        snapshot_manifest=args.snapshot_manifest,
        output_path=args.output,
        start=args.start,
        end=args.end,
        sample_size=red_head_count,
        excluded_title_terms=(),
        resume_existing=not args.no_resume,
        red_head_only=True,
        chat_fn=make_official_policy_chat(config, strict_official=True),
        config=config,
    )
    audit["summary"] = summary.to_dict()
    audit["complete"] = summary.gate_status == "passed" and summary.failed_count == 0 and summary.selected_count == red_head_count
    _write_immutable_json(args.output.with_suffix(".red_head_audit.json"), audit)
    print(json.dumps({
        "input_count": len(frozen),
        "red_head_count": red_head_count,
        "skipped_non_red_head_count": len(frozen) - red_head_count,
        "summary": summary.to_dict(),
        "complete": audit["complete"],
    }, ensure_ascii=False, indent=2))
    return 0 if audit["complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
