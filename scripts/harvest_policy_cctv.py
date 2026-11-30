"""Append missing AKShare CCTV policy files using the existing raw schema.

The source layer is data/raw/signal/cctv/YYYY-MM-DD.json: one JSON list per
date, matching the historical storage documented in docs/raw_data_dictionary.md.
Existing files are never overwritten unless the caller explicitly passes
overwrite=True.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.policy_discovery import PolicyDiscoveryLead, fetch_cctv_policy_leads
from tools.news_fetch import _extract_signals


CCTV_STORAGE_DIR = DATA_DIR / "raw" / "signal" / "cctv"
DEFAULT_START = date(2021, 7, 1)


def _legacy_item(lead: PolicyDiscoveryLead) -> dict[str, object]:
    signals = _extract_signals(f"{lead.title} {lead.content}")
    return {
        "source": "央视新闻",
        "date": lead.query_date,
        "title": lead.title,
        "content": lead.content,
        **signals,
    }


def _atomic_write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def persist_cctv_day(
    target_date: date,
    *,
    output_dir: Path = CCTV_STORAGE_DIR,
    fetcher: Callable[[date], list[PolicyDiscoveryLead]] = fetch_cctv_policy_leads,
    overwrite: bool = False,
) -> dict[str, object]:
    """Persist one missing date in the established list-of-items format."""

    path = output_dir / f"{target_date.isoformat()}.json"
    if path.exists() and not overwrite:
        return {"status": "existing", "date": target_date.isoformat(), "path": str(path)}

    leads = fetcher(target_date)
    if not leads:
        return {"status": "empty", "date": target_date.isoformat(), "path": str(path)}

    items = [_legacy_item(lead) for lead in leads]
    _atomic_write_json(path, items)
    return {
        "status": "written",
        "date": target_date.isoformat(),
        "path": str(path),
        "item_count": len(items),
    }


def latest_saved_date(output_dir: Path = CCTV_STORAGE_DIR) -> date | None:
    dates: list[date] = []
    if not output_dir.exists():
        return None
    for path in output_dir.glob("*.json"):
        try:
            dates.append(date.fromisoformat(path.stem))
        except ValueError:
            continue
    return max(dates) if dates else None


def continue_start(output_dir: Path = CCTV_STORAGE_DIR) -> date:
    latest = latest_saved_date(output_dir)
    return latest + timedelta(days=1) if latest else DEFAULT_START


def harvest_range(
    start: date,
    end: date,
    *,
    output_dir: Path = CCTV_STORAGE_DIR,
    fetcher: Callable[[date], list[PolicyDiscoveryLead]] = fetch_cctv_policy_leads,
    overwrite: bool = False,
) -> dict[str, int]:
    """Fetch and append a bounded inclusive date range."""

    if end < start:
        raise ValueError("end must not be before start")
    summary = {"written": 0, "existing": 0, "empty": 0}
    current = start
    while current <= end:
        outcome = persist_cctv_day(
            current,
            output_dir=output_dir,
            fetcher=fetcher,
            overwrite=overwrite,
        )
        status = str(outcome["status"])
        summary[status] += 1
        current += timedelta(days=1)
    return summary


def _date_arg(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("日期必须为 YYYY-MM-DD") from exc


def main() -> None:
    parser = argparse.ArgumentParser(description="补齐 AKShare CCTV 政策原始文件")
    parser.add_argument("--start", type=_date_arg, default=None)
    parser.add_argument("--end", type=_date_arg, default=date.today())
    parser.add_argument("--output-dir", type=Path, default=CCTV_STORAGE_DIR)
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="允许覆盖已有日期；默认只追加缺失日期",
    )
    args = parser.parse_args()
    start = args.start or continue_start(args.output_dir)
    if start > args.end:
        print(f"无需补齐：已有数据已覆盖到 {args.end.isoformat()}")
        return
    summary = harvest_range(
        start,
        args.end,
        output_dir=args.output_dir,
        overwrite=args.overwrite,
    )
    print(
        f"完成 {start.isoformat()} 至 {args.end.isoformat()}："
        f"写入 {summary['written']}，已有 {summary['existing']}，空日 {summary['empty']}"
    )


if __name__ == "__main__":
    main()
