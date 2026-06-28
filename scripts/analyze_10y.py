"""10年基金分析：逐年牛熊划分、基金经理操作评估、更替影响。

用法：
    python scripts/analyze_10y.py              # 全部分析
    python scripts/analyze_10y.py --year 2024  # 只看某年
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

DATA_DIR = _ROOT / "data" / "historical"


# ── 数据加载 ──────────────────────────────────────────────────────────────

def load_nav(code: str) -> pd.DataFrame | None:
    p = DATA_DIR / "nav" / f"{str(code).zfill(6)}.csv"
    if not p.exists():
        return None
    df = pd.read_csv(p, parse_dates=["date"])
    return df.sort_values("date").reset_index(drop=True)


def load_all_nav() -> dict[str, pd.DataFrame]:
    nav_dir = DATA_DIR / "nav"
    data = {}
    for f in nav_dir.glob("*.csv"):
        code = str(f.stem).zfill(6)
        df = pd.read_csv(f, parse_dates=["date"]).sort_values("date").reset_index(drop=True)
        if len(df) >= 120:
            data[code] = df
    return data


def load_regimes() -> pd.DataFrame:
    df = pd.read_csv(DATA_DIR / "regimes.csv", parse_dates=["date"])
    return df


def load_funds() -> pd.DataFrame:
    df = pd.read_csv(DATA_DIR / "funds_universe.csv")
    df["code"] = df["code"].astype(str).str.zfill(6)
    return df


def load_managers() -> pd.DataFrame:
    return pd.read_csv(DATA_DIR / "managers.csv")


# ── 年度收益计算 ──────────────────────────────────────────────────────────

def yearly_returns(nav_data: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """计算每只基金每年的收益率。"""
    records = []
    for code, df in nav_data.items():
        df = df.set_index("date")
        for year in range(2015, 2027):
            year_df = df[df.index.year == year]
            if len(year_df) < 20:
                continue
            ret = (year_df["nav"].iloc[-1] / year_df["nav"].iloc[0] - 1) * 100
            # 年内最大回撤
            cummax = year_df["nav"].cummax()
            drawdown = ((year_df["nav"] - cummax) / cummax).min() * 100
            # 年内波动率（年化）
            daily_rets = year_df["nav"].pct_change().dropna()
            vol = daily_rets.std() * np.sqrt(252) * 100
            records.append({
                "code": str(code),
                "year": year,
                "return_pct": round(ret, 2),
                "max_drawdown": round(drawdown, 2),
                "volatility": round(vol, 2),
                "days": len(year_df),
            })
    return pd.DataFrame(records)


# ── 逐年牛熊表现 ──────────────────────────────────────────────────────────

def yearly_regime_analysis(regimes: pd.DataFrame, yearly_df: pd.DataFrame, funds: pd.DataFrame) -> None:
    """逐年分析：哪些年是牛/熊，各类基金表现如何。"""
    print("=" * 70)
    print("逐年牛熊市分析（标普500基准）")
    print("=" * 70)

    # 年度 regime 统计
    regimes["year"] = regimes["date"].dt.year
    for year in range(2015, 2027):
        yr = regimes[regimes["year"] == year]
        if yr.empty:
            continue
        bull = (yr["regime"] == "bull").sum()
        neutral = (yr["regime"] == "neutral").sum()
        bear = (yr["regime"] == "bear").sum()
        # 年度基准收益
        if len(yr) >= 2:
            bench_ret = (yr["close"].iloc[-1] / yr["close"].iloc[0] - 1) * 100
        else:
            bench_ret = 0

        label = "牛市" if bull > neutral and bull > bear else ("熊市" if bear > neutral and bear > bull else "震荡")
        print(f"\n{year} ({label}): 牛{bull}月 震{neutral}月 熊{bear}月 | 基准 {bench_ret:+.1f}%")

        # 该年各类基金表现
        yr_data = yearly_df[yearly_df["year"] == year]
        if yr_data.empty:
            continue

        merged = yr_data.merge(funds[["code", "type"]], on="code", how="left")
        for ftype in ["passive", "active", "bond", "other"]:
            subset = merged[merged["type"] == ftype]
            if subset.empty:
                continue
            median_ret = subset["return_pct"].median()
            mean_ret = subset["return_pct"].mean()
            best = subset.nlargest(3, "return_pct")
            worst = subset.nsmallest(3, "return_pct")
            print(f"  {ftype:8s}: 中位数{median_ret:+.1f}% 均值{mean_ret:+.1f}% "
                  f"| 最佳 {best.iloc[0]['code']}({best.iloc[0]['return_pct']:+.1f}%) "
                  f"| 最差 {worst.iloc[0]['code']}({worst.iloc[0]['return_pct']:+.1f}%)")


# ── 基金经理分析 ──────────────────────────────────────────────────────────

def manager_analysis(managers: pd.DataFrame, yearly_df: pd.DataFrame, funds: pd.DataFrame) -> None:
    """分析基金经理：任期、规模、历史最佳回报与当前基金表现的关系。"""
    print()
    print("=" * 70)
    print("基金经理分析")
    print("=" * 70)

    # 关联基金类型
    fund_type_map = dict(zip(funds["code"], funds["type"]))

    # 按经理聚合
    manager_names = managers["姓名"].unique()
    print(f"\n相关经理: {len(manager_names)} 人")

    # 经理质量指标
    manager_stats = []
    for name in manager_names:
        m = managers[managers["姓名"] == name]
        row = m.iloc[0]
        fund_codes_str = str(row.get("现任基金代码", ""))
        # 经理管理的基金在我们的宇宙中
        my_funds = [c for c in fund_codes_str.split(",") if c in fund_type_map]

        # 该经理管理基金的历史表现
        fund_perfs = []
        for code in my_funds:
            code = code.strip().zfill(6)
            fund_yearly = yearly_df[yearly_df["code"] == code]
            if not fund_yearly.empty:
                fund_perfs.append({
                    "code": code,
                    "median_return": fund_yearly["return_pct"].median(),
                    "worst_year": fund_yearly["return_pct"].min(),
                    "best_year": fund_yearly["return_pct"].max(),
                    "years": len(fund_yearly),
                })

        if fund_perfs:
            avg_median = np.mean([f["median_return"] for f in fund_perfs])
            avg_worst = np.min([f["worst_year"] for f in fund_perfs])
            manager_stats.append({
                "name": name,
                "company": str(row.get("所属公司", "")),
                "tenure_days": int(row.get("累计从业时间", 0)),
                "aum": float(row.get("现任基金资产总规模", 0)),
                "best_return": float(row.get("现任基金最佳回报", 0)),
                "my_funds": len(my_funds),
                "avg_median_return": round(avg_median, 2),
                "worst_year": round(avg_worst, 2),
            })

    if not manager_stats:
        print("无足够数据")
        return

    ms = pd.DataFrame(manager_stats).sort_values("avg_median_return", ascending=False)

    print(f"\n{'经理':>8s} {'公司':>10s} {'从业天数':>6s} {'AUM亿':>6s} {'最佳回报':>6s} "
          f"{'管理只数':>4s} {'年化中位':>6s} {'最差年':>6s}")
    print("-" * 70)
    for _, r in ms.head(20).iterrows():
        print(f"{r['name']:>8s} {r['company'][:6]:>10s} {r['tenure_days']:>6d} "
              f"{r['aum']:>6.1f} {r['best_return']:>6.1f} "
              f"{r['my_funds']:>4d} {r['avg_median_return']:>+6.1f}% {r['worst_year']:>+6.1f}%")

    # 经理更替影响：看同一只基金不同时期表现
    print(f"\n经理更替影响分析:")
    for _, fund in funds.iterrows():
        code = fund["code"]
        name = fund["name"][:20]
        nav = load_nav(code)
        if nav is None or len(nav) < 500:
            continue

        # 找管理该基金的经理
        mgrs = managers[managers["现任基金代码"].astype(str).str.contains(code, na=False)]
        if len(mgrs) < 2:
            continue

        print(f"\n  {code} {name}:")
        for _, mgr in mgrs.iterrows():
            tenure = int(mgr.get("累计从业时间", 0))
            best = float(mgr.get("现任基金最佳回报", 0))
            print(f"    {mgr['姓名']} (从业{tenure}天, 最佳{best:.1f}%, AUM {mgr.get('现任基金资产总规模', 0):.1f}亿)")


# ── 基金经理操作风格 ──────────────────────────────────────────────────────

def manager_style_analysis(nav_data: dict[str, pd.DataFrame], funds: pd.DataFrame) -> None:
    """通过净值走势推断经理操作风格。"""
    print()
    print("=" * 70)
    print("基金经理操作风格分析（净值推断）")
    print("=" * 70)

    records = []
    for code, df in nav_data.items():
        if len(df) < 500:
            continue
        fund_info = funds[funds["code"] == code]
        ftype = fund_info.iloc[0]["type"] if not fund_info.empty else "unknown"

        # 计算风格指标
        daily_ret = df.set_index("date")["nav"].pct_change().dropna()

        # 1. 换手率代理：日收益波动 vs 月收益波动
        monthly = df.set_index("date")["nav"].resample("M").last().dropna().pct_change().dropna()
        if len(monthly) < 12:
            continue

        # 2. 择时能力：牛市 beta vs 熊市 beta
        # 用 3 月滚动收益判断牛熊
        rolling_3m = df.set_index("date")["nav"].pct_change(60).dropna()
        bull_mask = rolling_3m > 0.05
        bear_mask = rolling_3m < -0.05

        # 3. 攻击性：牛市涨幅 / 基准牛市涨幅（proxy 用自身波动率）
        ann_vol = daily_ret.std() * np.sqrt(252) * 100
        ann_ret = (df["nav"].iloc[-1] / df["nav"].iloc[0]) ** (252 / len(df)) - 1
        ann_ret *= 100

        # 4. 最大回撤
        cummax = df["nav"].cummax()
        max_dd = ((df["nav"] - cummax) / cummax).min() * 100

        # 5. 回撤修复速度
        in_dd = df["nav"] < cummax
        dd_periods = []
        count = 0
        for v in in_dd:
            if v:
                count += 1
            elif count > 0:
                dd_periods.append(count)
                count = 0
        avg_dd_days = np.mean(dd_periods) if dd_periods else 0

        records.append({
            "code": code,
            "type": ftype,
            "ann_return": round(ann_ret, 2),
            "ann_vol": round(ann_vol, 2),
            "sharpe_proxy": round(ann_ret / ann_vol if ann_vol > 0 else 0, 2),
            "max_drawdown": round(max_dd, 2),
            "avg_dd_recovery_days": round(avg_dd_days, 0),
            "years": round(len(df) / 252, 1),
        })

    if not records:
        print("无足够数据")
        return

    style_df = pd.DataFrame(records).sort_values("sharpe_proxy", ascending=False)

    # 按类型展示 Top 基金
    for ftype in ["passive", "active", "bond", "other"]:
        subset = style_df[style_df["type"] == ftype]
        if subset.empty:
            continue

        print(f"\n{ftype} 基金风格排名 (按 Sharpe):")
        print(f"  {'代码':>6s} {'年化收益':>8s} {'年化波动':>8s} {'Sharpe':>6s} {'最大回撤':>8s} {'回撤修复天':>8s} {'历史年':>5s}")
        for _, r in subset.head(10).iterrows():
            print(f"  {r['code']:>6s} {r['ann_return']:>+7.1f}% {r['ann_vol']:>7.1f}% "
                  f"{r['sharpe_proxy']:>6.2f} {r['max_drawdown']:>+7.1f}% {r['avg_dd_recovery_days']:>8.0f} {r['years']:>5.1f}")


# ── 稳定性分析 ──────────────────────────────────────────────────────────

def stability_analysis(nav_data: dict[str, pd.DataFrame], funds: pd.DataFrame) -> None:
    """找出每年都在前 50% 的基金——真正的长跑选手。"""
    print()
    print("=" * 70)
    print("稳定性分析：每年都排前 50% 的基金")
    print("=" * 70)

    yearly_df = yearly_returns(nav_data)
    fund_type_map = dict(zip(funds["code"], funds["type"]))

    for ftype in ["passive", "active", "bond", "other"]:
        codes = [c for c, t in fund_type_map.items() if t == ftype]
        type_yearly = yearly_df[yearly_df["code"].isin(codes)]

        # 每年排名
        consistent = []
        for code in codes:
            fund_yr = type_yearly[type_yearly["code"] == code]
            if len(fund_yr) < 3:
                continue

            ranks = []
            for _, row in fund_yr.iterrows():
                yr_subset = type_yearly[type_yearly["year"] == row["year"]]
                if len(yr_subset) < 3:
                    continue
                rank = (yr_subset["return_pct"] <= row["return_pct"]).mean()
                ranks.append(rank)

            if len(ranks) >= 3:
                avg_rank = np.mean(ranks)
                min_rank = min(ranks)
                max_rank = max(ranks)
                # 稳定性 = 每年都在前 50%
                always_top_half = all(r >= 0.5 for r in ranks)
                consistent.append({
                    "code": code,
                    "years": len(ranks),
                    "avg_rank": round(avg_rank * 100, 0),
                    "min_rank": round(min_rank * 100, 0),
                    "max_rank": round(max_rank * 100, 0),
                    "stable": always_top_half,
                })

        if not consistent:
            continue

        cdf = pd.DataFrame(consistent).sort_values("avg_rank", ascending=False)
        stable = cdf[cdf["stable"] == True]

        print(f"\n{ftype}: {len(stable)}/{len(cdf)} 只每年都排前 50%")
        if not stable.empty:
            for _, r in stable.head(5).iterrows():
                print(f"  {r['code']}: 平均排名{r['avg_rank']:.0f}% 最差{r['min_rank']:.0f}% ({r['years']}年)")


# ── 主入口 ────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="10年基金深度分析")
    parser.add_argument("--year", type=int, default=0, help="只看某一年")
    args = parser.parse_args()

    # 加载数据
    print("加载数据...")
    nav_data = load_all_nav()
    regimes = load_regimes()
    funds = load_funds()
    managers = load_managers()
    print(f"  净值: {len(nav_data)} 只, regime: {len(regimes)} 月, 经理: {len(managers)} 条\n")

    # 计算年度收益
    yearly_df = yearly_returns(nav_data)

    # 1. 逐年牛熊
    yearly_regime_analysis(regimes, yearly_df, funds)

    # 2. 基金经理
    manager_analysis(managers, yearly_df, funds)

    # 3. 操作风格
    manager_style_analysis(nav_data, funds)

    # 4. 稳定性
    stability_analysis(nav_data, funds)


if __name__ == "__main__":
    main()
