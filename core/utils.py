"""共享工具：缓存数据获取、评分函数、风险指标、CSV 读写。

所有 akshare 调用通过 cached_ak_call() 包装，自动：
- 检查本地 CSV 缓存是否在有效期内
- 连续调用间加 delay 防限流
- 网络失败返回 None 而非抛异常
"""

from __future__ import annotations

import csv
import hashlib
import math
import sys
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Callable, Iterable

import numpy as np
import pandas as pd

from core.config import (
    CACHE_DIR,
    CACHE_TTL_HOURS,
    CACHE_TTL_NAV_HOURS,
    DATA_DIR,
    LOCAL_LIBS,
    API_CALL_DELAY_SEC,
)
from core.data_fetcher import (
    fetch_fund_nav_from_akshare,
    load_nav_csv_with_metadata,
    write_nav_csv_with_metadata,
)


if LOCAL_LIBS.exists():
    sys.path.insert(0, str(LOCAL_LIBS))


# ── 缓存层 ────────────────────────────────────────────────────────────────────

_last_api_call_time: float = 0.0


def _throttle() -> None:
    """连续 API 调用间加延迟。"""
    global _last_api_call_time
    elapsed = time.time() - _last_api_call_time
    if elapsed < API_CALL_DELAY_SEC:
        time.sleep(API_CALL_DELAY_SEC - elapsed)
    _last_api_call_time = time.time()


def cache_key(name: str, **kwargs: str | int | float) -> str:
    """生成缓存文件名。"""
    raw = name + ":" + ",".join(f"{k}={v}" for k, v in sorted(kwargs.items()))
    return hashlib.md5(raw.encode()).hexdigest()[:12]


