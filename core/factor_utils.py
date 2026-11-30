"""公共因子计算：NAV因子、静态因子、JSON因子、因子方向映射。

消除 ic_rolling_test.py / ic_rolling_audit.py / robust_combine.py 的代码重复。
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from core.config import DATA_DIR
from core.metrics import (
    DEFAULT_RETURN_BASIS,
    MAX_NAV_GAP_DAYS,
    NAV_CANDIDATE_COLUMNS,
    load_nav_source_metadata,
    select_nav_series,
    validate_nav_dataframe,
)

log = logging.getLogger(__name__)

# ── 路径 ──────────────────────────────────────────────────────────────────────

HISTORICAL_DIR = DATA_DIR / "historical"
NAV_DIR = HISTORICAL_DIR / "nav"


def load_source_identified_nav_data(
    min_len: int = 252,
    *,
    max_gap_days: int = MAX_NAV_GAP_DAYS,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict[str, pd.DataFrame]:
    """Load one source-identified NAV pool with the shared gap filter.

    This is a research-pool filter, not source approval.  It deliberately
    keeps the existing 252-observation default used by IC/as-of pipelines;
    the stricter full-fund strategy cohort is frozen separately in
    ``core.nav_quality_contract`` and ``ResearchCohortConfig``.
    """

    data = load_nav_data(min_len=min_len, return_basis=return_basis)
    kept: dict[str, pd.DataFrame] = {}
    dropped_identity = 0
    dropped_gap = 0
    for code, frame in data.items():
        source_metadata = frame.attrs.get("source_metadata") or {}
        if not (source_metadata.get("source_id") and source_metadata.get("source_version")):
            dropped_identity += 1
            continue
        dates = pd.to_datetime(frame["date"]).dt.normalize()
        observed_gap = int(dates.diff().dt.days.dropna().max()) if len(dates) > 1 else 0
        if observed_gap > max_gap_days:
            dropped_gap += 1
            continue
        kept[code] = frame
    if dropped_identity or dropped_gap:
        log.info(
            "source-identified NAV pool: dropped=%d identity_missing=%d gap_exceeded=%d",
            dropped_identity + dropped_gap,
            dropped_identity,
            dropped_gap,
        )
    return kept


def load_nav_data(
    min_len: int = 60,
    max_funds: int = 0,
    *,
    return_basis: str | None = None,
) -> dict[str, pd.DataFrame]:
    """加载NAV数据。max_funds > 0 时只加载行数最多的 N 只基金（先扫描行数再加载）。"""
    if max_funds > 0:
        file_lens: list[tuple[Path, int]] = []
        for f in NAV_DIR.glob("*.csv"):
            try:
                with open(f, encoding="utf-8", errors="replace") as fh:
                    n = sum(1 for _ in fh) - 1
                if n >= min_len:
                    file_lens.append((f, n))
            except Exception:
                continue
        file_lens.sort(key=lambda x: (-x[1], x[0].name))
        selected = file_lens[:max_funds]
    else:
        selected = [(f, 0) for f in sorted(NAV_DIR.glob("*.csv"), key=lambda path: path.name)]

    nav_data: dict[str, pd.DataFrame] = {}
    for f, _ in selected:
        try:
            df = validate_nav_dataframe(pd.read_csv(f), context=f"load_nav_data:{f}")
            df.attrs["code"] = f.stem
            df.attrs["source_path"] = str(f)
            # A filename is not a source identity or version.  Keep the
            # manifest/sidecar result exactly as supplied; an incomplete
            # mapping is intentionally rejected later by aggregation paths.
            df.attrs["source_metadata"] = load_nav_source_metadata(f.stem, f)
            df.attrs["gate_snapshot"] = {
                "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
                "gate_unlock": False,
            }
            if len(df) >= min_len:
                selection = select_nav_series(
                    df,
                    usage="return_metric",
                    context=f"load_nav_data:{f}",
                    return_basis=return_basis,
                )
                df.attrs["return_nav_selection"] = selection.to_metadata()
                df.attrs["return_basis"] = selection.return_basis
                df.attrs["dividend_adjusted"] = selection.dividend_adjusted
                nav_data[f.stem] = df
        except Exception:
            continue
    return nav_data


# ── 因子方向映射 ──────────────────────────────────────────────────────────────

FACTOR_DIRECTION: dict[str, int] = {
    "sharpe": 1, "sortino": 1, "calmar": 1, "max_dd": -1,
    "volatility": -1, "ann_ret": 1,
    "mom_1m": 1, "mom_3m": 1, "mom_6m": 1, "mom_12m": 1,
    "mom_weighted": 1, "vol_adj_mom": 1,
    "pain_index": -1, "recovery_speed": 1,
    "dd_frequency": -1, "ulcer_index": -1,
    "max_streak": 1, "consistency": 1, "skewness": 1,
    "omega_ratio": 1, "tail_ratio": 1, "hit_rate": 1,
    "max_dd_duration": -1, "return_autocorr": 1, "hurst": 1,
    "rolling_calmar_2y": 1, "avg_monthly_ret": 1,
    "positive_month_pct": 1, "downside_vol_ratio": -1, "gain_loss_ratio": 1,
}

# 静态因子方向
STATIC_FACTOR_DIRECTION: dict[str, int] = {
    "manager_best_return": 1, "avg_rating": 1, "star5_count": 1,
    "risk_reward_peer_3y": 1, "risk_reward_peer_1y": 1, "sharpe_xq_1y": 1,
    "profit_prob_1y": 1, "profit_prob_3y": 1,
    "fee_rate": -1, "rank_pct_1y": -1, "rank_pct_3m": -1,
}

# finta技术指标因子方向（基于IC测试结果）
FINTA_FACTOR_DIRECTION: dict[str, int] = {
    "rsi_14": 1, "macd": -1, "macd_signal": -1, "stoch": 1,
    "cci": 1, "roc": 1, "ao": -1, "ema_12": -1, "ema_26": -1,
    "adx": 1, "bb_width": 1, "atr_pct": 1,
    "obv_pct": 1, "adl_pct": 1, "efi_pct": 1,
}

# 自定义NAV衍生因子方向
CUSTOM_FACTOR_DIRECTION: dict[str, int] = {
    "nav_dd_recovery": 1, "nav_tail_adj_return": 1, "nav_updown_capture": 1,
    "nav_dd_pattern": 1, "nav_consistency": 1, "nav_calmar_2y": 1,
    "nav_recovery_days": 1, "nav_skewness": 1,
}

# 二阶组合因子方向（全部正向：值越大越好）
COMPOSITE_FACTOR_DIRECTION: dict[str, int] = {
    "composite_quality": 1,          # 质量分 = sharpe × consistency × hit_rate
    "composite_risk_adj_mom": 1,     # 风险调整动量 = vol_adj_mom × gain_loss_ratio
    "composite_tail_safe": 1,        # 尾部安全收益 = ann_ret × tail_ratio / (1+ulcer)
    "composite_trend": 1,            # 趋势强度 = mom_weighted × hurst × (1-dd_freq/10)
    "composite_defensive": 1,        # 防御α = sortino × omega × positive_month_pct
    "composite_resilience": 1,       # 回撤韧性 = recovery_speed × consistency / (1+max_dd_dur/365)
    "composite_mom_quality": 1,      # 动量质量 = mom_6m × sharpe / volatility
    "composite_compound": 1,         # 稳定复利 = avg_monthly_ret × positive_month_pct × (1-downside_vol_ratio)
    "composite_evolved_mom_quality": 1,  # 进化因子 = |mom_1m| × gain_loss_ratio (gplearn发现)
}

# 合并
ALL_FACTOR_DIRECTION: dict[str, int] = {
    **FACTOR_DIRECTION, **STATIC_FACTOR_DIRECTION,
    **FINTA_FACTOR_DIRECTION, **CUSTOM_FACTOR_DIRECTION,
    **COMPOSITE_FACTOR_DIRECTION,
}

# 兼容旧名（待清理）
FACTOR_DIR = FACTOR_DIRECTION
STATIC_FACTOR_DIR = STATIC_FACTOR_DIRECTION
ALL_FACTOR_DIR = ALL_FACTOR_DIRECTION

SKIP_JSON_FIELDS = frozenset({"date", "top_sectors", "active_sectors"})


# ── NAV因子计算 ───────────────────────────────────────────────────────────────

def compute_nav_factors(
    nav: np.ndarray | pd.Series | pd.DataFrame,
    min_nav: int = 252,
    hurst_value: float | None = None,
) -> dict[str, float]:
    """从NAV序列计算30个因子。

    Args:
        nav: 净值序列（按日期升序）。传入含 date/NAV 候选列的 DataFrame 时，
            使用 return_metric/momentum 口径选择规则。
        min_nav: 最少天数，不足返回空dict。
        hurst_value: 预计算的Hurst指数，传入则跳过内部计算（省80%时间）。

    Returns:
        {因子名: 值} 字典，或空dict（数据不足）。
    """
    if isinstance(nav, pd.DataFrame) and "date" in nav.columns and any(c in nav.columns for c in NAV_CANDIDATE_COLUMNS):
        selection = select_nav_series(nav, usage="momentum", context="compute_nav_factors")
        nav_arr = selection.series.to_numpy(dtype=float)
    elif isinstance(nav, pd.Series):
        nav_arr = pd.to_numeric(nav, errors="coerce").to_numpy(dtype=float)
    else:
        nav_arr = np.asarray(nav, dtype=float)

    finite_mask = np.isfinite(nav_arr)
    # Research snapshots are normally finite; avoid copying the full prefix
    # while preserving the existing NaN/Inf filtering path.
    nav = nav_arr if finite_mask.all() else nav_arr[finite_mask]
    n = len(nav)
    if n < min_nav:
        return {}

    dr = np.diff(nav) / np.clip(nav[:-1], 1e-10, None)
    years = n / 252

    # 基础收益风险
    ann_ret = (nav[-1] / nav[0]) ** (1 / max(years, 0.1)) - 1
    ann_vol = float(np.std(dr, ddof=1) * np.sqrt(252))
    sharpe = (ann_ret - 0.02) / ann_vol if ann_vol > 0 else 0

    # 回撤
    peak = np.maximum.accumulate(nav)
    dd = (nav - peak) / np.clip(peak, 1e-10, None)
    max_dd = float(np.min(dd))
    calmar = ann_ret / abs(max_dd) if abs(max_dd) > 1e-8 else 0

    # Sortino
    ds = dr[dr < 0]
    ds_std = float(np.std(ds, ddof=1) * np.sqrt(252)) if len(ds) > 10 else ann_vol
    sortino = (ann_ret - 0.02) / ds_std if ds_std > 0 else 0

    # 动量
    mom_1m = float(nav[-1] / nav[-20] - 1) if n >= 20 else 0.0
    mom_3m = float(nav[-1] / nav[-60] - 1) if n >= 60 else 0.0
    mom_6m = float(nav[-1] / nav[-120] - 1) if n >= 120 else 0.0
    mom_12m = float(nav[-1] / nav[-252] - 1) if n >= 252 else 0.0
    mom_weighted = 0.5 * mom_12m + 0.3 * mom_6m + 0.2 * mom_3m if n >= 252 else mom_3m
    vol_adj_mom = mom_6m / ann_vol if ann_vol > 0 else 0.0

    # pain_index (回撤面积)
    in_dd = dd < -0.01
    pain = 0.0
    if in_dd.any():
        pain = float(np.mean(np.abs(dd[in_dd])) * np.sum(in_dd) / max(years, 0.5))

    # recovery_speed
    in_dd = dd < -0.03
    padded = np.concatenate(([False], in_dd, [False]))
    changes = np.diff(padded.astype(np.int8))
    starts = np.flatnonzero(changes == 1)
    ends = np.flatnonzero(changes == -1)
    recovery_speeds: list[float] = []
    for start, end in zip(starts, ends):
        trough_local = int(np.argmin(dd[start:end]))
        trough_idx = int(start) + trough_local
        trough_val = dd[trough_idx]
        recovered = np.flatnonzero(nav[trough_idx:] >= peak[trough_idx])
        if recovered.size:
            recovery_speeds.append(abs(trough_val) / max(int(recovered[0]), 1))
    recovery_speed = float(np.mean(recovery_speeds)) if recovery_speeds else 0.0

    # dd_frequency
    dd_below_05 = dd < -0.05
    dd_padded = np.concatenate(([False], dd_below_05, [False]))
    dd_changes = np.diff(dd_padded.astype(np.int8))
    dd_count = int(np.count_nonzero(dd_changes == 1))
    dd_frequency = dd_count / max(years, 0.5)

    # ulcer_index
    ulcer = float(np.sqrt(np.mean(dd ** 2)))

    # 连胜
    monthly_starts = np.arange(0, n - 20, 20)
    monthly_ret = nav[monthly_starts + 20] / nav[monthly_starts] - 1
    streak = 0
    max_streak = 0
    monthly_positive = monthly_ret > 0
    if monthly_positive.any():
        monthly_padded = np.concatenate(([False], monthly_positive, [False]))
        monthly_changes = np.diff(monthly_padded.astype(np.int8))
        positive_starts = np.flatnonzero(monthly_changes == 1)
        positive_ends = np.flatnonzero(monthly_changes == -1)
        max_streak = int(np.max(positive_ends - positive_starts))

    # consistency（月收益>0的月占比）
    consistency = float(np.mean(monthly_ret > 0)) if len(monthly_ret) > 3 else 0.0

    # skewness
    skew = float(np.mean(((dr - np.mean(dr)) / max(np.std(dr), 1e-8)) ** 3))

    # omega_ratio
    gains = dr[dr > 0]
    losses = dr[dr < 0]
    omega = float(np.sum(gains) / abs(np.sum(losses))) if len(losses) > 0 and abs(np.sum(losses)) > 1e-8 else 1.0

    # tail_ratio
    p95 = np.percentile(dr, 95)
    p5 = abs(np.percentile(dr, 5))
    tail_ratio = float(p95 / p5) if p5 > 1e-8 else 1.0

    # hit_rate
    hit_rate = float(np.mean(dr > 0))

    # max_dd_duration
    in_dd_01 = dd < -0.01
    dd_01_padded = np.concatenate(([False], in_dd_01, [False]))
    dd_01_changes = np.diff(dd_01_padded.astype(np.int8))
    dd_01_starts = np.flatnonzero(dd_01_changes == 1)
    dd_01_ends = np.flatnonzero(dd_01_changes == -1)
    max_dd_dur = (
        int(np.max(dd_01_ends - dd_01_starts))
        if len(dd_01_starts) > 0
        else 0
    )

    # return_autocorr
    autocorr = float(np.corrcoef(dr[:-1], dr[1:])[0, 1]) if len(dr) > 60 else 0.0

    # hurst
    def _hurst(rs_data: np.ndarray) -> float:
        if len(rs_data) < 100:
            return 0.5
        lags = [10, 20, 50, 100]
        rs_vals: list[tuple[float, float]] = []
        for lag in lags:
            if lag >= len(rs_data):
                continue
            chunks = [rs_data[i:i + lag] for i in range(0, len(rs_data) - lag, lag)]
            rs_list: list[float] = []
            for chunk in chunks:
                mean_c = np.mean(chunk)
                dev = np.cumsum(chunk - mean_c)
                R = np.max(dev) - np.min(dev)
                S = np.std(chunk, ddof=1)
                if S > 1e-8:
                    rs_list.append(R / S)
            if rs_list:
                rs_vals.append((np.log(lag), np.log(np.mean(rs_list))))
        if len(rs_vals) < 2:
            return 0.5
        x, y = zip(*rs_vals)
        return float(np.polyfit(x, y, 1)[0])

    hurst = hurst_value if hurst_value is not None else _hurst(dr)

    # rolling_calmar_2y
    rolling_calmar = 0.0
    if n >= 504:
        r2 = (nav[-1] / nav[-504]) ** (252 / 504) - 1
        p2 = np.maximum.accumulate(nav[-504:])
        dd2 = (nav[-504:] - p2) / np.clip(p2, 1e-10, None)
        mdd2 = float(np.min(dd2))
        rolling_calmar = r2 / abs(mdd2) if abs(mdd2) > 1e-8 else 0.0

    # avg_monthly_ret / positive_month_pct / downside_vol_ratio / gain_loss_ratio
    avg_monthly_ret = float(np.mean(monthly_ret)) if len(monthly_ret) > 0 else 0.0
    positive_month_pct = float(np.mean(monthly_ret > 0)) if len(monthly_ret) > 0 else 0.5
    downside_vol_ratio = float(ds_std / ann_vol) if ann_vol > 0 else 0.0
    gain_loss_ratio = float(np.mean(gains) / np.mean(np.abs(losses))) if len(losses) > 0 else 10.0

    return {
        "sharpe": sharpe, "sortino": sortino, "calmar": calmar,
        "max_dd": max_dd, "volatility": ann_vol, "ann_ret": ann_ret,
        "mom_1m": mom_1m, "mom_3m": mom_3m, "mom_6m": mom_6m, "mom_12m": mom_12m,
        "mom_weighted": mom_weighted, "vol_adj_mom": vol_adj_mom,
        "pain_index": pain, "recovery_speed": recovery_speed,
        "dd_frequency": dd_frequency, "ulcer_index": ulcer,
        "max_streak": max_streak, "consistency": consistency, "skewness": skew,
        "omega_ratio": omega, "tail_ratio": tail_ratio, "hit_rate": hit_rate,
        "max_dd_duration": max_dd_dur, "return_autocorr": autocorr, "hurst": hurst,
        "rolling_calmar_2y": rolling_calmar, "avg_monthly_ret": avg_monthly_ret,
        "positive_month_pct": positive_month_pct,
        "downside_vol_ratio": downside_vol_ratio, "gain_loss_ratio": gain_loss_ratio,
    }


# ── Hurst DFA 加速 ──────────────────────────────────────────────────────────

def _hurst_dfa(data: np.ndarray) -> float:
    """Hurst 指数 — DFA (Detrended Fluctuation Analysis) O(n) 实现。

    替代 R/S 分析的 O(n²) 实现，结果等价（同为 Hurst 指数估计）。
    DFA 对趋势非平稳序列更鲁棒，是学术界标准方法。
    """
    n = len(data)
    if n < 100:
        return 0.5

    # 去均值
    y = np.cumsum(data - np.mean(data))

    # 对数间隔的窗口大小
    scales = []
    s = 16
    while s <= n // 4:
        scales.append(s)
        s = int(s * 1.5)  # ponytail: 对数间隔，~8个点够拟合
    if len(scales) < 2:
        return 0.5

    fluctuations: list[float] = []
    valid_scales: list[int] = []
    for win in scales:
        n_chunks = n // win
        if n_chunks < 1:
            continue
        reshaped = y[:n_chunks * win].reshape(n_chunks, win)
        # 线性去趋势: 每个 chunk 的 RMS
        x_line = np.arange(win, dtype=np.float64)
        # 向量化线性回归去趋势
        x_mean = (win - 1) / 2.0
        x_var = (win * win - 1) / 12.0  # Var of 0..win-1
        y_mean = reshaped.mean(axis=1, keepdims=True)
        slope = ((reshaped * x_line).mean(axis=1, keepdims=True) - y_mean * x_mean) / max(x_var, 1e-10)
        intercept = y_mean - slope * x_mean
        trend = slope * x_line + intercept
        detrended = reshaped - trend
        rms = np.sqrt(np.mean(detrended ** 2, axis=1))
        fluctuation = float(np.mean(rms))
        if np.isfinite(fluctuation) and fluctuation > 0:
            fluctuations.append(fluctuation)
            valid_scales.append(win)

    if len(fluctuations) < 2:
        return 0.5

    log_scales = np.log(valid_scales)
    log_fluc = np.log(np.array(fluctuations))
    return float(np.polyfit(log_scales, log_fluc, 1)[0])


# ── 向量化 NAV 因子（单月，所有基金并行） ────────────────────────────────────

def _compute_nav_factors_vectorized(
    nav_arr: np.ndarray,
    dd_arr: np.ndarray,
    hurst_cache: np.ndarray,
) -> dict[str, np.ndarray]:
    """向量化计算30个NAV因子 — 所有基金同时计算。

    Args:
        nav_arr: NAV 矩阵 (t, F)，t=截止该月的天数，F=基金数。
        dd_arr: 预计算的回撤矩阵 (t, F)。
        hurst_cache: 每基金的 Hurst 值 (F,)。

    Returns:
        {因子名: shape(F,)} 字典，每个值是所有基金的该因子值。
    """
    t, F = nav_arr.shape

    # ── per-fund 有效数据长度（处理 NaN 开头） ──
    has_nan_start = np.isnan(nav_arr[0])
    first_valid = np.argmax(~np.isnan(nav_arr), axis=0)  # 每基金首个非NaN行
    valid_len = np.where(has_nan_start, t - first_valid, t).astype(float)
    years_per_fund = valid_len / 252  # per-fund years

    # ── 日收益率（NaN 传播：基金未开始的行 dr=NaN） ──
    nav_prev = np.clip(nav_arr[:-1], 1e-10, None)
    dr = np.diff(nav_arr, axis=0) / nav_prev  # (t-1, F)
    dr_mean = np.nanmean(dr, axis=0)
    dr_std = np.nanstd(dr, ddof=1, axis=0)

    # ── 基础收益风险（ann_ret 从首个非NaN NAV 算起，用 per-fund years） ──
    nav_start = nav_arr[first_valid, np.arange(F)]  # (F,)
    ann_ret = np.where(
        ~np.isnan(nav_start) & ~np.isnan(nav_arr[-1]),
        (nav_arr[-1] / np.clip(nav_start, 1e-10, None)) ** (1 / np.maximum(years_per_fund, 0.1)) - 1,
        np.nan,
    )
    ann_vol = dr_std * np.sqrt(252)
    sharpe = np.where(ann_vol > 0, (ann_ret - 0.02) / ann_vol, 0.0)

    # ── 回撤（用预计算的 dd_arr，nan-aware） ──
    max_dd = np.nanmin(dd_arr, axis=0)
    calmar = np.where(np.abs(max_dd) > 1e-8, ann_ret / np.abs(max_dd), 0.0)

    # ── Sortino（ddof=1 std，需要去除均值，nan-aware） ──
    ds_mask = (dr < 0) & ~np.isnan(dr)
    ds_count = ds_mask.sum(axis=0)
    ds_sum = np.nansum(np.where(ds_mask, dr, 0), axis=0)
    ds_sq_sum = np.nansum(np.where(ds_mask, dr ** 2, 0), axis=0)
    ds_var = (ds_sq_sum - ds_sum ** 2 / np.maximum(ds_count, 1)) / np.maximum(ds_count - 1, 1)
    ds_std = np.where(
        ds_count > 10,
        np.sqrt(np.maximum(ds_var, 0)) * np.sqrt(252),
        ann_vol,
    )
    sortino = np.where(ds_std > 0, (ann_ret - 0.02) / ds_std, 0.0)

    # ── 动量（4个周期一次算完） ──
    mom_1m = np.where(t >= 20, nav_arr[-1] / np.clip(nav_arr[-20], 1e-10, None) - 1, 0.0)
    mom_3m = np.where(t >= 60, nav_arr[-1] / np.clip(nav_arr[-60], 1e-10, None) - 1, 0.0)
    mom_6m = np.where(t >= 120, nav_arr[-1] / np.clip(nav_arr[-120], 1e-10, None) - 1, 0.0)
    mom_12m = np.where(t >= 252, nav_arr[-1] / np.clip(nav_arr[-252], 1e-10, None) - 1, 0.0)
    mom_weighted = np.where(t >= 252, 0.5 * mom_12m + 0.3 * mom_6m + 0.2 * mom_3m, mom_3m)
    vol_adj_mom = np.where(ann_vol > 0, mom_6m / ann_vol, 0.0)

    # ── pain_index（nan-aware） ──
    in_dd = (dd_arr < -0.01) & ~np.isnan(dd_arr)
    dd_abs = np.where(in_dd, np.abs(dd_arr), 0.0)
    in_dd_count = in_dd.sum(axis=0)
    pain = np.where(
        in_dd_count > 0,
        np.nansum(dd_abs, axis=0) / np.maximum(years_per_fund, 0.5),
        0.0,
    )

    # ── recovery_speed（numpy 找边界 + 逐段 argmin/argmax，跳过 NaN） ──
    recovery_speeds = np.zeros(F)
    for j in range(F):
        dd_j = dd_arr[:, j]
        nav_j = nav_arr[:, j]
        valid_mask = ~np.isnan(dd_j) & ~np.isnan(nav_j)
        if not valid_mask.any():
            continue
        peak_j = np.where(valid_mask, np.maximum.accumulate(np.where(valid_mask, nav_j, 0)), np.nan)

        # 找回撤段边界（向量化）
        in_dd = (dd_j < -0.03) & valid_mask
        padded = np.concatenate([[False], in_dd, [False]])
        starts = np.where(np.diff(padded.astype(np.int8)) == 1)[0]
        ends = np.where(np.diff(padded.astype(np.int8)) == -1)[0]

        speeds: list[float] = []
        for s, e in zip(starts, ends):
            segment = dd_j[s:e]
            trough_local = int(np.argmin(segment))
            trough_idx = s + trough_local
            trough_val = dd_j[trough_idx]

            # argmax 找恢复点
            target = peak_j[trough_idx]
            above = nav_j[trough_idx:] >= target
            if above.any():
                k_rel = int(np.argmax(above))
                speeds.append(abs(trough_val) / max(k_rel, 1))

        recovery_speeds[j] = np.mean(speeds) if speeds else 0.0

    # ── dd_frequency（向量化，跳过 NaN） ──
    dd_below_05 = (dd_arr < -0.05) & ~np.isnan(dd_arr)
    dd_padded = np.vstack([np.zeros((1, F), dtype=bool), dd_below_05, np.zeros((1, F), dtype=bool)])
    dd_diff = np.diff(dd_padded.astype(np.int8), axis=0)
    dd_freq = (dd_diff == 1).sum(axis=0).astype(float) / np.maximum(years_per_fund, 0.5)

    # ── ulcer_index（nan-aware） ──
    ulcer = np.sqrt(np.nanmean(dd_arr ** 2, axis=0))

    # ── max_streak / monthly_ret（per-fund 月度窗口，与原始对齐） ──
    step = 20
    max_streaks = np.zeros(F, dtype=int)
    avg_monthly_ret = np.zeros(F)
    positive_month_pct = np.full(F, 0.5)

    for j in range(F):
        fv = first_valid[j]
        nav_j = nav_arr[fv:, j]  # 从首个有效行开始
        n_j = len(nav_j)
        m_idx = np.arange(0, n_j - step, step)
        if len(m_idx) == 0:
            continue
        mr = nav_j[m_idx + step] / np.clip(nav_j[m_idx], 1e-10, None) - 1
        valid_mr = mr[~np.isnan(mr)]
        if len(valid_mr) == 0:
            continue
        # max_streak
        streak = 0
        m_streak = 0
        for r in valid_mr:
            if r > 0:
                streak += 1
                m_streak = max(m_streak, streak)
            else:
                streak = 0
        max_streaks[j] = m_streak
        avg_monthly_ret[j] = float(np.mean(valid_mr))
        positive_month_pct[j] = float(np.mean(valid_mr > 0))

    # ── consistency（月收益>0的月占比，与 positive_month_pct 同源） ──
    consistency = positive_month_pct.copy()

    # ── skewness（ddof=0，nan-aware） ──
    dr_std_pop = np.nanstd(dr, axis=0)  # ddof=0
    skew = np.nanmean(((dr - dr_mean) / np.maximum(dr_std_pop, 1e-8)) ** 3, axis=0)

    # ── omega_ratio（nan-aware） ──
    gains_sum = np.nansum(np.where(dr > 0, dr, 0), axis=0)
    losses_sum = np.nansum(np.where(dr < 0, dr, 0), axis=0)
    omega = np.where(np.abs(losses_sum) > 1e-8, gains_sum / np.abs(losses_sum), 1.0)

    # ── tail_ratio（nanpercentile） ──
    p95 = np.nanpercentile(dr, 95, axis=0)
    p5 = np.abs(np.nanpercentile(dr, 5, axis=0))
    tail_ratio = np.where(p5 > 1e-8, p95 / p5, 1.0)

    # ── hit_rate（排除 NaN 行） ──
    dr_valid = ~np.isnan(dr)
    hit_rate = np.nansum((dr > 0) & dr_valid, axis=0) / np.maximum(dr_valid.sum(axis=0), 1)

    # ── max_dd_duration（向量化，跳过 NaN） ──
    in_dd_01 = (dd_arr < -0.01) & ~np.isnan(dd_arr)
    dd_dur = np.zeros(F, dtype=int)
    for j in range(F):
        col = in_dd_01[:, j]
        if not col.any():
            continue
        # diff 找跳变，分段计数
        padded = np.concatenate([[False], col, [False]])
        d = np.diff(padded.astype(np.int8))
        starts = np.where(d == 1)[0]
        ends = np.where(d == -1)[0]
        dd_dur[j] = int(np.max(ends - starts)) if len(starts) > 0 else 0

    # ── return_autocorr（逐基金 np.corrcoef，跳过 NaN） ──
    autocorr = np.zeros(F)
    if t > 61:
        for j in range(F):
            dr_j = dr[:, j]
            valid = ~np.isnan(dr_j[:-1]) & ~np.isnan(dr_j[1:])
            if valid.sum() > 60:
                autocorr[j] = np.corrcoef(dr_j[:-1][valid], dr_j[1:][valid])[0, 1]

    # ── rolling_calmar_2y ──
    rolling_calmar = np.zeros(F)
    if t >= 504:
        r2 = (nav_arr[-1] / np.clip(nav_arr[-504], 1e-10, None)) ** (252 / 504) - 1
        p2 = np.maximum.accumulate(nav_arr[-504:], axis=0)
        dd2 = (nav_arr[-504:] - p2) / np.clip(p2, 1e-10, None)
        mdd2 = np.min(dd2, axis=0)
        rolling_calmar = np.where(np.abs(mdd2) > 1e-8, r2 / np.abs(mdd2), 0.0)

    # ── downside_vol_ratio / gain_loss_ratio（nan-aware） ──
    downside_vol_ratio = np.where(ann_vol > 0, ds_std / ann_vol, 0.0)
    gains_mask = (dr > 0) & ~np.isnan(dr)
    losses_mask = (dr < 0) & ~np.isnan(dr)
    gains_mean = np.where(gains_mask.sum(axis=0) > 0, np.nansum(np.where(dr > 0, dr, 0), axis=0) / gains_mask.sum(axis=0), 0.0)
    losses_mean = np.where(losses_mask.sum(axis=0) > 0, np.abs(np.nansum(np.where(dr < 0, dr, 0), axis=0)) / losses_mask.sum(axis=0), 1e-8)
    gain_loss_ratio = np.where(losses_mean > 1e-8, gains_mean / losses_mean, 10.0)

    return {
        "sharpe": sharpe, "sortino": sortino, "calmar": calmar,
        "max_dd": max_dd, "volatility": ann_vol, "ann_ret": ann_ret,
        "mom_1m": mom_1m, "mom_3m": mom_3m, "mom_6m": mom_6m, "mom_12m": mom_12m,
        "mom_weighted": mom_weighted, "vol_adj_mom": vol_adj_mom,
        "pain_index": pain, "recovery_speed": recovery_speeds,
        "dd_frequency": dd_freq, "ulcer_index": ulcer,
        "max_streak": max_streaks.astype(float), "consistency": consistency, "skewness": skew,
        "omega_ratio": omega, "tail_ratio": tail_ratio, "hit_rate": hit_rate,
        "max_dd_duration": dd_dur.astype(float), "return_autocorr": autocorr, "hurst": hurst_cache,
        "rolling_calmar_2y": rolling_calmar, "avg_monthly_ret": avg_monthly_ret,
        "positive_month_pct": positive_month_pct,
        "downside_vol_ratio": downside_vol_ratio, "gain_loss_ratio": gain_loss_ratio,
    }


# ── 二阶组合因子 ─────────────────────────────────────────────────────────────


def compute_composite_factors(nav_factors: dict[str, float]) -> dict[str, float]:
    """从一阶NAV因子计算8个二阶组合因子。

    每个组合因子都有明确的金融逻辑，不是随机拼凑。

    Args:
        nav_factors: compute_nav_factors() 的输出。

    Returns:
        {因子名: 值} 字典。
    """
    s = nav_factors  # alias

    # 质量分 = sharpe × consistency × hit_rate
    # 逻辑：高夏普+高月度胜率+高日胜率 = 真正的优质基金
    quality = s["sharpe"] * s["consistency"] * s["hit_rate"]

    # 风险调整动量 = vol_adj_mom × gain_loss_ratio
    # 逻辑：波动率调整后的动量 × 赚得多亏得少 = 趋势质量
    risk_adj_mom = s["vol_adj_mom"] * s["gain_loss_ratio"]

    # 尾部安全收益 = ann_ret × tail_ratio / (1 + ulcer_index)
    # 逻辑：高收益+右肥尾左瘦尾-痛苦指数 = 安全的高收益
    tail_safe = s["ann_ret"] * s["tail_ratio"] / (1 + s["ulcer_index"])

    # 趋势强度 = mom_weighted × hurst × (1 - dd_frequency/10)
    # 逻辑：多周期动量 × 趋势持续性 × 回撤少 = 强趋势
    dd_freq_clamp = min(s["dd_frequency"], 9.0)
    trend = s["mom_weighted"] * s["hurst"] * (1 - dd_freq_clamp / 10)

    # 防御α = sortino × omega_ratio × positive_month_pct
    # 逻辑：下行风险调整 × 盈亏比 × 月度正率 = 防御型alpha
    defensive = s["sortino"] * s["omega_ratio"] * s["positive_month_pct"]

    # 回撤韧性 = recovery_speed × consistency / (1 + max_dd_duration/365)
    # 逻辑：恢复快+稳定-回撤持续久 = 韧性强
    resilience = s["recovery_speed"] * s["consistency"] / (1 + s["max_dd_duration"] / 365)

    # 动量质量 = mom_6m × sharpe / volatility
    # 逻辑：中期动量经波动率和夏普双重调整 = 非噪声动量
    mom_quality = s["mom_6m"] * s["sharpe"] / s["volatility"] if s["volatility"] > 1e-8 else 0.0

    # 稳定复利 = avg_monthly_ret × positive_month_pct × (1 - downside_vol_ratio)
    # 逻辑：月均收益 × 正率 × (1-下行波动占比) = 复利效应
    compound = s["avg_monthly_ret"] * s["positive_month_pct"] * (1 - s["downside_vol_ratio"])

    # 进化因子 = |mom_1m| × gain_loss_ratio (gplearn遗传编程发现)
    # 逻辑：强动量 × 高盈亏比 = 趋势质量（截面IC=0.127，比单因子mom_1m的0.124高）
    evolved_mom_quality = abs(s["mom_1m"]) * s["gain_loss_ratio"]

    return {
        "composite_quality": float(quality),
        "composite_risk_adj_mom": float(risk_adj_mom),
        "composite_tail_safe": float(tail_safe),
        "composite_trend": float(trend),
        "composite_defensive": float(defensive),
        "composite_resilience": float(resilience),
        "composite_mom_quality": float(mom_quality),
        "composite_compound": float(compound),
        "composite_evolved_mom_quality": float(evolved_mom_quality),
    }


# ── 静态因子 ──────────────────────────────────────────────────────────────────

def load_static_factors(code: str) -> dict[str, float]:
    """加载雪球+经理因子（extra_factors.csv + xq_factors.csv）。

    Args:
        code: 6位基金代码。

    Returns:
        {因子名: 值} 字典。
    """
    result: dict[str, float] = {}

    ef_path = DATA_DIR / "historical" / "extra_factors.csv"
    if ef_path.exists():
        ef = pd.read_csv(ef_path)
        ef["fund_code"] = ef["fund_code"].astype(str).str.zfill(6)
        row = ef[ef["fund_code"] == code]
        if not row.empty:
            for col in ["manager_tenure_days", "manager_aum", "manager_best_return",
                        "avg_rating", "star5_count", "fee_rate"]:
                if col in row.columns and pd.notna(row.iloc[0][col]):
                    result[col] = float(row.iloc[0][col])

    xq_path = DATA_DIR / "historical" / "xq_factors.csv"
    if xq_path.exists():
        xq = pd.read_csv(xq_path)
        xq["code"] = xq["code"].astype(str).str.zfill(6)
        row = xq[xq["code"] == code]
        if not row.empty:
            for col in ["risk_reward_peer_1y", "risk_resist_peer_1y", "sharpe_xq_1y",
                        "risk_reward_peer_3y", "rank_pct_3m", "rank_pct_1y",
                        "profit_prob_1y", "profit_prob_3y"]:
                if col in row.columns and pd.notna(row.iloc[0][col]):
                    result[col] = float(row.iloc[0][col])

    return result


# ── JSON因子加载 ──────────────────────────────────────────────────────────────

def load_json_factors(
    source: str,
    dir_path: Path,
    max_months: int = 12,
) -> dict[str, dict[str, dict[str, float]]]:
    """加载JSON因子文件，返回 {因子名: {日期: {fund_code: 值}}}。

    Args:
        source: 来源标识（如 "policy", "heat"）。
        dir_path: JSON文件目录。
        max_months: 最多加载最近N个月。

    Returns:
        {因子名: {日期str: {"_m": 值}}} 字典。
    """
    result: dict[str, dict[str, dict[str, float]]] = {}
    files = sorted(dir_path.glob("*.json"))

    if not files:
        log.warning("  %s: 无JSON文件 (%s)", source, dir_path)
        return result

    # 按月分组取最新文件
    by_month: dict[str, list[Path]] = {}
    for f in files:
        dt = f.stem[:10]  # YYYY-MM-DD
        month_key = dt[:7]  # YYYY-MM
        by_month.setdefault(month_key, []).append(f)

    recent_months = sorted(by_month.keys())[-max_months:]
    selected_files: list[Path] = []
    for m in recent_months:
        selected_files.append(by_month[m][-1])  # 每月取最新

    all_keys: set[str] = set()
    for f in selected_files:
        try:
            data = json.loads(f.read_text("utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            log.debug("  skip %s: %s", f.name, e)
            continue
        for k, v in data.items():
            if k in SKIP_JSON_FIELDS or not isinstance(v, (int, float)):
                continue
            all_keys.add(k)
            result.setdefault(k, {}).setdefault(data["date"], {})["_m"] = float(v)

    log.info("  %s: %d 因子, %d 月", source, len(all_keys), len(recent_months))
    return result


# ── 基金池 ────────────────────────────────────────────────────────────────────

def load_universe(universe_path: Path | None = None) -> dict[str, str]:
    """返回 {code6: pool} 映射。

    Args:
        universe_path: CSV路径，默认 data/historical/funds_universe.csv。

    Returns:
        {6位代码: 池名} 字典。
    """
    path = universe_path or HISTORICAL_DIR / "funds_universe.csv"
    if not path.exists():
        log.error("基金池文件不存在: %s", path)
        return {}

    df = pd.read_csv(path)
    df["code6"] = df["code"].astype(str).str.zfill(6)

    pool_map = {
        "bond": "qdii", "passive": "qdii", "active": "qdii", "other": "qdii",
        "policy_other": "policy", "policy_消费": "policy",
    }
    df["pool"] = df["type"].map(pool_map).fillna("other")
    return dict(zip(df["code6"], df["pool"]))
