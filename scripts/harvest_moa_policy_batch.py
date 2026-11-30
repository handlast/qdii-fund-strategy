"""Bounded historical batch download for official MOA policy documents."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.official_policy_batch import MOA_POLICY_INDEXES, harvest_moa_policy
from core.official_policy_sources import OFFICIAL_POLICY_RAW_DIR


def _date_arg(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must be YYYY-MM-DD") from exc


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download a bounded historical range from official MOA policy indexes"
    )
    parser.add_argument("--start", type=_date_arg, required=True)
    parser.add_argument("--end", type=_date_arg, required=True)
    parser.add_argument("--category", choices=["all", *MOA_POLICY_INDEXES], default="all")
    parser.add_argument("--output-dir", type=Path, default=OFFICIAL_POLICY_RAW_DIR)
    parser.add_argument("--max-pages", type=int, default=20)
    parser.add_argument("--max-documents", type=int, default=500)
    parser.add_argument("--max-attachments", type=int, default=1000)
    parser.add_argument("--delay-seconds", type=float, default=0.5)
    parser.add_argument("--no-attachments", action="store_true")
    args = parser.parse_args()
    summary = harvest_moa_policy(
        args.start,
        args.end,
        category=args.category,
        output_dir=args.output_dir,
        max_pages=args.max_pages,
        max_documents=args.max_documents,
        max_attachments=args.max_attachments,
        delay_seconds=args.delay_seconds,
        download_attachments=not args.no_attachments,
    )
    print(json.dumps(summary.to_dict(), ensure_ascii=False))


if __name__ == "__main__":
    main()

