"""新闻数据全量回填：从已有raw/signal/合并 + API补缺。

三种回填：
1. news/fundamental/ ← 合并 raw/signal/yjbb + yjyg + notices
2. news/raw/ (政策信号) ← 复制 raw/signal/cctv/ (API无CLS历史数据)
3. news/sentiment/ ← 无历史数据源，跳过

用法：
    python scripts/backfill_news.py                     # 全量
    python scripts/backfill_news.py --type fundamental  # 只填基本面
    python scripts/backfill_news.py --type policy       # 只填政策
    python scripts/backfill_news.py --api-fallback      # 缺失日期用API补
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import date, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

from core.config import DATA_DIR

# 目录
SIGNAL_DIR = DATA_DIR / "raw" / "signal"
NEWS_DIR = DATA_DIR / "news"
FUND_DIR = NEWS_DIR / "fundamental"
RAW_DIR = NEWS_DIR / "raw"
SENT_DIR = NEWS_DIR / "sentiment"

START = date(2021, 7, 1)
END = date(2026, 6, 30)


def _read_json(path: Path) -> list[dict] | None:
    try:
        data = json.loads(path.read_text("utf-8"))
        if isinstance(data, list):
            return data
        if isinstance(data, dict):
            return data.get("items", [])
        return None
    except Exception:
        return None


def _write_fundamental(dt: str, items: list[dict]) -> None:
    FUND_DIR.mkdir(parents=True, exist_ok=True)
    out = {
        "date": dt,
        "category": "基本面",
        "item_count": len(items),
        "items": items,
    }
    (FUND_DIR / f"{dt}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _write_raw(dt: str, items: list[dict]) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    out = {
        "date": dt,
        "category": "政策信号",
        "item_count": len(items),
        "items": items,
    }
    (RAW_DIR / f"{dt}.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )


# ── 1. fundamental: 合并 yjbb + yjyg + notices ──────────────────────────────

def backfill_fundamental_from_signal() -> dict:
    """从raw/signal/合并yjbb+yjyg+notices到news/fundamental/。"""
    yjbb_dir = SIGNAL_DIR / "yjbb"
    yjyg_dir = SIGNAL_DIR / "yjyg"
    notices_dir = SIGNAL_DIR / "notices"

    # 收集所有有数据的日期
    all_dates: set[str] = set()
    for d in (yjbb_dir, yjyg_dir, notices_dir):
        if d.exists():
            for f in d.glob("*.json"):
                all_dates.add(f.stem)

    # 已有fundamental的日期
    existing = {f.stem for f in FUND_DIR.glob("*.json")} if FUND_DIR.exists() else set()
    to_fill = sorted(all_dates - existing)

    log.info("fundamental: %d天有signal数据, %d天已有, 需填%d天",
             len(all_dates), len(existing), len(to_fill))

    ok = 0
    for dt in to_fill:
        items: list[dict] = []

        # yjbb
        yjbb_path = yjbb_dir / f"{dt}.json"
        if yjbb_path.exists():
            raw = _read_json(yjbb_path)
            if raw:
                for it in raw:
                    items.append({
                        "source": "业绩报表",
                        "stock_code": it.get("stock_code", ""),
                        "stock_name": it.get("stock_name", ""),
                        "eps": it.get("eps", 0),
                        "revenue_yoy": it.get("revenue_yoy", 0),
                        "profit_yoy": it.get("profit_yoy", 0),
                        "roe": it.get("roe", 0),
                        "sentiment": it.get("sentiment", 0),
                        "bullish_count": 0,
                        "bearish_count": 0,
                        "sectors": [],
                        "stock_codes": [it.get("stock_code", "")],
                    })

        # yjyg
        yjyg_path = yjyg_dir / f"{dt}.json"
        if yjyg_path.exists():
            raw = _read_json(yjyg_path)
            if raw:
                for it in raw:
                    items.append({
                        "source": "业绩预告",
                        "stock_code": it.get("stock_code", ""),
                        "stock_name": it.get("stock_name", ""),
                        "change_pct": it.get("change_pct", 0),
                        "pred_type": it.get("pred_type", ""),
                        "reason": it.get("reason", ""),
                        "sentiment": 0,
                        "bullish_count": 0,
                        "bearish_count": 0,
                        "sectors": [],
                        "stock_codes": [it.get("stock_code", "")],
                    })

        # notices
        notices_path = notices_dir / f"{dt}.json"
        if notices_path.exists():
            raw = _read_json(notices_path)
            if raw:
                for it in raw:
                    items.append({
                        "source": "公司公告",
                        "stock_code": it.get("stock_code", ""),
                        "stock_name": it.get("stock_name", ""),
                        "title": it.get("title", ""),
                        "notice_type": it.get("notice_type", ""),
                        "url": it.get("url", ""),
                        "sentiment": it.get("sentiment", 0),
                        "bullish_count": it.get("bullish_count", 0),
                        "bearish_count": it.get("bearish_count", 0),
                        "sectors": it.get("sectors", []),
                        "stock_codes": it.get("stock_codes", []),
                    })

        if items:
            _write_fundamental(dt, items)
            ok += 1

    return {"filled": ok, "total_available": len(all_dates), "already": len(existing)}


# ── 2. fundamental API回填: 对无signal数据的日期用API补 ────────────────────

def backfill_fundamental_api(start: date, end: date) -> dict:
    """对news/fundamental/缺口用akshare API逐日回填。"""
    from tools.news_fetch import (
        fetch_daily_notices,
        fetch_daily_yjbb,
        fetch_daily_yjyg,
        _dedup_items,
        _tag_processing,
    )

    existing = {f.stem for f in FUND_DIR.glob("*.json")} if FUND_DIR.exists() else set()

    # 生成日期列表(工作日)
    dates: list[str] = []
    d = start
    while d <= end:
        if d.weekday() < 5 and d.isoformat() not in existing:
            dates.append(d.isoformat())
        d += timedelta(days=1)

    log.info("fundamental API: %d天需回填", len(dates))

    ok = 0
    fail = 0
    for i, dt in enumerate(dates):
        try:
            target = date.fromisoformat(dt)
            yjbb = fetch_daily_yjbb(target)
            yjyg = fetch_daily_yjyg(target)
            notices = fetch_daily_notices(target)
            items = _dedup_items(yjbb + yjyg + notices)
            if items:
                _tag_processing(items, "backfill_news_api",
                                ["fetch_yjbb", "fetch_yjyg", "fetch_notices", "dedup"])
                _write_fundamental(dt, items)
                ok += 1
            time.sleep(0.5)
        except Exception as e:
            fail += 1
            log.warning("  %s 失败: %s", dt, e)
        if (i + 1) % 50 == 0:
            log.info("  进度: %d/%d (成功%d, 失败%d)", i + 1, len(dates), ok, fail)

    return {"api_filled": ok, "api_failed": fail, "api_total": len(dates)}


# ── 3. policy: 从CCTV复制到news/raw/ ────────────────────────────────────────

def backfill_policy_from_cctv() -> dict:
    """从raw/signal/cctv/复制到news/raw/(政策信号)。"""
    cctv_dir = SIGNAL_DIR / "cctv"
    if not cctv_dir.exists():
        log.warning("无CCTV数据目录")
        return {"filled": 0}

    existing = {f.stem for f in RAW_DIR.glob("*.json")} if RAW_DIR.exists() else set()
    cctv_files = sorted(cctv_dir.glob("*.json"))
    to_fill = [f for f in cctv_files if f.stem not in existing]

    log.info("policy: CCTV有%d天, 已有%d天, 需填%d天",
             len(cctv_files), len(existing), len(to_fill))

    ok = 0
    for f in to_fill:
        raw = _read_json(f)
        if not raw:
            continue
        # CCTV格式已经是list[dict]，转换为news/raw格式
        items = []
        for it in raw:
            items.append({
                "source": "央视新闻",
                "date": f.stem,
                "title": it.get("title", ""),
                "content": it.get("content", ""),
                "sentiment": it.get("sentiment", 0),
                "bullish_count": it.get("bullish_count", 0),
                "bearish_count": it.get("bearish_count", 0),
                "sectors": it.get("sectors", []),
                "stock_codes": it.get("stock_codes", []),
            })
        _write_raw(f.stem, items)
        ok += 1

    return {"filled": ok, "total_cctv": len(cctv_files), "already": len(existing)}


# ── 主函数 ────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="新闻数据全量回填")
    parser.add_argument("--type", default="all",
                        choices=["all", "fundamental", "policy"],
                        help="回填类型")
    parser.add_argument("--api-fallback", action="store_true",
                        help="对缺失日期用API补(慢)")
    parser.add_argument("--api-start", default="2022-09-27",
                        help="API回填起始日期")
    parser.add_argument("--api-end", default="2026-06-28",
                        help="API回填结束日期")
    args = parser.parse_args()

    t0 = time.time()
    log.info("=" * 60)
    log.info("新闻数据回填")
    log.info("=" * 60)

    results: dict = {}

    if args.type in ("all", "fundamental"):
        # Step 1: 从signal合并
        log.info("\n[1/3] fundamental: 从raw/signal合并...")
        r1 = backfill_fundamental_from_signal()
        results["fundamental_signal"] = r1
        log.info("  结果: %s", r1)

        # Step 2: API补缺
        if args.api_fallback:
            log.info("\n[2/3] fundamental: API补缺...")
            r2 = backfill_fundamental_api(
                date.fromisoformat(args.api_start),
                date.fromisoformat(args.api_end),
            )
            results["fundamental_api"] = r2
            log.info("  结果: %s", r2)
        else:
            log.info("\n[2/3] 跳过API补缺 (加 --api-fallback 启用)")

    if args.type in ("all", "policy"):
        log.info("\n[3/3] policy: 从CCTV复制...")
        r3 = backfill_policy_from_cctv()
        results["policy"] = r3
        log.info("  结果: %s", r3)

    elapsed = time.time() - t0
    log.info("\n" + "=" * 60)
    log.info("完成: %.0fs", elapsed)
    for k, v in results.items():
        log.info("  %s: %s", k, v)


if __name__ == "__main__":
    main()
