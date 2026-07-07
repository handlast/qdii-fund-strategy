"""公共指标计算：NAV加载、日收益率、Sharpe/回撤/胜率。

所有模块（benchmark/engine/walkforward）共用此模块，消除重复代码。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Literal, TypedDict

import numpy as np
import pandas as pd

from core.config import DATA_DIR

log = logging.getLogger(__name__)

NAV_DIR = DATA_DIR / "historical" / "nav"

NAV_CANDIDATE_COLUMNS = ("adjusted_nav", "acc_nav", "unit_nav", "nav")
RETURN_NAV_PRIORITY = ("adjusted_nav", "acc_nav", "unit_nav", "nav")
EXECUTION_NAV_PRIORITY = ("unit_nav", "nav")
RETURN_BASIS_ADJUSTED_RESEARCH = "adjusted_nav_research_candidate"
RETURN_BASIS_ACC_RESEARCH = "acc_nav_research_only"
RETURN_BASIS_UNIT_RESEARCH = "unit_nav_unadjusted_research_only"
RETURN_BASIS_NONE_RESEARCH = "no_usable_nav_research_only"
RETURN_NAV_USAGES = frozenset({"return_metric", "drawdown", "momentum", "ic"})
NAV_USAGES = RETURN_NAV_USAGES | {"execution_price"}
NavUsage = Literal["execution_price", "return_metric", "drawdown", "momentum", "ic"]


# ── 数据结构 ─────────────────────────────────────────────────────────────────


class MetricsResult(TypedDict):
    """标准化指标结果。"""
    name: str
    total_return: float
    annualized_return: float
    sharpe: float
    max_drawdown: float
    volatility: float
    win_rate: float
    trading_days: int


@dataclass(frozen=True)
class NavSelection:
    """Selected NAV series and its basis metadata."""

    series: pd.Series
    selected_column: str
    nav_type: str
    return_basis: str
    dividend_adjusted: bool
    usage: str
    context: str = ""
    flags: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()

    def to_metadata(self) -> dict[str, object]:
        return {
            "selected_column": self.selected_column,
            "nav_type": self.nav_type,
            "return_basis": self.return_basis,
            "dividend_adjusted": self.dividend_adjusted,
            "usage": self.usage,
            "context": self.context,
            "flags": list(self.flags),
            "warnings": list(self.warnings),
            "assumptions": list(self.assumptions),
        }


# ── NAV 加载 ─────────────────────────────────────────────────────────────────


def _column_complete_positive(df: pd.DataFrame, column: str) -> bool:
    if column not in df.columns or df.empty:
        return False
    values = pd.to_numeric(df[column], errors="coerce")
    arr = values.to_numpy(dtype=float)
    return bool(len(arr) and np.isfinite(arr).all() and (arr > 0).all())


def classify_nav_basis(df: pd.DataFrame, context: str = "nav_basis") -> dict[str, object]:
    """Classify available NAV return basis without promoting it to production.

    This coverage helper is intentionally metadata-only. It mirrors the return
    priority used by ``select_nav_series`` while making the research boundary
    explicit for manifests and research inventories.
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError(f"NAV basis classification failed ({context}): expected DataFrame")

    columns = set(map(str, df.columns))
    has_unit_nav = "unit_nav" in columns
    has_acc_nav = "acc_nav" in columns
    has_adjusted_nav = "adjusted_nav" in columns
    acc_complete = _column_complete_positive(df, "acc_nav")
    adjusted_complete = _column_complete_positive(df, "adjusted_nav")
    unit_complete = _column_complete_positive(df, "unit_nav")
    legacy_nav_complete = _column_complete_positive(df, "nav")

    if adjusted_complete:
        nav_basis_used = "adjusted_nav"
        return_basis = RETURN_BASIS_ADJUSTED_RESEARCH
        degraded = False
        degraded_reason = ""
    elif acc_complete:
        nav_basis_used = "acc_nav"
        return_basis = RETURN_BASIS_ACC_RESEARCH
        degraded = True
        degraded_reason = "missing_adjusted_nav"
    elif unit_complete:
        nav_basis_used = "unit_nav"
        return_basis = RETURN_BASIS_UNIT_RESEARCH
        degraded = True
        degraded_reason = "missing_adjusted_and_acc_nav"
    elif legacy_nav_complete:
        nav_basis_used = "nav"
        return_basis = RETURN_BASIS_UNIT_RESEARCH
        degraded = True
        degraded_reason = "legacy_nav_column_unit_nav_unadjusted"
    else:
        nav_basis_used = ""
        return_basis = RETURN_BASIS_NONE_RESEARCH
        degraded = True
        degraded_reason = "no_complete_positive_nav_basis"

    return {
        "has_unit_nav": has_unit_nav,
        "has_acc_nav": has_acc_nav,
        "has_adjusted_nav": has_adjusted_nav,
        "acc_nav_complete_positive": acc_complete,
        "adjusted_nav_complete_positive": adjusted_complete,
        "nav_basis_used": nav_basis_used,
        "return_basis_candidate": return_basis,
        "return_basis": return_basis,
        "research_only": True,
        "production_allowed": False,
        "degraded": degraded,
        "degraded_reason": degraded_reason,
    }


