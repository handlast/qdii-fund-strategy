"""用qstock拉基金同类排名+持仓数据，构造非NAV因子。

输出：
  data/historical/qstock_performance.csv — 同类排名
  data/historical/qstock_position.csv — 持仓集中度
"""

import io
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

DATA_DIR = _ROOT / "data" / "historical"


def load_nav_codes() -> list[str]:
    """加载有NAV数据的基金代码。"""
    nav_dir = DATA_DIR / "nav"
    return [f.stem for f in nav_dir.glob("*.csv")]


def fetch_performance(codes: list[str]) -> pd.DataFrame:
    """拉取同类排名数据。"""
    import qstock as qs

    cache = DATA_DIR / "qstock_performance.csv"
    if cache.exists():
        print(f"  从缓存加载: {cache}", flush=True)
        return pd.read_csv(cache, dtype={"fund_code": str})

    print(f"  拉取 {len(codes)} 只基金的同类排名...", flush=True)
    records = []
    failed = 0
    for i, code in enumerate(codes):
        try:
            df = qs.fund_perfmance(code)
            if df is not None and not df.empty:
                for _, row in df.iterrows():
                    period = str(row.iloc[4]).strip()  # 时间段
                    records.append({
                        "fund_code": code,
                        "period": period,
                        "return_pct": row.iloc[1],      # 区间收益
                        "peer_avg": row.iloc[2],        # 同类平均
                        "peer_rank": row.iloc[3],       # 同类排名
                        "peer_count": row.iloc[4],      # 同类总数
                    })
        except Exception:
            failed += 1

        if (i + 1) % 100 == 0:
            print(f"    {i+1}/{len(codes)} (失败{failed})", flush=True)
        time.sleep(0.15)

    df = pd.DataFrame(records)
    df.to_csv(cache, index=False)
    print(f"  完成: {len(df)} 条记录, {df['fund_code'].nunique()} 只基金", flush=True)
    return df


def fetch_positions(codes: list[str]) -> pd.DataFrame:
    """拉取持仓数据，计算集中度。"""
    import qstock as qs

    cache = DATA_DIR / "qstock_position.csv"
    if cache.exists():
        print(f"  从缓存加载: {cache}", flush=True)
        return pd.read_csv(cache, dtype={"fund_code": str})

    print(f"  拉取 {len(codes)} 只基金的持仓数据...", flush=True)
    records = []
    failed = 0
    for i, code in enumerate(codes):
        try:
            df = qs.fund_position(code, n=2)  # 最近2期
            if df is not None and not df.empty:
                # 持仓集中度：前N大持仓占比
                for date in df.iloc[:, 5].unique():
                    sub = df[df.iloc[:, 5] == date]
                    weights = pd.to_numeric(sub.iloc[:, 3], errors="coerce").dropna()
                    if len(weights) == 0:
                        continue
                    top1 = float(weights.iloc[0]) if len(weights) >= 1 else 0
                    top5 = float(weights.head(5).sum()) if len(weights) >= 5 else float(weights.sum())
                    top10 = float(weights.head(10).sum()) if len(weights) >= 10 else float(weights.sum())
                    n_stocks = len(weights)
                    records.append({
                        "fund_code": code,
                        "date": date,
                        "top1_pct": top1,
                        "top5_pct": top5,
                        "top10_pct": top10,
                        "n_stocks": n_stocks,
                    })
        except Exception:
            failed += 1

        if (i + 1) % 100 == 0:
            print(f"    {i+1}/{len(codes)} (失败{failed})", flush=True)
        time.sleep(0.15)

    df = pd.DataFrame(records)
    df.to_csv(cache, index=False)
    print(f"  完成: {len(df)} 条记录, {df['fund_code'].nunique()} 只基金", flush=True)
    return df


def main() -> None:
    codes = load_nav_codes()
    print(f"基金: {len(codes)}", flush=True)

    # 1. 同类排名
    print("\n[1/2] 同类排名数据...", flush=True)
    perf = fetch_performance(codes)

    # 2. 持仓集中度
    print("\n[2/2] 持仓集中度数据...", flush=True)
    pos = fetch_positions(codes)

    print("\n数据概览:", flush=True)
    print(f"  排名数据: {perf['fund_code'].nunique()} 只基金", flush=True)
    print(f"  持仓数据: {pos['fund_code'].nunique()} 只基金", flush=True)


if __name__ == "__main__":
    main()
