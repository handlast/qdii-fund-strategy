"""Build the 100-fund historical as-of pool research artifacts.

This is an input/serialization command, not a source fetcher.  It accepts
already captured evidence rounds and refuses to turn AKShare/current-static
data into historical official evidence.  The current snapshot database is
opened read-only for deterministic pilot selection.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping


ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.fund_classification import INDUSTRY_DEFINITIONS
from core.historical_fund_pool import (
    HistoricalMembershipStore,
    build_asof_artifacts,
    select_pilot_funds,
    write_asof_artifacts,
    write_pilot_selection,
)


DEFAULT_DB = ROOT / "data" / "research" / "fund_classification.sqlite"
DEFAULT_RUN_ID = "fund-classification-akshare-current-20260829-r02"
DEFAULT_OUTPUT_DIR = (
    ROOT / "data" / "research" / "fund_pool_asof" / "fund-pool-asof-pilot"
)
DEFAULT_INDUSTRY_CODES = tuple(sorted(INDUSTRY_DEFINITIONS))
DEFAULT_AS_OF_DATES = (
    "2023-03-31",
    "2023-06-30",
    "2023-09-30",
    "2023-12-31",
    "2024-03-31",
    "2024-06-30",
    "2024-09-30",
    "2024-12-31",
    "2025-03-31",
    "2025-06-30",
    "2025-09-30",
    "2025-12-31",
    "2026-03-31",
    "2026-06-30",
    "2026-08-30",
)


def _jsonl(path: Path | None) -> list[dict[str, Any]]:
    if path is None:
        return []
    if not path.exists():
        raise SystemExit(f"input JSONL not found: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), 1
    ):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"invalid JSONL {path}:{line_number}: {exc}") from exc
        if not isinstance(value, dict):
            raise SystemExit(f"JSONL row must be an object: {path}:{line_number}")
        rows.append(value)
    return rows


def _add_disclosure_rows(
    store: HistoricalMembershipStore, rows: Iterable[Mapping[str, Any]]
) -> None:
    for row in rows:
        if isinstance(row.get("records"), list) and "fund_code" not in row:
            store.add_evidence_round(row)
            for record in row["records"]:
                if isinstance(record, Mapping):
                    store.add_disclosure(record | {"round_id": row.get("round_id", "")})
            continue
        if isinstance(row.get("record"), Mapping):
            round_id = str(row.get("round_id") or "")
            if round_id:
                store.add_evidence_round(
                    {
                        "round_id": round_id,
                        "captured_at": row.get("captured_at"),
                        "source": row.get("source"),
                        "records": [row["record"]],
                    }
                )
            store.add_disclosure(
                row["record"] | ({"round_id": round_id} if round_id else {})
            )
            continue
        store.add_disclosure(row)


def _selected_ledger(store: HistoricalMembershipStore, selection: object) -> None:
    rows = selection.rows  # type: ignore[attr-defined]
    entries = []
    for row in rows:
        entries.append(
            {
                "fund_code": row["fund_code"],
                "share_class": row.get("share_class"),
                "fund_name": row.get("fund_name", ""),
                "fund_type": row.get("fund_type", ""),
            }
        )
    store.set_ledger(entries)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--run-id", default=DEFAULT_RUN_ID)
    parser.add_argument("--evidence-jsonl", type=Path)
    parser.add_argument("--mapping-jsonl", type=Path)
    parser.add_argument("--lifecycle-jsonl", type=Path)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--as-of", dest="as_of_dates", action="append", default=[])
    parser.add_argument(
        "--industry-code", dest="industry_codes", action="append", default=[]
    )
    parser.add_argument("--select-pilot", action="store_true")
    parser.add_argument("--expected-current-roster-count", type=int, default=5032)
    parser.add_argument("--force", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    store = HistoricalMembershipStore()
    for row in _jsonl(args.lifecycle_jsonl):
        store.add_lifecycle(row)
    for row in _jsonl(args.mapping_jsonl):
        store.add_mapping(row)
    _add_disclosure_rows(store, _jsonl(args.evidence_jsonl))

    selection = None
    if args.select_pilot:
        selection = select_pilot_funds(
            args.db,
            args.run_id,
            expected_roster_count=args.expected_current_roster_count,
        )
        _selected_ledger(store, selection)
        pilot_paths = write_pilot_selection(
            args.output_dir, selection, force=args.force
        )
        print(f"pilot={pilot_paths['selection']}")

    as_of_dates = args.as_of_dates or list(DEFAULT_AS_OF_DATES)
    industry_codes = args.industry_codes or list(DEFAULT_INDUSTRY_CODES)
    bundle = build_asof_artifacts(
        store,
        as_of_dates,
        industry_codes=industry_codes,
        pilot_selection=selection.to_dict() if selection is not None else None,
    )
    paths = write_asof_artifacts(args.output_dir, bundle, force=args.force)
    print(
        f"as_of={len(as_of_dates)} industries={len(industry_codes)} "
        f"identities={bundle['manifest']['ledger']['identity_count']}"
    )
    for key, path in paths.items():
        print(f"{key}={path}")


if __name__ == "__main__":
    main()
