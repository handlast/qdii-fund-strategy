"""Approved NAV 池增量刷新（研究级数据刷新，保持来源元数据与 as-of 语义）。

- 目标：198 只 approved 池（来源身份 + 缺口校验通过）的 data/historical/nav/*.csv。
- 方式：每只基金用已批准来源 akshare_fund_open_fund_info_em 拉全量净值历史，
  与现有 CSV 按 date 合并（同日期保留新值），仅追加新日期，不删旧行；
  写入时沿用原 source_metadata（写回 sidecar）。
- 并发：run_adaptive_nav_fetch（有界 8 线程 + 1 轮临时失败重试），失败基金不写盘。

用法:
    python scripts/refresh_approved_nav.py              # 全量刷新 198 池
    python scripts/refresh_approved_nav.py --dry-run    # 只报告将更新的数量
    python scripts/refresh_approved_nav.py --limit 10   # 只刷前 10 只（冒烟）
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from collections import Counter
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.data_fetcher import (
    NavFetchOutcome,
    fetch_fund_nav_from_akshare,
    is_temporary_nav_error,
    load_nav_csv_with_metadata,
    run_adaptive_nav_fetch,
    write_nav_csv_with_metadata,
)
from core.metrics import validate_nav_dataframe
from core.factor_utils import load_source_identified_nav_data

log = logging.getLogger("refresh_approved_nav")

NAV_DIR = _ROOT / "data" / "historical" / "nav"


def _merge_and_validate(
    fetched: pd.DataFrame,
    existing: pd.DataFrame,
    code: str,
) -> pd.DataFrame:
    """合并：fetched 优先（同日期保留新值），仅追加，列对齐现有文件。"""
    keep_cols = [c for c in existing.columns if c in fetched.columns] or ["date", "nav"]
    fetched = fetched[keep_cols].copy()
    merged = pd.concat([fetched, existing[keep_cols]], ignore_index=True)
    merged["date"] = pd.to_datetime(merged["date"], errors="coerce").dt.normalize()
    merged = (
        merged.dropna(subset=["date"])
        .drop_duplicates("date", keep="first")
        .sort_values("date")
        .reset_index(drop=True)
    )
    if len(merged) < len(existing):
        raise RuntimeError(f"{code}: 合并后行数减少 ({len(existing)} -> {len(merged)})")
    validate_nav_dataframe(merged, context=f"refresh_approved_nav:{code}")
    return merged


def _fetch_one(item: tuple[str, pd.DataFrame, dict]) -> NavFetchOutcome:
    code, existing, metadata = item
    try:
        fetched = fetch_fund_nav_from_akshare(code, source_metadata=metadata)
        merged = _merge_and_validate(fetched, existing, code)
        return NavFetchOutcome(value=merged)
    except Exception as exc:
        return NavFetchOutcome(temporary=is_temporary_nav_error(exc), error=exc)


def main() -> None:
    parser = argparse.ArgumentParser(description="Approved NAV 池增量刷新")
    parser.add_argument("--dry-run", action="store_true", help="只报告，不写盘")
    parser.add_argument("--limit", type=int, default=0, help="只刷前 N 只（冒烟）")
    parser.add_argument("--log-file", type=Path, default=None, help="后台运行时追加输出")
    args = parser.parse_args()

    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.log_file:
        args.log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.StreamHandler(args.log_file.open("a", encoding="utf-8")))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s",
                        datefmt="%H:%M:%S", handlers=handlers)
    t0 = time.time()

    pool = load_source_identified_nav_data(252)
    codes = sorted(pool)
    if args.limit:
        codes = codes[: args.limit]
    log.info("approved 池: %d 只（本次 %d）", len(pool), len(codes))

    items: list[tuple[str, pd.DataFrame, dict]] = []
    before_last: dict[str, str] = {}
    for code in codes:
        path = NAV_DIR / f"{code}.csv"
        if not path.is_file():
            log.warning("  %s 无本地文件，跳过", code)
            continue
        existing = load_nav_csv_with_metadata(path, parse_dates=["date"])
        metadata = dict(existing.attrs.get("source_metadata") or {})
        before_last[code] = str(pd.to_datetime(existing["date"]).max().date())
        items.append((code, existing, metadata))
    log.info("  待刷基金: %d", len(items))

    if args.dry_run:
        last = Counter(before_last.values())
        log.info("[dry-run] 现有最后日期分布: %s", dict(sorted(last.items())))
        return

    after_last: dict[str, str] = {}

    def on_success(item: tuple[str, pd.DataFrame, dict], merged: pd.DataFrame) -> None:
        code, existing, metadata = item
        path = NAV_DIR / f"{code}.csv"
        write_nav_csv_with_metadata(merged, path, source_metadata=metadata)
        new_last = str(merged["date"].max().date())
        old_last = str(existing["date"].max().date())
        after_last[code] = new_last
        if new_last > old_last:
            log.info("  %s: %s -> %s (+%d 行)", code, old_last, new_last,
                     len(merged) - len(existing))

    ok, failed = run_adaptive_nav_fetch(
        items,
        _fetch_one,
        on_success=on_success,
        item_label=lambda item: item[0],
        max_workers=8,
        retry_rounds=1,
    )
    log.info("完成: %d 成功 / %d 失败，耗时 %.1f 分钟", len(ok), len(failed), (time.time() - t0) / 60)
    if failed:
        log.info("失败基金: %s", ", ".join(item[0] for item in failed))

    # 汇总：刷新后池内最后日期分布
    after = Counter(after_last.values())
    log.info("刷新后最后日期分布: %s", dict(sorted(after.items())))
    advanced = sum(1 for code, old in before_last.items()
                   if after_last.get(code, old) > old)
    ge = lambda d: sum(1 for v in after_last.values() if v >= d)
    log.info("推进: %d 只；覆盖到 2026-07-31 之后: %d 只；覆盖到 2026-08-14 之后: %d 只",
             advanced, ge("2026-07-31"), ge("2026-08-14"))


if __name__ == "__main__":
    main()
