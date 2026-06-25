#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
QDII 基金筛选器
- 从东方财富获取 QDII 基金列表
- 计算 Sharpe、最大回撤、Calmar 等风险指标
- 结合基金经理任期、规模、申购限额综合评分
- 输出排名前 N 的候选基金

用法：
python fund_screener.py
python fund_screener.py --top 20 --min-history 3
python fund_screener.py --category 混合 --top 30
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import ScreenerConfig, RESULTS_DIR
from core.utils import (
    calc_risk_metrics,
    fetch_fund_name_list,
    fetch_fund_nav,
    fetch_fund_rank_data,
    fetch_fund_manager_data,
    fetch_fund_purchase_status,
    scale_clip,
)


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def score_normalize(series: pd.Series, low: float, high: float, invert: bool = False) -> pd.Series:
    return scale_clip(series, low, high, invert)


def build_scores(df: pd.DataFrame, cfg: ScreenerConfig) -> pd.DataFrame:
    out = df.copy()
    out["s_sharpe"] = score_normalize(out["sharpe"], 0.0, 2.0)
    out["s_calmar"] = score_normalize(out["calmar"], 0.0, 3.0)
    out["s_max_dd"] = score_normalize(out["max_drawdown"], -0.50, -0.05, invert=True)
    out["s_ann_ret"] = score_normalize(out["annualized_return"], -0.05, 0.30)
    out["s_tenure"] = score_normalize(out["tenure_years"], 0.0, 10.0)
    out["s_best_ret"] = score_normalize(out["best_return_pct"], 0.0, 300.0)

    aum = out["aum_billion"]
    out["s_size"] = pd.Series(50.0, index=out.index)
    out.loc[aum.between(2, 50), "s_size"] = 100.0
    out.loc[aum.between(50, 100), "s_size"] = 70.0
    out.loc[aum > 100, "s_size"] = 40.0
    out.loc[aum.between(0.5, 2), "s_size"] = 60.0
    out.loc[aum < 0.5, "s_size"] = 20.0

    limit = out["daily_limit"]
    out["s_limit"] = score_normalize(limit.fillna(100), 10, 1000)

    out["total_score"] = (
        out["s_sharpe"] * cfg.w_sharpe
        + out["s_calmar"] * cfg.w_calmar
        + out["s_max_dd"] * cfg.w_max_drawdown
        + out["s_ann_ret"] * cfg.w_annualized_return
        + out["s_tenure"] * cfg.w_manager_tenure
        + out["s_best_ret"] * cfg.w_manager_best_return
        + out["s_size"] * cfg.w_fund_size
        + out["s_limit"] * cfg.w_daily_limit
    ).clip(0, 100)

    return out.sort_values("total_score", ascending=False).reset_index(drop=True)


