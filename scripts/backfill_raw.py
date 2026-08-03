"""近五年全接口历史数据回填。

拉取所有接口的5年历史数据，按规范格式分类存储。
每个接口独立函数，失败不影响其他接口。

用法:
    python scripts/backfill_raw.py              # 全量回填
    python scripts/backfill_raw.py --only vix   # 只回填指定接口
    python scripts/backfill_raw.py --list       # 列出所有接口
    python scripts/backfill_raw.py --force signal  # 强制重新拉取(忽略已存在)
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("backfill")

RAW_DIR = DATA_DIR / "raw"
START_DATE = "2021-07-01"
END_DATE = date.today().isoformat()

FORCE_SET: set[str] = set()  # --force 的任务名


# ── 工具 ─────────────────────────────────────────────────────────────────────

def _ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)

def _save_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8-sig")
    log.info("  -> %s (%d行x%d列)", path.name, len(df), len(df.columns))

def _save_json(data: object, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

def _retry(func, *args, retries=2, delay=3, label="", **kwargs):
    timeout = kwargs.pop("timeout_sec", 30)
    import concurrent.futures
    for attempt in range(retries + 1):
        try:
            if timeout:
                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
                    future = executor.submit(func, *args, **kwargs)
                    return future.result(timeout=timeout)
            else:
                return func(*args, **kwargs)
        except concurrent.futures.TimeoutError:
            log.warning("  %s 超时(%ds), 重试%d/%d", label, timeout, attempt+1, retries)
            time.sleep(delay)
        except Exception as e:
            if attempt < retries:
                log.warning("  %s 失败: %s, 重试%d/%d", label, e, attempt+1, retries)
                time.sleep(delay)
            else:
                log.error("  %s 最终失败: %s", label, e)
                raise

def _is_forced(name: str) -> bool:
    return name in FORCE_SET

def _get_trading_days() -> list[date]:
    """从已有指数数据获取交易日列表(快速,无API调用)。"""
    idx_dir = RAW_DIR / "market" / "index"
    for f in idx_dir.glob("*.csv"):
        df = pd.read_csv(f, usecols=["date"])
        df["date"] = pd.to_datetime(df["date"]).dt.date
        days = sorted(df[df["date"] >= date.fromisoformat(START_DATE)]["date"].unique())
        if days:
            log.info("  交易日列表: %d天 (来自%s)", len(days), f.name)
            return days
    log.warning("  无指数数据，生成工作日近似列表")
    days = []
    d = date.fromisoformat(START_DATE)
    end = date.fromisoformat(END_DATE)
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


# ══════════════════════════════════════════════════════════════════════════════
# 1. 基金净值 (fund/nav/{code}.csv)
# ══════════════════════════════════════════════════════════════════════════════

def backfill_fund_nav() -> None:
    import akshare as ak
    out_dir = RAW_DIR / "fund" / "nav"
    _ensure_dir(out_dir)

    src_dir = DATA_DIR / "historical" / "nav"
    copied = 0
    if src_dir.exists():
        for f in src_dir.glob("*.csv"):
            dst = out_dir / f.name
            if not dst.exists():
                df = pd.read_csv(f)
                if "daily_return_pct" in df.columns:
                    df = df.rename(columns={"daily_return_pct": "daily_return"})
                if "date" in df.columns:
                    df["date"] = pd.to_datetime(df["date"], errors="coerce")
                    df = df[df["date"] >= START_DATE]
                _save_csv(df, dst)
                copied += 1
    log.info("[fund_nav] 从已有目录复制 %d 只", copied)

    uni_path = DATA_DIR / "historical" / "funds_universe.csv"
    if not uni_path.exists():
        log.warning("[fund_nav] 无universe文件，跳过补充")
        return

    uni = pd.read_csv(uni_path, dtype=str)
    code_col = "code" if "code" in uni.columns else uni.columns[0]
    codes = uni[code_col].astype(str).str.zfill(6).tolist()

    new_count = 0
    for i, code in enumerate(codes):
        dst = out_dir / f"{code}.csv"
        if dst.exists():
            continue
        try:
            raw = _retry(ak.fund_open_fund_info_em, symbol=code, indicator="单位净值走势",
                        period="成立来", retries=1, timeout_sec=30, label=f"NAV:{code}")
            if raw is None or raw.empty:
                continue
            df = raw.rename(columns={"净值日期": "date", "单位净值": "nav", "日增长率": "daily_return"})
            df["date"] = pd.to_datetime(df["date"])
            df["nav"] = pd.to_numeric(df["nav"], errors="coerce")
            df["daily_return"] = pd.to_numeric(df.get("daily_return", pd.Series(dtype=float)), errors="coerce")
            df = df[["date", "nav", "daily_return"]].dropna(subset=["date", "nav"])
            df = df[df["date"] >= START_DATE].sort_values("date")
            if len(df) >= 60:
                _save_csv(df, dst)
                new_count += 1
            time.sleep(0.5)
        except Exception as e:
            log.debug("  %s 跳过: %s", code, e)
        if (i + 1) % 50 == 0:
            log.info("  fund_nav 进度: %d/%d, 新增%d", i+1, len(codes), new_count)
    log.info("[fund_nav] 完成, 新增 %d 只", new_count)


# ══════════════════════════════════════════════════════════════════════════════
# 2. 指数行情 (market/index/{symbol}.csv)
# ══════════════════════════════════════════════════════════════════════════════

INDICES = {
    "sh000001": "上证指数",
    "sh000300": "沪深300",
    "sz399006": "创业板指",
    "sh000905": "中证500",
    "sh000852": "中证1000",
    "sh000016": "上证50",
    "sz399001": "深证成指",
    "sz399005": "中小板指",
    "sh000688": "科创50",
    "sz399303": "国证2000",
}

def backfill_index_kline() -> None:
    import akshare as ak
    out_dir = RAW_DIR / "market" / "index"
    _ensure_dir(out_dir)

    for symbol, name in INDICES.items():
        dst = out_dir / f"{symbol}.csv"
        if dst.exists() and not _is_forced("index"):
            log.info("[index] %s 已存在，跳过", symbol)
            continue
        try:
            raw = _retry(ak.stock_zh_index_daily, symbol=symbol, retries=1, timeout_sec=30, label=symbol)
            df = raw.rename(columns={"date": "date", "open": "open", "close": "close",
                                     "high": "high", "low": "low", "volume": "volume"})
            df["date"] = pd.to_datetime(df["date"])
            df = df[df["date"] >= START_DATE][["date", "open", "close", "high", "low", "volume"]]
            df = df.sort_values("date").drop_duplicates("date")
            _save_csv(df, dst)
            time.sleep(0.5)
        except Exception as e:
            log.error("[index] %s(%s) 失败: %s", name, symbol, e)
    log.info("[index] 完成")


# ══════════════════════════════════════════════════════════════════════════════
# 3. VIX (market/macro/vix.csv)
# ══════════════════════════════════════════════════════════════════════════════

def backfill_vix() -> None:
    out_dir = RAW_DIR / "market" / "macro"
    _ensure_dir(out_dir)
    dst = out_dir / "vix.csv"
    if dst.exists() and not _is_forced("vix"):
        log.info("[vix] 已存在，跳过")
        return

    url = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
    cache = DATA_DIR / "vix_history.csv"

    try:
        raw = pd.read_csv(url)
        raw.to_csv(cache, index=False)
    except Exception:
        if cache.exists():
            raw = pd.read_csv(cache)
        else:
            log.error("[vix] 无法获取VIX数据")
            return

    df = raw.rename(columns={"DATE": "date", "CLOSE": "vix_close"})
    df["date"] = pd.to_datetime(df["date"])
    df["vix_close"] = pd.to_numeric(df["vix_close"], errors="coerce")
    df = df[["date", "vix_close"]].dropna()
    df = df[df["date"] >= START_DATE].sort_values("date").drop_duplicates("date")
    _save_csv(df, dst)
    log.info("[vix] 完成")


# ══════════════════════════════════════════════════════════════════════════════
# 4. FRED系列 (market/macro/*.csv)
# ══════════════════════════════════════════════════════════════════════════════

FRED_SERIES = {
    "DGS10": ("us10y.csv", "us10y_yield"),
    "DFII10": ("tips10y.csv", "us10y_real_yield"),
    "BAMLH0A0HYM2": ("credit_spread.csv", "hy_credit_spread"),
    "DTWEXBGS": ("dxy.csv", "dxy_close"),
}

def backfill_fred() -> None:
    out_dir = RAW_DIR / "market" / "macro"
    _ensure_dir(out_dir)

    for series_id, (filename, col_name) in FRED_SERIES.items():
        dst = out_dir / filename
        if dst.exists() and not _is_forced("fred"):
            log.info("[fred] %s 已存在，跳过", filename)
            continue
        try:
            url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
            raw = _retry(pd.read_csv, url, retries=2, timeout_sec=30, label=f"FRED:{series_id}")
            df = raw.rename(columns={"observation_date": "date", series_id: col_name})
            df["date"] = pd.to_datetime(df["date"])
            df[col_name] = pd.to_numeric(df[col_name], errors="coerce")
            df = df[["date", col_name]].dropna()
            df = df[df["date"] >= START_DATE].sort_values("date").drop_duplicates("date")
            _save_csv(df, dst)
            time.sleep(1)
        except Exception as e:
            log.error("[fred] %s 失败: %s", series_id, e)

    dst_us10y = out_dir / "us10y_akshare.csv"
    if not dst_us10y.exists() or _is_forced("fred"):
        try:
            import akshare as ak
            raw = _retry(ak.bond_zh_us_rate, start_date="20210101", retries=1, timeout_sec=30, label="US10Y_AK")
            df = raw.rename(columns={"日期": "date", "美国国债收益率10年": "us10y_yield"})
            df["date"] = pd.to_datetime(df["date"])
            df["us10y_yield"] = pd.to_numeric(df["us10y_yield"], errors="coerce")
            df = df[["date", "us10y_yield"]].dropna()
            df = df[df["date"] >= START_DATE].sort_values("date").drop_duplicates("date")
            _save_csv(df, dst_us10y)
        except Exception as e:
            log.error("[fred] US10Y akshare 备源失败: %s", e)

    log.info("[fred] 完成")


# ══════════════════════════════════════════════════════════════════════════════
# 5. 汇率 USDCNY (market/macro/usdcny.csv)
# ══════════════════════════════════════════════════════════════════════════════

def backfill_usdcny() -> None:
    import akshare as ak
    out_dir = RAW_DIR / "market" / "macro"
    _ensure_dir(out_dir)
    dst = out_dir / "usdcny.csv"
    if dst.exists() and not _is_forced("usdcny"):
        log.info("[usdcny] 已存在，跳过")
        return

    for symbol in ("USDCNYC", "USDCNH"):
        try:
            raw = _retry(ak.forex_hist_em, symbol=symbol, retries=1, timeout_sec=30, label=symbol)
            df = raw.rename(columns={"日期": "date", "最新价": "usdcny"})
            df["date"] = pd.to_datetime(df["date"])
            df["usdcny"] = pd.to_numeric(df["usdcny"], errors="coerce")
            df = df[["date", "usdcny"]].dropna()
            df = df[df["date"] >= START_DATE].sort_values("date").drop_duplicates("date")
            _save_csv(df, dst)
            log.info("[usdcny] 完成 (%s)", symbol)
            return
        except Exception as e:
            log.warning("[usdcny] %s 失败: %s", symbol, e)

    try:
        url = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DEXCHUS"
        raw = _retry(pd.read_csv, url, retries=1, timeout_sec=30, label="USDCNY_FRED")
        df = raw.rename(columns={"observation_date": "date", "DEXCHUS": "usdcny"})
        df["date"] = pd.to_datetime(df["date"])
        df["usdcny"] = pd.to_numeric(df["usdcny"], errors="coerce")
        df = df[["date", "usdcny"]].dropna()
        df = df[df["date"] >= START_DATE].sort_values("date").drop_duplicates("date")
        _save_csv(df, dst)
        log.info("[usdcny] 完成 (FRED)")
    except Exception as e:
        log.error("[usdcny] 全部失败: %s", e)


# ══════════════════════════════════════════════════════════════════════════════
# 6. ETF (market/etf/{symbol}.csv)
# ══════════════════════════════════════════════════════════════════════════════

ETF_LIST = [("SPY", "spy"), ("QQQ", "qqq"), ("RSP", "rsp")]

A_SHARE_ETFS = [
    ("510300", "沪深300ETF", "hs300"),
    ("510500", "中证500ETF", "zz500"),
    ("510050", "上证50ETF", "sz50"),
    ("159915", "创业板ETF", "cyb"),
    ("518880", "黄金ETF", "gold"),
    ("513100", "纳指ETF", "nasdaq"),
    ("513050", "中概互联ETF", "kgi"),
]

def backfill_etf() -> None:
    import akshare as ak
    out_dir = RAW_DIR / "market" / "etf"
    _ensure_dir(out_dir)

    # US ETFs
    for symbol, prefix in ETF_LIST:
        dst = out_dir / f"{prefix}.csv"
        if dst.exists() and not _is_forced("etf"):
            log.info("[etf] %s 已存在，跳过", prefix)
            continue
        try:
            raw = _retry(ak.stock_us_daily, symbol=symbol, adjust="", retries=1, timeout_sec=30, label=symbol)
            df = raw.rename(columns={"date": "date", "close": f"{prefix}_close", "volume": f"{prefix}_volume"})
            df["date"] = pd.to_datetime(df["date"])
            df = df[["date", f"{prefix}_close", f"{prefix}_volume"]].dropna()
            df = df[df["date"] >= START_DATE].sort_values("date").drop_duplicates("date")
            _save_csv(df, dst)
            time.sleep(0.5)
        except Exception as e:
            log.error("[etf] %s 失败: %s", symbol, e)

    # A-share ETFs
    for code, name, prefix in A_SHARE_ETFS:
        dst = out_dir / f"{prefix}.csv"
        if dst.exists() and not _is_forced("etf"):
            log.info("[etf] %s 已存在，跳过", name)
            continue
        try:
            start_str = START_DATE.replace("-", "")
            end_str = END_DATE.replace("-", "")
            raw = _retry(ak.fund_etf_hist_em, symbol=code, period="daily",
                         start_date=start_str, end_date=end_str, adjust="qfq",
                         retries=1, timeout_sec=30, label=code)
            col_map = {"日期": "date", "开盘": "open", "收盘": "close",
                       "最高": "high", "最低": "low", "成交量": "volume", "成交额": "amount"}
            df = raw.rename(columns=col_map)
            df["date"] = pd.to_datetime(df["date"])
            keep = [c for c in ["date", "open", "close", "high", "low", "volume", "amount"] if c in df.columns]
            df = df[keep].sort_values("date").drop_duplicates("date")
            _save_csv(df, dst)
            time.sleep(1)
        except Exception as e:
            log.error("[etf] %s(%s) 失败: %s", name, code, e)
    log.info("[etf] 完成")


# ══════════════════════════════════════════════════════════════════════════════
# 7. Shiller估值 (market/macro/sp500_valuation.csv)
# ══════════════════════════════════════════════════════════════════════════════

def backfill_shiller() -> None:
    from core.data_fetcher import fetch_shiller_valuation
    out_dir = RAW_DIR / "market" / "macro"
    _ensure_dir(out_dir)
    dst = out_dir / "sp500_valuation.csv"
    if dst.exists() and not _is_forced("shiller"):
        log.info("[shiller] 已存在，跳过")
        return
    try:
        df = _retry(fetch_shiller_valuation, retries=1, timeout_sec=60, label="Shiller")
        df = df[df["date"] >= START_DATE].sort_values("date")
        _save_csv(df, dst)
    except Exception as e:
        log.error("[shiller] 失败: %s", e)
    log.info("[shiller] 完成")


# ══════════════════════════════════════════════════════════════════════════════
# 8. 社保基金 (social_security/)
# ══════════════════════════════════════════════════════════════════════════════

def backfill_ssf() -> None:
    from core.data_fetcher import fetch_ssf_quarterly_series, fetch_ssf_stock_list
    out_dir = RAW_DIR / "social_security"
    _ensure_dir(out_dir)

    dst1 = out_dir / "ssf_quarterly.csv"
    if not dst1.exists() or _is_forced("ssf"):
        try:
            df = _retry(fetch_ssf_quarterly_series, retries=1, timeout_sec=60, label="SSF季度")
            if df is not None and not df.empty:
                _save_csv(df, dst1)
        except Exception as e:
            log.error("[ssf] 季度汇总失败: %s", e)

    dst2 = out_dir / "ssf_stock_list.csv"
    if not dst2.exists() or _is_forced("ssf"):
        try:
            import requests as _req
            _url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
            _all = []
            for _pg in range(1, 50):
                _p = {
                    "sortColumns": "HOLD_MARKET_CAP", "sortTypes": "-1",
                    "pageSize": "500", "pageNumber": str(_pg),
                    "reportName": "RPT_MUTUAL_HOLDSTOCKNORTH_STA",
                    "columns": "ALL", "source": "WEB", "client": "WEB",
                    "filter": '(MUTUAL_TYPE="003")',
                }
                _r = _retry(_req.get, url=_url, params=_p, retries=1, timeout_sec=15, label=f"SSF个股p{_pg}")
                _data = _r.json()
                if not _data.get("success") or not _data.get("result") or not _data["result"].get("data"):
                    break
                _rows = _data["result"]["data"]
                _all.extend(_rows)
                if len(_rows) < 500:
                    break
            if _all:
                df = pd.DataFrame(_all)
                keep = ["SECURITY_CODE", "SECURITY_NAME", "TRADE_DATE",
                        "HOLD_SHARES", "HOLD_MARKET_CAP", "CHANGE_RATE", "HOLD_SHARES_RATIO"]
                df = df[[c for c in keep if c in df.columns]]
                df["SECURITY_CODE"] = df["SECURITY_CODE"].astype(str).str.zfill(6)
                df["TRADE_DATE"] = pd.to_datetime(df["TRADE_DATE"]).dt.strftime("%Y-%m-%d")
                _save_csv(df, dst2)
        except Exception as e:
            log.error("[ssf] 个股持仓失败: %s", e)

    log.info("[ssf] 完成")


# ══════════════════════════════════════════════════════════════════════════════
# 9. 中国宏观 (market/macro/china_macro.csv)
# ══════════════════════════════════════════════════════════════════════════════

def backfill_china_macro() -> None:
    import akshare as ak
    out_dir = RAW_DIR / "market" / "macro"
    _ensure_dir(out_dir)
    dst = out_dir / "china_macro.csv"
    if dst.exists() and not _is_forced("china_macro"):
        log.info("[china_macro] 已存在，跳过")
        return

    parts = {}

    try:
        df = _retry(ak.macro_china_czsr, retries=1, timeout_sec=30, label="财政收入")
        col0 = df.iloc[:, 0].astype(str)
        dates = col0.str.extract(r"(\d{4})\D+(\d{2})")
        val_col = df.columns[2] if len(df.columns) > 2 else df.columns[-1]
        tmp = pd.DataFrame({"date": pd.to_datetime(dates[0] + "-" + dates[1] + "-01"),
                            "fiscal_revenue_yoy": pd.to_numeric(df[val_col], errors="coerce")})
        tmp = tmp.dropna().sort_values("date").drop_duplicates("date")
        parts["fiscal"] = tmp
    except Exception as e:
        log.warning("[china_macro] 财政收入失败: %s", e)

    try:
        df = _retry(ak.macro_china_lpr, retries=1, timeout_sec=30, label="LPR")
        col0 = df.iloc[:, 0].astype(str)
        lpr_col = "LPR1Y" if "LPR1Y" in df.columns else df.columns[1]
        tmp = pd.DataFrame({"date": pd.to_datetime(col0, errors="coerce"),
                            "lpr_1y": pd.to_numeric(df[lpr_col], errors="coerce")})
        tmp = tmp.dropna().sort_values("date").drop_duplicates("date")
        parts["lpr"] = tmp
    except Exception as e:
        log.warning("[china_macro] LPR失败: %s", e)

    try:
        df = _retry(ak.macro_china_new_financial_credit, retries=1, timeout_sec=30, label="信贷")
        col0 = df.iloc[:, 0].astype(str)
        dates = col0.str.extract(r"(\d{4})\D+(\d{2})")
        val_col = df.columns[2] if len(df.columns) > 2 else df.columns[-1]
        tmp = pd.DataFrame({"date": pd.to_datetime(dates[0] + "-" + dates[1] + "-01"),
                            "new_credit_yoy": pd.to_numeric(df[val_col], errors="coerce")})
        tmp = tmp.dropna().sort_values("date").drop_duplicates("date")
        parts["credit"] = tmp
    except Exception as e:
        log.warning("[china_macro] 信贷失败: %s", e)

    try:
        df = _retry(ak.macro_china_money_supply, retries=1, timeout_sec=30, label="M2")
        col0 = df.iloc[:, 0].astype(str)
        dates = col0.str.extract(r"(\d{4})\D+(\d{2})")
        m2_col = df.columns[1] if len(df.columns) > 1 else df.columns[-1]
        tmp = pd.DataFrame({"date": pd.to_datetime(dates[0] + "-" + dates[1] + "-01"),
                            "m2_yoy": pd.to_numeric(df[m2_col], errors="coerce")})
        tmp = tmp.dropna().sort_values("date").drop_duplicates("date")
        parts["m2"] = tmp
    except Exception as e:
        log.warning("[china_macro] M2失败: %s", e)

    if not parts:
        log.error("[china_macro] 全部失败")
        return

    merged = None
    for name, df in parts.items():
        df = df[df["date"] >= START_DATE]
        if merged is None:
            merged = df
        else:
            merged = pd.merge_asof(merged.sort_values("date"), df.sort_values("date"),
                                   on="date", direction="backward")
    if merged is not None and not merged.empty:
        _save_csv(merged, dst)
    log.info("[china_macro] 完成 (%d个源)", len(parts))


# ══════════════════════════════════════════════════════════════════════════════
# 10. A股个股行情 (market/stock/{code}.csv)
# ══════════════════════════════════════════════════════════════════════════════

def backfill_stock_kline() -> None:
    import akshare as ak
    out_dir = RAW_DIR / "market" / "stock"
    _ensure_dir(out_dir)

    report_dir = DATA_DIR / "reports" / "raw_json"
    codes = set()
    if report_dir.exists():
        for f in report_dir.glob("*.json"):
            try:
                data = json.loads(f.read_text("utf-8"))
                for it in data.get("items", []):
                    c = str(it.get("stock_code", ""))
                    if len(c) == 6 and c[0] in "036":
                        codes.add(c)
            except Exception as e:
                log.debug("JSON解析失败 %s: %s", f, e)

    if not codes:
        log.warning("[stock] 无研报覆盖股票，跳过")
        return

    start_str = START_DATE.replace("-", "")
    end_str = END_DATE.replace("-", "")
    new_count = 0

    def _code_to_symbol(code: str) -> str:
        """600519 -> sh600519, 000001 -> sz000001"""
        if code.startswith("6"):
            return f"sh{code}"
        return f"sz{code}"

    for i, code in enumerate(sorted(codes)):
        dst = out_dir / f"{code}.csv"
        if dst.exists() and not _is_forced("stock"):
            continue
        try:
            symbol = _code_to_symbol(code)
            df = _retry(ak.stock_zh_a_daily, symbol=symbol,
                       start_date=start_str, end_date=end_str,
                       adjust="qfq", retries=1, timeout_sec=30, label=code)
            if df is None or df.empty:
                continue
            out = pd.DataFrame({
                "date": pd.to_datetime(df["date"]),
                "open": pd.to_numeric(df["open"], errors="coerce"),
                "close": pd.to_numeric(df["close"], errors="coerce"),
                "high": pd.to_numeric(df["high"], errors="coerce"),
                "low": pd.to_numeric(df["low"], errors="coerce"),
                "volume": pd.to_numeric(df["volume"], errors="coerce"),
                "amount": pd.to_numeric(df["amount"], errors="coerce"),
                "turnover": pd.to_numeric(df["turnover"], errors="coerce"),
            }).dropna(subset=["date", "close"]).sort_values("date")
            # 计算涨跌幅
            out["pct_change"] = out["close"].pct_change() * 100
            if len(out) >= 60:
                _save_csv(out, dst)
                new_count += 1
            time.sleep(0.5)
        except Exception as e:
            log.debug("  %s 跳过: %s", code, e)
        if (i + 1) % 50 == 0:
            log.info("  stock 进度: %d/%d, 新增%d", i+1, len(codes), new_count)
    log.info("[stock] 完成, 新增 %d 只", new_count)


# ══════════════════════════════════════════════════════════════════════════════
# 11. 央视新闻历史回填 (signal/cctv/{date}.json)
# ══════════════════════════════════════════════════════════════════════════════

def backfill_cctv() -> None:
    """逐日拉取央视新闻，5年约1250个交易日。"""
    sys.path.insert(0, str(_ROOT / "tools"))
    from news_fetch import fetch_daily_cctv

    out_dir = RAW_DIR / "signal" / "cctv"
    _ensure_dir(out_dir)
    trading_days = _get_trading_days()

    done = 0
    skipped = 0
    for i, d in enumerate(trading_days):
        dst = out_dir / f"{d.isoformat()}.json"
        if dst.exists() and not _is_forced("cctv"):
            skipped += 1
            continue
        try:
            items = fetch_daily_cctv(target_date=d)
            _save_json(items, dst)
            if items:
                done += 1
            time.sleep(0.5)
        except Exception as e:
            log.debug("  cctv %s 跳过: %s", d, e)
        if (i + 1) % 100 == 0:
            log.info("  cctv 进度: %d/%d, 有数据%d天, 跳过%d天", i+1, len(trading_days), done, skipped)
    log.info("[cctv] 完成, 有数据%d天, 跳过%d天", done, skipped)


# ══════════════════════════════════════════════════════════════════════════════
# 12. 业绩报表历史回填 (signal/yjbb/{date}.json)
# ══════════════════════════════════════════════════════════════════════════════

def backfill_yjbb() -> None:
    """按季度拉取业绩报表，按公告日期分文件保存。"""
    import akshare as ak
    out_dir = RAW_DIR / "signal" / "yjbb"
    _ensure_dir(out_dir)

    start = date.fromisoformat(START_DATE)
    end = date.fromisoformat(END_DATE)

    # 生成季度列表
    quarters = []
    y = start.year
    while y <= end.year:
        for q in ["0331", "0630", "0930", "1231"]:
            qdate = f"{y}{q}"
            if qdate >= start.strftime("%Y%m%d")[:6] and qdate <= (end + timedelta(days=90)).strftime("%Y%m%d")[:6]:
                quarters.append(qdate)
        y += 1

    total_items = 0
    for qi, qdate in enumerate(quarters):
        try:
            df = _retry(ak.stock_yjbb_em, date=qdate, retries=1, timeout_sec=30, label=f"YJBB:{qdate}")
            if df is None or df.empty:
                continue

            pub_col = "最新公告日期"
            df[pub_col] = pd.to_datetime(df[pub_col], errors="coerce")

            for pub_date, group in df.groupby(df[pub_col].dt.date):
                d = pub_date if isinstance(pub_date, date) else pub_date
                if d < start or d > end:
                    continue
                dst = out_dir / f"{d.isoformat()}.json"
                if dst.exists() and not _is_forced("yjbb"):
                    continue

                items = []
                for _, row in group.iterrows():
                    code = str(row.get("股票代码", ""))
                    name = str(row.get("股票简称", ""))
                    eps = float(row.get("每股收益", 0)) if pd.notna(row.get("每股收益")) else 0
                    rev_yoy = float(row.get("营业总收入-同比增长", 0)) if pd.notna(row.get("营业总收入-同比增长")) else 0
                    profit_yoy = float(row.get("净利润-同比增长", 0)) if pd.notna(row.get("净利润-同比增长")) else 0
                    roe = float(row.get("净资产收益率", 0)) if pd.notna(row.get("净资产收益率")) else 0
                    items.append({
                        "source": "业绩报表", "stock_code": code, "stock_name": name,
                        "eps": eps, "revenue_yoy": rev_yoy, "profit_yoy": profit_yoy,
                        "roe": roe, "date": d.isoformat(),
                    })
                if items:
                    _save_json(items, dst)
                    total_items += len(items)

            time.sleep(1)
        except Exception as e:
            log.warning("[yjbb] %s 失败: %s", qdate, e)
        log.info("  yjbb 季度 %d/%d 完成", qi+1, len(quarters))
    log.info("[yjbb] 完成, 共%d条", total_items)


# ══════════════════════════════════════════════════════════════════════════════
# 13. 业绩预告历史回填 (signal/yjyg/{date}.json)
# ══════════════════════════════════════════════════════════════════════════════

def backfill_yjyg() -> None:
    import akshare as ak
    out_dir = RAW_DIR / "signal" / "yjyg"
    _ensure_dir(out_dir)

    start = date.fromisoformat(START_DATE)
    end = date.fromisoformat(END_DATE)

    quarters = []
    y = start.year
    while y <= end.year:
        for q in ["0331", "0630", "0930", "1231"]:
            qdate = f"{y}{q}"
            if qdate >= start.strftime("%Y%m%d")[:6] and qdate <= (end + timedelta(days=90)).strftime("%Y%m%d")[:6]:
                quarters.append(qdate)
        y += 1

    total_items = 0
    for qi, qdate in enumerate(quarters):
        try:
            df = _retry(ak.stock_yjyg_em, date=qdate, retries=1, timeout_sec=30, label=f"YJYG:{qdate}")
            if df is None or df.empty:
                continue

            pub_col = "公告日期"
            df[pub_col] = pd.to_datetime(df[pub_col], errors="coerce")

            for pub_date, group in df.groupby(df[pub_col].dt.date):
                d = pub_date if isinstance(pub_date, date) else pub_date
                if d < start or d > end:
                    continue
                dst = out_dir / f"{d.isoformat()}.json"
                if dst.exists() and not _is_forced("yjyg"):
                    continue

                items = []
                for _, row in group.iterrows():
                    code = str(row.get("股票代码", ""))
                    name = str(row.get("股票简称", ""))
                    change_pct = float(row.get("业绩变动幅度", 0)) if pd.notna(row.get("业绩变动幅度")) else 0
                    pred_type = str(row.get("预告类型", ""))
                    reason = str(row.get("业绩变动原因", ""))[:100]
                    items.append({
                        "source": "业绩预告", "stock_code": code, "stock_name": name,
                        "change_pct": change_pct, "pred_type": pred_type, "reason": reason,
                        "date": d.isoformat(),
                    })
                if items:
                    _save_json(items, dst)
                    total_items += len(items)

            time.sleep(1)
        except Exception as e:
            log.warning("[yjyg] %s 失败: %s", qdate, e)
        log.info("  yjyg 季度 %d/%d 完成", qi+1, len(quarters))
    log.info("[yjyg] 完成, 共%d条", total_items)


# ══════════════════════════════════════════════════════════════════════════════
# 14. 公司公告历史回填 (signal/notices/{date}.json)
# ══════════════════════════════════════════════════════════════════════════════

def backfill_notices() -> None:
    """逐日拉取公司公告(筛选财务相关)。"""
    sys.path.insert(0, str(_ROOT / "tools"))
    from news_fetch import fetch_daily_notices

    out_dir = RAW_DIR / "signal" / "notices"
    _ensure_dir(out_dir)
    trading_days = _get_trading_days()

    done = 0
    skipped = 0
    for i, d in enumerate(trading_days):
        dst = out_dir / f"{d.isoformat()}.json"
        if dst.exists() and not _is_forced("notices"):
            skipped += 1
            continue
        try:
            items = fetch_daily_notices(target_date=d)
            _save_json(items, dst)
            if items:
                done += 1
            time.sleep(0.8)
        except Exception as e:
            log.debug("  notices %s 跳过: %s", d, e)
        if (i + 1) % 100 == 0:
            log.info("  notices 进度: %d/%d, 有数据%d天, 跳过%d天", i+1, len(trading_days), done, skipped)
    log.info("[notices] 完成, 有数据%d天, 跳过%d天", done, skipped)


# ══════════════════════════════════════════════════════════════════════════════
# 15. 全市场研报历史回填 (signal/reports_daily/{date}.json)
# ══════════════════════════════════════════════════════════════════════════════

def backfill_reports_by_date() -> None:
    """按月拉取全市场研报，按发布日期分文件保存。"""
    from scripts.report_fetch import fetch_reports_by_date

    out_dir = RAW_DIR / "signal" / "reports_daily"
    _ensure_dir(out_dir)

    start = date.fromisoformat(START_DATE)
    end = date.fromisoformat(END_DATE)

    # 按月分批
    current = start.replace(day=1)
    total_items = 0
    while current <= end:
        month_end = (current.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        if month_end > end:
            month_end = end

        begin_str = current.strftime("%Y-%m-%d")
        end_str = month_end.strftime("%Y-%m-%d")
        log.info("  研报 %s ~ %s", begin_str, end_str)

        try:
            items = fetch_reports_by_date(begin_str, end_str)
            # 按发布日期分组保存
            by_date: dict[str, list] = {}
            for item in items:
                d = item.date if hasattr(item, "date") else str(item.get("date", ""))[:10]
                if not d:
                    continue
                by_date.setdefault(d, []).append({
                    "stock_code": item.stock_code if hasattr(item, "stock_code") else item.get("stock_code", ""),
                    "title": item.title if hasattr(item, "title") else item.get("title", ""),
                    "rating": item.rating if hasattr(item, "rating") else item.get("rating", ""),
                    "broker": item.broker if hasattr(item, "broker") else item.get("broker", ""),
                    "date": d,
                    "eps": item.eps if hasattr(item, "eps") else item.get("eps", 0),
                    "pe": item.pe if hasattr(item, "pe") else item.get("pe", 0),
                    "industry": item.industry if hasattr(item, "industry") else item.get("industry", ""),
                })

            for d, day_items in by_date.items():
                dst = out_dir / f"{d}.json"
                if dst.exists() and not _is_forced("reports_by_date"):
                    continue
                _save_json(day_items, dst)
                total_items += len(day_items)

            log.info("    %s: %d条研报, %d天", begin_str, len(items), len(by_date))
            time.sleep(2)
        except Exception as e:
            log.warning("  研报 %s 失败: %s", begin_str, e)

        current = (month_end + timedelta(days=1)).replace(day=1)
    log.info("[reports_by_date] 完成, 共%d条", total_items)


# ══════════════════════════════════════════════════════════════════════════════
# 17. 基金经理/评级 (fund/manager/, fund/rating/)
# ══════════════════════════════════════════════════════════════════════════════

def backfill_fund_meta() -> None:
    import akshare as ak
    out_dir = RAW_DIR / "fund"
    _ensure_dir(out_dir)

    mgr_dir = out_dir / "manager"
    _ensure_dir(mgr_dir)
    dst_mgr = mgr_dir / "all_managers.csv"
    if not dst_mgr.exists() or _is_forced("fund_meta"):
        try:
            df = _retry(ak.fund_manager_em, retries=1, timeout_sec=30, label="基金经理")
            df.columns = ["rank", "manager", "company", "fund_code", "fund_name",
                         "tenure_days", "aum", "best_return"]
            df["fund_code"] = df["fund_code"].astype(str).str.zfill(6)
            _save_csv(df, dst_mgr)
        except Exception as e:
            log.error("[fund_meta] 经理数据失败: %s", e)

    rating_dir = out_dir / "rating"
    _ensure_dir(rating_dir)
    dst_rating = rating_dir / "all_ratings.csv"
    if not dst_rating.exists() or _is_forced("fund_meta"):
        try:
            df = _retry(ak.fund_rating_all, retries=1, timeout_sec=30, label="基金评级")
            _save_csv(df, dst_rating)
        except Exception as e:
            log.error("[fund_meta] 评级数据失败: %s", e)

    log.info("[fund_meta] 完成")


# ══════════════════════════════════════════════════════════════════════════════
# 调度
# ══════════════════════════════════════════════════════════════════════════════

ALL_TASKS = {
    "index": backfill_index_kline,
    "vix": backfill_vix,
    "fred": backfill_fred,
    "usdcny": backfill_usdcny,
    "etf": backfill_etf,
    "shiller": backfill_shiller,
    "china_macro": backfill_china_macro,
    "ssf": backfill_ssf,
    "fund_nav": backfill_fund_nav,
    "stock": backfill_stock_kline,
    "fund_meta": backfill_fund_meta,
    "cctv": backfill_cctv,
    "yjbb": backfill_yjbb,
    "yjyg": backfill_yjyg,
    "notices": backfill_notices,
    "reports_by_date": backfill_reports_by_date,
}

def main() -> None:
    parser = argparse.ArgumentParser(description="近五年全接口历史数据回填")
    parser.add_argument("--only", type=str, default="", help="只回填指定接口(逗号分隔)")
    parser.add_argument("--list", action="store_true", help="列出所有接口")
    parser.add_argument("--force", type=str, default="", help="强制重新拉取(逗号分隔)")
    args = parser.parse_args()

    if args.list:
        print("可用接口:")
        for name in ALL_TASKS:
            print(f"  {name}")
        return

    global FORCE_SET
    if args.force:
        FORCE_SET = set(t.strip() for t in args.force.split(","))
        log.info("强制模式: %s", FORCE_SET)

    if args.only:
        tasks = [t.strip() for t in args.only.split(",")]
    else:
        tasks = list(ALL_TASKS.keys())

    log.info("=" * 60)
    log.info("近五年数据回填: %s ~ %s", START_DATE, END_DATE)
    log.info("任务: %s", ", ".join(tasks))
    log.info("=" * 60)

    t0 = time.time()
    ok = 0
    fail = 0

    for name in tasks:
        if name not in ALL_TASKS:
            log.error("未知接口: %s", name)
            continue
        log.info("\n[%s] 开始...", name)
        try:
            ALL_TASKS[name]()
            ok += 1
        except Exception as e:
            log.error("[%s] 失败: %s", name, e)
            fail += 1

    elapsed = time.time() - t0
    log.info("\n" + "=" * 60)
    log.info("完成: %d成功 / %d失败, 耗时%.0fs", ok, fail, elapsed)


if __name__ == "__main__":
    main()
