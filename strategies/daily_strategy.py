#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
基金/指数动态定投回测系统

默认优先使用工作区内的 AkShare：D:/CLAUDE工作区/金融/_libs/akshare
功能：
- 获取开放式基金历史净值
- 计算历史分位、滚动窗口回撤、动量、波动率、标普500、VIX 等指标
- 纳入美元指数、纳指相对强弱、信用利差、TIPS 实际利率、基金申购状态/溢价
- 基于市场状态动态分配因子权重，生成 0-100 综合评分
- 回测固定金额、QDII 保守动态 10-20 策略
- 输出汇总结果和每日建议金额

示例：
python fund_dca_backtest.py --fund 017641 --fixed 10
python fund_dca_backtest.py --fund 017641 --start 2020-01-01 --end 2026-06-15
python fund_dca_backtest.py --demo
"""

from __future__ import annotations

import argparse
import math
import shutil
import ssl
import sys
import urllib.request
from dataclasses import replace
from itertools import product
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import (
    ROOT, LOCAL_LIBS, DATA_DIR, RESULTS_DIR,
    LOCAL_VALUATION_CSV, LOCAL_BREADTH_CSV,
    DEFAULT_DAILY_PURCHASE_LIMIT_OVERRIDES,
    DEFAULT_DRAWDOWN_WINDOW, DEFAULT_PAUSE_THRESHOLD, DEFAULT_PAUSE_CONFIRM_DAYS,
    DEFAULT_RESUME_THRESHOLD, DEFAULT_NORMAL_THRESHOLD,
    DEFAULT_ANTI_SMILE_GUARD, DEFAULT_ANTI_SMILE_MIN_DRAWDOWN,
    DEFAULT_ANTI_SMILE_TREND_THRESHOLD, DEFAULT_ANTI_SMILE_RESUME_TREND,
    DEFAULT_ANTI_SMILE_ACTION,
    CONSERVATIVE_OPT_ROLLING_WINDOWS, CONSERVATIVE_OPT_DRAWDOWN_WINDOWS,
    CONSERVATIVE_OPT_SIGNAL_LAGS, CONSERVATIVE_OPT_PAUSE_THRESHOLDS,
    CONSERVATIVE_OPT_PAUSE_CONFIRM_DAYS, OPTIMIZATION_OBJECTIVE_MODES,
    OPT_ROLLING_WINDOW_RANGE, OPT_DRAWDOWN_WINDOW_RANGE, OPT_PAUSE_THRESHOLD_RANGE,
    DEFAULT_US_MARKET_DATA_LAG_DAYS, DEFAULT_FX_DATA_LAG_DAYS,
    DEFAULT_LOCAL_DATA_LAG_DAYS, DEFAULT_MACRO_DATA_LAG_DAYS,
    DEFAULT_SHILLER_DATA_LAG_DAYS, DEFAULT_FUND_NAV_SIGNAL_LAG_DAYS,
    VALUATION_ABSOLUTE_WEIGHT, VALUATION_RELATIVE_WINDOW,
    PANIC_ENTER_DRAWDOWN, PANIC_EXIT_DRAWDOWN,
    PANIC_ENTER_VIX, PANIC_EXIT_VIX,
    PANIC_ENTER_CREDIT_SPREAD, PANIC_EXIT_CREDIT_SPREAD,
    STRONG_BULL_ENTER_DRAWDOWN, STRONG_BULL_EXIT_DRAWDOWN,
    STRONG_BULL_ENTER_MA200_DEVIATION, STRONG_BULL_EXIT_MA200_DEVIATION,
    STRONG_BULL_ENTER_VIX, STRONG_BULL_EXIT_VIX,
    SCORE_COMPONENTS, NORMAL_SCORE_WEIGHTS, STRONG_BULL_SCORE_WEIGHTS, PANIC_SCORE_WEIGHTS,
    VIX_HISTORY_URL, VIX_CACHE_FILE, SHILLER_VALUATION_URL, SHILLER_CACHE_FILE,
    BacktestConfig, StrategySpec,
)
from core.utils import (
    scale_clip, clean_score, weighted_score, rolling_percentile_low_is_good,
    rolling_zscore, first_available_series,
    relative_strength_index, average_true_range, on_balance_volume,
    money_flow_index, chaikin_money_flow, rolling_drawdown,
)

DEFAULT_MARKET_CSV: str | None = None
DEFAULT_VALUATION_CSV: str | None = None
DEFAULT_BREADTH_CSV: str | None = None
DEFAULT_FUND_PURCHASE_CSV: str | None = None
DEFAULT_QDII_PREMIUM_CSV: str | None = None

if LOCAL_LIBS.exists():
    sys.path.insert(0, str(LOCAL_LIBS))


def fetch_fund_nav_from_akshare(fund_code: str) -> pd.DataFrame:
    """从 AkShare/东方财富获取开放式基金单位净值走势。"""
    try:
        import akshare as ak
    except Exception as exc:  # pragma: no cover - depends on local env
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    raw = ak.fund_open_fund_info_em(
        symbol=fund_code,
        indicator="单位净值走势",
        period="成立来",
    )
    if raw is None or raw.empty:
        raise RuntimeError(f"未获取到基金 {fund_code} 的单位净值走势")

    df = raw.rename(columns={"净值日期": "date", "单位净值": "nav", "日增长率": "daily_return_pct"}).copy()
    df["date"] = pd.to_datetime(df["date"])
    df["nav"] = pd.to_numeric(df["nav"], errors="coerce")
    df = df[["date", "nav"]].dropna().drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"基金 {fund_code} 的净值数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_fund_purchase_status(fund_code: str) -> dict[str, object]:
    """获取开放式基金当前申购/限购状态。该接口是当前快照，不回填历史。"""
    try:
        import akshare as ak
    except Exception as exc:  # pragma: no cover - depends on local env
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    raw = ak.fund_purchase_em()
    if raw is None or raw.empty:
        raise RuntimeError("未获取到基金申购状态")
    fund_code_str = str(fund_code).zfill(6)
    matched = raw[raw["基金代码"].astype(str).str.zfill(6).eq(fund_code_str)]
    if matched.empty:
        raise RuntimeError(f"基金申购状态中未找到 {fund_code}")
    row = matched.iloc[0]
    limit_amount = pd.to_numeric(pd.Series([row.get("日累计限定金额")]), errors="coerce").iloc[0]
    min_purchase = pd.to_numeric(pd.Series([row.get("购买起点")]), errors="coerce").iloc[0]
    fee_rate = pd.to_numeric(pd.Series([row.get("手续费")]), errors="coerce").iloc[0]
    nav_date_text = str(row.get("最新净值/万份收益-报告时间", "")).strip()
    return {
        "fund_name": row.get("基金简称", ""),
        "fund_type": row.get("基金类型", ""),
        "purchase_status": row.get("申购状态", ""),
        "redeem_status": row.get("赎回状态", ""),
        "next_open_date": row.get("下一开放日", pd.NaT),
        "min_purchase_amount": float(min_purchase) if pd.notna(min_purchase) else np.nan,
        "daily_purchase_limit": float(limit_amount) if pd.notna(limit_amount) else np.nan,
        "daily_purchase_limit_interface": float(limit_amount) if pd.notna(limit_amount) else np.nan,
        "purchase_limit_source": "akshare",
        "purchase_fee_pct": float(fee_rate) if pd.notna(fee_rate) else np.nan,
        "purchase_nav_report_date": nav_date_text,
    }


def fetch_fund_purchase_status_from_csv(path: str | Path | None, fund_code: str) -> dict[str, object] | None:
    if path is None:
        return None
    csv_path = Path(path)
    if not csv_path.exists():
        return None
    raw = pd.read_csv(csv_path)
    if raw is None or raw.empty:
        return None
    col_map = {
        "基金代码": "fund_code",
        "code": "fund_code",
        "fund": "fund_code",
        "基金简称": "fund_name",
        "fund_name": "fund_name",
        "申购状态": "purchase_status",
        "purchase_status": "purchase_status",
        "赎回状态": "redeem_status",
        "redeem_status": "redeem_status",
        "购买起点": "min_purchase_amount",
        "min_purchase_amount": "min_purchase_amount",
        "日累计限定金额": "daily_purchase_limit",
        "daily_purchase_limit": "daily_purchase_limit",
        "手续费": "purchase_fee_pct",
        "purchase_fee_pct": "purchase_fee_pct",
        "净值日期": "purchase_nav_report_date",
        "申购状态净值日期": "purchase_nav_report_date",
        "purchase_nav_report_date": "purchase_nav_report_date",
    }
    df = raw.rename(columns={col: col_map.get(col, col) for col in raw.columns}).copy()
    if "fund_code" in df.columns:
        fund_code_str = str(fund_code).zfill(6)
        df = df[df["fund_code"].astype(str).str.zfill(6).eq(fund_code_str)]
    if df.empty:
        return None
    row = df.iloc[-1]
    limit_amount = pd.to_numeric(pd.Series([row.get("daily_purchase_limit")]), errors="coerce").iloc[0]
    min_purchase = pd.to_numeric(pd.Series([row.get("min_purchase_amount")]), errors="coerce").iloc[0]
    fee_rate = pd.to_numeric(pd.Series([str(row.get("purchase_fee_pct", "")).replace("%", "")]), errors="coerce").iloc[0]
    return {
        "fund_name": row.get("fund_name", ""),
        "fund_type": row.get("fund_type", ""),
        "purchase_status": row.get("purchase_status", ""),
        "redeem_status": row.get("redeem_status", ""),
        "next_open_date": row.get("next_open_date", pd.NaT),
        "min_purchase_amount": float(min_purchase) if pd.notna(min_purchase) else np.nan,
        "daily_purchase_limit": float(limit_amount) if pd.notna(limit_amount) else np.nan,
        "daily_purchase_limit_interface": float(limit_amount) if pd.notna(limit_amount) else np.nan,
        "purchase_limit_source": "csv",
        "purchase_fee_pct": float(fee_rate) if pd.notna(fee_rate) else np.nan,
        "purchase_nav_report_date": str(row.get("purchase_nav_report_date", "")).strip(),
        "source": str(csv_path),
    }


def fetch_us_index_from_akshare(symbol: str = ".INX") -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:  # pragma: no cover - depends on local env
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    raw = ak.index_us_stock_sina(symbol=symbol)
    if raw is None or raw.empty:
        raise RuntimeError(f"未获取到美股指数 {symbol} 数据")

    rename_map = {
        "date": "date",
        "open": "sp500_open",
        "high": "sp500_high_price",
        "low": "sp500_low_price",
        "close": "sp500_close",
        "volume": "sp500_volume",
        "amount": "sp500_amount",
    }
    df = raw.rename(columns={k: v for k, v in rename_map.items() if k in raw.columns}).copy()
    df["date"] = pd.to_datetime(df["date"])
    keep_cols = [col for col in rename_map.values() if col in df.columns]
    for col in keep_cols:
        if col != "date":
            df[col] = pd.to_numeric(df[col], errors="coerce")
    if "sp500_close" not in df.columns:
        raise RuntimeError(f"美股指数 {symbol} 数据缺少 close 字段")
    df = df[keep_cols].dropna(subset=["date", "sp500_close"]).drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"美股指数 {symbol} 数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_vix_from_cboe() -> pd.DataFrame:
    DATA_DIR.mkdir(exist_ok=True)
    errors = []
    raw = None
    for _ in range(3):
        try:
            raw = pd.read_csv(VIX_HISTORY_URL)
            raw.to_csv(VIX_CACHE_FILE, index=False)
            break
        except Exception as exc:
            errors.append(str(exc))
    if raw is None:
        if VIX_CACHE_FILE.exists():
            print(f"VIX 在线获取失败，使用本地缓存：{VIX_CACHE_FILE}")
            raw = pd.read_csv(VIX_CACHE_FILE)
        else:
            raise RuntimeError("; ".join(errors))
    df = raw.rename(columns={"DATE": "date", "CLOSE": "vix_close"}).copy()
    df["date"] = pd.to_datetime(df["date"])
    df["vix_close"] = pd.to_numeric(df["vix_close"], errors="coerce")
    df = df[["date", "vix_close"]].dropna().drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError("VIX 数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_fred_series(series_id: str, value_col: str) -> pd.DataFrame:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    raw = pd.read_csv(url)
    df = raw.rename(columns={"observation_date": "date", series_id: value_col}).copy()
    df["date"] = pd.to_datetime(df["date"])
    df[value_col] = pd.to_numeric(df[value_col], errors="coerce")
    df = df[["date", value_col]].dropna().drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"FRED {series_id} 数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_us10y_from_akshare() -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:  # pragma: no cover - depends on local env
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    raw = ak.bond_zh_us_rate(start_date="19901219")
    if raw is None or raw.empty:
        raise RuntimeError("未获取到中美国债收益率数据")
    df = raw.rename(columns={"日期": "date", "美国国债收益率10年": "us10y_yield"}).copy()
    df["date"] = pd.to_datetime(df["date"])
    df["us10y_yield"] = pd.to_numeric(df["us10y_yield"], errors="coerce")
    df = df[["date", "us10y_yield"]].dropna().drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError("美国10年期国债收益率数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_usdcny_from_akshare() -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:  # pragma: no cover - depends on local env
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    errors = []
    for symbol in ("USDCNYC", "USDCNH"):
        try:
            raw = ak.forex_hist_em(symbol=symbol)
            if raw is None or raw.empty:
                raise RuntimeError(f"{symbol} 数据为空")
            df = raw.rename(columns={"日期": "date", "最新价": "usdcny"}).copy()
            df["date"] = pd.to_datetime(df["date"])
            df["usdcny"] = pd.to_numeric(df["usdcny"], errors="coerce")
            df = df[["date", "usdcny"]].dropna().drop_duplicates("date").sort_values("date")
            if df.empty:
                raise RuntimeError(f"{symbol} 数据为空或无法解析")
            return df.reset_index(drop=True)
        except Exception as exc:
            errors.append(f"{symbol}: {exc}")
    raise RuntimeError("; ".join(errors))


def fetch_usdcny_from_boc(start_date: str = "19901219", end_date: str | None = None) -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:  # pragma: no cover - depends on local env
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    if end_date is None:
        end_date = pd.Timestamp.today().strftime("%Y%m%d")
    raw = ak.currency_boc_sina(symbol="美元", start_date=start_date, end_date=end_date)
    if raw is None or raw.empty:
        raise RuntimeError("未获取到中行美元人民币牌价数据")
    df = raw.rename(columns={"日期": "date", "中行钞卖价/汇卖价": "usdcny"}).copy()
    df["date"] = pd.to_datetime(df["date"])
    df["usdcny"] = pd.to_numeric(df["usdcny"], errors="coerce") / 100.0
    df = df[["date", "usdcny"]].dropna().drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError("中行美元人民币牌价数据为空或无法解析")
    return df.reset_index(drop=True)


def apply_availability_lag(df: pd.DataFrame, lag_days: int = 0) -> pd.DataFrame:
    """把观察日转换为策略可用日，避免把尚未发布/收盘的数据用于当天决策。"""
    if df is None or df.empty or lag_days <= 0:
        return df
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"]) + pd.Timedelta(days=int(lag_days))
    return out.drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)


def fetch_us_etf_from_akshare(symbol: str, prefix: str) -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:  # pragma: no cover - depends on local env
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    raw = ak.stock_us_daily(symbol=symbol, adjust="")
    if raw is None or raw.empty:
        raise RuntimeError(f"未获取到 {symbol} 日线数据")
    df = raw.rename(
        columns={
            "date": "date",
            "open": f"{prefix}_open",
            "high": f"{prefix}_high",
            "low": f"{prefix}_low",
            "close": f"{prefix}_close",
            "volume": f"{prefix}_volume",
        }
    ).copy()
    df["date"] = pd.to_datetime(df["date"])
    keep_cols = ["date", f"{prefix}_open", f"{prefix}_high", f"{prefix}_low", f"{prefix}_close", f"{prefix}_volume"]
    for col in keep_cols:
        if col != "date":
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[keep_cols].dropna(subset=["date", f"{prefix}_close"]).drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"{symbol} 日线数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_yfinance_ohlcv(symbol: str, prefix: str, start: str = "1990-01-01") -> pd.DataFrame:
    try:
        import yfinance as yf
    except Exception as exc:  # pragma: no cover - depends on local env
        raise RuntimeError("无法导入 yfinance") from exc

    raw = yf.download(symbol, start=start, progress=False, auto_adjust=False, threads=False)
    if raw is None or raw.empty:
        raise RuntimeError(f"yfinance 未获取到 {symbol} 数据")
    if isinstance(raw.columns, pd.MultiIndex):
        raw.columns = [col[0] if isinstance(col, tuple) else col for col in raw.columns]
    df = raw.reset_index().rename(
        columns={
            "Date": "date",
            "Open": f"{prefix}_open",
            "High": f"{prefix}_high",
            "Low": f"{prefix}_low",
            "Close": f"{prefix}_close",
            "Volume": f"{prefix}_volume",
        }
    )
    keep_cols = ["date", f"{prefix}_open", f"{prefix}_high", f"{prefix}_low", f"{prefix}_close", f"{prefix}_volume"]
    df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None)
    for col in keep_cols:
        if col != "date" and col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[keep_cols].dropna(subset=["date", f"{prefix}_close"]).drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"yfinance {symbol} 数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_global_index_from_akshare(symbol: str, prefix: str) -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:  # pragma: no cover - depends on local env
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    raw = ak.index_global_hist_em(symbol=symbol)
    if raw is None or raw.empty:
        raise RuntimeError(f"未获取到全球指数 {symbol} 数据")
    df = raw.rename(
        columns={
            "日期": "date",
            "今开": f"{prefix}_open",
            "最新价": f"{prefix}_close",
            "最高": f"{prefix}_high",
            "最低": f"{prefix}_low",
        }
    ).copy()
    df["date"] = pd.to_datetime(df["date"])
    keep_cols = ["date", f"{prefix}_open", f"{prefix}_high", f"{prefix}_low", f"{prefix}_close"]
    for col in keep_cols:
        if col != "date" and col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[keep_cols].dropna(subset=["date", f"{prefix}_close"]).drop_duplicates("date").sort_values("date")
    df[f"{prefix}_source"] = f"akshare:{symbol}"
    if df.empty:
        raise RuntimeError(f"全球指数 {symbol} 数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_stooq_etf(symbol: str, prefix: str) -> pd.DataFrame:
    url = f"https://stooq.com/q/d/l/?s={symbol.lower()}&i=d"
    raw = pd.read_csv(url)
    if raw is None or raw.empty:
        raise RuntimeError(f"Stooq {symbol} 数据为空")
    df = raw.rename(
        columns={
            "Date": "date",
            "Open": f"{prefix}_open",
            "High": f"{prefix}_high",
            "Low": f"{prefix}_low",
            "Close": f"{prefix}_close",
            "Volume": f"{prefix}_volume",
        }
    ).copy()
    df["date"] = pd.to_datetime(df["date"])
    keep_cols = ["date", f"{prefix}_open", f"{prefix}_high", f"{prefix}_low", f"{prefix}_close", f"{prefix}_volume"]
    for col in keep_cols:
        if col != "date" and col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[keep_cols].dropna(subset=["date", f"{prefix}_close"]).drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"Stooq {symbol} 数据为空或无法解析")
    return df.reset_index(drop=True)


def fetch_qdii_premium_from_jsl(fund_code: str) -> pd.DataFrame:
    try:
        import akshare as ak
    except Exception as exc:  # pragma: no cover - depends on local env
        raise RuntimeError("无法导入 akshare，请确认 _libs/akshare 或环境安装可用") from exc

    fund_code_str = str(fund_code).zfill(6)
    rows = []
    for func_name in ("qdii_e_index_jsl", "qdii_e_comm_jsl", "qdii_a_index_jsl"):
        func = getattr(ak, func_name, None)
        if func is None:
            continue
        try:
            raw = func()
        except Exception:
            continue
        if raw is None or raw.empty or "代码" not in raw.columns:
            continue
        matched = raw[raw["代码"].astype(str).str.zfill(6).eq(fund_code_str)]
        if not matched.empty:
            rows.append(matched.iloc[0])

    if not rows:
        raise RuntimeError(f"集思录 QDII 列表中未找到 {fund_code}")
    row = rows[0]
    date_col = "估值日期" if "估值日期" in row.index and pd.notna(row.get("估值日期")) else "净值日期"
    premium_col = "T-1溢价率" if "T-1溢价率" in row.index else "溢价率"
    premium_text = str(row.get(premium_col, "")).replace("%", "").strip()
    df = pd.DataFrame(
        {
            "date": [pd.to_datetime(row.get(date_col), errors="coerce")],
            "qdii_premium_pct": [pd.to_numeric(pd.Series([premium_text]), errors="coerce").iloc[0]],
        }
    )
    df = df.dropna(subset=["date"]).drop_duplicates("date").sort_values("date")
    if df.empty:
        raise RuntimeError(f"集思录 QDII {fund_code} 溢价数据为空或无法解析")
    return df.reset_index(drop=True)


def read_optional_csv(
    path: str | Path | None,
    required_any: Iterable[str],
    label: str,
    column_map: dict[str, str] | None = None,
) -> pd.DataFrame | None:
    if path is None:
        return None
    csv_path = Path(path)
    if not csv_path.exists():
        print(f"{label} CSV 不存在，相关指标将使用其他来源或中性分：{csv_path}")
        return None

    raw = pd.read_csv(csv_path)
    if raw is None or raw.empty:
        return None
    if column_map:
        raw = raw.rename(columns={col: column_map.get(col, col) for col in raw.columns})

    date_candidates = ("date", "Date", "日期", "交易日期", "observation_date")
    date_col = next((col for col in date_candidates if col in raw.columns), None)
    if date_col is None:
        raise ValueError(f"{label} CSV 缺少日期列，支持列名：{', '.join(date_candidates)}")

    df = raw.rename(columns={date_col: "date"}).copy()
    if df.empty:
        return None
    df["date"] = pd.to_datetime(df["date"])
    available = [col for col in required_any if col in df.columns]
    if not available:
        raise ValueError(f"{label} CSV 至少需要一个数据列：{', '.join(required_any)}")
    for col in available:
        if col != "dxy_source":
            df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df[["date", *available]].dropna(subset=["date"]).drop_duplicates("date").sort_values("date")
    return df.reset_index(drop=True)


def normalize_market_csv(path: str | Path | None) -> pd.DataFrame | None:
    if path is None:
        return None
    col_map = {
        "sp500": "sp500_close",
        "spx": "sp500_close",
        "SPX": "sp500_close",
        "标普500": "sp500_close",
        "标普500收盘": "sp500_close",
        "sp500_open": "sp500_open",
        "sp500_high": "sp500_high_price",
        "sp500_low": "sp500_low_price",
        "sp500_volume": "sp500_volume",
        "vix": "vix_close",
        "VIX": "vix_close",
        "vix_close": "vix_close",
        "us10y": "us10y_yield",
        "DGS10": "us10y_yield",
        "美国10年国债": "us10y_yield",
        "us10y_yield": "us10y_yield",
        "tips10y": "us10y_real_yield",
        "DFII10": "us10y_real_yield",
        "实际利率": "us10y_real_yield",
        "us10y_real_yield": "us10y_real_yield",
        "hy_credit_spread": "hy_credit_spread",
        "BAMLH0A0HYM2": "hy_credit_spread",
        "信用利差": "hy_credit_spread",
        "高收益信用利差": "hy_credit_spread",
        "usdcny": "usdcny",
        "USDCNY": "usdcny",
        "美元人民币": "usdcny",
        "dxy": "dxy_close",
        "DXY": "dxy_close",
        "美元指数": "dxy_close",
        "dxy_close": "dxy_close",
        "spy": "spy_close",
        "SPY": "spy_close",
        "spy_close": "spy_close",
        "rsp": "rsp_close",
        "RSP": "rsp_close",
        "rsp_close": "rsp_close",
        "qqq": "qqq_close",
        "QQQ": "qqq_close",
        "qqq_close": "qqq_close",
        "qdii_premium": "qdii_premium_pct",
        "qdii_premium_pct": "qdii_premium_pct",
        "QDII溢价": "qdii_premium_pct",
        "溢价率": "qdii_premium_pct",
        "above_50dma_pct": "sp500_above_50dma_pct",
        "above_200dma_pct": "sp500_above_200dma_pct",
        "advance_decline_line": "sp500_advance_decline_line",
        "new_highs_new_lows": "sp500_new_highs_new_lows",
    }
    wanted = (
        "sp500_open",
        "sp500_high_price",
        "sp500_low_price",
        "sp500_close",
        "sp500_volume",
        "vix_close",
        "us10y_yield",
        "us10y_real_yield",
        "hy_credit_spread",
        "usdcny",
        "dxy_close",
        "dxy_source",
        "spy_close",
        "spy_volume",
        "rsp_close",
        "rsp_volume",
        "qqq_close",
        "qqq_volume",
        "qdii_premium_pct",
        "sp500_pe",
        "sp500_forward_pe",
        "sp500_cape",
        "sp500_above_50dma_pct",
        "sp500_above_200dma_pct",
        "sp500_advance_decline_line",
        "sp500_new_highs_new_lows",
    )
    df = read_optional_csv(path, wanted, "本地市场数据", col_map)
    if df is None:
        return None
    if "dxy_close" in df.columns and "dxy_source" not in df.columns:
        df["dxy_source"] = f"csv:{Path(path).name}"
    return df


def normalize_sp500_valuation_csv(path: str | Path | None) -> pd.DataFrame | None:
    col_map = {
        "pe": "sp500_pe",
        "PE": "sp500_pe",
        "ttm_pe": "sp500_pe",
        "pe_ttm": "sp500_pe",
        "市盈率": "sp500_pe",
        "市盈率TTM": "sp500_pe",
        "市盈率(TTM)": "sp500_pe",
        "forward_pe": "sp500_forward_pe",
        "Forward PE": "sp500_forward_pe",
        "forwardPE": "sp500_forward_pe",
        "预期市盈率": "sp500_forward_pe",
        "远期市盈率": "sp500_forward_pe",
        "cape": "sp500_cape",
        "CAPE": "sp500_cape",
        "shiller_pe": "sp500_cape",
        "Shiller PE": "sp500_cape",
        "席勒市盈率": "sp500_cape",
    }
    return read_optional_csv(
        path,
        ("sp500_pe", "sp500_forward_pe", "sp500_cape"),
        "标普500估值",
        col_map,
    )


def download_file_with_fallback(url: str, cache_path: Path, timeout: int = 45) -> Path:
    DATA_DIR.mkdir(exist_ok=True)
    tmp_path = cache_path.with_suffix(cache_path.suffix + ".download")
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    errors = []
    for context in (ssl.create_default_context(), ssl._create_unverified_context()):
        try:
            with urllib.request.urlopen(request, context=context, timeout=timeout) as response:
                tmp_path.write_bytes(response.read())
            shutil.move(str(tmp_path), str(cache_path))
            return cache_path
        except Exception as exc:
            errors.append(str(exc))
            try:
                tmp_path.unlink()
            except OSError:
                pass
    if cache_path.exists():
        print(f"Shiller 估值在线下载失败，使用本地缓存：{cache_path}")
        return cache_path
    raise RuntimeError("; ".join(errors))


def parse_shiller_excel(path: str | Path) -> pd.DataFrame:
    raw = pd.read_excel(path, sheet_name=0, header=None)
    header_rows = raw.index[raw.iloc[:, 0].astype(str).str.strip().eq("Date")]
    if len(header_rows) == 0:
        raise RuntimeError("Shiller Excel 未找到 Date 表头行")
    header_row = int(header_rows[0])
    data = raw.iloc[header_row + 1 :, [0, 1, 3, 10]].copy()
    data.columns = ["date_decimal", "sp500_price", "sp500_earnings", "sp500_cape"]
    for col in data.columns:
        data[col] = pd.to_numeric(data[col], errors="coerce")
    data = data.dropna(subset=["date_decimal", "sp500_price"]).copy()
    year = np.floor(data["date_decimal"]).astype(int)
    month = ((data["date_decimal"] - year) * 100).round().astype(int).clip(1, 12)
    data["date"] = pd.to_datetime(
        {"year": year, "month": month, "day": 1},
        errors="coerce",
    ) + pd.offsets.MonthEnd(0)
    data["sp500_pe"] = data["sp500_price"] / data["sp500_earnings"].replace(0, np.nan)
    out = data[["date", "sp500_pe", "sp500_cape"]].dropna(subset=["date"]).drop_duplicates("date").sort_values("date")
    if out.empty:
        raise RuntimeError("Shiller 估值数据为空或无法解析")
    return out.reset_index(drop=True)


def fetch_shiller_valuation() -> pd.DataFrame:
    excel_path = download_file_with_fallback(SHILLER_VALUATION_URL, SHILLER_CACHE_FILE)
    df = parse_shiller_excel(excel_path)
    csv_cache = DATA_DIR / "sp500_valuation_auto.csv"
    df.to_csv(csv_cache, index=False, encoding="utf-8-sig")
    return df


def normalize_sp500_breadth_csv(path: str | Path | None) -> pd.DataFrame | None:
    col_map = {
        "above_50dma_pct": "sp500_above_50dma_pct",
        "pct_above_50dma": "sp500_above_50dma_pct",
        "50日均线上方比例": "sp500_above_50dma_pct",
        "above_200dma_pct": "sp500_above_200dma_pct",
        "pct_above_200dma": "sp500_above_200dma_pct",
        "200日均线上方比例": "sp500_above_200dma_pct",
        "advance_decline_line": "sp500_advance_decline_line",
        "ad_line": "sp500_advance_decline_line",
        "涨跌线": "sp500_advance_decline_line",
        "new_highs_new_lows": "sp500_new_highs_new_lows",
        "nhnl": "sp500_new_highs_new_lows",
        "新高新低差": "sp500_new_highs_new_lows",
    }
    return read_optional_csv(
        path,
        (
            "sp500_above_50dma_pct",
            "sp500_above_200dma_pct",
            "sp500_advance_decline_line",
            "sp500_new_highs_new_lows",
        ),
        "标普500市场宽度",
        col_map,
    )


def merge_optional_market_data(market: pd.DataFrame, other: pd.DataFrame) -> pd.DataFrame:
    return pd.merge_asof(market.sort_values("date"), other.sort_values("date"), on="date", direction="backward")


def fetch_market_data(
    market_csv: str | Path | None = DEFAULT_MARKET_CSV,
    valuation_csv: str | Path | None = DEFAULT_VALUATION_CSV,
    breadth_csv: str | Path | None = DEFAULT_BREADTH_CSV,
    qdii_premium_csv: str | Path | None = DEFAULT_QDII_PREMIUM_CSV,
    fund_code: str | None = None,
    us_market_data_lag_days: int = DEFAULT_US_MARKET_DATA_LAG_DAYS,
    fx_data_lag_days: int = DEFAULT_FX_DATA_LAG_DAYS,
    local_data_lag_days: int = DEFAULT_LOCAL_DATA_LAG_DAYS,
    macro_data_lag_days: int = DEFAULT_MACRO_DATA_LAG_DAYS,
    shiller_data_lag_days: int = DEFAULT_SHILLER_DATA_LAG_DAYS,
) -> pd.DataFrame:
    market = normalize_market_csv(market_csv)
    if market is not None:
        print(f"已并入本地市场数据：{len(market)} 条，{market_csv}")
        market = apply_availability_lag(market, local_data_lag_days)
    if market is None or "sp500_close" not in market.columns:
        try:
            sp500 = fetch_us_index_from_akshare(".INX")
        except Exception as exc:
            try:
                sp500 = fetch_yfinance_ohlcv("^GSPC", "sp500")
                sp500 = sp500.rename(columns={"sp500_high": "sp500_high_price", "sp500_low": "sp500_low_price"})
            except Exception as yf_exc:
                raise RuntimeError(f"标普500指数获取失败：AkShare: {exc}; yfinance: {yf_exc}") from yf_exc
        sp500 = apply_availability_lag(sp500, us_market_data_lag_days)
        market = sp500 if market is None else merge_optional_market_data(sp500, market)
    if "dxy_close" not in market.columns:
        try:
            dxy = fetch_fred_series("DTWEXBGS", "dxy_close")
            dxy["dxy_source"] = "fred:DTWEXBGS"
            dxy = apply_availability_lag(dxy, macro_data_lag_days)
            market = merge_optional_market_data(market, dxy)
        except Exception as exc:
            try:
                dxy = fetch_global_index_from_akshare("美元指数", "dxy")
                dxy = apply_availability_lag(dxy, us_market_data_lag_days)
                market = merge_optional_market_data(market, dxy)
            except Exception as ak_exc:
                try:
                    dxy = fetch_yfinance_ohlcv("DX-Y.NYB", "dxy")
                    dxy = dxy[["date", "dxy_close"]].copy()
                    dxy["dxy_source"] = "yfinance:DX-Y.NYB"
                    dxy = apply_availability_lag(dxy, us_market_data_lag_days)
                    market = merge_optional_market_data(market, dxy)
                except Exception as yf_exc:
                    print(f"美元指数数据获取失败，DXY 指标将使用中性分：FRED: {exc}; AkShare: {ak_exc}; yfinance: {yf_exc}")
    if "vix_close" not in market.columns:
        try:
            vix = fetch_vix_from_cboe()
            vix = apply_availability_lag(vix, us_market_data_lag_days)
            market = merge_optional_market_data(market, vix)
        except Exception as exc:
            print(f"VIX 数据获取失败，VIX 指标将使用中性分：{exc}")
    if "us10y_yield" not in market.columns:
        try:
            us10y = fetch_fred_series("DGS10", "us10y_yield")
            us10y = apply_availability_lag(us10y, macro_data_lag_days)
            market = merge_optional_market_data(market, us10y)
        except Exception as exc:
            try:
                us10y = fetch_us10y_from_akshare()
                us10y = apply_availability_lag(us10y, macro_data_lag_days)
                market = merge_optional_market_data(market, us10y)
            except Exception as ak_exc:
                print(f"10年美债收益率获取失败，估值利率指标将使用中性分：FRED: {exc}; AkShare: {ak_exc}")
    if "us10y_real_yield" not in market.columns:
        try:
            real_yield = fetch_fred_series("DFII10", "us10y_real_yield")
            real_yield = apply_availability_lag(real_yield, macro_data_lag_days)
            market = merge_optional_market_data(market, real_yield)
        except Exception as exc:
            print(f"10年 TIPS 实际利率获取失败，实际利率指标将使用中性分：{exc}")
    if "hy_credit_spread" not in market.columns:
        try:
            credit_spread = fetch_fred_series("BAMLH0A0HYM2", "hy_credit_spread")
            credit_spread = apply_availability_lag(credit_spread, macro_data_lag_days)
            market = merge_optional_market_data(market, credit_spread)
        except Exception as exc:
            print(f"美股信用利差获取失败，信用利差指标将使用中性分：{exc}")
    if "usdcny" not in market.columns:
        try:
            usdcny = fetch_usdcny_from_akshare()
            usdcny = apply_availability_lag(usdcny, fx_data_lag_days)
            market = merge_optional_market_data(market, usdcny)
        except Exception as exc:
            try:
                usdcny = fetch_usdcny_from_boc()
                usdcny = apply_availability_lag(usdcny, macro_data_lag_days)
                market = merge_optional_market_data(market, usdcny)
            except Exception as boc_exc:
                try:
                    usdcny = fetch_fred_series("DEXCHUS", "usdcny")
                    usdcny = apply_availability_lag(usdcny, macro_data_lag_days)
                    market = merge_optional_market_data(market, usdcny)
                except Exception as fred_exc:
                    print(f"美元人民币汇率获取失败，人民币计价指标将退化为美元计价：{exc}; BOC: {boc_exc}; FRED: {fred_exc}")
    missing_etfs = [col for col in ("rsp_close", "spy_close", "qqq_close") if col not in market.columns]
    if missing_etfs:
        try:
            etfs = [apply_availability_lag(fetch_us_etf_from_akshare(symbol, prefix), us_market_data_lag_days) for symbol, prefix in (("RSP", "rsp"), ("SPY", "spy"), ("QQQ", "qqq"))]
        except Exception as exc:
            try:
                etfs = [apply_availability_lag(fetch_stooq_etf(symbol, prefix), us_market_data_lag_days) for symbol, prefix in (("RSP.US", "rsp"), ("SPY.US", "spy"), ("QQQ.US", "qqq"))]
            except Exception as stooq_exc:
                try:
                    etfs = [apply_availability_lag(fetch_yfinance_ohlcv(symbol, prefix), us_market_data_lag_days) for symbol, prefix in (("RSP", "rsp"), ("SPY", "spy"), ("QQQ", "qqq"))]
                except Exception as yf_exc:
                    print(f"RSP/SPY/QQQ ETF 数据获取失败，宽度和纳指相对强弱将使用中性分：AkShare: {exc}; Stooq: {stooq_exc}; yfinance: {yf_exc}")
                else:
                    for etf in etfs:
                        market = merge_optional_market_data(market, etf)
            else:
                for etf in etfs:
                    market = merge_optional_market_data(market, etf)
        else:
            for etf in etfs:
                market = merge_optional_market_data(market, etf)
    local_premium = normalize_market_csv(qdii_premium_csv)
    if local_premium is not None and "qdii_premium_pct" in local_premium.columns:
        local_premium = apply_availability_lag(local_premium, local_data_lag_days)
        market = merge_optional_market_data(market, local_premium[["date", "qdii_premium_pct"]])
        print(f"已并入本地 QDII 溢价数据：{len(local_premium)} 条，{qdii_premium_csv}")
    if fund_code:
        try:
            if "qdii_premium_pct" not in market.columns:
                qdii_premium = fetch_qdii_premium_from_jsl(fund_code)
                qdii_premium = apply_availability_lag(qdii_premium, local_data_lag_days)
                market = merge_optional_market_data(market, qdii_premium)
                print(f"已并入集思录 QDII 溢价数据：{len(qdii_premium)} 条。")
        except Exception as exc:
            print(f"集思录 QDII 溢价数据获取失败，基金溢价项将使用中性分：{exc}")
    try:
        shiller = fetch_shiller_valuation()
        shiller = apply_availability_lag(shiller, shiller_data_lag_days)
        market = merge_optional_market_data(market, shiller)
        print(f"已自动并入 Shiller 标普500估值数据：{len(shiller)} 条。")
    except Exception as exc:
        print(f"Shiller 标普500估值获取失败，估值项将使用 CSV 或中性分：{exc}")
    try:
        valuation = normalize_sp500_valuation_csv(valuation_csv)
        if valuation is not None:
            valuation = apply_availability_lag(valuation, local_data_lag_days)
            market = merge_optional_market_data(market, valuation)
            print(f"已并入标普500估值数据：{len(valuation)} 条。")
    except Exception as exc:
        print(f"标普500估值 CSV 读取失败，估值项将使用可用数据或中性分：{exc}")
    try:
        breadth = normalize_sp500_breadth_csv(breadth_csv)
        if breadth is not None:
            breadth = apply_availability_lag(breadth, local_data_lag_days)
            market = merge_optional_market_data(market, breadth)
            print(f"已并入标普500市场宽度数据：{len(breadth)} 条。")
    except Exception as exc:
        print(f"标普500市场宽度 CSV 读取失败，宽度项将使用 RSP/SPY 或中性分：{exc}")
    return market


def make_demo_nav() -> pd.DataFrame:
    """生成可重复的演示净值数据，用于无网络时验证回测流程。"""
    dates = pd.bdate_range("2018-01-01", "2026-06-15")
    rng = np.random.default_rng(20260615)
    cycle = np.sin(np.linspace(0, 16 * np.pi, len(dates))) * 0.002
    shock = rng.normal(0.00025, 0.011, len(dates))
    returns = shock + cycle
    nav = 1.0 * np.cumprod(1 + returns)
    return pd.DataFrame({"date": dates, "nav": nav})


def make_demo_market() -> pd.DataFrame:
    dates = pd.bdate_range("2018-01-01", "2026-06-15")
    rng = np.random.default_rng(20260616)
    sp500_return = rng.normal(0.00035, 0.010, len(dates))
    sp500_close = 2700 * np.cumprod(1 + sp500_return)
    sp500_open = pd.Series(sp500_close).shift(1).fillna(sp500_close[0]).to_numpy() * (1 + rng.normal(0, 0.002, len(dates)))
    sp500_high_price = np.maximum(sp500_open, sp500_close) * (1 + np.abs(rng.normal(0.004, 0.002, len(dates))))
    sp500_low_price = np.minimum(sp500_open, sp500_close) * (1 - np.abs(rng.normal(0.004, 0.002, len(dates))))
    sp500_volume = np.maximum(1, rng.normal(3.8e9, 5.5e8, len(dates)))
    vix = 18 + np.sin(np.linspace(0, 12 * np.pi, len(dates))) * 5 + rng.normal(0, 2.5, len(dates))
    us10y_yield = np.clip(3.5 + np.sin(np.linspace(0, 6 * np.pi, len(dates))) * 1.2 + rng.normal(0, 0.15, len(dates)), 0.5, 6.5)
    us10y_real_yield = np.clip(1.2 + np.sin(np.linspace(0, 5 * np.pi, len(dates))) * 0.9 + rng.normal(0, 0.10, len(dates)), -1.5, 3.5)
    hy_credit_spread = np.clip(3.8 + np.sin(np.linspace(0, 9 * np.pi, len(dates))) * 1.3 + rng.normal(0, 0.25, len(dates)), 2.0, 9.5)
    usdcny = np.clip(6.7 + np.sin(np.linspace(0, 5 * np.pi, len(dates))) * 0.35 + rng.normal(0, 0.03, len(dates)), 5.8, 7.5)
    dxy_close = np.clip(98 + np.sin(np.linspace(0, 5 * np.pi, len(dates))) * 7 + rng.normal(0, 0.7, len(dates)), 80, 120)
    spy_close = sp500_close / 10
    rsp_close = spy_close * np.clip(0.90 + np.sin(np.linspace(0, 7 * np.pi, len(dates))) * 0.05, 0.75, 1.10)
    qqq_close = spy_close * np.clip(1.05 + np.sin(np.linspace(0, 8 * np.pi, len(dates))) * 0.12, 0.80, 1.45)
    sp500_pe = np.clip(22 + np.sin(np.linspace(0, 5 * np.pi, len(dates))) * 5 + rng.normal(0, 0.8, len(dates)), 12, 38)
    sp500_forward_pe = np.clip(sp500_pe - 2 + rng.normal(0, 0.5, len(dates)), 10, 35)
    sp500_cape = np.clip(28 + np.sin(np.linspace(0, 4 * np.pi, len(dates))) * 6 + rng.normal(0, 0.8, len(dates)), 15, 45)
    sp500_above_50dma_pct = np.clip(55 + np.sin(np.linspace(0, 11 * np.pi, len(dates))) * 30 + rng.normal(0, 8, len(dates)), 2, 98)
    sp500_above_200dma_pct = np.clip(60 + np.sin(np.linspace(0, 7 * np.pi, len(dates))) * 28 + rng.normal(0, 6, len(dates)), 2, 98)
    sp500_advance_decline_line = np.cumsum(rng.normal(0.2, 8.0, len(dates)))
    sp500_new_highs_new_lows = rng.normal(0, 35, len(dates)) + (sp500_above_200dma_pct - 50)
    return pd.DataFrame(
        {
            "date": dates,
            "sp500_open": sp500_open,
            "sp500_high_price": sp500_high_price,
            "sp500_low_price": sp500_low_price,
            "sp500_close": sp500_close,
            "sp500_volume": sp500_volume,
            "vix_close": np.clip(vix, 10, 60),
            "us10y_yield": us10y_yield,
            "us10y_real_yield": us10y_real_yield,
            "hy_credit_spread": hy_credit_spread,
            "usdcny": usdcny,
            "dxy_close": dxy_close,
            "dxy_source": "demo",
            "spy_close": spy_close,
            "rsp_close": rsp_close,
            "qqq_close": qqq_close,
            "qdii_premium_pct": np.clip(rng.normal(0.5, 1.2, len(dates)), -4.0, 8.0),
            "sp500_pe": sp500_pe,
            "sp500_forward_pe": sp500_forward_pe,
            "sp500_cape": sp500_cape,
            "sp500_above_50dma_pct": sp500_above_50dma_pct,
            "sp500_above_200dma_pct": sp500_above_200dma_pct,
            "sp500_advance_decline_line": sp500_advance_decline_line,
            "sp500_new_highs_new_lows": sp500_new_highs_new_lows,
        }
    )


# first_available_series, clean_score, weighted_score, rolling_zscore,
# relative_strength_index, average_true_range, on_balance_volume,
# money_flow_index, chaikin_money_flow, rolling_drawdown
# → 已迁移到 utils.py，通过顶部 import 导入


def add_market_indicators(nav_df: pd.DataFrame, market_df: pd.DataFrame | None = None) -> pd.DataFrame:
    df = nav_df.copy().sort_values("date")
    if market_df is not None and not market_df.empty:
        market = market_df.copy().sort_values("date")
        df = pd.merge_asof(df, market, on="date", direction="backward")

    if "sp500_close" in df.columns:
        df["sp500_high"] = df["sp500_close"].cummax()
        df["sp500_drawdown"] = df["sp500_close"] / df["sp500_high"] - 1
        for days in (20, 60, 120):
            df[f"sp500_momentum_{days}d"] = df["sp500_close"].pct_change(days, fill_method=None)
    else:
        df["sp500_close"] = np.nan
        df["sp500_drawdown"] = np.nan
        for days in (20, 60, 120):
            df[f"sp500_momentum_{days}d"] = np.nan

    if "vix_close" not in df.columns:
        df["vix_close"] = np.nan

    if "usdcny" in df.columns:
        df["sp500_cny_close"] = df["sp500_close"] * df["usdcny"]
        if "sp500_open" in df.columns:
            df["sp500_cny_open"] = df["sp500_open"] * df["usdcny"]
        if "sp500_high_price" in df.columns:
            df["sp500_cny_high_price"] = df["sp500_high_price"] * df["usdcny"]
        if "sp500_low_price" in df.columns:
            df["sp500_cny_low_price"] = df["sp500_low_price"] * df["usdcny"]

    market_close = first_available_series(df, ["sp500_cny_close", "sp500_close"])
    market_high = first_available_series(df, ["sp500_cny_high_price", "sp500_high_price", "sp500_cny_close", "sp500_close"])
    market_low = first_available_series(df, ["sp500_cny_low_price", "sp500_low_price", "sp500_cny_close", "sp500_close"])
    market_volume = first_available_series(df, ["sp500_volume", "spy_volume", "rsp_volume"])
    market_return = market_close.pct_change(fill_method=None)

    df["market_price_used"] = market_close
    df["market_return"] = market_return
    df["market_high_252"] = market_close.rolling(252, min_periods=60).max()
    df["market_drawdown_252"] = market_close / df["market_high_252"] - 1
    df["market_ma50"] = market_close.rolling(50, min_periods=25).mean()
    df["market_ma200"] = market_close.rolling(200, min_periods=80).mean()
    df["market_ma200_deviation"] = market_close / df["market_ma200"] - 1
    df["market_ma50_ma200_spread"] = df["market_ma50"] / df["market_ma200"] - 1
    df["market_percentile_score"] = rolling_percentile_low_is_good(market_close, 756)
    for days in (20, 60, 120):
        df[f"market_momentum_{days}d"] = market_close.pct_change(days, fill_method=None)

    price_drawdown_score = scale_clip(-df["market_drawdown_252"], 0.03, 0.25)
    ma200_discount_score = scale_clip(-df["market_ma200_deviation"], -0.08, 0.20)
    df["price_position_score"] = weighted_score(
        [
            (price_drawdown_score, 0.40),
            (df["market_percentile_score"], 0.35),
            (ma200_discount_score, 0.25),
        ],
        df.index,
    )

    m20_score = scale_clip(-df["market_momentum_20d"], -0.06, 0.10)
    m60_score = scale_clip(-df["market_momentum_60d"], -0.12, 0.18)
    m120_guard = scale_clip(df["market_momentum_120d"], -0.25, 0.08)
    ma_trend_score = scale_clip(df["market_ma50_ma200_spread"], -0.08, 0.06)
    df["trend_score"] = weighted_score(
        [(m20_score, 0.25), (m60_score, 0.25), (m120_guard, 0.25), (ma_trend_score, 0.25)],
        df.index,
    )

    df["rsi14"] = relative_strength_index(market_close, 14)
    bb_mid = market_close.rolling(20, min_periods=20).mean()
    bb_std = market_close.rolling(20, min_periods=20).std()
    df["bollinger_percent_b"] = (market_close - (bb_mid - 2 * bb_std)) / (4 * bb_std).replace(0, np.nan)
    df["atr14"] = average_true_range(market_high, market_low, market_close, 14)
    df["atr14_ratio"] = df["atr14"] / market_close
    rsi_score = scale_clip(70 - df["rsi14"], 0, 40)
    bollinger_score = scale_clip(1 - df["bollinger_percent_b"], 0, 1)
    atr_score = scale_clip(df["atr14_ratio"], 0.01, 0.05, invert=True)
    df["kline_score"] = weighted_score([(rsi_score, 0.45), (bollinger_score, 0.35), (atr_score, 0.20)], df.index)

    df["market_volume"] = market_volume
    df["volume_zscore_20d"] = rolling_zscore(np.log(market_volume.replace(0, np.nan)), 20)
    df["obv"] = on_balance_volume(market_close, market_volume)
    df["obv_momentum_20d"] = df["obv"].pct_change(20, fill_method=None)
    df["mfi14"] = money_flow_index(market_high, market_low, market_close, market_volume, 14)
    df["cmf20"] = chaikin_money_flow(market_high, market_low, market_close, market_volume, 20)
    capitulation = pd.Series(np.where(market_return < 0, df["volume_zscore_20d"], -df["volume_zscore_20d"]), index=df.index)
    volume_score = scale_clip(capitulation, -1.0, 2.0)
    mfi_score = scale_clip(80 - df["mfi14"], 0, 60)
    cmf_score = scale_clip(df["cmf20"], -0.20, 0.20)
    obv_score = scale_clip(df["obv_momentum_20d"], -0.08, 0.08)
    df["flow_score"] = weighted_score([(mfi_score, 0.35), (cmf_score, 0.25), (volume_score, 0.20), (obv_score, 0.20)], df.index)

    df["vix_change_20d"] = df["vix_close"].pct_change(20, fill_method=None)
    vix_level_score = scale_clip(df["vix_close"], 12, 35)
    vix_change_score = scale_clip(df["vix_change_20d"], -0.10, 0.80)
    vix_zone_score = pd.Series(
        np.select(
            [df["vix_close"] >= 40, df["vix_close"] >= 30, df["vix_close"] >= 20],
            [100.0, 85.0, 55.0],
            default=25.0,
        ),
        index=df.index,
    )
    df["vix_risk_score"] = weighted_score([(vix_level_score, 0.50), (vix_change_score, 0.25), (vix_zone_score, 0.25)], df.index)
    df["vix_score"] = df["vix_risk_score"]

    for col in ("sp500_pe", "sp500_forward_pe", "sp500_cape"):
        if col not in df.columns:
            df[col] = np.nan
    us10y = df["us10y_yield"] if "us10y_yield" in df.columns else pd.Series(np.nan, index=df.index)
    pe_for_yield = first_available_series(df, ["sp500_forward_pe", "sp500_pe", "sp500_cape"])
    df["earnings_yield_gap"] = 100 / pe_for_yield - us10y
    pe_score = adaptive_valuation_score(df["sp500_pe"], 15, 30)
    forward_pe_score = adaptive_valuation_score(df["sp500_forward_pe"], 14, 25)
    cape_score = adaptive_valuation_score(df["sp500_cape"], 20, 38)
    rate_score = scale_clip(us10y, 2.0, 5.5, invert=True)
    gap_score = scale_clip(df["earnings_yield_gap"], -1.0, 3.0)
    df["valuation_rate_score"] = weighted_score(
        [
            (pe_score, 0.25),
            (forward_pe_score, 0.25),
            (cape_score, 0.20),
            (rate_score, 0.15),
            (gap_score, 0.15),
        ],
        df.index,
    )

    real_yield = df["us10y_real_yield"] if "us10y_real_yield" in df.columns else pd.Series(np.nan, index=df.index)
    df["us10y_real_yield_change_60d"] = real_yield.diff(60)
    real_yield_level_score = scale_clip(real_yield, -0.5, 2.5, invert=True)
    real_yield_change_score = scale_clip(df["us10y_real_yield_change_60d"], -0.6, 0.8, invert=True)
    df["real_rate_score"] = weighted_score(
        [(real_yield_level_score, 0.70), (real_yield_change_score, 0.30)],
        df.index,
    )

    if "usdcny" not in df.columns:
        df["usdcny"] = np.nan
    if "dxy_close" not in df.columns:
        df["dxy_close"] = np.nan
    df["usdcny_momentum_60d"] = df["usdcny"].pct_change(60, fill_method=None)
    df["dxy_momentum_60d"] = df["dxy_close"].pct_change(60, fill_method=None)
    usdcny_percentile_score = rolling_percentile_low_is_good(df["usdcny"], 756)
    usdcny_momentum_score = scale_clip(-df["usdcny_momentum_60d"], -0.04, 0.04)
    dxy_percentile_score = rolling_percentile_low_is_good(df["dxy_close"], 756)
    dxy_momentum_score = scale_clip(-df["dxy_momentum_60d"], -0.05, 0.05)
    df["dxy_cycle_score"] = weighted_score([(dxy_percentile_score, 0.60), (dxy_momentum_score, 0.40)], df.index)
    df["currency_score"] = weighted_score(
        [(usdcny_percentile_score, 0.40), (usdcny_momentum_score, 0.25), (df["dxy_cycle_score"], 0.35)],
        df.index,
    )

    if "hy_credit_spread" not in df.columns:
        df["hy_credit_spread"] = np.nan
    df["hy_credit_spread_change_20d"] = df["hy_credit_spread"].diff(20)
    credit_level_score = scale_clip(df["hy_credit_spread"], 3.0, 8.0)
    credit_change_score = scale_clip(df["hy_credit_spread_change_20d"], -0.4, 1.5)
    df["credit_spread_score"] = weighted_score(
        [(credit_level_score, 0.70), (credit_change_score, 0.30)],
        df.index,
    )
    df["risk_appetite_score"] = weighted_score(
        [(df["vix_risk_score"], 0.55), (df["credit_spread_score"], 0.45)],
        df.index,
    )

    if {"qqq_close", "spy_close"}.issubset(df.columns):
        df["nasdaq_proxy_close"] = df["qqq_close"]
        df["nasdaq_proxy_high_252"] = df["nasdaq_proxy_close"].rolling(252, min_periods=60).max()
        df["nasdaq_proxy_drawdown_252"] = df["nasdaq_proxy_close"] / df["nasdaq_proxy_high_252"] - 1
        for days in (20, 60, 120):
            df[f"nasdaq_proxy_momentum_{days}d"] = df["nasdaq_proxy_close"].pct_change(days, fill_method=None)
        df["qqq_spy_ratio"] = df["qqq_close"] / df["spy_close"]
        df["qqq_spy_ratio_ma200"] = df["qqq_spy_ratio"].rolling(200, min_periods=80).mean()
        df["qqq_spy_ratio_spread"] = df["qqq_spy_ratio"] / df["qqq_spy_ratio_ma200"] - 1
        df["qqq_spy_ratio_momentum_60d"] = df["qqq_spy_ratio"].pct_change(60, fill_method=None)
    else:
        df["nasdaq_proxy_close"] = np.nan
        df["nasdaq_proxy_drawdown_252"] = np.nan
        for days in (20, 60, 120):
            df[f"nasdaq_proxy_momentum_{days}d"] = np.nan
        df["qqq_spy_ratio"] = np.nan
        df["qqq_spy_ratio_spread"] = np.nan
        df["qqq_spy_ratio_momentum_60d"] = np.nan
    qqq_spread_score = scale_clip(-df["qqq_spy_ratio_spread"], -0.12, 0.18)
    qqq_momentum_score = scale_clip(-df["qqq_spy_ratio_momentum_60d"], -0.10, 0.16)
    qqq_guard_score = scale_clip(df["qqq_spy_ratio_momentum_60d"], -0.20, 0.08)
    df["growth_relative_score"] = weighted_score(
        [(qqq_spread_score, 0.45), (qqq_momentum_score, 0.35), (qqq_guard_score, 0.20)],
        df.index,
    )

    if {"rsp_close", "spy_close"}.issubset(df.columns):
        df["equal_weight_ratio"] = df["rsp_close"] / df["spy_close"]
        df["equal_weight_ratio_ma200"] = df["equal_weight_ratio"].rolling(200, min_periods=80).mean()
        df["equal_weight_ratio_spread"] = df["equal_weight_ratio"] / df["equal_weight_ratio_ma200"] - 1
        df["equal_weight_ratio_momentum_60d"] = df["equal_weight_ratio"].pct_change(60, fill_method=None)
    else:
        df["equal_weight_ratio"] = np.nan
        df["equal_weight_ratio_spread"] = np.nan
        df["equal_weight_ratio_momentum_60d"] = np.nan
    width_spread_score = scale_clip(df["equal_weight_ratio_spread"], -0.05, 0.05)
    width_momentum_score = scale_clip(df["equal_weight_ratio_momentum_60d"], -0.05, 0.05)
    for col in (
        "sp500_above_50dma_pct",
        "sp500_above_200dma_pct",
        "sp500_advance_decline_line",
        "sp500_new_highs_new_lows",
    ):
        if col not in df.columns:
            df[col] = np.nan
    df["sp500_ad_line_ma200"] = df["sp500_advance_decline_line"].rolling(200, min_periods=80).mean()
    ad_line_base = df["sp500_ad_line_ma200"].abs().replace(0, np.nan)
    ad_line_lag = df["sp500_advance_decline_line"].shift(60).abs().replace(0, np.nan)
    df["sp500_ad_line_spread"] = (df["sp500_advance_decline_line"] - df["sp500_ad_line_ma200"]) / ad_line_base
    df["sp500_ad_line_momentum_60d"] = (df["sp500_advance_decline_line"] - df["sp500_advance_decline_line"].shift(60)) / ad_line_lag
    df["sp500_nhnl_zscore_60d"] = rolling_zscore(df["sp500_new_highs_new_lows"], 60)
    above_50_score = scale_clip(df["sp500_above_50dma_pct"], 25, 80)
    above_200_score = scale_clip(df["sp500_above_200dma_pct"], 20, 80)
    ad_line_score = scale_clip(df["sp500_ad_line_spread"], -0.08, 0.08)
    ad_momentum_score = scale_clip(df["sp500_ad_line_momentum_60d"], -0.08, 0.08)
    nhnl_score = scale_clip(df["sp500_nhnl_zscore_60d"], -1.5, 1.5)
    df["market_width_score"] = weighted_score(
        [
            (width_spread_score, 0.25),
            (width_momentum_score, 0.15),
            (above_50_score, 0.15),
            (above_200_score, 0.20),
            (ad_line_score, 0.10),
            (ad_momentum_score, 0.05),
            (nhnl_score, 0.10),
        ],
        df.index,
    )

    if "qdii_premium_pct" not in df.columns:
        df["qdii_premium_pct"] = np.nan
    qdii_premium_score = scale_clip(df["qdii_premium_pct"], -3.0, 8.0, invert=True)
    df["fund_premium_score"] = weighted_score([(qdii_premium_score, 1.0)], df.index)

    df["sp500_score"] = weighted_score(
        [(df["price_position_score"], 0.45), (df["trend_score"], 0.35), (df["market_width_score"], 0.20)],
        df.index,
    )
    return df.reset_index(drop=True)


def filter_date_range(df: pd.DataFrame, start: str | None, end: str | None) -> pd.DataFrame:
    out = df.copy()
    if start:
        out = out[out["date"] >= pd.to_datetime(start)]
    if end:
        out = out[out["date"] <= pd.to_datetime(end)]
    out = out.reset_index(drop=True)
    if out.empty:
        raise ValueError("指定日期范围内没有净值数据")
    return out


# rolling_percentile_low_is_good, scale_clip → 已迁移到 utils.py


def normalize_score_weights(weights: dict[str, float]) -> dict[str, float]:
    normalized = {component: max(0.0, float(weights.get(component, 0.0))) for component in SCORE_COMPONENTS}
    total = sum(normalized.values())
    if total <= 0:
        raise ValueError("评分权重之和必须大于 0")
    return {component: weight / total for component, weight in normalized.items()}


SCORE_WEIGHT_REGIMES = {
    "normal": normalize_score_weights(NORMAL_SCORE_WEIGHTS),
    "strong_bull": normalize_score_weights(STRONG_BULL_SCORE_WEIGHTS),
    "panic": normalize_score_weights(PANIC_SCORE_WEIGHTS),
}


def score_weight_column(component: str) -> str:
    return f"score_weight_{component.removesuffix('_score')}"


def score_from_component_weights(df: pd.DataFrame, weights: dict[str, float]) -> pd.Series:
    score = pd.Series(0.0, index=df.index)
    for component, weight in weights.items():
        if weight <= 0:
            continue
        score += clean_score(df[component]).reindex(df.index) * weight
    return score.clip(0, 100)


def classify_score_regime(
    market_drawdown: pd.Series,
    ma200_deviation: pd.Series,
    vix_close: pd.Series,
    credit_spread: pd.Series,
) -> pd.Series:
    """带滞回的市场状态机，避免临界阈值附近频繁切换权重。"""
    regimes: list[str] = []
    current = "normal"

    for idx in market_drawdown.index:
        drawdown = market_drawdown.loc[idx]
        ma200_dev = ma200_deviation.loc[idx]
        vix = vix_close.loc[idx]
        credit = credit_spread.loc[idx]

        panic_enter = (
            (pd.notna(drawdown) and drawdown <= PANIC_ENTER_DRAWDOWN)
            or (pd.notna(vix) and vix >= PANIC_ENTER_VIX)
            or (pd.notna(credit) and credit >= PANIC_ENTER_CREDIT_SPREAD)
        )
        panic_exit = (
            (pd.isna(drawdown) or drawdown >= PANIC_EXIT_DRAWDOWN)
            and (pd.isna(vix) or vix <= PANIC_EXIT_VIX)
            and (pd.isna(credit) or credit <= PANIC_EXIT_CREDIT_SPREAD)
        )
        bull_enter = (
            (pd.notna(drawdown) and drawdown >= STRONG_BULL_ENTER_DRAWDOWN)
            and (pd.notna(ma200_dev) and ma200_dev >= STRONG_BULL_ENTER_MA200_DEVIATION)
            and (pd.notna(vix) and vix < STRONG_BULL_ENTER_VIX)
            and not panic_enter
        )
        bull_exit = (
            (pd.notna(drawdown) and drawdown < STRONG_BULL_EXIT_DRAWDOWN)
            or (pd.notna(ma200_dev) and ma200_dev < STRONG_BULL_EXIT_MA200_DEVIATION)
            or (pd.notna(vix) and vix >= STRONG_BULL_EXIT_VIX)
            or panic_enter
        )

        if current == "panic":
            if panic_exit:
                current = "strong_bull" if bull_enter else "normal"
        elif current == "strong_bull":
            if panic_enter:
                current = "panic"
            elif bull_exit:
                current = "normal"
        else:
            if panic_enter:
                current = "panic"
            elif bull_enter:
                current = "strong_bull"

        regimes.append(current)

    return pd.Series(regimes, index=market_drawdown.index)


def adaptive_valuation_score(
    value: pd.Series,
    low: float,
    high: float,
    absolute_weight: float = VALUATION_ABSOLUTE_WEIGHT,
    relative_window: int = VALUATION_RELATIVE_WINDOW,
) -> pd.Series:
    """绝对估值锚定长期便宜/昂贵，滚动分位保留高估值时代的区分度。"""
    absolute_score = scale_clip(pd.to_numeric(value, errors="coerce"), low, high, invert=True)
    relative_score = rolling_percentile_low_is_good(pd.to_numeric(value, errors="coerce"), relative_window)
    relative_weight = max(0.0, 1.0 - float(absolute_weight))
    return weighted_score(
        [(absolute_score, max(0.0, float(absolute_weight))), (relative_score, relative_weight)],
        value.index,
    )


def compute_indicators(nav_df: pd.DataFrame, rolling_window: int = 756, drawdown_window: int = 252) -> pd.DataFrame:
    """计算核心指标：历史分位、滚动窗口回撤、动量、波动率。"""
    df = nav_df.copy().sort_values("date").reset_index(drop=True)
    df["return"] = df["nav"].pct_change(fill_method=None)

    df["all_time_high"] = df["nav"].cummax()
    df["all_time_drawdown"] = df["nav"] / df["all_time_high"].replace(0, np.nan) - 1
    df["rolling_high"], df["drawdown"] = rolling_drawdown(df["nav"], drawdown_window)
    df["drawdown_window"] = int(drawdown_window)

    for days in (20, 60, 120):
        df[f"momentum_{days}d"] = df["nav"].pct_change(days, fill_method=None)

    for days in (20, 60):
        df[f"volatility_{days}d"] = df["return"].rolling(days, min_periods=max(10, days // 2)).std() * math.sqrt(252)

    df["value_score"] = rolling_percentile_low_is_good(df["nav"], rolling_window)
    df["drawdown_score"] = scale_clip(-df["drawdown"], 0.03, 0.35)

    # 趋势分：中短期太强不追高，短期回调但中长期仍可接受时更高。
    m20_score = scale_clip(-df["momentum_20d"], -0.08, 0.12, invert=False)
    m60_score = scale_clip(-df["momentum_60d"], -0.15, 0.20, invert=False)
    m120_guard = scale_clip(df["momentum_120d"], -0.25, 0.10)
    df["momentum_score"] = (m20_score * 0.35 + m60_score * 0.35 + m120_guard * 0.30).clip(0, 100)

    # 波动率越高，风险惩罚越大；这里先转成“风险分”，高波动低分。
    vol20_score = scale_clip(df["volatility_20d"], 0.10, 0.45, invert=True)
    vol60_score = scale_clip(df["volatility_60d"], 0.10, 0.40, invert=True)
    df["volatility_score"] = (vol20_score * 0.5 + vol60_score * 0.5).clip(0, 100)
    df["fund_nav_score"] = weighted_score(
        [
            (df["value_score"], 0.35),
            (df["drawdown_score"], 0.35),
            (df["momentum_score"], 0.20),
            (df["volatility_score"], 0.10),
        ],
        df.index,
    )

    return df


def compute_score(indicator_df: pd.DataFrame) -> pd.DataFrame:
    """按标普500人民币 QDII 动态定投权重生成 0-100 综合评分。"""
    df = indicator_df.copy()
    legacy_cols = ["value_score", "drawdown_score", "momentum_score", "volatility_score", "sp500_score", "vix_score"]
    score_cols = [
        "dxy_cycle_score",
        *SCORE_COMPONENTS,
        *legacy_cols,
    ]
    # 缺少早期滚动指标时使用中性分，避免回测前段全部断掉。
    for col in score_cols:
        if col not in df.columns:
            df[col] = 50.0
        df[col] = clean_score(df[col], 50.0)

    market_drawdown = pd.to_numeric(
        df.get("market_drawdown_252", pd.Series(np.nan, index=df.index)),
        errors="coerce",
    )
    ma200_deviation = pd.to_numeric(
        df.get("market_ma200_deviation", pd.Series(np.nan, index=df.index)),
        errors="coerce",
    )
    vix_close = pd.to_numeric(df.get("vix_close", pd.Series(np.nan, index=df.index)), errors="coerce")
    credit_spread = pd.to_numeric(
        df.get("hy_credit_spread", pd.Series(np.nan, index=df.index)),
        errors="coerce",
    )

    panic_market = (
        market_drawdown.le(PANIC_ENTER_DRAWDOWN)
        | vix_close.ge(PANIC_ENTER_VIX)
        | credit_spread.ge(PANIC_ENTER_CREDIT_SPREAD)
    )
    strong_bull_market = (
        market_drawdown.ge(STRONG_BULL_ENTER_DRAWDOWN)
        & ma200_deviation.ge(STRONG_BULL_ENTER_MA200_DEVIATION)
        & vix_close.lt(STRONG_BULL_ENTER_VIX)
        & ~panic_market
    )
    df["score_regime_raw"] = np.select(
        [panic_market.fillna(False), strong_bull_market.fillna(False)],
        ["panic", "strong_bull"],
        default="normal",
    )
    df["score_regime"] = classify_score_regime(market_drawdown, ma200_deviation, vix_close, credit_spread)

    regime_scores = {
        regime: score_from_component_weights(df, weights)
        for regime, weights in SCORE_WEIGHT_REGIMES.items()
    }
    df["score_fixed_weights"] = regime_scores["normal"]
    df["score"] = regime_scores["normal"].copy()
    for regime in ("strong_bull", "panic"):
        mask = df["score_regime"].eq(regime)
        df.loc[mask, "score"] = regime_scores[regime].loc[mask]

    for component in SCORE_COMPONENTS:
        weight_col = score_weight_column(component)
        df[weight_col] = SCORE_WEIGHT_REGIMES["normal"][component]
        for regime in ("strong_bull", "panic"):
            df.loc[df["score_regime"].eq(regime), weight_col] = SCORE_WEIGHT_REGIMES[regime][component]

    df["score"] = df["score"].clip(0, 100)
    df["score_fixed_weights"] = df["score_fixed_weights"].clip(0, 100)
    return df


def score_to_amount(score: float, min_amount: float = 10.0, max_amount: float = 100.0) -> float:
    """把评分映射为动态定投金额。"""
    if pd.isna(score):
        return min_amount
    amount = min_amount + (max_amount - min_amount) * float(score) / 100.0
    # 按常见十进制四舍五入到 1 元，便于实际执行。
    return float(math.floor(amount + 0.5))


def apply_purchase_limit_override(
    purchase_status: dict[str, object] | None,
    fund_code: str,
    daily_purchase_limit: float | None = None,
) -> dict[str, object] | None:
    override = daily_purchase_limit
    source = "manual_cli"
    if override is None:
        override = DEFAULT_DAILY_PURCHASE_LIMIT_OVERRIDES.get(str(fund_code).zfill(6))
        source = "fund_override"
    if override is None:
        return purchase_status

    limit = pd.to_numeric(pd.Series([override]), errors="coerce").iloc[0]
    if pd.isna(limit) or float(limit) <= 0:
        return purchase_status

    status = dict(purchase_status or {})
    interface_limit = status.get("daily_purchase_limit", np.nan)
    status.setdefault("fund_name", "")
    status.setdefault("fund_type", "")
    status.setdefault("purchase_status", "未知")
    status.setdefault("redeem_status", "未知")
    status.setdefault("next_open_date", pd.NaT)
    status.setdefault("min_purchase_amount", np.nan)
    status.setdefault("purchase_fee_pct", np.nan)
    status.setdefault("purchase_nav_report_date", "")
    status["daily_purchase_limit_interface"] = interface_limit
    status["daily_purchase_limit"] = float(limit)
    status["purchase_limit_source"] = source
    return status


def format_purchase_limit_source(source: object) -> str:
    labels = {
        "akshare": "接口",
        "csv": "本地CSV",
        "manual_cli": "命令行手动覆盖",
        "fund_override": "基金实操限额覆盖",
    }
    return labels.get(str(source), str(source))


def purchase_execution_status(amount: float, purchase_status: dict[str, object] | None) -> dict[str, object]:
    original_amount = pd.to_numeric(pd.Series([amount]), errors="coerce").iloc[0]
    if pd.isna(original_amount):
        original_amount = 0.0
    original_amount = max(float(original_amount), 0.0)
    if not purchase_status:
        return {
            "buy_amount": original_amount,
            "execution_reason": "无申购状态数据，按模型金额执行",
            "is_purchasable": True,
            "blocked_by_purchase_status": False,
            "blocked_by_min_purchase": False,
            "capped_by_daily_limit": False,
        }

    status = str(purchase_status.get("purchase_status", "")).strip()
    if any(word in status for word in ("暂停", "关闭", "不可")):
        return {
            "buy_amount": 0.0,
            "execution_reason": f"申购状态为{status or '不可申购'}，不买",
            "is_purchasable": False,
            "blocked_by_purchase_status": True,
            "blocked_by_min_purchase": False,
            "capped_by_daily_limit": False,
        }

    limit = pd.to_numeric(pd.Series([purchase_status.get("daily_purchase_limit")]), errors="coerce").iloc[0]
    min_purchase = pd.to_numeric(pd.Series([purchase_status.get("min_purchase_amount")]), errors="coerce").iloc[0]
    buy_amount = original_amount
    capped_by_daily_limit = False
    if pd.notna(limit) and float(limit) > 0 and buy_amount > float(limit):
        buy_amount = float(limit)
        capped_by_daily_limit = True

    blocked_by_min_purchase = False
    if buy_amount > 0 and pd.notna(min_purchase) and float(min_purchase) > 0 and buy_amount < float(min_purchase):
        buy_amount = 0.0
        blocked_by_min_purchase = True

    if blocked_by_min_purchase:
        reason = f"建议金额低于购买起点{float(min_purchase):.0f}元，不买"
    elif capped_by_daily_limit:
        reason = f"超过实操日限额{float(limit):.0f}元，已截断"
    else:
        reason = "申购状态可买，按建议金额执行"
    return {
        "buy_amount": float(buy_amount),
        "execution_reason": reason,
        "is_purchasable": buy_amount > 0,
        "blocked_by_purchase_status": False,
        "blocked_by_min_purchase": blocked_by_min_purchase,
        "capped_by_daily_limit": capped_by_daily_limit,
    }


def cap_amount_by_purchase_limit(amount: float, purchase_status: dict[str, object] | None) -> float:
    return float(purchase_execution_status(amount, purchase_status)["buy_amount"])


def cap_latest_amount_by_purchase_limit(amounts: pd.Series, purchase_status: dict[str, object] | None) -> pd.Series:
    out = pd.to_numeric(amounts, errors="coerce").copy()
    if out.empty or not purchase_status:
        return out
    out.iloc[-1] = cap_amount_by_purchase_limit(float(out.iloc[-1]), purchase_status)
    return out


def build_anti_smile_guard(scored_df: pd.DataFrame, cfg: BacktestConfig) -> pd.DataFrame:
    """识别仍在下跌通道里的左侧补仓风险，所有信号按执行滞后处理。"""
    idx = scored_df.index
    out = pd.DataFrame(
        {
            "anti_smile_guard_active": pd.Series(False, index=idx),
            "anti_smile_guard_reason": pd.Series("", index=idx),
        }
    )
    if not cfg.anti_smile_guard or scored_df.empty:
        return out

    lag_days = max(int(cfg.signal_lag_days), int(cfg.fund_nav_signal_lag_days))

    def shifted(col: str, default: float = np.nan) -> pd.Series:
        if col not in scored_df.columns:
            return pd.Series(default, index=idx, dtype=float)
        return pd.to_numeric(scored_df[col], errors="coerce").shift(lag_days)

    fund_drawdown = shifted("drawdown")
    fund_m60 = shifted("momentum_60d")
    fund_m120 = shifted("momentum_120d")
    trend_score = shifted("trend_score", 50.0).fillna(50.0)
    market_drawdown = shifted("market_drawdown_252")
    market_ma200_deviation = shifted("market_ma200_deviation")
    market_m60 = shifted("market_momentum_60d")
    market_m120 = shifted("market_momentum_120d")
    nasdaq_drawdown = shifted("nasdaq_proxy_drawdown_252")
    nasdaq_m60 = shifted("nasdaq_proxy_momentum_60d")

    drawdown_threshold = min(float(cfg.anti_smile_min_drawdown), -0.01)
    trend_threshold = float(cfg.anti_smile_trend_threshold)
    resume_trend = float(cfg.anti_smile_resume_trend)

    fund_underwater = fund_drawdown.le(drawdown_threshold)
    market_underwater = market_drawdown.le(drawdown_threshold) | nasdaq_drawdown.le(drawdown_threshold)
    fund_downtrend = fund_m60.lt(0) & fund_m120.lt(0)
    market_downtrend = (
        (market_ma200_deviation.lt(0) & market_m60.lt(0))
        | (market_m60.lt(0) & market_m120.lt(0))
        | nasdaq_m60.lt(0)
    )
    trend_weak = trend_score.lt(trend_threshold)
    rebound_confirmed = trend_score.ge(resume_trend) & (
        fund_m60.ge(0) | market_m60.ge(0) | nasdaq_m60.ge(0) | market_ma200_deviation.ge(0)
    )
    active = (fund_underwater | market_underwater) & (fund_downtrend | market_downtrend | trend_weak) & ~rebound_confirmed

    reasons: list[str] = []
    for i in idx:
        if not bool(active.loc[i]):
            reasons.append("")
            continue
        parts = []
        if pd.notna(fund_drawdown.loc[i]) and float(fund_drawdown.loc[i]) <= drawdown_threshold:
            parts.append(f"基金回撤{float(fund_drawdown.loc[i]):.2%}")
        if bool(fund_downtrend.loc[i]):
            parts.append("基金60/120日动量未转正")
        if bool(trend_weak.loc[i]):
            parts.append(f"市场趋势分{float(trend_score.loc[i]):.1f}低于{trend_threshold:.1f}")
        if pd.notna(market_ma200_deviation.loc[i]) and float(market_ma200_deviation.loc[i]) < 0:
            parts.append(f"市场低于200日线{float(market_ma200_deviation.loc[i]):.2%}")
        if pd.notna(nasdaq_m60.loc[i]) and float(nasdaq_m60.loc[i]) < 0:
            parts.append(f"纳指代理60日动量{float(nasdaq_m60.loc[i]):.2%}")
        reasons.append("；".join(parts) if parts else "下跌通道未确认企稳")

    out["anti_smile_guard_active"] = active.fillna(False).astype(bool).to_numpy()
    out["anti_smile_guard_reason"] = reasons
    return out


def pause_dynamic_amounts(
    execution_score: pd.Series,
    cfg: BacktestConfig,
    anti_smile_guard_active: pd.Series | None = None,
    anti_smile_guard_reason: pd.Series | None = None,
) -> pd.DataFrame:
    """低评分连续确认后暂停；可叠加防左侧微笑曲线风控。"""
    scores = pd.to_numeric(execution_score, errors="coerce").fillna(50.0)
    if anti_smile_guard_active is None:
        guard_active = pd.Series(False, index=scores.index)
    else:
        guard_active = pd.Series(anti_smile_guard_active, index=scores.index).fillna(False).astype(bool)
    if anti_smile_guard_reason is None:
        guard_reason = pd.Series("", index=scores.index)
    else:
        guard_reason = pd.Series(anti_smile_guard_reason, index=scores.index).fillna("").astype(str)

    paused = False
    low_count = 0
    amounts = []
    states = []
    reasons = []

    for idx, score in scores.items():
        score_value = float(score)
        if score_value < cfg.pause_threshold:
            low_count += 1
        else:
            low_count = 0

        if low_count >= cfg.pause_confirm_days:
            paused = True

        if paused and score_value >= cfg.resume_threshold:
            paused = False
            low_count = 0

        if paused:
            amount = 0.0
            state = "暂停"
            if low_count > 0:
                reason = f"执行评分连续{low_count}天低于{cfg.pause_threshold:.1f}"
            else:
                reason = f"暂停中，等待执行评分恢复到{cfg.resume_threshold:.1f}"
        elif bool(guard_active.loc[idx]):
            if str(cfg.anti_smile_action).lower() == "pause":
                amount = 0.0
                state = "防微笑暂停"
            else:
                amount = cfg.min_dynamic_amount
                state = "防微笑最低额"
            reason = str(guard_reason.loc[idx]) or "下跌通道未确认企稳"
        elif score_value < cfg.normal_threshold:
            amount = cfg.min_dynamic_amount
            state = "最低额"
            reason = f"执行评分低于恢复正常阈值{cfg.normal_threshold:.1f}"
        else:
            amount = score_to_amount(score_value, cfg.min_dynamic_amount, cfg.max_dynamic_amount)
            state = "正常动态"
            reason = "执行评分达到正常动态区间"

        amounts.append(amount)
        states.append(state)
        reasons.append(reason)

    return pd.DataFrame({"amount": amounts, "pause_state": states, "pause_reason": reasons}, index=execution_score.index)


def xirr(cashflows: Iterable[tuple[pd.Timestamp, float]], guess: float = 0.1) -> float:
    """计算不规则现金流年化收益率；失败时返回 NaN。投入为负，期末市值为正。"""
    flows = [(pd.to_datetime(d), float(v)) for d, v in cashflows if abs(float(v)) > 1e-12]
    if len(flows) < 2:
        return float("nan")
    if not (any(v < 0 for _, v in flows) and any(v > 0 for _, v in flows)):
        return float("nan")
    start = flows[0][0]

    def npv(rate: float) -> float:
        total = 0.0
        for date, value in flows:
            years = (date - start).days / 365.0
            total += value / ((1 + rate) ** years)
        return total

    for guess_value in (guess, 0.0, 0.1, -0.2, 0.5):
        rate = guess_value
        for _ in range(80):
            if rate <= -0.9999:
                rate = -0.9999
            f = npv(rate)
            derivative = 0.0
            for date, value in flows:
                years = (date - start).days / 365.0
                if years == 0:
                    continue
                derivative += -years * value / ((1 + rate) ** (years + 1))
            if abs(derivative) < 1e-12:
                break
            new_rate = rate - f / derivative
            if not np.isfinite(new_rate) or new_rate <= -0.9999:
                break
            if abs(new_rate - rate) < 1e-8:
                return float(new_rate)
            rate = new_rate

    grid = np.r_[-0.9999, np.linspace(-0.95, 2.0, 240), np.linspace(2.1, 10.0, 120)]
    values = np.array([npv(rate) for rate in grid], dtype=float)
    for left, right, f_left, f_right in zip(grid[:-1], grid[1:], values[:-1], values[1:]):
        if not (np.isfinite(f_left) and np.isfinite(f_right)):
            continue
        if abs(f_left) < 1e-8:
            return float(left)
        if f_left * f_right > 0:
            continue
        lo, hi = float(left), float(right)
        for _ in range(100):
            mid = (lo + hi) / 2
            f_mid = npv(mid)
            if abs(f_mid) < 1e-8 or abs(hi - lo) < 1e-8:
                return float(mid)
            if f_left * f_mid <= 0:
                hi = mid
                f_right = f_mid
            else:
                lo = mid
                f_left = f_mid
        return float((lo + hi) / 2)
    return float("nan")


def max_drawdown(values: pd.Series) -> float:
    high = values.cummax()
    dd = values / high - 1
    return float(dd.min())


def annualized_return(total_return: float, start: pd.Timestamp, end: pd.Timestamp) -> float:
    years = (pd.to_datetime(end) - pd.to_datetime(start)).days / 365.0
    if years <= 0 or not np.isfinite(total_return) or total_return <= -1:
        return float("nan")
    return float((1 + total_return) ** (1 / years) - 1)


def annualized_volatility(returns: pd.Series) -> float:
    valid = returns.replace([np.inf, -np.inf], np.nan).dropna()
    if len(valid) < 2:
        return float("nan")
    return float(valid.std(ddof=1) * math.sqrt(252))


def sharpe_ratio(returns: pd.Series, risk_free_rate: float = 0.0) -> float:
    vol = annualized_volatility(returns)
    if not np.isfinite(vol) or vol <= 0:
        return float("nan")
    valid = returns.replace([np.inf, -np.inf], np.nan).dropna()
    annual_return = float(valid.mean() * 252)
    return float((annual_return - risk_free_rate) / vol)


def performance_metrics(
    daily: pd.DataFrame,
    nav_returns: pd.Series,
    cfg: BacktestConfig,
    benchmark_budget: float | None = None,
) -> dict:
    """汇总定投资金流和不受新增投入扭曲的组合收益指标。"""
    total_invested = float(daily["invested"].iloc[-1])
    final_value = float(daily["market_value"].iloc[-1])
    total_return = final_value / total_invested - 1 if total_invested else float("nan")

    flows = [(row.date, -row.cash_flow) for row in daily.itertuples(index=False) if row.cash_flow > 0]
    flows.append((daily["date"].iloc[-1], final_value))

    portfolio_returns = daily["portfolio_return"]
    twr_curve = (1 + portfolio_returns.fillna(0.0)).cumprod()
    twr_total_return = float(twr_curve.iloc[-1] - 1) if not twr_curve.empty else float("nan")
    twr_max_dd = max_drawdown(twr_curve)
    ann_return = annualized_return(twr_total_return, daily["date"].iloc[0], daily["date"].iloc[-1])
    ann_vol = annualized_volatility(portfolio_returns)
    sharpe = sharpe_ratio(portfolio_returns, cfg.risk_free_rate)
    calmar = ann_return / abs(twr_max_dd) if np.isfinite(ann_return) and twr_max_dd < 0 else float("nan")
    win_rate = float((portfolio_returns.dropna() > 0).mean()) if portfolio_returns.notna().sum() else float("nan")
    nav_total_return = float((1 + nav_returns.fillna(0.0)).prod() - 1)
    nav_max_dd = max_drawdown((1 + nav_returns.fillna(0.0)).cumprod())

    summary = {
        "投入本金": round(total_invested, 2),
        "期末市值": round(final_value, 2),
        "总收益率": total_return,
        "XIRR": xirr(flows),
        "时间加权收益率": twr_total_return,
        "年化收益率": ann_return,
        "年化波动率": ann_vol,
        "Sharpe": sharpe,
        "最大回撤": twr_max_dd,
        "Calmar": calmar,
        "胜率": win_rate,
        "标的同期收益率": nav_total_return,
        "标的最大回撤": nav_max_dd,
        "基金回撤窗口": cfg.drawdown_window,
        "平均每日投入": round(float(daily["amount"].mean()), 2),
        "最大单日投入": round(float(daily["amount"].max()), 2),
        "投入天数": int((daily["amount"] > 0).sum()),
        "换手/现金流强度": float(daily["cash_flow"].sum() / final_value) if final_value else float("nan"),
        "平均仓位": 1.0,
        "信号滞后天数": cfg.signal_lag_days,
        "美股市场数据滞后天数": cfg.us_market_data_lag_days,
        "汇率数据滞后天数": cfg.fx_data_lag_days,
        "本地数据滞后天数": cfg.local_data_lag_days,
        "宏观数据滞后天数": cfg.macro_data_lag_days,
        "Shiller估值滞后天数": cfg.shiller_data_lag_days,
        "基金净值信号滞后天数": cfg.fund_nav_signal_lag_days,
    }
    if benchmark_budget and benchmark_budget > 0:
        utilization = total_invested / float(benchmark_budget)
        summary["预算使用率"] = utilization
        summary["资金利用率"] = utilization
        summary["平均仓位"] = utilization
    else:
        summary["资金利用率"] = np.nan
    return summary


def build_execution_score(scored_df: pd.DataFrame, cfg: BacktestConfig) -> pd.Series:
    lag_days = max(int(cfg.signal_lag_days), int(cfg.fund_nav_signal_lag_days))
    return scored_df["score"].shift(lag_days).fillna(50.0)


def build_risk_alerts(scored_df: pd.DataFrame, cfg: BacktestConfig, purchase_status: dict[str, object] | None = None) -> pd.DataFrame:
    if scored_df.empty:
        return pd.DataFrame()
    latest_date = pd.to_datetime(scored_df["date"].iloc[-1])
    start_date = latest_date - pd.Timedelta(days=max(1, int(cfg.alert_lookback_days)))
    recent = scored_df[pd.to_datetime(scored_df["date"]) >= start_date].copy()
    if recent.empty:
        recent = scored_df.tail(max(1, int(cfg.alert_max_rows))).copy()

    alerts = []
    for row in recent.itertuples(index=False):
        reasons = []
        fund_dd = pd.to_numeric(pd.Series([getattr(row, "drawdown", np.nan)]), errors="coerce").iloc[0]
        sp500_dd = pd.to_numeric(pd.Series([getattr(row, "market_drawdown_252", np.nan)]), errors="coerce").iloc[0]
        nasdaq_dd = pd.to_numeric(pd.Series([getattr(row, "nasdaq_proxy_drawdown_252", np.nan)]), errors="coerce").iloc[0]
        if pd.notna(fund_dd) and float(fund_dd) <= cfg.fund_drawdown_alert:
            reasons.append(f"基金{cfg.drawdown_window}日回撤{fund_dd:.2%}")
        if pd.notna(sp500_dd) and float(sp500_dd) <= cfg.sp500_drawdown_alert:
            reasons.append(f"标普回撤{sp500_dd:.2%}")
        if pd.notna(nasdaq_dd) and float(nasdaq_dd) <= cfg.nasdaq_drawdown_alert:
            reasons.append(f"纳指代理回撤{nasdaq_dd:.2%}")
        if not reasons:
            continue

        execution_score = float(pd.to_numeric(pd.Series([getattr(row, "execution_score", np.nan)]), errors="coerce").fillna(50.0).iloc[0])
        model_amount = score_to_amount(execution_score, cfg.min_dynamic_amount, cfg.max_dynamic_amount)
        amount = cap_amount_by_purchase_limit(model_amount, purchase_status)
        alerts.append(
            {
                "date": getattr(row, "date"),
                "alert_reasons": "；".join(reasons),
                "nav": getattr(row, "nav", np.nan),
                "fund_drawdown": fund_dd,
                "fund_drawdown_window": cfg.drawdown_window,
                "fund_all_time_drawdown": getattr(row, "all_time_drawdown", np.nan),
                "sp500_close": getattr(row, "sp500_close", np.nan),
                "sp500_drawdown_252": sp500_dd,
                "nasdaq_proxy": "QQQ",
                "nasdaq_proxy_close": getattr(row, "nasdaq_proxy_close", np.nan),
                "nasdaq_proxy_drawdown_252": nasdaq_dd,
                "usdcny": getattr(row, "usdcny", np.nan),
                "score": getattr(row, "score", np.nan),
                "execution_score": execution_score,
                "model_amount": model_amount,
                "suggested_amount": amount,
                "pause_state": getattr(row, "pause_state", ""),
                "pause_reason": getattr(row, "pause_reason", ""),
                "anti_smile_guard_active": getattr(row, "anti_smile_guard_active", False),
                "anti_smile_guard_reason": getattr(row, "anti_smile_guard_reason", ""),
            }
        )

    out = pd.DataFrame(alerts)
    if out.empty:
        return out
    return out.tail(max(1, int(cfg.alert_max_rows))).reset_index(drop=True)


def run_strategy(df: pd.DataFrame, spec: StrategySpec, cfg: BacktestConfig) -> tuple[dict, pd.DataFrame]:
    """执行单个定投策略。"""
    daily = df[["date", "nav", "score"]].copy()
    daily["nav_return"] = daily["nav"].pct_change(fill_method=None)
    if "execution_score" in df.columns:
        daily["execution_score"] = pd.to_numeric(df["execution_score"], errors="coerce").fillna(50.0).to_numpy()
    else:
        daily["execution_score"] = build_execution_score(daily, cfg)

    if spec.mode == "fixed":
        daily["amount"] = float(spec.fixed_amount or cfg.fixed_amount)
    elif spec.mode == "dynamic":
        daily["amount"] = daily["execution_score"].map(
            lambda s: score_to_amount(s, cfg.min_dynamic_amount, cfg.max_dynamic_amount)
        )
    elif spec.mode == "pause_dynamic":
        if "pause_dynamic_amount" in df.columns:
            daily["amount"] = pd.to_numeric(df["pause_dynamic_amount"], errors="coerce").fillna(0.0).to_numpy()
            daily["pause_state"] = df.get("pause_state", pd.Series("未知", index=df.index)).to_numpy()
            daily["pause_reason"] = df.get("pause_reason", pd.Series("", index=df.index)).to_numpy()
        else:
            anti_smile_guard = build_anti_smile_guard(df, cfg)
            pause_plan = pause_dynamic_amounts(
                daily["execution_score"],
                cfg,
                anti_smile_guard["anti_smile_guard_active"],
                anti_smile_guard["anti_smile_guard_reason"],
            )
            daily["amount"] = pause_plan["amount"].to_numpy()
            daily["pause_state"] = pause_plan["pause_state"].to_numpy()
            daily["pause_reason"] = pause_plan["pause_reason"].to_numpy()
    else:
        raise ValueError(f"未知策略模式: {spec.mode}")

    if spec.daily_cap is not None:
        daily["amount"] = daily["amount"].clip(upper=float(spec.daily_cap))

    cash_budget = pd.to_numeric(pd.Series([cfg.cash_budget]), errors="coerce").iloc[0]
    if pd.notna(cash_budget) and float(cash_budget) > 0:
        remaining_budget = float(cash_budget)
        capped_amounts: list[float] = []
        budget_remaining: list[float] = []
        for amount in pd.to_numeric(daily["amount"], errors="coerce").fillna(0.0):
            available_amount = remaining_budget / (1.0 + float(cfg.fee_rate)) if cfg.fee_rate > 0 else remaining_budget
            buy_amount = float(min(max(float(amount), 0.0), max(available_amount, 0.0)))
            fee_amount = buy_amount * float(cfg.fee_rate)
            remaining_budget = max(remaining_budget - buy_amount - fee_amount, 0.0)
            capped_amounts.append(buy_amount)
            budget_remaining.append(remaining_budget)
        daily["amount"] = capped_amounts
        daily["budget_remaining"] = budget_remaining

    daily["fee"] = daily["amount"] * cfg.fee_rate
    daily["cash_flow"] = daily["amount"] + daily["fee"]
    daily["shares_bought"] = daily["amount"] / daily["nav"]
    daily["total_shares"] = daily["shares_bought"].cumsum()
    daily["invested"] = daily["cash_flow"].cumsum()
    daily["market_value"] = daily["total_shares"] * daily["nav"]
    daily["profit"] = daily["market_value"] - daily["invested"]
    daily["return_pct"] = daily["market_value"] / daily["invested"] - 1
    previous_value = daily["market_value"].shift(1)
    previous_nav = daily["nav"].shift(1)
    start_value = previous_value.fillna(0.0)
    end_value_before_flow = start_value * (daily["nav"] / previous_nav)
    daily["portfolio_return"] = np.where(
        start_value > 0,
        (end_value_before_flow - start_value) / start_value,
        np.nan,
    )

    if pd.notna(cash_budget) and float(cash_budget) > 0:
        benchmark_budget = float(cash_budget)
    else:
        benchmark_daily_budget = spec.daily_cap if spec.daily_cap is not None else cfg.max_dynamic_amount
        benchmark_budget = float(len(daily) * benchmark_daily_budget)
    summary = performance_metrics(
        daily,
        daily["nav_return"],
        cfg,
        benchmark_budget=benchmark_budget,
    )
    summary["策略"] = spec.name
    return summary, daily


def run_backtest(scored_df: pd.DataFrame, cfg: BacktestConfig) -> tuple[pd.DataFrame, pd.DataFrame]:
    execution_score = (
        scored_df["execution_score"]
        if "execution_score" in scored_df.columns
        else build_execution_score(scored_df, cfg)
    )
    dynamic_amount = execution_score.map(
        lambda s: score_to_amount(s, cfg.min_dynamic_amount, cfg.max_dynamic_amount)
    )
    equivalent_fixed_amount = float(dynamic_amount.mean())
    strategies = [
        StrategySpec(name=f"固定{cfg.fixed_amount:.0f}", mode="fixed", fixed_amount=cfg.fixed_amount),
        StrategySpec(name=f"等预算固定{equivalent_fixed_amount:.2f}", mode="fixed", fixed_amount=equivalent_fixed_amount),
        StrategySpec(name="QDII保守动态10-20", mode="dynamic"),
        StrategySpec(name="QDII低分暂停动态", mode="pause_dynamic"),
    ]

    summaries = []
    daily_parts = []
    for spec in strategies:
        summary, daily = run_strategy(scored_df, spec, cfg)
        summaries.append(summary)
        daily["strategy"] = spec.name
        daily_parts.append(daily)

    summary_df = pd.DataFrame(summaries)
    dynamic_budget = float(summary_df.loc[summary_df["策略"] == "QDII保守动态10-20", "投入本金"].iloc[0])
    summary_df["相对动态预算"] = summary_df["投入本金"] / dynamic_budget if dynamic_budget else np.nan
    benchmark_return = pd.to_numeric(summary_df["标的同期收益率"], errors="coerce").iloc[0]
    summary_df["相对标的收益率"] = pd.to_numeric(summary_df["总收益率"], errors="coerce") - benchmark_return
    summary_df["收益风险比"] = pd.to_numeric(summary_df["Calmar"], errors="coerce")
    summary_df["是否主策略"] = summary_df["策略"].eq(primary_strategy_name(cfg))
    daily_df = pd.concat(daily_parts, ignore_index=True)
    return summary_df, daily_df


def primary_strategy_name(cfg: BacktestConfig) -> str:
    if str(cfg.primary_strategy).lower() in ("pause", "pause_dynamic", "low_score_pause"):
        return "QDII低分暂停动态"
    return "QDII保守动态10-20"


def parse_int_list(value: str | None, default: Iterable[int]) -> tuple[int, ...]:
    if value is None:
        return tuple(int(v) for v in default)
    items = []
    for part in str(value).split(","):
        part = part.strip()
        if not part:
            continue
        items.append(int(part))
    return tuple(dict.fromkeys(items)) or tuple(int(v) for v in default)


def parse_float_list(value: str | None, default: Iterable[float]) -> tuple[float, ...]:
    if value is None:
        return tuple(float(v) for v in default)
    items = []
    for part in str(value).split(","):
        part = part.strip()
        if not part:
            continue
        items.append(float(part))
    return tuple(dict.fromkeys(items)) or tuple(float(v) for v in default)


def validate_optimization_grid(
    rolling_windows: Iterable[int],
    drawdown_windows: Iterable[int],
    signal_lags: Iterable[int],
    pause_thresholds: Iterable[float],
    pause_confirm_days: Iterable[int],
) -> tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...], tuple[float, ...], tuple[int, ...]]:
    rolling = tuple(
        sorted({int(v) for v in rolling_windows if OPT_ROLLING_WINDOW_RANGE[0] <= int(v) <= OPT_ROLLING_WINDOW_RANGE[1]})
    )
    drawdown = tuple(
        sorted({int(v) for v in drawdown_windows if OPT_DRAWDOWN_WINDOW_RANGE[0] <= int(v) <= OPT_DRAWDOWN_WINDOW_RANGE[1]})
    )
    lags = tuple(sorted({int(v) for v in signal_lags if 1 <= int(v) <= 3}))
    thresholds = tuple(
        sorted({float(v) for v in pause_thresholds if OPT_PAUSE_THRESHOLD_RANGE[0] <= float(v) <= OPT_PAUSE_THRESHOLD_RANGE[1]})
    )
    confirm_days = tuple(sorted({int(v) for v in pause_confirm_days if 2 <= int(v) <= 5}))
    if not rolling or not drawdown or not lags or not thresholds or not confirm_days:
        raise ValueError("寻优网格为空，请检查窗口、滞后或暂停阈值参数是否过于极端")
    return rolling, drawdown, lags, thresholds, confirm_days


def conservative_parameter_grid(
    base_fund_nav_signal_lag_days: int = DEFAULT_FUND_NAV_SIGNAL_LAG_DAYS,
    rolling_windows: Iterable[int] = CONSERVATIVE_OPT_ROLLING_WINDOWS,
    drawdown_windows: Iterable[int] = CONSERVATIVE_OPT_DRAWDOWN_WINDOWS,
    signal_lags: Iterable[int] = CONSERVATIVE_OPT_SIGNAL_LAGS,
    pause_thresholds: Iterable[float] = CONSERVATIVE_OPT_PAUSE_THRESHOLDS,
    pause_confirm_days: Iterable[int] = CONSERVATIVE_OPT_PAUSE_CONFIRM_DAYS,
) -> list[dict[str, float | int]]:
    """生成保守寻优网格，避免极端窗口、零滞后和过宽金额区间。"""
    rolling_windows, drawdown_windows, signal_lags, pause_thresholds, pause_confirm_days = validate_optimization_grid(
        rolling_windows,
        drawdown_windows,
        signal_lags,
        pause_thresholds,
        pause_confirm_days,
    )
    combos = []
    for rolling_window, drawdown_window, signal_lag, pause_threshold, confirm_days in product(
        rolling_windows,
        drawdown_windows,
        signal_lags,
        pause_thresholds,
        pause_confirm_days,
    ):
        if drawdown_window > rolling_window:
            continue
        combos.append(
            {
                "rolling_percentile_window": int(rolling_window),
                "drawdown_window": int(drawdown_window),
                "signal_lag_days": int(signal_lag),
                "fund_nav_signal_lag_days": int(max(signal_lag, base_fund_nav_signal_lag_days)),
                "pause_threshold": float(pause_threshold),
                "pause_confirm_days": int(confirm_days),
                "resume_threshold": float(pause_threshold + 5.0),
                "normal_threshold": float(pause_threshold + 10.0),
            }
        )
    return combos


def prepare_scored_for_config(nav_with_market: pd.DataFrame, cfg: BacktestConfig) -> pd.DataFrame:
    indicators = compute_indicators(nav_with_market, cfg.rolling_percentile_window, cfg.drawdown_window)
    scored = compute_score(indicators)
    scored["execution_score"] = build_execution_score(scored, cfg)
    anti_smile_guard = build_anti_smile_guard(scored, cfg)
    scored["anti_smile_guard_active"] = anti_smile_guard["anti_smile_guard_active"].to_numpy()
    scored["anti_smile_guard_reason"] = anti_smile_guard["anti_smile_guard_reason"].to_numpy()
    pause_plan = pause_dynamic_amounts(
        scored["execution_score"],
        cfg,
        scored["anti_smile_guard_active"],
        scored["anti_smile_guard_reason"],
    )
    scored["pause_dynamic_amount"] = pause_plan["amount"].to_numpy()
    scored["pause_state"] = pause_plan["pause_state"].to_numpy()
    scored["pause_reason"] = pause_plan["pause_reason"].to_numpy()
    return scored


def split_train_validation(df: pd.DataFrame, train_ratio: float = 0.60) -> tuple[pd.DataFrame, pd.DataFrame]:
    if df.empty:
        raise ValueError("没有可用于寻优的数据")
    train_ratio = min(max(float(train_ratio), 0.50), 0.75)
    split_idx = int(len(df) * float(train_ratio))
    split_idx = min(max(split_idx, 120), len(df) - 60)
    if split_idx <= 0 or split_idx >= len(df):
        raise ValueError("数据长度不足，无法做训练/验证切分")
    return df.iloc[:split_idx].reset_index(drop=True), df.iloc[split_idx:].reset_index(drop=True)


def split_train_validation_holdout(
    df: pd.DataFrame,
    train_ratio: float = 0.60,
    holdout_ratio: float = 0.20,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    if df.empty:
        raise ValueError("没有可用于寻优的数据")
    n_rows = len(df)
    min_train = 120 if n_rows >= 240 else max(30, int(n_rows * 0.45))
    min_validation = 60 if n_rows >= 240 else max(20, int(n_rows * 0.20))
    min_holdout = 60 if n_rows >= 240 else max(20, int(n_rows * 0.20))
    if n_rows < min_train + min_validation + min_holdout:
        raise ValueError("数据长度不足，无法做训练/验证/未参与寻优切分")

    train_ratio = min(max(float(train_ratio), 0.45), 0.70)
    holdout_ratio = min(max(float(holdout_ratio), 0.10), 0.30)
    max_holdout = n_rows - min_train - min_validation
    holdout_len = min(max(int(n_rows * holdout_ratio), min_holdout), max_holdout)
    max_train = n_rows - holdout_len - min_validation
    train_len = min(max(int(n_rows * train_ratio), min_train), max_train)
    validation_len = n_rows - train_len - holdout_len
    if train_len <= 0 or validation_len <= 0 or holdout_len <= 0:
        raise ValueError("数据长度不足，无法做训练/验证/未参与寻优切分")

    train_df = df.iloc[:train_len].reset_index(drop=True)
    validation_df = df.iloc[train_len: train_len + validation_len].reset_index(drop=True)
    holdout_df = df.iloc[train_len + validation_len:].reset_index(drop=True)
    return train_df, validation_df, holdout_df


def extract_strategy_summary(summary_df: pd.DataFrame, strategy_name: str) -> dict[str, object]:
    matched = summary_df[summary_df["策略"].eq(strategy_name)]
    if matched.empty:
        raise ValueError(f"寻优结果缺少策略: {strategy_name}")
    return matched.iloc[0].to_dict()


def optimization_objective(summary: dict[str, object], mode: str = "balanced") -> float:
    xirr_value = pd.to_numeric(pd.Series([summary.get("XIRR")]), errors="coerce").iloc[0]
    total_return = pd.to_numeric(pd.Series([summary.get("总收益率")]), errors="coerce").iloc[0]
    relative_return = pd.to_numeric(pd.Series([summary.get("相对标的收益率")]), errors="coerce").iloc[0]
    max_dd = pd.to_numeric(pd.Series([summary.get("最大回撤")]), errors="coerce").iloc[0]
    sharpe = pd.to_numeric(pd.Series([summary.get("Sharpe")]), errors="coerce").iloc[0]
    calmar = pd.to_numeric(pd.Series([summary.get("Calmar")]), errors="coerce").iloc[0]
    budget_use = pd.to_numeric(pd.Series([summary.get("资金利用率")]), errors="coerce").iloc[0]
    if pd.isna(xirr_value):
        xirr_value = -1.0
    if pd.isna(total_return):
        total_return = -1.0
    if pd.isna(relative_return):
        relative_return = -1.0
    if pd.isna(max_dd):
        max_dd = -1.0
    if pd.isna(sharpe):
        sharpe = 0.0
    if pd.isna(calmar):
        calmar = 0.0
    if pd.isna(budget_use):
        budget_use = 1.0
    if mode == "stable":
        # 辅仓稳健目标：少暴露、少回撤，不用高资金使用率硬换 XIRR。
        return float(
            0.22 * float(xirr_value)
            + 0.22 * float(calmar)
            + 0.18 * float(sharpe)
            + 0.18 * float(total_return)
            + 0.12 * float(relative_return)
            - 0.35 * abs(min(float(max_dd), 0.0))
            - 0.30 * max(0.0, float(budget_use) - 0.35)
            - 0.08 * max(0.0, 0.12 - float(budget_use))
        )
    # 保守均衡目标：收益风险比优先，惩罚深回撤和过低投入，避免只靠少买得到高 XIRR。
    return float(
        0.40 * float(xirr_value)
        + 0.30 * float(calmar)
        + 0.15 * float(sharpe)
        - 0.25 * abs(min(float(max_dd), 0.0))
        - 0.10 * max(0.0, 0.50 - float(budget_use))
    )


def run_parameter_optimization(
    nav_with_market: pd.DataFrame,
    cfg: BacktestConfig,
    train_ratio: float = 0.60,
    holdout_ratio: float = 0.20,
    rolling_windows: Iterable[int] = CONSERVATIVE_OPT_ROLLING_WINDOWS,
    drawdown_windows: Iterable[int] = CONSERVATIVE_OPT_DRAWDOWN_WINDOWS,
    signal_lags: Iterable[int] = CONSERVATIVE_OPT_SIGNAL_LAGS,
    pause_thresholds: Iterable[float] = CONSERVATIVE_OPT_PAUSE_THRESHOLDS,
    pause_confirm_days: Iterable[int] = CONSERVATIVE_OPT_PAUSE_CONFIRM_DAYS,
) -> pd.DataFrame:
    rows = []
    strategy_name = primary_strategy_name(cfg)
    for params in conservative_parameter_grid(
        cfg.fund_nav_signal_lag_days,
        rolling_windows=rolling_windows,
        drawdown_windows=drawdown_windows,
        signal_lags=signal_lags,
        pause_thresholds=pause_thresholds,
        pause_confirm_days=pause_confirm_days,
    ):
        opt_cfg = replace(cfg, **params)
        scored = prepare_scored_for_config(nav_with_market, opt_cfg)
        scored = filter_date_range(scored, cfg.start, cfg.end)
        train_df, validation_df, holdout_df = split_train_validation_holdout(
            scored,
            train_ratio=train_ratio,
            holdout_ratio=holdout_ratio,
        )
        train_summary, _ = run_backtest(train_df, opt_cfg)
        validation_summary, _ = run_backtest(validation_df, opt_cfg)
        holdout_summary, _ = run_backtest(holdout_df, opt_cfg)
        train_primary = extract_strategy_summary(train_summary, strategy_name)
        validation_primary = extract_strategy_summary(validation_summary, strategy_name)
        validation_dynamic = extract_strategy_summary(validation_summary, "QDII保守动态10-20")
        validation_pause = extract_strategy_summary(validation_summary, "QDII低分暂停动态")
        holdout_primary = extract_strategy_summary(holdout_summary, strategy_name)
        holdout_dynamic = extract_strategy_summary(holdout_summary, "QDII保守动态10-20")
        holdout_pause = extract_strategy_summary(holdout_summary, "QDII低分暂停动态")
        rows.append(
            {
                **params,
                "primary_strategy": strategy_name,
                "train_start": train_df["date"].iloc[0],
                "train_end": train_df["date"].iloc[-1],
                "validation_start": validation_df["date"].iloc[0],
                "validation_end": validation_df["date"].iloc[-1],
                "holdout_start": holdout_df["date"].iloc[0],
                "holdout_end": holdout_df["date"].iloc[-1],
                "holdout_rows": len(holdout_df),
                "train_xirr": train_primary.get("XIRR", np.nan),
                "train_sharpe": train_primary.get("Sharpe", np.nan),
                "train_calmar": train_primary.get("Calmar", np.nan),
                "train_max_drawdown": train_primary.get("最大回撤", np.nan),
                "train_budget_use": train_primary.get("资金利用率", np.nan),
                "validation_xirr": validation_primary.get("XIRR", np.nan),
                "validation_total_return": validation_primary.get("总收益率", np.nan),
                "validation_relative_return": validation_primary.get("相对标的收益率", np.nan),
                "validation_sharpe": validation_primary.get("Sharpe", np.nan),
                "validation_calmar": validation_primary.get("Calmar", np.nan),
                "validation_max_drawdown": validation_primary.get("最大回撤", np.nan),
                "validation_budget_use": validation_primary.get("资金利用率", np.nan),
                "validation_avg_daily_amount": validation_primary.get("平均每日投入", np.nan),
                "validation_invested": validation_primary.get("投入本金", np.nan),
                "validation_final_value": validation_primary.get("期末市值", np.nan),
                "validation_dynamic_xirr": validation_dynamic.get("XIRR", np.nan),
                "validation_dynamic_budget_use": validation_dynamic.get("资金利用率", np.nan),
                "validation_pause_xirr": validation_pause.get("XIRR", np.nan),
                "validation_pause_budget_use": validation_pause.get("资金利用率", np.nan),
                "holdout_xirr": holdout_primary.get("XIRR", np.nan),
                "holdout_total_return": holdout_primary.get("总收益率", np.nan),
                "holdout_relative_return": holdout_primary.get("相对标的收益率", np.nan),
                "holdout_sharpe": holdout_primary.get("Sharpe", np.nan),
                "holdout_calmar": holdout_primary.get("Calmar", np.nan),
                "holdout_max_drawdown": holdout_primary.get("最大回撤", np.nan),
                "holdout_budget_use": holdout_primary.get("资金利用率", np.nan),
                "holdout_avg_daily_amount": holdout_primary.get("平均每日投入", np.nan),
                "holdout_invested": holdout_primary.get("投入本金", np.nan),
                "holdout_final_value": holdout_primary.get("期末市值", np.nan),
                "holdout_dynamic_xirr": holdout_dynamic.get("XIRR", np.nan),
                "holdout_dynamic_budget_use": holdout_dynamic.get("资金利用率", np.nan),
                "holdout_pause_xirr": holdout_pause.get("XIRR", np.nan),
                "holdout_pause_budget_use": holdout_pause.get("资金利用率", np.nan),
                "objective_mode": cfg.optimization_objective_mode,
                "objective": optimization_objective(validation_primary, cfg.optimization_objective_mode),
            }
        )
    result = pd.DataFrame(rows)
    if result.empty:
        return result
    if cfg.optimization_objective_mode == "stable":
        sort_cols = [
            "objective",
            "validation_max_drawdown",
            "validation_relative_return",
            "validation_total_return",
            "validation_budget_use",
        ]
        ascending = [False, False, False, False, True]
    else:
        sort_cols = ["objective", "validation_calmar", "validation_sharpe", "validation_budget_use", "validation_max_drawdown"]
        ascending = [False, False, False, False, False]
    return result.sort_values(sort_cols, ascending=ascending).reset_index(drop=True)


def build_holdout_comparison(
    nav_with_market: pd.DataFrame,
    base_cfg: BacktestConfig,
    optimized_cfg: BacktestConfig,
    train_ratio: float = 0.60,
    holdout_ratio: float = 0.20,
) -> tuple[pd.DataFrame, pd.Timestamp, pd.Timestamp]:
    date_frame = filter_date_range(nav_with_market[["date"]].copy(), base_cfg.start, base_cfg.end)
    _, _, holdout_dates = split_train_validation_holdout(date_frame, train_ratio=train_ratio, holdout_ratio=holdout_ratio)
    holdout_start = pd.to_datetime(holdout_dates["date"].iloc[0])
    holdout_end = pd.to_datetime(holdout_dates["date"].iloc[-1])

    rows = []
    for config_label, cfg in (("未寻优基线", base_cfg), ("验证集最优", optimized_cfg)):
        scored = prepare_scored_for_config(nav_with_market, cfg)
        scored = filter_date_range(scored, cfg.start, cfg.end)
        scored_dates = pd.to_datetime(scored["date"], errors="coerce")
        holdout_mask = (scored_dates >= holdout_start) & (scored_dates <= holdout_end)
        holdout_df = scored.loc[holdout_mask].reset_index(drop=True)
        if holdout_df.empty:
            raise ValueError(f"{config_label} 在 holdout 区间没有可回测数据")

        summary_df, _ = run_backtest(holdout_df, cfg)
        primary = extract_strategy_summary(summary_df, primary_strategy_name(cfg))
        dynamic = extract_strategy_summary(summary_df, "QDII保守动态10-20")
        pause = extract_strategy_summary(summary_df, "QDII低分暂停动态")
        rows.append(
            {
                "config_label": config_label,
                "primary_strategy": primary_strategy_name(cfg),
                "holdout_start": holdout_start,
                "holdout_end": holdout_end,
                "holdout_rows": len(holdout_df),
                "holdout_xirr": primary.get("XIRR", np.nan),
                "holdout_total_return": primary.get("总收益率", np.nan),
                "holdout_relative_return": primary.get("相对标的收益率", np.nan),
                "holdout_sharpe": primary.get("Sharpe", np.nan),
                "holdout_calmar": primary.get("Calmar", np.nan),
                "holdout_max_drawdown": primary.get("最大回撤", np.nan),
                "holdout_budget_use": primary.get("资金利用率", np.nan),
                "holdout_avg_daily_amount": primary.get("平均每日投入", np.nan),
                "holdout_invested": primary.get("投入本金", np.nan),
                "holdout_final_value": primary.get("期末市值", np.nan),
                "holdout_dynamic_xirr": dynamic.get("XIRR", np.nan),
                "holdout_dynamic_budget_use": dynamic.get("资金利用率", np.nan),
                "holdout_pause_xirr": pause.get("XIRR", np.nan),
                "holdout_pause_budget_use": pause.get("资金利用率", np.nan),
            }
        )

    return pd.DataFrame(rows), holdout_start, holdout_end


def save_holdout_comparison_results(comparison_df: pd.DataFrame, cfg: BacktestConfig) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    output_path = RESULTS_DIR / f"{cfg.output_prefix}_{cfg.fund_code}_holdout_comparison.csv"
    comparison_df.to_csv(output_path, index=False, encoding="utf-8-sig")
    return output_path


def format_holdout_comparison_for_console(comparison_df: pd.DataFrame) -> pd.DataFrame:
    out = comparison_df.copy()
    if out.empty:
        return out
    if "holdout_start" in out.columns:
        out["holdout_start"] = pd.to_datetime(out["holdout_start"], errors="coerce").dt.date
    if "holdout_end" in out.columns:
        out["holdout_end"] = pd.to_datetime(out["holdout_end"], errors="coerce").dt.date
    percent_cols = [
        "holdout_xirr",
        "holdout_total_return",
        "holdout_relative_return",
        "holdout_max_drawdown",
        "holdout_budget_use",
        "holdout_dynamic_xirr",
        "holdout_dynamic_budget_use",
        "holdout_pause_xirr",
        "holdout_pause_budget_use",
    ]
    money_cols = [
        "holdout_avg_daily_amount",
        "holdout_invested",
        "holdout_final_value",
    ]
    float_cols = ["holdout_sharpe", "holdout_calmar"]
    for col in percent_cols:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").map(lambda x: "" if pd.isna(x) else f"{x:.2%}")
    for col in money_cols:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").map(lambda x: "" if pd.isna(x) else f"{x:.2f}")
    for col in float_cols:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").map(lambda x: "" if pd.isna(x) else f"{x:.4f}")
    if "holdout_rows" in out.columns:
        out["holdout_rows"] = pd.to_numeric(out["holdout_rows"], errors="coerce").fillna(0).astype(int)
    return out


def save_optimization_results(optimization_df: pd.DataFrame, cfg: BacktestConfig) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    output_path = RESULTS_DIR / f"{cfg.output_prefix}_{cfg.fund_code}_optimization.csv"
    optimization_df.to_csv(output_path, index=False, encoding="utf-8-sig")
    return output_path


def format_optimization_for_console(optimization_df: pd.DataFrame, top_n: int = 10) -> pd.DataFrame:
    percent_cols = [
        "train_xirr",
        "train_max_drawdown",
        "train_budget_use",
        "validation_xirr",
        "validation_total_return",
        "validation_relative_return",
        "validation_max_drawdown",
        "validation_budget_use",
        "validation_dynamic_xirr",
        "validation_dynamic_budget_use",
        "validation_pause_xirr",
        "validation_pause_budget_use",
        "holdout_xirr",
        "holdout_total_return",
        "holdout_relative_return",
        "holdout_max_drawdown",
        "holdout_budget_use",
        "holdout_dynamic_xirr",
        "holdout_dynamic_budget_use",
        "holdout_pause_xirr",
        "holdout_pause_budget_use",
    ]
    display_cols = [
        "objective_mode",
        "rolling_percentile_window",
        "drawdown_window",
        "signal_lag_days",
        "pause_threshold",
        "pause_confirm_days",
        "resume_threshold",
        "normal_threshold",
        "validation_xirr",
        "validation_sharpe",
        "validation_calmar",
        "validation_max_drawdown",
        "validation_budget_use",
        "validation_avg_daily_amount",
        "validation_relative_return",
        "validation_dynamic_xirr",
        "validation_pause_xirr",
        "holdout_start",
        "holdout_end",
        "holdout_rows",
        "holdout_xirr",
        "holdout_calmar",
        "holdout_max_drawdown",
        "holdout_budget_use",
        "holdout_relative_return",
        "holdout_dynamic_xirr",
        "holdout_pause_xirr",
        "objective",
    ]
    existing_cols = [col for col in display_cols if col in optimization_df.columns]
    out = optimization_df.head(top_n)[existing_cols].copy()
    for col in percent_cols:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").map(lambda x: "" if pd.isna(x) else f"{x:.2%}")
    numeric_cols = (
        "validation_avg_daily_amount",
        "validation_sharpe",
        "validation_calmar",
        "holdout_avg_daily_amount",
        "holdout_sharpe",
        "holdout_calmar",
        "objective",
    )
    for col in numeric_cols:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").map(lambda x: "" if pd.isna(x) else f"{x:.4f}")
    if "holdout_rows" in out.columns:
        out["holdout_rows"] = pd.to_numeric(out["holdout_rows"], errors="coerce").fillna(0).astype(int)
    return out


def format_summary_for_console(summary_df: pd.DataFrame) -> pd.DataFrame:
    out = summary_df.copy()
    percent_cols = (
        "总收益率",
        "XIRR",
        "时间加权收益率",
        "年化收益率",
        "年化波动率",
        "最大回撤",
        "胜率",
        "标的同期收益率",
        "标的最大回撤",
        "预算使用率",
        "相对动态预算",
        "资金利用率",
        "相对标的收益率",
    )
    for col in percent_cols:
        if col in out.columns:
            out[col] = out[col].map(lambda x: "" if pd.isna(x) else f"{x:.2%}")
    for col in ("Sharpe", "Calmar", "换手/现金流强度", "平均仓位"):
        if col in out.columns:
            out[col] = out[col].map(lambda x: "" if pd.isna(x) else f"{x:.2f}")
    return out


def save_outputs(
    scored_df: pd.DataFrame,
    summary_df: pd.DataFrame,
    daily_df: pd.DataFrame,
    cfg: BacktestConfig,
    purchase_status: dict[str, object] | None = None,
) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    prefix = f"{cfg.output_prefix}_{cfg.fund_code}"

    summary_df.to_csv(RESULTS_DIR / f"{prefix}_summary.csv", index=False, encoding="utf-8-sig")
    daily_df.to_csv(RESULTS_DIR / f"{prefix}_daily_backtest.csv", index=False, encoding="utf-8-sig")

    suggestion_cols = [
        "date",
        "nav",
        "score",
        "execution_score",
        "score_regime",
        "score_regime_raw",
        "score_fixed_weights",
        "fund_nav_score",
        "price_position_score",
        "trend_score",
        "kline_score",
        "flow_score",
        "vix_risk_score",
        "risk_appetite_score",
        "valuation_rate_score",
        "real_rate_score",
        "currency_score",
        "dxy_cycle_score",
        "growth_relative_score",
        "market_width_score",
        "credit_spread_score",
        "fund_premium_score",
        "score_weight_fund_nav",
        "score_weight_price_position",
        "score_weight_trend",
        "score_weight_kline",
        "score_weight_flow",
        "score_weight_risk_appetite",
        "score_weight_vix_risk",
        "score_weight_credit_spread",
        "score_weight_valuation_rate",
        "score_weight_real_rate",
        "score_weight_currency",
        "score_weight_growth_relative",
        "score_weight_market_width",
        "score_weight_fund_premium",
        "value_score",
        "drawdown_score",
        "momentum_score",
        "volatility_score",
        "sp500_score",
        "vix_score",
        "drawdown",
        "drawdown_window",
        "rolling_high",
        "all_time_high",
        "all_time_drawdown",
        "sp500_close",
        "sp500_cny_close",
        "market_price_used",
        "sp500_drawdown",
        "vix_close",
        "vix_change_20d",
        "us10y_yield",
        "us10y_real_yield",
        "us10y_real_yield_change_60d",
        "hy_credit_spread",
        "hy_credit_spread_change_20d",
        "sp500_pe",
        "sp500_forward_pe",
        "sp500_cape",
        "earnings_yield_gap",
        "usdcny",
        "usdcny_momentum_60d",
        "dxy_close",
        "dxy_source",
        "dxy_momentum_60d",
        "qqq_close",
        "nasdaq_proxy_close",
        "nasdaq_proxy_drawdown_252",
        "nasdaq_proxy_momentum_20d",
        "nasdaq_proxy_momentum_60d",
        "nasdaq_proxy_momentum_120d",
        "qqq_spy_ratio",
        "qqq_spy_ratio_spread",
        "qqq_spy_ratio_momentum_60d",
        "qdii_premium_pct",
        "equal_weight_ratio",
        "equal_weight_ratio_spread",
        "equal_weight_ratio_momentum_60d",
        "sp500_above_50dma_pct",
        "sp500_above_200dma_pct",
        "sp500_advance_decline_line",
        "sp500_ad_line_spread",
        "sp500_ad_line_momentum_60d",
        "sp500_new_highs_new_lows",
        "sp500_nhnl_zscore_60d",
        "market_drawdown_252",
        "market_ma200_deviation",
        "market_ma50_ma200_spread",
        "market_percentile_score",
        "market_momentum_20d",
        "market_momentum_60d",
        "market_momentum_120d",
        "rsi14",
        "bollinger_percent_b",
        "atr14_ratio",
        "market_volume",
        "volume_zscore_20d",
        "obv_momentum_20d",
        "mfi14",
        "cmf20",
        "momentum_20d",
        "momentum_60d",
        "momentum_120d",
        "volatility_20d",
        "volatility_60d",
        "sp500_momentum_20d",
        "sp500_momentum_60d",
        "sp500_momentum_120d",
        "anti_smile_guard_active",
        "anti_smile_guard_reason",
        "pause_dynamic_amount",
        "pause_state",
        "pause_reason",
    ]
    existing_cols = [col for col in suggestion_cols if col in scored_df.columns]
    suggestion = scored_df[existing_cols].copy()
    if "execution_score" in scored_df.columns:
        suggestion["执行评分_滞后"] = pd.to_numeric(scored_df["execution_score"], errors="coerce").fillna(50.0).to_numpy()
    else:
        suggestion["执行评分_滞后"] = build_execution_score(scored_df, cfg)
    suggestion["模型建议金额_QDII保守10_20"] = suggestion["执行评分_滞后"].map(
        lambda s: score_to_amount(s, cfg.min_dynamic_amount, cfg.max_dynamic_amount)
    )
    suggestion["建议金额_QDII保守10_20"] = cap_latest_amount_by_purchase_limit(
        suggestion["模型建议金额_QDII保守10_20"],
        purchase_status,
    )
    if "pause_dynamic_amount" in scored_df.columns:
        suggestion["模型建议金额_低分暂停动态"] = pd.to_numeric(
            scored_df["pause_dynamic_amount"],
            errors="coerce",
        ).fillna(0.0).to_numpy()
        suggestion["建议金额_低分暂停动态"] = cap_latest_amount_by_purchase_limit(
            suggestion["模型建议金额_低分暂停动态"],
            purchase_status,
        )
        suggestion["暂停状态"] = scored_df.get("pause_state", pd.Series("未知", index=scored_df.index)).to_numpy()
        suggestion["暂停原因"] = scored_df.get("pause_reason", pd.Series("", index=scored_df.index)).to_numpy()
    else:
        anti_smile_guard = build_anti_smile_guard(scored_df, cfg)
        suggestion["anti_smile_guard_active"] = anti_smile_guard["anti_smile_guard_active"].to_numpy()
        suggestion["anti_smile_guard_reason"] = anti_smile_guard["anti_smile_guard_reason"].to_numpy()
        pause_plan = pause_dynamic_amounts(
            suggestion["执行评分_滞后"],
            cfg,
            anti_smile_guard["anti_smile_guard_active"],
            anti_smile_guard["anti_smile_guard_reason"],
        )
        suggestion["模型建议金额_低分暂停动态"] = pause_plan["amount"].to_numpy()
        suggestion["建议金额_低分暂停动态"] = cap_latest_amount_by_purchase_limit(
            suggestion["模型建议金额_低分暂停动态"],
            purchase_status,
        )
        suggestion["暂停状态"] = pause_plan["pause_state"].to_numpy()
        suggestion["暂停原因"] = pause_plan["pause_reason"].to_numpy()
    if purchase_status:
        suggestion["基金简称"] = ""
        suggestion["申购状态"] = ""
        suggestion["赎回状态"] = ""
        suggestion["购买起点"] = np.nan
        suggestion["日累计限定金额"] = np.nan
        suggestion["接口日累计限定金额"] = np.nan
        suggestion["实操日累计限定金额"] = np.nan
        suggestion["申购限额来源"] = ""
        suggestion["申购手续费_pct"] = np.nan
        suggestion["申购状态净值日期"] = ""
        if not suggestion.empty:
            last_idx = suggestion.index[-1]
            interface_limit = purchase_status.get(
                "daily_purchase_limit_interface",
                purchase_status.get("daily_purchase_limit", np.nan),
            )
            effective_limit = purchase_status.get("daily_purchase_limit", np.nan)
            suggestion.loc[last_idx, "基金简称"] = purchase_status.get("fund_name", "")
            suggestion.loc[last_idx, "申购状态"] = purchase_status.get("purchase_status", "")
            suggestion.loc[last_idx, "赎回状态"] = purchase_status.get("redeem_status", "")
            suggestion.loc[last_idx, "购买起点"] = purchase_status.get("min_purchase_amount", np.nan)
            suggestion.loc[last_idx, "日累计限定金额"] = effective_limit
            suggestion.loc[last_idx, "接口日累计限定金额"] = interface_limit
            suggestion.loc[last_idx, "实操日累计限定金额"] = effective_limit
            suggestion.loc[last_idx, "申购限额来源"] = format_purchase_limit_source(
                purchase_status.get("purchase_limit_source", "接口")
            )
            suggestion.loc[last_idx, "申购手续费_pct"] = purchase_status.get("purchase_fee_pct", np.nan)
            suggestion.loc[last_idx, "申购状态净值日期"] = purchase_status.get("purchase_nav_report_date", "")
    suggestion.to_csv(RESULTS_DIR / f"{prefix}_daily_suggestion.csv", index=False, encoding="utf-8-sig")
    risk_alerts = build_risk_alerts(scored_df, cfg, purchase_status)
    risk_alerts.to_csv(RESULTS_DIR / f"{prefix}_risk_alerts.csv", index=False, encoding="utf-8-sig")

    latest_row = suggestion.tail(1).copy()
    dynamic_model_amount = pd.to_numeric(latest_row["模型建议金额_QDII保守10_20"], errors="coerce").iloc[0]
    dynamic_buy_amount = pd.to_numeric(latest_row["建议金额_QDII保守10_20"], errors="coerce").iloc[0]
    pause_model_amount = pd.to_numeric(latest_row["模型建议金额_低分暂停动态"], errors="coerce").iloc[0]
    pause_buy_amount = pd.to_numeric(latest_row["建议金额_低分暂停动态"], errors="coerce").iloc[0]
    if cfg.primary_strategy == "pause_dynamic":
        recommended_strategy = "QDII低分暂停动态"
        recommended_amount = pause_buy_amount
        alternate_amount = dynamic_buy_amount
        primary_model_amount = pause_model_amount
        primary_buy_amount = pause_buy_amount
    else:
        recommended_strategy = "QDII保守动态"
        recommended_amount = dynamic_buy_amount
        alternate_amount = pause_buy_amount
        primary_model_amount = dynamic_model_amount
        primary_buy_amount = dynamic_buy_amount
    interface_limit = np.nan
    effective_limit = np.nan
    limit_source_text = ""
    if purchase_status:
        interface_limit = purchase_status.get(
            "daily_purchase_limit_interface",
            purchase_status.get("daily_purchase_limit", np.nan),
        )
        effective_limit = purchase_status.get("daily_purchase_limit", np.nan)
        limit_source_text = format_purchase_limit_source(purchase_status.get("purchase_limit_source", "接口"))
    primary_execution = purchase_execution_status(primary_model_amount, purchase_status)
    dynamic_execution = purchase_execution_status(dynamic_model_amount, purchase_status)
    pause_execution = purchase_execution_status(pause_model_amount, purchase_status)
    latest_recommendation = pd.DataFrame(
        [
            {
                "date": latest_row["date"].iloc[0],
                "recommended_strategy": recommended_strategy,
                "recommended_amount": recommended_amount,
                "alternate_amount": alternate_amount,
                "primary_strategy_name": primary_strategy_name(cfg),
                "primary_model_amount": primary_model_amount,
                "primary_buy_amount": primary_buy_amount,
                "dynamic_model_amount": dynamic_model_amount,
                "dynamic_buy_amount": dynamic_buy_amount,
                "pause_model_amount": pause_model_amount,
                "pause_buy_amount": pause_buy_amount,
                "cash_budget": cfg.cash_budget if cfg.cash_budget is not None else np.nan,
                "pause_state": latest_row["暂停状态"].iloc[0] if "暂停状态" in latest_row.columns else "",
                "pause_reason": latest_row["暂停原因"].iloc[0] if "暂停原因" in latest_row.columns else "",
                "anti_smile_guard_active": latest_row["anti_smile_guard_active"].iloc[0]
                if "anti_smile_guard_active" in latest_row.columns
                else False,
                "anti_smile_guard_reason": latest_row["anti_smile_guard_reason"].iloc[0]
                if "anti_smile_guard_reason" in latest_row.columns
                else "",
                "score": pd.to_numeric(latest_row["score"], errors="coerce").iloc[0],
                "execution_score": pd.to_numeric(latest_row["执行评分_滞后"], errors="coerce").iloc[0],
                "score_regime": latest_row["score_regime"].iloc[0] if "score_regime" in latest_row.columns else "",
                "score_regime_raw": latest_row["score_regime_raw"].iloc[0] if "score_regime_raw" in latest_row.columns else "",
                "rolling_percentile_window": cfg.rolling_percentile_window,
                "drawdown_window": cfg.drawdown_window,
                "signal_lag_days": cfg.signal_lag_days,
                "pause_threshold": cfg.pause_threshold,
                "pause_confirm_days": cfg.pause_confirm_days,
                "anti_smile_guard": cfg.anti_smile_guard,
                "anti_smile_action": cfg.anti_smile_action,
                "anti_smile_min_drawdown": cfg.anti_smile_min_drawdown,
                "anti_smile_trend_threshold": cfg.anti_smile_trend_threshold,
                "anti_smile_resume_trend": cfg.anti_smile_resume_trend,
                "score_fixed_weights": pd.to_numeric(
                    latest_row.get("score_fixed_weights", pd.Series([np.nan])), errors="coerce"
                ).iloc[0],
                "nav": pd.to_numeric(latest_row["nav"], errors="coerce").iloc[0],
                "interface_purchase_limit": interface_limit,
                "effective_purchase_limit": effective_limit,
                "purchase_limit_source": limit_source_text,
                "execution_reason": primary_execution["execution_reason"],
                "is_purchasable": primary_execution["is_purchasable"],
                "blocked_by_purchase_status": primary_execution["blocked_by_purchase_status"],
                "blocked_by_min_purchase": primary_execution["blocked_by_min_purchase"],
                "capped_by_daily_limit": primary_execution["capped_by_daily_limit"],
                "dynamic_execution_reason": dynamic_execution["execution_reason"],
                "pause_execution_reason": pause_execution["execution_reason"],
            }
        ]
    )
    latest_path = RESULTS_DIR / f"{prefix}_latest_recommendation.csv"
    latest_recommendation.to_csv(latest_path, index=False, encoding="utf-8-sig")
    simple_path = RESULTS_DIR / f"{prefix}_today_buy_amount.csv"
    latest_simple = pd.DataFrame(
        [
            {
                "date": latest_row["date"].iloc[0],
                "fund_code": cfg.fund_code,
                "action": "暂停/不买" if primary_buy_amount <= 0 else f"买入 {primary_buy_amount:.0f} 元",
                "buy_amount": primary_buy_amount,
                "model_amount": primary_model_amount,
                "strategy": primary_strategy_name(cfg),
                "pause_state": latest_row["暂停状态"].iloc[0] if "暂停状态" in latest_row.columns else "",
                "reason": (
                    latest_row["暂停原因"].iloc[0]
                    if "暂停原因" in latest_row.columns and str(latest_row["暂停原因"].iloc[0]).strip()
                    else primary_execution["execution_reason"]
                ),
                "anti_smile": latest_row["anti_smile_guard_active"].iloc[0]
                if "anti_smile_guard_active" in latest_row.columns
                else False,
                "anti_smile_reason": latest_row["anti_smile_guard_reason"].iloc[0]
                if "anti_smile_guard_reason" in latest_row.columns
                else "",
                "limit": effective_limit,
                "limit_source": limit_source_text,
                "nav": pd.to_numeric(latest_row["nav"], errors="coerce").iloc[0],
                "score": pd.to_numeric(latest_row["score"], errors="coerce").iloc[0],
                "execution_score": pd.to_numeric(latest_row["执行评分_滞后"], errors="coerce").iloc[0],
            }
        ]
    )
    latest_simple.to_csv(simple_path, index=False, encoding="utf-8-sig")
    legacy_simple_path = RESULTS_DIR / "today_buy_amount.csv"
    latest_simple.to_csv(legacy_simple_path, index=False, encoding="utf-8-sig")
    return simple_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="基金动态定投回测系统")
    parser.add_argument("--fund", default="017641", help="基金代码，默认 017641")
    parser.add_argument("--fund-name", default="", help="基金名称，仅用于输出说明")
    parser.add_argument("--start", default=None, help="开始日期，如 2020-01-01")
    parser.add_argument("--end", default=None, help="结束日期，如 2026-06-15")
    parser.add_argument("--fixed", type=float, default=10.0, help="固定定投金额，默认 10")
    parser.add_argument("--min-dynamic", type=float, default=10.0, help="动态定投最小金额，默认 10")
    parser.add_argument("--max-dynamic", type=float, default=20.0, help="动态定投最大金额，默认 20")
    parser.add_argument("--cash-budget", type=float, default=None, help="总预算上限，用于资金利用率和总投入约束")
    parser.add_argument(
        "--primary-strategy",
        default="dynamic",
        choices=["dynamic", "pause_dynamic"],
        help="主策略：dynamic=每日都投，pause_dynamic=低分可暂停",
    )
    parser.add_argument("--signal-lag-days", type=int, default=1, help="评分信号滞后交易日数，默认 1，避免同日净值前视")
    parser.add_argument(
        "--fund-nav-signal-lag-days",
        type=int,
        default=DEFAULT_FUND_NAV_SIGNAL_LAG_DAYS,
        help="基金净值信号可见性滞后交易日数，默认 1；执行评分取它和 --signal-lag-days 的较大值",
    )
    parser.add_argument("--fee-rate", type=float, default=0.0, help="每次申购费率，默认 0，如 0.001 表示 0.1%")
    parser.add_argument("--risk-free-rate", type=float, default=0.0, help="Sharpe 使用的年化无风险利率，默认 0")
    parser.add_argument("--rolling-window", type=int, default=756, help="估值滚动分位窗口，默认 756 个交易日")
    parser.add_argument(
        "--drawdown-window",
        type=int,
        default=DEFAULT_DRAWDOWN_WINDOW,
        help=f"基金滚动窗口回撤窗口，默认 {DEFAULT_DRAWDOWN_WINDOW} 个交易日",
    )
    parser.add_argument(
        "--pause-threshold",
        type=float,
        default=DEFAULT_PAUSE_THRESHOLD,
        help=f"低分暂停阈值，默认 {DEFAULT_PAUSE_THRESHOLD}",
    )
    parser.add_argument(
        "--pause-confirm-days",
        type=int,
        default=DEFAULT_PAUSE_CONFIRM_DAYS,
        help=f"连续多少个低分交易日后暂停，默认 {DEFAULT_PAUSE_CONFIRM_DAYS}",
    )
    parser.add_argument(
        "--resume-threshold",
        type=float,
        default=DEFAULT_RESUME_THRESHOLD,
        help=f"暂停后恢复最低额买入阈值，默认 {DEFAULT_RESUME_THRESHOLD}",
    )
    parser.add_argument(
        "--normal-threshold",
        type=float,
        default=DEFAULT_NORMAL_THRESHOLD,
        help=f"恢复正常动态买入阈值，默认 {DEFAULT_NORMAL_THRESHOLD}",
    )
    parser.add_argument(
        "--anti-smile-guard",
        action="store_true",
        default=DEFAULT_ANTI_SMILE_GUARD,
        help="开启防左侧微笑曲线风控：下跌通道未确认企稳时压低或暂停暂停动态策略金额",
    )
    parser.add_argument(
        "--anti-smile-min-drawdown",
        type=float,
        default=DEFAULT_ANTI_SMILE_MIN_DRAWDOWN,
        help=f"防微笑触发的最小回撤阈值，默认 {DEFAULT_ANTI_SMILE_MIN_DRAWDOWN}",
    )
    parser.add_argument(
        "--anti-smile-trend-threshold",
        type=float,
        default=DEFAULT_ANTI_SMILE_TREND_THRESHOLD,
        help=f"防微笑触发的趋势分弱势阈值，默认 {DEFAULT_ANTI_SMILE_TREND_THRESHOLD}",
    )
    parser.add_argument(
        "--anti-smile-resume-trend",
        type=float,
        default=DEFAULT_ANTI_SMILE_RESUME_TREND,
        help=f"防微笑解除所需趋势分阈值，默认 {DEFAULT_ANTI_SMILE_RESUME_TREND}",
    )
    parser.add_argument(
        "--anti-smile-action",
        default=DEFAULT_ANTI_SMILE_ACTION,
        choices=["min", "pause"],
        help="防微笑触发后的动作：min=最低额；pause=暂停，默认 min",
    )
    parser.add_argument("--alert-lookback-days", type=int, default=60, help="风险报警回看自然日数，默认 60")
    parser.add_argument("--alert-max-rows", type=int, default=12, help="风险报警最多输出行数，默认 12")
    parser.add_argument("--fund-drawdown-alert", type=float, default=-0.08, help="基金滚动窗口回撤报警阈值，默认 -0.08")
    parser.add_argument("--sp500-drawdown-alert", type=float, default=-0.05, help="标普500回撤报警阈值，默认 -0.05")
    parser.add_argument("--nasdaq-drawdown-alert", type=float, default=-0.07, help="纳指代理 QQQ 回撤报警阈值，默认 -0.07")
    parser.add_argument(
        "--market-csv",
        default=DEFAULT_MARKET_CSV,
        help="可选本地市场数据 CSV；不传则使用接口源，支持 sp500/vix/usdcny/dxy/qqq/spy/rsp/credit/tips 等列",
    )
    parser.add_argument(
        "--valuation-csv",
        default=DEFAULT_VALUATION_CSV,
        help=f"可选本地标普500估值 CSV；不传则使用接口/Shiller 自动源，可传 {LOCAL_VALUATION_CSV}",
    )
    parser.add_argument(
        "--breadth-csv",
        default=DEFAULT_BREADTH_CSV,
        help=f"可选本地标普500市场宽度 CSV；不传则使用 RSP/SPY 或中性分，可传 {LOCAL_BREADTH_CSV}",
    )
    parser.add_argument(
        "--fund-purchase-csv",
        default=DEFAULT_FUND_PURCHASE_CSV,
        help="可选本地基金申购状态 CSV；不传则使用接口源，支持申购状态/日累计限定金额/购买起点",
    )
    parser.add_argument(
        "--qdii-premium-csv",
        default=DEFAULT_QDII_PREMIUM_CSV,
        help="可选本地 QDII 溢价 CSV；不传则使用接口源，支持 qdii_premium_pct/溢价率",
    )
    parser.add_argument(
        "--daily-purchase-limit",
        type=float,
        default=None,
        help="实操日申购限额覆盖；017641 默认按当前渠道 20 元处理",
    )
    parser.add_argument(
        "--us-market-data-lag-days",
        type=int,
        default=DEFAULT_US_MARKET_DATA_LAG_DAYS,
        help="美股日频市场数据可用性滞后天数，默认 1",
    )
    parser.add_argument(
        "--market-data-lag-days",
        type=int,
        default=None,
        help="旧参数兼容：同时设置美股市场数据滞后天数",
    )
    parser.add_argument(
        "--fx-data-lag-days",
        type=int,
        default=DEFAULT_FX_DATA_LAG_DAYS,
        help="美元人民币汇率可用性滞后天数，默认 1",
    )
    parser.add_argument(
        "--local-data-lag-days",
        type=int,
        default=DEFAULT_LOCAL_DATA_LAG_DAYS,
        help="本地 CSV / QDII 溢价可用性滞后天数，默认 1",
    )
    parser.add_argument(
        "--macro-data-lag-days",
        type=int,
        default=DEFAULT_MACRO_DATA_LAG_DAYS,
        help="宏观/FRED 数据可用性滞后天数，默认 1",
    )
    parser.add_argument(
        "--shiller-data-lag-days",
        type=int,
        default=DEFAULT_SHILLER_DATA_LAG_DAYS,
        help="Shiller 估值数据可用性滞后天数，默认 30",
    )
    parser.add_argument("--optimize", action="store_true", help="执行保守参数寻优，输出训练/验证结果")
    parser.add_argument("--optimize-top-n", type=int, default=10, help="寻优结果控制台输出前 N 名，默认 10")
    parser.add_argument("--optimize-train-ratio", type=float, default=0.60, help="寻优训练集比例，默认 0.60")
    parser.add_argument("--optimize-holdout-ratio", type=float, default=0.20, help="寻优后未参与寻优对比区间比例，默认 0.20")
    parser.add_argument("--optimize-rolling-windows", default=None, help="寻优滚动窗口，如 150,250")
    parser.add_argument("--optimize-drawdown-windows", default=None, help="寻优回撤窗口，如 126,150,250")
    parser.add_argument("--optimize-signal-lags", default=None, help="寻优信号滞后，如 1,2")
    parser.add_argument("--optimize-pause-thresholds", default=None, help="寻优暂停阈值，如 32.5,35,37.5")
    parser.add_argument("--optimize-pause-confirm-days", default=None, help="寻优暂停确认日数，如 2,3")
    parser.add_argument(
        "--optimization-objective-mode",
        default="balanced",
        choices=OPTIMIZATION_OBJECTIVE_MODES,
        help="寻优目标：balanced=收益风险均衡；stable=辅仓稳定优先、惩罚过高资金暴露",
    )
    parser.add_argument("--demo", action="store_true", help="使用演示数据，不访问网络")
    parser.add_argument("--output-prefix", default="fund_dca", help="输出文件名前缀")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cfg = BacktestConfig(
        fund_code=args.fund,
        start=args.start,
        end=args.end,
        fixed_amount=args.fixed,
        min_dynamic_amount=args.min_dynamic,
        max_dynamic_amount=args.max_dynamic,
        cash_budget=args.cash_budget,
        primary_strategy=args.primary_strategy,
        rolling_percentile_window=args.rolling_window,
        drawdown_window=args.drawdown_window,
        signal_lag_days=args.signal_lag_days,
        fee_rate=args.fee_rate,
        risk_free_rate=args.risk_free_rate,
        output_prefix=args.output_prefix,
        market_csv=args.market_csv,
        valuation_csv=args.valuation_csv,
        breadth_csv=args.breadth_csv,
        fund_purchase_csv=args.fund_purchase_csv,
        qdii_premium_csv=args.qdii_premium_csv,
        daily_purchase_limit=args.daily_purchase_limit,
        us_market_data_lag_days=args.market_data_lag_days if args.market_data_lag_days is not None else args.us_market_data_lag_days,
        fx_data_lag_days=args.fx_data_lag_days,
        local_data_lag_days=args.local_data_lag_days,
        macro_data_lag_days=args.macro_data_lag_days,
        shiller_data_lag_days=args.shiller_data_lag_days,
        fund_nav_signal_lag_days=args.fund_nav_signal_lag_days,
        alert_lookback_days=args.alert_lookback_days,
        alert_max_rows=args.alert_max_rows,
        fund_drawdown_alert=args.fund_drawdown_alert,
        sp500_drawdown_alert=args.sp500_drawdown_alert,
        nasdaq_drawdown_alert=args.nasdaq_drawdown_alert,
        pause_threshold=args.pause_threshold,
        pause_confirm_days=args.pause_confirm_days,
        resume_threshold=args.resume_threshold,
        normal_threshold=args.normal_threshold,
        anti_smile_guard=args.anti_smile_guard,
        anti_smile_min_drawdown=args.anti_smile_min_drawdown,
        anti_smile_trend_threshold=args.anti_smile_trend_threshold,
        anti_smile_resume_trend=args.anti_smile_resume_trend,
        anti_smile_action=args.anti_smile_action,
        optimization_objective_mode=args.optimization_objective_mode,
    )

    if args.demo:
        nav_df = make_demo_nav()
        market_df = make_demo_market()
        purchase_status = {
            "fund_name": "演示基金",
            "purchase_status": "开放申购",
            "redeem_status": "开放赎回",
            "min_purchase_amount": cfg.min_dynamic_amount,
            "daily_purchase_limit": np.nan,
            "purchase_fee_pct": np.nan,
            "purchase_nav_report_date": "",
        }
        print("使用演示净值和市场数据运行回测。")
    else:
        nav_df = fetch_fund_nav_from_akshare(cfg.fund_code)
        market_df = fetch_market_data(
            cfg.market_csv,
            cfg.valuation_csv,
            cfg.breadth_csv,
            cfg.qdii_premium_csv,
            cfg.fund_code,
            cfg.us_market_data_lag_days,
            cfg.fx_data_lag_days,
            cfg.local_data_lag_days,
            cfg.macro_data_lag_days,
            cfg.shiller_data_lag_days,
        )
        try:
            purchase_status = fetch_fund_purchase_status_from_csv(cfg.fund_purchase_csv, cfg.fund_code)
            if purchase_status is None:
                purchase_status = fetch_fund_purchase_status(cfg.fund_code)
        except Exception as exc:
            purchase_status = None
            print(f"基金申购状态获取失败，后续仅使用实操限额覆盖（如有）：{exc}")
        print(f"已获取基金 {cfg.fund_code} 净值数据：{len(nav_df)} 条。")
        print(f"已获取标普500市场数据：{len(market_df)} 条。")

    purchase_status = apply_purchase_limit_override(purchase_status, cfg.fund_code, cfg.daily_purchase_limit)
    nav_df = add_market_indicators(nav_df, market_df)

    if args.optimize:
        print("\n开始保守参数寻优：")
        base_cfg_before_optimization = cfg
        rolling_windows = parse_int_list(args.optimize_rolling_windows, CONSERVATIVE_OPT_ROLLING_WINDOWS)
        drawdown_windows = parse_int_list(args.optimize_drawdown_windows, CONSERVATIVE_OPT_DRAWDOWN_WINDOWS)
        signal_lags = parse_int_list(args.optimize_signal_lags, CONSERVATIVE_OPT_SIGNAL_LAGS)
        pause_thresholds = parse_float_list(args.optimize_pause_thresholds, CONSERVATIVE_OPT_PAUSE_THRESHOLDS)
        pause_confirm_days = parse_int_list(args.optimize_pause_confirm_days, CONSERVATIVE_OPT_PAUSE_CONFIRM_DAYS)
        print(
            f"主策略：{primary_strategy_name(cfg)}；"
            f"寻优目标 {cfg.optimization_objective_mode}；"
            f"信号滞后 {signal_lags} 天；回撤窗口 {drawdown_windows}；分位窗口 {rolling_windows}；"
            f"暂停阈值 {pause_thresholds}；训练/验证/未参与寻优按时间顺序切分。"
        )
        optimization = run_parameter_optimization(
            nav_df,
            cfg,
            args.optimize_train_ratio,
            holdout_ratio=args.optimize_holdout_ratio,
            rolling_windows=rolling_windows,
            drawdown_windows=drawdown_windows,
            signal_lags=signal_lags,
            pause_thresholds=pause_thresholds,
            pause_confirm_days=pause_confirm_days,
        )
        optimization_path = save_optimization_results(optimization, cfg)
        if optimization.empty:
            print("寻优没有产生结果。")
        else:
            print(f"寻优组合数：{len(optimization)}")
            print(
                f"训练/验证/未参与寻优："
                f"{optimization['train_start'].iloc[0].date()} 至 {optimization['train_end'].iloc[0].date()} / "
                f"{optimization['validation_start'].iloc[0].date()} 至 {optimization['validation_end'].iloc[0].date()} / "
                f"{optimization['holdout_start'].iloc[0].date()} 至 {optimization['holdout_end'].iloc[0].date()}"
            )
            print("验证期排名前列：")
            print(format_optimization_for_console(optimization, args.optimize_top_n).to_string(index=False))
            best = optimization.iloc[0]
            best_params = {
                "rolling_percentile_window": int(best["rolling_percentile_window"]),
                "drawdown_window": int(best["drawdown_window"]),
                "signal_lag_days": int(best["signal_lag_days"]),
                "fund_nav_signal_lag_days": int(best["fund_nav_signal_lag_days"]),
                "pause_threshold": float(best["pause_threshold"]),
                "pause_confirm_days": int(best["pause_confirm_days"]),
                "resume_threshold": float(best["resume_threshold"]),
                "normal_threshold": float(best["normal_threshold"]),
            }
            cfg = replace(cfg, **best_params)
            print(
                "已采用验证期第一名参数："
                f"分位窗口 {cfg.rolling_percentile_window}；"
                f"回撤窗口 {cfg.drawdown_window}；"
                f"信号滞后 {cfg.signal_lag_days}；"
                f"暂停阈值 {cfg.pause_threshold:.1f}。"
            )
            holdout_comparison, _, _ = build_holdout_comparison(
                nav_df,
                base_cfg_before_optimization,
                cfg,
                train_ratio=args.optimize_train_ratio,
                holdout_ratio=args.optimize_holdout_ratio,
            )
            holdout_path = save_holdout_comparison_results(holdout_comparison, cfg)
            print("未参与寻优区间对比：")
            print(format_holdout_comparison_for_console(holdout_comparison).to_string(index=False))
            print(f"未参与寻优对比已保存到：{holdout_path}")
        print(f"寻优结果已保存到：{optimization_path}")

    scored = prepare_scored_for_config(nav_df, cfg)
    scored = filter_date_range(scored, cfg.start, cfg.end)
    summary, daily = run_backtest(scored, cfg)
    latest_recommendation_path = save_outputs(scored, summary, daily, cfg, purchase_status)

    latest = scored.iloc[-1]
    latest_model_amount = score_to_amount(latest["execution_score"], cfg.min_dynamic_amount, cfg.max_dynamic_amount)
    latest_amount = cap_amount_by_purchase_limit(latest_model_amount, purchase_status)
    latest_pause_model_amount = float(latest["pause_dynamic_amount"]) if "pause_dynamic_amount" in scored.columns else 0.0
    latest_pause_amount = cap_amount_by_purchase_limit(latest_pause_model_amount, purchase_status)
    latest_pause_state = str(latest["pause_state"]) if "pause_state" in scored.columns else "未知"
    latest_pause_reason = str(latest.get("pause_reason", ""))
    latest_anti_smile_active = bool(latest.get("anti_smile_guard_active", False))
    latest_anti_smile_reason = str(latest.get("anti_smile_guard_reason", ""))
    latest_primary_model_amount = latest_pause_model_amount if cfg.primary_strategy == "pause_dynamic" else latest_model_amount
    latest_primary_amount = latest_pause_amount if cfg.primary_strategy == "pause_dynamic" else latest_amount
    latest_primary_execution = purchase_execution_status(latest_primary_model_amount, purchase_status)
    alternate_amount = latest_amount if cfg.primary_strategy == "pause_dynamic" else latest_pause_amount
    remaining_budget = np.nan
    if cfg.cash_budget is not None and not daily.empty:
        primary_daily = daily[daily["strategy"].eq(primary_strategy_name(cfg))]
        if not primary_daily.empty and "budget_remaining" in primary_daily.columns:
            remaining_budget = pd.to_numeric(primary_daily["budget_remaining"], errors="coerce").iloc[-1]

    print("\n回测汇总：")
    print(format_summary_for_console(summary).to_string(index=False))
    print("\n最新建议：")
    if args.fund_name:
        print(f"基金：{args.fund_name}（{cfg.fund_code}）")
    print(f"日期：{latest['date'].date()}")
    print(f"单位净值：{latest['nav']:.4f}")
    print(f"综合评分：{latest['score']:.2f}")
    regime_labels = {
        "normal": "正常/震荡",
        "strong_bull": "强趋势牛市",
        "panic": "恐慌/深回撤",
    }
    current_regime = str(latest.get("score_regime", "normal"))
    raw_regime = str(latest.get("score_regime_raw", current_regime))
    regime_label = regime_labels.get(current_regime, "未知")
    raw_regime_text = ""
    if raw_regime != current_regime:
        raw_regime_text = f"；瞬时状态 {regime_labels.get(raw_regime, '未知')}"
    print(
        f"评分状态：{regime_label}{raw_regime_text}；"
        f"静态权重分 {latest.get('score_fixed_weights', np.nan):.2f}"
    )
    print(
        "当前权重："
        f"趋势 {latest.get('score_weight_trend', np.nan):.0%}；"
        f"风险偏好 {latest.get('score_weight_risk_appetite', np.nan):.0%}；"
        f"估值利率 {latest.get('score_weight_valuation_rate', np.nan):.0%}；"
        f"VIX {latest.get('score_weight_vix_risk', np.nan):.0%}；"
        f"信用利差 {latest.get('score_weight_credit_spread', np.nan):.0%}；"
        f"成长相对强弱 {latest.get('score_weight_growth_relative', np.nan):.0%}"
    )
    print(
        "评分明细："
        f"基金净值 {latest['fund_nav_score']:.2f}；"
        f"价格位置 {latest['price_position_score']:.2f}；"
        f"趋势动量 {latest['trend_score']:.2f}；"
        f"K线 {latest['kline_score']:.2f}；"
        f"量价资金 {latest['flow_score']:.2f}；"
        f"风险偏好 {latest['risk_appetite_score']:.2f}；"
        f"估值利率 {latest['valuation_rate_score']:.2f}；"
        f"实际利率 {latest['real_rate_score']:.2f}；"
        f"汇率 {latest['currency_score']:.2f}；"
        f"成长相对强弱 {latest['growth_relative_score']:.2f}；"
        f"市场宽度 {latest['market_width_score']:.2f}；"
        f"基金溢价 {latest['fund_premium_score']:.2f}"
    )
    print(
        "关键因子："
        f"USDCNY {latest.get('usdcny', np.nan):.4f}；"
        f"美元指数 {latest.get('dxy_close', np.nan):.2f}（{latest.get('dxy_source', '未知来源')}）；"
        f"高收益信用利差 {latest.get('hy_credit_spread', np.nan):.2f}；"
        f"10年实际利率 {latest.get('us10y_real_yield', np.nan):.2f}；"
        f"QQQ/SPY {latest.get('qqq_spy_ratio', np.nan):.4f}；"
        f"QDII溢价 {latest.get('qdii_premium_pct', np.nan):.2f}%"
    )
    effective_signal_lag = max(int(cfg.signal_lag_days), int(cfg.fund_nav_signal_lag_days))
    print(
        f"执行评分：{latest['execution_score']:.2f}"
        f"（实际滞后 {effective_signal_lag} 个交易日；"
        f"综合评分 {cfg.signal_lag_days}，基金净值 {cfg.fund_nav_signal_lag_days}）"
    )
    print(
        "数据滞后："
        f"美股 {cfg.us_market_data_lag_days} 天；"
        f"汇率 {cfg.fx_data_lag_days} 天；"
        f"本地 {cfg.local_data_lag_days} 天；"
        f"宏观 {cfg.macro_data_lag_days} 天；"
        f"Shiller {cfg.shiller_data_lag_days} 天"
    )
    if purchase_status:
        interface_limit = purchase_status.get(
            "daily_purchase_limit_interface",
            purchase_status.get("daily_purchase_limit", np.nan),
        )
        effective_limit = purchase_status.get("daily_purchase_limit", np.nan)
        limit_source = format_purchase_limit_source(purchase_status.get("purchase_limit_source", "接口"))
        print(
            "基金申购状态："
            f"{purchase_status.get('purchase_status', '未知')}；"
            f"接口日累计限定金额 {interface_limit} 元；"
            f"实操日累计限定金额 {effective_limit} 元；"
            f"限额来源 {limit_source}；"
            f"购买起点 {purchase_status.get('min_purchase_amount', np.nan)} 元"
        )
    print("今日可执行建议：")
    print(
        f"主策略 {primary_strategy_name(cfg)}：模型值 {latest_primary_model_amount:.0f}，"
        f"实际可买 {latest_primary_amount:.0f} 元/日；"
        f"{latest_primary_execution['execution_reason']}"
    )
    if pd.notna(remaining_budget):
        print(f"剩余预算：{remaining_budget:.2f} 元（初始预算 {cfg.cash_budget:.2f} 元）")
    print(
        f"暂停策略：模型值 {latest_pause_model_amount:.0f}，实际可买 {latest_pause_amount:.0f} 元/日，"
        f"状态 {latest_pause_state}"
    )
    if cfg.anti_smile_guard:
        anti_smile_text = "触发" if latest_anti_smile_active else "未触发"
        print(
            "防微笑风控："
            f"{anti_smile_text}；动作 {cfg.anti_smile_action}；"
            f"{latest_anti_smile_reason or latest_pause_reason or '无'}"
        )
    print(f"备选策略：实际可买 {alternate_amount:.0f} 元/日")
    risk_alerts = build_risk_alerts(scored, cfg, purchase_status)
    print("\n风险报警：")
    if risk_alerts.empty:
        print(f"最近 {cfg.alert_lookback_days} 天未触发基金/标普/纳指代理回撤报警。")
    else:
        alert_view = risk_alerts[
            [
                "date",
                "alert_reasons",
                "nav",
                "fund_drawdown",
                "fund_drawdown_window",
                "fund_all_time_drawdown",
                "sp500_close",
                "sp500_drawdown_252",
                "nasdaq_proxy_close",
                "nasdaq_proxy_drawdown_252",
                "usdcny",
                "suggested_amount",
                "pause_state",
                "pause_reason",
                "anti_smile_guard_active",
                "anti_smile_guard_reason",
            ]
        ].copy()
        for col in ("fund_drawdown", "fund_all_time_drawdown", "sp500_drawdown_252", "nasdaq_proxy_drawdown_252"):
            alert_view[col] = pd.to_numeric(alert_view[col], errors="coerce").map(lambda x: "" if pd.isna(x) else f"{x:.2%}")
        print(alert_view.to_string(index=False))
    print(f"\n今天只看这个文件：{latest_recommendation_path}")
    print(f"完整结果已保存到：{RESULTS_DIR}")


if __name__ == "__main__":
    main()
