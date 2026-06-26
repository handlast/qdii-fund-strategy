"""因子权重穷举回测：找到最优的基金经理/规模/Sharpe 等权重组合。

逻辑：
1. 用历史数据对 QDII 基金做筛选
2. 穷举不同权重组合，每组合选出 top 5 基金
3. 计算选出基金未来 1 年的实际收益
4. 输出最优权重组合

用法：
    python tools/factor_backtest.py              # 验证 2025 年
    python tools/factor_backtest.py --year 2024  # 验证 2024 年
"""

from __future__ import annotations

import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.utils import fetch_fund_nav, calc_risk_metrics

sys.path.insert(0, str(_ROOT / "_libs"))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


# ── 因子定义 ──────────────────────────────────────────────────────────────

FACTORS = ["sharpe", "mgr_tenure", "fund_size", "max_drawdown", "manager_importance"]

# 每个因子的候选权重（归一化前）
WEIGHT_CANDIDATES: dict[str, list[float]] = {
    "sharpe": [0.10, 0.20, 0.30, 0.40],
    "mgr_tenure": [0.05, 0.10, 0.15, 0.20],
    "fund_size": [0.05, 0.10, 0.15],
    "max_drawdown": [0.05, 0.10, 0.15],
    "manager_importance": [0.00, 0.05, 0.10, 0.15, 0.20],
}


def normalize_score(series: pd.Series, low: float, high: float, invert: bool = False) -> pd.Series:
    clipped = series.clip(low, high)
    score = (clipped - low) / (high - low) * 100
    return 100 - score if invert else score


def classify_manager_importance(fund_type: str, fund_name: str) -> tuple[float, str]:
    ft = (fund_type + fund_name).lower()
    index_keywords = (
        "指数", "etf", "被动", "index", "标普", "s&p", "纳斯达克", "nasdaq",
        "纳指", "恒生", "hang seng", "日经", "nikkei", "dax", "msci",
        "中证", "沪深300", "罗素", "russell",
    )
    if any(k in ft for k in index_keywords):
        return 0.0, "指数型"
    theme_keywords = ("新能源", "芯片", "半导体", "电力", "有色", "医药", "消费", "科技互联网")
    if any(k in ft for k in theme_keywords):
        return 0.4, "主题型"
    return 0.8, "主动型"


def build_fund_universe() -> pd.DataFrame:
    """构建回测用的基金宇宙（带所有因子原始值）。"""
    import akshare as ak

    print("获取 QDII 基金列表...")
    qdii = ak.fund_name_em()
    cols = list(qdii.columns)
    qdii = qdii.rename(columns={cols[0]: "fund_code", cols[2]: "fund_name", cols[3]: "fund_type"})
    qdii["fund_code"] = qdii["fund_code"].astype(str).str.zfill(6)
    qdii = qdii[qdii["fund_type"].astype(str).str.contains("QDII", na=False)].reset_index(drop=True)

    print("获取基金排名数据...")
    rank = ak.fund_open_fund_rank_em(symbol="全部")
    rcols = list(rank.columns)
    r_rename: dict[str, str] = {}
    for c in rcols:
        cl = str(c)
        if "代码" in cl:
            r_rename[c] = "fund_code"
        elif "近1年" in cl or "近12月" in cl:
            r_rename[c] = "return_1y"
        elif "近3年" in cl or "近36月" in cl:
            r_rename[c] = "return_3y"
    rank = rank.rename(columns=r_rename)
    rank["fund_code"] = rank["fund_code"].astype(str).str.zfill(6)
    for col in ("return_1y", "return_3y"):
        if col in rank.columns:
            rank[col] = pd.to_numeric(rank[col], errors="coerce")

    print("获取基金经理数据...")
    mgr = ak.fund_manager_em()
    mcols = list(mgr.columns)
    m_rename: dict[str, str] = {}
    for c in mcols:
        cl = str(c)
        if "代码" in cl:
            m_rename[c] = "fund_code"
        elif "从业时间" in cl:
            m_rename[c] = "tenure_days"
        elif "总规模" in cl:
            m_rename[c] = "aum_billion"
    mgr = mgr.rename(columns=m_rename)
    mgr["fund_code"] = mgr["fund_code"].astype(str).str.zfill(6)
    mgr["tenure_days"] = pd.to_numeric(mgr["tenure_days"], errors="coerce")
    mgr["aum_billion"] = pd.to_numeric(mgr["aum_billion"], errors="coerce")
    mgr["tenure_years"] = mgr["tenure_days"] / 365.0
    mgr_agg = mgr.sort_values("tenure_years", ascending=False).drop_duplicates("fund_code")

    merged = qdii.merge(rank[["fund_code", "return_1y", "return_3y"]], on="fund_code", how="left")
    merged = merged.merge(mgr_agg[["fund_code", "tenure_years", "aum_billion"]], on="fund_code", how="left")

    # 硬过滤
    merged = merged[merged["aum_billion"].between(5, 50) & merged["return_3y"].notna()].copy()
    print(f"硬过滤后: {len(merged)} 只")

    # 经理重要性
    merged[["mgr_importance", "mgr_type"]] = merged.apply(
        lambda r: pd.Series(classify_manager_importance(str(r["fund_type"]), str(r["fund_name"]))),
        axis=1,
    )

    return merged.reset_index(drop=True)


