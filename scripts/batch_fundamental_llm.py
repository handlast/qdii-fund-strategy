"""批量基本面LLM评分回填。

遍历 raw/signal/yjbb + yjyg + notices，用 GLM-4-9B-0414 评分，
输出到 data/factor/daily/fundamental_llm/{date}.json。

用法：
    python scripts/batch_fundamental_llm.py                  # 全量回填（跳过已有）
    python scripts/batch_fundamental_llm.py --start 2026-06-01
    python scripts/batch_fundamental_llm.py --end 2025-12-31
    python scripts/batch_fundamental_llm.py --force           # 强制重跑
    python scripts/batch_fundamental_llm.py --dry-run         # 只统计不跑LLM
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

YJBB_DIR = DATA_DIR / "raw" / "signal" / "yjbb"
YJYG_DIR = DATA_DIR / "raw" / "signal" / "yjyg"
NOTICES_DIR = DATA_DIR / "raw" / "signal" / "notices"
OUT_DIR = DATA_DIR / "factor" / "daily" / "fundamental_llm"


def get_dates_with_raw(start: str | None, end: str | None) -> list[str]:
    """收集有 raw 数据的日期列表。"""
    raw_dates: set[str] = set()
    for d in [YJBB_DIR, YJYG_DIR, NOTICES_DIR]:
        if d.exists():
            for f in d.glob("*.json"):
                raw_dates.add(f.stem)
    dates = sorted(raw_dates)
    if start:
        dates = [d for d in dates if d >= start]
    if end:
        dates = [d for d in dates if d <= end]
    return dates


def main() -> None:
    parser = argparse.ArgumentParser(description="批量基本面LLM评分")
    parser.add_argument("--start", type=str, help="起始日期 YYYY-MM-DD")
    parser.add_argument("--end", type=str, help="结束日期 YYYY-MM-DD")
    parser.add_argument("--force", action="store_true", help="强制重跑已有评分")
    parser.add_argument("--skip-notices", action="store_true", help="跳过公司公告（省38h）")
    parser.add_argument("--dry-run", action="store_true", help="只统计不跑LLM")
    args = parser.parse_args()

    dates = get_dates_with_raw(args.start, args.end)
    print(f"有raw数据的日期: {len(dates)}")

    # 过滤已有评分
    if not args.force:
        skip_count = 0
        filtered = []
        for d in dates:
            if (OUT_DIR / f"{d}.json").exists():
                skip_count += 1
            else:
                filtered.append(d)
        print(f"已有评分: {skip_count}, 待处理: {len(filtered)}")
        dates = filtered
    else:
        print(f"强制模式，全部重跑: {len(dates)}")

    if not dates:
        print("无待处理日期")
        return

    if args.dry_run:
        print("\n=== dry-run 模式 ===")
        total_yjbb = 0
        total_yjyg = 0
        total_notices = 0
        for d in dates[:10]:
            yjbb = 0
            yjyg = 0
            n = 0
            yjbb_path = YJBB_DIR / f"{d}.json"
            if yjbb_path.exists():
                try:
                    data = json.loads(yjbb_path.read_text(encoding="utf-8"))
                    yjbb = len(data) if isinstance(data, list) else len(data.get("items", []))
                except Exception:
                    pass
            yjyg_path = YJYG_DIR / f"{d}.json"
            if yjyg_path.exists():
                try:
                    data = json.loads(yjyg_path.read_text(encoding="utf-8"))
                    yjyg = len(data) if isinstance(data, list) else len(data.get("items", []))
                except Exception:
                    pass
            if not args.skip_notices:
                n_path = NOTICES_DIR / f"{d}.json"
                if n_path.exists():
                    try:
                        data = json.loads(n_path.read_text(encoding="utf-8"))
                        n = len(data) if isinstance(data, list) else len(data.get("items", []))
                    except Exception:
                        pass
            total_yjbb += yjbb
            total_yjyg += yjyg
            total_notices += n
            print(f"  {d}: yjbb={yjbb} yjyg={yjyg} notices={n}")
        if len(dates) > 10:
            print(f"  ... 共 {len(dates)} 天")
        print(f"\n前10天合计: yjbb={total_yjbb} yjyg={total_yjyg} notices={total_notices}")

        # 估算全量
        avg_yjbb = total_yjbb / min(10, len(dates))
        avg_yjyg = total_yjyg / min(10, len(dates))
        avg_notices = total_notices / min(10, len(dates))
        est_yjbb = int(avg_yjbb * len(dates))
        est_yjyg = int(avg_yjyg * len(dates))
        est_notices = int(avg_notices * len(dates))
        batch_size = 15
        est_calls = (est_yjbb + batch_size - 1) // batch_size + (est_yjyg + batch_size - 1) // batch_size + (est_notices + batch_size - 1) // batch_size
        est_time = est_calls * 8  # ~8s per call
        print(f"\n全量估算: yjbb≈{est_yjbb} yjyg≈{est_yjyg} notices≈{est_notices}")
        print(f"LLM调用: ≈{est_calls} 次, 耗时 ≈{est_time/60:.0f}min ({est_time/3600:.1f}h)")
        return

    # 执行回填
    from tools.policy_mine import run_fundamental_llm

    t_start = time.time()
    success = 0
    failed = 0
    total_items = 0

    for i, d in enumerate(dates):
        try:
            dt = date.fromisoformat(d)
        except ValueError:
            continue

        print(f"[{i+1}/{len(dates)}] {d} ...", end=" ", flush=True)
        try:
            run_fundamental_llm(dt, force=args.force, skip_notices=args.skip_notices)
            # 读取结果统计
            out_path = OUT_DIR / f"{d}.json"
            if out_path.exists():
                data = json.loads(out_path.read_text(encoding="utf-8"))
                count = data.get("item_count", 0)
                total_items += count
                print(f"OK ({count} items)")
            else:
                print("无数据")
            success += 1
        except Exception as e:
            print(f"FAIL: {e}")
            failed += 1

    elapsed = time.time() - t_start
    print(f"\n=== 完成 ===")
    print(f"成功: {success}, 失败: {failed}")
    print(f"总条目: {total_items}")
    print(f"耗时: {elapsed:.0f}s ({elapsed/60:.1f}min)")


if __name__ == "__main__":
    main()
