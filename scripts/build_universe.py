"""扩展基金宇宙：从全量19810只基金中筛选Top 2000，批量拉NAV。"""

import sys
import time
from pathlib import Path

import akshare as ak
import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

DATA_DIR = _ROOT / "data" / "historical"
NAV_DIR = DATA_DIR / "nav"
NAV_DIR.mkdir(exist_ok=True)

# 排除的基金类型关键词
EXCLUDE_KW = "货币|短期理财|同业存单|净值型理财|活期|宝类"

# 最少交易天数（约2年）
MIN_DAYS = 480


def fetch_fund_list() -> pd.DataFrame:
    """拉取全量开放式基金列表。"""
    print("[1/3] 拉取全量基金列表...")
    df = ak.fund_open_fund_rank_em(symbol="全部")
    # 按位置重命名（列名有编码问题）
    df.columns = [
        "rank", "code", "name", "date", "nav", "acc_nav",
        "daily_chg", "chg_1w", "chg_1m", "chg_3m", "chg_6m",
        "chg_1y", "chg_2y", "chg_3y", "chg_ytd", "chg_since", "fee", "fee_rate",
    ]
    df["code"] = df["code"].astype(str).str.zfill(6)
    print(f"  全量: {len(df)} 只")
    return df


def filter_candidates(df: pd.DataFrame, top_n: int = 2000) -> list[str]:
    """筛选候选基金：排除货币/理财，按1年收益取Top N。"""
    print(f"[2/3] 筛选候选基金 (Top {top_n})...")

    # 排除货币/理财
    mask = ~df["name"].astype(str).str.contains(EXCLUDE_KW, na=False)
    filtered = df[mask].copy()
    print(f"  排除货币/理财后: {len(filtered)}")

    # 转换1年收益为数值
    filtered["chg_1y"] = pd.to_numeric(filtered["chg_1y"], errors="coerce")
    filtered = filtered.dropna(subset=["chg_1y"])

    # 按1年收益降序排列
    filtered = filtered.sort_values("chg_1y", ascending=False)

    # 取前N个（去重A/C份额，保留收益更高的）
    seen_base: dict[str, str] = {}
    selected: list[str] = []
    for _, row in filtered.iterrows():
        code = row["code"]
        name = str(row["name"])
        # 去重A/C份额
        import re
        base = re.sub(r"[ABC]$", "", name.replace("（", "(").split("(")[0].strip())
        if base in seen_base:
            continue
        seen_base[base] = code
        selected.append(code)
        if len(selected) >= top_n:
            break

    print(f"  去重A/C后选取: {len(selected)}")
    return selected


def fetch_nav(code: str) -> bool:
    """拉取单只基金NAV，存CSV。"""
    cache = NAV_DIR / f"{code}.csv"
    if cache.exists():
        return True
    try:
        df = ak.fund_open_fund_info_em(symbol=code, indicator="单位净值走势", period="成立来")
        if df is None or df.empty:
            return False
        df.columns = ["date", "nav", "daily_return_pct"]
        df["date"] = pd.to_datetime(df["date"])
        df["nav"] = pd.to_numeric(df["nav"], errors="coerce")
        df = df.dropna(subset=["nav"]).sort_values("date").reset_index(drop=True)
        if len(df) >= MIN_DAYS:
            df.to_csv(cache, index=False)
            return True
    except Exception:
        pass
    return False


def bulk_fetch_nav(codes: list[str]) -> int:
    """批量拉取NAV。"""
    # 先统计已有
    existing = sum(1 for c in codes if (NAV_DIR / f"{c}.csv").exists())
    to_fetch = [c for c in codes if not (NAV_DIR / f"{c}.csv").exists()]
    print(f"[3/3] 拉取NAV: 已有{existing}, 需拉{len(to_fetch)}")

    success = 0
    for i, code in enumerate(to_fetch):
        if fetch_nav(code):
            success += 1
        if (i + 1) % 50 == 0:
            print(f"  {i+1}/{len(to_fetch)} (成功{success})")
        time.sleep(0.3)

    total = existing + success
    print(f"  完成: 总计{total} 只基金有NAV数据")
    return total


def main() -> None:
    t0 = time.time()
    df = fetch_fund_list()
    codes = filter_candidates(df, top_n=2000)
    total = bulk_fetch_nav(codes)
    elapsed = time.time() - t0
    print(f"\n总计: {total} 只基金NAV, 耗时 {elapsed/60:.1f} 分钟")
    print(f"NAV目录: {NAV_DIR}")


if __name__ == "__main__":
    main()