def compute_factors(funds: pd.DataFrame, eval_year: int = 2025) -> pd.DataFrame:
    """对每只基金计算 Sharpe 和 MaxDD（用 eval_year 之前的数据）。"""
    rows: list[dict[str, object]] = []
    total = len(funds)
    for i, (_, row) in enumerate(funds.iterrows(), 1):
        code = str(row["fund_code"])
        if i % 10 == 0 or i == total:
            print(f"  计算因子 {i}/{total}")
        nav_df = fetch_fund_nav(code, years=5)
        if nav_df is None or nav_df.empty:
            continue
        nav_df["date"] = pd.to_datetime(nav_df["date"])
        # 用 eval_year 之前的数据算因子
        cutoff = pd.Timestamp(f"{eval_year}-01-01")
        hist = nav_df[nav_df["date"] < cutoff]
        if len(hist) < 252:
            continue
        metrics = calc_risk_metrics(hist)
        # 未来 1 年收益（eval_year 全年）
        future = nav_df[(nav_df["date"] >= cutoff) & (nav_df["date"] < pd.Timestamp(f"{eval_year + 1}-01-01"))]
        if future.empty:
            continue
        future_ret = float(future["nav"].iloc[-1]) / float(future["nav"].iloc[0]) - 1
        rows.append({
            "fund_code": code,
            "fund_name": row["fund_name"],
            "fund_type": row["fund_type"],
            "sharpe": metrics.get("sharpe", 0.0),
            "max_drawdown": metrics.get("max_drawdown", 0.0),
            "tenure_years": row.get("tenure_years", 0.0),
            "aum_billion": row.get("aum_billion", 10.0),
            "mgr_importance": row.get("mgr_importance", 0.5),
            "future_return": future_ret,
        })
    return pd.DataFrame(rows)


def score_and_select(
    df: pd.DataFrame,
    weights: dict[str, float],
    top_n: int = 5,
) -> pd.DataFrame:
    """按给权重量化打分，选出 top N。"""
    df = df.copy()
    df["s_sharpe"] = normalize_score(df["sharpe"], 0.0, 2.0)
    df["s_tenure"] = normalize_score(df["tenure_years"], 0.0, 10.0)
    df["s_size"] = normalize_score(df["aum_billion"], 2.0, 50.0)
    df["s_dd"] = normalize_score(df["max_drawdown"], -0.50, -0.05, invert=True)
    df["s_mgr_imp"] = df["mgr_importance"] * 100

    df["total_score"] = (
        df["s_sharpe"] * weights["sharpe"]
        + df["s_tenure"] * weights["mgr_tenure"]
        + df["s_size"] * weights["fund_size"]
        + df["s_dd"] * weights["max_drawdown"]
        + df["s_mgr_imp"] * weights["manager_importance"]
    )
    return df.nlargest(top_n, "total_score")


def run_backtest_by_type(factor_df: pd.DataFrame, eval_year: int = 2025) -> None:
    """按基金类型分别穷举权重。"""
    type_labels = {
        "主动型": factor_df[factor_df["mgr_importance"] >= 0.7],
        "主题型": factor_df[factor_df["mgr_importance"].between(0.3, 0.6)],
        "指数型": factor_df[factor_df["mgr_importance"] < 0.1],
    }

    keys = list(WEIGHT_CANDIDATES.keys())
    combos = list(itertools.product(*[WEIGHT_CANDIDATES[k] for k in keys]))

    for type_name, subset in type_labels.items():
        if len(subset) < 5:
            print(f"\n{type_name}: 仅 {len(subset)} 只，跳过")
            continue

        print(f"\n{'='*80}")
        print(f"{type_name}（{len(subset)} 只基金）— 穷举 {len(combos)} 种权重")
        print(f"{'='*80}")

        results: list[dict[str, object]] = []
        for combo in combos:
            weights = dict(zip(keys, combo))
            total_w = sum(weights.values())
            weights = {k: v / total_w for k, v in weights.items()}
            top_n = min(3, len(subset))
            selected = score_and_select(subset, weights, top_n=top_n)
            avg_ret = selected["future_return"].mean()
            results.append({
                "sharpe_w": round(weights["sharpe"], 3),
                "tenure_w": round(weights["mgr_tenure"], 3),
                "size_w": round(weights["fund_size"], 3),
                "dd_w": round(weights["max_drawdown"], 3),
                "mgr_imp_w": round(weights["manager_importance"], 3),
                "avg_return": round(avg_ret, 4),
                "top_funds": "|".join(selected["fund_code"].tolist()),
            })

        result_df = pd.DataFrame(results).sort_values("avg_return", ascending=False)
        best = result_df.iloc[0]
        print(f"\n  最优权重:")
        print(f"    Sharpe:        {best['sharpe_w']:.0%}")
        print(f"    经理任期:      {best['tenure_w']:.0%}")
        print(f"    基金规模:      {best['size_w']:.0%}")
        print(f"    最大回撤:      {best['dd_w']:.0%}")
        print(f"    经理重要性:    {best['mgr_imp_w']:.0%}")
        print(f"    {eval_year} 平均收益: {best['avg_return']:+.1%}")
        print(f"    选中基金: {best['top_funds']}")

        worst = result_df.iloc[-1]
        print(f"\n  最差权重: 平均收益={worst['avg_return']:+.1%}  "
              f"(Sharpe={worst['sharpe_w']:.0%}, 回撤={worst['dd_w']:.0%})")


