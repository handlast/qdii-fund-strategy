"""行情数据拉取：研报覆盖股 + 指数行情。

从研报raw数据自动提取股票列表，拉取180天日K。
支持增量更新：只拉新出现的股票。

数据源：akshare (stock_zh_a_hist, stock_zh_index_daily)
输出：data/market/stock/*.json, data/market/index/*.json

用法:
    python scripts/market_fetch.py
    python scripts/market_fetch.py --min-reports 5
    python scripts/market_fetch.py --days 90
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import akshare as ak

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.schemas import (
    IndexKlineItem,
    IndexMarketData,
    KlineItem,
    StockListData,
    StockMarketData,
)

# ── 路径 ──────────────────────────────────────────────────────────────────

MARKET_DIR = DATA_DIR / "market"
STOCK_DIR = MARKET_DIR / "stock"
INDEX_DIR = MARKET_DIR / "index"
STOCK_LIST_FILE = MARKET_DIR / "stock_list.json"

# ── 指数列表 ──────────────────────────────────────────────────────────────

INDICES: dict[str, str] = {
    "sh000001": "上证指数",
    "sh000300": "沪深300",
    "sz399006": "创业板指",
}

# ── 评级映射（用于过滤） ──────────────────────────────────────────────────

RATING_VALID = frozenset({
    "买入", "强烈推荐", "增持", "推荐", "中性", "观望",
    "减持", "回避", "卖出",
})


def extract_stock_codes(min_reports: int = 3) -> dict[str, int]:
    """从研报raw提取有评级的股票代码及研报数。"""
    raw_dir = DATA_DIR / "reports" / "raw_json"
    counts: Counter[str] = Counter()

    for f in sorted(raw_dir.glob("*.json")):
        data = json.loads(f.read_text("utf-8"))
        for it in data.get("items", []):
            code = str(it.get("stock_code", ""))
            rating = str(it.get("rating", ""))
            if code and rating in RATING_VALID:
                counts[code] += 1

    return {c: n for c, n in counts.items() if n >= min_reports}


def load_existing_codes() -> dict[str, int]:
    """加载已有的股票列表。"""
    if STOCK_LIST_FILE.exists():
        data: StockListData = json.loads(STOCK_LIST_FILE.read_text("utf-8"))
        return data.get("codes", {})
    return {}


def save_stock_list(codes: dict[str, int]) -> None:
    """保存股票列表。"""
    STOCK_LIST_FILE.parent.mkdir(parents=True, exist_ok=True)
    data: StockListData = {
        "updated_at": date.today().isoformat(),
        "total": len(codes),
        "codes": dict(sorted(codes.items(), key=lambda x: -x[1])),
    }
    STOCK_LIST_FILE.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def fetch_stock_kline(code: str, start: str, end: str) -> list[KlineItem]:
    """拉取单只股票日K线。"""
    try:
        df = ak.stock_zh_a_hist(
            symbol=code, period="daily",
            start_date=start, end_date=end, adjust="qfq"
        )
        rows: list[KlineItem] = []
        for _, r in df.iterrows():
            rows.append(KlineItem(
                date=str(r["日期"]),
                open=float(r["开盘"]),
                close=float(r["收盘"]),
                high=float(r["最高"]),
                low=float(r["最低"]),
                volume=int(r["成交量"]),
                amount=float(r["成交额"]),
                pct_chg=float(r["涨跌幅"]),
                turnover=float(r["换手率"]),
            ))
        return rows
    except Exception as e:
        print(f"    [ERR] {code}: {e}")
        return []


def fetch_index_kline(symbol: str, start: str, end: str) -> list[IndexKlineItem]:
    """拉取指数日K线。start/end格式: YYYYMMDD或YYYY-MM-DD。"""
    # 统一转为ISO格式用于比较
    start_iso = f"{start[:4]}-{start[4:6]}-{start[6:8]}" if len(start) == 8 else start
    end_iso = f"{end[:4]}-{end[4:6]}-{end[6:8]}" if len(end) == 8 else end
    try:
        df = ak.stock_zh_index_daily(symbol=symbol)
        rows: list[IndexKlineItem] = []
        for _, r in df.iterrows():
            dt = str(r["date"])[:10]
            if dt < start_iso or dt > end_iso:
                continue
            rows.append(IndexKlineItem(
                date=dt,
                open=float(r["open"]),
                close=float(r["close"]),
                high=float(r["high"]),
                low=float(r["low"]),
                volume=int(r["volume"]),
            ))
        return rows
    except Exception as e:
        print(f"    [ERR] {symbol}: {e}")
        return []


def fetch_all_stocks(
    codes: dict[str, int],
    existing: dict[str, int],
    start: str,
    end: str,
) -> int:
    """拉取所有股票日K（跳过已有）。"""
    STOCK_DIR.mkdir(parents=True, exist_ok=True)

    # 跳过已有文件
    new_codes = {c: n for c, n in codes.items() if c not in existing}
    if not new_codes:
        print("  所有股票已有数据，跳过")
        return 0

    print(f"  新增股票: {len(new_codes)}只")
    fetched = 0
    for i, (code, count) in enumerate(sorted(new_codes.items(), key=lambda x: -x[1])):
        out = STOCK_DIR / f"{code}.json"
        if out.exists():
            continue

        rows = fetch_stock_kline(code, start, end)
        data: StockMarketData = {
            "code": code,
            "report_count": count,
            "fetched_at": date.today().isoformat(),
            "kline_count": len(rows),
            "klines": rows,
        }
        out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        fetched += 1

        if (i + 1) % 50 == 0:
            print(f"    进度: {i+1}/{len(new_codes)}")
        time.sleep(0.3)

    return fetched


def fetch_all_indices(start: str, end: str) -> int:
    """拉取指数日K（增量合并，不覆盖历史数据）。"""
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    fetched = 0

    for symbol, name in INDICES.items():
        out = INDEX_DIR / f"{symbol}.json"
        rows = fetch_index_kline(symbol, start, end)

        # 增量合并：保留已有K线，只追加新数据
        if out.exists():
            try:
                existing: IndexMarketData = json.loads(out.read_text("utf-8"))
                old_klines = existing.get("klines", [])
                old_dates = {k["date"] for k in old_klines}
                new_klines = [k for k in rows if k["date"] not in old_dates]
                merged = old_klines + new_klines
                merged.sort(key=lambda k: k["date"])
                rows = merged
            except (json.JSONDecodeError, KeyError):
                pass  # 文件损坏，用新数据覆盖

        data: IndexMarketData = {
            "symbol": symbol,
            "name": name,
            "fetched_at": date.today().isoformat(),
            "kline_count": len(rows),
            "klines": rows,
        }
        out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        print(f"  {name}: {len(rows)}天")
        fetched += 1

    return fetched


def main() -> None:
    parser = argparse.ArgumentParser(description="行情数据拉取")
    parser.add_argument("--min-reports", type=int, default=3, help="最少研报数")
    parser.add_argument("--days", type=int, default=180, help="回溯天数")
    args = parser.parse_args()

    end_date = date.today()
    start_date = end_date - timedelta(days=args.days)
    start_str = start_date.strftime("%Y%m%d")
    end_str = end_date.strftime("%Y%m%d")

    print("行情数据拉取")
    print("=" * 50)
    print(f"日期范围: {start_date} ~ {end_date}")
    print(f"最少研报: {args.min_reports}篇")

    # 提取股票列表
    codes = extract_stock_codes(args.min_reports)
    print(f"\n研报覆盖股: {len(codes)}只 (>= {args.min_reports}篇)")

    # 已有数据
    existing = load_existing_codes()
    print(f"已有数据: {len(existing)}只")

    # 保存股票列表
    merged = {**existing, **codes}
    save_stock_list(merged)
    print(f"股票列表 → {STOCK_LIST_FILE}")

    # 拉指数
    print(f"\n拉取指数行情...")
    fetch_all_indices(start_str, end_str)

    # 拉股票
    print(f"\n拉取股票行情...")
    fetched = fetch_all_stocks(codes, existing, start_str, end_str)
    print(f"  新增: {fetched}只")

    # 统计
    stock_files = len(list(STOCK_DIR.glob("*.json")))
    index_files = len(list(INDEX_DIR.glob("*.json")))
    print(f"\n完成:")
    print(f"  股票: {stock_files}只")
    print(f"  指数: {index_files}个")


if __name__ == "__main__":
    main()
