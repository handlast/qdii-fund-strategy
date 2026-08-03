"""Midday incremental update wrapper.

This command is kept for compatibility. The implementation now delegates to
core.daily_fetch so the daily, midday, and ad-hoc fetch flows share one step
registry and one run-summary format.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.daily_fetch import DailyFetchConfig, run_daily_fetch

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)


def main() -> None:
    parser = argparse.ArgumentParser(description="Midday incremental update")
    parser.add_argument("--skip-market", action="store_true", help="Skip market update")
    parser.add_argument("--skip-llm", action="store_true", help="Skip LLM analysis")
    parser.add_argument("--days", type=int, default=1, help="Lookback days for incremental fetch")
    parser.add_argument("--min-reports", type=int, default=3, help="Minimum reports for market stock universe")
    parser.add_argument("--fail-fast", action="store_true", help="Stop at the first failed step")
    args = parser.parse_args()

    result = run_daily_fetch(
        DailyFetchConfig(
            profile="midday",
            days=args.days,
            min_reports=args.min_reports,
            skip_market=args.skip_market,
            skip_llm=args.skip_llm,
            fail_fast=args.fail_fast,
        )
    )

    log.info("")
    log.info("=" * 50)
    log.info("complete: %d ok / %d failed, %.1fs", result.ok_count, result.fail_count, result.elapsed_sec)
    log.info("summary: %s", result.summary_path)

    if result.changes:
        log.info("factor changes:")
        for change in result.changes:
            log.info("  %s", change)
    else:
        log.info("factor changes: none")

    if result.after_snapshot:
        log.info("current factors:")
        for source, factors in result.after_snapshot.items():
            log.info("  [%s] %d factors", source, len(factors))
            for key, value in factors.items():
                if isinstance(value, float):
                    log.info("    %s: %+.4f", key, value)
                else:
                    log.info("    %s: %s", key, value)


if __name__ == "__main__":
    main()
