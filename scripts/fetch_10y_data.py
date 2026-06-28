"""拉取近10年基金净值 + 基准指数 + 经理历史，存本地 CSV。

用法：
    python scripts/fetch_10y_data.py           # 默认 100 只
    python scripts/fetch_10y_data.py --sample 150
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

DATA_DIR = _ROOT / "data" / "historical"
DATA_DIR.mkdir(parents=True, exist_ok=True)


# ── 基金列表 ──────────────────────────────────────────────────────────────

def fetch_fund_universe(sample_size: int = 100, seed: int = 42) -> list[dict]:
    """拉取 QDII 基金宇宙，去重后按类型分层抽样。"""
    import akshare as ak
    rng = np.random.RandomState(seed)

    print("[1/5] 拉取基金列表...")
    df = ak.fund_open_fund_rank_em(symbol="全部")
    df.columns = [
        "rank", "code", "name", "date", "nav", "acc_nav",
        "daily_chg", "chg_1w", "chg_1m", "chg_3m", "chg_6m",
        "chg_1y", "chg_2y", "chg_3y", "chg_ytd", "chg_since", "fee", "fee_rate",
    ]
    qdii = df[df["name"].astype(str).str.contains(
        "全球|QDII|海外|美国|纳斯达克|标普|亚太|欧洲|日本|印度|科技互联|恒生|日经|德国|越南|印尼", na=False
    )].copy()

    # 去重：A/C 份额取代码较大的（通常是 C）
    seen: dict[str, str] = {}
    name_map: dict[str, str] = {}
    for _, row in qdii.iterrows():
        code = str(row["code"]).zfill(6)
        name = str(row["name"]).replace("（", "(").split("(")[0].strip()
        # 去掉 A/C 后缀做分组
        base_name = name.replace("C", "").replace("A", "").strip()
        if base_name not in seen or code > seen[base_name]:
            seen[base_name] = code
            name_map[code] = str(row["name"])

    all_codes = list(seen.values())

    # 按类型分层
    BOND_KW = ["债券", "收益", "高息", "投资级", "美元债"]
    PASSIVE_KW = ["纳斯达克", "标普", "500", "100", "ETF", "指数", "LOF", "恒生", "日经"]
    ACTIVE_KW = ["精选", "优选", "成长", "价值", "机会", "全球配置"]

    def classify(name: str) -> str:
        if any(kw in name for kw in BOND_KW):
            return "bond"
        if any(kw in name for kw in PASSIVE_KW):
            return "passive"
        if any(kw in name for kw in ACTIVE_KW):
            return "active"
        return "other"

    by_type: dict[str, list[str]] = {"bond": [], "passive": [], "active": [], "other": []}
    for code in all_codes:
        by_type[classify(name_map.get(code, ""))].append(code)

    # 分层抽样
    sampled: list[str] = []
    min_per_type = max(10, sample_size // 4)
    for t, codes in by_type.items():
        n = min(min_per_type, len(codes))
        if n > 0:
            sampled.extend(rng.choice(codes, size=n, replace=False).tolist())

    remaining = [c for c in all_codes if c not in sampled]
    if len(sampled) < sample_size and remaining:
        extra = rng.choice(remaining, size=min(sample_size - len(sampled), len(remaining)), replace=False)
        sampled.extend(extra.tolist())

    result = []
    for code in sampled[:sample_size]:
        name = name_map.get(code, "")
        result.append({"code": code, "name": name, "type": classify(name)})

    print(f"  QDII 总量 {len(all_codes)}，抽样 {len(result)} 只")
    for t in ["bond", "passive", "active", "other"]:
        cnt = sum(1 for r in result if r["type"] == t)
        print(f"    {t}: {cnt}")
    return result


# ── 净值拉取 ──────────────────────────────────────────────────────────────

def fetch_nav_10y(code: str, years: int = 10) -> pd.DataFrame | None:
    """拉取单只基金近 N 年净值。"""
    import akshare as ak
    try:
        df = ak.fund_open_fund_info_em(symbol=code, indicator="单位净值走势", period="成立来")
        if df is None or df.empty:
            return None
        df.columns = ["date", "nav", "daily_return_pct"]
        df["date"] = pd.to_datetime(df["date"])
        df["nav"] = pd.to_numeric(df["nav"], errors="coerce")
        df = df.dropna(subset=["nav"]).sort_values("date").reset_index(drop=True)
        cutoff = datetime.now() - timedelta(days=years * 365)
        df = df[df["date"] >= cutoff].reset_index(drop=True)
        if len(df) < 120:
            return None
        return df
    except Exception:
        return None


def fetch_all_nav(funds: list[dict], years: int = 10) -> dict[str, pd.DataFrame]:
    """批量拉取净值，存 CSV。"""
    nav_dir = DATA_DIR / "nav"
    nav_dir.mkdir(exist_ok=True)

    print(f"[2/5] 拉取 {len(funds)} 只基金 {years} 年净值...")
    data: dict[str, pd.DataFrame] = {}
    skipped = 0
    for i, fund in enumerate(funds):
        code = fund["code"]

        # 检查本地缓存
        cache = nav_dir / f"{code}.csv"
        if cache.exists():
            df = pd.read_csv(cache, parse_dates=["date"])
            if len(df) >= 120:
                data[code] = df
                continue

        df = fetch_nav_10y(code, years)
        if df is not None:
            df.to_csv(cache, index=False)
            data[code] = df
        else:
            skipped += 1

        if (i + 1) % 20 == 0:
            print(f"  {i+1}/{len(funds)} 完成 ({len(data)} 有效, {skipped} 跳过)")
        time.sleep(0.3)

    print(f"  有效: {len(data)}, 跳过: {skipped}")
    return data


# ── 基准指数 ──────────────────────────────────────────────────────────────

def fetch_benchmark() -> pd.DataFrame:
    """拉取标普500ETF（513500）作为基准。"""
    import akshare as ak
    cache = DATA_DIR / "benchmark_sp500.csv"
    if cache.exists():
        df = pd.read_csv(cache, parse_dates=["date"])
        print(f"[3/5] 基准指数从缓存加载: {len(df)} 条")
        return df

    print("[3/5] 拉取基准指数（标普500ETF 513500）...")
    df = ak.fund_etf_hist_sina(symbol="sh513500")
    df["date"] = pd.to_datetime(df["date"])
    df["close"] = pd.to_numeric(df["close"], errors="coerce")
    df = df[["date", "close"]].dropna().sort_values("date").reset_index(drop=True)
    df.to_csv(cache, index=False)
    print(f"  {len(df)} 条, {df['date'].iloc[0]} ~ {df['date'].iloc[-1]}")
    return df


# ── 牛熊市划分 ──────────────────────────────────────────────────────────────

def classify_regimes(bench: pd.DataFrame) -> pd.DataFrame:
    """按月划分牛熊市。

    方法：每月末基准收盘价 vs 3个月前。
    - 涨幅 > 5%  → 牛市
    - 跌幅 > 5%  → 熊市
    - 其间        → 震荡
    """
    cache = DATA_DIR / "regimes.csv"
    if cache.exists():
        return pd.read_csv(cache)

    print("[4/5] 划分牛熊市...")

    # 按月末重采样
    monthly = bench.set_index("date").resample("M").last().dropna()
    monthly["close"] = monthly["close"].astype(float)

    # 3个月动量
    monthly["mom_3m"] = monthly["close"].pct_change(3) * 100

    # 分类
    def classify(mom):
        if pd.isna(mom):
            return "unknown"
        if mom > 5:
            return "bull"
        elif mom < -5:
            return "bear"
        else:
            return "neutral"

    monthly["regime"] = monthly["mom_3m"].apply(classify)

    result = monthly.reset_index()[["date", "close", "mom_3m", "regime"]]
    result.to_csv(cache, index=False)

    # 统计
    for regime in ["bull", "neutral", "bear"]:
        cnt = (result["regime"] == regime).sum()
        print(f"  {regime}: {cnt} 个月")

    return result


# ── 经理历史 ──────────────────────────────────────────────────────────────

def fetch_manager_history(funds: list[dict]) -> pd.DataFrame:
    """拉取基金经理历史数据。"""
    import akshare as ak
    cache = DATA_DIR / "managers.csv"
    if cache.exists():
        df = pd.read_csv(cache)
        print(f"[5/5] 经理数据从缓存加载: {len(df)} 条")
        return df

    print("[5/5] 拉取基金经理数据...")
    df = ak.fund_manager_em()
    df["现任基金代码"] = df["现任基金代码"].astype(str).str.zfill(6)

    # 只保留与我们基金相关的经理
    fund_codes = set(f["code"] for f in funds)
    related = df[df["现任基金代码"].isin(fund_codes)]

    # 也保留这些经理管理的所有基金（看历史）
    manager_names = set(related["姓名"].unique())
    full = df[df["姓名"].isin(manager_names)].copy()

    full.to_csv(cache, index=False)
    print(f"  相关经理 {len(manager_names)} 人，记录 {len(full)} 条")
    return full


# ── 汇总报告 ──────────────────────────────────────────────────────────────

def print_summary(funds: list[dict], nav_data: dict[str, pd.DataFrame], regimes: pd.DataFrame) -> None:
    print()
    print("=" * 60)
    print("数据汇总")
    print("=" * 60)

    # 净值历史长度分布
    lengths = [len(df) for df in nav_data.values()]
    print(f"\n净值历史: {len(nav_data)} 只基金")
    print(f"  中位数: {np.median(lengths):.0f} 天 ({np.median(lengths)/252:.1f} 年)")
    print(f"  最短: {min(lengths)} 天, 最长: {max(lengths)} 天")

    # 10 年覆盖
    has_10y = sum(1 for df in nav_data.values() if len(df) >= 2000)
    has_5y = sum(1 for df in nav_data.values() if len(df) >= 1000)
    has_3y = sum(1 for df in nav_data.values() if len(df) >= 500)
    print(f"  10年+: {has_10y}, 5年+: {has_5y}, 3年+: {has_3y}")

    # 按类型
    for ftype in ["bond", "passive", "active", "other"]:
        codes = [f["code"] for f in funds if f["type"] == ftype]
        valid = [c for c in codes if c in nav_data]
        print(f"  {ftype}: {len(valid)}/{len(codes)} 有效")

    # 牛熊市分布
    print(f"\n牛熊市分布 (标普500):")
    for regime in ["bull", "neutral", "bear"]:
        months = regimes[regimes["regime"] == regime]
        if not months.empty:
            print(f"  {regime}: {len(months)} 个月, "
                  f"{months['date'].iloc[0].strftime('%Y-%m')} ~ {months['date'].iloc[-1].strftime('%Y-%m')}")


# ── 主入口 ────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="拉取10年基金历史数据")
    parser.add_argument("--sample", type=int, default=100, help="基金抽样数")
    parser.add_argument("--years", type=int, default=10, help="历史年数")
    args = parser.parse_args()

    # 1. 基金列表
    funds = fetch_fund_universe(args.sample)

    # 保存基金元信息
    pd.DataFrame(funds).to_csv(DATA_DIR / "funds_universe.csv", index=False)

    # 2. 净值
    nav_data = fetch_all_nav(funds, args.years)

    # 3. 基准指数
    bench = fetch_benchmark()

    # 4. 牛熊市
    regimes = classify_regimes(bench)

    # 5. 经理
    managers = fetch_manager_history(funds)

    # 6. 汇总
    print_summary(funds, nav_data, regimes)

    print(f"\n数据保存在: {DATA_DIR}")


if __name__ == "__main__":
    main()
