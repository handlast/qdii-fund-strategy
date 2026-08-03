"""回填基本面数据：业绩报表 + 业绩预告 + 公司公告。

用法：
    python scripts/backfill_fundamental.py              # 自动检测缺口
    python scripts/backfill_fundamental.py --start 2025-04-29 --end 2026-06-30
    python scripts/backfill_fundamental.py --batch 30   # 每批30天
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

from tools.news_fetch import (
    FUNDAMENTAL_DIR,
    _dedup_items,
    _tag_processing,
    _write_signal_json,
    fetch_daily_notices,
    fetch_daily_yjbb,
    fetch_daily_yjyg,
)


def find_gaps() -> list[str]:
    """自动检测fundamental目录中缺失的日期（对照CCTV目录）。"""
    cctv_dir = _ROOT / "data" / "raw" / "signal" / "cctv"
    fund_dir = FUNDAMENTAL_DIR

    cctv_dates = {f.stem for f in cctv_dir.glob("*.json")}
    fund_dates = {f.stem for f in fund_dir.glob("*.json")}

    missing = sorted(cctv_dates - fund_dates)
    return missing


def backfill_date(target: str) -> bool:
    """回填单日基本面数据。返回是否有数据。"""
    target_date = date.fromisoformat(target)

    yjbb_items = fetch_daily_yjbb(target_date)
    yjyg_items = fetch_daily_yjyg(target_date)
    notice_items = fetch_daily_notices(target_date)

    all_items = _dedup_items(yjbb_items + yjyg_items + notice_items)
    if not all_items:
        return False

    _tag_processing(all_items, "backfill_fundamental", ["fetch_yjbb", "fetch_yjyg", "fetch_notices", "dedup"])
    _write_signal_json(FUNDAMENTAL_DIR, target, "基本面", all_items)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="回填基本面数据")
    parser.add_argument("--start", type=str, default="", help="起始日期 YYYY-MM-DD")
    parser.add_argument("--end", type=str, default="", help="结束日期 YYYY-MM-DD")
    parser.add_argument("--batch", type=int, default=50, help="每批天数")
    args = parser.parse_args()

    if args.start and args.end:
        gaps = [d.strftime("%Y-%m-%d") for d in
                [date.fromisoformat(args.start) + timedelta(days=i)
                 for i in range((date.fromisoformat(args.end) - date.fromisoformat(args.start)).days + 1)]]
    else:
        gaps = find_gaps()

    if not gaps:
        log.info("无缺口，退出")
        return

    log.info("回填 %d 天基本面数据...", len(gaps))

    ok = 0
    fail = 0
    for i, dt in enumerate(gaps[:args.batch]):
        try:
            has_data = backfill_date(dt)
            if has_data:
                ok += 1
            else:
                log.info("  %s: 无数据", dt)
        except Exception as e:
            fail += 1
            log.warning("  %s: 失败 %s", dt, e)

        if (i + 1) % 10 == 0:
            log.info("  进度: %d/%d (成功%d, 失败%d)", i + 1, min(len(gaps), args.batch), ok, fail)
        time.sleep(0.5)

    log.info("完成: 成功 %d, 失败 %d, 剩余 %d", ok, fail, max(0, len(gaps) - args.batch))


if __name__ == "__main__":
    main()
