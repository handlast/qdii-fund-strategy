"""Run the research-only five-year official-policy extraction batch.

The candidate and snapshot inputs are frozen before this script is called.
Only documents with a structured, formally formatted ``文号``/``发文字号``
in the raw official HTML are sent to the fixed policy extractor.  All other
documents are excluded before any model call.  This script never creates
factors, signals, backtests, or production artifacts.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.official_policy_probe import (  # noqa: E402
    ProbeConfig,
    ProbeSummary,
    count_red_head_candidates,
    make_official_policy_chat,
    run_official_policy_probe,
)


DEFAULT_CANDIDATES = _ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "frozen" / "policy_5y_candidates.v1.jsonl"
DEFAULT_SNAPSHOTS = _ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "frozen" / "policy_5y_snapshots.v1.jsonl"
DEFAULT_OUTPUT = _ROOT / "data" / "raw" / "policy" / "official" / "research_probe" / "official_policy_gpt56_luna.red_head.v1.jsonl"
DEFAULT_START = date(2021, 8, 27)
DEFAULT_END = date(2026, 8, 27)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number} must contain an object")
        records.append(value)
    return records


def _date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def count_candidates(path: Path, start: date, end: date) -> int:
    """Count frozen candidates in the requested window, including reply titles."""

    return sum(
        1
        for row in _read_jsonl(path)
        if (_date(row.get("published_at")) is not None)
        and start <= _date(row.get("published_at")) <= end  # type: ignore[operator]
    )


def write_summary(
    path: Path,
    summary: ProbeSummary,
    *,
    candidate_count: int,
    start: date,
    end: date,
    red_head_count: int | None = None,
) -> None:
    payload = {
        "schema_version": 1,
        "batch_version": "official-policy-5y-v8",
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "candidate_count": candidate_count,
        "red_head_only": True,
        "red_head_count": red_head_count if red_head_count is not None else candidate_count,
        "summary": summary.to_dict(),
        "research_only": True,
        "official_evidence": False,
        "factor_proposal_created": False,
        "policy_signal_created": False,
        "production_allowed": False,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_batch(
    *,
    candidate_manifest: Path = DEFAULT_CANDIDATES,
    snapshot_manifest: Path = DEFAULT_SNAPSHOTS,
    output: Path = DEFAULT_OUTPUT,
    start: date = DEFAULT_START,
    end: date = DEFAULT_END,
    sample_size: int | None = None,
    resume_existing: bool = True,
) -> ProbeSummary:
    candidate_count = count_candidates(candidate_manifest, start, end)
    red_head_count = count_red_head_candidates(
        candidate_manifest,
        snapshot_manifest,
        start=start,
        end=end,
    )
    selected_size = red_head_count if sample_size is None else sample_size
    if selected_size <= 0:
        raise ValueError("sample_size must be positive")
    config = ProbeConfig()
    summary = run_official_policy_probe(
        candidate_manifest=candidate_manifest,
        snapshot_manifest=snapshot_manifest,
        output_path=output,
        start=start,
        end=end,
        sample_size=selected_size,
        excluded_title_terms=(),
        resume_existing=resume_existing,
        red_head_only=True,
        chat_fn=make_official_policy_chat(config, strict_official=True),
        config=config,
    )
    write_summary(
        Path(f"{output}.stats.json"),
        summary,
        candidate_count=candidate_count,
        red_head_count=red_head_count,
        start=start,
        end=end,
    )
    return summary


def _date_arg(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must be YYYY-MM-DD") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-manifest", type=Path, default=DEFAULT_CANDIDATES)
    parser.add_argument("--snapshot-manifest", type=Path, default=DEFAULT_SNAPSHOTS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--start", type=_date_arg, default=DEFAULT_START)
    parser.add_argument("--end", type=_date_arg, default=DEFAULT_END)
    parser.add_argument("--sample-size", type=int, default=None, help="bounded sample; default is all candidates")
    parser.add_argument("--no-resume", action="store_true", help="do not reuse completed records")
    args = parser.parse_args(argv)
    summary = run_batch(
        candidate_manifest=args.candidate_manifest,
        snapshot_manifest=args.snapshot_manifest,
        output=args.output,
        start=args.start,
        end=args.end,
        sample_size=args.sample_size,
        resume_existing=not args.no_resume,
    )
    print(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