def _context_prefix(context: str | None) -> str:
    return f" ({context})" if context else ""


def _sample_index(values: pd.Index, limit: int = 5) -> list[object]:
    return list(values[:limit])


def validate_nav_dataframe(df: pd.DataFrame, context: str = "nav_dataframe") -> pd.DataFrame:
    """Validate and normalize a NAV frame without fabricating NAV columns.

    Required invariants:
    - non-empty frame with a parseable, non-null ``date`` column
    - unique dates
    - at least one NAV candidate column
    - every present NAV candidate column is numeric and strictly positive

    Returns a copy sorted by ascending date.
    """
    label = _context_prefix(context)
    if not isinstance(df, pd.DataFrame):
        raise TypeError(f"NAV frame validation failed{label}: expected DataFrame, got {type(df).__name__}")
    if df.empty:
        raise ValueError(f"NAV frame validation failed{label}: empty data")
    if "date" not in df.columns:
        raise ValueError(f"NAV frame validation failed{label}: missing required column 'date'")

    out = df.copy()
    raw_date = out["date"]
    parsed_date = pd.to_datetime(raw_date, errors="coerce")
    bad_date = parsed_date.isna()
    if bad_date.any():
        rows = _sample_index(out.index[bad_date])
        raise ValueError(
            f"NAV frame validation failed{label}: date contains empty or unparseable values "
            f"at rows {rows}"
        )
    out["date"] = parsed_date.dt.normalize()

    duplicate_dates = out["date"].duplicated(keep=False)
    if duplicate_dates.any():
        dates = [d.strftime("%Y-%m-%d") for d in out.loc[duplicate_dates, "date"].drop_duplicates().head(5)]
        rows = _sample_index(out.index[duplicate_dates])
        raise ValueError(
            f"NAV frame validation failed{label}: duplicate date values {dates} at rows {rows}"
        )

    candidate_columns = [c for c in NAV_CANDIDATE_COLUMNS if c in out.columns]
    if not candidate_columns:
        expected = ", ".join(NAV_CANDIDATE_COLUMNS)
        raise ValueError(
            f"NAV frame validation failed{label}: missing NAV candidate column; expected one of {expected}"
        )

    for col in candidate_columns:
        values = pd.to_numeric(out[col], errors="coerce")
        arr = values.to_numpy(dtype=float)
        bad_value = pd.Series((~np.isfinite(arr)) | (arr <= 0), index=out.index)
        if bad_value.any():
            rows = _sample_index(out.index[bad_value])
            examples = out.loc[bad_value, ["date", col]].head(5).to_dict("records")
            raise ValueError(
                f"NAV frame validation failed{label}: column '{col}' must be numeric and > 0; "
                f"bad rows {rows}, examples {examples}"
            )
        out[col] = values.astype(float)

    attrs = dict(df.attrs)
    out = out.sort_values("date").reset_index(drop=True)
    out.attrs.update(attrs)
    return out


