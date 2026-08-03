"""宏观场景分类回测引擎：将历史划分为宏观场景，分别找最优因子权重。

逻辑：
1. 用 FRED 历史数据（VIX/DGS10/DXY）将 2016-2026 划分为三个宏观场景
2. 对每个场景分别运行权重穷举/随机搜索
3. 找出让收益/夏普最高的"场景最佳权重"
4. 自动更新 get_dynamic_weights() 和 config 权重 — 回测指导实战

用法：
    python tools/factor_backtest.py              # 完整回测
    python tools/factor_backtest.py --apply      # 回测 + 自动更新配置
    python tools/factor_backtest.py --years 5    # 只用最近 5 年
    python tools/factor_backtest.py --sample 30  # 采样 30 只基金（更快）
"""

from __future__ import annotations

import logging
import sys

log = logging.getLogger(__name__)
from datetime import datetime, timedelta
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

sys.path.insert(0, str(_ROOT / "_libs"))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


# ── 常量 ──────────────────────────────────────────────────────────────────────

FRED_SERIES_BT: dict[str, str] = {
    "VIXCLS": "VIX恐慌指数",
    "DGS10": "美国10年期国债收益率(%)",
    "DTWEXBGS": "美元指数(广义)",
}

FUND_FACTORS = ["sharpe", "mgr_tenure", "fund_size", "max_drawdown", "manager_importance"]

FUND_FACTOR_CANDIDATES: dict[str, list[float]] = {
    "sharpe": [0.05, 0.10, 0.15, 0.20, 0.25, 0.30],
    "mgr_tenure": [0.05, 0.10, 0.15, 0.20, 0.25],
    "fund_size": [0.05, 0.10, 0.15, 0.20, 0.25],
    "max_drawdown": [0.05, 0.10, 0.15, 0.20],
    "manager_importance": [0.05, 0.10, 0.15, 0.20, 0.25, 0.30],
}

SCORING_FACTORS = [
    "fund_nav_score", "price_position_score", "trend_score", "kline_score",
    "flow_score", "risk_appetite_score", "vix_risk_score", "credit_spread_score",
    "valuation_rate_score", "real_rate_score", "currency_score",
    "growth_relative_score", "market_width_score", "fund_premium_score",
    "ssf_sentiment_score", "qdii_purity_score",
]

SCORING_SEARCH_SPACE = {f: [0.02, 0.06, 0.10, 0.15, 0.20] for f in SCORING_FACTORS}


# ── 宏观数据 ──────────────────────────────────────────────────────────────────

def fetch_fred_history(series_id: str, years: int = 10) -> pd.DataFrame:
    """用 pandas_datareader 拉 FRED 历史数据。"""
    from pandas_datareader.data import DataReader
    end = datetime.now()
    start = end - timedelta(days=years * 365)
    print(f"  拉取 {series_id} ({start.date()} ~ {end.date()})...")
    df = DataReader(series_id, "fred", start, end)
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.reset_index()
    df.columns = ["date", "value"]
    df["date"] = pd.to_datetime(df["date"])
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df.dropna().sort_values("date").reset_index(drop=True)


def classify_regime(vix: float, dgs10: float, dxy_mom: float) -> str:
    """单日宏观场景分类（用绝对水平判定极端，用动量判定方向）。

    紧缩防御: VIX>28（恐慌）或 DGS10>4.5%（高利率）或 DGS10>4.0% 且 DXY强势
    宽松进攻: VIX<18 且 DGS10<3.5% — 低波动低利率
    常态震荡: 其他
    """
    if vix > 28 or dgs10 > 4.5:
        return "tightening"
    if dgs10 > 4.0 and dxy_mom > 0.02:
        return "tightening"
    if vix < 18 and dgs10 < 3.5:
        return "easing"
    return "normal"


