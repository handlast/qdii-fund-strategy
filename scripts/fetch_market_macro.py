"""拉取N年市场指数+宏观数据，用于regime遗传算法优化。

数据源：
    - akshare: 沪深300/上证/创业板 等指数日K（全量历史可拉到2002年）
    - FRED: VIX、美国10Y、美元指数、信用利差、原油、黄金

输出：
    - data/raw/market/index/*.csv
    - data/raw/market/macro/*.csv

用法：
    python scripts/fetch_market_macro.py              # 默认10年
    python scripts/fetch_market_macro.py --years 15    # 15年
    python scripts/fetch_market_macro.py --years 20    # 20年
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

INDEX_DIR = DATA_DIR / "raw" / "market" / "index"
MACRO_DIR = DATA_DIR / "raw" / "market" / "macro"


# ── 指数数据 (akshare) ────────────────────────────────────────────────────────


def fetch_index(symbol: str, name: str, years: int) -> pd.DataFrame | None:
    """拉取指数全量日K，保留近N年。

    Args:
        symbol: akshare指数代码，如 "sh000300"。
        name: 中文名。
        years: 保留年数。

    Returns:
        DataFrame[date, open, close, high, low, volume]，或None。
    """
    import akshare as ak

    try:
        df = ak.stock_zh_index_daily(symbol=symbol)
    except Exception as e:
        print(f"  [ERR] {name}({symbol}): {e}")
        return None

    if df is None or df.empty:
        return None

    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    cutoff = (date.today() - timedelta(days=years * 365)).isoformat()
    df = df[df["date"] >= cutoff].copy()

    cols = ["date", "open", "close", "high", "low", "volume"]
    for c in cols:
        if c not in df.columns:
            df[c] = 0
    return df[cols].reset_index(drop=True)


def fetch_all_indices(years: int) -> int:
    """拉取所有指数数据。"""
    INDEX_DIR.mkdir(parents=True, exist_ok=True)

    indices = {
        "sh000300": "沪深300",
        "sh000001": "上证指数",
        "sh000905": "中证500",
        "sz399006": "创业板指",
        "sh000016": "上证50",
        "sh000852": "中证1000",
    }

    fetched = 0
    for symbol, name in indices.items():
        df = fetch_index(symbol, name, years)
        if df is None or df.empty:
            print(f"  {name}: 失败")
            continue

        out = INDEX_DIR / f"{symbol}.csv"
        df.to_csv(out, index=False, encoding="utf-8-sig")
        print(f"  {name}: {df.iloc[0]['date']} ~ {df.iloc[-1]['date']} ({len(df)}行)")
        fetched += 1
        time.sleep(0.5)

    return fetched


# ── 宏观数据 (FRED) ───────────────────────────────────────────────────────────


def fetch_fred_series(series_id: str, label: str, years: int) -> pd.DataFrame | None:
    """从FRED拉取宏观数据。

    Args:
        series_id: FRED序列ID。
        label: 中文标签。
        years: 保留年数。

    Returns:
        DataFrame[date, value]，或None。
    """
    try:
        from pandas_datareader.data import DataReader
        end = date.today()
        start = end - timedelta(days=years * 365)
        df = DataReader(series_id, "fred", start, end)
    except Exception as e:
        print(f"  [ERR] {label}({series_id}): {e}")
        return None

    if df is None or df.empty:
        return None

    df = df.reset_index()
    df.columns = ["date", "value"]
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df.dropna().sort_values("date").reset_index(drop=True)


def fetch_all_macro(years: int) -> int:
    """拉取所有宏观数据。"""
    MACRO_DIR.mkdir(parents=True, exist_ok=True)

    fred_series = {
        "VIXCLS": ("vix", "VIX恐慌指数"),
        "DGS10": ("us10y", "美国10Y国债"),
        "DTWEXBGS": ("dxy", "美元指数"),
        "DCOILWTICO": ("crude_oil", "WTI原油"),
    }

    fetched = 0
    for series_id, (filename, label) in fred_series.items():
        df = fetch_fred_series(series_id, label, years)
        if df is None or df.empty:
            print(f"  {label}: 失败")
            continue

        out = MACRO_DIR / f"{filename}.csv"
        df.to_csv(out, index=False, encoding="utf-8-sig")
        print(f"  {label}: {df.iloc[0]['date']} ~ {df.iloc[-1]['date']} ({len(df)}行)")
        fetched += 1
        time.sleep(0.3)

    # akshare 补充数据（FRED拉不到的）
    fetched += _fetch_akshare_macro(years)

    return fetched


def _fetch_akshare_macro(years: int) -> int:
    """用akshare补充FRED缺失的数据（信用利差、黄金）。

    bond_zh_us_rate 返回的列名可能因编码而乱码，用索引位置取列：
    列0=日期, 列1~4=中国2Y/5Y/10Y/30Y, 列5=中国10Y-2Y,
    列7~10=美国2Y/5Y/10Y/30Y, 列11=美国10Y-2Y
    """
    import akshare as ak

    fetched = 0
    cutoff = (date.today() - timedelta(days=years * 365)).isoformat()

    # 信用利差替代：中美10Y-2Y利差
    try:
        df = ak.bond_zh_us_rate()
        # 用索引位置取列，避免编码问题
        df = df.rename(columns={df.columns[0]: "date"})
        df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
        df = df[df["date"] >= cutoff]

        n_cols = len(df.columns)
        # 中国10Y-2Y利差 = 第5列 (0-indexed)
        if n_cols > 5:
            out = df[["date", df.columns[5]]].copy()
            out.columns = ["date", "value"]
            out = out.dropna()
            if not out.empty:
                out.to_csv(MACRO_DIR / "yield_spread_cn.csv", index=False, encoding="utf-8-sig")
                print(f"  中国10Y-2Y利差: {out.iloc[0]['date']} ~ {out.iloc[-1]['date']} ({len(out)}行)")
                fetched += 1

        # 美国10Y-2Y利差 = 第11列
        if n_cols > 11:
            out = df[["date", df.columns[11]]].copy()
            out.columns = ["date", "value"]
            out = out.dropna()
            if not out.empty:
                out.to_csv(MACRO_DIR / "yield_spread_us.csv", index=False, encoding="utf-8-sig")
                print(f"  美国10Y-2Y利差: {out.iloc[0]['date']} ~ {out.iloc[-1]['date']} ({len(out)}行)")
                fetched += 1

        # 美国10Y国债 = 第9列
        if n_cols > 9:
            out = df[["date", df.columns[9]]].copy()
            out.columns = ["date", "value"]
            out = out.dropna()
            if not out.empty:
                out.to_csv(MACRO_DIR / "us10y_ak.csv", index=False, encoding="utf-8-sig")
                print(f"  美国10Y(ak): {out.iloc[0]['date']} ~ {out.iloc[-1]['date']} ({len(out)}行)")
                fetched += 1

    except Exception as e:
        print(f"  [ERR] 国债利差: {e}")

    # 黄金期货
    try:
        df = ak.futures_main_sina(symbol="AU0", start_date=cutoff.replace("-", ""),
                                   end_date=date.today().strftime("%Y%m%d"))
        if df is not None and not df.empty:
            df = df.rename(columns={"日期": "date", "收盘价": "value"})
            if "date" in df.columns and "value" in df.columns:
                df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
                df = df[["date", "value"]].dropna()
                df.to_csv(MACRO_DIR / "gold.csv", index=False, encoding="utf-8-sig")
                print(f"  沪金期货: {df.iloc[0]['date']} ~ {df.iloc[-1]['date']} ({len(df)}行)")
                fetched += 1
    except Exception as e:
        print(f"  [ERR] 黄金: {e}")

    return fetched


# ── CLI ───────────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="拉取N年市场+宏观数据")
    parser.add_argument("--years", type=int, default=10, help="回溯年数")
    args = parser.parse_args()

    print(f"拉取近{args.years}年数据")
    print("=" * 50)

    print(f"\n指数数据 (akshare):")
    n_idx = fetch_all_indices(args.years)

    print(f"\n宏观数据 (FRED):")
    n_macro = fetch_all_macro(args.years)

    print(f"\n完成: 指数{n_idx}个, 宏观{n_macro}个")


if __name__ == "__main__":
    main()
