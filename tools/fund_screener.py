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
from core.data_fetcher import fetch_fund_sector_concentration, fetch_fund_basic_info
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


# ── 四宇宙分类 ────────────────────────────────────────────────────────────────

UNIVERSE_KEYWORDS: dict[str, list[str]] = {
    "偏股型": ["股票", "混合-偏股", "积极成长", "QDII-股票", "偏股"],
    "偏债型": ["债券", "偏债", "固收", "QDII-债券"],
    "混合型": ["混合", "灵活配置", "平衡"],
    "均衡型": [],  # fallback
}


def classify_universe(fund_type: str, fund_name: str) -> str:
    """根据基金类型和名称分流到四个宇宙之一。"""
    ft = (fund_type + " " + fund_name).lower()
    for universe, keywords in UNIVERSE_KEYWORDS.items():
        if any(k in ft for k in keywords):
            return universe
    return "均衡型"


# 四宇宙因子权重（Z-Score 宇宙隔离：同宇宙内排名，不跨宇宙比较）
UNIVERSE_WEIGHTS: dict[str, dict[str, float]] = {
    "偏股型": {
        "w_sharpe": 0.25, "w_calmar": 0.15, "w_max_drawdown": 0.20, "w_annualized_return": 0.15,
        "w_manager_tenure": 0.08, "w_manager_best_return": 0.04, "w_return_consistency": 0.03,
        "w_company_reputation": 0.02, "w_fund_size": 0.03, "w_daily_limit": 0.02,
        "w_concentration": 0.01, "w_fee": 0.01, "w_age": 0.01,
    },
    "偏债型": {
        "w_sharpe": 0.15, "w_calmar": 0.10, "w_max_drawdown": 0.30, "w_annualized_return": 0.05,
        "w_manager_tenure": 0.08, "w_manager_best_return": 0.02, "w_return_consistency": 0.02,
        "w_company_reputation": 0.03, "w_fund_size": 0.10, "w_daily_limit": 0.05,
        "w_concentration": 0.03, "w_fee": 0.05, "w_age": 0.02,
    },
    "混合型": {
        "w_sharpe": 0.15, "w_calmar": 0.10, "w_max_drawdown": 0.15, "w_annualized_return": 0.10,
        "w_manager_tenure": 0.15, "w_manager_best_return": 0.06, "w_return_consistency": 0.04,
        "w_company_reputation": 0.05, "w_fund_size": 0.08, "w_daily_limit": 0.03,
        "w_concentration": 0.04, "w_fee": 0.03, "w_age": 0.02,
    },
    "均衡型": {
        "w_sharpe": 0.12, "w_calmar": 0.08, "w_max_drawdown": 0.12, "w_annualized_return": 0.10,
        "w_manager_tenure": 0.10, "w_manager_best_return": 0.05, "w_return_consistency": 0.04,
        "w_company_reputation": 0.05, "w_fund_size": 0.08, "w_daily_limit": 0.04,
        "w_concentration": 0.08, "w_fee": 0.07, "w_age": 0.07,
    },
}


def score_normalize(series: pd.Series, low: float, high: float, invert: bool = False) -> pd.Series:
    return scale_clip(series, low, high, invert)


