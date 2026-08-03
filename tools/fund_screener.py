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
import logging
import sys

log = logging.getLogger(__name__)
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import ScreenerConfig, RESULTS_DIR
from core.data_fetcher import fetch_fund_sector_concentration, fetch_fund_basic_info
from core.db import init_db, load_fund_ratings, load_fund_risk_metrics, load_fund_managers
from core.utils import (
    calc_risk_metrics,
    fetch_fund_name_list,
    fetch_fund_nav,
    fetch_fund_rank_data,
    fetch_fund_manager_data,
    fetch_fund_purchase_status,
    scale_clip,
)


# ── 评级过滤 + 排名因子 ──────────────────────────────────────────────────────


def _apply_rating_filter(df: pd.DataFrame, min_avg_rating: float = 3.0) -> pd.DataFrame:
    """剔除评级均值低于阈值的基金（烂基过滤）。"""
    init_db()
    ratings = load_fund_ratings(days=30)
    if ratings.empty:
        return df
    low_rated = set(ratings[ratings["avg_rating"] < min_avg_rating]["fund_code"].tolist())
    if not low_rated:
        return df
    before = len(df)
    df = df[~df["fund_code"].isin(low_rated)].copy()
    print(f"   评级过滤：剔除 {before - len(df)} 只（均值<{min_avg_rating}）")
    return df


def _merge_peer_rank(df: pd.DataFrame) -> pd.DataFrame:
    """合并雪球同类排名百分位（0-100，越高越好）。"""
    risk = load_fund_risk_metrics(days=30)
    if risk.empty:
        df["peer_rank_pct"] = 50.0
        return df
    risk = risk.sort_values("run_date").drop_duplicates("fund_code", keep="last")
    risk["peer_rank_pct"] = risk["rank_1y"].apply(
        lambda r: max(0, 100 - r) if r > 0 else 50.0
    )
    df = df.merge(risk[["fund_code", "peer_rank_pct"]], on="fund_code", how="left")
    df["peer_rank_pct"] = df["peer_rank_pct"].fillna(50.0)
    return df


def _merge_risk_quality(df: pd.DataFrame) -> pd.DataFrame:
    """从 risk_metrics 表合并波动率、风险收益比、短期动量（零额外 API 调用）。"""
    risk = load_fund_risk_metrics(days=30)
    if risk.empty:
        for col in ("volatility_1y", "risk_reward_peer", "return_1m", "return_3m", "rank_1m_pct"):
            df[col] = 50.0
        return df
    risk = risk.sort_values("run_date").drop_duplicates("fund_code", keep="last")
    merge_cols = ["fund_code"]
    # 波动率：越低越好，转成 0-100 分（偏债型关键）
    risk["volatility_score"] = risk["volatility_1y"].apply(
        lambda v: max(0, min(100, 100 - v * 200)) if v > 0 else 50.0
    )
    merge_cols.append("volatility_score")
    # 风险收益比：同类排名百分位，越高越好
    risk["risk_reward_peer"] = risk["risk_reward_peer_1y"].clip(0, 100)
    merge_cols.append("risk_reward_peer")
    # 短期收益动量
    risk["return_1m"] = risk["return_1m"].fillna(0)
    risk["return_3m"] = risk["return_3m"].fillna(0)
    merge_cols.extend(["return_1m", "return_3m"])
    # 1月排名百分位
    risk["rank_1m_pct"] = risk["rank_1m"].apply(
        lambda r: max(0, 100 - r) if r > 0 else 50.0
    )
    merge_cols.append("rank_1m_pct")

    df = df.merge(risk[merge_cols], on="fund_code", how="left")
    for col in ("volatility_score", "risk_reward_peer", "return_1m", "return_3m", "rank_1m_pct"):
        if col in df.columns:
            df[col] = df[col].fillna(50.0)
        else:
            df[col] = 50.0
    return df


