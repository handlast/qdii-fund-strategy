"""全市场研报批量拉取 + 量化因子提取。

使用东方财富研报列表API按日期拉取，覆盖全市场A股研报。
输出三层因子：
1. 研报raw → data/reports/raw_json/
2. 每日热力因子 → data/factor/daily/report_heat/
3. 行业密度因子 → data/factor/daily/sector_density/

用法:
    python scripts/report_fetch.py
    python scripts/report_fetch.py --days 90
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.schemas import (
    DailyReportHeat,
    ReportRawItem,
    SectorReportDensity,
)

# ── 路径 ──────────────────────────────────────────────────────────────────

REPORT_RAW_DIR = DATA_DIR / "reports" / "raw_json"
REPORT_HEAT_DIR = DATA_DIR / "factor" / "daily" / "report_heat"
SECTOR_DENSITY_DIR = DATA_DIR / "factor" / "daily" / "sector_density"

# ── 东方财富研报列表API ───────────────────────────────────────────────────

REPORT_API_URL = "https://reportapi.eastmoney.com/report/list"
PAGE_SIZE = 100
HEADERS = {"User-Agent": "Mozilla/5.0"}

RATING_BULL = frozenset({"买入", "强烈推荐", "增持", "推荐"})
RATING_BEAR = frozenset({"减持", "卖出", "回避"})


def fetch_reports_by_date(begin: str, end: str) -> list[ReportRawItem]:
    """按日期范围拉取全市场研报，自动翻页。"""
    all_items: list[ReportRawItem] = []
    page = 1

    while True:
        params = {
            "industryCode": "*",
            "pageSize": PAGE_SIZE,
            "industry": "*",
            "rating": "*",
            "ratingChange": "*",
            "beginTime": begin,
            "endTime": end,
            "pageNo": page,
            "fields": "",
            "qType": 0,
            "orgCode": "",
            "rcode": "",
            "p": page,
            "pageNum": page,
        }
        try:
            resp = requests.get(REPORT_API_URL, params=params, headers=HEADERS, timeout=15)
            data = resp.json()
        except Exception as e:
            print(f"    [ERR] page {page}: {e}")
            break

        hits = data.get("hits", 0)
        rows = data.get("data")
        if not rows or not isinstance(rows, list):
            break

        for row in rows:
            pub_date = str(row.get("publishDate", ""))[:10]
            item = ReportRawItem(
                stock_code=str(row.get("stockCode", "")),
                title=str(row.get("title", ""))[:120],
                rating=str(row.get("emRatingName", "")),
                broker=str(row.get("orgSName", "")),
                date=pub_date,
                pdf_url=f"https://data.eastmoney.com/report/zw/stock.jshtml?infocode={row.get('infoCode', '')}",
                eps=_safe_float(row.get("predictThisYearEps")),
                pe=_safe_float(row.get("predictThisYearPe")),
                eps_next=_safe_float(row.get("predictNextYearEps")),
                pe_next=_safe_float(row.get("predictNextYearPe")),
                eps_2y=_safe_float(row.get("predictNextTwoYearEps")),
                pe_2y=_safe_float(row.get("predictNextTwoYearPe")),
                industry=str(row.get("indvInduName", "")),
            )
            all_items.append(item)

        total_pages = data.get("TotalPage", 1)
        print(f"    page {page}/{total_pages}: +{len(rows)}条 (累计{len(all_items)}/{hits})")
        if page >= total_pages:
            break
        page += 1
        time.sleep(0.3)

    return all_items


def _safe_float(val: object) -> float:
    """安全转float，NaN/None/空串 → 0.0。"""
    if val is None:
        return 0.0
    try:
        s = str(val).strip()
        if not s:
            return 0.0
        f = float(s)
        return 0.0 if math.isnan(f) else f
    except (ValueError, TypeError):
        return 0.0


def build_daily_heat(
    all_items: list[ReportRawItem],
) -> dict[str, DailyReportHeat]:
    """按日期聚合 → 每日热力因子。"""
    by_date: dict[str, list[ReportRawItem]] = {}
    for item in all_items:
        by_date.setdefault(item["date"], []).append(item)

    result: dict[str, DailyReportHeat] = {}
    for dt, items in sorted(by_date.items()):
        bull = sum(1 for it in items if it["rating"] in RATING_BULL)
        bear = sum(1 for it in items if it["rating"] in RATING_BEAR)
        rated = bull + bear
        eps_vals = [it["eps"] for it in items if it["eps"] > 0]
        pe_vals = [it["pe"] for it in items if it["pe"] > 0]
        stocks = {it["stock_code"] for it in items}
        brokers = {it["broker"] for it in items}

        sector_counts: dict[str, int] = {}
        for it in items:
            ind = it["industry"]
            if ind and ind not in ("", "nan", "None"):
                sector_counts[ind] = sector_counts.get(ind, 0) + 1
        top_sectors = dict(sorted(sector_counts.items(), key=lambda x: -x[1])[:5])

        consensus = (bull / rated * math.log(len(items) + 1)) if rated > 0 else 0.0

        result[dt] = DailyReportHeat(
            date=dt,
            report_count=len(items),
            bull_count=bull,
            bear_count=bear,
            bull_ratio=round(bull / rated, 4) if rated > 0 else 0.0,
            eps_mean=round(sum(eps_vals) / len(eps_vals), 4) if eps_vals else 0.0,
            pe_mean=round(sum(pe_vals) / len(pe_vals), 2) if pe_vals else 0.0,
            unique_stocks=len(stocks),
            unique_brokers=len(brokers),
            top_sectors=top_sectors,
            consensus_score=round(consensus, 4),
        )
    return result


def build_sector_density(
    all_items: list[ReportRawItem],
) -> dict[str, list[SectorReportDensity]]:
    """按日期+行业聚合 → 行业密度因子。"""
    by_pair: dict[tuple[str, str], list[ReportRawItem]] = {}
    for item in all_items:
        ind = item["industry"]
        if not ind or ind in ("", "nan", "None"):
            continue
        by_pair.setdefault((item["date"], ind), []).append(item)

    result: dict[str, list[SectorReportDensity]] = {}
    for (dt, sector), items in sorted(by_pair.items()):
        bull = sum(1 for it in items if it["rating"] in RATING_BULL)
        bear = sum(1 for it in items if it["rating"] in RATING_BEAR)
        rated = bull + bear
        eps_vals = [it["eps"] for it in items if it["eps"] > 0]
        pe_vals = [it["pe"] for it in items if it["pe"] > 0]
        stocks = {it["stock_code"] for it in items}

        entry = SectorReportDensity(
            date=dt,
            sector=sector,
            report_count=len(items),
            bull_count=bull,
            bear_count=bear,
            bull_ratio=round(bull / rated, 4) if rated > 0 else 0.0,
            eps_mean=round(sum(eps_vals) / len(eps_vals), 4) if eps_vals else 0.0,
            pe_mean=round(sum(pe_vals) / len(pe_vals), 2) if pe_vals else 0.0,
            stock_count=len(stocks),
        )
        result.setdefault(dt, []).append(entry)
    return result


def save_raw(all_items: list[ReportRawItem]) -> None:
    """按日期分组保存raw数据。"""
    REPORT_RAW_DIR.mkdir(parents=True, exist_ok=True)
    by_date: dict[str, list[ReportRawItem]] = {}
    for item in all_items:
        by_date.setdefault(item["date"], []).append(item)

    for dt, items in sorted(by_date.items()):
        out = REPORT_RAW_DIR / f"{dt}.json"
        data = {
            "date": dt,
            "fetched_at": datetime.now().isoformat()[:19],
            "item_count": len(items),
            "items": items,
        }
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def save_heat(heat: dict[str, DailyReportHeat]) -> None:
    """保存每日热力因子（补齐180天日历，无数据天填0）。"""
    REPORT_HEAT_DIR.mkdir(parents=True, exist_ok=True)

    # 写有数据的天
    for dt, h in sorted(heat.items()):
        out = REPORT_HEAT_DIR / f"{dt}.json"
        out.write_text(json.dumps(h, ensure_ascii=False, indent=2), encoding="utf-8")

    # 补齐无数据天
    if heat:
        dates = sorted(heat.keys())
        start = date.fromisoformat(dates[0])
        end = date.fromisoformat(dates[-1])
        d = start
        while d <= end:
            ds = d.isoformat()
            if ds not in heat:
                empty = DailyReportHeat(
                    date=ds, report_count=0, bull_count=0, bear_count=0,
                    bull_ratio=0.0, eps_mean=0.0, pe_mean=0.0,
                    unique_stocks=0, unique_brokers=0, top_sectors={},
                    consensus_score=0.0,
                )
                out = REPORT_HEAT_DIR / f"{ds}.json"
                out.write_text(json.dumps(empty, ensure_ascii=False, indent=2), encoding="utf-8")
            d += timedelta(days=1)


def save_density(density: dict[str, list[SectorReportDensity]]) -> None:
    """保存行业密度因子（补齐180天日历）。"""
    SECTOR_DENSITY_DIR.mkdir(parents=True, exist_ok=True)

    for dt, entries in sorted(density.items()):
        out = SECTOR_DENSITY_DIR / f"{dt}.json"
        data = {"date": dt, "sector_count": len(entries), "sectors": entries}
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    # 补齐无数据天
    if density:
        dates = sorted(density.keys())
        start = date.fromisoformat(dates[0])
        end = date.fromisoformat(dates[-1])
        d = start
        while d <= end:
            ds = d.isoformat()
            if ds not in density:
                out = SECTOR_DENSITY_DIR / f"{ds}.json"
                out.write_text(json.dumps({"date": ds, "sector_count": 0, "sectors": []}, ensure_ascii=False, indent=2), encoding="utf-8")
            d += timedelta(days=1)


def main() -> None:
    parser = argparse.ArgumentParser(description="全市场研报批量拉取+量化因子")
    parser.add_argument("--days", type=int, default=180, help="回溯天数")
    args = parser.parse_args()

    end_date = date.today()
    begin_date = end_date - timedelta(days=args.days)
    print(f"全市场研报拉取: {begin_date} ~ {end_date} ({args.days}天)")
    print(f"API: {REPORT_API_URL}")
    print()

    # 按月分批拉取（API有条数限制）
    all_items: list[ReportRawItem] = []
    current = begin_date
    while current < end_date:
        month_end = (current.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        if month_end > end_date:
            month_end = end_date
        begin_str = current.strftime("%Y-%m-%d")
        end_str = month_end.strftime("%Y-%m-%d")
        print(f"  拉取 {begin_str} ~ {end_str}:")
        items = fetch_reports_by_date(begin_str, end_str)
        all_items.extend(items)
        print(f"    小计: {len(items)}条")
        current = month_end + timedelta(days=1)
        time.sleep(0.5)

    print(f"\n总计: {len(all_items)}条研报")

    # 保存raw
    save_raw(all_items)
    print(f"  raw → {REPORT_RAW_DIR}")

    # 构建热力因子（自动补齐日历）
    heat = build_daily_heat(all_items)
    save_heat(heat)
    heat_files = len(list(REPORT_HEAT_DIR.glob("*.json")))
    print(f"  每日热力 → {REPORT_HEAT_DIR} ({heat_files}文件)")

    # 构建行业密度
    density = build_sector_density(all_items)
    save_density(density)
    density_files = len(list(SECTOR_DENSITY_DIR.glob("*.json")))
    print(f"  行业密度 → {SECTOR_DENSITY_DIR} ({density_files}文件)")

    # 统计
    if heat:
        dates = sorted(heat.keys())
        total_reports = sum(h["report_count"] for h in heat.values())
        has_data = sum(1 for h in heat.values() if h["report_count"] > 0)
        avg_per_day = total_reports / has_data if has_data > 0 else 0
        print(f"\n统计:")
        print(f"  日期范围: {dates[0]} ~ {dates[-1]}")
        print(f"  总文件: {heat_files}")
        print(f"  有研报: {has_data}天")
        print(f"  无研报: {heat_files - has_data}天")
        print(f"  总研报: {total_reports}")
        print(f"  日均: {avg_per_day:.1f}条")


if __name__ == "__main__":
    main()