def build_scores(df: pd.DataFrame, cfg: ScreenerConfig, weights: dict[str, float] | None = None) -> pd.DataFrame:
    """计算因子得分。Z-Score 归一化仅在 df 内部排名（宇宙隔离）。

    weights: 若传入则覆盖 cfg 中的默认权重，用于四宇宙差异化打分。
    """
    out = df.copy()
    out["s_sharpe"] = score_normalize(out["sharpe"], 0.0, 2.0)
    out["s_calmar"] = score_normalize(out["calmar"], 0.0, 3.0)
    out["s_max_dd"] = score_normalize(out["max_drawdown"], -0.50, -0.05, invert=True)
    out["s_ann_ret"] = score_normalize(out["annualized_return"], -0.05, 0.30)
    out["s_tenure"] = score_normalize(out["tenure_years"], 0.0, 10.0)
    out["s_best_ret"] = score_normalize(out["best_return_pct"], 0.0, 300.0)

    consistency = out["best_return_pct"] / out["tenure_years"].clip(lower=0.5)
    out["return_consistency"] = consistency
    out["s_consistency"] = score_normalize(consistency, 0.0, 80.0)

    if "company_reputation" in out.columns:
        out["s_company"] = score_normalize(out["company_reputation"], 0.0, 100.0)
    else:
        out["s_company"] = pd.Series(50.0, index=out.index)

    aum = out["aum_billion"]
    out["s_size"] = pd.Series(50.0, index=out.index)
    out.loc[aum.between(2, 50), "s_size"] = 100.0
    out.loc[aum.between(50, 100), "s_size"] = 70.0
    out.loc[aum > 100, "s_size"] = 40.0
    out.loc[aum.between(0.5, 2), "s_size"] = 60.0
    out.loc[aum < 0.5, "s_size"] = 20.0

    limit = out["daily_limit"]
    out["s_limit"] = score_normalize(limit.fillna(100), 10, 1000)

    if "top1_sector_pct" in out.columns:
        out["s_concentration"] = score_normalize(out["top1_sector_pct"], 30, 70, invert=True)
    else:
        out["s_concentration"] = pd.Series(50.0, index=out.index)

    if "total_fee" in out.columns:
        out["s_fee"] = score_normalize(out["total_fee"], 0.5, 2.5, invert=True)
    else:
        out["s_fee"] = pd.Series(50.0, index=out.index)

    if "fund_age_years" in out.columns:
        out["s_age"] = score_normalize(out["fund_age_years"], 1.0, 10.0)
    else:
        out["s_age"] = pd.Series(50.0, index=out.index)

    w = weights or {
        "w_sharpe": cfg.w_sharpe, "w_calmar": cfg.w_calmar, "w_max_drawdown": cfg.w_max_drawdown,
        "w_annualized_return": cfg.w_annualized_return, "w_manager_tenure": cfg.w_manager_tenure,
        "w_manager_best_return": cfg.w_manager_best_return, "w_return_consistency": cfg.w_return_consistency,
        "w_company_reputation": cfg.w_company_reputation, "w_fund_size": cfg.w_fund_size,
        "w_daily_limit": cfg.w_daily_limit, "w_concentration": cfg.w_concentration,
        "w_fee": cfg.w_fee, "w_age": cfg.w_age,
    }

    out["total_score"] = (
        out["s_sharpe"] * w.get("w_sharpe", 0)
        + out["s_calmar"] * w.get("w_calmar", 0)
        + out["s_max_dd"] * w.get("w_max_drawdown", 0)
        + out["s_ann_ret"] * w.get("w_annualized_return", 0)
        + out["s_tenure"] * w.get("w_manager_tenure", 0)
        + out["s_best_ret"] * w.get("w_manager_best_return", 0)
        + out["s_consistency"] * w.get("w_return_consistency", 0)
        + out["s_company"] * w.get("w_company_reputation", 0)
        + out["s_size"] * w.get("w_fund_size", 0)
        + out["s_limit"] * w.get("w_daily_limit", 0)
        + out["s_concentration"] * w.get("w_concentration", 0)
        + out["s_fee"] * w.get("w_fee", 0)
        + out["s_age"] * w.get("w_age", 0)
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
    qdii_list["universe"] = qdii_list.apply(
        lambda r: classify_universe(str(r["fund_type"]), str(r["fund_name"])), axis=1
    )
    print(f"   共 {len(qdii_list)} 只 QDII 基金")
    for uv, cnt in qdii_list["universe"].value_counts().items():
        print(f"     {uv}: {cnt} 只")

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
    company_reputation: dict[str, float] = {}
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

        # 公司声誉：同一公司下基金数量 × 平均最佳回报
        company_stats = (
            manager_data.groupby("fund_company")
            .agg(
                company_fund_count=("fund_code", "nunique"),
                company_avg_return=("best_return_pct", "mean"),
            )
            .dropna()
        )
        if not company_stats.empty:
            # 数量分（0-50）+ 平均回报分（0-50），合计 0-100
            count_score = score_normalize(company_stats["company_fund_count"], 1, 50)
            ret_score = score_normalize(company_stats["company_avg_return"], 0, 100)
            company_reputation = (count_score * 0.4 + ret_score * 0.6).to_dict()

        manager_agg = (
            manager_data.sort_values("tenure_years", ascending=False)
            .drop_duplicates("fund_code", keep="first")
        )
        merged = merged.merge(
            manager_agg[["fund_code", "manager_name", "fund_company", "tenure_years", "aum_billion", "best_return_pct"]],
            on="fund_code",
            how="left",
        )
        # 合并公司声誉分
        merged["company_reputation"] = merged["fund_company"].map(company_reputation).fillna(50.0)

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

    print(f"5/7 获取基本面数据（{len(merged)} 只）...")
    sector_rows: list[dict[str, object]] = []
    basic_rows: list[dict[str, object]] = []
    for i, code in enumerate(merged["fund_code"]):
        if (i + 1) % 20 == 0 or i == len(merged) - 1:
            print(f"   进度 {i + 1}/{len(merged)}")
        try:
            sec = fetch_fund_sector_concentration(code)
            sec["fund_code"] = code
            sector_rows.append(sec)
        except Exception:
            pass
        try:
            info = fetch_fund_basic_info(code)
            info["fund_code"] = code
            basic_rows.append(info)
        except Exception:
            pass

    if sector_rows:
        sector_df = pd.DataFrame(sector_rows)
        merged = merged.merge(
            sector_df[["fund_code", "top1_pct", "top3_pct", "sector_count", "top_sector"]],
            on="fund_code", how="left",
        )
        merged = merged.rename(columns={"top1_pct": "top1_sector_pct", "top3_pct": "top3_sector_pct"})
    if basic_rows:
        basic_df = pd.DataFrame(basic_rows)
        merged = merged.merge(
            basic_df[["fund_code", "mgmt_fee", "custody_fee", "sales_fee", "inception_date"]],
            on="fund_code", how="left",
        )
        merged["total_fee"] = (
            merged["mgmt_fee"].fillna(1.2) + merged["custody_fee"].fillna(0.2) + merged["sales_fee"].fillna(0.0)
        )
        merged["fund_age_years"] = (pd.Timestamp.now() - pd.to_datetime(merged["inception_date"], errors="coerce")).dt.days / 365.0

    print(f"6/7 逐只计算风险指标（{len(merged)} 只）...")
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
    print(f"7/7 评分计算（宇宙隔离 Z-Score）...")

    # 按宇宙分组打分，Z-Score 仅在同宇宙内排名
    universe_groups = []
    for universe, group in result.groupby("universe", dropna=False):
        uv_weights = UNIVERSE_WEIGHTS.get(universe, UNIVERSE_WEIGHTS["均衡型"])
        scored = build_scores(group, cfg, weights=uv_weights)
        universe_groups.append(scored)
        print(f"   {universe}: {len(group)} 只, 最高分 {scored['total_score'].max():.1f}")
    result = pd.concat(universe_groups, ignore_index=True)
    result = result.sort_values("total_score", ascending=False).reset_index(drop=True)
    display_cols = [
        "fund_code", "fund_name", "fund_type", "universe",
        "sharpe", "calmar", "max_drawdown", "annualized_return", "annualized_vol", "sortino",
        "manager_name", "fund_company", "tenure_years", "best_return_pct", "return_consistency",
        "company_reputation", "aum_billion",
        "top1_sector_pct", "top3_sector_pct", "top_sector", "sector_count",
        "total_fee", "fund_age_years",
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
            f"综合分 {row.get('total_score', 0):.1f}  [{row.get('universe', '')}]"
        )
        print(
            f"     类型: {row.get('fund_type', '')}  |  "
            f"Sharpe: {row.get('sharpe', 0):.2f}  |  Calmar: {row.get('calmar', 0):.2f}  |  "
            f"最大回撤: {dd_str}  |  年化收益: {ret_str}"
        )
        cons_str = f"{row.get('return_consistency', 0):.1f}%/年" if pd.notna(row.get("return_consistency")) else "未知"
        comp_str = f"{row.get('company_reputation', 0):.0f}" if pd.notna(row.get("company_reputation")) else "未知"
        print(
            f"     基金经理: {row.get('manager_name', '未知')}（{row.get('fund_company', '未知')}）  "
            f"任期: {tenor_str}  |  最佳回报: {row.get('best_return_pct', 0):.1f}%  |  "
            f"回报一致性: {cons_str}  |  公司声誉: {comp_str}"
        )
        sector_str = f"{row.get('top_sector', '未知')} {row.get('top1_sector_pct', 0):.0f}%" if pd.notna(row.get("top1_sector_pct")) else "未知"
        fee_str = f"{row.get('total_fee', 0):.2f}%" if pd.notna(row.get("total_fee")) else "未知"
        age_str = f"{row.get('fund_age_years', 0):.1f}年" if pd.notna(row.get("fund_age_years")) else "未知"
        print(
            f"     规模: {aum_str}  |  日限额: {limit_str}元  |  "
            f"第一大行业: {sector_str}  |  总费率: {fee_str}  |  基金年龄: {age_str}"
        )

    out_path = RESULTS_DIR / "qdii_screener_result.csv"
    result.to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"\n结果已保存到：{out_path}")


if __name__ == "__main__":
    main()