def _merge_manager_aum(df: pd.DataFrame) -> pd.DataFrame:
    """从 fund_managers 表合并经理总规模（经理管理全部基金的 AUM，质量信号）。"""
    managers = load_fund_managers(days=30)
    if managers.empty:
        df["manager_total_aum"] = 0.0
        return df
    managers = managers.sort_values("run_date").drop_duplicates("manager_name", keep="last")
    # fund_codes 是 JSON 数组，展开为 fund_code → manager_total_aum 映射
    import json
    aum_map: dict[str, float] = {}
    for _, row in managers.iterrows():
        try:
            codes = json.loads(str(row.get("fund_codes", "[]")))
            aum = float(row.get("total_aum", 0))
            for code in codes:
                code = str(code).zfill(6)
                if code not in aum_map or aum > aum_map[code]:
                    aum_map[code] = aum
        except Exception as e:
            log.debug("基金经理AUM解析失败: %s", e)
    df["manager_total_aum"] = df["fund_code"].map(aum_map).fillna(0.0)
    return df


def _fetch_profit_prob(fund_code: str) -> float:
    """拉取雪球盈利概率（持有6个月），返回 0-100。"""
    import akshare as ak
    try:
        df = ak.fund_individual_profit_probability_xq(fund_code)
        if df is None or df.empty:
            return 50.0
        # 找持有6个月的盈利概率
        cols = list(df.columns)
        for _, row in df.iterrows():
            period = str(row.iloc[0])
            if "6" in period and ("月" in period or "month" in period.lower()):
                return float(row.iloc[1]) if pd.notna(row.iloc[1]) else 50.0
        # 如果没有6个月，用1年的
        for _, row in df.iterrows():
            period = str(row.iloc[0])
            if "1" in period and ("年" in period or "year" in period.lower()):
                return float(row.iloc[1]) if pd.notna(row.iloc[1]) else 50.0
        return 50.0
    except Exception as e:
        log.debug("盈利概率获取失败: %s", e)
        return 50.0


def _merge_profit_prob(df: pd.DataFrame, max_calls: int = 50) -> pd.DataFrame:
    """逐只拉取盈利概率（有缓存，限制调用次数）。"""
    import json
    cache_file = RESULTS_DIR / "profit_prob_cache.json"

    # 读缓存
    cache: dict[str, float] = {}
    if cache_file.exists():
        try:
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception as e:
            log.debug("盈利概率缓存读取失败: %s", e)

    # 逐只拉取（只拉缓存中没有的）
    codes_to_fetch = [c for c in df["fund_code"] if c not in cache]
    if codes_to_fetch:
        print(f"   拉取盈利概率: {len(codes_to_fetch)} 只（限 {max_calls} 次）...")
        for i, code in enumerate(codes_to_fetch[:max_calls]):
            if (i + 1) % 10 == 0:
                print(f"     进度 {i + 1}/{min(len(codes_to_fetch), max_calls)}")
            cache[code] = _fetch_profit_prob(code)

        # 写缓存
        try:
            cache_file.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass

    df["profit_prob_6m"] = df["fund_code"].map(cache).fillna(50.0)
    return df


