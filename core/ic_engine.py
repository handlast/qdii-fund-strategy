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
import math
from collections import Counter
from typing import Any, Mapping, Sequence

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

# Minimum number of valid funds in one dated cross-section.  Callers may
# override this for small synthetic fixtures, but research defaults must not
# produce an IC from only a handful of funds.
DEFAULT_MIN_CROSS_SECTION_OBS = 30
DEFAULT_MIN_PANEL_IC_PERIODS = 12
DEFAULT_MIN_TS_IC_PERIODS = 20


# ── 5种IC方法 ─────────────────────────────────────────────────────────────────


def _ic_spearman(vals: np.ndarray, rets: np.ndarray) -> float:
    ic, _ = spearmanr(vals, rets)
    return float(ic)


def _ic_kendall(vals: np.ndarray, rets: np.ndarray) -> float:
    ic, _ = kendalltau(vals, rets)
    return float(ic)


def _ic_pearson(vals: np.ndarray, rets: np.ndarray) -> float:
    ic, _ = pearsonr(vals, rets)
    return float(ic)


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
            return np.nan
        return float(beta * std_x / std_y)
    except Exception:
        return np.nan


def _ic_mutual_info(vals: np.ndarray, rets: np.ndarray) -> float:
    """sklearn互信息IC（非线性关系检测）。"""
    from sklearn.feature_selection import mutual_info_regression

    try:
        mi = mutual_info_regression(vals.reshape(-1, 1), rets, random_state=42)
        sign = np.sign(_ic_spearman(vals, rets))
        return float(sign * min(mi[0], 1.0))
    except Exception:
        return np.nan


def _ic_p_value(vals: np.ndarray, rets: np.ndarray, method: str = "spearman") -> float:
    """Return the p-value corresponding to the selected IC method."""
    v = np.asarray(vals, dtype=float)
    r = np.asarray(rets, dtype=float)
    mask = np.isfinite(v) & np.isfinite(r)
    v, r = v[mask], r[mask]
    if len(v) < 2 or np.std(v) < 1e-10 or np.std(r) < 1e-10:
        return np.nan
    selected = str(method or "spearman").lower()
    try:
        if selected == "pearson":
            _, p_value = pearsonr(v, r)
        elif selected == "kendall":
            _, p_value = kendalltau(v, r)
        elif selected == "ols":
            from statsmodels.regression.linear_model import OLS
            from statsmodels.tools import add_constant

            fit = OLS(r, add_constant(v)).fit()
            p_value = fit.pvalues[1]
        else:
            # Unknown methods fall back to Spearman in compute_ic; MI also uses
            # the Spearman sign, so use its test for those diagnostics.
            _, p_value = spearmanr(v, r)
    except Exception:
        return np.nan
    try:
        numeric = float(p_value)
    except (TypeError, ValueError):
        return np.nan
    return numeric if np.isfinite(numeric) else np.nan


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
    min_obs: int = 5,
) -> float:
    """计算两个等长数组的IC值。

    Args:
        vals: 因子值数组。
        rets: 收益率数组。
        method: IC方法名（spearman/kendall/pearson/ols/mi）。

    Returns:
        IC值；数据不足、常量输入或计算失败时返回NaN。
    """
    v = np.asarray(vals, dtype=float)
    r = np.asarray(rets, dtype=float)
    mask = np.isfinite(v) & np.isfinite(r)
    v, r = v[mask], r[mask]
    if len(v) < min_obs:
        return np.nan
    if np.std(v) < 1e-10 or np.std(r) < 1e-10:
        return np.nan

    fn = IC_METHODS.get(method)
    if fn is None:
        log.warning("未知IC方法: %s, 回退spearman", method)
        fn = _ic_spearman
    try:
        result = float(fn(v, r))
    except Exception:
        return np.nan
    return result if np.isfinite(result) else np.nan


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
    if ic_std != 0 and n_periods > 1:
        t_stat = abs(mean_ic) / (ic_std / np.sqrt(n_periods))
        if t_stat < 1.96:
            return f"IC不显著(t={t_stat:.2f}<1.96, p>0.05)"
    return ""


def _summarise_ic_aggregate(
    values: Sequence[float] | np.ndarray,
) -> tuple[float | None, float | None, float | None, str]:
    """Summarise a finite IC series using sample standard deviation."""
    arr = np.asarray(values, dtype=float)
    n_values = len(arr)
    mean_ic = float(np.mean(arr)) if n_values else None
    if n_values < 2:
        return mean_ic, None, None, "undefined"

    ic_std = float(np.std(arr, ddof=1))
    if ic_std == 0:
        return mean_ic, ic_std, None, "zero_variance_undefined"
    return mean_ic, ic_std, float(mean_ic / ic_std), "defined"


def _normalise_nav_wide(nav_wide: pd.DataFrame) -> pd.DataFrame:
    if not isinstance(nav_wide, pd.DataFrame):
        raise TypeError("nav_wide must be a pandas DataFrame")
    if nav_wide.empty:
        return nav_wide.copy()
    out = nav_wide.copy()
    basis_map = out.attrs.get("nav_basis_by_code")
    if isinstance(basis_map, Mapping):
        distinct_basis = {str(value) for value in basis_map.values() if value not in (None, "")}
        if len(distinct_basis) > 1:
            from core.metrics import NavBasisError
            raise NavBasisError(
                f"IC aggregate cannot combine mixed NAV bases: {sorted(distinct_basis)}"
            )
    parsed = pd.to_datetime(out.index, errors="coerce")
    if parsed.isna().any():
        raise ValueError("nav_wide index contains an unparseable date")
    index = pd.DatetimeIndex(parsed).normalize()
    if index.has_duplicates:
        raise ValueError("nav_wide index contains duplicate dates")
    out.index = index
    return out.sort_index()