def build_regime_periods(
    vix: pd.DataFrame,
    dgs10: pd.DataFrame,
    dxy: pd.DataFrame,
    min_days: int = 60,
) -> list[dict[str, object]]:
    """将历史划分为宏观场景时期，返回 ≥min_days 的连续时期。"""
    vix_s = vix.rename(columns={"value": "vix"})
    dgs_s = dgs10.rename(columns={"value": "dgs10"})
    dxy_s = dxy.rename(columns={"value": "dxy"})

    merged = vix_s.merge(dgs_s, on="date", how="inner").merge(dxy_s, on="date", how="inner")
    merged = merged.sort_values("date").reset_index(drop=True)

    if len(merged) < 22:
        return []

    merged["dxy_mom"] = merged["dxy"].pct_change(22)
    merged = merged.dropna(subset=["dxy_mom"]).reset_index(drop=True)

    merged["regime"] = [
        classify_regime(r["vix"], r["dgs10"], r["dxy_mom"])
        for _, r in merged.iterrows()
    ]

    # 合并连续同场景日为时期
    periods: list[dict[str, object]] = []
    cur_regime = merged.iloc[0]["regime"]
    start_idx = 0
    for i in range(1, len(merged)):
        if merged.iloc[i]["regime"] != cur_regime:
            chunk = merged.iloc[start_idx:i]
            if len(chunk) >= min_days:
                periods.append({
                    "regime": cur_regime,
                    "start": str(chunk.iloc[0]["date"].date()),
                    "end": str(chunk.iloc[-1]["date"].date()),
                    "days": len(chunk),
                    "avg_vix": round(float(chunk["vix"].mean()), 1),
                    "avg_dgs10": round(float(chunk["dgs10"].mean()), 2),
                    "avg_dxy_mom": round(float(chunk["dxy_mom"].mean()), 4),
                })
            cur_regime = merged.iloc[i]["regime"]
            start_idx = i

    # 末段
    chunk = merged.iloc[start_idx:]
    if len(chunk) >= min_days:
        periods.append({
            "regime": cur_regime,
            "start": str(chunk.iloc[0]["date"].date()),
            "end": str(chunk.iloc[-1]["date"].date()),
            "days": len(chunk),
            "avg_vix": round(float(chunk["vix"].mean()), 1),
            "avg_dgs10": round(float(chunk["dgs10"].mean()), 2),
            "avg_dxy_mom": round(float(chunk["dxy_mom"].mean()), 4),
        })

    return periods


# ── 基金数据 ──────────────────────────────────────────────────────────────────

def classify_manager_importance(fund_type: str, fund_name: str) -> tuple[float, str]:
    ft = (fund_type + fund_name).lower()
    index_kw = (
        "指数", "etf", "被动", "index", "标普", "s&p", "纳斯达克", "nasdaq",
        "纳指", "恒生", "hang seng", "日经", "nikkei", "dax", "msci",
        "中证", "沪深300", "罗素", "russell",
    )
    if any(k in ft for k in index_kw):
        return 0.0, "指数型"
    theme_kw = ("新能源", "芯片", "半导体", "电力", "有色", "医药", "消费", "科技互联网")
    if any(k in ft for k in theme_kw):
        return 0.4, "主题型"
    return 0.8, "主动型"


def fetch_qdii_universe(sample_n: int = 50) -> pd.DataFrame:
    """获取 QDII 基金列表，按规模/历史过滤后采样。"""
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
        elif "近3年" in cl or "近36月" in cl:
            r_rename[c] = "return_3y"
    rank = rank.rename(columns=r_rename)
    rank["fund_code"] = rank["fund_code"].astype(str).str.zfill(6)
    if "return_3y" in rank.columns:
        rank["return_3y"] = pd.to_numeric(rank["return_3y"], errors="coerce")

    merged = qdii.merge(rank[["fund_code", "return_3y"]], on="fund_code", how="left")
    merged = merged[merged["return_3y"].notna()].copy()
    print(f"  有3年业绩: {len(merged)} 只")

    if len(merged) > sample_n:
        merged = merged.sample(n=sample_n, random_state=42)
        print(f"  采样 {sample_n} 只")

    # 经理分类
    merged[["mgr_importance", "mgr_type"]] = merged.apply(
        lambda r: pd.Series(classify_manager_importance(str(r["fund_type"]), str(r["fund_name"]))),
        axis=1,
    )
    return merged.reset_index(drop=True)


def fetch_fund_nav_batch(codes: list[str], years: int = 10) -> dict[str, pd.DataFrame]:
    """批量获取基金净值，带磁盘缓存。"""
    from core.utils import fetch_fund_nav, cached_df
    cache_file = _ROOT / "data" / "cache" / "nav_batch_cache.csv"
    cache: dict[str, pd.DataFrame] = {}

    if cache_file.exists():
        try:
            raw = pd.read_csv(cache_file, parse_dates=["date"])
            for code in raw["fund_code"].unique():
                sub = raw[raw["fund_code"] == code][["date", "nav"]].copy()
                sub["date"] = pd.to_datetime(sub["date"])
                cache[code] = sub
            print(f"  NAV 缓存命中 {len(cache)} 只")
        except Exception as e:
            print(f"[warn] NAV缓存读取失败: {e}")

    to_fetch = [c for c in codes if c not in cache]
    if to_fetch:
        print(f"  需获取 {len(to_fetch)} 只基金净值...")
        for i, code in enumerate(to_fetch, 1):
            if i % 10 == 0 or i == len(to_fetch):
                print(f"    {i}/{len(to_fetch)}")
            df = fetch_fund_nav(code, years=years)
            if df is not None and not df.empty:
                df = df.copy()
                df["date"] = pd.to_datetime(df["date"])
                cache[code] = df[["date", "nav"]]

        # 写缓存
        if cache:
            frames = []
            for code, df in cache.items():
                tmp = df[["date", "nav"]].copy()
                tmp["fund_code"] = code
                frames.append(tmp)
            all_nav = pd.concat(frames, ignore_index=True)
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            all_nav.to_csv(cache_file, index=False, encoding="utf-8-sig")
            print(f"  NAV 缓存已写入 ({len(cache)} 只)")

    return cache