def cached_df(
    name: str,
    fetcher: Callable[[], pd.DataFrame],
    ttl_hours: float = CACHE_TTL_HOURS,
    **key_kwargs: str | int | float,
) -> pd.DataFrame | None:
    """带文件缓存的数据获取。命中缓存返回 DataFrame，未命中调用 fetcher。"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    key = cache_key(name, **key_kwargs)
    cache_file = CACHE_DIR / f"{key}.csv"

    if cache_file.exists():
        age_hours = (time.time() - cache_file.stat().st_mtime) / 3600
        if age_hours < ttl_hours:
            try:
                if cache_file.with_suffix(".metadata.json").exists():
                    return load_nav_csv_with_metadata(cache_file)
                return pd.read_csv(cache_file)
            except Exception as exc:
                print(f"[cache] {name} 缓存读取失败: {exc}")

    _throttle()
    try:
        df = fetcher()
        if df is not None and not df.empty:
            if "source_metadata" in (df.attrs if isinstance(df.attrs, dict) else {}):
                write_nav_csv_with_metadata(df, cache_file, encoding="utf-8-sig")
            else:
                df.to_csv(cache_file, index=False, encoding="utf-8-sig")
        return df
    except Exception as exc:
        print(f"[cache] {name} 获取失败: {exc}")
        # 命中过期缓存也算降级
        if cache_file.exists():
            try:
                if cache_file.with_suffix(".metadata.json").exists():
                    return load_nav_csv_with_metadata(cache_file)
                return pd.read_csv(cache_file)
            except Exception as exc2:
                print(f"[cache] {name} 降级缓存也失败: {exc2}")
        return None


# ── 评分/映射工具 ─────────────────────────────────────────────────────────────

def scale_clip(value: pd.Series, low: float, high: float, invert: bool = False) -> pd.Series:
    """线性映射到 0-100 并截断。"""
    scaled = (value - low) / (high - low) * 100
    scaled = scaled.clip(0, 100)
    return 100 - scaled if invert else scaled


def clean_score(score: pd.Series, default: float = 50.0) -> pd.Series:
    """清洗评分序列：去 inf、填 nan、截断到 0-100。"""
    return pd.to_numeric(score, errors="coerce").replace([np.inf, -np.inf], np.nan).fillna(default).clip(0, 100)


def weighted_score(components: Iterable[tuple[pd.Series, float]], index: pd.Index) -> pd.Series:
    """加权评分，权重自动归一化。"""
    total = pd.Series(0.0, index=index)
    weight_sum = 0.0
    for score, weight in components:
        total += clean_score(score).reindex(index) * float(weight)
        weight_sum += float(weight)
    if weight_sum <= 0:
        return pd.Series(50.0, index=index)
    return (total / weight_sum).clip(0, 100)


def rolling_percentile_low_is_good(series: pd.Series, window: int) -> pd.Series:
    """当前值在滚动窗口中的分位，低位返回高分。"""
    def score(values: np.ndarray) -> float:
        current = values[-1]
        valid = values[~np.isnan(values)]
        if len(valid) < 20 or np.isnan(current):
            return np.nan
        rank = (valid <= current).sum() / len(valid)
        return float((1 - rank) * 100)
    return series.rolling(window=window, min_periods=60).apply(score, raw=True)


def rolling_zscore(series: pd.Series, window: int) -> pd.Series:
    mean = series.rolling(window, min_periods=max(10, window // 2)).mean()
    std = series.rolling(window, min_periods=max(10, window // 2)).std()
    return (series - mean) / std.replace(0, np.nan)


def first_available_series(df: pd.DataFrame, columns: Iterable[str], default: float = np.nan) -> pd.Series:
    out = pd.Series(default, index=df.index, dtype="float64")
    for col in columns:
        if col in df.columns:
            out = out.where(out.notna(), pd.to_numeric(df[col], errors="coerce"))
    return out


# ── 技术指标 ──────────────────────────────────────────────────────────────────

def relative_strength_index(close: pd.Series, window: int = 14) -> pd.Series:
    change = close.diff()
    gain = change.clip(lower=0).rolling(window, min_periods=window).mean()
    loss = (-change.clip(upper=0)).rolling(window, min_periods=window).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def average_true_range(high: pd.Series, low: pd.Series, close: pd.Series, window: int = 14) -> pd.Series:
    prev_close = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    return tr.rolling(window, min_periods=window).mean()


def on_balance_volume(close: pd.Series, volume: pd.Series) -> pd.Series:
    direction = np.sign(close.diff()).fillna(0.0)
    return (direction * volume.fillna(0.0)).cumsum()


def money_flow_index(high: pd.Series, low: pd.Series, close: pd.Series, volume: pd.Series, window: int = 14) -> pd.Series:
    typical_price = (high + low + close) / 3
    raw_money_flow = typical_price * volume
    direction = typical_price.diff()
    positive = raw_money_flow.where(direction > 0, 0.0).rolling(window, min_periods=window).sum()
    negative = raw_money_flow.where(direction < 0, 0.0).rolling(window, min_periods=window).sum()
    ratio = positive / negative.replace(0, np.nan)
    return 100 - 100 / (1 + ratio)


def chaikin_money_flow(high: pd.Series, low: pd.Series, close: pd.Series, volume: pd.Series, window: int = 20) -> pd.Series:
    price_range = (high - low).replace(0, np.nan)
    multiplier = ((close - low) - (high - close)) / price_range
    volume_flow = multiplier * volume
    return volume_flow.rolling(window, min_periods=window).sum() / volume.rolling(window, min_periods=window).sum().replace(0, np.nan)


def rolling_drawdown(series: pd.Series, window: int, min_periods: int | None = None) -> tuple[pd.Series, pd.Series]:
    if window <= 0:
        raise ValueError("滚动回撤窗口必须大于 0")
    price = pd.to_numeric(series, errors="coerce")
    if min_periods is None:
        min_periods = min(max(20, window // 4), window)
    high = price.rolling(window, min_periods=min_periods).max()
    drawdown = price / high.replace(0, np.nan) - 1
    return high, drawdown


# ── 风险指标 ──────────────────────────────────────────────────────────────────

def calc_risk_metrics(nav_df: pd.DataFrame, risk_free_rate: float = 0.02) -> dict[str, float]:
    """从净值序列计算年化收益、波动率、Sharpe、最大回撤、Calmar、Sortino。"""
    nav = nav_df["nav"].values
    n = len(nav)
    if n < 60:
        return {}

    daily_returns = np.diff(nav) / nav[:-1]
    trading_days = 252

    total_return = nav[-1] / nav[0] - 1
    years = n / trading_days
    annualized_return = (1 + total_return) ** (1 / years) - 1 if years > 0 else 0.0
    annualized_vol = float(np.std(daily_returns, ddof=1) * np.sqrt(trading_days))

    excess_return = annualized_return - risk_free_rate
    sharpe = excess_return / annualized_vol if annualized_vol > 0 else 0.0

    cummax = np.maximum.accumulate(nav)
    drawdown = nav / cummax - 1
    max_drawdown = float(np.min(drawdown))

    calmar = annualized_return / abs(max_drawdown) if abs(max_drawdown) > 1e-8 else 0.0

    downside = daily_returns[daily_returns < 0]
    downside_std = float(np.std(downside, ddof=1) * np.sqrt(trading_days)) if len(downside) > 10 else annualized_vol
    sortino = excess_return / downside_std if downside_std > 0 else 0.0

    return {
        "annualized_return": annualized_return,
        "annualized_vol": annualized_vol,
        "sharpe": sharpe,
        "max_drawdown": max_drawdown,
        "calmar": calmar,
        "sortino": sortino,
        "total_return": total_return,
        "years": years,
    }


# ── CSV 工具 ──────────────────────────────────────────────────────────────────

def parse_float(value: object, default: float = math.nan) -> float:
    try:
        if value is None or str(value).strip() == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def amount_text(value: float) -> str:
    if math.isnan(value):
        return ""
    if abs(value - round(value)) < 1e-9:
        return f"{value:.0f}"
    return f"{value:.2f}"


def read_last_row(path: Path) -> dict[str, str]:
    if not path.exists():
        raise FileNotFoundError(f"缺少结果文件: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        raise ValueError(f"结果文件为空: {path}")
    return rows[-1]


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        return
    keys: list[str] = []
    for row in rows:
        for key in row:
            if key not in keys:
                keys.append(key)
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)


# ── AkShare 带缓存封装 ───────────────────────────────────────────────────────

def fetch_fund_nav(
    fund_code: str,
    years: float = 5.0,
    *,
    source_metadata: Mapping[str, object] | None = None,
) -> pd.DataFrame | None:
    """获取基金历史净值（带缓存+限流）。"""
    def _fetch() -> pd.DataFrame:
        df = fetch_fund_nav_from_akshare(fund_code, source_metadata=source_metadata)
        cutoff = pd.Timestamp.now() - pd.DateOffset(years=int(years))
        df = df[df["date"] >= cutoff]
        return df.reset_index(drop=True)

    metadata_key = "|".join(
        str((source_metadata or {}).get(field) or "")
        for field in (
            "source_id",
            "source_family",
            "source_version",
            "currency",
            "timezone",
            "date_semantics",
        )
    )
    df = cached_df(
        "fund_nav",
        _fetch,
        ttl_hours=CACHE_TTL_NAV_HOURS,
        code=fund_code,
        years=years,
        metadata=metadata_key,
    )
    if df is None or df.empty or len(df) < 60:
        return None
    # cached_df 存的是 CSV，date 列会变成字符串，转回来
    df["date"] = pd.to_datetime(df["date"])
    return df


def fetch_fund_purchase_status(fund_code: str) -> dict[str, object] | None:
    """获取基金申购状态（带缓存）。"""
    def _fetch() -> pd.DataFrame:
        import akshare as ak
        raw = ak.fund_purchase_em()
        if raw is None or raw.empty:
            return pd.DataFrame()
        return raw

    df = cached_df("fund_purchase", _fetch, ttl_hours=CACHE_TTL_HOURS)
    if df is None or df.empty:
        return None

    fund_code_str = str(fund_code).zfill(6)
    code_col = None
    for c in ("基金代码", "code", "fund_code"):
        if c in df.columns:
            code_col = c
            break
    if code_col is None:
        return None

    matched = df[df[code_col].astype(str).str.zfill(6).eq(fund_code_str)]
    if matched.empty:
        return None
    row = matched.iloc[0]
    limit_amount = pd.to_numeric(pd.Series([row.get("日累计限定金额")]), errors="coerce").iloc[0]
    min_purchase = pd.to_numeric(pd.Series([row.get("购买起点")]), errors="coerce").iloc[0]
    fee_rate = pd.to_numeric(pd.Series([row.get("手续费")]), errors="coerce").iloc[0]
    return {
        "fund_name": row.get("基金简称", ""),
        "fund_type": row.get("基金类型", ""),
        "purchase_status": row.get("申购状态", ""),
        "redeem_status": row.get("赎回状态", ""),
        "daily_purchase_limit": float(limit_amount) if pd.notna(limit_amount) else np.nan,
        "min_purchase_amount": float(min_purchase) if pd.notna(min_purchase) else np.nan,
        "purchase_fee_pct": float(fee_rate) if pd.notna(fee_rate) else np.nan,
    }


def fetch_fund_name_list() -> pd.DataFrame | None:
    """获取全部基金名称列表（带缓存）。"""
    def _fetch() -> pd.DataFrame:
        import akshare as ak
        return ak.fund_name_em()

    return cached_df("fund_name_em", _fetch, ttl_hours=CACHE_TTL_HOURS)


def fetch_fund_rank_data() -> pd.DataFrame | None:
    """获取开放式基金排名数据（带缓存）。"""
    def _fetch() -> pd.DataFrame:
        import akshare as ak
        return ak.fund_open_fund_rank_em(symbol="全部")

    return cached_df("fund_rank_em", _fetch, ttl_hours=CACHE_TTL_HOURS)


def fetch_fund_manager_data() -> pd.DataFrame | None:
    """获取基金经理数据（带缓存）。"""
    def _fetch() -> pd.DataFrame:
        import akshare as ak
        return ak.fund_manager_em()

    return cached_df("fund_manager_em", _fetch, ttl_hours=CACHE_TTL_HOURS)
