"""Read-only audit of fund profiles, routes, and factor applicability.

Example::

    python scripts/audit_fund_factor_applicability.py --as-of 2026-08-19

The two output files are research artifacts.  The script does not edit the
profile table, factor registry, Gate, or production configuration.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.backtest.data import BacktestData, FundCandidate
from core.backtest.fund_profile import FundProfileRegistry, PROFILE_TABLE
from core.backtest.routing import DEFAULT_AUDIT_FACTORS, audit_factor_applicability


def _candidates_from_universe(data: BacktestData) -> list[FundCandidate]:
    return [
        FundCandidate(
            code=str(code),
            name=str(name),
            sector=None,
            match_method="universe",
        )
        for code, name in sorted(data.load_universe().items(), key=lambda item: str(item[0]))
    ]


def write_audit_reports(
    payload: dict[str, object],
    output_dir: Path | str,
) -> tuple[Path, Path]:
    """Write JSON and flat CSV audit artifacts to a research directory."""
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    json_path = root / "fund_factor_applicability.json"
    csv_path = root / "fund_factor_applicability.csv"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")

    records = payload.get("records", [])
    rows: list[dict[str, object]] = []
    for record in records if isinstance(records, list) else []:
        if not isinstance(record, dict):
            continue
        row = {key: value for key, value in record.items() if key != "factor_states"}
        states = record.get("factor_states", {})
        if isinstance(states, dict):
            row.update({f"factor_{factor}": state for factor, state in states.items()})
        for key, value in list(row.items()):
            if isinstance(value, list):
                row[key] = ",".join(str(item) for item in value)
        rows.append(row)
    fieldnames = sorted({key for row in rows for key in row})
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        if fieldnames:
            writer.writeheader()
            writer.writerows(rows)
    return json_path, csv_path


def main() -> int:
    parser = argparse.ArgumentParser(description="基金画像与因子适用性只读审计")
    parser.add_argument("--as-of", required=True, help="决策日 YYYY-MM-DD")
    parser.add_argument("--profile-table", default=str(PROFILE_TABLE))
    parser.add_argument("--output-dir", default="results/research/fund_factor_applicability")
    args = parser.parse_args()

    data = BacktestData()
    candidates = _candidates_from_universe(data)
    data.load_all_nav(min_days=0)
    registry = FundProfileRegistry.from_csv(args.profile_table)
    payload = audit_factor_applicability(
        candidates,
        data,
        args.as_of,
        requested_factors=DEFAULT_AUDIT_FACTORS,
        profile_registry=registry,
    )
    json_path, csv_path = write_audit_reports(payload, args.output_dir)
    print(json_path)
    print(csv_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