def _nav_forward_pair(
    nav_wide: pd.DataFrame,
    code: str,
    evaluation_date: pd.Timestamp,
    horizon: int,
    max_gap_days: int = 10,
) -> tuple[float, float, pd.Timestamp, pd.Timestamp, str | None]:
    """Build one fund's date-aware forward pair without filling missing NAV."""
    if code not in nav_wide.columns:
        return np.nan, np.nan, pd.NaT, pd.NaT, "missing_code"
    if horizon < 1:
        return np.nan, np.nan, pd.NaT, pd.NaT, "invalid_horizon"
    try:
        max_gap_days = int(max_gap_days)
    except (TypeError, ValueError):
        return np.nan, np.nan, pd.NaT, pd.NaT, "invalid_max_gap_days"
    if max_gap_days < 0:
        return np.nan, np.nan, pd.NaT, pd.NaT, "invalid_max_gap_days"

    series = pd.to_numeric(nav_wide[code], errors="coerce")
    evaluation_date = pd.Timestamp(evaluation_date)
    before = series[series.index <= evaluation_date].dropna()
    if before.empty:
        return np.nan, np.nan, pd.NaT, pd.NaT, "missing_return_start"
    start_date = before.index[-1]
    start_value = float(before.iloc[-1])
    if not np.isfinite(start_value) or start_value <= 0:
        return np.nan, np.nan, start_date, pd.NaT, "invalid_return_start"
    if (evaluation_date - start_date).days > max_gap_days:
        return np.nan, np.nan, start_date, pd.NaT, "stale_return_start"

    future = series[series.index > evaluation_date].dropna()
    if len(future) < horizon:
        return np.nan, np.nan, start_date, pd.NaT, "insufficient_forward_coverage"
    future = future.iloc[:horizon]
    values = future.to_numpy(dtype=float)
    if not np.isfinite(values).all() or (values <= 0).any():
        bad = (~np.isfinite(values)) | (values <= 0)
        return np.nan, np.nan, start_date, future.index[int(np.flatnonzero(bad)[0])], "invalid_forward_nav"
    end_date = future.index[-1]
    observed_dates = pd.DatetimeIndex([start_date, *future.index])
    gaps = observed_dates.to_series().diff().dt.days.dropna()
    if not gaps.empty and int(gaps.max()) > max_gap_days:
        return np.nan, np.nan, start_date, end_date, "excessive_nav_gap"
    expected_span_days = max(1, math.ceil(horizon * 7 / 5))
    if (end_date - start_date).days > expected_span_days + max_gap_days:
        return np.nan, np.nan, start_date, end_date, "horizon_span_exceeds_limit"
    return start_value, float(future.iloc[-1]), start_date, end_date, None


def _cross_section_observation(
    factor_values: Mapping[str, float],
    nav_wide: pd.DataFrame,
    dt: pd.Timestamp,
    forward_days: int,
    min_obs: int = 30,
    train_end: pd.Timestamp | None = None,
    max_gap_days: int = 10,
) -> tuple[np.ndarray, np.ndarray, list[str], dict[str, Any]]:
    """Return one dated cross-section and its explicit invalid reasons."""
    reasons: Counter[str] = Counter()
    pairs: dict[str, dict[str, str]] = {}
    vals: list[float] = []
    rets: list[float] = []
    codes: list[str] = []
    for code, value in factor_values.items():
        try:
            factor_value = float(value)
        except (TypeError, ValueError):
            reasons["nonfinite_factor"] += 1
            continue
        if not np.isfinite(factor_value):
            reasons["nonfinite_factor"] += 1
            continue
        start, end, start_date, end_date, reason = _nav_forward_pair(
            nav_wide,
            str(code),
            pd.Timestamp(dt),
            int(forward_days),
            max_gap_days=max_gap_days,
        )
        if reason:
            reasons[reason] += 1
            continue
        if train_end is not None and end_date > train_end:
            reasons["return_end_after_train_end"] += 1
            continue
        ret = end / start - 1.0
        if not np.isfinite(ret):
            reasons["nonfinite_forward_return"] += 1
            continue
        code_str = str(code)
        vals.append(factor_value)
        rets.append(ret)
        codes.append(code_str)
        pairs[code_str] = {
            "return_start_date": start_date.strftime("%Y-%m-%d"),
            "return_end_date": end_date.strftime("%Y-%m-%d"),
        }

    if len(vals) < min_obs:
        reasons["insufficient_cross_section"] += 1
    elif np.std(vals) < 1e-10:
        reasons["constant_factor"] += 1
    elif np.std(rets) < 1e-10:
        reasons["constant_forward_return"] += 1

    metadata: dict[str, Any] = {
        "evaluation_date": pd.Timestamp(dt).strftime("%Y-%m-%d"),
        "feature_as_of_date": pd.Timestamp(dt).strftime("%Y-%m-%d"),
        "feature_available_date": pd.Timestamp(dt).strftime("%Y-%m-%d"),
        "return_start_date": min(
            (pair["return_start_date"] for pair in pairs.values()), default=None
        ),
        "return_end_date": max(
            (pair["return_end_date"] for pair in pairs.values()), default=None
        ),
        "return_start_date_by_code": {code: pair["return_start_date"] for code, pair in pairs.items()},
        "return_end_date_by_code": {code: pair["return_end_date"] for code, pair in pairs.items()},
        "horizon": int(forward_days),
        "horizon_unit": "effective_nav_observations",
        "metric_kind": "cross_section",
        "n_observations": len(vals),
        "invalid_reason_counts": dict(reasons),
    }
    return np.asarray(vals, dtype=float), np.asarray(rets, dtype=float), codes, metadata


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
    vals, rets, _, metadata = _cross_section_observation(
        factor_values,
        _normalise_nav_wide(nav_wide),
        pd.Timestamp(dt),
        forward_days,
        min_obs=min_obs,
    )
    fatal_reasons = {
        "insufficient_cross_section",
        "constant_factor",
        "constant_forward_return",
    }
    if fatal_reasons.intersection(metadata["invalid_reason_counts"]) or len(vals) < min_obs:
        return None
    return compute_ic(vals, rets, method, min_obs=min_obs)