def select_nav_series(
    df: pd.DataFrame,
    usage: NavUsage | str = "return_metric",
    context: str = "nav_selection",
) -> NavSelection:
    """Select the correct NAV basis for a specific usage.

    ``execution_price`` always uses ``unit_nav``/legacy ``nav``.
    Return-style metrics use ``adjusted_nav`` first, then ``acc_nav``, then
    ``unit_nav``/legacy ``nav`` with ``unit_nav_unadjusted`` metadata.
    """
    usage_value = str(usage)
    if usage_value not in NAV_USAGES:
        allowed = ", ".join(sorted(NAV_USAGES))
        raise ValueError(f"Unknown NAV usage '{usage_value}' ({context}); expected one of {allowed}")

    clean = validate_nav_dataframe(df, context=context)
    if usage_value == "execution_price":
        priority = EXECUTION_NAV_PRIORITY
    else:
        priority = RETURN_NAV_PRIORITY

    selected_column = next((col for col in priority if col in clean.columns), None)
    if selected_column is None:
        available = [c for c in NAV_CANDIDATE_COLUMNS if c in clean.columns]
        raise ValueError(
            f"NAV selection failed ({context}): no usable NAV column for usage={usage_value}; "
            f"available={available}"
        )

    nav_type = "unit_nav" if selected_column == "nav" else selected_column
    flags: list[str] = []
    warnings: list[str] = []
    assumptions: list[str] = []

    if usage_value == "execution_price":
        return_basis = "execution_price_unit_nav"
        dividend_adjusted = False
        flags.append("execution_price")
        assumptions.append("execution_uses_unit_nav")
        if selected_column == "nav":
            flags.append("legacy_nav_column")
            assumptions.append("nav_column_is_unit_nav")
    elif selected_column == "adjusted_nav":
        return_basis = "adjusted_nav"
        dividend_adjusted = True
    elif selected_column == "acc_nav":
        return_basis = "acc_nav"
        dividend_adjusted = True
        assumptions.append("acc_nav_used_as_return_basis")
    else:
        return_basis = "unit_nav_unadjusted"
        dividend_adjusted = False
        flags.append("unit_nav_unadjusted")
        warnings.append("return_metric_fell_back_to_unit_nav_unadjusted")
        assumptions.append("returns_may_be_distorted_by_dividends")
        if selected_column == "nav":
            flags.append("legacy_nav_column")
            assumptions.append("nav_column_is_unit_nav")

    series = clean.set_index("date")[selected_column].rename(selected_column)
    selection = NavSelection(
        series=series,
        selected_column=selected_column,
        nav_type=nav_type,
        return_basis=return_basis,
        dividend_adjusted=dividend_adjusted,
        usage=usage_value,
        context=context,
        flags=tuple(flags),
        warnings=tuple(warnings),
        assumptions=tuple(assumptions),
    )
    series.attrs["nav_selection"] = selection.to_metadata()
    series.attrs["return_basis"] = selection.return_basis
    series.attrs["dividend_adjusted"] = selection.dividend_adjusted
    return selection


def load_nav_series(code: str, usage: NavUsage | str = "return_metric") -> pd.Series | None:
    """加载单只基金的NAV序列。

    默认用于收益、回撤、动量、IC等研究指标：优先选择 adjusted_nav，
    其次 acc_nav，最后 legacy nav/unit_nav，并在 Series.attrs 中标记
    ``unit_nav_unadjusted`` 降级。执行份额计算应显式传入
    ``usage="execution_price"``。

    Args:
        code: 6位基金代码。
        usage: NAV 用途，默认 ``return_metric``。

    Returns:
        DatetimeIndex NAV 序列，或 None。
    """
    f = NAV_DIR / f"{code}.csv"
    if not f.exists():
        return None
    try:
        df = pd.read_csv(f)
    except Exception as e:
        log.warning("加载 %s 失败: %s", code, e)
        return None
    df = validate_nav_dataframe(df, context=f"load_nav_series:{f}")
    if len(df) < 60:
        return None
    return select_nav_series(df, usage=usage, context=f"load_nav_series:{f}").series