def _merge_scale_trend(df: pd.DataFrame) -> pd.DataFrame:
    """合并基金规模变动趋势（季度环比增长率 → 0-100分）。"""
    import akshare as ak
    try:
        scale_df = ak.fund_scale_change_em()
        if scale_df is None or scale_df.empty:
            df["scale_trend"] = 50.0
            return df
        cols = list(scale_df.columns)
        # 找到基金代码列和规模列
        code_col = None
        asset_col = None
        for i, c in enumerate(cols):
            cs = str(c)
            if "代码" in cs or "基金" in cs:
                code_col = i
            if "资产" in cs:
                asset_col = i
        if code_col is None or asset_col is None:
            df["scale_trend"] = 50.0
            return df

        scale_df["fund_code"] = scale_df.iloc[:, code_col].astype(str).str.zfill(6)
        scale_df["asset"] = pd.to_numeric(scale_df.iloc[:, asset_col], errors="coerce")

        # 按基金取最新两期，计算环比
        scale_df = scale_df.sort_values(scale_df.columns[1])  # 按日期排序
        latest = scale_df.drop_duplicates("fund_code", keep="last")
        prev = scale_df.drop_duplicates("fund_code", keep="first")

        merged_scale = latest.merge(prev, on="fund_code", suffixes=("_latest", "_prev"))
        merged_scale["scale_change_pct"] = (
            (merged_scale["asset_latest"] - merged_scale["asset_prev"])
            / merged_scale["asset_prev"].clip(lower=1)
        )

        # 转成 0-100 分：增长 20%+ = 100，缩水 20%- = 0
        merged_scale["scale_trend_score"] = scale_clip(
            merged_scale["scale_change_pct"], -0.20, 0.20
        )
        df = df.merge(
            merged_scale[["fund_code", "scale_trend_score"]],
            on="fund_code", how="left",
        )
        df["scale_trend"] = df["scale_trend_score"].fillna(50.0)
        df = df.drop(columns=["scale_trend_score"], errors="ignore")
    except Exception as e:
        print(f"   规模数据拉取失败: {e}")
        df["scale_trend"] = 50.0
    return df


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
# 来源：2021-2025 跨年 IC 优化综合权重（scripts/optimize_weights.py v3）
# 8 个回测因子 = 跨年综合权重，其余 14 个保留经验值
_SYNTHESIS = {
    "w_return_consistency": 0.1715, "w_volatility": 0.1614,
    "w_momentum_1m": 0.1614, "w_max_drawdown": 0.1445,
    "w_sharpe": 0.0980, "w_risk_reward": 0.0915,
    "w_annualized_return": 0.0885, "w_calmar": 0.0832,
}
_EXTRA = {
    "w_manager_tenure": 0.05, "w_manager_best_return": 0.03,
    "w_company_reputation": 0.03, "w_fund_size": 0.05,
    "w_daily_limit": 0.03, "w_concentration": 0.03,
    "w_fee": 0.03, "w_age": 0.03, "w_peer_rank": 0.08,
    "w_profit_prob": 0.06, "w_scale_trend": 0.04,
    "w_momentum_3m": 0.04, "w_rank_1m": 0.03, "w_manager_aum": 0.02,
}


def _build_universe_weights(
    synth: dict[str, float], extra: dict[str, float], synth_share: float,
) -> dict[str, float]:
    """合成权重：synth_share 给回测因子，1-synth_share 给其他因子。"""
    s_total = sum(synth.values())
    e_total = sum(extra.values())
    w: dict[str, float] = {}
    for k, v in synth.items():
        w[k] = round(v / s_total * synth_share, 4)
    for k, v in extra.items():
        w[k] = round(v / e_total * (1 - synth_share), 4)
    return w


