"""CLI entry for the unified daily fetch pipeline.

Examples:
    python scripts/daily_fetch.py
    python scripts/daily_fetch.py midday --days 1 --skip-market
    python scripts/daily_fetch.py signals --stock-code 600519 --stock-code 000001
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.daily_fetch import DailyFetchConfig, PROFILE_STEPS, available_step_ids, run_daily_fetch


def parse_args() -> argparse.Namespace:
    step_ids = available_step_ids()
    parser = argparse.ArgumentParser(description="Unified daily fetch pipeline")
    parser.add_argument("profile", nargs="?", default="daily", choices=sorted(PROFILE_STEPS))
    parser.add_argument("--days", type=int, default=1, help="Lookback days for incremental fetch steps")
    parser.add_argument("--min-reports", type=int, default=3, help="Minimum reports for market stock universe")
    parser.add_argument("--market-start-date", default=None, help="Explicit market backfill start date YYYY-MM-DD")
    parser.add_argument("--market-end-date", default=None, help="Explicit market backfill end date YYYY-MM-DD")
    parser.add_argument("--stock-code", action="append", default=[], help="Stock code passed to news/report fetch where supported")
    parser.add_argument("--skip-llm", action="store_true", help="Skip LLM-dependent steps")
    parser.add_argument("--skip-market", action="store_true", help="Skip market fetch and market factor mining")
    parser.add_argument("--only", nargs="+", choices=step_ids, default=[], help="Run only the selected step ids")
    parser.add_argument("--skip", nargs="+", choices=step_ids, default=[], help="Skip selected step ids")
    parser.add_argument("--fail-fast", action="store_true", help="Stop at the first failed step")
    return parser.parse_args()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    args = parse_args()
    result = run_daily_fetch(
        DailyFetchConfig(
            profile=args.profile,
            days=args.days,
            min_reports=args.min_reports,
            market_start_date=args.market_start_date,
            market_end_date=args.market_end_date,
            stock_codes=tuple(args.stock_code),
            skip_llm=args.skip_llm,
            skip_market=args.skip_market,
            only_steps=tuple(args.only),
            skip_steps=tuple(args.skip),
            fail_fast=args.fail_fast,
        )
    )

    logging.info("=" * 50)
    logging.info("done: %d ok / %d failed, %.1fs", result.ok_count, result.fail_count, result.elapsed_sec)
    logging.info("summary: %s", result.summary_path)
    if result.changes:
        logging.info("factor changes:")
        for change in result.changes:
            logging.info("  %s", change)
    else:
        logging.info("factor changes: none")

    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
