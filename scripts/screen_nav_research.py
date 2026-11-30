"""CLI for the local NAV research catalog and advanced-audit queue."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.nav_research_catalog import (  # noqa: E402
    DEFAULT_FUND_NAMES_PATH,
    DEFAULT_FUNDS_UNIVERSE_PATH,
    DEFAULT_MANIFEST_PATH,
    DEFAULT_NAV_DIR,
    select_research_only_cohort,
    ScreeningConfig,
    build_run_manifest,
    create_run_directory,
    screen_nav_directory,
    write_catalog_csv,
    write_catalog_json,
    write_summary,
)


DEFAULT_OUTPUT_ROOT = Path(r"D:\tmp\nav_research_screening")


def _optional_default(nav_dir: Path, explicit: Path | None, default: Path) -> Path | None:
    if explicit is not None:
        return explicit
    try:
        is_default_scan = nav_dir.resolve() == DEFAULT_NAV_DIR.resolve()
    except OSError:
        is_default_scan = False
    return default if is_default_scan and default.is_file() else None


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Scan local NAV CSV/sidecars for research-only technical quality."
    )
    parser.add_argument("--nav-dir", type=Path, default=DEFAULT_NAV_DIR)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--funds-universe", type=Path)
    parser.add_argument("--fund-names", type=Path)
    parser.add_argument("--basis", choices=("unit", "acc", "adjusted", "both"), default="both")
    parser.add_argument(
        "--research-input-lane",
        choices=("strict_research", "interface_observed_research_only"),
        default="strict_research",
    )
    parser.add_argument("--min-observations", type=int, default=252)
    parser.add_argument("--min-history-years", type=float, default=3)
    parser.add_argument("--max-gap-days", type=int, default=45)
    parser.add_argument("--audit-limit", type=int, default=10)
    parser.add_argument("--include-code", action="append", default=[])
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        config = ScreeningConfig(
            basis=args.basis,
            min_observations=args.min_observations,
            min_history_years=args.min_history_years,
            max_gap_days=args.max_gap_days,
            audit_limit=args.audit_limit,
            include_codes=tuple(args.include_code),
            research_input_lane=args.research_input_lane,
        )
        manifest_path = _optional_default(args.nav_dir, args.manifest, DEFAULT_MANIFEST_PATH)
        funds_universe_path = _optional_default(
            args.nav_dir, args.funds_universe, DEFAULT_FUNDS_UNIVERSE_PATH
        )
        fund_names_path = _optional_default(args.nav_dir, args.fund_names, DEFAULT_FUND_NAMES_PATH)
        result = screen_nav_directory(
            args.nav_dir,
            config=config,
            manifest_path=manifest_path,
            funds_universe_path=funds_universe_path,
            fund_names_path=fund_names_path,
        )
        cohort = select_research_only_cohort(
            result.catalog,
            input_files=result.input_files,
            input_hash=str(result.summary.get("input_hash") or ""),
        )
        screening_summary = dict(result.summary)
        screening_summary["research_only_cohort"] = cohort.to_dict()
        run_id, run_dir = create_run_directory(args.output_root)
        write_catalog_csv(result.catalog, run_dir / "catalog.csv")
        write_catalog_json(result.catalog, run_dir / "catalog.json")
        write_catalog_csv(result.audit_queue, run_dir / "audit_queue.csv")
        write_summary(screening_summary, run_dir / "screening_summary.json")
        run_manifest = build_run_manifest(
            result,
            run_id=run_id,
            output_dir=run_dir,
            nav_dir=args.nav_dir,
            manifest_path=manifest_path,
            funds_universe_path=funds_universe_path,
            fund_names_path=fund_names_path,
            config=config,
            cohort=cohort.to_dict(),
        )
        write_summary(run_manifest, run_dir / "run_manifest.json")
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"screening failed: {exc}", file=sys.stderr)
        return 1

    print(f"run_dir={run_dir}")
    print(f"catalog_rows={len(result.catalog)}")
    print(f"research_candidates={result.summary['research_candidate_count']}")
    print(f"blocked={result.summary['blocked_count']}")
    print(f"advanced_audit_queue={len(result.audit_queue)}")
    print(f"research_only_cohort={cohort.cohort_count}/{cohort.required_cohort_size}")
    print(f"cohort_status={cohort.cohort_status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