def load_nav_dataframe(code: str) -> pd.DataFrame | None:
    """加载基金NAV为DataFrame（含date/nav/daily_return_pct列）。

    Args:
        code: 6位基金代码。

    Returns:
        DataFrame，或 None。
    """
    f = NAV_DIR / f"{code}.csv"
    if not f.exists():
        return None
    try:
        df = pd.read_csv(f)
    except Exception as e:
        log.warning("加载 %s 失败: %s", code, e)
        return None
    df = validate_nav_dataframe(df, context=f"load_nav_dataframe:{f}")
    if len(df) < 60:
        return None
    df.attrs["return_nav_selection"] = select_nav_series(
        df,
        usage="return_metric",
        context=f"load_nav_dataframe:{f}:return_metric",
    ).to_metadata()
    try:
        df.attrs["execution_nav_selection"] = select_nav_series(
            df,
            usage="execution_price",
            context=f"load_nav_dataframe:{f}:execution_price",
        ).to_metadata()
    except ValueError as e:
        df.attrs["execution_nav_warning"] = str(e)
    return df


def load_multi_nav(codes: list[str]) -> dict[str, pd.Series]:
    """批量加载NAV序列，跳过无效基金。

    Args:
        codes: 基金代码列表。

    Returns:
        {code: NAV Series}。
    """
    result: dict[str, pd.Series] = {}
    for code in codes:
        s = load_nav_series(code)
        if s is not None:
            result[code] = s
    return result


# ── 日收益率 ─────────────────────────────────────────────────────────────────


def compute_daily_returns(
    nav_series: pd.Series | pd.DataFrame | NavSelection,
    start: str,
    end: str,
) -> np.ndarray:
    """从NAV序列计算日收益率。

    Args:
        nav_series: NAV 序列（DatetimeIndex）、NAV DataFrame 或 NavSelection。
            传入 DataFrame 时使用 return_metric 口径选择规则。
        start: 开始日期。
        end: 结束日期。

    Returns:
        日收益率数组，无数据时返回空数组。
    """
    if isinstance(nav_series, NavSelection):
        series = nav_series.series
    elif isinstance(nav_series, pd.DataFrame):
        series = select_nav_series(
            nav_series,
            usage="return_metric",
            context="compute_daily_returns",
        ).series
    elif isinstance(nav_series, pd.Series):
        series = nav_series.copy()
        if not series.empty:
            parsed_index = pd.to_datetime(series.index, errors="coerce")
            if parsed_index.isna().any():
                bad = _sample_index(series.index[parsed_index.isna()])
                raise ValueError(f"NAV series validation failed (compute_daily_returns): bad date index {bad}")
            if parsed_index.duplicated().any():
                dupes = _sample_index(series.index[parsed_index.duplicated(keep=False)])
                raise ValueError(f"NAV series validation failed (compute_daily_returns): duplicate dates {dupes}")
            values = pd.to_numeric(series, errors="coerce")
            arr = values.to_numpy(dtype=float)
            bad_values = (~np.isfinite(arr)) | (arr <= 0)
            if bad_values.any():
                bad = _sample_index(series.index[bad_values])
                raise ValueError(
                    f"NAV series validation failed (compute_daily_returns): values must be > 0 at {bad}"
                )
            series = pd.Series(arr, index=pd.DatetimeIndex(parsed_index).normalize(), name=series.name)
            series.attrs.update(nav_series.attrs)
            series = series.sort_index()
    else:
        raise TypeError(f"compute_daily_returns expected Series, DataFrame, or NavSelection, got {type(nav_series).__name__}")

    start_dt = pd.Timestamp(start)
    end_dt = pd.Timestamp(end)
    mask = (series.index >= start_dt) & (series.index <= end_dt)
    navs = series[mask].values
    if len(navs) < 2:
        return np.array([])
    navs_prev = np.clip(navs[:-1], 1e-10, None)
    return navs[1:] / navs_prev - 1.0


