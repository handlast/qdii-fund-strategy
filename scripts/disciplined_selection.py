"""有纪律的选基策略回测。

规则：
1. 候选池：QDII + 政策利好国内基金（新能源/半导体/AI/军工等）
2. 过滤：AUM 2~200亿，成立 2年+，经理从业 1年+
3. 排序：多因子打分（Sharpe + 最大回撤 + Calmar + 动量 + 一致性）
4. 买入：Top-K
5. 卖出：止盈 / 止损 / 排名掉出阈值 / 经理更换

用法：
    python scripts/disciplined_selection.py
    python scripts/disciplined_selection.py --top 5 --tp 30 --sl -15
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

import argparse
import sys
import time
from collections.abc import Mapping
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.utils import calc_risk_metrics
from core.data_fetcher import (
    fetch_fund_nav_from_akshare,
    load_nav_csv_with_metadata,
    write_nav_csv_with_metadata,
)
from core.metrics import (
    DEFAULT_RETURN_BASIS,
    RETURN_BASIS_ACC_RESEARCH,
    RETURN_BASIS_ADJUSTED_RESEARCH,
    RETURN_BASIS_UNIT_RESEARCH,
)

DATA_DIR = _ROOT / "data" / "historical"

# ── 政策利好关键词 ──────────────────────────────────────────────────────────

POLICY_KEYWORDS = [
    "新能源", "光伏", "半导体", "芯片", "人工智能", "AI", "军工", "国防",
    "医药", "医疗", "创新药", "消费", "内需", "碳中和", "数字经济",
    "信创", "专精特新", "高端制造", "新材料", "生物科技", "5G", "物联网",
    "碳达峰", "绿色", "低碳", "安全", "自主可控", "国产替代",
]

# QDII 关键词
QDII_KEYWORDS = [
    "全球", "QDII", "海外", "美国", "纳斯达克", "标普", "亚太", "欧洲",
    "日本", "印度", "科技互联", "恒生", "日经", "德国", "越南", "印尼",
]


# ── 基金宇宙 ──────────────────────────────────────────────────────────────

def build_universe(sample_size: int = 150, seed: int = 42) -> list[dict]:
    """构建候选基金池：QDII + 政策利好国内基金。"""
    import akshare as ak
    rng = np.random.RandomState(seed)

    print("[1/6] 构建候选基金池...")
    df = ak.fund_open_fund_rank_em(symbol="全部")
    df.columns = [
        "rank", "code", "name", "date", "nav", "acc_nav",
        "daily_chg", "chg_1w", "chg_1m", "chg_3m", "chg_6m",
        "chg_1y", "chg_2y", "chg_3y", "chg_ytd", "chg_since", "fee", "fee_rate",
    ]

    # 标记基金类型
    def classify(name: str) -> str:
        if any(kw in name for kw in QDII_KEYWORDS):
            return "qdii"
        if any(kw in name for kw in POLICY_KEYWORDS):
            return "policy"
        return "other"

    df["type"] = df["name"].astype(str).apply(classify)
    candidates = df[df["type"] != "other"].copy()

    # 去重 A/C 份额
    seen: dict[str, str] = {}
    name_map: dict[str, str] = {}
    type_map: dict[str, str] = {}
    for _, row in candidates.iterrows():
        code = str(row["code"]).zfill(6)
        name = str(row["name"]).replace("（", "(").split("(")[0].strip()
        base = name.replace("C", "").replace("A", "").strip()
        if base not in seen or code > seen[base]:
            seen[base] = code
            name_map[code] = str(row["name"])
            type_map[code] = row["type"]

    all_codes = list(seen.values())

    # 分层抽样
    qdii_codes = [c for c in all_codes if type_map.get(c) == "qdii"]
    policy_codes = [c for c in all_codes if type_map.get(c) == "policy"]

    n_qdii = min(sample_size * 2 // 3, len(qdii_codes))
    n_policy = min(sample_size - n_qdii, len(policy_codes))

    sampled = rng.choice(qdii_codes, size=n_qdii, replace=False).tolist()
    if n_policy > 0:
        sampled.extend(rng.choice(policy_codes, size=n_policy, replace=False).tolist())

    result = []
    for code in sampled:
        result.append({"code": code, "name": name_map.get(code, ""), "type": type_map.get(code, "")})

    print(f"  QDII {len(qdii_codes)} 只，政策利好 {len(policy_codes)} 只")
    print(f"  抽样 {len(result)} 只 (QDII {n_qdii}, 政策 {n_policy})")
    return result


# ── 净值拉取 ──────────────────────────────────────────────────────────────

def fetch_nav(
    code: str,
    years: int = 10,
    *,
    source_metadata: Mapping[str, object] | None = None,
) -> pd.DataFrame | None:
    nav_dir = DATA_DIR / "nav"
    cache = nav_dir / f"{str(code).zfill(6)}.csv"
    if cache.exists():
        df = load_nav_csv_with_metadata(cache, parse_dates=["date"])
        if len(df) >= 120:
            return df
    try:
        df = fetch_fund_nav_from_akshare(code, source_metadata=source_metadata)
        cutoff = datetime.now() - timedelta(days=years * 365)
        df = df[df["date"] >= cutoff].reset_index(drop=True)
        if len(df) < 120:
            return None
        nav_dir.mkdir(parents=True, exist_ok=True)
        write_nav_csv_with_metadata(df, cache, source_metadata=source_metadata)
        return df
    except Exception as e:
        log.debug("NAV获取失败 %s: %s", code, e)
        return None


def fetch_all_nav(
    funds: list[dict],
    years: int = 10,
    *,
    source_metadata: Mapping[str, object] | None = None,
) -> dict[str, pd.DataFrame]:
    print(f"[2/6] 拉取 {len(funds)} 只基金净值...")
    data: dict[str, pd.DataFrame] = {}
    for i, fund in enumerate(funds):
        df = fetch_nav(fund["code"], years, source_metadata=source_metadata)
        if df is not None:
            data[fund["code"]] = df
        if (i + 1) % 20 == 0:
            print(f"  {i+1}/{len(funds)} ({len(data)} 有效)")
        time.sleep(0.3)
    print(f"  有效: {len(data)}")
    return data


# ── 经理信息 ──────────────────────────────────────────────────────────────

def load_manager_tenure() -> dict[str, int]:
    """从本地 managers.csv 加载经理从业天数。"""
    cache = DATA_DIR / "managers.csv"
    if not cache.exists():
        return {}
    df = pd.read_csv(cache)
    df["现任基金代码"] = df["现任基金代码"].astype(str).str.zfill(6)
    result: dict[str, int] = {}
    for _, row in df.iterrows():
        code = str(row["现任基金代码"])
        tenure = int(row.get("累计从业时间", 0))
        if code not in result or tenure > result[code]:
            result[code] = tenure
    return result


# ── 多因子打分 ──────────────────────────────────────────────────────────────

SCREEN_FACTORS = [
    "sharpe", "calmar", "max_drawdown", "annualized_return",
    "volatility", "return_consistency", "momentum_1m", "momentum_3m",
    "risk_reward", "manager_tenure",
]

FACTOR_DIRECTION = {
    "sharpe": 1, "calmar": 1, "max_drawdown": -1, "annualized_return": 1,
    "volatility": -1, "return_consistency": -1,
    "momentum_1m": 1, "momentum_3m": 1, "risk_reward": 1,
    "manager_tenure": 1,
}

# 默认权重：偏重风控
DEFAULT_WEIGHTS = {
    "sharpe": 0.15,
    "calmar": 0.10,
    "max_drawdown": 0.20,      # 最大回撤权重最高
    "annualized_return": 0.05,
    "volatility": 0.15,
    "return_consistency": 0.10,
    "momentum_1m": 0.05,
    "momentum_3m": 0.05,
    "risk_reward": 0.10,
    "manager_tenure": 0.05,
}


def _basis_column(nav_df: pd.DataFrame, return_basis: str) -> str | None:
    basis = {
        "adjusted_nav": RETURN_BASIS_ADJUSTED_RESEARCH,
        "acc_nav": RETURN_BASIS_ACC_RESEARCH,
        "unit_nav": RETURN_BASIS_UNIT_RESEARCH,
        "unit_nav_unadjusted": RETURN_BASIS_UNIT_RESEARCH,
        "nav": RETURN_BASIS_UNIT_RESEARCH,
    }.get(str(return_basis), str(return_basis))
    if basis == RETURN_BASIS_ADJUSTED_RESEARCH:
        return "adjusted_nav" if "adjusted_nav" in nav_df.columns else None
    if basis == RETURN_BASIS_ACC_RESEARCH:
        return "acc_nav" if "acc_nav" in nav_df.columns else None
    if basis == RETURN_BASIS_UNIT_RESEARCH:
        if "unit_nav" in nav_df.columns:
            return "unit_nav"
        return "nav" if "nav" in nav_df.columns else None
    raise ValueError(f"unsupported return basis: {return_basis}")


def _basis_frame(nav_df: pd.DataFrame, return_basis: str) -> pd.DataFrame:
    column = _basis_column(nav_df, return_basis)
    if column is None:
        raise ValueError(f"NAV basis {return_basis} is unavailable")
    frame = nav_df.copy()
    frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.normalize()
    frame["nav"] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=["date", "nav"]).sort_values("date").reset_index(drop=True)
    if frame.empty or not np.isfinite(frame["nav"]).all() or not (frame["nav"] > 0).all():
        raise ValueError(f"NAV basis {return_basis} contains invalid values")
    return frame


def _latest_before(frame: pd.DataFrame, date: pd.Timestamp) -> tuple[float, pd.Timestamp] | None:
    visible = frame[frame["date"] < date]
    if visible.empty:
        return None
    row = visible.iloc[-1]
    return float(row["nav"]), pd.Timestamp(row["date"])


def _next_real_nav(frame: pd.DataFrame, date: pd.Timestamp) -> tuple[float, pd.Timestamp] | None:
    future = frame[frame["date"] > date]
    if future.empty:
        return None
    row = future.iloc[0]
    return float(row["nav"]), pd.Timestamp(row["date"])


def _period_return_between_signals(
    frame: pd.DataFrame,
    signal_date: pd.Timestamp,
    next_signal_date: pd.Timestamp,
) -> float | None:
    # The decision uses information available before signal_date.  Use that
    # last visible NAV as the denominator; the first NAV inside the holding
    # interval must not silently redefine the starting point.
    start = frame[frame["date"] < signal_date]
    end = frame[frame["date"] < next_signal_date]
    if start.empty or end.empty:
        return None
    if pd.Timestamp(start.iloc[-1]["date"]) >= pd.Timestamp(end.iloc[-1]["date"]):
        return None
    start_nav = float(start.iloc[-1]["nav"])
    end_nav = float(end.iloc[-1]["nav"])
    if start_nav <= 0 or end_nav <= 0:
        return None
    return end_nav / start_nav - 1.0


def compute_factors(
    nav_df: pd.DataFrame,
    as_of: pd.Timestamp,
    tenure: int = 0,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
    include_as_of: bool = True,
) -> dict[str, float]:
    """计算单只基金在 as_of 日期的因子值。"""
    frame = _basis_frame(nav_df, return_basis)
    comparator = frame["date"] <= as_of if include_as_of else frame["date"] < as_of
    sub = frame[comparator]
    if len(sub) < 60:
        return {}

    metrics = calc_risk_metrics(sub, risk_free_rate=0.02)
    if not metrics:
        return {}

    nav = sub["nav"].values
    n = len(nav)

    recent = nav[-252:] if n >= 252 else nav
    daily_rets = np.diff(recent) / recent[:-1]
    metrics["return_consistency"] = float(np.std(daily_rets) * 100)
    metrics["volatility"] = metrics.get("annualized_vol", 0.0)

    if n >= 20:
        metrics["momentum_1m"] = float((nav[-1] / nav[-20] - 1) * 100)
    else:
        metrics["momentum_1m"] = 0.0
    if n >= 60:
        metrics["momentum_3m"] = float((nav[-1] / nav[-60] - 1) * 100)
    else:
        metrics["momentum_3m"] = 0.0

    ann_ret = metrics.get("annualized_return", 0)
    max_dd = abs(metrics.get("max_drawdown", -0.01))
    metrics["risk_reward"] = ann_ret / max_dd if max_dd > 1e-8 else 0.0
    metrics["manager_tenure"] = tenure / 365.0  # 转为年

    return metrics


def zscore_normalize(fund_factors: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    """跨截面 Z-Score。"""
    if len(fund_factors) < 3:
        return fund_factors

    factor_vals: dict[str, list[float]] = {f: [] for f in SCREEN_FACTORS}
    for fdict in fund_factors.values():
        for f in SCREEN_FACTORS:
            if f in fdict:
                factor_vals[f].append(fdict[f])

    stats_map: dict[str, tuple[float, float]] = {}
    for f in SCREEN_FACTORS:
        vals = np.array(factor_vals[f], dtype=float)
        if len(vals) > 1 and np.std(vals) > 1e-10:
            stats_map[f] = (float(np.mean(vals)), float(np.std(vals)))
        else:
            stats_map[f] = (0.0, 1.0)

    result: dict[str, dict[str, float]] = {}
    for code, fdict in fund_factors.items():
        normed: dict[str, float] = {}
        for f in SCREEN_FACTORS:
            if f in fdict:
                mean, std = stats_map[f]
                direction = FACTOR_DIRECTION.get(f, 1)
                normed[f] = direction * (fdict[f] - mean) / std
            else:
                normed[f] = 0.0
        result[code] = normed
    return result


def score_fund(factors: dict[str, float], weights: dict[str, float]) -> float:
    return sum(factors.get(f, 0.0) * w for f, w in weights.items())


# ── AUM 过滤 ──────────────────────────────────────────────────────────────

def fetch_aum_filter(codes: list[str], min_aum: float = 2.0, max_aum: float = 200.0) -> set[str]:
    """过滤规模太小或太大的基金。返回通过的代码集合。"""
    import akshare as ak
    print(f"[3/6] AUM 过滤 ({min_aum}~{max_aum}亿)...")

    # 用 fund_individual_basic_info_xq 获取规模
    passed: set[str] = set()
    for i, code in enumerate(codes):
        try:
            df = ak.fund_individual_basic_info_xq(symbol=code)
            # 找规模字段
            for _, row in df.iterrows():
                label = str(row.iloc[0]) if len(row) > 0 else ""
                if "规模" in label or "资产" in label:
                    val_str = str(row.iloc[1]) if len(row) > 1 else "0"
                    # 解析 "123.45亿" 格式
                    val_str = val_str.replace("亿", "").replace(",", "").strip()
                    try:
                        aum = float(val_str)
                        if min_aum <= aum <= max_aum:
                            passed.add(code)
                    except ValueError:
                        pass
                    break
        except Exception as e:
            log.debug("基金规模获取失败 %s: %s", code, e)
            passed.add(code)

        if (i + 1) % 20 == 0:
            print(f"  {i+1}/{len(codes)} ({len(passed)} 通过)")
        time.sleep(0.2)

    print(f"  通过: {len(passed)}/{len(codes)}")
    return passed


# ── 选基回测 ──────────────────────────────────────────────────────────────

def run_backtest(
    funds_data: dict[str, pd.DataFrame],
    fund_types: dict[str, str],
    manager_tenure: dict[str, int],
    top_k: int = 5,
    rebal_days: int = 21,
    lookback_days: int = 252,
    tp_pct: float = 30.0,
    sl_pct: float = -15.0,
    weights: dict[str, float] | None = None,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> pd.DataFrame:
    """有纪律的选基回测。

    每个换仓日：
    1. 计算所有基金多因子得分
    2. 排名前 N 为候选
    3. 已持有的基金：检查止盈/止损/排名掉出
    4. 卖出触发止损/止盈的，买入新的 Top-K
    """
    if weights is None:
        weights = DEFAULT_WEIGHTS

    return_data: dict[str, pd.DataFrame] = {}
    execution_data: dict[str, pd.DataFrame] = {}
    for code, frame in funds_data.items():
        try:
            return_data[code] = _basis_frame(frame, return_basis)
            execution_data[code] = _basis_frame(frame, RETURN_BASIS_UNIT_RESEARCH)
        except (KeyError, TypeError, ValueError) as exc:
            log.debug("跳过 %s 的 NAV basis: %s", code, exc)

    all_dates: set[pd.Timestamp] = set()
    for df in execution_data.values():
        all_dates.update(df["date"].tolist())
    common_dates = sorted(all_dates)

    if len(common_dates) < lookback_days + rebal_days:
        print("数据不足")
        return pd.DataFrame()

    start_idx = lookback_days
    rebal_indices = list(range(start_idx, len(common_dates) - rebal_days, rebal_days))

    print(f"[5/6] 选基回测: {len(rebal_indices)} 个换仓日, Top-{top_k}")
    print(f"  止盈 +{tp_pct}%, 止损 {sl_pct}%")

    # 状态
    holdings: dict[str, dict] = {}  # code -> {buy_price, buy_date, last_nav}
    portfolio_values: list[float] = [100.0]
    records: list[dict] = []

    for rebal_idx in rebal_indices:
        eval_date = common_dates[rebal_idx]
        next_date = common_dates[min(rebal_idx + rebal_days, len(common_dates) - 1)]

        # 计算所有基金因子
        raw_factors: dict[str, dict[str, float]] = {}
        current_navs: dict[str, float] = {}
        for code, nav_df in return_data.items():
            tenure = manager_tenure.get(code, 0)
            try:
                factors = compute_factors(
                    nav_df,
                    eval_date,
                    tenure,
                    return_basis=return_basis,
                    include_as_of=False,
                )
            except (KeyError, TypeError, ValueError):
                continue
            visible_execution = _latest_before(execution_data[code], eval_date)
            if factors and visible_execution is not None:
                raw_factors[code] = factors
                current_navs[code] = visible_execution[0]

        if len(raw_factors) < top_k + 2:
            continue

        # Z-Score + 打分
        normed = zscore_normalize(raw_factors)
        scores = {code: score_fund(f, weights) for code, f in normed.items()}
        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        rank_map = {code: i + 1 for i, (code, _) in enumerate(ranked)}

        # 检查现有持仓：止盈/止损/排名掉出
        to_sell: list[str] = []
        for code, pos in list(holdings.items()):
            if code not in current_navs:
                to_sell.append(code)
                continue

            current = current_navs[code]
            pnl_pct = (current / pos["buy_price"] - 1) * 100
            rank = rank_map.get(code, len(ranked))

            # 止盈
            if pnl_pct >= tp_pct:
                to_sell.append(code)
            # 止损
            elif pnl_pct <= sl_pct:
                to_sell.append(code)
            # 排名掉出 Top 30%
            elif rank > len(ranked) * 0.3:
                to_sell.append(code)

        for code in to_sell:
            del holdings[code]

        # 买入新的 Top-K（补满到 top_k 只）
        n_to_buy = top_k - len(holdings)
        for code, _ in ranked:
            if n_to_buy <= 0:
                break
            if code in holdings:
                continue
            if code not in current_navs:
                continue
            execution = _next_real_nav(execution_data[code], eval_date)
            if execution is None or execution[1] > next_date:
                continue
            holdings[code] = {
                "buy_price": execution[0],
                "buy_date": execution[1],
            }
            n_to_buy -= 1

        # 计算到下个换仓日的收益
        period_returns = []
        for code, pos in holdings.items():
            ret = _period_return_between_signals(
                return_data[code],
                eval_date,
                next_date,
            )
            if ret is not None:
                period_returns.append(ret * 100)
                execution_end = execution_data[code][
                    (execution_data[code]["date"] > eval_date)
                    & (execution_data[code]["date"] < next_date)
                ]
                if not execution_end.empty:
                    pos["buy_price"] = float(execution_end.iloc[-1]["nav"])

        port_return = np.mean(period_returns) if period_returns else 0.0
        portfolio_values.append(portfolio_values[-1] * (1 + port_return / 100))

        # 基准：等权所有基金
        bench_returns = []
        for code, nav_df in return_data.items():
            ret = _period_return_between_signals(nav_df, eval_date, next_date)
            if ret is not None:
                bench_returns.append(ret * 100)
        bench_return = np.mean(bench_returns) if bench_returns else 0.0

        records.append({
            "date": eval_date,
            "portfolio_return": port_return,
            "benchmark_return": bench_return,
            "excess_return": port_return - bench_return,
            "n_holdings": len(holdings),
            "n_sold": len(to_sell),
            "holdings": ",".join(holdings.keys()),
        })

    result = pd.DataFrame(records)
    result.attrs.update({
        "return_basis": return_basis,
        "execution_basis": RETURN_BASIS_UNIT_RESEARCH,
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
        "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
    })
    return result


# ── 随机基线 ──────────────────────────────────────────────────────────────

def run_random_baseline(
    funds_data: dict[str, pd.DataFrame],
    top_k: int = 5,
    rebal_days: int = 21,
    lookback_days: int = 252,
    n_trials: int = 100,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> pd.DataFrame:
    """随机选基基线。"""
    return_data: dict[str, pd.DataFrame] = {}
    for code, frame in funds_data.items():
        try:
            return_data[code] = _basis_frame(frame, return_basis)
        except (KeyError, TypeError, ValueError) as exc:
            log.debug("跳过 %s 的随机基线 NAV basis: %s", code, exc)
    all_dates: set[pd.Timestamp] = set()
    for df in return_data.values():
        all_dates.update(df["date"].tolist())
    common_dates = sorted(all_dates)

    start_idx = lookback_days
    rebal_indices = list(range(start_idx, len(common_dates) - rebal_days, rebal_days))

    print(f"[6/6] 随机基线: {n_trials} 次...")

    rng = np.random.RandomState(42)
    trial_returns: list[list[float]] = [[] for _ in range(n_trials)]

    for rebal_idx in rebal_indices:
        eval_date = common_dates[rebal_idx]
        next_date = common_dates[min(rebal_idx + rebal_days, len(common_dates) - 1)]

        valid_codes: list[str] = []
        forward_returns: dict[str, float] = {}
        for code, nav_df in return_data.items():
            ret = _period_return_between_signals(nav_df, eval_date, next_date)
            if ret is not None:
                forward_returns[code] = ret * 100
                valid_codes.append(code)

        if len(valid_codes) < top_k:
            continue

        for trial in range(n_trials):
            chosen = rng.choice(valid_codes, size=top_k, replace=False)
            avg_ret = np.mean([forward_returns.get(c, 0.0) for c in chosen])
            trial_returns[trial].append(avg_ret)

    results = []
    for trial in range(n_trials):
        cum = np.prod([1 + r / 100 for r in trial_returns[trial]]) - 1
        results.append({"trial": trial, "cumulative_return": cum * 100})
    result = pd.DataFrame(results)
    result.attrs.update({
        "return_basis": return_basis,
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
        "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
    })
    return result


# ── 报告 ──────────────────────────────────────────────────────────────────

def print_report(bt: pd.DataFrame, random_df: pd.DataFrame) -> None:
    if bt.empty:
        print("无数据")
        return

    port_cum = np.prod([1 + r / 100 for r in bt["portfolio_return"]]) - 1
    bench_cum = np.prod([1 + r / 100 for r in bt["benchmark_return"]]) - 1
    random_mean = random_df["cumulative_return"].mean()
    random_std = random_df["cumulative_return"].std()
    port_vs_random_z = (port_cum * 100 - random_mean) / random_std if random_std > 0 else 0
    win_rate = (bt["excess_return"] > 0).mean() * 100

    # 最大连续跑输
    under = (bt["excess_return"] < 0).astype(int)
    max_streak = 0
    cur = 0
    for v in under:
        if v:
            cur += 1
            max_streak = max(max_streak, cur)
        else:
            cur = 0

    # 分年统计
    bt["year"] = bt["date"].dt.year
    yearly = bt.groupby("year").agg({
        "portfolio_return": lambda x: np.prod([1 + r / 100 for r in x]) - 1,
        "benchmark_return": lambda x: np.prod([1 + r / 100 for r in x]) - 1,
        "n_sold": "sum",
    }).reset_index()
    yearly["excess"] = yearly["portfolio_return"] - yearly["benchmark_return"]

    print()
    print("=" * 70)
    print("有纪律的选基策略 — 回测结果")
    print("=" * 70)
    print(f"回测期: {bt['date'].iloc[0].strftime('%Y-%m-%d')} ~ {bt['date'].iloc[-1].strftime('%Y-%m-%d')}")
    print(f"换仓次数: {len(bt)}")
    print()
    print(f"{'':>20} {'累计收益':>10}")
    print(f"  策略              {port_cum*100:>9.1f}%")
    print(f"  基准（等权）      {bench_cum*100:>9.1f}%")
    print(f"  超额              {(port_cum-bench_cum)*100:>+9.1f}%")
    print()
    print(f"月度胜率: {win_rate:.0f}%")
    print(f"最大连续跑输: {max_streak} 期")
    print(f"随机基线: 均值{random_mean:.1f}% 标准差{random_std:.1f}% | 策略 vs 随机 {port_vs_random_z:+.1f}σ")
    print()

    print("逐年表现:")
    print(f"  {'年份':>4s} {'策略':>8s} {'基准':>8s} {'超额':>8s} {'调仓':>4s}")
    for _, r in yearly.iterrows():
        print(f"  {int(r['year']):>4d} {r['portfolio_return']*100:>+7.1f}% "
              f"{r['benchmark_return']*100:>+7.1f}% {r['excess']*100:>+7.1f}% {int(r['n_sold']):>4d}")


# ── 主入口 ────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="有纪律的选基策略回测")
    parser.add_argument("--sample", type=int, default=100, help="基金抽样数")
    parser.add_argument("--top", type=int, default=5, help="持有几只")
    parser.add_argument("--tp", type=float, default=30.0, help="止盈百分比")
    parser.add_argument("--sl", type=float, default=-15.0, help="止损百分比")
    parser.add_argument("--rebal", type=int, default=21, help="换仓间隔天数")
    parser.add_argument("--random-trials", type=int, default=100, help="随机基线次数")
    args = parser.parse_args()

    # 1. 候选池
    funds = build_universe(args.sample)
    fund_types = {f["code"]: f["type"] for f in funds}

    # 2. 净值
    nav_data = fetch_all_nav(funds)
    if len(nav_data) < args.top + 5:
        print("有效基金太少")
        return

    # 3. 经理信息
    manager_tenure = load_manager_tenure()

    # 4. 回测
    bt = run_backtest(
        nav_data, fund_types, manager_tenure,
        top_k=args.top, rebal_days=args.rebal,
        tp_pct=args.tp, sl_pct=args.sl,
        return_basis=DEFAULT_RETURN_BASIS,
    )

    # 5. 随机基线
    random_df = run_random_baseline(
        nav_data,
        args.top,
        args.rebal,
        n_trials=args.random_trials,
        return_basis=DEFAULT_RETURN_BASIS,
    )

    # 6. 报告
    print_report(bt, random_df)

    # 保存
    out_dir = _ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    bt.to_csv(out_dir / "disciplined_selection.csv", index=False)
    print(f"\n结果已保存到 results/")


if __name__ == "__main__":
    main()
