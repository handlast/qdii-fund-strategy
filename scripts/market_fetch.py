"""行情数据拉取：研报覆盖股 + 指数行情。

从研报raw数据自动提取股票列表，按日期增量合并日K。
默认只拉近日增量；历史回填请显式传 --start-date/--end-date。

数据源：akshare (stock_zh_a_hist, stock_zh_index_daily)
输出：data/market/stock/*.json, data/market/index/*.json

用法:
    python scripts/market_fetch.py
    python scripts/market_fetch.py --min-reports 5
    python scripts/market_fetch.py --days 90
    python scripts/market_fetch.py --start-date 2021-01-01 --end-date 2026-07-04
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR, LOCAL_LIBS
from core.schemas import (
    IndexKlineItem,
    IndexMarketData,
    KlineItem,
    StockListData,
    StockMarketData,
)

if LOCAL_LIBS.exists():
    sys.path.insert(0, str(LOCAL_LIBS))

_FETCH_SOURCE_BY_LABEL: dict[str, str] = {}

# ── 路径 ──────────────────────────────────────────────────────────────────

MARKET_DIR = DATA_DIR / "market"
STOCK_DIR = MARKET_DIR / "stock"
INDEX_DIR = MARKET_DIR / "index"
STOCK_LIST_FILE = MARKET_DIR / "stock_list.json"
RESULTS_DIR = _ROOT / "results"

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


def _akshare():
    import akshare as ak

    return ak


def parse_date_arg(value: str) -> date:
    """解析 YYYY-MM-DD 或 YYYYMMDD 日期。"""
    text = value.strip()
    if len(text) == 8 and text.isdigit():
        return date.fromisoformat(f"{text[:4]}-{text[4:6]}-{text[6:8]}")
    return date.fromisoformat(text)


def resolve_date_range(
    days: int,
    start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[date, date]:
    end = parse_date_arg(end_date) if end_date else date.today()
    start = parse_date_arg(start_date) if start_date else end - timedelta(days=max(0, days))
    if start > end:
        raise ValueError(f"start date after end date: {start} > {end}")
    return start, end


def ak_date(value: date) -> str:
    return value.strftime("%Y%m%d")


def kline_range(rows: list[dict[str, object]]) -> tuple[str, str]:
    dates = sorted(str(row.get("date", "")) for row in rows if row.get("date"))
    if not dates:
        return "", ""
    return dates[0], dates[-1]


def merge_klines_by_date(
    old_klines: list[dict[str, object]],
    new_klines: list[dict[str, object]],
) -> list[dict[str, object]]:
    """按 date 合并K线：新拉取数据覆盖同日期旧值，补齐缺失日期。"""
    merged: dict[str, dict[str, object]] = {}
    for row in old_klines:
        dt = str(row.get("date", ""))
        if dt:
            merged[dt] = dict(row)
    for row in new_klines:
        dt = str(row.get("date", ""))
        if dt:
            merged[dt] = dict(row)
    return [merged[dt] for dt in sorted(merged)]


def merge_kline_stats(
    old_klines: list[dict[str, object]],
    fetched_rows: list[dict[str, object]],
    merged_rows: list[dict[str, object]],
) -> dict[str, int]:
    old_dates = {str(row.get("date", "")) for row in old_klines if row.get("date")}
    fetched_dates = {str(row.get("date", "")) for row in fetched_rows if row.get("date")}
    final_dates = {str(row.get("date", "")) for row in merged_rows if row.get("date")}
    return {
        "added": len(fetched_dates - old_dates),
        "updated": len(fetched_dates & old_dates),
        "removed_duplicates": max(
            0,
            len(old_klines) + len(fetched_rows) - len(final_dates) - len(fetched_dates & old_dates),
        ),
    }


def stock_symbol_with_exchange(code: str) -> str:
    """转换为 AkShare 新浪/腾讯接口需要的带交易所前缀代码。"""
    if code.startswith("920"):
        return f"bj{code}"
    if code.startswith(("6", "9")):
        return f"sh{code}"
    if code.startswith(("0", "2", "3")):
        return f"sz{code}"
    if code.startswith(("4", "8")):
        return f"bj{code}"
    return code


def load_existing_klines(path: Path) -> tuple[dict[str, object], list[dict[str, object]]]:
    if not path.exists():
        return {}, []
    try:
        data = json.loads(path.read_text("utf-8"))
    except json.JSONDecodeError as exc:
        print(f"    [WARN] {path.name}: JSON解析失败，将用本次拉取结果重建：{exc}")
        return {}, []
    rows = data.get("klines", [])
    if not isinstance(rows, list):
        print(f"    [WARN] {path.name}: klines不是list，将用本次拉取结果重建")
        return data, []
    return data, [row for row in rows if isinstance(row, dict)]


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


def _fetch_stock_kline_em(code: str, start: str, end: str) -> list[KlineItem]:
    """东方财富接口：字段最完整，优先使用。"""
    ak = _akshare()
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


def _fetch_stock_kline_daily(code: str, start: str, end: str) -> list[KlineItem]:
    """新浪日线备用接口：真实K线，补齐 pct_chg/turnover 单位后写入同一 schema。"""
    ak = _akshare()
    df = ak.stock_zh_a_daily(
        symbol=stock_symbol_with_exchange(code),
        start_date=start,
        end_date=end,
        adjust="qfq",
    )
    if df is None or df.empty:
        return []
    df = df.sort_values("date").reset_index(drop=True)
    rows: list[KlineItem] = []
    prev_close: float | None = None
    for _, r in df.iterrows():
        close = float(r["close"])
        pct_chg = 0.0 if prev_close in (None, 0) else (close / prev_close - 1) * 100
        prev_close = close
        rows.append(KlineItem(
            date=str(r["date"])[:10],
            open=float(r["open"]),
            close=close,
            high=float(r["high"]),
            low=float(r["low"]),
            volume=int(round(float(r.get("volume", 0) or 0) / 100)),
            amount=float(r.get("amount", 0) or 0),
            pct_chg=round(pct_chg, 4),
            turnover=round(float(r.get("turnover", 0) or 0) * 100, 4),
        ))
    return rows


def _fetch_stock_kline_tx(code: str, start: str, end: str) -> list[KlineItem]:
    """腾讯日线兜底接口：用于新浪接口缺失的特殊股票，保持同一K线schema。"""
    ak = _akshare()
    df = ak.stock_zh_a_hist_tx(
        symbol=stock_symbol_with_exchange(code),
        start_date=start,
        end_date=end,
        adjust="qfq",
    )
    if df is None or df.empty:
        return []
    df = df.sort_values("date").reset_index(drop=True)
    rows: list[KlineItem] = []
    prev_close: float | None = None
    for _, r in df.iterrows():
        close = float(r["close"])
        pct_chg = 0.0 if prev_close in (None, 0) else (close / prev_close - 1) * 100
        prev_close = close
        rows.append(KlineItem(
            date=str(r["date"])[:10],
            open=float(r["open"]),
            close=close,
            high=float(r["high"]),
            low=float(r["low"]),
            # 腾讯 amount 实际是成交量（手），接口不提供成交额。
            volume=int(round(float(r.get("amount", 0) or 0))),
            amount=0.0,
            pct_chg=round(pct_chg, 4),
            turnover=0.0,
        ))
    return rows


def _fetch_stock_kline_once(code: str, start: str, end: str) -> list[KlineItem]:
    """拉取单只股票日K线，主接口失败时使用真实备用接口。"""
    primary_error = ""
    daily_error = ""
    try:
        rows = _fetch_stock_kline_em(code, start, end)
        if rows:
            _FETCH_SOURCE_BY_LABEL[code] = "akshare.stock_zh_a_hist"
            return rows
        primary_error = "empty_response"
    except Exception as exc:
        primary_error = f"{type(exc).__name__}: {exc}"

    print(f"    [WARN] {code}: stock_zh_a_hist失败，改用stock_zh_a_daily: {primary_error}")
    try:
        rows = _fetch_stock_kline_daily(code, start, end)
        if rows:
            _FETCH_SOURCE_BY_LABEL[code] = "akshare.stock_zh_a_daily"
            return rows
        raise RuntimeError("stock_zh_a_daily empty_response")
    except Exception as exc:
        daily_error = f"{type(exc).__name__}: {exc}"

    print(f"    [WARN] {code}: stock_zh_a_daily失败，改用stock_zh_a_hist_tx: {daily_error}")
    try:
        rows = _fetch_stock_kline_tx(code, start, end)
        if rows:
            _FETCH_SOURCE_BY_LABEL[code] = "akshare.stock_zh_a_hist_tx"
            return rows
        raise RuntimeError("stock_zh_a_hist_tx empty_response")
    except Exception as exc:
        _FETCH_SOURCE_BY_LABEL[code] = "failed"
        raise RuntimeError(
            f"primary={primary_error}; daily={daily_error}; tx={type(exc).__name__}: {exc}"
        ) from exc


def fetch_stock_kline_by_source(code: str, start: str, end: str, source: str) -> list[KlineItem]:
    if source == "em":
        rows = _fetch_stock_kline_em(code, start, end)
        _FETCH_SOURCE_BY_LABEL[code] = "akshare.stock_zh_a_hist"
        return rows
    if source == "daily":
        rows = _fetch_stock_kline_daily(code, start, end)
        _FETCH_SOURCE_BY_LABEL[code] = "akshare.stock_zh_a_daily"
        return rows
    if source == "tx":
        rows = _fetch_stock_kline_tx(code, start, end)
        _FETCH_SOURCE_BY_LABEL[code] = "akshare.stock_zh_a_hist_tx"
        return rows
    return _fetch_stock_kline_once(code, start, end)


def fetch_stock_kline(code: str, start: str, end: str) -> list[KlineItem]:
    """拉取单只股票日K线。保留旧接口：失败返回空list。"""
    try:
        return _fetch_stock_kline_once(code, start, end)
    except Exception as e:
        print(f"    [ERR] {code}: {e}")
        return []


def _fetch_index_kline_once(symbol: str, start: str, end: str) -> list[IndexKlineItem]:
    """拉取指数日K线，异常交给调用方记录和重试。"""
    start_iso = f"{start[:4]}-{start[4:6]}-{start[6:8]}" if len(start) == 8 else start
    end_iso = f"{end[:4]}-{end[4:6]}-{end[6:8]}" if len(end) == 8 else end
    ak = _akshare()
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


def fetch_index_kline(symbol: str, start: str, end: str) -> list[IndexKlineItem]:
    """拉取指数日K线。start/end格式: YYYYMMDD或YYYY-MM-DD。"""
    try:
        return _fetch_index_kline_once(symbol, start, end)
    except Exception as e:
        print(f"    [ERR] {symbol}: {e}")
        return []


def fetch_with_retry(
    label: str,
    fetcher: Any,
    start: str,
    end: str,
    retries: int,
    retry_sleep_sec: float,
) -> tuple[list[dict[str, object]], str]:
    """带重试的行情拉取。返回(rows, error)，空返回也记录为明确失败原因。"""
    attempts = max(1, retries + 1)
    last_error = ""
    for attempt in range(1, attempts + 1):
        try:
            rows = fetcher(label, start, end)
            if rows:
                return list(rows), ""
            last_error = "empty_response"
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        if attempt < attempts:
            print(f"    [WARN] {label}: 第{attempt}/{attempts}次失败: {last_error}，等待重试")
            time.sleep(retry_sleep_sec * attempt)
    return [], last_error


def should_fetch_history(
    old_klines: list[dict[str, object]],
    only_missing_start_date: date | None,
    required_end_date: date | None,
) -> bool:
    """判断是否需要拉取：支持只补短历史，同时仍可补缺失的最新日期。"""
    if only_missing_start_date is None and required_end_date is None:
        return True
    old_start, old_end = kline_range(old_klines)
    if not old_klines or not old_start or not old_end:
        return True
    if only_missing_start_date is not None:
        parsed_start = parse_date_arg(old_start)
        if parsed_start > only_missing_start_date:
            return True
    if required_end_date is not None:
        parsed_end = parse_date_arg(old_end)
        if parsed_end < required_end_date:
            return True
    return False


def write_failure_report(failures: list[dict[str, object]], prefix: str) -> Path | None:
    if not failures:
        return None
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    path = RESULTS_DIR / f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path.write_text(json.dumps({
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "failure_count": len(failures),
        "failures": failures,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def fetch_all_stocks(
    codes: dict[str, int],
    start: str,
    end: str,
    *,
    sleep_sec: float = 0.3,
    retries: int = 0,
    retry_sleep_sec: float = 2.0,
    only_missing_start_date: date | None = None,
    required_end_date: date | None = None,
    limit: int | None = None,
    stock_source: str = "auto",
) -> int:
    """拉取所有股票日K，并按 date 回填合并。"""
    STOCK_DIR.mkdir(parents=True, exist_ok=True)

    if not codes:
        print("  无股票代码，跳过")
        return 0

    candidates: list[tuple[str, int, Path, dict[str, object], list[dict[str, object]]]] = []
    skipped = 0
    for code, count in sorted(codes.items(), key=lambda x: -x[1]):
        out = STOCK_DIR / f"{code}.json"
        existing_data, old_klines = load_existing_klines(out)
        if should_fetch_history(old_klines, only_missing_start_date, required_end_date):
            candidates.append((code, count, out, existing_data, old_klines))
        else:
            skipped += 1
    if limit is not None:
        candidates = candidates[:max(0, limit)]

    print(f"  更新股票: {len(candidates)}只")
    written = 0
    failures: list[dict[str, object]] = []
    for i, (code, count, out, existing_data, old_klines) in enumerate(candidates):
        old_start, old_end = kline_range(old_klines)

        fetched_rows, fetch_error = fetch_with_retry(
            code,
            lambda label, s, e: fetch_stock_kline_by_source(label, s, e, stock_source),
            start,
            end,
            retries=retries,
            retry_sleep_sec=retry_sleep_sec,
        )
        if not fetched_rows and old_klines:
            print(f"    [WARN] {code}: 本次无返回，保留已有 {len(old_klines)} 天 ({old_start}~{old_end})")
            failures.append({
                "kind": "stock",
                "code": code,
                "requested_start": start,
                "requested_end": end,
                "old_start": old_start,
                "old_end": old_end,
                "old_count": len(old_klines),
                "error": fetch_error or "empty_response",
            })
            continue
        if not fetched_rows and not old_klines:
            print(f"    [WARN] {code}: 无历史且本次无返回，未创建空文件")
            failures.append({
                "kind": "stock",
                "code": code,
                "requested_start": start,
                "requested_end": end,
                "old_start": "",
                "old_end": "",
                "old_count": 0,
                "error": fetch_error or "empty_response",
            })
            continue

        rows = merge_klines_by_date(old_klines, fetched_rows)
        stats = merge_kline_stats(old_klines, fetched_rows, rows)
        source = _FETCH_SOURCE_BY_LABEL.get(code, "unknown")
        data: StockMarketData = {
            "code": code,
            "report_count": count,
            "fetched_at": date.today().isoformat(),
            "kline_count": len(rows),
            "klines": rows,
        }
        if existing_data.get("code") and existing_data.get("code") != code:
            print(f"    [WARN] {code}: 旧文件code={existing_data.get('code')}，本次按文件名写回")
        out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        start_after, end_after = kline_range(rows)
        print(
            f"    {code}: old={len(old_klines)}({old_start or '-'}~{old_end or '-'}) "
            f"fetch={len(fetched_rows)} add={stats['added']} update={stats['updated']} "
            f"final={len(rows)}({start_after}~{end_after}) "
            f"source={source}"
        )
        written += 1

        if (i + 1) % 50 == 0:
            print(f"    进度: {i+1}/{len(candidates)}")
        if sleep_sec > 0:
            time.sleep(sleep_sec)

    if skipped:
        print(f"  已跳过无需回填: {skipped}只")
    failure_path = write_failure_report(failures, "market_fetch_stock_failures")
    if failure_path:
        print(f"  失败清单 → {failure_path}")

    return written


def fetch_all_indices(
    start: str,
    end: str,
    *,
    retries: int = 0,
    retry_sleep_sec: float = 2.0,
) -> int:
    """拉取指数日K（按 date 回填合并，新数据覆盖同日期旧值）。"""
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    written = 0
    failures: list[dict[str, object]] = []

    for symbol, name in INDICES.items():
        out = INDEX_DIR / f"{symbol}.json"
        _existing_data, old_klines = load_existing_klines(out)
        old_start, old_end = kline_range(old_klines)
        fetched_rows, fetch_error = fetch_with_retry(
            symbol,
            _fetch_index_kline_once,
            start,
            end,
            retries=retries,
            retry_sleep_sec=retry_sleep_sec,
        )
        if not fetched_rows and old_klines:
            print(f"  [WARN] {name}: 本次无返回，保留已有 {len(old_klines)} 天 ({old_start}~{old_end})")
            failures.append({
                "kind": "index",
                "symbol": symbol,
                "name": name,
                "requested_start": start,
                "requested_end": end,
                "old_start": old_start,
                "old_end": old_end,
                "old_count": len(old_klines),
                "error": fetch_error or "empty_response",
            })
            continue
        if not fetched_rows and not old_klines:
            print(f"  [WARN] {name}: 无历史且本次无返回，未创建空文件")
            failures.append({
                "kind": "index",
                "symbol": symbol,
                "name": name,
                "requested_start": start,
                "requested_end": end,
                "old_start": "",
                "old_end": "",
                "old_count": 0,
                "error": fetch_error or "empty_response",
            })
            continue

        rows = merge_klines_by_date(old_klines, fetched_rows)
        stats = merge_kline_stats(old_klines, fetched_rows, rows)

        data: IndexMarketData = {
            "symbol": symbol,
            "name": name,
            "fetched_at": date.today().isoformat(),
            "kline_count": len(rows),
            "klines": rows,
        }
        out.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        start_after, end_after = kline_range(rows)
        print(
            f"  {name}: old={len(old_klines)}({old_start or '-'}~{old_end or '-'}) "
            f"fetch={len(fetched_rows)} add={stats['added']} update={stats['updated']} "
            f"final={len(rows)}({start_after}~{end_after})"
        )
        written += 1

    failure_path = write_failure_report(failures, "market_fetch_index_failures")
    if failure_path:
        print(f"  指数失败清单 → {failure_path}")

    return written


def main() -> None:
    parser = argparse.ArgumentParser(description="行情数据拉取")
    parser.add_argument("--min-reports", type=int, default=3, help="最少研报数")
    parser.add_argument("--days", type=int, default=1, help="无start-date时的回溯天数")
    parser.add_argument("--start-date", default=None, help="历史回填开始日期 YYYY-MM-DD 或 YYYYMMDD")
    parser.add_argument("--end-date", default=None, help="历史回填结束日期 YYYY-MM-DD 或 YYYYMMDD，默认今天")
    parser.add_argument("--sleep-sec", type=float, default=0.3, help="股票接口每只之间等待秒数")
    parser.add_argument("--retries", type=int, default=0, help="单接口失败后的重试次数")
    parser.add_argument("--retry-sleep-sec", type=float, default=2.0, help="重试基础等待秒数，会按attempt递增")
    parser.add_argument("--only-missing-start-date", default=None, help="只拉取现有最早日期晚于该日期的股票")
    parser.add_argument("--require-end-date", default=None, help="只拉取现有最晚日期早于该日期的股票")
    parser.add_argument("--limit", type=int, default=None, help="仅处理前N只股票，便于分批回填")
    parser.add_argument(
        "--stock-source",
        choices=("auto", "em", "daily", "tx"),
        default="auto",
        help="股票日线来源：auto先东方财富失败再备用，daily直接用新浪日线备用源，tx使用腾讯兜底源",
    )
    args = parser.parse_args()

    start_date, end_date = resolve_date_range(args.days, args.start_date, args.end_date)
    start_str = ak_date(start_date)
    end_str = ak_date(end_date)

    print("行情数据拉取")
    print("=" * 50)
    print(f"日期范围: {start_date} ~ {end_date}")
    print(f"最少研报: {args.min_reports}篇")
    if args.only_missing_start_date:
        print(f"只补短历史: earliest > {parse_date_arg(args.only_missing_start_date)}")
    if args.require_end_date:
        print(f"只补未到结束日: latest < {parse_date_arg(args.require_end_date)}")
    if args.retries:
        print(f"失败重试: {args.retries}次，基础等待 {args.retry_sleep_sec}s")
    print(f"股票数据源模式: {args.stock_source}")

    # 提取股票列表
    codes = extract_stock_codes(args.min_reports)
    print(f"\n研报覆盖股: {len(codes)}只 (>= {args.min_reports}篇)")

    # 已有数据
    existing = load_existing_codes()
    print(f"已有数据: {len(existing)}只")

    # 保存股票列表
    merged = dict(existing)
    for code, count in codes.items():
        merged[code] = max(int(merged.get(code, 0)), int(count))
    save_stock_list(merged)
    print(f"股票列表 → {STOCK_LIST_FILE}")

    # 拉指数
    print(f"\n拉取指数行情...")
    fetch_all_indices(start_str, end_str, retries=args.retries, retry_sleep_sec=args.retry_sleep_sec)

    # 拉股票
    print(f"\n拉取股票行情...")
    written = fetch_all_stocks(
        merged,
        start_str,
        end_str,
        sleep_sec=args.sleep_sec,
        retries=args.retries,
        retry_sleep_sec=args.retry_sleep_sec,
        only_missing_start_date=parse_date_arg(args.only_missing_start_date) if args.only_missing_start_date else None,
        required_end_date=parse_date_arg(args.require_end_date) if args.require_end_date else None,
        limit=args.limit,
        stock_source=args.stock_source,
    )
    print(f"  写入/更新: {written}只")

    # 统计
    stock_files = len(list(STOCK_DIR.glob("*.json")))
    index_files = len(list(INDEX_DIR.glob("*.json")))
    print(f"\n完成:")
    print(f"  股票: {stock_files}只")
    print(f"  指数: {index_files}个")


if __name__ == "__main__":
    main()