# ── 基金因子计算 ──────────────────────────────────────────────────────────────

def compute_fund_factors(
    nav_data: dict[str, pd.DataFrame],
    cutoff_date: str,
    universe: pd.DataFrame,
) -> pd.DataFrame:
    """用 cutoff_date 之前的数据计算基金因子。"""
    from core.utils import calc_risk_metrics
    cutoff = pd.Timestamp(cutoff_date)
    rows: list[dict[str, object]] = []

    for code in nav_data:
        df = nav_data[code]
        hist = df[df["date"] < cutoff]
        if len(hist) < 252:
            continue

        metrics = calc_risk_metrics(hist)
        uni_row = universe[universe["fund_code"] == code]
        if uni_row.empty:
            continue
        row = uni_row.iloc[0]

        rows.append({
            "fund_code": code,
            "sharpe": metrics.get("sharpe", 0.0),
            "max_drawdown": metrics.get("max_drawdown", 0.0),
            "tenure_years": 5.0,  # ponytail: 不拉经理数据，用固定值
            "aum_billion": 15.0,  # ponytail: 不拉规模数据，用固定值
            "mgr_importance": row.get("mgr_importance", 0.5),
        })

    return pd.DataFrame(rows)


def compute_regime_returns(
    nav_data: dict[str, pd.DataFrame],
    period: dict[str, object],
) -> pd.Series:
    """计算每只基金在指定时期的收益率。"""
    start = pd.Timestamp(period["start"])
    end = pd.Timestamp(period["end"])
    returns: dict[str, float] = {}

    for code, df in nav_data.items():
        period_nav = df[(df["date"] >= start) & (df["date"] <= end)]
        if len(period_nav) < 10:
            continue
        ret = float(period_nav["nav"].iloc[-1]) / float(period_nav["nav"].iloc[0]) - 1
        days = (period_nav["date"].iloc[-1] - period_nav["date"].iloc[0]).days
        if days > 0:
            ann_ret = (1 + ret) ** (365.0 / days) - 1
        else:
            ann_ret = ret
        returns[code] = ann_ret

    return pd.Series(returns)


def compute_portfolio_sharpe(
    nav_data: dict[str, pd.DataFrame],
    period: dict[str, object],
    fund_codes: list[str],
) -> float:
    """计算等权组合在指定时期的 Sharpe 比率（年化）。"""
    start = pd.Timestamp(period["start"])
    end = pd.Timestamp(period["end"])

    daily_rets_list: list[pd.Series] = []
    for code in fund_codes:
        if code not in nav_data:
            continue
        df = nav_data[code]
        period_nav = df[(df["date"] >= start) & (df["date"] <= end)].copy()
        if len(period_nav) < 10:
            continue
        dr = period_nav["nav"].pct_change().dropna()
        dr.index = period_nav["date"].iloc[1:]
        daily_rets_list.append(dr)

    if not daily_rets_list:
        return 0.0

    # 等权组合日收益率
    combined = pd.concat(daily_rets_list, axis=1).fillna(0)
    portfolio_daily = combined.mean(axis=1)

    if len(portfolio_daily) < 5 or portfolio_daily.std() == 0:
        return 0.0

    return float(portfolio_daily.mean() / portfolio_daily.std() * (252 ** 0.5))


# ── 归一化工具 ────────────────────────────────────────────────────────────────

def _norm_score(series: pd.Series, low: float, high: float, invert: bool = False) -> pd.Series:
    clipped = series.clip(low, high)
    score = (clipped - low) / (high - low) * 100
    return 100 - score if invert else score


# ── Phase 1: 5 因子基金选择穷举 ──────────────────────────────────────────────

def build_fund_weight_grid() -> list[dict[str, float]]:
    """穷举 5 因子权重组合（归一化后 0.05~0.60 合法区间）。"""
    keys = list(FUND_FACTOR_CANDIDATES.keys())
    raw_combos = list(product(*[FUND_FACTOR_CANDIDATES[k] for k in keys]))
    valid: list[dict[str, float]] = []
    for combo in raw_combos:
        w = dict(zip(keys, combo))
        total = sum(w.values())
        normed = {k: v / total for k, v in w.items()}
        if all(0.05 <= v <= 0.60 for v in normed.values()):
            valid.append(normed)
    return valid


