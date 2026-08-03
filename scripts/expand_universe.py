"""扩展基金宇宙：QDII + 国内政策利好基金，拉取净值数据。"""

import re
import sys
import time
from collections.abc import Mapping
from pathlib import Path

import akshare as ak
import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.data_fetcher import fetch_fund_nav_from_akshare, write_nav_csv_with_metadata

DATA_DIR = _ROOT / "data" / "historical"
NAV_DIR = DATA_DIR / "nav"
NAV_DIR.mkdir(exist_ok=True)

POLICY_KW = "半导体|芯片|人工智能|AI|军工|国防|医药|医疗|新能源|光伏|消费|碳中和|数字经济|信创|机器人|智能驾驶|算力"

INDUSTRY_MAP = {
    "半导体/芯片": "半导体|芯片",
    "AI/机器人": "人工智能|AI|机器人|智能驾驶",
    "新能源": "新能源|光伏|碳中和",
    "军工": "军工|国防",
    "医药医疗": "医药|医疗",
    "消费": "消费",
    "数字经济": "数字经济|信创|算力",
}


def build_policy_universe(top_per_industry: int = 5) -> list[str]:
    """从全量基金中筛选国内政策利好基金，按行业取Top N。"""
    print("[1/3] 拉取全量基金列表...")
    df = ak.fund_open_fund_rank_em(symbol="全部")
    df.columns = [
        "rank", "code", "name", "date", "nav", "acc_nav",
        "daily_chg", "chg_1w", "chg_1m", "chg_3m", "chg_6m",
        "chg_1y", "chg_2y", "chg_3y", "chg_ytd", "chg_since", "fee", "fee_rate",
    ]
    df["code"] = df["code"].astype(str).str.zfill(6)

    policy = df[df["name"].astype(str).str.contains(POLICY_KW, na=False)].copy()
    print(f"  政策利好匹配: {len(policy)}")

    # 去重A/C份额
    deduped: dict[str, tuple[str, str, float]] = {}
    for _, row in policy.iterrows():
        code = row["code"]
        name = str(row["name"])
        base = name.replace("（", "(").split("(")[0].strip()
        base = re.sub(r"[ABC]$", "", base).strip()
        if base not in deduped or code > deduped[base][0]:
            deduped[base] = (code, name, row["chg_1y"])

    print(f"  去重后: {len(deduped)}")

    # 按行业分组取Top N
    selected: list[str] = []
    for ind_name, kw in INDUSTRY_MAP.items():
        items = []
        for base, (c, n, chg) in deduped.items():
            if re.search(kw, n):
                chg_val = float(chg) if pd.notna(chg) else 0.0
                items.append((c, n, chg_val))
        items.sort(key=lambda x: x[2], reverse=True)
        top = items[:top_per_industry]
        selected.extend([c for c, _, _ in top])
        print(f"  {ind_name}: {len(items)}只 → {len(top)}只")
        for c, n, chg in top:
            print(f"    {c} {n[:30]} 1年{chg:+.1f}%")

    print(f"  国内政策基金选取: {len(selected)} 只")
    return selected


def fetch_nav(
    code: str,
    *,
    source_metadata: Mapping[str, object] | None = None,
) -> bool:
    """拉取单只基金净值，存CSV。返回是否成功。"""
    cache = NAV_DIR / f"{code}.csv"
    if cache.exists():
        return True
    try:
        df = fetch_fund_nav_from_akshare(code, source_metadata=source_metadata)
        if len(df) >= 120:
            write_nav_csv_with_metadata(df, cache, source_metadata=source_metadata)
            return True
    except Exception:
        pass
    return False


def fetch_all_nav(
    codes: list[str],
    *,
    source_metadata: Mapping[str, object] | None = None,
) -> int:
    """批量拉取净值。返回新增数量。"""
    print(f"[2/3] 拉取 {len(codes)} 只基金净值...")
    new_count = 0
    for i, code in enumerate(codes):
        if fetch_nav(code, source_metadata=source_metadata):
            new_count += 1
        if (i + 1) % 10 == 0:
            print(f"  {i+1}/{len(codes)} (新增{new_count})")
        time.sleep(0.3)
    print(f"  完成: 新增{new_count}")
    return new_count


def update_universe_csv(policy_codes: list[str]) -> None:
    """更新 funds_universe.csv，加入政策利好基金。"""
    existing = DATA_DIR / "funds_universe.csv"
    if existing.exists():
        old = pd.read_csv(existing)
        old["code"] = old["code"].astype(str).str.zfill(6)
    else:
        old = pd.DataFrame(columns=["code", "name", "type"])

    # 拉取新基金的元信息
    df = ak.fund_open_fund_rank_em(symbol="全部")
    df.columns = [
        "rank", "code", "name", "date", "nav", "acc_nav",
        "daily_chg", "chg_1w", "chg_1m", "chg_3m", "chg_6m",
        "chg_1y", "chg_2y", "chg_3y", "chg_ytd", "chg_since", "fee", "fee_rate",
    ]
    df["code"] = df["code"].astype(str).str.zfill(6)

    new_rows = []
    for code in policy_codes:
        if code in old["code"].values:
            continue
        row = df[df["code"] == code]
        if not row.empty:
            name = str(row.iloc[0]["name"])
            # 判断行业类型
            ftype = "policy_other"
            for ind, kw in INDUSTRY_MAP.items():
                if kw in name:
                    ftype = f"policy_{ind}"
                    break
            new_rows.append({"code": code, "name": name, "type": ftype})

    if new_rows:
        combined = pd.concat([old, pd.DataFrame(new_rows)], ignore_index=True)
        combined.to_csv(existing, index=False)
        print(f"[3/3] 更新 universe: +{len(new_rows)} 只, 共 {len(combined)} 只")
    else:
        print(f"[3/3] 无需更新 universe")


def main() -> None:
    codes = build_policy_universe(top_per_industry=5)
    fetch_all_nav(codes)
    update_universe_csv(codes)
    print(f"\n数据目录: {DATA_DIR}")


if __name__ == "__main__":
    main()
