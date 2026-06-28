"""拉取非NAV因子：经理、评级、规模。

输出 data/historical/extra_factors.csv
"""

import sys
import time
from pathlib import Path

import akshare as ak
import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

DATA_DIR = _ROOT / "data" / "historical"


def fetch_manager_data() -> pd.DataFrame:
    """拉取全量基金经理数据。"""
    print("[1/3] 拉取基金经理数据...", flush=True)
    df = ak.fund_manager_em()
    # 按位置重命名（列名有编码问题）
    df.columns = ["rank", "manager", "company", "fund_code", "fund_name",
                  "tenure_days", "aum", "best_return"]
    df["fund_code"] = df.iloc[:, 3].astype(str).str.zfill(6)
    df["tenure_days"] = pd.to_numeric(df.iloc[:, 5], errors="coerce").fillna(0).astype(int)
    df["aum"] = pd.to_numeric(df.iloc[:, 6], errors="coerce").fillna(0)
    df["best_return"] = pd.to_numeric(df.iloc[:, 7], errors="coerce").fillna(0)
    print(f"  经理: {df['manager'].nunique()} 人, 基金: {df['fund_code'].nunique()} 只", flush=True)
    return df


def fetch_rating_data() -> pd.DataFrame:
    """拉取全量基金评级数据。"""
    print("[2/3] 拉取基金评级数据...", flush=True)
    df = ak.fund_rating_all()
    # 按位置重命名
    df.columns = ["fund_code", "fund_name", "manager", "company",
                  "star5_count", "rating_sh", "rating_zs", "rating_ja",
                  "rating_ms", "fee_rate", "fund_type"]
    df["fund_code"] = df.iloc[:, 0].astype(str).str.zfill(6)
    for col_idx, col_name in [(4, "star5_count"), (5, "rating_sh"), (6, "rating_zs"),
                               (7, "rating_ja"), (8, "rating_ms")]:
        df[col_name] = pd.to_numeric(df.iloc[:, col_idx], errors="coerce").fillna(0)
    df["fee_rate"] = pd.to_numeric(
        df.iloc[:, 9].astype(str).str.replace("%", ""), errors="coerce"
    ).fillna(0)
    print(f"  基金: {len(df)} 只, 有评级: {(df['rating_sh'] > 0).sum()}", flush=True)
    return df


def build_extra_factors(manager_df: pd.DataFrame, rating_df: pd.DataFrame) -> pd.DataFrame:
    """构建非NAV因子表。每只基金一行。"""
    print("[3/3] 构建因子表...", flush=True)

    # 从manager数据提取：每只基金的最佳经理指标
    # 一只基金可能有多个经理，取从业时间最长的
    mgr_best = {}
    for _, row in manager_df.iterrows():
        code = str(row["fund_code"])
        tenure = int(row["tenure_days"])
        if code not in mgr_best or tenure > mgr_best[code]["manager_tenure_days"]:
            mgr_best[code] = {
                "manager_tenure_days": tenure,
                "manager_aum": float(row["aum"]),
                "manager_best_return": float(row["best_return"]),
            }

    # 从rating数据提取
    rating_map = {}
    for _, row in rating_df.iterrows():
        code = row["fund_code"]
        ratings = [row["rating_sh"], row["rating_zs"], row["rating_ja"], row["rating_ms"]]
        valid_ratings = [r for r in ratings if r > 0]
        avg_rating = float(np.mean(valid_ratings)) if valid_ratings else 0
        rating_map[code] = {
            "avg_rating": avg_rating,
            "star5_count": row["star5_count"],
            "fee_rate": row["fee_rate"],
        }

    # 合并
    all_codes = set(mgr_best.keys()) | set(rating_map.keys())
    records = []
    for code in all_codes:
        row = {"fund_code": code}
        row.update(mgr_best.get(code, {"manager_tenure_days": 0, "manager_aum": 0, "manager_best_return": 0}))
        row.update(rating_map.get(code, {"avg_rating": 0, "star5_count": 0, "fee_rate": 0}))
        records.append(row)

    df = pd.DataFrame(records)
    print(f"  总计: {len(df)} 只基金", flush=True)
    print(f"  有经理数据: {(df['manager_tenure_days'] > 0).sum()}", flush=True)
    print(f"  有评级数据: {(df['avg_rating'] > 0).sum()}", flush=True)
    return df


def main() -> None:
    t0 = time.time()
    mgr = fetch_manager_data()
    rating = fetch_rating_data()
    extra = build_extra_factors(mgr, rating)

    out_path = DATA_DIR / "extra_factors.csv"
    extra.to_csv(out_path, index=False)
    print(f"\n保存到: {out_path}", flush=True)
    print(f"耗时: {time.time()-t0:.0f}秒", flush=True)


if __name__ == "__main__":
    main()