def backtest_fund_selection(
    fund_metrics: pd.DataFrame,
    returns: pd.Series,
    grid: list[dict[str, float]],
    nav_data: dict[str, pd.DataFrame] | None = None,
    period: dict[str, object] | None = None,
    top_n: int = 5,
) -> list[dict[str, object]]:
    """对给定权重网格做基金选择回测。"""
    df = fund_metrics.copy()
    df["s_sharpe"] = _norm_score(df["sharpe"], 0.0, 2.0)
    df["s_tenure"] = _norm_score(df["tenure_years"], 0.0, 10.0)
    df["s_size"] = _norm_score(df["aum_billion"], 2.0, 50.0)
    df["s_dd"] = _norm_score(df["max_drawdown"], -0.50, -0.05, invert=True)
    df["s_mgr"] = df["mgr_importance"] * 100

    results: list[dict[str, object]] = []
    for weights in grid:
        df["_score"] = (
            df["s_sharpe"] * weights["sharpe"]
            + df["s_tenure"] * weights["mgr_tenure"]
            + df["s_size"] * weights["fund_size"]
            + df["s_dd"] * weights["max_drawdown"]
            + df["s_mgr"] * weights["manager_importance"]
        )
        top_funds = df.nlargest(top_n, "_score")["fund_code"].tolist()
        fund_rets = [returns.get(c, 0.0) for c in top_funds if c in returns.index]
        avg_ret = float(np.mean(fund_rets)) if fund_rets else 0.0
        sharpe = compute_portfolio_sharpe(nav_data, period, top_funds) if nav_data and period else 0.0
        results.append({
            "weights": weights,
            "avg_return": avg_ret,
            "sharpe": sharpe,
            "top_funds": top_funds,
        })

    results.sort(key=lambda x: x["avg_return"], reverse=True)
    return results


# ── Phase 2: 16 因子评分随机搜索 ─────────────────────────────────────────────

def generate_random_weights(factors: list[str], n: int, seed: int = 42) -> list[dict[str, float]]:
    """Dirichlet 分布采样 n 组随机权重。"""
    rng = np.random.default_rng(seed)
    vectors = rng.dirichlet(np.ones(len(factors)), size=n)
    return [dict(zip(factors, v.tolist())) for v in vectors]


def compute_macro_factor_scores(
    fred: dict[str, pd.DataFrame],
    target_date: str,
) -> dict[str, float]:
    """用 FRED 数据计算 16 因子中的宏观因子分（0-100），其余用中性 50。"""
    td = pd.Timestamp(target_date)

    def _latest(series_id: str, default: float = 50.0) -> float:
        if series_id not in fred:
            return default
        s = fred[series_id]
        before = s[s["date"] <= td]
        if before.empty:
            return default
        return float(before.iloc[-1]["value"])

    def _momentum(series_id: str, days: int = 22) -> float:
        if series_id not in fred:
            return 0.0
        s = fred[series_id]
        before = s[s["date"] <= td]
        if len(before) < days:
            return 0.0
        cur = float(before.iloc[-1]["value"])
        prev = float(before.iloc[-days]["value"])
        return (cur - prev) / prev if prev else 0.0

    vix = _latest("VIXCLS", 20.0)
    dgs10 = _latest("DGS10", 3.0)
    dxy_mom = _momentum("DTWEXBGS", 22)
    hy_spread = _latest("BAMLH0A0HYM2", 4.0)

    # VIX → vix_risk_score (高VIX = 高风险 = 高分)
    vix_score = max(0.0, min(100.0, (vix - 12) / (35 - 12) * 100))

    # DGS10 → valuation_rate_score (高利率 = 高估值压力 = 高分)
    rate_score = max(0.0, min(100.0, (dgs10 - 2.0) / (5.5 - 2.0) * 100))

    # DGS10 → real_rate_score (高利率 = 高实际利率 = 高分)
    real_rate_score = max(0.0, min(100.0, (dgs10 - 1.0) / (3.0 - 1.0) * 100))

    # DXY momentum → currency_score (DXY上行 = 强美元 = 高分)
    currency_score = max(0.0, min(100.0, 50 + dxy_mom * 500))

    # HY spread → credit_spread_score (高利差 = 高信用风险 = 高分)
    credit_score = max(0.0, min(100.0, (hy_spread - 3.0) / (8.0 - 3.0) * 100))

    # risk_appetite = VIX + credit 混合
    risk_appetite = vix_score * 0.55 + credit_score * 0.45

    # trend_score: DXY 动量 + VIX 方向
    trend_score = max(0.0, min(100.0, 50 - dxy_mom * 300 + (vix - 20) * 1.5))

    return {
        "fund_nav_score": 50.0,  # 基金自身指标，各基金不同
        "price_position_score": 50.0,  # 需要 S&P 500 历史
        "trend_score": trend_score,
        "kline_score": 50.0,  # 需要 OHLCV
        "flow_score": 50.0,  # 需要成交量
        "risk_appetite_score": risk_appetite,
        "vix_risk_score": vix_score,
        "credit_spread_score": credit_score,
        "valuation_rate_score": rate_score,
        "real_rate_score": real_rate_score,
        "currency_score": currency_score,
        "growth_relative_score": 50.0,  # 需要 QQQ/SPY
        "market_width_score": 50.0,  # 需要 breadth
        "fund_premium_score": 50.0,  # 基金溢价
        "ssf_sentiment_score": 50.0,  # 社保数据
        "qdii_purity_score": 50.0,  # QDII 纯度
    }


