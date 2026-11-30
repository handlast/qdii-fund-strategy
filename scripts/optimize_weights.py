"""因子权重优化引擎 v3：IC/ICIR 评价 + 跨截面归一化 + 随机基线。

改进点（vs v2）：
- 评价指标：Spearman IC 替代 top-K 命中率（更平滑、区分度更高）
- 因子归一化：每个评估日期独立做跨截面 Z-Score（消除量纲影响）
- ICIR：mean(IC)/std(IC)，衡量因子预测稳定性
- 随机基线：对比随机权重，验证模型是否有预测力
- 因子诊断：单因子 IC/ICIR，找出哪些因子真正有效

用法：
    python scripts/optimize_weights.py                        # 默认 50只, 2000次
    python scripts/optimize_weights.py --sample 80 --iterations 5000
    python scripts/optimize_weights.py --top 10               # 旧模式
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Mapping
from datetime import datetime, timedelta
from pathlib import Path
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy import stats

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import RESULTS_DIR
from core.data_fetcher import fetch_fund_nav_from_akshare
from core.metrics import (
    RETURN_BASIS_ACC_RESEARCH,
    RETURN_BASIS_ADJUSTED_RESEARCH,
    DEFAULT_RETURN_BASIS,
    NavBasisError,
    select_nav_series,
    validate_real_nav_source_contract,
)
from core.utils import calc_risk_metrics
from scripts._backtest_common import (
    build_research_run_manifest,
    get_period_return,
    nav_contract_rejected,
    versioned_research_output_dir,
    write_research_run_manifest,
)

# ── 因子列表 ──────────────────────────────────────────────────────────────

SCREEN_FACTORS = [
    "sharpe", "calmar", "max_drawdown", "annualized_return",
    "volatility", "return_consistency", "momentum_1m", "momentum_3m",
    "risk_reward",
]

# 因子方向：1 = 越大越好，-1 = 越小越好
FACTOR_DIRECTION = {
    "sharpe": 1, "calmar": 1, "max_drawdown": -1, "annualized_return": 1,
    "volatility": -1, "return_consistency": -1,  # std 越低越好
    "momentum_1m": 1, "momentum_3m": 1, "risk_reward": 1,
}

# 经理影响程度分类
MANAGER_IMPACT = {
    "low": "被动跟踪型（经理影响 <10%）",
    "medium": "主题/行业型（经理影响 30-50%）",
    "high": "主动管理型（经理影响 60%+）",
    "bond": "债券QDII（经理影响 20-30%）",
}

PASSIVE_KEYWORDS = ["纳斯达克", "标普", "500", "100", "ETF", "指数", "LOF", "恒生", "日经"]
BOND_KEYWORDS = ["债券", "收益", "高息", "投资级", "美元债"]
ACTIVE_KEYWORDS = ["精选", "优选", "成长", "价值", "机会", "全球配置"]

YEARS = ["2021", "2022", "2023", "2024", "2025"]


def classify_fund(name: str) -> str:
    if any(kw in name for kw in BOND_KEYWORDS):
        return "bond"
    if any(kw in name for kw in PASSIVE_KEYWORDS):
        return "low"
    if any(kw in name for kw in ACTIVE_KEYWORDS):
        return "high"
    return "medium"


# ── 数据拉取 ──────────────────────────────────────────────────────────────


def fetch_diverse_qdii(sample_size: int = 50, seed: int = 42) -> tuple[list[str], dict[str, str]]:
    """随机抽样多样本QDII基金（消除幸存者偏差）。"""
    import akshare as ak
    rng = np.random.RandomState(seed)

    df = ak.fund_open_fund_rank_em(symbol="全部")
    df.columns = [
        "rank", "code", "name", "date", "nav", "acc_nav",
        "daily_chg", "chg_1w", "chg_1m", "chg_3m", "chg_6m",
        "chg_1y", "chg_2y", "chg_3y", "chg_ytd", "chg_since", "fee", "fee_rate",
    ]
    qdii = df[df["name"].astype(str).str.contains(
        "全球|QDII|海外|美国|纳斯达克|标普|亚太|欧洲|日本|印度|科技互联", na=False
    )].copy()

    seen_base: dict[str, str] = {}
    name_map: dict[str, str] = {}
    for _, row in qdii.iterrows():
        code = str(row["code"]).zfill(6)
        name = str(row["name"]).replace("A", "").replace("C", "").replace("（", "(").split("(")[0].strip()
        if name not in seen_base:
            seen_base[name] = code
            name_map[code] = str(row["name"])
        else:
            existing = seen_base[name]
            if code > existing:
                seen_base[name] = code
                name_map[code] = str(row["name"])

    all_codes = list(seen_base.values())

    fund_types: dict[str, str] = {}
    for code in all_codes:
        name = name_map.get(code, "")
        fund_types[code] = classify_fund(name)

    by_type: dict[str, list[str]] = {"low": [], "medium": [], "high": [], "bond": []}
    for code in all_codes:
        by_type[fund_types[code]].append(code)

    sampled: list[str] = []
    min_per_type = max(5, sample_size // 4)
    for t, codes in by_type.items():
        n = min(min_per_type, len(codes))
        sampled.extend(rng.choice(codes, size=n, replace=False).tolist())

    remaining = [c for c in all_codes if c not in sampled]
    if len(sampled) < sample_size and remaining:
        extra = rng.choice(remaining, size=min(sample_size - len(sampled), len(remaining)), replace=False)
        sampled.extend(extra.tolist())

    return sampled[:sample_size], fund_types


def fetch_top_qdii(top_n: int = 10) -> list[str]:
    """拉取近1年收益最高的 QDII 基金代码（旧模式）。"""
    import akshare as ak
    df = ak.fund_open_fund_rank_em(symbol="全部")
    df.columns = [
        "rank", "code", "name", "date", "nav", "acc_nav",
        "daily_chg", "chg_1w", "chg_1m", "chg_3m", "chg_6m",
        "chg_1y", "chg_2y", "chg_3y", "chg_ytd", "chg_since", "fee", "fee_rate",
    ]
    qdii = df[df["name"].astype(str).str.contains(
        "全球|QDII|海外|美国|纳斯达克|标普|亚太|欧洲|日本|印度|科技互联", na=False
    )].copy()
    qdii["chg_1y"] = pd.to_numeric(qdii["chg_1y"], errors="coerce")
    qdii = qdii.dropna(subset=["chg_1y"]).sort_values("chg_1y", ascending=False)

    seen_base: dict[str, str] = {}
    for _, row in qdii.iterrows():
        code = str(row["code"]).zfill(6)
        name = str(row["name"]).replace("A", "").replace("C", "").replace("（", "(").split("(")[0].strip()
        if name not in seen_base:
            seen_base[name] = code
        else:
            existing = seen_base[name]
            if code > existing:
                seen_base[name] = code

    return list(seen_base.values())[:top_n]


def fetch_nav_history(
    code: str,
    years: int = 3,
    *,
    source_metadata: Mapping[str, object] | None = None,
    return_basis: str = DEFAULT_RETURN_BASIS,
    rejection: dict[str, object] | None = None,
) -> pd.DataFrame | None:
    try:
        if not source_metadata:
            raise NavBasisError(
                f"{code}: nav_contract_rejected: remote NAV source metadata is required"
            )
        df = fetch_fund_nav_from_akshare(code, source_metadata=source_metadata)
        df.attrs["source_metadata"] = dict(source_metadata)
        df.attrs["code"] = str(code)
        selection = select_nav_series(
            df,
            usage="return_metric",
            context=f"optimize_weights.fetch_nav_history:{code}",
            return_basis=return_basis,
        )
        series = selection.series
        series.attrs["source_metadata"] = dict(source_metadata)
        series.attrs["return_basis"] = selection.return_basis
        validate_real_nav_source_contract(
            {str(code): series},
            context=f"optimize_weights.fetch_nav_history:{code}",
        )
        df = df.copy()
        df["date"] = pd.DatetimeIndex(series.index)
        df["nav"] = series.to_numpy(dtype=float)
        df.attrs.update(series.attrs)
        cutoff = datetime.now() - timedelta(days=years * 365)
        df = df[df["date"] >= cutoff].reset_index(drop=True)
        if len(df) < 120:
            return None
        return df
    except Exception as exc:
        if rejection is not None:
            rejection.update(
                nav_contract_rejected(
                    code,
                    str(exc)
                    if "nav_contract_rejected" in str(exc)
                    else f"nav_contract_rejected: {exc}",
                    return_basis=return_basis,
                )
            )
        return None


# ── 因子计算 ──────────────────────────────────────────────────────────────


def normalize_cross_section(
    fund_factors: dict[str, dict[str, float]],
    factors: list[str],
) -> dict[str, dict[str, float]]:
    """跨截面 Z-Score 归一化。"""
    if len(fund_factors) < 3:
        return fund_factors

    factor_values: dict[str, list[float]] = {f: [] for f in factors}
    for code, fdict in fund_factors.items():
        for f in factors:
            if f in fdict:
                factor_values[f].append(fdict[f])

    factor_stats: dict[str, tuple[float, float]] = {}
    for f in factors:
        vals = np.array(factor_values[f], dtype=float)
        if len(vals) > 1 and np.std(vals) > 1e-10:
            factor_stats[f] = (float(np.mean(vals)), float(np.std(vals)))
        else:
            factor_stats[f] = (0.0, 1.0)

    normalized: dict[str, dict[str, float]] = {}
    for code, fdict in fund_factors.items():
        normed: dict[str, float] = {}
        for f in factors:
            if f in fdict:
                mean, std = factor_stats[f]
                direction = FACTOR_DIRECTION.get(f, 1)
                normed[f] = direction * (fdict[f] - mean) / std
            else:
                normed[f] = 0.0
        normalized[code] = normed

    return normalized


# ── 预计算缓存 ───────────────────────────────────────────────────────────


@dataclass
class PrecomputedWindow:
    """一个评估窗口的预计算数据。"""
    date: pd.Timestamp
    codes: list[str]                            # 基金代码顺序
    factor_matrix: np.ndarray                   # shape (n_funds, n_factors)
    forward_returns: np.ndarray                 # shape (n_funds,)


def compute_nav_factors(
    nav_df: pd.DataFrame,
    as_of_date: pd.Timestamp,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict[str, float]:
    """从 NAV 历史计算尽可能多的因子（只用 as_of_date 及之前的数据）。"""
    selected = select_nav_series(
        nav_df,
        usage="return_metric",
        context="optimize_weights.compute_nav_factors",
        return_basis=return_basis,
    ).series
    sub = pd.DataFrame({"date": selected.index, "nav": selected.to_numpy()})
    sub = sub[sub["date"] <= as_of_date].copy()
    if len(sub) < 60:
        return {}

    # 基础风险指标
    metrics = calc_risk_metrics(sub, risk_free_rate=0.02)
    if not metrics:
        return {}

    nav = sub["nav"].values
    n = len(nav)

    # return_consistency: 近1年日收益的标准差（越低越一致）
    if n >= 252:
        recent = nav[-252:]
    else:
        recent = nav
    daily_rets = np.diff(recent) / recent[:-1]
    metrics["return_consistency"] = float(np.std(daily_rets) * 100)  # 越小越好

    # volatility: 用 calcrisk 的 annualized_vol
    # 已在 metrics["annualized_vol"] 中，但因子名是 "volatility"
    metrics["volatility"] = metrics.get("annualized_vol", 0.0)

    # momentum_1m: 近20个交易日收益
    if n >= 20:
        metrics["momentum_1m"] = float((nav[-1] / nav[-20] - 1) * 100)
    else:
        metrics["momentum_1m"] = 0.0

    # momentum_3m: 近60个交易日收益
    if n >= 60:
        metrics["momentum_3m"] = float((nav[-1] / nav[-60] - 1) * 100)
    else:
        metrics["momentum_3m"] = 0.0

    # risk_reward: 收益/最大回撤比（类似 calmar 但用近期）
    ann_ret = metrics.get("annualized_return", 0)
    max_dd = abs(metrics.get("max_drawdown", -0.01))
    metrics["risk_reward"] = ann_ret / max_dd if max_dd > 1e-8 else 0.0

    return metrics


def precompute_windows(
    funds_data: dict[str, pd.DataFrame],
    window_days: int = 252,
    step_days: int = 63,
    period: str | None = None,
    factors: list[str] | None = None,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> list[PrecomputedWindow]:
    """预计算所有评估窗口的因子矩阵和未来收益。"""
    if factors is None:
        factors = SCREEN_FACTORS

    all_dates: set[pd.Timestamp] = set()
    for nav_df in funds_data.values():
        all_dates.update(nav_df["date"].tolist())
    common_dates = sorted(all_dates)

    if len(common_dates) < window_days + step_days:
        return []

    eval_dates = common_dates[window_days::step_days]
    if period and period.isdigit():
        yr = int(period)
        eval_dates = [d for d in eval_dates if d.year == yr]

    windows: list[PrecomputedWindow] = []
    for eval_date in eval_dates:
        future_date = eval_date + timedelta(days=step_days)

        raw_factors: dict[str, dict[str, float]] = {}
        forward_returns: dict[str, float] = {}
        for code, nav_df in funds_data.items():
            metrics = compute_nav_factors(
                nav_df,
                eval_date,
                return_basis=return_basis,
            )
            if not metrics:
                continue
            raw_factors[code] = metrics
            ret = get_period_return(
                nav_df,
                eval_date + timedelta(days=1),
                future_date,
                return_basis=return_basis,
            )
            if ret is not None:
                forward_returns[code] = ret * 100

        if len(raw_factors) < 6:
            continue

        codes = [c for c in raw_factors if c in forward_returns]
        if len(codes) < 6:
            continue

        n = len(codes)
        k = len(factors)
        factor_matrix = np.zeros((n, k), dtype=np.float64)
        fwd_ret = np.zeros(n, dtype=np.float64)

        for i, code in enumerate(codes):
            for j, f in enumerate(factors):
                factor_matrix[i, j] = raw_factors[code].get(f, 0.0)
            fwd_ret[i] = forward_returns[code]

        # 跨截面 Z-Score 归一化
        for j in range(k):
            col = factor_matrix[:, j]
            std = np.std(col)
            if std > 1e-10:
                direction = FACTOR_DIRECTION.get(factors[j], 1)
                factor_matrix[:, j] = direction * (col - np.mean(col)) / std

        windows.append(PrecomputedWindow(
            date=eval_date, codes=codes,
            factor_matrix=factor_matrix, forward_returns=fwd_ret,
        ))

    return windows


# ── 宏观 Regime 分类 ──────────────────────────────────────────────────────


def fetch_fred_for_regime(years: int = 6) -> dict[str, pd.DataFrame]:
    """拉取 FRED 宏观数据用于 regime 分类。"""
    fred: dict[str, pd.DataFrame] = {}
    try:
        from pandas_datareader.data import DataReader
        end = datetime.now()
        start = end - timedelta(days=years * 365)
        for series_id in ["VIXCLS", "DGS10"]:
            try:
                df = DataReader(series_id, "fred", start, end)
                if df is not None and not df.empty:
                    df = df.reset_index()
                    df.columns = ["date", "value"]
                    df["date"] = pd.to_datetime(df["date"])
                    df["value"] = pd.to_numeric(df["value"], errors="coerce")
                    fred[series_id] = df.dropna().sort_values("date").reset_index(drop=True)
            except Exception:
                pass
    except ImportError:
        pass
    return fred


def classify_regime_at_date(fred: dict[str, pd.DataFrame], date: pd.Timestamp) -> str:
    """在给定日期判断宏观 regime。

    tightening: VIX>25 或 DGS10>4.0%（高波动/高利率）
    easing: VIX<18 且 DGS10<3.5%（低波动低利率）
    normal: 其他
    """
    vix, dgs10 = 20.0, 3.0

    if "VIXCLS" in fred:
        vix_data = fred["VIXCLS"]
        before = vix_data[vix_data["date"] <= date]
        if not before.empty:
            vix = float(before.iloc[-1]["value"])

    if "DGS10" in fred:
        dgs_data = fred["DGS10"]
        before = dgs_data[dgs_data["date"] <= date]
        if not before.empty:
            dgs10 = float(before.iloc[-1]["value"])

    if vix > 25 or dgs10 > 4.0:
        return "tightening"
    if vix < 18 and dgs10 < 3.5:
        return "easing"
    return "normal"


def tag_windows_by_regime(
    windows: list[PrecomputedWindow],
    fred: dict[str, pd.DataFrame],
) -> dict[str, list[PrecomputedWindow]]:
    """给每个评估窗口打上 regime 标签，按 regime 分组。"""
    by_regime: dict[str, list[PrecomputedWindow]] = {
        "tightening": [], "easing": [], "normal": [],
    }
    for w in windows:
        regime = classify_regime_at_date(fred, w.date)
        by_regime[regime].append(w)
    return by_regime


def tag_windows_by_type(
    windows: list[PrecomputedWindow],
    fund_types: dict[str, str],
) -> dict[str, list[PrecomputedWindow]]:
    """按基金类型拆分窗口：每个窗口只包含该类型的基金。"""
    by_type: dict[str, list[PrecomputedWindow]] = {}
    for w in windows:
        # 按类型分组基金
        type_codes: dict[str, list[int]] = {}
        for i, code in enumerate(w.codes):
            t = fund_types.get(code, "medium")
            type_codes.setdefault(t, []).append(i)

        for t, indices in type_codes.items():
            if len(indices) < 4:
                continue
            idx = np.array(indices)
            new_w = PrecomputedWindow(
                date=w.date,
                codes=[w.codes[i] for i in indices],
                factor_matrix=w.factor_matrix[idx],
                forward_returns=w.forward_returns[idx],
            )
            by_type.setdefault(t, []).append(new_w)

    return by_type


def compute_ic(scores: np.ndarray, returns: np.ndarray) -> float:
    """向量化 Spearman IC。"""
    if len(scores) < 5:
        return 0.0
    if np.std(scores) < 1e-10 or np.std(returns) < 1e-10:
        return 0.0
    ic, _ = stats.spearmanr(scores, returns)
    return float(ic) if not np.isnan(ic) else 0.0


def _compute_ic_columns(scores: np.ndarray, returns: np.ndarray) -> np.ndarray:
    """Compute one IC per score column without a Python loop over candidates."""
    scores = np.asarray(scores, dtype=float)
    returns = np.asarray(returns, dtype=float)
    if scores.ndim != 2:
        raise ValueError("scores must be a 2-D array")

    result = np.zeros(scores.shape[1], dtype=float)
    if len(returns) < 5 or np.std(returns) < 1e-10:
        return result

    valid = np.all(np.isfinite(scores), axis=0)
    valid &= np.std(scores, axis=0) >= 1e-10
    if not np.any(valid):
        return result

    ranked_scores = stats.rankdata(scores[:, valid], axis=0)
    ranked_returns = stats.rankdata(returns)
    centered_returns = ranked_returns - ranked_returns.mean()
    returns_norm = np.linalg.norm(centered_returns)
    if returns_norm <= 0:
        return result

    centered_scores = ranked_scores - ranked_scores.mean(axis=0)
    denominator = np.linalg.norm(centered_scores, axis=0) * returns_norm
    numerators = centered_scores.T @ centered_returns
    correlations = np.zeros(numerators.shape, dtype=float)
    np.divide(numerators, denominator, out=correlations, where=denominator > 0)
    correlations[~np.isfinite(correlations)] = 0.0
    result[valid] = correlations
    return result


def _evaluate_weight_vectors_fast(
    windows: list[PrecomputedWindow],
    weight_vectors: np.ndarray,
    factor_names: list[str],
) -> tuple[np.ndarray, list[list[float]], int]:
    """Evaluate many weight vectors while traversing each window once."""
    weight_vectors = np.asarray(weight_vectors, dtype=np.float64)
    if weight_vectors.ndim != 2 or weight_vectors.shape[1] != len(factor_names):
        raise ValueError("weight_vectors must have shape (n_candidates, n_factors)")

    n_candidates = weight_vectors.shape[0]
    ic_matrix = np.zeros((n_candidates, len(windows)), dtype=np.float64)
    for window_idx, window in enumerate(windows):
        scores = window.factor_matrix @ weight_vectors.T
        ic_matrix[:, window_idx] = _compute_ic_columns(
            scores,
            window.forward_returns,
        )

    mean_ic = ic_matrix.mean(axis=1) if windows else np.zeros(n_candidates)
    ic_values = [ic_matrix[i].tolist() for i in range(n_candidates)]
    return mean_ic, ic_values, len(windows)


def evaluate_weights_fast(
    windows: list[PrecomputedWindow],
    weights: dict[str, float],
    factor_names: list[str],
) -> tuple[float, list[float], int]:
    """快速评估：预计算数据 + 矩阵乘法。"""
    weight_vec = np.array([weights.get(f, 0) for f in factor_names], dtype=np.float64)
    mean_ic, ic_values, n_windows = _evaluate_weight_vectors_fast(
        windows,
        weight_vec[None, :],
        factor_names,
    )
    return float(mean_ic[0]), ic_values[0], n_windows


def compute_random_baseline_fast(
    windows: list[PrecomputedWindow],
    n_trials: int = 200,
    batch_size: int = 256,
) -> dict[str, float]:
    """随机基线（快速版）。"""
    if n_trials <= 0:
        raise ValueError("n_trials must be positive")
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")

    mean_ic_batches: list[np.ndarray] = []
    for start in range(0, n_trials, batch_size):
        batch_weights = [
            generate_random_weights(SCREEN_FACTORS)
            for _ in range(min(batch_size, n_trials - start))
        ]
        weight_vectors = np.array([
            [weights.get(f, 0) for f in SCREEN_FACTORS]
            for weights in batch_weights
        ], dtype=np.float64)
        batch_means, _, _ = _evaluate_weight_vectors_fast(
            windows,
            weight_vectors,
            SCREEN_FACTORS,
        )
        mean_ic_batches.append(batch_means)

    ics = np.concatenate(mean_ic_batches)
    arr = np.array(ics)
    return {
        "mean": float(arr.mean()),
        "std": float(arr.std()),
        "p5": float(np.percentile(arr, 5)),
        "p25": float(np.percentile(arr, 25)),
        "p50": float(np.percentile(arr, 50)),
        "p75": float(np.percentile(arr, 75)),
        "p95": float(np.percentile(arr, 95)),
    }


def diagnose_factors_fast(
    windows: list[PrecomputedWindow],
    factor_names: list[str],
) -> dict[str, dict[str, float]]:
    """诊断每个单因子的 IC（向量化版）。"""
    factor_ic_history: dict[str, list[float]] = {f: [] for f in factor_names}

    for window in windows:
        ics = _compute_ic_columns(window.factor_matrix, window.forward_returns)
        for j, f in enumerate(factor_names):
            factor_ic_history[f].append(float(ics[j]))

    result: dict[str, dict[str, float]] = {}
    for f, ics in factor_ic_history.items():
        if ics:
            arr = np.array(ics)
            result[f] = {
                "mean_ic": float(arr.mean()),
                "icir": float(arr.mean() / arr.std()) if arr.std() > 1e-10 else 0.0,
                "positive_pct": float((arr > 0).mean()),
                "n_windows": len(ics),
            }
    return result


# ── 优化核心 ──────────────────────────────────────────────────────────────


@dataclass
class WeightSet:
    weights: dict[str, float]
    mean_ic: float = 0.0
    ic_values: list[float] = field(default_factory=list)
    n_windows: int = 0

    @property
    def icir(self) -> float:
        """IC 信息比率 = mean(IC) / std(IC)，越高越稳定。"""
        if not self.ic_values or len(self.ic_values) < 3:
            return 0.0
        std = np.std(self.ic_values)
        return float(self.mean_ic / std) if std > 1e-10 else 0.0


def generate_random_weights(factors: list[str]) -> dict[str, float]:
    """生成随机权重（Dirichlet 分布，总和 = 1）。"""
    raw = np.random.dirichlet(np.ones(len(factors)) * 0.5)
    return {f: round(float(w), 4) for f, w in zip(factors, raw)}


def evaluate_by_type_fast(
    funds_data: dict[str, pd.DataFrame],
    fund_types: dict[str, str],
    weights: dict[str, float],
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict[str, dict[str, float]]:
    """按基金类型分别评估 IC（快速版：按类型预计算）。"""
    by_type: dict[str, dict[str, pd.DataFrame]] = {}
    for code, nav_df in funds_data.items():
        t = fund_types.get(code, "medium")
        by_type.setdefault(t, {})[code] = nav_df

    results: dict[str, dict[str, float]] = {}
    for ftype, data in by_type.items():
        if len(data) < 6:
            continue
        windows = precompute_windows(
            data,
            factors=SCREEN_FACTORS,
            return_basis=return_basis,
        )
        if not windows:
            continue
        mean_ic, ic_list, n_win = evaluate_weights_fast(windows, weights, SCREEN_FACTORS)
        icir = float(np.mean(ic_list) / np.std(ic_list)) if ic_list and np.std(ic_list) > 1e-10 else 0.0
        results[ftype] = {"mean_ic": mean_ic, "icir": icir, "n_windows": n_win}
    return results


def run_optimization_fast(
    windows: list[PrecomputedWindow],
    iterations: int = 2000,
    batch_size: int = 256,
) -> list[WeightSet]:
    """随机搜索最优权重组合（预计算数据 + 批量矩阵乘法）。"""
    if iterations < 0:
        raise ValueError("iterations must be non-negative")
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")

    results: list[WeightSet] = []
    best_ic = -1.0

    for start in range(0, iterations, batch_size):
        batch_weights = [
            generate_random_weights(SCREEN_FACTORS)
            for _ in range(min(batch_size, iterations - start))
        ]
        weight_vectors = np.array([
            [weights.get(f, 0) for f in SCREEN_FACTORS]
            for weights in batch_weights
        ], dtype=np.float64)
        mean_ics, ic_lists, n_win = _evaluate_weight_vectors_fast(
            windows,
            weight_vectors,
            SCREEN_FACTORS,
        )

        for offset, weights in enumerate(batch_weights):
            index = start + offset + 1
            ws = WeightSet(
                weights=weights,
                mean_ic=float(mean_ics[offset]),
                ic_values=ic_lists[offset],
                n_windows=n_win,
            )
            results.append(ws)

            if ws.mean_ic > best_ic:
                best_ic = ws.mean_ic
                if index % 100 == 0:
                    print(f"  [{index}/{iterations}] 最优 IC={best_ic:.4f} ICIR={ws.icir:.2f}")

    results.sort(key=lambda x: x.mean_ic, reverse=True)
    return results


def check_weight_stability_fast(
    per_year_windows: dict[str, list[PrecomputedWindow]],
    top_weights: list[dict[str, float]],
) -> dict[str, object]:
    """检查权重在不同年份的 IC 稳定性（快速版）。"""
    stability: dict[str, object] = {}
    for i, weights in enumerate(top_weights[:5]):
        yearly: dict[str, float] = {}
        details: dict[str, str] = {}
        for yr, windows in per_year_windows.items():
            mean_ic, ic_list, n_win = evaluate_weights_fast(windows, weights, SCREEN_FACTORS)
            yearly[yr] = mean_ic
            details[yr] = f"IC={mean_ic:.4f} ({n_win}窗)"
        valid_ics = [v for v in yearly.values() if v != 0]
        delta = max(valid_ics) - min(valid_ics) if valid_ics else 0
        mean = np.mean(valid_ics) if valid_ics else 0
        stability[f"#{i+1}"] = {
            **details,
            "mean_ic": round(float(mean), 4),
            "delta": round(float(delta), 4),
            "stable": delta < 0.05,
        }
    return stability


def find_best_per_year_fast(
    per_year_windows: dict[str, list[PrecomputedWindow]],
    iterations: int = 2000,
) -> dict[str, list[WeightSet]]:
    """每年独立跑优化（快速版）。"""
    per_year: dict[str, list[WeightSet]] = {}
    for yr, windows in per_year_windows.items():
        print(f"   [{yr}] 搜索中 ({len(windows)} 窗口)...")
        results = run_optimization_fast(windows, iterations)
        valid = [r for r in results if r.n_windows > 0]
        per_year[yr] = valid[:10]
        best_ic = valid[0].mean_ic if valid else 0
        best_icir = valid[0].icir if valid else 0
        print(f"   [{yr}] 最优: IC={best_ic:.4f} ICIR={best_icir:.2f}")
    return per_year


def synthesize_across_years(
    per_year: dict[str, list[WeightSet]],
    top_factors_n: int = 8,
) -> dict[str, object]:
    """跨年综合：找出在多年都排名靠前的因子。"""
    factor_yearly_rank: dict[str, list[float]] = {f: [] for f in SCREEN_FACTORS}

    for yr, results in per_year.items():
        if not results:
            continue
        avg_weights: dict[str, float] = {}
        for f in SCREEN_FACTORS:
            vals = [ws.weights.get(f, 0) for ws in results]
            avg_weights[f] = np.mean(vals)
        ranked = sorted(avg_weights.items(), key=lambda x: -x[1])
        for rank, (f, _) in enumerate(ranked):
            factor_yearly_rank[f].append(rank + 1)

    factor_avg_rank: dict[str, float] = {}
    for f, ranks in factor_yearly_rank.items():
        if ranks:
            factor_avg_rank[f] = np.mean(ranks)

    core_factors = sorted(factor_avg_rank.items(), key=lambda x: x[1])[:top_factors_n]

    synthesis: dict[str, float] = {}
    for f, avg_rank in core_factors:
        synthesis[f] = round(1.0 / avg_rank, 4)
    total = sum(synthesis.values())
    if total > 0:
        synthesis = {k: round(v / total, 4) for k, v in synthesis.items()}

    return {
        "core_factors": [(f, round(r, 1)) for f, r in core_factors],
        "synthesis_weights": synthesis,
    }


# ── 输出 ──────────────────────────────────────────────────────────────────


def format_weights(w: dict[str, float]) -> str:
    lines = []
    for k, v in sorted(w.items(), key=lambda x: -x[1]):
        if v > 0.005:
            lines.append(f"  {k:25s} {v:.1%}")
    return "\n".join(lines)


def save_results(
    results: list[WeightSet],
    stability: dict[str, object] | None = None,
    type_results: dict[str, dict[str, float]] | None = None,
    synthesis: dict[str, object] | None = None,
    factor_diagnosis: dict[str, dict[str, float]] | None = None,
    baseline: dict[str, float] | None = None,
    mode: str = "diverse",
    top_n: int = 10,
    *,
    output_dir: Path | None = None,
    run_id: str | None = None,
    return_basis: str = DEFAULT_RETURN_BASIS,
    input_paths: list[Path] | tuple[Path, ...] = (),
    sidecar_paths: list[Path] | tuple[Path, ...] = (),
    exclusions: Mapping[str, object] | None = None,
    fee_bps: float | None = None,
) -> Path:
    if output_dir is None:
        generated_id, output_dir = versioned_research_output_dir(
            "weight_optimization",
            root=RESULTS_DIR,
            run_id=run_id,
        )
        run_id = generated_id
    elif run_id is None:
        run_id = output_dir.name

    out: dict[str, object] = {
        "mode": mode,
        "engine": "v3_ic",
        "run_id": run_id,
        "return_basis": return_basis,
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
        "status": "BACKTEST_CREDIBILITY_BLOCKED",
    }
    top_list = []
    for i, ws in enumerate(results[:top_n]):
        top_list.append({
            "rank": i + 1,
            "mean_ic": round(ws.mean_ic, 4),
            "icir": round(ws.icir, 2),
            "n_windows": ws.n_windows,
            "weights": {k: round(v, 4) for k, v in ws.weights.items() if v > 0.005},
        })
    out["top_weights"] = top_list

    if stability:
        out["stability"] = stability
    if synthesis:
        out["synthesis"] = {
            "core_factors": synthesis["core_factors"],
            "weights": synthesis["synthesis_weights"],
        }
    if type_results:
        out["by_type"] = type_results
    if factor_diagnosis:
        out["factor_diagnosis"] = {
            f: {k: round(v, 4) for k, v in d.items()}
            for f, d in sorted(factor_diagnosis.items(), key=lambda x: x[1].get("mean_ic", 0), reverse=True)
        }
    if baseline:
        out["random_baseline"] = baseline

    path = output_dir / "weight_optimization.json"
    output_dir.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest = build_research_run_manifest(
        run_id=str(run_id),
        return_basis=return_basis,
        input_paths=tuple(input_paths),
        sidecar_paths=tuple(sidecar_paths),
        fee_bps=fee_bps,
        exclusions=exclusions,
    )
    write_research_run_manifest(output_dir, manifest)
    return path


# ── CLI ───────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="因子权重优化引擎 v3 (IC/ICIR)")
    parser.add_argument("--sample", type=int, default=50, help="随机抽样 QDII 基金数")
    parser.add_argument("--top", type=int, default=0, help="选取 top N 只（旧模式）")
    parser.add_argument("--iterations", type=int, default=2000, help="随机搜索次数")
    parser.add_argument("--years", type=int, default=6, help="NAV 历史年数")
    parser.add_argument("--baseline-trials", type=int, default=200, help="随机基线测试次数")
    parser.add_argument(
        "--return-basis",
        choices=(DEFAULT_RETURN_BASIS, RETURN_BASIS_ACC_RESEARCH, RETURN_BASIS_ADJUSTED_RESEARCH),
        default=DEFAULT_RETURN_BASIS,
        help="显式 NAV 收益口径；adjusted_nav 仅限已证明语义的研究候选",
    )
    args = parser.parse_args()

    legacy_mode = args.top > 0
    mode_label = f"legacy_top{args.top}" if legacy_mode else f"diverse_{args.sample}"
    run_id, output_dir = versioned_research_output_dir(
        "weight_optimization",
        root=RESULTS_DIR,
    )

    print(f"{'=' * 60}")
    print(f"因子权重优化引擎 v3 | IC/ICIR + Regime + 分类型")
    if legacy_mode:
        print(f"旧模式（有幸存者偏差） | top {args.top}")
    else:
        print(f"{args.sample} 只随机 QDII × {args.iterations} 次搜索")
    print(f"{'=' * 60}")

    # 1. 选取基金
    fund_types: dict[str, str] = {}
    if legacy_mode:
        print(f"\n[1/9] 拉取 top {args.top} QDII 基金...")
        codes = fetch_top_qdii(args.top)
    else:
        print(f"\n[1/9] 随机抽样 {args.sample} 只 QDII 基金...")
        codes, fund_types = fetch_diverse_qdii(args.sample)
        type_counts: dict[str, int] = {}
        for code in codes:
            t = fund_types.get(code, "medium")
            type_counts[t] = type_counts.get(t, 0) + 1
        for t, cnt in sorted(type_counts.items()):
            print(f"   {MANAGER_IMPACT.get(t, t)}: {cnt} 只")

    # 2. 拉取 NAV 历史
    print(f"\n[2/9] 拉取 {args.years} 年 NAV 历史...")
    funds_data: dict[str, pd.DataFrame] = {}
    nav_rejections: dict[str, dict[str, object]] = {}
    for code in codes:
        rejection: dict[str, object] = {}
        nav = fetch_nav_history(
            code,
            args.years,
            return_basis=args.return_basis,
            rejection=rejection,
        )
        if nav is not None:
            funds_data[code] = nav
        elif rejection:
            nav_rejections[str(code)] = rejection
    print(f"   有效基金: {len(funds_data)} 只")

    if len(funds_data) < 6:
        print("有效基金不足6只，无法优化")
        path = save_results(
            [],
            mode=mode_label,
            output_dir=output_dir,
            run_id=run_id,
            return_basis=args.return_basis,
            exclusions={
                "nav_contract_rejected": nav_rejections,
                "accepted_codes": sorted(funds_data),
                "calculation_rejected": "fewer_than_six_accepted_nav_series",
            },
        )
        print(f"研究运行已拒绝，manifest/诊断已保存: {path.parent}")
        return

    # 3. 预计算所有窗口
    print(f"\n[3/9] 预计算因子矩阵...")
    start = time.time()
    all_windows = precompute_windows(
        funds_data,
        return_basis=args.return_basis,
    )
    elapsed = time.time() - start
    print(f"   全量: {len(all_windows)} 个窗口, 耗时 {elapsed:.1f}s")

    per_year_windows: dict[str, list[PrecomputedWindow]] = {}
    for yr in YEARS:
        wy = [w for w in all_windows if w.date.year == int(yr)]
        if wy:
            per_year_windows[yr] = wy
            print(f"   {yr}: {len(wy)} 窗口")

    # 4. 因子诊断 + 随机基线
    print(f"\n[4/9] 单因子 IC 诊断 + 随机基线...")
    factor_diag = diagnose_factors_fast(all_windows, SCREEN_FACTORS)
    print(f"   {'因子':<25} {'IC':>8} {'ICIR':>8} {'正IC%':>8}")
    print(f"   {'─'*55}")
    for f, d in sorted(factor_diag.items(), key=lambda x: x[1].get("mean_ic", 0), reverse=True):
        ic = d.get("mean_ic", 0)
        icir = d.get("icir", 0)
        pos = d.get("positive_pct", 0)
        marker = " *" if ic > 0.02 and pos > 0.55 else ""
        print(f"   {f:<25} {ic:>+8.4f} {icir:>8.2f} {pos:>7.0%}{marker}")

    baseline = compute_random_baseline_fast(all_windows, args.baseline_trials)
    print(f"\n   随机基线 ({args.baseline_trials}次): 均值={baseline['mean']:.4f} 中位={baseline['p50']:.4f}")

    # 5. 全量搜索
    print(f"\n[5/9] 全量搜索 {args.iterations} 次...")
    start = time.time()
    results = run_optimization_fast(all_windows, args.iterations)
    elapsed = time.time() - start
    best = results[0] if results else None
    print(f"   耗时: {elapsed:.1f}s")
    if best:
        print(f"   最优: IC={best.mean_ic:.4f} ICIR={best.icir:.2f}")
        sig_above = best.mean_ic - baseline["mean"]
        sig_sigma = sig_above / baseline["std"] if baseline["std"] > 0 else 0
        print(f"   vs 随机基线: +{sig_above:.4f} ({sig_sigma:.1f}σ)")

    # 6. 分年分析
    print(f"\n[6/9] 分年稳定性 + 每年独立优化...")
    top_weights = [ws.weights for ws in results[:5]]
    stability = check_weight_stability_fast(per_year_windows, top_weights)
    for label, info in stability.items():
        s = info
        stable_mark = "OK" if s["stable"] else "UNSTABLE"
        yr_str = " | ".join(f"{yr}={s[yr]}" for yr in YEARS if yr in s)
        print(f"   {label}: {yr_str}  [{stable_mark}]")

    per_year = find_best_per_year_fast(per_year_windows, args.iterations)

    # 7. 宏观 Regime 分析
    print(f"\n[7/9] 宏观 Regime 分析...")
    fred = fetch_fred_for_regime(args.years)
    regime_results: dict[str, list[WeightSet]] = {}
    if fred:
        by_regime = tag_windows_by_regime(all_windows, fred)
        for regime, windows in sorted(by_regime.items()):
            REGIME_NAMES = {"tightening": "紧缩防御", "easing": "宽松进攻", "normal": "常态震荡"}
            print(f"   {REGIME_NAMES.get(regime, regime)}: {len(windows)} 窗口")
            if len(windows) >= 3:
                results_r = run_optimization_fast(windows, args.iterations)
                valid = [r for r in results_r if r.n_windows > 0]
                if valid:
                    regime_results[regime] = valid[:5]
                    best_r = valid[0]
                    print(f"     最优: IC={best_r.mean_ic:.4f} ICIR={best_r.icir:.2f}")
                    top3_w = sorted(best_r.weights.items(), key=lambda x: -x[1])[:3]
                    print(f"     Top3: {' / '.join(f'{k}={v:.0%}' for k,v in top3_w)}")
    else:
        print("   FRED 数据不可用，跳过 Regime 分析")

    # 8. 分类型优化
    print(f"\n[8/9] 分类型优化...")
    by_type_windows = tag_windows_by_type(all_windows, fund_types)
    type_best: dict[str, WeightSet] = {}
    for ftype, windows in sorted(by_type_windows.items()):
        label = MANAGER_IMPACT.get(ftype, ftype)
        if len(windows) < 3:
            print(f"   {label}: 窗口不足 ({len(windows)})")
            continue
        results_t = run_optimization_fast(windows, min(args.iterations, 1000))
        valid = [r for r in results_t if r.n_windows > 0]
        if valid:
            type_best[ftype] = valid[0]
            bt = valid[0]
            print(f"   {label}: IC={bt.mean_ic:.4f} ICIR={bt.icir:.2f} ({len(windows)}窗口)")
            top3_w = sorted(bt.weights.items(), key=lambda x: -x[1])[:3]
            print(f"     Top3: {' / '.join(f'{k}={v:.0%}' for k,v in top3_w)}")

    # 9. 跨年综合
    print(f"\n[9/9] 跨年综合分析...")
    synthesis = synthesize_across_years(per_year)
    print(f"   核心因子（跨年排名最稳定）:")
    for f, avg_rank in synthesis["core_factors"]:
        ic_info = factor_diag.get(f, {})
        ic = ic_info.get("mean_ic", 0)
        print(f"     {f:25s} 平均排名 #{avg_rank:.1f}  单因子IC={ic:+.4f}")

    # ── 输出汇总 ──────────────────────────────────────────────────────────

    print(f"\n{'=' * 60}")
    print(f"Top 10 权重组合（按 mean IC 排序）")
    print(f"{'=' * 60}")
    for i, ws in enumerate(results[:10]):
        above = ws.mean_ic - baseline["mean"]
        print(f"\n#{i+1} IC={ws.mean_ic:.4f} ICIR={ws.icir:.2f} vs基线={above:+.4f}")
        print(format_weights(ws.weights))

    # 按类型最优权重
    type_out: dict[str, dict[str, float]] = {}
    if type_best:
        print(f"\n{'=' * 60}")
        print(f"各类型最优权重")
        print(f"{'=' * 60}")
        for ftype, ws in sorted(type_best.items()):
            label = MANAGER_IMPACT.get(ftype, ftype)
            print(f"\n  {label} (IC={ws.mean_ic:.4f}):")
            print(format_weights(ws.weights))
            type_out[ftype] = {"mean_ic": round(ws.mean_ic, 4), "icir": round(ws.icir, 2),
                               "n_windows": ws.n_windows,
                               "weights": {k: round(v, 4) for k, v in ws.weights.items() if v > 0.005}}

    # Regime 最优权重
    regime_out: dict[str, dict[str, float]] = {}
    if regime_results:
        print(f"\n{'=' * 60}")
        print(f"各 Regime 最优权重")
        print(f"{'=' * 60}")
        REGIME_NAMES = {"tightening": "紧缩防御", "easing": "宽松进攻", "normal": "常态震荡"}
        for regime, ws_list in sorted(regime_results.items()):
            ws = ws_list[0]
            label = REGIME_NAMES.get(regime, regime)
            print(f"\n  {label} (IC={ws.mean_ic:.4f}):")
            print(format_weights(ws.weights))
            regime_out[regime] = {"mean_ic": round(ws.mean_ic, 4), "icir": round(ws.icir, 2),
                                  "n_windows": ws.n_windows,
                                  "weights": {k: round(v, 4) for k, v in ws.weights.items() if v > 0.005}}

    # 保存
    path = save_results(
        results,
        stability,
        type_out,
        synthesis,
        factor_diag,
        baseline,
        mode_label,
        output_dir=output_dir,
        run_id=run_id,
        return_basis=args.return_basis,
        exclusions={
            "nav_contract_rejected": nav_rejections,
            "accepted_codes": sorted(funds_data),
        },
    )
    # 补充 regime 和 type_best 到 JSON
    import json as _json
    with open(path, encoding="utf-8") as f:
        out = _json.load(f)
    out["by_regime"] = regime_out
    out["type_best"] = type_out
    with open(path, "w", encoding="utf-8") as f:
        _json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"\n结果已保存: {path}")

    # 最优权重
    if best:
        print(f"\n{'=' * 60}")
        print(f"全量搜索最优权重（IC={best.mean_ic:.4f}）:")
        print(f"{'=' * 60}")
        for k, v in sorted(best.weights.items(), key=lambda x: -x[1]):
            if v > 0.005:
                print(f'    "w_{k}": {v:.4f},')

    print(f"\n{'=' * 60}")
    print(f"跨年综合权重（稳健推荐）:")
    print(f"{'=' * 60}")
    for k, v in sorted(synthesis["synthesis_weights"].items(), key=lambda x: -x[1]):
        print(f'    "w_{k}": {v:.4f},')

    # 结论
    print(f"\n{'=' * 60}")
    print(f"结论")
    print(f"{'=' * 60}")
    if best and baseline:
        sig = (best.mean_ic - baseline["mean"]) / baseline["std"] if baseline["std"] > 0 else 0
        if sig > 2:
            print(f"  模型有效：最优 IC {best.mean_ic:.4f} 超过随机基线 {sig:.1f}σ")
        elif sig > 1:
            print(f"  模型边际有效：最优 IC {best.mean_ic:.4f} 超过随机基线 {sig:.1f}σ")
        else:
            print(f"  模型无效：最优 IC {best.mean_ic:.4f} 仅超过随机基线 {sig:.1f}σ")

    if factor_diag:
        strong = [(f, d) for f, d in factor_diag.items()
                  if d.get("mean_ic", 0) > 0.02 and d.get("positive_pct", 0) > 0.55]
        if strong:
            print(f"\n  有效因子:")
            for f, d in sorted(strong, key=lambda x: -x[1]["mean_ic"]):
                print(f"    {f:<25} IC={d['mean_ic']:+.4f} ICIR={d['icir']:.2f}")

    if regime_results:
        print(f"\n  Regime 差异:")
        for regime, ws_list in regime_results.items():
            ws = ws_list[0]
            label = REGIME_NAMES.get(regime, regime)
            print(f"    {label}: IC={ws.mean_ic:.4f}")

    if type_best:
        print(f"\n  类型差异:")
        for ftype, ws in type_best.items():
            label = MANAGER_IMPACT.get(ftype, ftype)
            print(f"    {label}: IC={ws.mean_ic:.4f}")


if __name__ == "__main__":
    main()
