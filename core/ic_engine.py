"""统一IC计算框架：5种IC方法 + 截面/时间序列/滚动三种模式。

所有IC计算脚本统一调用此模块，不再各自实现。

用法：
    from core.ic_engine import compute_ic, compute_panel_ic, compute_ts_ic, IC_METHODS

    # 单点IC
    ic = compute_ic(vals, rets, method="spearman")

    # 截面IC（面板数据）
    result = compute_panel_ic(factor_panels, nav_wide, direction=1, forward_days=20)

    # 多期前瞻IC（alphalens风格）
    result = compute_panel_ic_multi_period(factor_panels, nav_wide, direction=1, periods=[1,5,20])

    # 分位收益分析
    qr = compute_quantile_returns(factor_panels, nav_wide, direction=1, forward_days=20, quantiles=5)

    # 分组IC
    gi = compute_group_ic(factor_panels, nav_wide, groupby, direction=1, forward_days=20)

    # 综合评价（alphalens风格全维度）
    full = compute_factor_eval(factor_panels, nav_wide, direction=1, groupby=groupby)

    # 时间序列IC（市场级因子）
    result = compute_ts_ic(factor_ts, nav_wide, forward_days=20)
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd
from scipy.stats import kendalltau, pearsonr, spearmanr

log = logging.getLogger(__name__)

# regime 分类
REGIME_ALL = "all"
REGIME_BULL = "bull"
REGIME_BEAR = "bear"
REGIME_NEUTRAL = "neutral"
REGIMES = [REGIME_ALL, REGIME_BULL, REGIME_BEAR, REGIME_NEUTRAL]


# ── 5种IC方法 ─────────────────────────────────────────────────────────────────


def _ic_spearman(vals: np.ndarray, rets: np.ndarray) -> float:
    ic, _ = spearmanr(vals, rets)
    return float(ic) if not np.isnan(ic) else 0.0


def _ic_kendall(vals: np.ndarray, rets: np.ndarray) -> float:
    ic, _ = kendalltau(vals, rets)
    return float(ic) if not np.isnan(ic) else 0.0


def _ic_pearson(vals: np.ndarray, rets: np.ndarray) -> float:
    ic, _ = pearsonr(vals, rets)
    return float(ic) if not np.isnan(ic) else 0.0


def _ic_ols(vals: np.ndarray, rets: np.ndarray) -> float:
    """statsmodels OLS斜率标准化后作为IC。"""
    from statsmodels.regression.linear_model import OLS
    from statsmodels.tools import add_constant

    x = add_constant(vals)
    try:
        model = OLS(rets, x).fit()
        beta = model.params[1]
        std_x = np.std(vals, ddof=1)
        std_y = np.std(rets, ddof=1)
        if std_y < 1e-10 or std_x < 1e-10:
            return 0.0
        return float(beta * std_x / std_y)
    except Exception:
        return 0.0


def _ic_mutual_info(vals: np.ndarray, rets: np.ndarray) -> float:
    """sklearn互信息IC（非线性关系检测）。"""
    from sklearn.feature_selection import mutual_info_regression

    try:
        mi = mutual_info_regression(vals.reshape(-1, 1), rets, random_state=42)
        sign = np.sign(_ic_spearman(vals, rets))
        return float(sign * min(mi[0], 1.0))
    except Exception:
        return 0.0


IC_METHODS: dict[str, callable] = {
    "spearman": _ic_spearman,
    "kendall": _ic_kendall,
    "pearson": _ic_pearson,
    "ols": _ic_ols,
    "mi": _ic_mutual_info,
}


# ── 单点IC ────────────────────────────────────────────────────────────────────


def compute_ic(
    vals: list[float] | np.ndarray,
    rets: list[float] | np.ndarray,
    method: str = "spearman",
) -> float:
    """计算两个等长数组的IC值。

    Args:
        vals: 因子值数组。
        rets: 收益率数组。
        method: IC方法名（spearman/kendall/pearson/ols/mi）。

    Returns:
        IC值，或0.0（数据不足）。
    """
    v = np.asarray(vals, dtype=float)
    r = np.asarray(rets, dtype=float)
    mask = np.isfinite(v) & np.isfinite(r)
    v, r = v[mask], r[mask]
    if len(v) < 5:
        return 0.0
    if np.std(v) < 1e-10 or np.std(r) < 1e-10:
        return 0.0

    fn = IC_METHODS.get(method)
    if fn is None:
        log.warning("未知IC方法: %s, 回退spearman", method)
        fn = _ic_spearman
    return fn(v, r)


# ── IC有效性自检 ─────────────────────────────────────────────────────────────


def _ic_validity_warning(mean_ic: float, ic_std: float, n_periods: int) -> str:
    """检查IC结果是否可能是噪声。

    规则：
        - n < 10: "样本不足"
        - n < 20 且 |IC| < 0.03: "样本偏少，IC可能不稳定"
        - |IC| < 1.96 * std/sqrt(n): "IC不显著（t检验p>0.05）"

    Returns:
        警告字符串，无问题返回空字符串。
    """
    if n_periods < 10:
        return f"样本不足(n={n_periods}), IC不可信"
    if n_periods < 20 and abs(mean_ic) < 0.03:
        return f"样本偏少(n={n_periods}), IC可能不稳定"
    # t检验：H0: IC=0
    if ic_std > 1e-10 and n_periods > 1:
        t_stat = abs(mean_ic) / (ic_std / np.sqrt(n_periods))
        if t_stat < 1.96:
            return f"IC不显著(t={t_stat:.2f}<1.96, p>0.05)"
    return ""


# ── 截面IC（面板数据） ────────────────────────────────────────────────────────


def _compute_single_cross_section_ic(
    factor_values: dict[str, float],
    nav_wide: pd.DataFrame,
    dt: pd.Timestamp,
    forward_days: int,
    min_obs: int = 30,
    method: str = "spearman",
) -> float | None:
    """单截面IC。

    用日期查找替代行偏移，避免日期缺口导致前瞻天数不准。
    """
    # 当日NAV
    if pd.Timestamp(dt) not in nav_wide.index:
        return None
    cur = nav_wide.loc[dt]

    # 前瞻NAV：找dt之后第forward_days个交易日
    future_dates = nav_wide.index[nav_wide.index > dt]
    if len(future_dates) < forward_days:
        return None
    fwd_dt = future_dates[forward_days - 1]
    fwd = nav_wide.loc[fwd_dt]

    common = [
        c for c in factor_values
        if c in nav_wide.columns
        and pd.notna(fwd.get(c)) and pd.notna(cur.get(c))
        and cur[c] > 0 and pd.notna(factor_values[c])
    ]
    if len(common) < min_obs:
        return None

    vals = np.array([factor_values[c] for c in common])
    rets = np.array([fwd[c] / cur[c] - 1 for c in common])

    # 市场级因子检测：截面无方差 → 不适合截面IC，应用compute_ts_ic
    if np.std(vals) < 1e-10:
        log.debug("截面因子值无方差(dt=%s, n=%d), 跳过(市场级因子应用compute_ts_ic)", dt, len(common))
        return None

    return compute_ic(vals, rets, method)


def compute_panel_ic(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    direction: int,
    forward_days: int = 20,
    method: str = "spearman",
    min_periods: int = 12,
) -> dict | None:
    """截面IC分析（面板数据，多日期多基金）。

    Args:
        factor_panels: {日期: {基金代码: 因子值}} 截面数据。
        nav_wide: NAV宽表（index=日期, columns=基金代码）。
        direction: 因子方向（1或-1）。
        forward_days: 前瞻天数。
        method: IC方法名。
        min_periods: 最少截面期数。

    Returns:
        IC汇总统计 dict，或 None（数据不足）。
    """
    ics = []
    for dt in sorted(factor_panels.keys()):
        ic = _compute_single_cross_section_ic(
            factor_panels[dt], nav_wide, dt, forward_days, method=method
        )
        if ic is not None:
            ics.append(ic * direction)

    if len(ics) < min_periods:
        return None

    arr = np.array(ics)
    mean_ic = float(arr.mean())
    ic_std = float(arr.std()) if len(arr) > 1 else 1.0
    icir = mean_ic / ic_std if ic_std > 1e-10 else 0.0

    grade = (
        "A" if mean_ic > 0.04 and (arr > 0).mean() > 0.6 else
        "B" if mean_ic > 0.03 else
        "C" if mean_ic > 0.02 else
        "D" if mean_ic > 0.01 else "F"
    )

    # 有效性标记
    warning = _ic_validity_warning(mean_ic, ic_std, len(ics))

    result = {
        "direction": "+" if direction > 0 else "-",
        "mean_ic": round(mean_ic, 6),
        "ic_std": round(ic_std, 6),
        "icir": round(icir, 4),
        "positive_pct": round(float((arr > 0).mean()), 4),
        "n_periods": len(ics),
        "max_ic": round(float(np.max(arr)), 6),
        "min_ic": round(float(np.min(arr)), 6),
        "grade": grade,
    }
    if warning:
        result["warning"] = warning
    return result


# ── 时间序列IC（市场级因子） ──────────────────────────────────────────────────


def compute_ts_ic(
    factor_ts: pd.Series,
    nav_wide: pd.DataFrame,
    forward_days: int = 20,
    method: str = "spearman",
) -> dict | None:
    """时间序列IC：市场级因子值 vs 市场均值收益。

    Args:
        factor_ts: 因子时间序列（index=date）。
        nav_wide: NAV宽表（index=date, columns=fund_code）。
        forward_days: 前瞻天数。
        method: IC方法名。

    Returns:
        IC统计 dict，或 None（数据不足）。
    """
    factor_ts = factor_ts.dropna()
    common_ts = sorted(set(factor_ts.index) & set(nav_wide.index))

    market_rets: list[float] = []
    factor_vals: list[float] = []

    for dt in common_ts:
        if pd.Timestamp(dt) not in nav_wide.index:
            continue
        cur_navs = nav_wide.loc[dt]
        future_dates = nav_wide.index[nav_wide.index > dt]
        if len(future_dates) < forward_days:
            continue
        fwd_navs = nav_wide.loc[future_dates[forward_days - 1]]
        returns = (fwd_navs / cur_navs - 1).dropna()
        if len(returns) > 0:
            market_rets.append(float(returns.mean()))
            factor_vals.append(float(factor_ts.loc[dt]))

    if len(market_rets) < 20:
        return None

    ic = compute_ic(factor_vals, market_rets, method)
    _, pval = spearmanr(factor_vals, market_rets)

    return {
        "mean_ic": round(ic, 6),
        "p_value": round(float(pval) if not np.isnan(pval) else 1.0, 4),
        "n_periods": len(market_rets),
    }


# ── 分regime截面IC ──────────────────────────────────────────────────────────


def compute_panel_ic_by_regime(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    direction: int,
    regimes: pd.DataFrame,
    forward_days: int = 20,
    method: str = "spearman",
    min_periods: int = 20,
) -> dict[str, dict | None]:
    """分regime截面IC：分别计算整体/牛/熊/震荡的IC。

    Args:
        factor_panels: {日期: {基金代码: 因子值}}。
        nav_wide: NAV宽表。
        direction: 因子方向。
        regimes: regime DataFrame (date, regime列)。
        forward_days: 前瞻天数。
        method: IC方法名。
        min_periods: 每个regime最少截面期数（默认20，<20统计不可信）。

    Returns:
        {"all": IC结果, "bull": IC结果, "bear": IC结果, "neutral": IC结果}
    """
    from core.regime import get_regime_mask

    sorted_dates = sorted(factor_panels.keys())

    # 建立 date→regime 映射
    regime_map: dict[pd.Timestamp, str] = {}
    for _, row in regimes.iterrows():
        regime_map[row["date"]] = row["regime"]

    sorted_regime_keys = sorted(regime_map.keys())

    def _lookup_regime(dt: pd.Timestamp) -> str:
        for rk in reversed(sorted_regime_keys):
            if rk <= dt:
                return regime_map[rk]
        return "unknown"

    # 按regime分组收集IC
    regime_ics: dict[str, list[tuple[pd.Timestamp, float]]] = {
        r: [] for r in REGIMES
    }

    for dt in sorted_dates:
        ic = _compute_single_cross_section_ic(
            factor_panels[dt], nav_wide, dt, forward_days, method=method
        )
        if ic is None:
            continue
        ic_val = ic * direction
        regime_ics[REGIME_ALL].append((dt, ic_val))

        r = _lookup_regime(dt)
        if r in (REGIME_BULL, REGIME_BEAR, REGIME_NEUTRAL):
            regime_ics[r].append((dt, ic_val))

    # 汇总
    results: dict[str, dict | None] = {}
    for regime_name, dt_ics in regime_ics.items():
        if len(dt_ics) < min_periods:
            results[regime_name] = None
            continue

        arr = np.array([x[1] for x in dt_ics])
        mean_ic = float(arr.mean())
        ic_std = float(arr.std()) if len(arr) > 1 else 1.0
        icir = mean_ic / ic_std if ic_std > 1e-10 else 0.0

        warning = _ic_validity_warning(mean_ic, ic_std, len(dt_ics))
        entry = {
            "mean_ic": round(mean_ic, 6),
            "icir": round(icir, 4),
            "positive_pct": round(float((arr > 0).mean()), 4),
            "n_periods": len(dt_ics),
            "ic_std": round(ic_std, 6),
        }
        if warning:
            entry["warning"] = warning
        results[regime_name] = entry

    return results


# ── 滚动IC ────────────────────────────────────────────────────────────────────


def compute_rolling_ic(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    direction: int,
    forward_days: int = 20,
    window: int = 12,
    method: str = "spearman",
) -> pd.DataFrame | None:
    """滚动窗口IC分析。

    Args:
        factor_panels: {日期: {基金代码: 因子值}} 截面数据。
        nav_wide: NAV宽表。
        direction: 因子方向。
        forward_days: 前瞻天数。
        window: 滚动窗口大小（截面期数）。
        method: IC方法名。

    Returns:
        DataFrame(date, ic, icir, rolling_mean_ic, rolling_icir)，或 None。
    """
    # 先算每个截面的IC
    dt_ics: list[tuple[pd.Timestamp, float]] = []
    for dt in sorted(factor_panels.keys()):
        ic = _compute_single_cross_section_ic(
            factor_panels[dt], nav_wide, dt, forward_days, method=method
        )
        if ic is not None:
            dt_ics.append((dt, ic * direction))

    if len(dt_ics) < window:
        return None

    rows = []
    for i in range(window, len(dt_ics) + 1):
        window_ics = [x[1] for x in dt_ics[i - window:i]]
        arr = np.array(window_ics)
        rows.append({
            "date": dt_ics[i - 1][0],
            "ic": dt_ics[i - 1][1],
            "rolling_mean_ic": round(float(arr.mean()), 6),
            "rolling_icir": round(float(arr.mean() / arr.std()), 4) if arr.std() > 1e-10 else 0.0,
            "positive_pct": round(float((arr > 0).mean()), 4),
        })

    return pd.DataFrame(rows)


# ── 多方法IC对比 ────────────────────────────────────────────────────────────


def compute_cross_section_ic_multi(
    factor_values: dict[str, float],
    nav_wide: pd.DataFrame,
    dt: pd.Timestamp,
    forward_days: int,
    min_obs: int = 30,
) -> dict[str, float] | None:
    """单截面，用全部5种方法分别算IC。"""
    if pd.Timestamp(dt) not in nav_wide.index:
        return None
    cur = nav_wide.loc[dt]
    future_dates = nav_wide.index[nav_wide.index > dt]
    if len(future_dates) < forward_days:
        return None
    fwd_dt = future_dates[forward_days - 1]
    fwd = nav_wide.loc[fwd_dt]
    common = [c for c in factor_values
              if c in nav_wide.columns
              and pd.notna(fwd.get(c)) and pd.notna(cur.get(c))
              and cur[c] > 0 and pd.notna(factor_values[c])]
    if len(common) < min_obs:
        return None

    vals = np.array([factor_values[c] for c in common])
    rets = np.array([fwd[c] / cur[c] - 1 for c in common])

    if np.std(vals) < 1e-10 or np.std(rets) < 1e-10:
        return None

    results = {}
    for lib_name, ic_func in IC_METHODS.items():
        try:
            results[lib_name] = ic_func(vals, rets)
        except Exception:
            results[lib_name] = 0.0
    return results


def compute_panel_ic_multi(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    direction: int,
    forward_days: int = 20,
    min_periods: int = 3,
    return_series: bool = False,
) -> dict[str, dict | None]:
    """截面IC，用全部5种方法分别算。

    Returns:
        {方法名: IC统计dict} 或 {方法名: None}
        当 return_series=True 时，每个 dict 额外含 "ic_series": [float, ...]
    """
    method_ics: dict[str, list[float]] = {m: [] for m in IC_METHODS}

    for dt in sorted(factor_panels.keys()):
        ic_dict = compute_cross_section_ic_multi(
            factor_panels[dt], nav_wide, dt, forward_days
        )
        if ic_dict is None:
            continue
        for method_name, ic_val in ic_dict.items():
            method_ics[method_name].append(ic_val * direction)

    results: dict[str, dict | None] = {}
    for method_name, ics in method_ics.items():
        if len(ics) < min_periods:
            results[method_name] = None
            continue
        arr = np.array(ics)
        mean_ic = float(arr.mean())
        ic_std = float(arr.std()) if len(arr) > 1 else 1.0
        entry: dict = {
            "mean_ic": round(mean_ic, 6),
            "icir": round(mean_ic / ic_std, 4) if ic_std > 1e-10 else 0.0,
            "positive_pct": round(float((arr > 0).mean()), 4),
            "n_periods": len(ics),
        }
        if return_series:
            entry["ic_series"] = [round(float(x), 6) for x in ics]
        results[method_name] = entry

    return results


# ── Walk-forward IC（滚动窗口样本外验证） ─────────────────────────────────────


def compute_walkforward_from_series(
    ic_series: list[float],
    min_train: int = 24,
) -> dict:
    """Walk-forward IC：从预计算的IC序列做滚动窗口样本外验证。

    Args:
        ic_series: 按时间顺序的截面IC值列表。
        min_train: 最少训练期数。

    Returns:
        {
            "is_ic": float,
            "is_icir": float,
            "oos_ic": float,
            "oos_icir": float,
            "oos_decay": float,
            "n_windows": int,
            "oos_series": [{"oos_ic": float, "is_ic": float}, ...]
        }
        数据不足时返回空dict。
    """
    if len(ic_series) < min_train + 10:
        return {}

    ics = [x for x in ic_series if np.isfinite(x)]
    if len(ics) < min_train + 10:
        return {}

    oos_series: list[dict] = []
    is_ics_all: list[float] = []
    running: list[float] = ics[:min_train]

    for t in range(min_train, len(ics) - 1):
        is_ic = float(np.mean(running))
        oos_ic = ics[t + 1]
        oos_series.append({
            "oos_ic": round(oos_ic, 6),
            "is_ic": round(is_ic, 6),
        })
        is_ics_all.append(is_ic)
        running.append(ics[t])

    if not oos_series:
        return {}

    oos_arr = np.array([x["oos_ic"] for x in oos_series])
    is_arr = np.array(is_ics_all)

    mean_oos = float(oos_arr.mean())
    mean_is = float(is_arr.mean())
    oos_std = float(oos_arr.std()) if len(oos_arr) > 1 else 1.0
    is_std = float(is_arr.std()) if len(is_arr) > 1 else 1.0

    decay = (mean_is - mean_oos) / max(abs(mean_is), 1e-8)

    return {
        "is_ic": round(mean_is, 6),
        "is_icir": round(mean_is / max(is_std, 1e-8), 4),
        "oos_ic": round(mean_oos, 6),
        "oos_icir": round(mean_oos / max(oos_std, 1e-8), 4),
        "oos_decay": round(decay, 4),
        "n_windows": len(oos_series),
        "oos_series": oos_series,
    }


def compute_panel_ic_walkforward(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    direction: int,
    forward_days: int = 20,
    min_train: int = 24,
    method: str = "spearman",
) -> dict:
    """Walk-forward IC：从面板数据完整计算。

    优先用 compute_walkforward_from_series + 已有IC序列，避免重复截面计算。
    """
    sorted_dates = sorted(factor_panels.keys())
    if len(sorted_dates) < min_train + 1:
        return {}

    ic_list: list[float] = []
    for dt in sorted_dates:
        try:
            ic_dict = compute_cross_section_ic_multi(
                factor_panels[dt], nav_wide, dt, forward_days
            )
            if ic_dict and method in ic_dict:
                ic_list.append(float(ic_dict[method] * direction))
            else:
                ic_list.append(np.nan)
        except Exception as e:
            log.debug("walk-forward截面IC失败 dt=%s: %s", dt, e)
            ic_list.append(np.nan)

    return compute_walkforward_from_series(ic_list, min_train)


# ── 多期前瞻IC（alphalens风格） ───────────────────────────────────────────────


def _cross_section_with_returns(
    factor_values: dict[str, float],
    nav_wide: pd.DataFrame,
    dt: pd.Timestamp,
    forward_days: int,
    min_obs: int = 30,
) -> tuple[np.ndarray, np.ndarray, list[str]] | None:
    """单截面因子值 + 前瞻收益率（内部共用）。"""
    if pd.Timestamp(dt) not in nav_wide.index:
        return None
    cur = nav_wide.loc[dt]
    future_dates = nav_wide.index[nav_wide.index > dt]
    if len(future_dates) < forward_days:
        return None
    fwd_dt = future_dates[forward_days - 1]
    fwd = nav_wide.loc[fwd_dt]

    common = [
        c for c in factor_values
        if c in nav_wide.columns
        and pd.notna(fwd.get(c)) and pd.notna(cur.get(c))
        and cur[c] > 0 and pd.notna(factor_values[c])
    ]
    if len(common) < min_obs:
        return None

    vals = np.array([factor_values[c] for c in common])
    rets = np.array([fwd[c] / cur[c] - 1 for c in common])

    if np.std(vals) < 1e-10:
        return None

    return vals, rets, common


def compute_panel_ic_multi_period(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    direction: int,
    periods: list[int] | None = None,
    method: str = "spearman",
    min_periods: int = 12,
) -> dict[int, dict | None]:
    """多期前瞻截面IC（alphalens风格）。

    Args:
        factor_panels: {日期: {基金代码: 因子值}}。
        nav_wide: NAV宽表。
        direction: 因子方向。
        periods: 前瞻天数列表，默认[1, 5, 20]。
        method: IC方法名。
        min_periods: 最少截面期数。

    Returns:
        {前瞻天数: IC统计dict} 或 {前瞻天数: None}
    """
    if periods is None:
        periods = [1, 5, 20]

    results: dict[int, dict | None] = {}
    for fwd in periods:
        ics = []
        for dt in sorted(factor_panels.keys()):
            out = _cross_section_with_returns(
                factor_panels[dt], nav_wide, dt, fwd
            )
            if out is None:
                continue
            vals, rets, _ = out
            ic = compute_ic(vals, rets, method) * direction
            ics.append(ic)

        if len(ics) < min_periods:
            results[fwd] = None
            continue

        arr = np.array(ics)
        mean_ic = float(arr.mean())
        ic_std = float(arr.std()) if len(arr) > 1 else 1.0
        pval = 1.0
        # 用t检验算p值
        if ic_std > 1e-10 and len(arr) > 1:
            t_stat = abs(mean_ic) / (ic_std / np.sqrt(len(arr)))
            from scipy.stats import t as t_dist
            pval = 2 * (1 - t_dist.cdf(t_stat, df=len(arr) - 1))
        else:
            pval = 1.0

        results[fwd] = {
            "direction": "+" if direction > 0 else "-",
            "mean_ic": round(mean_ic, 6),
            "ic_std": round(ic_std, 6),
            "icir": round(mean_ic / ic_std, 4) if ic_std > 1e-10 else 0.0,
            "positive_pct": round(float((arr > 0).mean()), 4),
            "n_periods": len(ics),
            "p_value": round(float(pval), 4),
            "significant": "***" if pval < 0.001 else "**" if pval < 0.01 else "*" if pval < 0.05 else "",
        }

    return results


# ── 分位收益分析（alphalens风格） ─────────────────────────────────────────────


def compute_quantile_returns(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    direction: int,
    forward_days: int = 20,
    quantiles: int = 5,
    min_obs: int = 30,
) -> dict | None:
    """分位收益分析：按因子值分Q1-Q5，计算各分位平均收益 + 多空收益。

    Args:
        factor_panels: {日期: {基金代码: 因子值}}。
        nav_wide: NAV宽表。
        direction: 因子方向（用于排序）。
        forward_days: 前瞻天数。
        quantiles: 分位数（默认5）。
        min_obs: 每截面最少观测数。

    Returns:
        {
            "quantile_returns": {q: [per_period_returns]},
            "mean_by_quantile": {q: float},
            "long_short": float,           # Q_max - Q_min
            "monotonicity": float,          # 分位收益单调性 [-1, 1]
            "n_periods": int,
        }
        或 None
    """
    # 每截面每个分位的收益
    period_q_returns: dict[int, list[float]] = {q: [] for q in range(1, quantiles + 1)}

    for dt in sorted(factor_panels.keys()):
        out = _cross_section_with_returns(
            factor_panels[dt], nav_wide, dt, forward_days, min_obs
        )
        if out is None:
            continue
        vals, rets, _ = out
        vals = vals * direction  # 方向校正

        # 按因子值分位
        try:
            q_labels = pd.qcut(vals, quantiles, labels=False, duplicates="drop") + 1
        except ValueError:
            continue

        for q in range(1, quantiles + 1):
            mask = q_labels == q
            if mask.any():
                period_q_returns[q].append(float(rets[mask].mean()))

    total_periods = len(next(iter(period_q_returns.values()), []))
    if total_periods < 12:
        return None

    mean_by_q = {q: round(float(np.mean(v)), 6) if v else 0.0
                 for q, v in period_q_returns.items()}

    # 多空收益 = 最高分位 - 最低分位
    q_max = max(mean_by_q, key=mean_by_q.get)
    q_min = min(mean_by_q, key=mean_by_q.get)
    long_short = round(mean_by_q[q_max] - mean_by_q[q_min], 6)

    # 单调性：Spearman相关（分位号 vs 平均收益）
    q_vals = list(mean_by_q.keys())
    q_means = [mean_by_q[q] for q in q_vals]
    if len(q_vals) >= 3 and np.std(q_means) > 1e-10:
        mono_corr, _ = spearmanr(q_vals, q_means)
        monotonicity = round(float(mono_corr), 4)
    else:
        monotonicity = 0.0

    return {
        "quantile_returns": {q: [round(r, 6) for r in v] for q, v in period_q_returns.items()},
        "mean_by_quantile": mean_by_q,
        "long_short": long_short,
        "monotonicity": monotonicity,
        "n_periods": total_periods,
    }


# ── 分组IC ──────────────────────────────────────────────────────────────────


def compute_group_ic(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    groupby: pd.Series,
    direction: int,
    forward_days: int = 20,
    method: str = "spearman",
    min_periods: int = 8,
    min_obs_per_group: int = 10,
) -> dict[str, dict | None] | None:
    """分组IC：按基金类型/行业分组计算IC。

    Args:
        factor_panels: {日期: {基金代码: 因子值}}。
        nav_wide: NAV宽表。
        groupby: Series(index=基金代码, value=分组标签)。
        direction: 因子方向。
        forward_days: 前瞻天数。
        method: IC方法名。
        min_periods: 最少截面期数。
        min_obs_per_group: 每组最少观测数。

    Returns:
        {分组名: IC统计dict} 或 None
    """
    groups = sorted(groupby.dropna().unique())
    if not groups:
        return None

    group_ics: dict[str, list[float]] = {g: [] for g in groups}

    for dt in sorted(factor_panels.keys()):
        if pd.Timestamp(dt) not in nav_wide.index:
            continue
        cur = nav_wide.loc[dt]
        future_dates = nav_wide.index[nav_wide.index > dt]
        if len(future_dates) < forward_days:
            continue
        fwd_dt = future_dates[forward_days - 1]
        fwd = nav_wide.loc[fwd_dt]

        # 按分组计算
        for g in groups:
            group_codes = set(groupby[groupby == g].index)
            common = [
                c for c in factor_panels[dt]
                if c in group_codes
                and c in nav_wide.columns
                and pd.notna(fwd.get(c)) and pd.notna(cur.get(c))
                and cur[c] > 0 and pd.notna(factor_panels[dt][c])
            ]
            if len(common) < min_obs_per_group:
                continue

            vals = np.array([factor_panels[dt][c] for c in common])
            rets = np.array([fwd[c] / cur[c] - 1 for c in common])
            if np.std(vals) < 1e-10 or np.std(rets) < 1e-10:
                continue

            ic = compute_ic(vals, rets, method) * direction
            group_ics[g].append(ic)

    results: dict[str, dict | None] = {}
    for g in groups:
        ics = group_ics[g]
        if len(ics) < min_periods:
            results[g] = None
            continue
        arr = np.array(ics)
        mean_ic = float(arr.mean())
        ic_std = float(arr.std()) if len(arr) > 1 else 1.0
        results[g] = {
            "mean_ic": round(mean_ic, 6),
            "icir": round(mean_ic / ic_std, 4) if ic_std > 1e-10 else 0.0,
            "positive_pct": round(float((arr > 0).mean()), 4),
            "n_periods": len(ics),
        }

    return results


# ── 综合评价（alphalens风格全维度） ──────────────────────────────────────────


def compute_factor_eval(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    direction: int,
    groupby: pd.Series | None = None,
    periods: list[int] | None = None,
    forward_days: int = 20,
    quantiles: int = 5,
    method: str = "spearman",
) -> dict:
    """综合因子评价：IC + 多期IC + 分位收益 + 分组IC。

    一站式函数，返回 alphalens 风格的全维度评价结果。
    各子模块可单独调用，此函数仅为便捷入口。

    Args:
        factor_panels: {日期: {基金代码: 因子值}}。
        nav_wide: NAV宽表。
        direction: 因子方向。
        groupby: 基金分组（可选）。
        periods: 多期前瞻列表（可选，默认[1,5,20]）。
        forward_days: 主前瞻天数。
        quantiles: 分位数。
        method: IC方法名。

    Returns:
        {
            "ic": dict,                    # 主IC统计
            "multi_period_ic": dict,       # 多期IC
            "quantile_returns": dict,      # 分位收益
            "group_ic": dict | None,       # 分组IC
        }
    """
    # 主IC
    ic_result = compute_panel_ic(
        factor_panels, nav_wide, direction, forward_days, method
    )

    # 多期IC
    multi = compute_panel_ic_multi_period(
        factor_panels, nav_wide, direction, periods, method
    )

    # 分位收益
    qr = compute_quantile_returns(
        factor_panels, nav_wide, direction, forward_days, quantiles
    )

    # 分组IC
    gi = None
    if groupby is not None:
        gi = compute_group_ic(
            factor_panels, nav_wide, groupby, direction, forward_days, method
        )

    return {
        "ic": ic_result,
        "multi_period_ic": multi,
        "quantile_returns": qr,
        "group_ic": gi,
    }


# ── 因子面板构建 ─────────────────────────────────────────────────────────────


def build_nav_factor_panels(
    nav_data: dict[str, pd.DataFrame],
    monthly_dates: list[pd.Timestamp],
    min_nav: int = 252,
    callback: callable = None,
) -> tuple[dict[str, dict[pd.Timestamp, dict[str, float]]], dict[str, int]]:
    """构建NAV因子面板（30因子 + 8自定义因子）— 向量化版本。

    优化:
    1. 预计算 NAV 矩阵 + max/dd，每月只切片不重算
    2. 每月因子在所有基金上并行计算（numpy 向量化）
    3. Hurst 用 DFA O(n) 替代 R/S O(n²)
    4. 动量类因子一次算完4个周期

    Returns:
        (all_panels, direction_map)
    """
    from core.factor_utils import (
        ALL_FACTOR_DIRECTION, compute_composite_factors, compute_nav_factors,
        _compute_nav_factors_vectorized, _hurst_dfa,
    )
    from scripts.custom_factors import compute_custom_factors

    nav_factor_names = list(compute_nav_factors(np.ones(300)).keys())
    custom_factor_names = [
        "nav_dd_recovery", "nav_tail_adj_return", "nav_updown_capture",
        "nav_dd_pattern", "nav_consistency", "nav_calmar_2y",
        "nav_recovery_days", "nav_skewness",
    ]
    composite_factor_names = list(compute_composite_factors({k: 0.0 for k in nav_factor_names}).keys())

    all_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {
        f: {} for f in nav_factor_names + custom_factor_names + composite_factor_names
    }

    # ── 预计算 NAV 矩阵（一次性构建，避免每月每基金重复加载） ──
    fund_codes = sorted(nav_data.keys())
    code_to_idx = {c: i for i, c in enumerate(fund_codes)}
    all_nav_dates = sorted(set().union(*(set(df["date"]) for df in nav_data.values())))
    nav_wide = pd.DataFrame(
        {c: df.set_index("date")["nav"] for c, df in nav_data.items()},
        index=all_nav_dates,
    ).sort_index().ffill()
    nav_dates = nav_wide.index.values
    nav_matrix = nav_wide.values.astype(np.float64)  # (T, F)
    T, F = nav_matrix.shape

    # ── Hurst 预计算（DFA O(n) 替代 R/S O(n²)，~80% 时间节省） ──
    cb = callback or (lambda m: None)
    cb(f"NAV 矩阵: {F} 基金, {T} 天, {len(monthly_dates)} 月截面")
    cb(f"预计算 Hurst 指数 ({F} 基金)...")
    hurst_cache = np.full(F, 0.5)
    for i, code in enumerate(fund_codes):
        full_arr = nav_data[code]["nav"].values.astype(float)
        if len(full_arr) >= min_nav:
            dr_full = np.diff(full_arr) / np.clip(full_arr[:-1], 1e-10, None)
            hurst_cache[i] = _hurst_dfa(dr_full)

    # ── 预计算 max/dd 矩阵（NaN-safe：NaN 行保持 NaN） ──
    nav_max_raw = np.maximum.accumulate(np.where(np.isnan(nav_matrix), -np.inf, nav_matrix), axis=0)
    nav_max = np.where(np.isnan(nav_matrix), np.nan, nav_max_raw)
    dd_matrix = np.where(np.isnan(nav_matrix), np.nan,
                         (nav_matrix - nav_max) / np.clip(nav_max, 1e-10, None))

    # ── 逐月向量化计算 ──
    n_months = len(monthly_dates)
    for mi, dt in enumerate(monthly_dates):
        month_mask = nav_dates <= dt
        as_of = int(month_mask.sum()) - 1
        if as_of + 1 < min_nav:
            continue

        nav_arr = nav_matrix[:as_of + 1]      # (t, F)
        dd_arr = dd_matrix[:as_of + 1]        # (t, F)

        # 向量化计算所有基金的30个因子
        v_factors = _compute_nav_factors_vectorized(nav_arr, dd_arr, hurst_cache)

        # 写入面板
        for fname, vals in v_factors.items():
            if fname not in all_panels:
                continue
            panel_dt = all_panels[fname].setdefault(dt, {})
            for j, code in enumerate(fund_codes):
                v = vals[j]
                if np.isfinite(v):
                    panel_dt[code] = float(v)

        # 二阶组合因子（逐基金，很快）
        for j, code in enumerate(fund_codes):
            fdict = {k: v[j] for k, v in v_factors.items()}
            composites = compute_composite_factors(fdict)
            for fname, val in composites.items():
                if fname in all_panels and np.isfinite(val):
                    all_panels[fname].setdefault(dt, {})[code] = float(val)

        # 自定义因子（逐基金，无法向量化）
        for code, df in nav_data.items():
            mask = df["date"] <= dt
            if mask.sum() < min_nav:
                continue
            try:
                sub_df = df[mask].copy()
                cfactors = compute_custom_factors(sub_df, dt)
                for fname, val in cfactors.items():
                    if fname in all_panels:
                        all_panels[fname].setdefault(dt, {})[code] = val
            except Exception as e:
                log.debug("因子计算失败 %s@%s: %s", code, dt, e)

        cb(f"  月截面 {mi+1}/{n_months} {str(dt)[:10]} 完成 ({len(fund_codes)} 基金)")

    direction_map = {k: v for k, v in ALL_FACTOR_DIRECTION.items() if k in all_panels}
    return all_panels, direction_map


def build_monthly_dates(nav_wide: pd.DataFrame, min_nav: int = 252) -> list[pd.Timestamp]:
    """从NAV宽表构建月末日期列表。"""
    dates = nav_wide.index
    monthly = dates.to_period("M").unique()
    monthly_dates: list[pd.Timestamp] = []
    for period in monthly:
        mask = dates.to_period("M") == period
        if mask.any():
            monthly_dates.append(dates[mask][-1])
    start = nav_wide.index[min(min_nav, len(nav_wide) - 1)]
    return [d for d in monthly_dates if d >= start]