def backtest_scoring_weights(
    fund_metrics: pd.DataFrame,
    returns: pd.Series,
    macro_scores: dict[str, float] | None = None,
    nav_data: dict[str, pd.DataFrame] | None = None,
    period: dict[str, object] | None = None,
    n_combos: int = 720,
    top_n: int = 5,
    seed: int = 42,
) -> list[dict[str, object]]:
    """16 因子随机搜索回测。

    macro_scores: 宏观因子分（VIX/DGS10/DXY/credit 计算），
    基金自身因子（fund_nav_score 等）从 fund_metrics 取。
    """
    df = fund_metrics.copy()
    scores = macro_scores or {f: 50.0 for f in SCORING_FACTORS}

    df["fund_nav_score"] = _norm_score(df["sharpe"], 0.0, 2.0)
    for f in SCORING_FACTORS:
        if f not in df.columns:
            df[f] = scores.get(f, 50.0)

    weight_vectors = generate_random_weights(SCORING_FACTORS, n_combos, seed)

    results: list[dict[str, object]] = []
    for w in weight_vectors:
        total_w = sum(w.values())
        normed = {k: v / total_w for k, v in w.items()}
        df["_score"] = sum(df[f] * normed[f] for f in SCORING_FACTORS)
        top_funds = df.nlargest(top_n, "_score")["fund_code"].tolist()
        fund_rets = [returns.get(c, 0.0) for c in top_funds if c in returns.index]
        avg_ret = float(np.mean(fund_rets)) if fund_rets else 0.0
        sharpe = compute_portfolio_sharpe(nav_data, period, top_funds) if nav_data and period else 0.0
        results.append({
            "weights": normed,
            "avg_return": avg_ret,
            "sharpe": sharpe,
            "top_funds": top_funds,
        })

    results.sort(key=lambda x: x["avg_return"], reverse=True)
    return results


# ── 自动更新 ──────────────────────────────────────────────────────────────────