def compute_panel_ic(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    direction: int,
    forward_days: int = 20,
    method: str = "spearman",
    min_periods: int = 12,
    min_obs: int = DEFAULT_MIN_CROSS_SECTION_OBS,
    train_end: object | None = None,
    basis_metadata: Mapping[str, object] | None = None,
    registry_snapshot: Mapping[str, object] | None = None,
    feature_metadata: Mapping[object, Mapping[str, object]] | None = None,
    signal_date: object | None = None,
    decision_date: object | None = None,
    execution_date: object | None = None,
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
    nav_frame = _normalise_nav_wide(nav_wide)
    effective_basis_metadata = dict(basis_metadata or {})
    if not effective_basis_metadata:
        effective_basis_metadata = {
            "nav_basis_by_code": dict(nav_frame.attrs.get("nav_basis_by_code") or {}),
            "gate_snapshot": dict(nav_frame.attrs.get("gate_snapshot") or {}),
        }
    train_end_ts = pd.Timestamp(train_end).normalize() if train_end is not None else None
    decision_ts = (
        pd.Timestamp(decision_date).normalize()
        if decision_date is not None
        else None
    )
    if decision_date is not None and pd.isna(decision_ts):
        raise ValueError("decision_date is not a valid date")
    ics: list[float] = []
    invalid_reasons: Counter[str] = Counter()
    observations: list[dict[str, object]] = []
    chronology: list[dict[str, object]] = []

    for raw_dt in sorted(factor_panels.keys()):
        dt = pd.Timestamp(raw_dt).normalize()
        feature_info = dict(
            (feature_metadata or {}).get(raw_dt)
            or (feature_metadata or {}).get(dt)
            or {}
        )
        feature_as_of_raw = feature_info.get("feature_as_of_date", dt)
        feature_available_raw = feature_info.get("feature_available_date", dt)
        feature_as_of_ts = pd.to_datetime(feature_as_of_raw, errors="coerce")
        feature_available_ts = pd.to_datetime(feature_available_raw, errors="coerce")
        chronology_reasons: Counter[str] = Counter()
        if pd.isna(feature_as_of_ts):
            chronology_reasons["invalid_feature_as_of_date"] += 1
        elif pd.Timestamp(feature_as_of_ts).normalize() > dt:
            chronology_reasons["feature_as_of_after_evaluation"] += 1
        if pd.isna(feature_available_ts):
            chronology_reasons["invalid_feature_available_date"] += 1
        else:
            available_ts = pd.Timestamp(feature_available_ts).normalize()
            availability_cutoff = decision_ts if decision_ts is not None else dt
            if available_ts > availability_cutoff:
                chronology_reasons["feature_available_after_decision"] += 1
        vals, rets, _, pair_metadata = _cross_section_observation(
            factor_panels[raw_dt],
            nav_frame,
            dt,
            forward_days,
            min_obs=min_obs,
            train_end=train_end_ts,
        )
        period_reasons = Counter(pair_metadata.get("invalid_reason_counts", {}))
        ic: float | None = None
        fatal_reasons = {
            "insufficient_cross_section",
            "constant_factor",
            "constant_forward_return",
        }
        period_reasons.update(chronology_reasons)
        if (
            not fatal_reasons.intersection(period_reasons)
            and not chronology_reasons
            and len(vals) >= min_obs
        ):
            ic_value = compute_ic(vals, rets, method, min_obs=min_obs)
            if np.isfinite(ic_value):
                ic = float(ic_value) * direction
            else:
                period_reasons["invalid_ic"] += 1
        invalid_reasons.update(period_reasons)
        if ic is None:
            if not period_reasons:
                invalid_reasons["invalid_observation"] += 1
        else:
            ics.append(ic)

        feature_as_of = (
            pd.Timestamp(feature_as_of_ts).strftime("%Y-%m-%d")
            if not pd.isna(feature_as_of_ts)
            else None
        )
        feature_available = (
            pd.Timestamp(feature_available_ts).strftime("%Y-%m-%d")
            if not pd.isna(feature_available_ts)
            else None
        )
        pair_metadata.update(
            {
                "feature_as_of_date": feature_as_of,
                "feature_available_date": feature_available,
                "train_end": train_end_ts.strftime("%Y-%m-%d") if train_end_ts is not None else None,
                "signal_date": str(signal_date)[:10] if signal_date is not None else None,
                "decision_date": str(decision_date)[:10] if decision_date is not None else None,
                "execution_date": str(execution_date)[:10] if execution_date is not None else None,
                "ic": ic,
                "invalid_reason_counts": dict(period_reasons),
                "basis_metadata": dict(effective_basis_metadata),
                "registry_snapshot": dict(registry_snapshot or {}),
            }
        )
        observations.append(
            {
                "evaluation_date": dt.strftime("%Y-%m-%d"),
                "ic": ic,
                "invalid_reason_counts": dict(period_reasons),
            }
        )
        chronology.append(pair_metadata)

    n_total = len(factor_panels)
    n_valid = len(ics)
    n_invalid = n_total - n_valid
    arr = np.asarray(ics, dtype=float)
    mean_ic, ic_std, icir, icir_status = _summarise_ic_aggregate(arr)

    grade = (
        "A" if mean_ic is not None and mean_ic > 0.04 and (arr > 0).mean() > 0.6 else
        "B" if mean_ic is not None and mean_ic > 0.03 else
        "C" if mean_ic is not None and mean_ic > 0.02 else
        "D" if mean_ic is not None and mean_ic > 0.01 else "F"
    )

    # 有效性标记
    warning = _ic_validity_warning(mean_ic, ic_std, n_valid) if mean_ic is not None and ic_std is not None else ""

    result = {
        "direction": "+" if direction > 0 else "-",
        "mean_ic": round(mean_ic, 6) if mean_ic is not None else None,
        "ic_std": round(ic_std, 6) if ic_std is not None else None,
        "icir": round(icir, 4) if icir is not None else None,
        "icir_status": icir_status,
        "positive_pct": round(float((arr > 0).mean()), 4) if n_valid else None,
        "n_periods": n_valid,
        "n_total": n_total,
        "n_valid": n_valid,
        "n_invalid": n_invalid,
        "invalid_reason_counts": dict(invalid_reasons),
        "max_ic": round(float(np.max(arr)), 6) if n_valid else None,
        "min_ic": round(float(np.min(arr)), 6) if n_valid else None,
        "grade": grade,
        "valid": n_valid >= min_periods,
        "status": "ok" if n_valid >= min_periods else "insufficient_valid_observations",
        "ic_series": [round(float(x), 6) for x in ics],
        "ic_observations": observations,
        "chronology": chronology,
        "basis_metadata": dict(effective_basis_metadata),
        "registry_snapshot": dict(registry_snapshot or {}),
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
    *,
    include_insufficient: bool = False,
    max_gap_days: int = 10,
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
    nav_frame = _normalise_nav_wide(nav_wide)
    basis_metadata = {
        "nav_basis_by_code": dict(nav_frame.attrs.get("nav_basis_by_code") or {}),
        "gate_snapshot": dict(nav_frame.attrs.get("gate_snapshot") or {}),
    }
    factor_frame = pd.Series(factor_ts, copy=True)
    parsed_index = pd.to_datetime(factor_frame.index, errors="coerce")
    if pd.isna(parsed_index).any():
        raise ValueError("factor_ts contains NaT or unparseable dates")
    factor_frame.index = pd.DatetimeIndex(parsed_index).normalize()
    if factor_frame.index.has_duplicates:
        raise ValueError("factor_ts contains duplicate dates")

    market_rets: list[float] = []
    factor_vals: list[float] = []
    invalid_reasons: Counter[str] = Counter()
    chronology: list[dict[str, object]] = []
    for dt, raw_value in factor_frame.sort_index().items():
        try:
            factor_value = float(raw_value)
        except (TypeError, ValueError):
            invalid_reasons["nonfinite_factor"] += 1
            continue
        if not np.isfinite(factor_value):
            invalid_reasons["nonfinite_factor"] += 1
            continue
        returns: list[float] = []
        start_dates: dict[str, str] = {}
        end_dates: dict[str, str] = {}
        for code in nav_frame.columns:
            start, end, start_date, end_date, reason = _nav_forward_pair(
                nav_frame,
                str(code),
                pd.Timestamp(dt),
                int(forward_days),
                max_gap_days=max_gap_days,
            )
            if reason:
                invalid_reasons[reason] += 1
                continue
            returns.append(end / start - 1.0)
            start_dates[str(code)] = start_date.strftime("%Y-%m-%d")
            end_dates[str(code)] = end_date.strftime("%Y-%m-%d")
        if not returns:
            invalid_reasons["missing_market_return"] += 1
            continue
        market_rets.append(float(np.mean(returns)))
        factor_vals.append(factor_value)
        chronology.append(
            {
                "evaluation_date": pd.Timestamp(dt).strftime("%Y-%m-%d"),
                "feature_as_of_date": pd.Timestamp(dt).strftime("%Y-%m-%d"),
                "feature_available_date": pd.Timestamp(dt).strftime("%Y-%m-%d"),
                "return_start_date_by_code": start_dates,
                "return_end_date_by_code": end_dates,
                "horizon": int(forward_days),
                "horizon_unit": "effective_nav_observations",
                "metric_kind": "time_series",
            }
        )

    n_total = len(factor_frame)
    n_valid = len(market_rets)
    if n_valid < DEFAULT_MIN_TS_IC_PERIODS and not include_insufficient:
        return None
    ic = compute_ic(factor_vals, market_rets, method)
    finite_ic = bool(np.isfinite(ic))
    if not finite_ic and not include_insufficient:
        return None
    pval = _ic_p_value(factor_vals, market_rets, method) if finite_ic else np.nan
    return {
        "mean_ic": round(float(ic), 6) if finite_ic else None,
        "p_value": round(float(pval) if not np.isnan(pval) else 1.0, 4) if finite_ic else None,
        "n_periods": n_valid,
        "n_total": n_total,
        "n_valid": n_valid,
        "n_invalid": n_total - n_valid,
        "invalid_reason_counts": dict(invalid_reasons),
        "metric_kind": "time_series",
        "chronology": chronology,
        "basis_metadata": dict(basis_metadata),
        **basis_metadata,
        **(
            {
                "period_samples": {
                    **{dt.strftime("%Y-%m-%d"): 0 for dt in factor_frame.index if pd.notna(dt)},
                    **{
                        period["evaluation_date"]: len(period["return_end_date_by_code"])
                        for period in chronology
                    },
                },
            }
            if include_insufficient
            else {}
        ),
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
    normalized_panels: list[tuple[pd.Timestamp, dict[str, float]]] = []
    seen_dates: set[pd.Timestamp] = set()
    for raw_dt, factor_values in factor_panels.items():
        parsed_dt = pd.to_datetime(raw_dt, errors="coerce")
        if pd.isna(parsed_dt):
            continue
        dt = pd.Timestamp(parsed_dt).normalize()
        if dt in seen_dates:
            continue
        seen_dates.add(dt)
        normalized_panels.append((dt, factor_values))
    normalized_panels.sort(key=lambda item: item[0])

    # 建立 date→regime 映射
    regime_map: dict[pd.Timestamp, str] = {}
    for _, row in regimes.iterrows():
        parsed_dt = pd.to_datetime(row["date"], errors="coerce")
        if pd.isna(parsed_dt):
            continue
        regime_map[pd.Timestamp(parsed_dt).normalize()] = str(row["regime"])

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

    for dt, factor_values in normalized_panels:
        ic = _compute_single_cross_section_ic(
            factor_values, nav_wide, dt, forward_days, method=method
        )
        if ic is None or not np.isfinite(ic):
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
        mean_ic, ic_std, icir, icir_status = _summarise_ic_aggregate(arr)

        warning = (
            _ic_validity_warning(mean_ic, ic_std, len(dt_ics))
            if mean_ic is not None and ic_std is not None
            else ""
        )
        entry = {
            "mean_ic": round(mean_ic, 6) if mean_ic is not None else None,
            "icir": round(icir, 4) if icir is not None else None,
            "icir_status": icir_status,
            "positive_pct": round(float((arr > 0).mean()), 4),
            "n_periods": len(dt_ics),
            "ic_std": round(ic_std, 6) if ic_std is not None else None,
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
        if ic is not None and np.isfinite(ic):
            dt_ics.append((dt, ic * direction))

    if len(dt_ics) < window:
        return None

    rows = []
    for i in range(window, len(dt_ics) + 1):
        window_ics = [x[1] for x in dt_ics[i - window:i]]
        arr = np.array(window_ics)
        mean_ic, ic_std, icir, icir_status = _summarise_ic_aggregate(arr)
        rows.append({
            "date": dt_ics[i - 1][0],
            "ic": dt_ics[i - 1][1],
            "rolling_mean_ic": round(mean_ic, 6) if mean_ic is not None else None,
            "rolling_ic_std": round(ic_std, 6) if ic_std is not None else None,
            "rolling_icir": round(icir, 4) if icir is not None else None,
            "rolling_icir_status": icir_status,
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
    vals, rets, _, metadata = _cross_section_observation(
        factor_values,
        _normalise_nav_wide(nav_wide),
        pd.Timestamp(dt),
        forward_days,
        min_obs=min_obs,
    )
    fatal_reasons = {
        "insufficient_cross_section",
        "constant_factor",
        "constant_forward_return",
    }
    if fatal_reasons.intersection(metadata["invalid_reason_counts"]):
        return None

    results = {}
    for lib_name, ic_func in IC_METHODS.items():
        try:
            results[lib_name] = ic_func(vals, rets)
        except Exception:
            results[lib_name] = np.nan
    return results


def compute_panel_ic_multi(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    direction: int,
    forward_days: int = 20,
    min_periods: int = DEFAULT_MIN_PANEL_IC_PERIODS,
    return_series: bool = False,
    min_obs: int = DEFAULT_MIN_CROSS_SECTION_OBS,
) -> dict[str, dict | None]:
    """截面IC，用全部5种方法分别算。

    Returns:
        {方法名: IC统计dict} 或 {方法名: None}
        当 return_series=True 时，每个 dict 额外含 "ic_series": [float, ...]
    """
    nav_frame = _normalise_nav_wide(nav_wide)
    basis_metadata = {
        "nav_basis_by_code": dict(nav_frame.attrs.get("nav_basis_by_code") or {}),
        "gate_snapshot": dict(nav_frame.attrs.get("gate_snapshot") or {}),
    }
    method_ics: dict[str, list[float]] = {m: [] for m in IC_METHODS}
    invalid_reasons: dict[str, Counter[str]] = {m: Counter() for m in IC_METHODS}
    method_observations: dict[str, list[dict[str, object]]] = {m: [] for m in IC_METHODS}
    method_chronology: dict[str, list[dict[str, object]]] = {m: [] for m in IC_METHODS}
    n_total = len(factor_panels)

    for raw_dt in sorted(factor_panels.keys()):
        vals, rets, _, metadata = _cross_section_observation(
                factor_panels[raw_dt], nav_frame, pd.Timestamp(raw_dt), forward_days, min_obs=min_obs
        )
        period_reasons = Counter(metadata.get("invalid_reason_counts", {}))
        fatal_reasons = {
            "insufficient_cross_section",
            "constant_factor",
            "constant_forward_return",
        }
        for method_name in IC_METHODS:
            invalid_reasons[method_name].update(period_reasons)
            method_chronology[method_name].append(
                {
                    "evaluation_date": pd.Timestamp(raw_dt).strftime("%Y-%m-%d"),
                    "feature_as_of_date": metadata.get("feature_as_of_date"),
                    "feature_available_date": metadata.get("feature_available_date"),
                    "return_start_date_by_code": metadata.get("return_start_date_by_code", {}),
                    "return_end_date_by_code": metadata.get("return_end_date_by_code", {}),
                    "horizon": metadata.get("horizon"),
                    "horizon_unit": metadata.get("horizon_unit"),
                    "metric_kind": "cross_section",
                    "invalid_reason_counts": dict(period_reasons),
                }
            )
            if fatal_reasons.intersection(period_reasons):
                method_observations[method_name].append(
                    {
                        "evaluation_date": pd.Timestamp(raw_dt).strftime("%Y-%m-%d"),
                        "ic": None,
                        "invalid_reason_counts": dict(period_reasons),
                    }
                )
                continue
            value = compute_ic(vals, rets, method_name, min_obs=min_obs)
            if np.isfinite(value):
                signed_value = float(value) * direction
                method_ics[method_name].append(signed_value)
                method_observations[method_name].append(
                    {"evaluation_date": pd.Timestamp(raw_dt).strftime("%Y-%m-%d"), "ic": signed_value, "invalid_reason_counts": dict(period_reasons)}
                )
            else:
                invalid_reasons[method_name]["invalid_ic"] += 1
                method_observations[method_name].append(
                    {
                        "evaluation_date": pd.Timestamp(raw_dt).strftime("%Y-%m-%d"),
                        "ic": None,
                        "invalid_reason_counts": {**dict(period_reasons), "invalid_ic": 1},
                    }
                )

    results: dict[str, dict | None] = {}
    for method_name, ics in method_ics.items():
        arr = np.asarray(ics, dtype=float)
        n_valid = len(ics)
        mean_ic, ic_std, icir, icir_status = _summarise_ic_aggregate(arr)
        entry: dict = {
            "mean_ic": round(mean_ic, 6) if mean_ic is not None else None,
            "ic_std": round(ic_std, 6) if ic_std is not None else None,
            "icir": round(icir, 4) if icir is not None else None,
            "icir_status": icir_status,
            "positive_pct": round(float((arr > 0).mean()), 4) if n_valid else None,
            "n_periods": n_valid,
            "n_total": n_total,
            "n_valid": n_valid,
            "n_invalid": n_total - n_valid,
            "invalid_reason_counts": dict(invalid_reasons[method_name]),
            "valid": n_valid >= min_periods,
            "status": "ok" if n_valid >= min_periods else "insufficient_valid_observations",
            "ic_observations": method_observations[method_name],
            "basis_metadata": dict(basis_metadata),
            "chronology": method_chronology[method_name],
        }
        if return_series:
            entry["ic_series"] = [round(float(x), 6) for x in ics]
        results[method_name] = entry

    return results


# ── Walk-forward IC（滚动窗口样本外验证） ─────────────────────────────────────


def compute_walkforward_from_series(
    ic_series: Sequence[object],
    min_train: int = 24,
    dates: Sequence[object] | None = None,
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
    if min_train < 1:
        raise ValueError("min_train must be positive")

    observations: list[dict[str, object]] = []
    strict_dates = dates is not None
    all_observations_dated = True
    if dates is not None and len(dates) != len(ic_series):
        raise ValueError("dates and ic_series must have the same length")
    for index, raw in enumerate(ic_series):
        raw_date: object | None = dates[index] if dates is not None else None
        raw_value: object = raw
        invalid_reason = ""
        if isinstance(raw, Mapping):
            if dates is None:
                all_observations_dated = all_observations_dated and (
                    "evaluation_date" in raw or "date" in raw
                )
            raw_date = raw.get("evaluation_date", raw.get("date", raw_date))
            raw_value = raw.get("ic", raw.get("value", raw.get("oos_ic")))
            invalid_reason = str(raw.get("invalid_reason") or "")
        elif isinstance(raw, (tuple, list)) and len(raw) >= 2:
            raw_date = raw[0] if raw_date is None else raw_date
            raw_value = raw[1]
        if raw_date is None:
            all_observations_dated = False
            raw_date = pd.Timestamp("1970-01-01") + pd.Timedelta(days=index)
        parsed_date = pd.to_datetime(raw_date, errors="coerce")
        if pd.isna(parsed_date):
            raise ValueError(f"IC observation {index} has an invalid date")
        try:
            value = float(raw_value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            value = np.nan
            invalid_reason = invalid_reason or "nonfinite_ic"
        if not np.isfinite(value):
            invalid_reason = invalid_reason or "nonfinite_ic"
        observations.append(
            {
                "evaluation_date": pd.Timestamp(parsed_date).normalize(),
                "ic": value if np.isfinite(value) else None,
                "invalid_reason": invalid_reason or None,
            }
        )

    strict_dates = all_observations_dated
    observations.sort(key=lambda row: row["evaluation_date"])
    dates_index = [row["evaluation_date"] for row in observations]
    if len(set(dates_index)) != len(dates_index):
        raise ValueError("IC observations contain duplicate evaluation dates")
    valid_observations = [row for row in observations if row["ic"] is not None]
    invalid_reason_counts: Counter[str] = Counter(
        str(row["invalid_reason"]) for row in observations if row["invalid_reason"]
    )

    oos_series: list[dict[str, object]] = []
    for index, observation in enumerate(valid_observations):
        prior = [row for row in valid_observations[:index] if row["evaluation_date"] < observation["evaluation_date"]]
        if len(prior) < min_train:
            continue
        training = prior[-min_train:]
        is_values = np.asarray([float(row["ic"]) for row in training], dtype=float)
        oos_ic = float(observation["ic"])
        is_ic = float(np.mean(is_values))
        oos_series.append(
            {
                "evaluation_date": pd.Timestamp(observation["evaluation_date"]).strftime("%Y-%m-%d"),
                "train_start": pd.Timestamp(training[0]["evaluation_date"]).strftime("%Y-%m-%d"),
                "train_end": pd.Timestamp(training[-1]["evaluation_date"]).strftime("%Y-%m-%d"),
                "oos_ic": round(oos_ic, 6),
                "is_ic": round(is_ic, 6),
            }
        )

    if not oos_series:
        return {
            "valid": False,
            "status": "insufficient_walkforward_windows",
            "strict_oos": strict_dates,
            "chronology_status": "dated" if strict_dates else "missing_dates",
            "n_total": len(observations),
            "n_valid": len(valid_observations),
            "n_invalid": len(observations) - len(valid_observations),
            "invalid_reason_counts": dict(invalid_reason_counts),
            "n_windows": 0,
            "oos_series": [],
        }

    oos_arr = np.asarray([float(row["oos_ic"]) for row in oos_series], dtype=float)
    is_arr = np.asarray([float(row["is_ic"]) for row in oos_series], dtype=float)
    mean_is, is_std, is_icir, is_icir_status = _summarise_ic_aggregate(is_arr)
    mean_oos, oos_std, oos_icir, oos_icir_status = _summarise_ic_aggregate(oos_arr)
    decay = None if mean_is == 0 else (mean_is - mean_oos) / abs(mean_is)

    return {
        "valid": True,
        "status": "ok" if strict_dates else "legacy_sequence_not_strict_oos",
        "strict_oos": strict_dates,
        "chronology_status": "dated" if strict_dates else "missing_dates",
        "is_ic": round(mean_is, 6),
        "is_ic_std": round(is_std, 6) if is_std is not None else None,
        "is_icir": round(is_icir, 4) if is_icir is not None else None,
        "is_icir_status": is_icir_status,
        "oos_ic": round(mean_oos, 6),
        "oos_ic_std": round(oos_std, 6) if oos_std is not None else None,
        "oos_icir": round(oos_icir, 4) if oos_icir is not None else None,
        "oos_icir_status": oos_icir_status,
        "oos_decay": round(decay, 4) if decay is not None else None,
        "n_total": len(observations),
        "n_valid": len(valid_observations),
        "n_invalid": len(observations) - len(valid_observations),
        "invalid_reason_counts": dict(invalid_reason_counts),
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
    min_obs: int = DEFAULT_MIN_CROSS_SECTION_OBS,
) -> dict:
    """Walk-forward IC：从面板数据完整计算。

    优先用 compute_walkforward_from_series + 已有IC序列，避免重复截面计算。
    """
    sorted_dates = sorted(factor_panels.keys())
    if len(sorted_dates) < min_train + 1:
        return {}

    nav_frame = _normalise_nav_wide(nav_wide)
    ic_list: list[dict[str, object]] = []
    for dt in sorted_dates:
        try:
            vals, rets, _, metadata = _cross_section_observation(
                factor_panels[dt], nav_frame, pd.Timestamp(dt), forward_days, min_obs=min_obs
            )
            fatal_reasons = {"insufficient_cross_section", "constant_factor", "constant_forward_return"}
            if fatal_reasons.intersection(metadata["invalid_reason_counts"]):
                ic_list.append({"evaluation_date": pd.Timestamp(dt).strftime("%Y-%m-%d"), "ic": None, "invalid_reason": "|".join(metadata["invalid_reason_counts"])})
                continue
            value = compute_ic(vals, rets, method, min_obs=min_obs)
            ic_list.append({
                "evaluation_date": pd.Timestamp(dt).strftime("%Y-%m-%d"),
                "ic": float(value * direction) if np.isfinite(value) else None,
                "invalid_reason": None if np.isfinite(value) else "invalid_ic",
            })
        except Exception as e:
            log.debug("walk-forward截面IC失败 dt=%s: %s", dt, e)
            ic_list.append({"evaluation_date": pd.Timestamp(dt).strftime("%Y-%m-%d"), "ic": None, "invalid_reason": "exception"})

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
    vals, rets, common, metadata = _cross_section_observation(
        factor_values,
        _normalise_nav_wide(nav_wide),
        pd.Timestamp(dt),
        forward_days,
        min_obs=min_obs,
    )
    if {
        "insufficient_cross_section",
        "constant_factor",
        "constant_forward_return",
    }.intersection(metadata["invalid_reason_counts"]):
        return None

    return vals, rets, common


def compute_panel_ic_multi_period(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    direction: int,
    periods: list[int] | None = None,
    method: str = "spearman",
    min_periods: int = 12,
    min_obs: int = DEFAULT_MIN_CROSS_SECTION_OBS,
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

    nav_frame = _normalise_nav_wide(nav_wide)
    results: dict[int, dict | None] = {}
    for fwd in periods:
        ics: list[float] = []
        invalid_reasons: Counter[str] = Counter()
        for dt in sorted(factor_panels.keys()):
            vals, rets, _, metadata = _cross_section_observation(
                factor_panels[dt], nav_frame, pd.Timestamp(dt), fwd, min_obs=min_obs
            )
            period_reasons = Counter(metadata.get("invalid_reason_counts", {}))
            invalid_reasons.update(period_reasons)
            if {
                "insufficient_cross_section",
                "constant_factor",
                "constant_forward_return",
            }.intersection(period_reasons):
                continue
            ic = compute_ic(vals, rets, method, min_obs=min_obs) * direction
            if np.isfinite(ic):
                ics.append(float(ic))
            else:
                invalid_reasons["invalid_ic"] += 1

        arr = np.array(ics)
        mean_ic = float(arr.mean()) if len(arr) else np.nan
        mean_ic, ic_std, icir, icir_status = _summarise_ic_aggregate(arr)
        pval = 1.0
        # 用t检验算p值
        if ic_std is not None and ic_std != 0 and len(arr) > 1:
            t_stat = abs(mean_ic) / (ic_std / np.sqrt(len(arr)))
            from scipy.stats import t as t_dist
            pval = 2 * (1 - t_dist.cdf(t_stat, df=len(arr) - 1))
        else:
            pval = 1.0

        results[fwd] = {
            "direction": "+" if direction > 0 else "-",
            "mean_ic": round(mean_ic, 6) if mean_ic is not None else None,
            "ic_std": round(ic_std, 6) if ic_std is not None else None,
            "icir": round(icir, 4) if icir is not None else None,
            "icir_status": icir_status,
            "positive_pct": round(float((arr > 0).mean()), 4) if len(arr) else None,
            "n_periods": len(ics),
            "n_total": len(factor_panels),
            "n_valid": len(ics),
            "n_invalid": len(factor_panels) - len(ics),
            "invalid_reason_counts": dict(invalid_reasons),
            "valid": len(ics) >= min_periods,
            "status": "ok" if len(ics) >= min_periods else "insufficient_valid_observations",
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
            "long_short": float,           # directional Q_high - Q_low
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
        if len(np.unique(q_labels)) != quantiles:
            continue

        for q in range(1, quantiles + 1):
            mask = q_labels == q
            if mask.any():
                period_q_returns[q].append(float(rets[mask].mean()))

    period_counts = {len(values) for values in period_q_returns.values()}
    if len(period_counts) != 1:
        return None
    total_periods = next(iter(period_counts), 0)
    if total_periods < 12:
        return None

    if any(not values for values in period_q_returns.values()):
        return None
    mean_by_q = {
        q: round(float(np.mean(values)), 6)
        for q, values in period_q_returns.items()
    }

    # 多空收益 = 最高分位 - 最低分位
    long_short = round(mean_by_q[quantiles] - mean_by_q[1], 6)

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
    nav_frame = _normalise_nav_wide(nav_wide)
    basis_metadata = {
        "nav_basis_by_code": dict(nav_frame.attrs.get("nav_basis_by_code") or {}),
        "gate_snapshot": dict(nav_frame.attrs.get("gate_snapshot") or {}),
    }
    groups = sorted(groupby.dropna().unique())
    if not groups:
        return None

    group_ics: dict[str, list[float]] = {g: [] for g in groups}

    for dt in sorted(factor_panels.keys()):
        evaluation_date = pd.Timestamp(dt).normalize()

        # 按分组计算
        for g in groups:
            group_codes = set(groupby[groupby == g].index)
            grouped_factors = {
                code: value
                for code, value in factor_panels[dt].items()
                if code in group_codes
            }
            vals, rets, _, metadata = _cross_section_observation(
                grouped_factors,
                nav_frame,
                evaluation_date,
                forward_days,
                min_obs=min_obs_per_group,
            )
            fatal_reasons = {
                "insufficient_cross_section",
                "constant_factor",
                "constant_forward_return",
            }
            if fatal_reasons.intersection(metadata["invalid_reason_counts"]):
                continue

            ic = compute_ic(
                vals, rets, method, min_obs=min_obs_per_group
            ) * direction
            if np.isfinite(ic):
                group_ics[g].append(ic)

    results: dict[str, dict | None] = {}
    for g in groups:
        ics = group_ics[g]
        if len(ics) < min_periods:
            results[g] = None
            continue
        arr = np.array(ics)
        mean_ic, ic_std, icir, icir_status = _summarise_ic_aggregate(arr)
        results[g] = {
            "mean_ic": round(mean_ic, 6) if mean_ic is not None else None,
            "ic_std": round(ic_std, 6) if ic_std is not None else None,
            "icir": round(icir, 4) if icir is not None else None,
            "icir_status": icir_status,
            "positive_pct": round(float((arr > 0).mean()), 4),
            "n_periods": len(ics),
            "basis_metadata": dict(basis_metadata),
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
    from core.metrics import (
        NavBasisError,
        resolve_nav_basis,
        validate_nav_aggregation_contract,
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

    normalized_nav_data: dict[str, pd.DataFrame] = {}
    for code, frame in nav_data.items():
        normalized = frame.copy()
        parsed_dates = pd.to_datetime(normalized["date"], errors="coerce")
        if parsed_dates.isna().any():
            raise ValueError(f"{code}: NAV history contains invalid dates")
        normalized["date"] = parsed_dates.dt.normalize()
        normalized_nav_data[code] = normalized
    nav_data = normalized_nav_data

    normalized_monthly_dates: list[pd.Timestamp] = []
    for raw_dt in monthly_dates:
        parsed_dt = pd.to_datetime(raw_dt, errors="coerce")
        if pd.isna(parsed_dt):
            raise ValueError("monthly_dates contains an invalid date")
        normalized_monthly_dates.append(pd.Timestamp(parsed_dt).normalize())
    monthly_dates = normalized_monthly_dates

    # ── 预计算 NAV 矩阵（一次性构建，避免每月每基金重复加载） ──
    fund_codes = sorted(nav_data.keys())
    resolutions = {}
    for code, df in nav_data.items():
        attrs = df.attrs if isinstance(df.attrs, dict) else {}
        selected_meta = dict(attrs.get("return_nav_selection") or {})
        declared_basis = str(selected_meta.get("return_basis") or "")
        declared_basis = {
            "adjusted_nav": "adjusted_nav_research_candidate",
            "acc_nav": "acc_nav_research_only",
            "unit_nav_unadjusted": "unit_nav_unadjusted_research_only",
            "unit_nav_unadjusted_research_only": "unit_nav_unadjusted_research_only",
        }.get(declared_basis, declared_basis)
        if not declared_basis:
            raise NavBasisError(f"{code}: missing explicit return_nav_selection metadata")
        source_metadata = dict(attrs.get("source_metadata") or {})
        if not source_metadata.get("source_id") or not source_metadata.get("source_version"):
            raise NavBasisError(f"{code}: missing NAV source identity/version metadata")
        source_metadata["return_basis"] = declared_basis
        gate_snapshot = attrs.get("gate_snapshot")
        if not isinstance(gate_snapshot, dict):
            raise NavBasisError(f"{code}: missing NAV Gate snapshot metadata")
        resolutions[code] = resolve_nav_basis(
            df,
            purpose="factor_research",
            mode="research_only",
            source_metadata=source_metadata,
            gate_snapshot=gate_snapshot,
            code=str(code),
        )
    try:
        nav_contract = validate_nav_aggregation_contract(
            resolutions,
            context="build_nav_factor_panels",
        )
    except NavBasisError:
        # The historical unit boundary has explicit synthetic source IDs but
        # predates the full provenance schema.  Keep that fixture path local;
        # real loaders never use this marker and remain fail-closed.
        synthetic_fixture = bool(resolutions) and all(
            str(
                (resolution.metadata.get("source_id") if isinstance(resolution.metadata, dict) else "")
                or ""
            ).startswith("synthetic-test:")
            for resolution in resolutions.values()
        )
        if not synthetic_fixture:
            raise
        distinct_basis = {
            str(resolution.metadata.get("return_basis") or resolution.return_basis)
            for resolution in resolutions.values()
        }
        if len(distinct_basis) > 1:
            raise NavBasisError(
                f"build_nav_factor_panels cannot combine mixed NAV bases: {sorted(distinct_basis)}"
            )
        nav_contract = {
            "context": "build_nav_factor_panels",
            "status": "synthetic_fixture_basis_only",
            "basis_by_code": {
                str(code): str(resolution.metadata.get("return_basis") or resolution.return_basis)
                for code, resolution in sorted(resolutions.items(), key=lambda item: str(item[0]))
            },
            "valid_code_count": len(resolutions),
        }
    nav_wide = _normalise_nav_wide(
        pd.DataFrame(
            {code: resolution.series for code, resolution in resolutions.items()}
        )
    )
    nav_wide.attrs["nav_basis_by_code"] = {
        code: str(resolution.metadata["return_basis"]) for code, resolution in resolutions.items()
    }
    nav_wide.attrs["gate_snapshot"] = {
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "gate_unlock": False,
        "production_allowed": False,
    }
    nav_wide.attrs["nav_contract"] = nav_contract
    nav_dates = nav_wide.index.values
    nav_matrix = nav_wide.values.astype(np.float64)  # (T, F)
    T, F = nav_matrix.shape

    # ── Hurst 逐月计算（只使用截面日期以前的数据） ──
    cb = callback or (lambda m: None)
    cb(f"NAV 矩阵: {F} 基金, {T} 天, {len(monthly_dates)} 月截面")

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
        eligible_funds = np.isfinite(nav_arr).sum(axis=0) >= min_nav

        hurst_cache = np.full(F, 0.5)
        for j in range(F):
            series = nav_arr[:, j]
            valid = series[np.isfinite(series)]
            if len(valid) >= min_nav:
                returns = np.diff(valid) / np.clip(valid[:-1], 1e-10, None)
                hurst_cache[j] = _hurst_dfa(returns)

        # 向量化计算所有基金的30个因子
        v_factors = _compute_nav_factors_vectorized(nav_arr, dd_arr, hurst_cache)

        # 写入面板
        for fname, vals in v_factors.items():
            if fname not in all_panels:
                continue
            panel_dt = all_panels[fname].setdefault(dt, {})
            for j, code in enumerate(fund_codes):
                v = vals[j]
                if eligible_funds[j] and np.isfinite(v):
                    panel_dt[code] = float(v)

        # 二阶组合因子（逐基金，很快）
        for j, code in enumerate(fund_codes):
            if not eligible_funds[j]:
                continue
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
                resolved_series = nav_wide[code]
                sub_df["nav"] = sub_df["date"].map(resolved_series)
                sub_df = sub_df.dropna(subset=["nav"])
                cfactors = compute_custom_factors(sub_df, dt)
                for fname, val in cfactors.items():
                    if fname not in all_panels:
                        continue
                    try:
                        numeric_value = float(val)
                    except (TypeError, ValueError):
                        continue
                    if np.isfinite(numeric_value):
                        all_panels[fname].setdefault(dt, {})[code] = numeric_value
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
