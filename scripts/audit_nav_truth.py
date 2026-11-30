"""CLI for the offline, fail-closed NAV truth audit."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.nav_truth_audit import (  # noqa: E402
    DEFAULT_NAV_DIR,
    DEFAULT_OUTPUT_DIR,
    AuditConfig,
    audit_nav_directory,
    write_audit_report,
)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nav-dir", type=Path, default=DEFAULT_NAV_DIR)
    parser.add_argument("--code", action="append", default=[])
    parser.add_argument("--target-list", type=Path)
    parser.add_argument("--official-records", type=Path)
    parser.add_argument("--transport-records", type=Path)
    parser.add_argument("--as-of-records", type=Path)
    parser.add_argument("--coverage-records", type=Path)
    parser.add_argument("--min-history-years", type=float, default=5.0)
    parser.add_argument("--max-gap-days", type=int, default=45)
    parser.add_argument("--required-cohort-size", type=int, default=50)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        report = audit_nav_directory(
            args.nav_dir,
            codes=args.code,
            target_list_path=args.target_list,
            official_records_path=args.official_records,
            transport_records_path=args.transport_records,
            as_of_records_path=args.as_of_records,
            coverage_records_path=args.coverage_records,
            config=AuditConfig(
                min_history_years=args.min_history_years,
                max_gap_days=args.max_gap_days,
                required_cohort_size=args.required_cohort_size,
            ),
        )
        paths = write_audit_report(report, args.output_dir)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"NAV truth audit failed: {exc}", file=sys.stderr)
        return 1

    print(f"report={paths['audit_report']}")
    print(f"target_codes={report.summary['target_code_count']}")
    print(f"ready={report.summary['ready_count']}")
    print(f"cohort_status={report.summary['cohort_status']}")
    print(f"input_errors={len(report.summary['input_errors'])}")
    print("research_only=true")
    print("gate_unlock=false")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