def auto_update_dynamic_weights(regime_results: dict[str, dict[str, float]]) -> bool:
    """更新 macro_monitor.py 中的 get_dynamic_weights 函数。"""
    target = _ROOT / "tools" / "macro_monitor.py"
    content = target.read_text(encoding="utf-8")
    lines = content.split("\n")

    # 找到 get_dynamic_weights 函数
    func_start = None
    func_end = None
    for i, line in enumerate(lines):
        if line.strip().startswith("def get_dynamic_weights("):
            func_start = i
        elif func_start is not None and line and not line.startswith(" ") and not line.startswith("\t") and line.strip().startswith("def "):
            func_end = i
            break
    if func_start is None:
        print("  ⚠ 找不到 get_dynamic_weights 函数")
        return False
    if func_end is None:
        func_end = len(lines)

    # 生成新函数
    tw = regime_results.get("tightening", {"sharpe": 0.17, "mgr_tenure": 0.25, "fund_size": 0.25, "max_drawdown": 0.17, "manager_importance": 0.17})
    ew = regime_results.get("easing", {"sharpe": 0.30, "mgr_tenure": 0.10, "fund_size": 0.15, "max_drawdown": 0.10, "manager_importance": 0.35})
    nw = regime_results.get("normal", {"sharpe": 0.20, "mgr_tenure": 0.20, "fund_size": 0.20, "max_drawdown": 0.15, "manager_importance": 0.25})

    def _fmt(w: dict[str, float]) -> str:
        return ", ".join(f'"{k}": {v:.3f}' for k, v in w.items())

    new_func = f'''def get_dynamic_weights(
    fund_type_tag: str,
    macro_data: dict[str, pd.DataFrame] | None = None,
) -> dict[str, float]:
    """根据基金类型 + 宏观场景动态选择因子权重（场景回测自动生成）。

    场景分类:
      紧缩防御: VIX>25 或 DGS10>4.0% — 高波动/高利率，防守优先
      宽松进攻: VIX<20 且 DGS10<3.5% 且 DXY下行 — 低波动低利率弱美元
      常态震荡: 其他

    权重来源: tools/factor_backtest.py 宏观场景回测
    """
    # 基准权重（主题型固定）
    if fund_type_tag == "主题型":
        w = {{"sharpe": 0.33, "mgr_tenure": 0.08, "fund_size": 0.17, "max_drawdown": 0.08, "manager_importance": 0.33}}
    else:
        w = {{"sharpe": 0.20, "mgr_tenure": 0.20, "fund_size": 0.20, "max_drawdown": 0.15, "manager_importance": 0.25}}

    if macro_data is None:
        return w

    # 宏观场景分类
    vix = 20.0
    dgs10 = 3.0
    dxy_mom = 0.0
    if "VIXCLS" in macro_data:
        vix = float(macro_data["VIXCLS"].iloc[-1]["value"])
    if "DGS10" in macro_data:
        dgs10 = float(macro_data["DGS10"].iloc[-1]["value"])
    if "DTWEXBGS" in macro_data:
        dxy = macro_data["DTWEXBGS"]
        if len(dxy) >= 22:
            cur = float(dxy.iloc[-1]["value"])
            prev = float(dxy.iloc[-22]["value"])
            dxy_mom = (cur - prev) / prev if prev else 0.0

    if vix > 25 or dgs10 > 4.0:
        w = {{{_fmt(tw)}}}
    elif vix < 20 and dgs10 < 3.5 and dxy_mom < 0:
        w = {{{_fmt(ew)}}}
    else:
        w = {{{_fmt(nw)}}}

    # 主题型不应用场景权重
    if fund_type_tag == "主题型":
        w = {{"sharpe": 0.33, "mgr_tenure": 0.08, "fund_size": 0.17, "max_drawdown": 0.08, "manager_importance": 0.33}}

    total = sum(w.values())
    return {{k: v / total for k, v in w.items()}}
'''

    new_lines = lines[:func_start] + new_func.split("\n") + lines[func_end:]
    target.write_text("\n".join(new_lines), encoding="utf-8")
    print(f"  ✅ get_dynamic_weights 已更新 ({target})")
    return True


def auto_update_config_weights(regime_results: dict[str, dict[str, float]]) -> bool:
    """更新 config.py 中的评分权重字典（归一化到 sum=1.0）。"""
    target = _ROOT / "core" / "config.py"
    content = target.read_text(encoding="utf-8")

    def _normalize(w: dict[str, float]) -> dict[str, float]:
        total = sum(w.values())
        if total <= 0:
            return w
        return {k: v / total for k, v in w.items()}

    def _fmt_dict(name: str, weights: dict[str, float]) -> str:
        normed = _normalize(weights)
        lines = [f"{name}: dict[str, float] = {{"]
        for k, v in normed.items():
            lines.append(f'    "{k}": {v:.2f},')
        lines.append("}")
        return "\n".join(lines)

    # ponytail: 只更新有回测结果的 regime，不动其他的
    import re
    for dict_name, key in [("NORMAL_SCORE_WEIGHTS", "normal"), ("STRONG_BULL_SCORE_WEIGHTS", "easing"), ("PANIC_SCORE_WEIGHTS", "tightening")]:
        if key in regime_results:
            pattern = rf"{dict_name}: dict\[str, float\] = \{{[^}}]*\}}"
            replacement = _fmt_dict(dict_name, regime_results[key])
            content = re.sub(pattern, replacement, content, flags=re.DOTALL)

    target.write_text(content, encoding="utf-8")
    print(f"  ✅ config.py 评分权重已更新")
    return True


# ── 报告 ──────────────────────────────────────────────────────────────────────