UNIVERSE_WEIGHTS: dict[str, dict[str, float]] = {
    "偏股型": _build_universe_weights(_SYNTHESIS, _EXTRA, 0.60),
    "偏债型": _build_universe_weights(_SYNTHESIS, _EXTRA, 0.50),
    "混合型": _build_universe_weights(_SYNTHESIS, _EXTRA, 0.55),
    "均衡型": _build_universe_weights(_SYNTHESIS, _EXTRA, 0.55),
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

    if "peer_rank_pct" in out.columns:
        out["s_peer_rank"] = score_normalize(out["peer_rank_pct"], 0.0, 100.0)
    else:
        out["s_peer_rank"] = pd.Series(50.0, index=out.index)

    if "profit_prob_6m" in out.columns:
        out["s_profit_prob"] = score_normalize(out["profit_prob_6m"], 30.0, 100.0)
    else:
        out["s_profit_prob"] = pd.Series(50.0, index=out.index)

    if "scale_trend" in out.columns:
        out["s_scale_trend"] = score_normalize(out["scale_trend"], 0.0, 100.0)
    else:
        out["s_scale_trend"] = pd.Series(50.0, index=out.index)

    # 5 个新因子（来自 risk_metrics 表，零额外 API 调用）
    if "volatility_score" in out.columns:
        out["s_volatility"] = score_normalize(out["volatility_score"], 0.0, 100.0)
    else:
        out["s_volatility"] = pd.Series(50.0, index=out.index)

    if "risk_reward_peer" in out.columns:
        out["s_risk_reward"] = score_normalize(out["risk_reward_peer"], 0.0, 100.0)
    else:
        out["s_risk_reward"] = pd.Series(50.0, index=out.index)

    if "return_1m" in out.columns:
        out["s_momentum_1m"] = score_normalize(out["return_1m"], -5.0, 10.0)
    else:
        out["s_momentum_1m"] = pd.Series(50.0, index=out.index)

    if "return_3m" in out.columns:
        out["s_momentum_3m"] = score_normalize(out["return_3m"], -10.0, 20.0)
    else:
        out["s_momentum_3m"] = pd.Series(50.0, index=out.index)

    if "rank_1m_pct" in out.columns:
        out["s_rank_1m"] = score_normalize(out["rank_1m_pct"], 0.0, 100.0)
    else:
        out["s_rank_1m"] = pd.Series(50.0, index=out.index)

    # 经理总规模：管理 >50亿 的明星经理加分
    if "manager_total_aum" in out.columns:
        out["s_manager_aum"] = score_normalize(out["manager_total_aum"], 0.0, 200.0)
    else:
        out["s_manager_aum"] = pd.Series(50.0, index=out.index)

    w = weights or {
        "w_sharpe": cfg.w_sharpe, "w_calmar": cfg.w_calmar, "w_max_drawdown": cfg.w_max_drawdown,
        "w_annualized_return": cfg.w_annualized_return, "w_manager_tenure": cfg.w_manager_tenure,
        "w_manager_best_return": cfg.w_manager_best_return, "w_return_consistency": cfg.w_return_consistency,
        "w_company_reputation": cfg.w_company_reputation, "w_fund_size": cfg.w_fund_size,
        "w_daily_limit": cfg.w_daily_limit, "w_concentration": cfg.w_concentration,
        "w_fee": cfg.w_fee, "w_age": cfg.w_age, "w_peer_rank": 0.10,
        "w_profit_prob": 0.08, "w_scale_trend": 0.04,
        "w_volatility": 0.04, "w_risk_reward": 0.03, "w_momentum_1m": 0.03, "w_momentum_3m": 0.02, "w_rank_1m": 0.03,
        "w_manager_aum": 0.02,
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
        + out["s_peer_rank"] * w.get("w_peer_rank", 0)
        + out["s_profit_prob"] * w.get("w_profit_prob", 0)
        + out["s_scale_trend"] * w.get("w_scale_trend", 0)
        + out["s_volatility"] * w.get("w_volatility", 0)
        + out["s_risk_reward"] * w.get("w_risk_reward", 0)
        + out["s_momentum_1m"] * w.get("w_momentum_1m", 0)
        + out["s_momentum_3m"] * w.get("w_momentum_3m", 0)
        + out["s_rank_1m"] * w.get("w_rank_1m", 0)
        + out["s_manager_aum"] * w.get("w_manager_aum", 0)
    ).clip(0, 100)

    return out.sort_values("total_score", ascending=False).reset_index(drop=True)


def run_screener(cfg: ScreenerConfig) -> pd.DataFrame:
    print("1/5 获取基金列表...")
    all_funds = fetch_fund_name_list()
    if all_funds is None:
        raise RuntimeError("获取基金列表失败")
    cols = list(all_funds.columns)
    fund_list = all_funds.rename(columns={cols[0]: "fund_code", cols[2]: "fund_name", cols[3]: "fund_type"})
    fund_list["fund_code"] = fund_list["fund_code"].astype(str).str.zfill(6)
    fund_list = fund_list[["fund_code", "fund_name", "fund_type"]].reset_index(drop=True)

    # 主题筛选：按名称关键词（绿电、通信、半导体等）
    if cfg.theme_filter:
        keywords = [k.strip() for k in cfg.theme_filter.split(",") if k.strip()]
        mask = fund_list["fund_name"].apply(
            lambda name: any(kw in str(name) for kw in keywords)
        )
        fund_list = fund_list[mask].copy()
        print(f"   主题 '{cfg.theme_filter}' 匹配 {len(fund_list)} 只")
    else:
        # 无主题时默认只选 QDII
        fund_list = all_funds[all_funds[cols[3]].astype(str).str.contains("QDII", na=False)].copy()
        fund_list = fund_list.rename(columns={cols[0]: "fund_code", cols[2]: "fund_name", cols[3]: "fund_type"})
        fund_list["fund_code"] = fund_list["fund_code"].astype(str).str.zfill(6)
        fund_list = fund_list[["fund_code", "fund_name", "fund_type"]].reset_index(drop=True)
        print(f"   共 {len(fund_list)} 只 QDII 基金")

    fund_list["universe"] = fund_list.apply(
        lambda r: classify_universe(str(r["fund_type"]), str(r["fund_name"])), axis=1
    )
    for uv, cnt in fund_list["universe"].value_counts().items():
        print(f"     {uv}: {cnt} 只")

    if cfg.category_filter:
        fund_list = fund_list[fund_list["fund_type"].str.contains(cfg.category_filter, na=False)]
        print(f"   筛选类型 '{cfg.category_filter}' 后剩 {len(fund_list)} 只")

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

    merged = fund_list.merge(rank_data, on="fund_code", how="left", suffixes=("", "_rank"))
    if "return_3y" in merged.columns:
        merged = merged[merged["return_3y"].notna() | merged["return_2y"].notna()].copy()
    print(f"   有收益数据的基金：{len(merged)} 只")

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
        except Exception as e:
            log.debug("行业集中度获取失败 %s: %s", code, e)
        try:
            info = fetch_fund_basic_info(code)
            info["fund_code"] = code
            basic_rows.append(info)
        except Exception as e:
            log.debug("基金基本面获取失败 %s: %s", code, e)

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

    # 评级过滤：剔除烂基
    result = _apply_rating_filter(result, min_avg_rating=3.0)

    # 合并雪球同类排名
    result = _merge_peer_rank(result)

    # 合并盈利概率（逐只拉取，有缓存）
    result = _merge_profit_prob(result, max_calls=50)

    # 合并规模变动趋势
    result = _merge_scale_trend(result)

    # 合并风险质量因子（波动率、风险收益比、短期动量 — 零额外API调用）
    result = _merge_risk_quality(result)

    # 合并经理总规模（质量信号）
    result = _merge_manager_aum(result)

    print(f"7/7 评分计算（宇宙隔离 Z-Score + 22因子）...")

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
        "return_1y", "return_3y", "peer_rank_pct", "profit_prob_6m", "scale_trend",
        "volatility_score", "risk_reward_peer", "return_1m", "return_3m", "rank_1m_pct",
        "manager_total_aum",
        "total_score",
    ]
    available_cols = [c for c in display_cols if c in result.columns]
    return result[available_cols].head(cfg.top_n).reset_index(drop=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="基金筛选器")
    parser.add_argument("--top", type=int, default=20, help="输出前 N 名")
    parser.add_argument("--min-history", type=float, default=3.0, help="最少历史年数")
    parser.add_argument("--category", type=str, default=None, help="基金类型过滤：混合/股票/债券/指数")
    parser.add_argument("--theme", type=str, default=None, help="主题关键词：绿电,通信,半导体,医药（逗号分隔多关键词）")
    parser.add_argument("--risk-free", type=float, default=0.02, help="年化无风险利率")
    args = parser.parse_args()

    cfg = ScreenerConfig(
        min_history_years=args.min_history,
        top_n=args.top,
        category_filter=args.category,
        theme_filter=args.theme,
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