def run_screener(cfg: ScreenerConfig) -> pd.DataFrame:
    print("1/5 获取 QDII 基金列表...")
    qdii_list = fetch_fund_name_list()
    if qdii_list is None:
        raise RuntimeError("获取基金列表失败")
    cols = list(qdii_list.columns)
    qdii_list = qdii_list[qdii_list[cols[3]].astype(str).str.contains("QDII", na=False)].copy()
    qdii_list = qdii_list.rename(columns={cols[0]: "fund_code", cols[2]: "fund_name", cols[3]: "fund_type"})
    qdii_list["fund_code"] = qdii_list["fund_code"].astype(str).str.zfill(6)
    qdii_list = qdii_list[["fund_code", "fund_name", "fund_type"]].reset_index(drop=True)
    print(f"   共 {len(qdii_list)} 只 QDII 基金")

    if cfg.category_filter:
        qdii_list = qdii_list[qdii_list["fund_type"].str.contains(cfg.category_filter, na=False)]
        print(f"   筛选类型 '{cfg.category_filter}' 后剩 {len(qdii_list)} 只")

    print("2/5 获取基金排名数据...")
    rank_data = fetch_fund_rank_data()
    if rank_data is None:
        raise RuntimeError("获取基金排名数据失败")
    rank_cols = list(rank_data.columns)
    rank_rename = {}
    for c in rank_cols:
        cl = str(c)
        if "代码" in cl:
            rank_rename[c] = "fund_code"
        elif "简称" in cl:
            rank_rename[c] = "fund_name_rank"
        elif "近1年" in cl or "近12月" in cl:
            rank_rename[c] = "return_1y"
        elif "近2年" in cl or "近24月" in cl:
            rank_rename[c] = "return_2y"
        elif "近3年" in cl or "近36月" in cl:
            rank_rename[c] = "return_3y"
    rank_data = rank_data.rename(columns=rank_rename)
    rank_data["fund_code"] = rank_data["fund_code"].astype(str).str.zfill(6)
    for col in ("return_1y", "return_2y", "return_3y"):
        if col in rank_data.columns:
            rank_data[col] = pd.to_numeric(rank_data[col], errors="coerce")

    merged = qdii_list.merge(rank_data, on="fund_code", how="left", suffixes=("", "_rank"))
    if "return_3y" in merged.columns:
        merged = merged[merged["return_3y"].notna() | merged["return_2y"].notna()].copy()
    print(f"   有收益数据的 QDII 基金：{len(merged)} 只")

    print("3/5 获取基金经理数据...")
    manager_data = fetch_fund_manager_data()
    if manager_data is not None:
        m_cols = list(manager_data.columns)
        m_rename = {}
        for c in m_cols:
            cl = str(c)
            if "代码" in cl:
                m_rename[c] = "fund_code"
            elif "姓名" in cl:
                m_rename[c] = "manager_name"
            elif "公司" in cl:
                m_rename[c] = "fund_company"
            elif "从业时间" in cl:
                m_rename[c] = "tenure_days"
            elif "总规模" in cl:
                m_rename[c] = "aum_billion"
            elif "最佳回报" in cl:
                m_rename[c] = "best_return_pct"
        manager_data = manager_data.rename(columns=m_rename)
        manager_data["fund_code"] = manager_data["fund_code"].astype(str).str.zfill(6)
        manager_data["tenure_days"] = pd.to_numeric(manager_data["tenure_days"], errors="coerce")
        manager_data["aum_billion"] = pd.to_numeric(manager_data["aum_billion"], errors="coerce")
        manager_data["best_return_pct"] = pd.to_numeric(manager_data["best_return_pct"], errors="coerce")
        manager_data["tenure_years"] = manager_data["tenure_days"] / 365.0
        manager_agg = (
            manager_data.sort_values("tenure_years", ascending=False)
            .drop_duplicates("fund_code", keep="first")
        )
        merged = merged.merge(
            manager_agg[["fund_code", "manager_name", "fund_company", "tenure_years", "aum_billion", "best_return_pct"]],
            on="fund_code",
            how="left",
        )

    print("4/5 获取申购状态...")
    # 逐只获取申购状态（有缓存，不会重复请求）
    purchase_rows: list[dict[str, object]] = []
    for code in merged["fund_code"]:
        ps = fetch_fund_purchase_status(code)
        if ps is not None:
            ps["fund_code"] = code
            purchase_rows.append(ps)
    if purchase_rows:
        purchase_df = pd.DataFrame(purchase_rows)
        merged = merged.merge(
            purchase_df[["fund_code", "purchase_status", "daily_limit", "min_purchase"]],
            on="fund_code", how="left",
        )
    if "purchase_status" in merged.columns:
        paused = merged["purchase_status"].astype(str).str.contains("暂停|关闭", na=False)
        print(f"   排除暂停申购：{paused.sum()} 只")
        merged = merged[~paused].copy()

    print(f"5/5 逐只计算风险指标（{len(merged)} 只）...")
    risk_rows: list[dict[str, float]] = []
    codes = merged["fund_code"].tolist()
    total = len(codes)
    for i, code in enumerate(codes):
        if (i + 1) % 20 == 0 or i == total - 1:
            print(f"   进度 {i + 1}/{total}")
        nav_df = fetch_fund_nav(code, years=max(cfg.min_history_years, 5))
        if nav_df is not None:
            metrics = calc_risk_metrics(nav_df, cfg.risk_free_rate)
        else:
            metrics = {}
        metrics["fund_code"] = code
        risk_rows.append(metrics)

    risk_df = pd.DataFrame(risk_rows)
    result = merged.merge(risk_df, on="fund_code", how="left")
    result = result[result["sharpe"].notna() & result["max_drawdown"].notna()].copy()
    print(f"   有完整风险指标的基金：{len(result)} 只")

    result = build_scores(result, cfg)
    display_cols = [
        "fund_code", "fund_name", "fund_type",
        "sharpe", "calmar", "max_drawdown", "annualized_return", "annualized_vol", "sortino",
        "manager_name", "fund_company", "tenure_years", "aum_billion", "best_return_pct",
        "daily_limit", "min_purchase", "purchase_status",
        "return_1y", "return_3y", "total_score",
    ]
    available_cols = [c for c in display_cols if c in result.columns]
    return result[available_cols].head(cfg.top_n).reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="QDII 基金筛选器")
    parser.add_argument("--top", type=int, default=20, help="输出前 N 名")
    parser.add_argument("--min-history", type=float, default=3.0, help="最少历史年数")
    parser.add_argument("--category", type=str, default=None, help="基金类型过滤：混合/股票/债券/指数")
    parser.add_argument("--risk-free", type=float, default=0.02, help="年化无风险利率")
    args = parser.parse_args()

    cfg = ScreenerConfig(
        min_history_years=args.min_history,
        top_n=args.top,
        category_filter=args.category,
        risk_free_rate=args.risk_free,
    )

    RESULTS_DIR.mkdir(exist_ok=True)
    result = run_screener(cfg)

    if result.empty:
        print("\n没有符合条件的基金。")
        return

    pd.set_option("display.max_columns", 20)
    pd.set_option("display.width", 200)
    pd.set_option("display.float_format", lambda x: f"{x:.2f}")

    print(f"\n{'='*120}")
    print(f"QDII 基金筛选结果（前 {len(result)} 名）")
    print(f"{'='*120}")

    for i, row in result.iterrows():
        rank = i + 1
        limit_str = f"{row.get('daily_limit', 0):.0f}" if pd.notna(row.get("daily_limit")) else "未知"
        tenor_str = f"{row.get('tenure_years', 0):.1f}年" if pd.notna(row.get("tenure_years")) else "未知"
        aum_str = f"{row.get('aum_billion', 0):.1f}亿" if pd.notna(row.get("aum_billion")) else "未知"
        dd_str = f"{row.get('max_drawdown', 0):.1%}"
        ret_str = f"{row.get('annualized_return', 0):.1%}"

        print(
            f"\n#{rank:>2d}  {row.get('fund_name', '')}（{row.get('fund_code', '')}）  "
            f"综合分 {row.get('total_score', 0):.1f}"
        )
        print(
            f"     类型: {row.get('fund_type', '')}  |  "
            f"Sharpe: {row.get('sharpe', 0):.2f}  |  Calmar: {row.get('calmar', 0):.2f}  |  "
            f"最大回撤: {dd_str}  |  年化收益: {ret_str}"
        )
        print(
            f"     基金经理: {row.get('manager_name', '未知')}（{row.get('fund_company', '未知')}）  "
            f"任期: {tenor_str}  |  最佳回报: {row.get('best_return_pct', 0):.1f}%  |  "
            f"规模: {aum_str}  |  日限额: {limit_str}元"
        )

    out_path = RESULTS_DIR / "qdii_screener_result.csv"
    result.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"\n结果已保存到：{out_path}")


if __name__ == "__main__":
    main()