def print_regime_report(
    periods: list[dict[str, object]],
    fund_results: dict[str, list[dict[str, object]]],
    scoring_results: dict[str, list[dict[str, object]]],
) -> dict[str, dict[str, float]]:
    """打印回测报告，返回最优权重。"""
    REGIME_NAMES = {"tightening": "紧缩防御", "easing": "宽松进攻", "normal": "常态震荡"}
    best_fund_weights: dict[str, dict[str, float]] = {}
    best_scoring_weights: dict[str, dict[str, float]] = {}

    # 时期汇总
    print(f"\n{'='*80}")
    print("宏观场景划分")
    print(f"{'='*80}")
    for p in periods:
        print(f"  {REGIME_NAMES.get(p['regime'], p['regime'])} | "
              f"{p['start']} ~ {p['end']} ({p['days']}天) | "
              f"VIX={p['avg_vix']} DGS10={p['avg_dgs10']}% DXY动量={p['avg_dxy_mom']:.2%}")

    # Phase 1: 5 因子
    print(f"\n{'='*80}")
    print("Phase 1: 5 因子基金选择权重回测（穷举）")
    print(f"{'='*80}")
    for regime in ["tightening", "easing", "normal"]:
        if regime not in fund_results or not fund_results[regime]:
            continue
        top3 = fund_results[regime][:3]
        worst = fund_results[regime][-1]
        best = top3[0]
        best_fund_weights[regime] = best["weights"]

        print(f"\n  ── {REGIME_NAMES[regime]} ──")
        for i, r in enumerate(top3, 1):
            w_str = " ".join(f"{k[:4]}={v:.0%}" for k, v in r["weights"].items())
            sharpe_str = f"Sharpe={r['sharpe']:.2f}" if r.get('sharpe') else ""
            print(f"    #{i} 收益={r['avg_return']:+.1%} {sharpe_str} | {w_str}")
        print(f"    最差: 收益={worst['avg_return']:+.1%}")

    # Phase 2: 16 因子
    print(f"\n{'='*80}")
    print("Phase 2: 16 因子评分权重回测（720 随机搜索）")
    print(f"{'='*80}")
    for regime in ["tightening", "easing", "normal"]:
        if regime not in scoring_results or not scoring_results[regime]:
            continue
        top3 = scoring_results[regime][:3]
        best = top3[0]
        best_scoring_weights[regime] = best["weights"]

        print(f"\n  ── {REGIME_NAMES[regime]} ──")
        for i, r in enumerate(top3, 1):
            sig = {k: v for k, v in r["weights"].items() if v > 0.05}
            w_str = " ".join(f"{k[:8]}={v:.0%}" for k, v in sorted(sig.items(), key=lambda x: -x[1])[:6])
            sharpe_str = f"Sharpe={r['sharpe']:.2f}" if r.get('sharpe') else ""
            print(f"    #{i} 收益={r['avg_return']:+.1%} {sharpe_str} | {w_str} ...")

    # 对比
    print(f"\n{'='*80}")
    print("场景权重对比")
    print(f"{'='*80}")
    print(f"  {'场景':<10} {'Sharpe':>8} {'任期':>8} {'规模':>8} {'回撤':>8} {'经理性':>8}")
    for regime in ["tightening", "easing", "normal"]:
        if regime in best_fund_weights:
            w = best_fund_weights[regime]
            print(f"  {REGIME_NAMES[regime]:<10} "
                  f"{w['sharpe']:>7.0%} {w['mgr_tenure']:>7.0%} "
                  f"{w['fund_size']:>7.0%} {w['max_drawdown']:>7.0%} "
                  f"{w['manager_importance']:>7.0%}")

    return best_scoring_weights


# ── 主流程 ────────────────────────────────────────────────────────────────────