def compute_portfolio_daily_returns(
    codes: list[str],
    nav_dict: dict[str, pd.Series],
    start: str,
    end: str,
    initial_cash: float = 100000.0,
) -> np.ndarray:
    """等权组合日收益率。

    Args:
        codes: 基金代码列表。
        nav_dict: {code: NAV Series}。
        start: 开始日期。
        end: 结束日期。
        initial_cash: 初始资金（用于计算份额）。

    Returns:
        日收益率数组，无数据时返回空数组。
    """
    start_dt = pd.Timestamp(start)
    end_dt = pd.Timestamp(end)
    aligned: dict[str, pd.Series] = {}
    for code in codes:
        s = nav_dict.get(code)
        if s is None:
            continue
        mask = (s.index >= start_dt) & (s.index <= end_dt)
        sub = s[mask]
        if len(sub) >= 20:
            aligned[code] = sub

    if not aligned:
        return np.array([])

    fund_codes = list(aligned.keys())
    per_fund = initial_cash / len(fund_codes)

    shares: dict[str, float] = {}
    for code in fund_codes:
        first_nav = float(aligned[code].iloc[0])
        shares[code] = per_fund / first_nav if first_nav > 0 else 0.0

    all_dates = sorted(set().union(*(s.index for s in aligned.values())))
    values: list[float] = []
    for dt in all_dates:
        total = 0.0
        for code in fund_codes:
            s = aligned[code]
            mask = s.index <= dt
            if mask.any():
                total += shares[code] * float(s[mask].iloc[-1])
        values.append(total)

    if len(values) < 2:
        return np.array([])
    return np.array([values[i] / values[i - 1] - 1.0 for i in range(1, len(values))])


# ── 指标计算 ─────────────────────────────────────────────────────────────────


def calc_metrics(
    daily_rets: np.ndarray,
    name: str,
    trading_days: int,
) -> MetricsResult:
    """从日收益率序列计算标准化指标。

    Args:
        daily_rets: 日收益率数组。
        name: 策略名称。
        trading_days: 交易天数。

    Returns:
        MetricsResult。
    """
    if len(daily_rets) == 0:
        return MetricsResult(
            name=name, total_return=0.0, annualized_return=0.0,
            sharpe=0.0, max_drawdown=0.0, volatility=0.0,
            win_rate=0.0, trading_days=0,
        )

    total_return = float(np.prod(1.0 + daily_rets) - 1.0)
    years = trading_days / 252.0
    ann_ret = float((1.0 + total_return) ** (1.0 / max(years, 0.01)) - 1.0)
    vol = float(np.std(daily_rets) * np.sqrt(252))
    sharpe = float(np.mean(daily_rets) / max(np.std(daily_rets), 1e-8) * np.sqrt(252))
    win_rate = float(np.mean(daily_rets > 0))

    cum = np.cumprod(1.0 + daily_rets)
    peak = np.maximum.accumulate(cum)
    safe_peak = np.clip(peak, 1e-10, None)
    dd = (cum - peak) / safe_peak
    max_dd = float(np.min(dd))

    return MetricsResult(
        name=name,
        total_return=total_return,
        annualized_return=ann_ret,
        sharpe=sharpe,
        max_drawdown=max_dd,
        volatility=vol,
        win_rate=win_rate,
        trading_days=trading_days,
    )


def calc_sharpe(daily_rets: np.ndarray) -> float:
    """简单年化Sharpe。"""
    if len(daily_rets) == 0:
        return 0.0
    return float(np.mean(daily_rets) / max(np.std(daily_rets), 1e-8) * np.sqrt(252))


def calc_newey_west_sharpe(daily_rets: np.ndarray, max_lag: int = 5) -> float:
    """Newey-West 调整的年化Sharpe（修正自相关偏差）。

    Args:
        daily_rets: 日收益率数组。
        max_lag: 最大滞后阶数。

    Returns:
        NW调整后的Sharpe。
    """
    n = len(daily_rets)
    if n < 10:
        return calc_sharpe(daily_rets)

    mean = np.mean(daily_rets)
    var_0 = np.var(daily_rets, ddof=1)

    # 自协方差修正
    autocov_sum = 0.0
    for lag in range(1, min(max_lag + 1, n // 2)):
        cov = np.cov(daily_rets[:-lag], daily_rets[lag:])[0, 1]
        weight = 1.0 - lag / (max_lag + 1)  # Bartlett 权重
        autocov_sum += 2.0 * weight * cov

    nw_var = var_0 + autocov_sum
    if nw_var <= 0:
        return 0.0
    return float(mean / np.sqrt(nw_var) * np.sqrt(252))


def calc_max_drawdown(values: list[float] | np.ndarray) -> float:
    """计算最大回撤。"""
    if len(values) == 0:
        return 0.0
    peak = values[0]
    max_dd = 0.0
    for v in values:
        peak = max(peak, v)
        if peak > 0:
            dd = (v - peak) / peak
            max_dd = min(max_dd, dd)
    return float(max_dd)
