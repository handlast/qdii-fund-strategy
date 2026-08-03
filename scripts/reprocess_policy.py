"""批量重处理 news/raw/ → factor/daily/（补sectors + LLM分析）。

用法:
    python scripts/reprocess_policy.py              # 全量重处理
    python scripts/reprocess_policy.py --dates-only  # 只补sectors，不跑LLM
    python scripts/reprocess_policy.py --start 2026-06-01 --end 2026-06-30
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

import logging

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from tools.news_fetch import SECTOR_KEYWORDS, BULLISH_KEYWORDS, BEARISH_KEYWORDS

RAW_DIR = DATA_DIR / "news" / "raw"
FACTOR_DIR = DATA_DIR / "factor" / "daily"


def extract_sectors(title: str, content: str = "") -> list[str]:
    """关键词匹配提取行业。"""
    text = title + " " + content
    sectors: list[str] = []
    for sector, keywords in SECTOR_KEYWORDS.items():
        if any(k in text for k in keywords):
            sectors.append(sector)
    return sectors


def patch_sectors(start: str, end: str) -> int:
    """给 news/raw/ 的 items 补上 sectors。"""
    start_dt = date.fromisoformat(start)
    end_dt = date.fromisoformat(end)
    patched = 0

    for f in sorted(RAW_DIR.glob("*.json")):
        if not f.stem[0:4].isdigit():
            continue
        file_date = date.fromisoformat(f.stem)
        if file_date < start_dt or file_date > end_dt:
            continue

        data = json.loads(f.read_text(encoding="utf-8"))
        items = data.get("items", [])
        if not items:
            continue

        changed = False
        for it in items:
            if it.get("sectors"):
                continue  # 已有，跳过
            title = it.get("title", "")
            content = it.get("content", "")
            sectors = extract_sectors(title, content)
            if sectors:
                it["sectors"] = sectors
                changed = True

        if changed:
            f.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            patched += 1

    log.info("补sectors: %d 个文件已更新", patched)
    return patched


def run_llm_batch(start: str, end: str, force: bool = False) -> int:
    """批量运行 policy_mine LLM 分析。"""
    from tools.policy_mine import (
        fetch_policy_items,
        fetch_report_policy_signals,
        fetch_macro_context,
        llm_analyze_with_votes,
        aggregate_daily,
    )

    start_dt = date.fromisoformat(start)
    end_dt = date.fromisoformat(end)
    FACTOR_DIR.mkdir(parents=True, exist_ok=True)
    processed = 0

    for f in sorted(RAW_DIR.glob("*.json")):
        if not f.stem[0:4].isdigit():
            continue
        file_date = date.fromisoformat(f.stem)
        if file_date < start_dt or file_date > end_dt:
            continue

        out_path = FACTOR_DIR / f"{file_date.isoformat()}.json"
        # 跳过已有 items 的文件（--force 可绕过）
        if out_path.exists() and not force:
            existing = json.loads(out_path.read_text(encoding="utf-8"))
            if existing.get("items"):
                continue

        log.info("[LLM] %s ...", file_date)

        # 读取 items（已补sectors）
        items = fetch_policy_items(file_date)
        report_items = fetch_report_policy_signals(file_date)
        items.extend(report_items)

        if not items:
            continue

        # 宏观上下文
        try:
            macro = fetch_macro_context()
        except Exception:
            macro = ""

        # LLM 分析
        news_items = [it for it in items if it.get("source") != "研报聚合"]
        try:
            analyzed = llm_analyze_with_votes(news_items, macro)
        except Exception as e:
            log.warning("  LLM失败: %s", e)
            continue

        real_count = sum(1 for it in analyzed if it.get("classification") == "confirmed_real")

        all_items = analyzed + report_items
        agg = aggregate_daily(all_items)

        result: dict[str, object] = {"date": file_date.isoformat()}
        result.update(agg)
        result["item_count"] = len(all_items)
        result["items"] = [
            {
                "title": it.get("title", ""),
                "source": it.get("source", ""),
                "classification": it.get("classification", "unknown"),
                "adjusted_score": it.get("adjusted_score", 0),
                "direction": it.get("direction", "positive"),
                "sectors": it.get("sectors", []),
                "dimensions": it.get("dimensions"),
                "sector_details": it.get("sector_details", {}),
                "classify_reason": it.get("classify_reason", ""),
            }
            for it in all_items
        ]

        out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        log.info("  → %s: %d real, sectors=%s", out_path.name, real_count, agg.get("active_sectors", ""))
        processed += 1

    log.info("LLM处理: %d 个文件", processed)
    return processed


def main() -> None:
    parser = argparse.ArgumentParser(description="批量重处理政策信号")
    parser.add_argument("--start", type=str, default="2025-12-31")
    parser.add_argument("--end", type=str, default="2026-06-30")
    parser.add_argument("--dates-only", action="store_true", help="只补sectors，不跑LLM")
    parser.add_argument("--force", action="store_true", help="强制重跑已有items的文件")
    args = parser.parse_args()

    log.info("=== 补sectors: %s ~ %s ===", args.start, args.end)
    patch_sectors(args.start, args.end)

    if not args.dates_only:
        log.info("=== LLM分析: %s ~ %s ===", args.start, args.end)
        run_llm_batch(args.start, args.end, force=args.force)

    # 补滚动因子
    from tools.policy_mine import compute_rolling_policy_factors
    log.info("=== 滚动因子 ===")
    n = compute_rolling_policy_factors()
    log.info("滚动因子更新: %d 个文件", n)

    log.info("完成")


if __name__ == "__main__":
    main()