def run_backtest(years: int = 10, sample_n: int = 50, apply: bool = False) -> None:
    """宏观场景分类回测主流程。"""
    print("=" * 60)
    print("宏观场景分类回测引擎")
    print("=" * 60)

    # ── Step 1: FRED 宏观数据 ──────────────────────────────────────────────────
    print("\n[1/6] 拉取 FRED 历史数据...")
    fred: dict[str, pd.DataFrame] = {}
    for series_id in FRED_SERIES_BT:
        df = fetch_fred_history(series_id, years=years)
        if not df.empty:
            fred[series_id] = df
            print(f"    {series_id}: {len(df)} 天")
        else:
            print(f"    ⚠ {series_id} 获取失败")

    if "VIXCLS" not in fred:
        print("  ⚠ VIX 数据不可用，无法回测")
        return

    # ── Step 2: 宏观场景划分 ──────────────────────────────────────────────────
    print("\n[2/6] 划分宏观场景...")
    periods = build_regime_periods(
        fred.get("VIXCLS", pd.DataFrame()),
        fred.get("DGS10", pd.DataFrame()),
        fred.get("DTWEXBGS", pd.DataFrame()),
        min_days=30,
    )
    print(f"  发现 {len(periods)} 个场景时期")

    if not periods:
        print("  ⚠ 无有效场景时期")
        return

    # 统计
    from collections import Counter
    regime_counts = Counter(p["regime"] for p in periods)
    for r, c in regime_counts.items():
        total_days = sum(p["days"] for p in periods if p["regime"] == r)
        print(f"    {r}: {c} 段, 共 {total_days} 天")

    # ── Step 3: 基金数据 ──────────────────────────────────────────────────────
    print("\n[3/6] 获取基金数据...")
    universe = fetch_qdii_universe(sample_n=sample_n)
    codes = universe["fund_code"].tolist()
    nav_data = fetch_fund_nav_batch(codes, years=years)
    print(f"  有效基金: {len(nav_data)} 只")

    if len(nav_data) < 10:
        print("  ⚠ 有效基金太少")
        return

    # ── Step 4: 构建基金因子 + 收益 ──────────────────────────────────────────
    print("\n[4/6] 计算各场景基金因子和收益...")
    regime_data: dict[str, dict[str, object]] = {}
    for p in periods:
        key = f"{p['regime']}_{p['start']}"
        metrics = compute_fund_factors(nav_data, p["start"], universe)
        returns = compute_regime_returns(nav_data, p)
        if len(metrics) < 5 or returns.empty:
            continue
        regime_data[key] = {"period": p, "metrics": metrics, "returns": returns}
        print(f"    {p['regime']} {p['start']}~{p['end']}: {len(metrics)} 只因子, {len(returns)} 只收益")

    if not regime_data:
        print("  ⚠ 无有效场景数据")
        return

    # ── Step 5: 权重回测 ──────────────────────────────────────────────────────
    print("\n[5/6] 运行权重回测...")
    fund_grid = build_fund_weight_grid()
    print(f"  5 因子网格: {len(fund_grid)} 种组合")

    # 按场景类型聚合回测
    fund_results_by_regime: dict[str, list[dict[str, object]]] = {"tightening": [], "easing": [], "normal": []}
    scoring_results_by_regime: dict[str, list[dict[str, object]]] = {"tightening": [], "easing": [], "normal": []}

    for key, data in regime_data.items():
        p = data["period"]
        regime = p["regime"]
        metrics: pd.DataFrame = data["metrics"]
        returns: pd.Series = data["returns"]

        # Phase 1: 5 因子
        results = backtest_fund_selection(metrics, returns, fund_grid, nav_data=nav_data, period=p)
        fund_results_by_regime[regime].extend(results)

        # Phase 2: 16 因子（用真实宏观因子分）
        macro_scores = compute_macro_factor_scores(fred, p["start"])
        results2 = backtest_scoring_weights(metrics, returns, macro_scores=macro_scores, nav_data=nav_data, period=p, n_combos=720)
        scoring_results_by_regime[regime].extend(results2)

    # 每个场景取最优（去重按 weights 排序）
    for regime in fund_results_by_regime:
        if fund_results_by_regime[regime]:
            fund_results_by_regime[regime].sort(key=lambda x: x["avg_return"], reverse=True)
        if scoring_results_by_regime[regime]:
            scoring_results_by_regime[regime].sort(key=lambda x: x["avg_return"], reverse=True)

    # ── Step 6: 报告 + 自动更新 ───────────────────────────────────────────────
    print("\n[6/6] 生成报告...")
    best_scoring = print_regime_report(periods, fund_results_by_regime, scoring_results_by_regime)

    # 自动更新 5 因子基金选择权重
    if apply:
        print(f"\n{'='*80}")
        print("自动更新配置")
        print(f"{'='*80}")
        best_fund: dict[str, dict[str, float]] = {}
        for regime in ["tightening", "easing", "normal"]:
            if fund_results_by_regime[regime]:
                best_fund[regime] = fund_results_by_regime[regime][0]["weights"]
        auto_update_dynamic_weights(best_fund)
        # ponytail: 16 因子是市场级信号（所有基金同分），无法在场景层面区分基金
        # config 权重保持人工调优，回测只指导 get_dynamic_weights 的基金选择权重
        print("  ⚠ 16 因子评分权重跳过（市场级信号无法区分基金，保持人工调优）")
    else:
        print(f"\n  💡 加 --apply 可自动更新 get_dynamic_weights()")

    # 保存结果
    import json
    out_path = _ROOT / "results" / "macro_regime_backtest.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "run_time": datetime.now().isoformat(),
        "periods": periods,
        "best_fund_weights": {
            r: {
                "weights": {k: round(v, 4) for k, v in w.items()},
                "return": round(fund_results_by_regime[r][0]["avg_return"], 4),
                "sharpe": round(fund_results_by_regime[r][0].get("sharpe", 0), 2),
            }
            for r, w in ((regime, fund_results_by_regime[regime][0]["weights"])
                         for regime in fund_results_by_regime if fund_results_by_regime[regime])
        },
        "best_scoring_weights": {
            r: {k: round(v, 4) for k, v in w.items()}
            for r, w in best_scoring.items()
        },
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"\n  结果已保存: {out_path}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="宏观场景分类回测引擎")
    parser.add_argument("--years", type=int, default=10, help="回测年数（默认10）")
    parser.add_argument("--sample", type=int, default=50, help="基金采样数（默认50）")
    parser.add_argument("--apply", action="store_true", help="自动更新配置")
    args = parser.parse_args()
    run_backtest(years=args.years, sample_n=args.sample, apply=args.apply)