def run_backtest(eval_year: int = 2025) -> None:
    """穷举所有权重组合，回测指定年份。"""
    print("=" * 60)
    print(f"因子权重穷举回测（验证年份: {eval_year}）")
    print("=" * 60)

    universe = build_fund_universe()
    if universe.empty:
        print("无基金数据")
        return

    print("\n计算历史因子...")
    factor_df = compute_factors(universe, eval_year=eval_year)
    print(f"有效基金: {len(factor_df)} 只")

    if len(factor_df) < 10:
        print("有效基金太少，无法回测")
        return

    # ── 全量回测 ──────────────────────────────────────────────────────────
    keys = list(WEIGHT_CANDIDATES.keys())
    combos = list(itertools.product(*[WEIGHT_CANDIDATES[k] for k in keys]))
    print(f"\n穷举 {len(combos)} 种权重组合（全量，验证{eval_year}年收益）...")

    results: list[dict[str, object]] = []
    for combo in combos:
        weights = dict(zip(keys, combo))
        total_w = sum(weights.values())
        weights = {k: v / total_w for k, v in weights.items()}
        selected = score_and_select(factor_df, weights, top_n=5)
        avg_ret = selected["future_return"].mean()
        median_ret = selected["future_return"].median()
        results.append({
            "sharpe_w": round(weights["sharpe"], 3),
            "tenure_w": round(weights["mgr_tenure"], 3),
            "size_w": round(weights["fund_size"], 3),
            "dd_w": round(weights["max_drawdown"], 3),
            "mgr_imp_w": round(weights["manager_importance"], 3),
            "avg_return": round(avg_ret, 4),
            "median_return": round(median_ret, 4),
            "top_funds": "|".join(selected["fund_code"].tolist()),
        })

    result_df = pd.DataFrame(results).sort_values("avg_return", ascending=False)

    print(f"\n{'='*80}")
    print(f"Top 10 权重组合（按 {eval_year} 年实际收益排名）")
    print(f"{'='*80}")
    for i, row in result_df.head(10).iterrows():
        print(
            f"\n  #{i+1}  Sharpe={row['sharpe_w']:.2f}  经理任期={row['tenure_w']:.2f}  "
            f"规模={row['size_w']:.2f}  回撤={row['dd_w']:.2f}  经理重要性={row['mgr_imp_w']:.2f}"
        )
        print(f"       平均收益={row['avg_return']:+.1%}  中位收益={row['median_return']:+.1%}")
        print(f"       选中基金: {row['top_funds']}")

    best = result_df.iloc[0]
    print(f"\n{'='*60}")
    print(f"全量最优权重:")
    print(f"  Sharpe:        {best['sharpe_w']:.0%}")
    print(f"  经理任期:      {best['tenure_w']:.0%}")
    print(f"  基金规模:      {best['size_w']:.0%}")
    print(f"  最大回撤:      {best['dd_w']:.0%}")
    print(f"  经理重要性:    {best['mgr_imp_w']:.0%}")
    print(f"  {eval_year} 平均收益: {best['avg_return']:+.1%}")
    print(f"{'='*60}")

    # ── 按基金类型分别回测 ────────────────────────────────────────────────
    run_backtest_by_type(factor_df, eval_year=eval_year)

    # 保存
    out_path = _ROOT / "results" / f"factor_backtest_{eval_year}.csv"
    result_df.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"\n全量结果已保存: {out_path}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--year", type=int, default=2025, help="验证年份（默认2025）")
    args = parser.parse_args()
    run_backtest(eval_year=args.year)
