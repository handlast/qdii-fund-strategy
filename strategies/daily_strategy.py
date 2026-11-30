#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
基金/指数动态定投回测系统

默认优先使用工作区内的 AkShare：D:/CLAUDE工作区/金融/_libs/akshare
功能：
- 获取开放式基金历史净值
- 计算历史分位、滚动窗口回撤、动量、波动率、标普500、VIX 等指标
- 纳入美元指数、纳指相对强弱、信用利差、TIPS 实际利率、基金申购状态/溢价
- 基于市场状态动态分配因子权重，生成 0-100 综合评分
- 回测固定金额、QDII 保守动态 10-20 策略
- 输出汇总结果和每日建议金额

示例：
python fund_dca_backtest.py --fund 017641 --fixed 10
python fund_dca_backtest.py --fund 017641 --start 2020-01-01 --end 2026-06-15
python fund_dca_backtest.py --demo
"""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import replace
from itertools import product
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import (
    LOCAL_LIBS, RESULTS_DIR,
    LOCAL_VALUATION_CSV, LOCAL_BREADTH_CSV,
    DEFAULT_DRAWDOWN_WINDOW, DEFAULT_PAUSE_THRESHOLD, DEFAULT_PAUSE_CONFIRM_DAYS,
    DEFAULT_RESUME_THRESHOLD, DEFAULT_NORMAL_THRESHOLD,
    DEFAULT_ANTI_SMILE_GUARD, DEFAULT_ANTI_SMILE_MIN_DRAWDOWN,
    DEFAULT_ANTI_SMILE_TREND_THRESHOLD, DEFAULT_ANTI_SMILE_RESUME_TREND,
    DEFAULT_ANTI_SMILE_ACTION,
    CONSERVATIVE_OPT_ROLLING_WINDOWS, CONSERVATIVE_OPT_DRAWDOWN_WINDOWS,
    CONSERVATIVE_OPT_SIGNAL_LAGS, CONSERVATIVE_OPT_PAUSE_THRESHOLDS,
    CONSERVATIVE_OPT_PAUSE_CONFIRM_DAYS, OPTIMIZATION_OBJECTIVE_MODES,
    OPT_ROLLING_WINDOW_RANGE, OPT_DRAWDOWN_WINDOW_RANGE, OPT_PAUSE_THRESHOLD_RANGE,
    DEFAULT_US_MARKET_DATA_LAG_DAYS, DEFAULT_FX_DATA_LAG_DAYS,
    DEFAULT_LOCAL_DATA_LAG_DAYS, DEFAULT_MACRO_DATA_LAG_DAYS,
    DEFAULT_SHILLER_DATA_LAG_DAYS, DEFAULT_FUND_NAV_SIGNAL_LAG_DAYS,
    BacktestConfig, StrategySpec,
)
# ponytail: utils 已通过 core.scoring 间接使用，此处不再重复导入

# ── 从拆分模块导入（向后兼容 re-export）──────────────────────────────────────
from core.data_fetcher import (  # noqa: F401
    fetch_fund_nav_from_akshare, fetch_fund_purchase_status, fetch_fund_purchase_status_from_csv,
    fetch_us_index_from_akshare, fetch_vix_from_cboe, fetch_fred_series,
    fetch_us10y_from_akshare, fetch_usdcny_from_akshare, fetch_usdcny_from_boc,
    apply_availability_lag, fetch_us_etf_from_akshare, fetch_yfinance_ohlcv,
    fetch_global_index_from_akshare, fetch_stooq_etf, fetch_qdii_premium_from_jsl,
    read_optional_csv, normalize_market_csv, normalize_sp500_valuation_csv,
    download_file_with_fallback, parse_shiller_excel, fetch_shiller_valuation,
    normalize_sp500_breadth_csv, merge_optional_market_data, fetch_market_data,
)
from core.scoring import (  # noqa: F401
    add_market_indicators, filter_date_range, normalize_score_weights,
    SCORE_WEIGHT_REGIMES, score_weight_column, score_from_component_weights,
    classify_score_regime, adaptive_valuation_score, compute_indicators, compute_score,
    score_to_amount, apply_purchase_limit_override, format_purchase_limit_source,
    purchase_execution_status, cap_amount_by_purchase_limit, cap_latest_amount_by_purchase_limit,
    build_anti_smile_guard,
)
from core.backtest.personal_research import (
    DEFAULT_PERSONAL_RESEARCH_CONTRACT,
    FeeSchedule,
    PersonalResearchContract,
    calculate_personal_research_returns,
)

DEFAULT_MARKET_CSV: str | None = None
DEFAULT_VALUATION_CSV: str | None = None
DEFAULT_BREADTH_CSV: str | None = None
DEFAULT_FUND_PURCHASE_CSV: str | None = None
DEFAULT_QDII_PREMIUM_CSV: str | None = None

if LOCAL_LIBS.exists():
    sys.path.insert(0, str(LOCAL_LIBS))


# ── 数据获取函数已迁移到 core/data_fetcher.py ──────────────────────────────
# 以下函数通过顶部 import 从 core.data_fetcher 导入

# 数据获取函数已迁移到 core/data_fetcher.py，通过顶部 import 导入

def make_demo_nav() -> pd.DataFrame:
    """生成可重复的演示净值数据，用于无网络时验证回测流程。"""
    dates = pd.bdate_range("2018-01-01", "2026-06-15")
    rng = np.random.default_rng(20260615)
    cycle = np.sin(np.linspace(0, 16 * np.pi, len(dates))) * 0.002
    shock = rng.normal(0.00025, 0.011, len(dates))
    returns = shock + cycle
    nav = 1.0 * np.cumprod(1 + returns)
    result = pd.DataFrame({"date": dates, "nav": nav})
    result.attrs.update(
        {
            "nav_type": "unit_nav",
            "execution_nav_basis": "unit_nav",
            "execution_nav_selection": {
                "selected_column": "nav",
                "return_basis": "execution_price_unit_nav",
                "purpose": "execution_price",
            },
        }
    )
    return result


def make_demo_market() -> pd.DataFrame:
    dates = pd.bdate_range("2018-01-01", "2026-06-15")
    rng = np.random.default_rng(20260616)
    sp500_return = rng.normal(0.00035, 0.010, len(dates))
    sp500_close = 2700 * np.cumprod(1 + sp500_return)
    sp500_open = pd.Series(sp500_close).shift(1).fillna(sp500_close[0]).to_numpy() * (1 + rng.normal(0, 0.002, len(dates)))
    sp500_high_price = np.maximum(sp500_open, sp500_close) * (1 + np.abs(rng.normal(0.004, 0.002, len(dates))))
    sp500_low_price = np.minimum(sp500_open, sp500_close) * (1 - np.abs(rng.normal(0.004, 0.002, len(dates))))
    sp500_volume = np.maximum(1, rng.normal(3.8e9, 5.5e8, len(dates)))
    vix = 18 + np.sin(np.linspace(0, 12 * np.pi, len(dates))) * 5 + rng.normal(0, 2.5, len(dates))
    us10y_yield = np.clip(3.5 + np.sin(np.linspace(0, 6 * np.pi, len(dates))) * 1.2 + rng.normal(0, 0.15, len(dates)), 0.5, 6.5)
    us10y_real_yield = np.clip(1.2 + np.sin(np.linspace(0, 5 * np.pi, len(dates))) * 0.9 + rng.normal(0, 0.10, len(dates)), -1.5, 3.5)
    hy_credit_spread = np.clip(3.8 + np.sin(np.linspace(0, 9 * np.pi, len(dates))) * 1.3 + rng.normal(0, 0.25, len(dates)), 2.0, 9.5)
    usdcny = np.clip(6.7 + np.sin(np.linspace(0, 5 * np.pi, len(dates))) * 0.35 + rng.normal(0, 0.03, len(dates)), 5.8, 7.5)
    dxy_close = np.clip(98 + np.sin(np.linspace(0, 5 * np.pi, len(dates))) * 7 + rng.normal(0, 0.7, len(dates)), 80, 120)
    spy_close = sp500_close / 10
    rsp_close = spy_close * np.clip(0.90 + np.sin(np.linspace(0, 7 * np.pi, len(dates))) * 0.05, 0.75, 1.10)
    qqq_close = spy_close * np.clip(1.05 + np.sin(np.linspace(0, 8 * np.pi, len(dates))) * 0.12, 0.80, 1.45)
    sp500_pe = np.clip(22 + np.sin(np.linspace(0, 5 * np.pi, len(dates))) * 5 + rng.normal(0, 0.8, len(dates)), 12, 38)
    sp500_forward_pe = np.clip(sp500_pe - 2 + rng.normal(0, 0.5, len(dates)), 10, 35)
    sp500_cape = np.clip(28 + np.sin(np.linspace(0, 4 * np.pi, len(dates))) * 6 + rng.normal(0, 0.8, len(dates)), 15, 45)
    sp500_above_50dma_pct = np.clip(55 + np.sin(np.linspace(0, 11 * np.pi, len(dates))) * 30 + rng.normal(0, 8, len(dates)), 2, 98)
    sp500_above_200dma_pct = np.clip(60 + np.sin(np.linspace(0, 7 * np.pi, len(dates))) * 28 + rng.normal(0, 6, len(dates)), 2, 98)
    sp500_advance_decline_line = np.cumsum(rng.normal(0.2, 8.0, len(dates)))
    sp500_new_highs_new_lows = rng.normal(0, 35, len(dates)) + (sp500_above_200dma_pct - 50)
    return pd.DataFrame(
        {
            "date": dates,
            "sp500_open": sp500_open,
            "sp500_high_price": sp500_high_price,
            "sp500_low_price": sp500_low_price,
            "sp500_close": sp500_close,
            "sp500_volume": sp500_volume,
            "vix_close": np.clip(vix, 10, 60),
            "us10y_yield": us10y_yield,
            "us10y_real_yield": us10y_real_yield,
            "hy_credit_spread": hy_credit_spread,
            "usdcny": usdcny,
            "dxy_close": dxy_close,
            "dxy_source": "demo",
            "spy_close": spy_close,
            "rsp_close": rsp_close,
            "qqq_close": qqq_close,
            "qdii_premium_pct": np.clip(rng.normal(0.5, 1.2, len(dates)), -4.0, 8.0),
            "sp500_pe": sp500_pe,
            "sp500_forward_pe": sp500_forward_pe,
            "sp500_cape": sp500_cape,
            "sp500_above_50dma_pct": sp500_above_50dma_pct,
            "sp500_above_200dma_pct": sp500_above_200dma_pct,
            "sp500_advance_decline_line": sp500_advance_decline_line,
            "sp500_new_highs_new_lows": sp500_new_highs_new_lows,
        }
    )


# first_available_series, clean_score, weighted_score, rolling_zscore,
# relative_strength_index, average_true_range, on_balance_volume,
# money_flow_index, chaikin_money_flow, rolling_drawdown
# → 已迁移到 utils.py，通过顶部 import 导入


# 评分函数已迁移到 core/scoring.py，通过顶部 import 导入

def pause_dynamic_amounts(
    execution_score: pd.Series,
    cfg: BacktestConfig,
    anti_smile_guard_active: pd.Series | None = None,
    anti_smile_guard_reason: pd.Series | None = None,
) -> pd.DataFrame:
    """低评分连续确认后暂停；可叠加防左侧微笑曲线风控。"""
    scores = pd.to_numeric(execution_score, errors="coerce").fillna(50.0)
    if anti_smile_guard_active is None:
        guard_active = pd.Series(False, index=scores.index)
    else:
        guard_active = pd.Series(anti_smile_guard_active, index=scores.index).fillna(False).astype(bool)
    if anti_smile_guard_reason is None:
        guard_reason = pd.Series("", index=scores.index)
    else:
        guard_reason = pd.Series(anti_smile_guard_reason, index=scores.index).fillna("").astype(str)

    paused = False
    low_count = 0
    amounts = []
    states = []
    reasons = []

    for idx, score in scores.items():
        score_value = float(score)
        if score_value < cfg.pause_threshold:
            low_count += 1
        else:
            low_count = 0

        if low_count >= cfg.pause_confirm_days:
            paused = True

        if paused and score_value >= cfg.resume_threshold:
            paused = False
            low_count = 0

        if paused:
            amount = 0.0
            state = "暂停"
            if low_count > 0:
                reason = f"执行评分连续{low_count}天低于{cfg.pause_threshold:.1f}"
            else:
                reason = f"暂停中，等待执行评分恢复到{cfg.resume_threshold:.1f}"
        elif bool(guard_active.loc[idx]):
            if str(cfg.anti_smile_action).lower() == "pause":
                amount = 0.0
                state = "防微笑暂停"
            else:
                amount = cfg.min_dynamic_amount
                state = "防微笑最低额"
            reason = str(guard_reason.loc[idx]) or "下跌通道未确认企稳"
        elif score_value < cfg.normal_threshold:
            amount = cfg.min_dynamic_amount
            state = "最低额"
            reason = f"执行评分低于恢复正常阈值{cfg.normal_threshold:.1f}"
        else:
            amount = score_to_amount(score_value, cfg.min_dynamic_amount, cfg.max_dynamic_amount)
            state = "正常动态"
            reason = "执行评分达到正常动态区间"

        amounts.append(amount)
        states.append(state)
        reasons.append(reason)

    return pd.DataFrame({"amount": amounts, "pause_state": states, "pause_reason": reasons}, index=execution_score.index)


def xirr(cashflows: Iterable[tuple[pd.Timestamp, float]], guess: float = 0.1) -> float:
    """计算不规则现金流年化收益率；失败时返回 NaN。投入为负，期末市值为正。"""
    flows = [(pd.to_datetime(d), float(v)) for d, v in cashflows if abs(float(v)) > 1e-12]
    if len(flows) < 2:
        return float("nan")
    if not (any(v < 0 for _, v in flows) and any(v > 0 for _, v in flows)):
        return float("nan")
    start = flows[0][0]

    def npv(rate: float) -> float:
        total = 0.0
        for date, value in flows:
            years = (date - start).days / 365.0
            total += value / ((1 + rate) ** years)
        return total

    for guess_value in (guess, 0.0, 0.1, -0.2, 0.5):
        rate = guess_value
        for _ in range(80):
            if rate <= -0.9999:
                rate = -0.9999
            f = npv(rate)
            derivative = 0.0
            for date, value in flows:
                years = (date - start).days / 365.0
                if years == 0:
                    continue
                derivative += -years * value / ((1 + rate) ** (years + 1))
            if abs(derivative) < 1e-12:
                break
            new_rate = rate - f / derivative
            if not np.isfinite(new_rate) or new_rate <= -0.9999:
                break
            if abs(new_rate - rate) < 1e-8:
                return float(new_rate)
            rate = new_rate

    grid = np.r_[-0.9999, np.linspace(-0.95, 2.0, 240), np.linspace(2.1, 10.0, 120)]
    values = np.array([npv(rate) for rate in grid], dtype=float)
    for left, right, f_left, f_right in zip(grid[:-1], grid[1:], values[:-1], values[1:]):
        if not (np.isfinite(f_left) and np.isfinite(f_right)):
            continue
        if abs(f_left) < 1e-8:
            return float(left)
        if f_left * f_right > 0:
            continue
        lo, hi = float(left), float(right)
        for _ in range(100):
            mid = (lo + hi) / 2
            f_mid = npv(mid)
            if abs(f_mid) < 1e-8 or abs(hi - lo) < 1e-8:
                return float(mid)
            if f_left * f_mid <= 0:
                hi = mid
                f_right = f_mid
            else:
                lo = mid
                f_left = f_mid
        return float((lo + hi) / 2)
    return float("nan")


def max_drawdown(values: pd.Series) -> float:
    high = values.cummax()
    dd = values / high - 1
    return float(dd.min())


def annualized_return(total_return: float, start: pd.Timestamp, end: pd.Timestamp) -> float:
    years = (pd.to_datetime(end) - pd.to_datetime(start)).days / 365.0
    if years <= 0 or not np.isfinite(total_return) or total_return <= -1:
        return float("nan")
    return float((1 + total_return) ** (1 / years) - 1)


def annualized_volatility(returns: pd.Series) -> float:
    valid = returns.replace([np.inf, -np.inf], np.nan).dropna()
    if len(valid) < 2:
        return float("nan")
    return float(valid.std(ddof=1) * math.sqrt(252))


def sharpe_ratio(returns: pd.Series, risk_free_rate: float = 0.0) -> float:
    vol = annualized_volatility(returns)
    if not np.isfinite(vol) or vol <= 0:
        return float("nan")
    valid = returns.replace([np.inf, -np.inf], np.nan).dropna()
    annual_return = float(valid.mean() * 252)
    return float((annual_return - risk_free_rate) / vol)


def performance_metrics(
    daily: pd.DataFrame,
    nav_returns: pd.Series,
    cfg: BacktestConfig,
    benchmark_budget: float | None = None,
) -> dict:
    """汇总定投资金流和不受新增投入扭曲的组合收益指标。"""
    total_invested = float(daily["invested"].iloc[-1])
    final_value = float(daily["market_value"].iloc[-1])
    total_return = final_value / total_invested - 1 if total_invested else float("nan")

    flows = [(row.date, -row.cash_flow) for row in daily.itertuples(index=False) if row.cash_flow > 0]
    flows.append((daily["date"].iloc[-1], final_value))

    portfolio_returns = daily["portfolio_return"]
    twr_curve = (1 + portfolio_returns.fillna(0.0)).cumprod()
    twr_total_return = float(twr_curve.iloc[-1] - 1) if not twr_curve.empty else float("nan")
    twr_max_dd = max_drawdown(twr_curve)
    ann_return = annualized_return(twr_total_return, daily["date"].iloc[0], daily["date"].iloc[-1])
    ann_vol = annualized_volatility(portfolio_returns)
    sharpe = sharpe_ratio(portfolio_returns, cfg.risk_free_rate)
    calmar = ann_return / abs(twr_max_dd) if np.isfinite(ann_return) and twr_max_dd < 0 else float("nan")
    win_rate = float((portfolio_returns.dropna() > 0).mean()) if portfolio_returns.notna().sum() else float("nan")
    nav_total_return = float((1 + nav_returns.fillna(0.0)).prod() - 1)
    nav_max_dd = max_drawdown((1 + nav_returns.fillna(0.0)).cumprod())

    summary = {
        "投入本金": round(total_invested, 2),
        "期末市值": round(final_value, 2),
        "总收益率": total_return,
        "XIRR": xirr(flows),
        "时间加权收益率": twr_total_return,
        "年化收益率": ann_return,
        "年化波动率": ann_vol,
        "Sharpe": sharpe,
        "最大回撤": twr_max_dd,
        "Calmar": calmar,
        "胜率": win_rate,
        "标的同期收益率": nav_total_return,
        "标的最大回撤": nav_max_dd,
        "基金回撤窗口": cfg.drawdown_window,
        "平均每日投入": round(float(daily["amount"].mean()), 2),
        "最大单日投入": round(float(daily["amount"].max()), 2),
        "投入天数": int((daily["amount"] > 0).sum()),
        "换手/现金流强度": float(daily["cash_flow"].sum() / final_value) if final_value else float("nan"),
        "平均仓位": 1.0,
        "信号滞后天数": cfg.signal_lag_days,
        "美股市场数据滞后天数": cfg.us_market_data_lag_days,
        "汇率数据滞后天数": cfg.fx_data_lag_days,
        "本地数据滞后天数": cfg.local_data_lag_days,
        "宏观数据滞后天数": cfg.macro_data_lag_days,
        "Shiller估值滞后天数": cfg.shiller_data_lag_days,
        "基金净值信号滞后天数": cfg.fund_nav_signal_lag_days,
    }
    if benchmark_budget and benchmark_budget > 0:
        utilization = total_invested / float(benchmark_budget)
        summary["预算使用率"] = utilization
        summary["资金利用率"] = utilization
        summary["平均仓位"] = utilization
    else:
        summary["资金利用率"] = np.nan
    return summary


def build_execution_score(scored_df: pd.DataFrame, cfg: BacktestConfig) -> pd.Series:
    lag_days = max(int(cfg.signal_lag_days), int(cfg.fund_nav_signal_lag_days))
    if lag_days < 0:
        raise ValueError("signal_lag_days and fund_nav_signal_lag_days must be non-negative")
    scores = pd.to_numeric(scored_df["score"], errors="coerce")
    return scores.shift(lag_days).fillna(50.0)


def _validate_nonnegative_scalar(value: object, label: str, *, allow_none: bool = False) -> float | None:
    if value is None and allow_none:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be finite and non-negative") from exc
    if not np.isfinite(number) or number < 0:
        raise ValueError(f"{label} must be finite and non-negative")
    return number


def _validate_amount_values(values: object, label: str) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce")
    array = numeric.to_numpy(dtype=float) if isinstance(numeric, pd.Series) else np.asarray(numeric, dtype=float)
    if not np.isfinite(array).all() or (array < 0).any():
        raise ValueError(f"{label} must be finite and non-negative")
    if isinstance(numeric, pd.Series):
        return numeric.astype(float)
    return pd.Series(array, dtype=float)


def _validate_daily_config_amounts(cfg: BacktestConfig) -> None:
    _validate_nonnegative_scalar(cfg.fixed_amount, "fixed_amount")
    minimum = _validate_nonnegative_scalar(cfg.min_dynamic_amount, "min_dynamic_amount")
    maximum = _validate_nonnegative_scalar(cfg.max_dynamic_amount, "max_dynamic_amount")
    if minimum is not None and maximum is not None and minimum > maximum:
        raise ValueError("min_dynamic_amount must be <= max_dynamic_amount")
    _validate_nonnegative_scalar(cfg.fee_rate, "fee_rate")
    _validate_nonnegative_scalar(cfg.cash_budget, "cash_budget", allow_none=True)
    _validate_nonnegative_scalar(cfg.daily_purchase_limit, "daily_purchase_limit", allow_none=True)
    for label, value in (
        ("signal_lag_days", cfg.signal_lag_days),
        ("fund_nav_signal_lag_days", cfg.fund_nav_signal_lag_days),
    ):
        try:
            lag = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label} must be a non-negative integer") from exc
        if lag != value or lag < 0:
            raise ValueError(f"{label} must be a non-negative integer")


def _resolve_execution_nav(df: pd.DataFrame) -> pd.Series:
    """Resolve the execution price explicitly to unit NAV.

    ``nav`` is retained as a legacy unit-NAV column for existing fixtures.  A
    frame containing only an accumulated or adjusted candidate is rejected;
    it may never silently become a subscription price.
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError("daily execution NAV input must be a DataFrame")
    attrs = dict(df.attrs) if isinstance(df.attrs, dict) else {}
    selection = attrs.get("execution_nav_selection")
    selected_column = ""
    if isinstance(selection, dict):
        selected_column = str(selection.get("selected_column") or "").strip()
        if selected_column and selected_column not in {"unit_nav", "nav"}:
            raise ValueError("daily execution NAV must use unit_nav, not acc_nav or adjusted_nav")

    if "unit_nav" in df.columns:
        column = "unit_nav"
    elif "nav" in df.columns:
        column = "nav"
    else:
        raise ValueError("daily execution NAV requires an explicit unit_nav column")

    if selected_column and selected_column != column and selected_column != "unit_nav":
        raise ValueError("daily execution NAV metadata does not identify unit_nav")

    declared_type = str(
        attrs.get("execution_nav_basis")
        or attrs.get("nav_type")
        or attrs.get("selected_column")
        or ""
    ).strip().lower()
    declared_return_basis = str(attrs.get("return_basis") or "").strip().lower()
    if declared_type in {"acc_nav", "adjusted_nav", "adjusted", "acc"}:
        raise ValueError("daily execution NAV cannot use acc_nav or adjusted_nav")
    if column == "nav" and "unit_nav" not in df.columns:
        if declared_return_basis in {
            "acc_nav",
            "acc_nav_research_only",
            "adjusted_nav",
            "adjusted_nav_research_candidate",
        } and declared_type not in {"unit_nav", "nav", "unit_nav_unadjusted"}:
            raise ValueError("daily execution NAV cannot use a return-only NAV basis")
        if ("acc_nav" in df.columns or "adjusted_nav" in df.columns) and declared_type not in {
            "unit_nav", "nav", "unit_nav_unadjusted"
        }:
            raise ValueError("daily execution NAV must be explicitly identified as unit_nav")

    values = pd.to_numeric(df[column], errors="coerce")
    _validate_amount_values(values, "execution NAV")
    if (values <= 0).any():
        raise ValueError("execution NAV must be finite and > 0")
    result = pd.Series(values.to_numpy(dtype=float), index=df.index, name="unit_nav")
    result.attrs.update(attrs)
    result.attrs["execution_nav_basis"] = "unit_nav"
    result.attrs["execution_nav_selected_column"] = column
    return result


def _with_execution_nav(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    execution_nav = _resolve_execution_nav(out)
    out["nav"] = execution_nav.to_numpy(dtype=float)
    out.attrs["execution_nav_basis"] = "unit_nav"
    out.attrs["execution_nav_selected_column"] = str(
        execution_nav.attrs.get("execution_nav_selected_column") or "unit_nav"
    )
    return out


def _validated_execution_score(df: pd.DataFrame, cfg: BacktestConfig) -> pd.Series:
    if "score" not in df.columns:
        raise ValueError("daily backtest input missing columns: ['score']")
    scores = pd.to_numeric(df["score"], errors="coerce")
    if not np.isfinite(scores.to_numpy(dtype=float)).all():
        raise ValueError("score must be finite and verifiable")
    expected = build_execution_score(pd.DataFrame({"score": scores}, index=df.index), cfg)
    if "execution_score" not in df.columns:
        return expected.rename("execution_score")
    supplied = pd.to_numeric(df["execution_score"], errors="coerce")
    supplied_values = supplied.to_numpy(dtype=float)
    expected_values = expected.to_numpy(dtype=float)
    if not np.isfinite(supplied_values).all():
        raise ValueError("execution_score must be finite; missing values cannot be verified")
    mismatch = ~np.isclose(supplied_values, expected_values, rtol=0.0, atol=1e-9)
    if mismatch.any():
        rows = list(df.index[mismatch][:5])
        raise ValueError(
            "execution_score must equal score.shift(max(signal_lag_days, "
            f"fund_nav_signal_lag_days)).fillna(50.0); mismatched rows {rows}"
        )
    return pd.Series(supplied_values, index=df.index, name="execution_score")


_PURCHASE_BLOCK_STATUS_KEYWORDS = ("暂停", "关闭", "不可")
_PURCHASE_OPTIONAL_CONSTRAINT_COLUMNS = (
    "source",
    "report_date",
    "fund_name",
    "redeem_status",
    "purchase_fee_pct",
    "daily_purchase_limit_interface",
    "purchase_limit_source",
)


def _normalize_constraint_fund_code(value: object) -> str:
    if pd.isna(value):
        return ""
    if isinstance(value, (int, np.integer)):
        return f"{int(value):06d}"
    if isinstance(value, (float, np.floating)) and np.isfinite(value) and float(value).is_integer():
        return f"{int(value):06d}"
    text = str(value).strip()
    numeric = pd.to_numeric(pd.Series([text]), errors="coerce").iloc[0]
    if pd.notna(numeric) and float(numeric).is_integer() and text.replace(".", "", 1).isdigit():
        return f"{int(numeric):06d}"
    return text.zfill(6) if text.isdigit() else text


def _normalize_purchase_constraints(
    purchase_constraints: pd.DataFrame,
    fund_code: str,
) -> pd.DataFrame:
    base_columns = [
        "_purchase_constraint_date",
        "purchase_constraint_fund_code",
        "purchase_constraint_status",
        "purchase_constraint_daily_limit",
        "purchase_constraint_min_purchase_amount",
    ]
    if purchase_constraints.empty:
        return pd.DataFrame(columns=base_columns)
    missing = {"date", "fund_code"} - set(purchase_constraints.columns)
    if missing:
        raise ValueError(f"purchase_constraints 缺少字段: {', '.join(sorted(missing))}")

    constraints = purchase_constraints.copy()
    for column in ("purchase_status", "daily_purchase_limit", "min_purchase_amount"):
        if column not in constraints.columns:
            constraints[column] = np.nan

    constraints["_purchase_constraint_date"] = pd.to_datetime(
        constraints["date"],
        errors="coerce",
    ).dt.normalize()
    constraints["purchase_constraint_fund_code"] = constraints["fund_code"].map(_normalize_constraint_fund_code)
    target_fund_code = _normalize_constraint_fund_code(fund_code)
    constraints = constraints[
        constraints["_purchase_constraint_date"].notna()
        & constraints["purchase_constraint_fund_code"].eq(target_fund_code)
    ].copy()
    if constraints.empty:
        return pd.DataFrame(columns=base_columns)

    constraints["purchase_constraint_status"] = constraints["purchase_status"]
    constraints["purchase_constraint_daily_limit"] = pd.to_numeric(
        constraints["daily_purchase_limit"],
        errors="coerce",
    )
    constraints["purchase_constraint_min_purchase_amount"] = pd.to_numeric(
        constraints["min_purchase_amount"],
        errors="coerce",
    )
    keep_columns = list(base_columns)
    for column in _PURCHASE_OPTIONAL_CONSTRAINT_COLUMNS:
        if column in constraints.columns:
            prefixed = f"purchase_constraint_{column}"
            constraints[prefixed] = constraints[column]
            keep_columns.append(prefixed)
    return (
        constraints.sort_values("_purchase_constraint_date")
        .drop_duplicates(["_purchase_constraint_date", "purchase_constraint_fund_code"], keep="last")
        .loc[:, keep_columns]
    )


def _purchase_status_blocks(status: object) -> bool:
    text = "" if pd.isna(status) else str(status).strip()
    return any(keyword in text for keyword in _PURCHASE_BLOCK_STATUS_KEYWORDS)


def _set_purchase_reason(daily: pd.DataFrame, idx: object, reason: str, skipped: bool = False) -> None:
    daily.loc[idx, "purchase_constraint_reason"] = reason
    if skipped:
        daily.loc[idx, "purchase_skip_reason"] = reason


def _apply_min_purchase_constraint(daily: pd.DataFrame) -> None:
    min_purchase = pd.to_numeric(
        daily["purchase_constraint_min_purchase_amount"],
        errors="coerce",
    )
    amount = pd.to_numeric(daily["amount"], errors="coerce").fillna(0.0)
    blocked = amount.gt(0) & min_purchase.gt(0) & amount.lt(min_purchase)
    if not bool(blocked.any()):
        return
    daily.loc[blocked, "amount"] = 0.0
    daily.loc[blocked, "blocked_by_min_purchase"] = True
    for idx in daily.index[blocked]:
        reason = f"低于历史购买起点{float(min_purchase.loc[idx]):.0f}元，不买"
        _set_purchase_reason(daily, idx, reason, skipped=True)


def _apply_purchase_constraints(
    daily: pd.DataFrame,
    cfg: BacktestConfig,
    purchase_constraints: pd.DataFrame,
    cash_budget: float | None,
) -> pd.DataFrame:
    constraints = _normalize_purchase_constraints(purchase_constraints, cfg.fund_code)
    out = daily.copy()
    out["model_amount"] = _validate_amount_values(out["amount"], "precomputed amount")
    out["amount"] = out["model_amount"]
    out["_purchase_constraint_date"] = pd.to_datetime(out["date"], errors="coerce").dt.normalize()
    out = out.merge(constraints, on="_purchase_constraint_date", how="left")
    out = out.drop(columns=["_purchase_constraint_date"])
    out["purchase_constraint_matched"] = out["purchase_constraint_fund_code"].notna()
    out["blocked_by_purchase_status"] = False
    out["capped_by_daily_limit"] = False
    out["capped_by_cash_budget"] = False
    out["blocked_by_min_purchase"] = False
    out["purchase_constraint_reason"] = ""
    out["purchase_skip_reason"] = ""

    blocked_status = out["purchase_constraint_status"].map(_purchase_status_blocks)
    out.loc[blocked_status, "amount"] = 0.0
    out.loc[blocked_status, "blocked_by_purchase_status"] = True
    for idx in out.index[blocked_status]:
        status = str(out.loc[idx, "purchase_constraint_status"]).strip() or "不可申购"
        _set_purchase_reason(out, idx, f"历史申购状态为{status}，不买", skipped=True)

    limits = pd.to_numeric(out["purchase_constraint_daily_limit"], errors="coerce")
    finite_limits = limits.dropna()
    _validate_amount_values(finite_limits, "daily purchase limit")
    min_purchase = pd.to_numeric(out["purchase_constraint_min_purchase_amount"], errors="coerce")
    _validate_amount_values(min_purchase.dropna(), "minimum purchase amount")
    amount = _validate_amount_values(out["amount"], "purchase amount")
    capped_by_limit = limits.gt(0) & amount.gt(limits)
    out.loc[capped_by_limit, "amount"] = limits.loc[capped_by_limit]
    out.loc[capped_by_limit, "capped_by_daily_limit"] = True
    for idx in out.index[capped_by_limit]:
        _set_purchase_reason(out, idx, f"超过历史日限额{float(limits.loc[idx]):.0f}元，已截断")

    if cash_budget is not None:
        remaining_budget = float(cash_budget)
        capped_amounts: list[float] = []
        budget_remaining: list[float] = []
        capped_by_budget: list[bool] = []
        min_blocked: list[bool] = []
        for idx, raw_amount in pd.to_numeric(out["amount"], errors="coerce").fillna(0.0).items():
            requested_amount = max(float(raw_amount), 0.0)
            available_amount = remaining_budget / (1.0 + float(cfg.fee_rate)) if cfg.fee_rate > 0 else remaining_budget
            buy_amount = float(min(requested_amount, max(available_amount, 0.0)))
            was_budget_capped = buy_amount < requested_amount
            min_amount = min_purchase.loc[idx]
            was_min_blocked = bool(
                buy_amount > 0
                and pd.notna(min_amount)
                and float(min_amount) > 0
                and buy_amount < float(min_amount)
            )
            if was_min_blocked:
                buy_amount = 0.0
            else:
                fee_amount = buy_amount * float(cfg.fee_rate)
                remaining_budget = max(remaining_budget - buy_amount - fee_amount, 0.0)
            capped_amounts.append(buy_amount)
            budget_remaining.append(remaining_budget)
            capped_by_budget.append(was_budget_capped)
            min_blocked.append(was_min_blocked)

        out["amount"] = capped_amounts
        out["budget_remaining"] = budget_remaining
        out["capped_by_cash_budget"] = capped_by_budget
        out["blocked_by_min_purchase"] = out["blocked_by_min_purchase"] | pd.Series(min_blocked, index=out.index)
        for idx in out.index[out["capped_by_cash_budget"] & ~out["blocked_by_min_purchase"]]:
            _set_purchase_reason(out, idx, "受现金预算约束，已截断")
        for idx in out.index[out["blocked_by_min_purchase"]]:
            min_amount = pd.to_numeric(
                pd.Series([out.loc[idx, "purchase_constraint_min_purchase_amount"]]),
                errors="coerce",
            ).iloc[0]
            reason = f"低于历史购买起点{float(min_amount):.0f}元，不买"
            _set_purchase_reason(out, idx, reason, skipped=True)
    else:
        _apply_min_purchase_constraint(out)

    _validate_amount_values(out["amount"], "purchase amount")
    return out


def build_risk_alerts(scored_df: pd.DataFrame, cfg: BacktestConfig, purchase_status: dict[str, object] | None = None) -> pd.DataFrame:
    if scored_df.empty:
        return pd.DataFrame()
    latest_date = pd.to_datetime(scored_df["date"].iloc[-1])
    start_date = latest_date - pd.Timedelta(days=max(1, int(cfg.alert_lookback_days)))
    recent = scored_df[pd.to_datetime(scored_df["date"]) >= start_date].copy()
    if recent.empty:
        recent = scored_df.tail(max(1, int(cfg.alert_max_rows))).copy()

    alerts = []
    for row in recent.itertuples(index=False):
        reasons = []
        fund_dd = pd.to_numeric(pd.Series([getattr(row, "drawdown", np.nan)]), errors="coerce").iloc[0]
        sp500_dd = pd.to_numeric(pd.Series([getattr(row, "market_drawdown_252", np.nan)]), errors="coerce").iloc[0]
        nasdaq_dd = pd.to_numeric(pd.Series([getattr(row, "nasdaq_proxy_drawdown_252", np.nan)]), errors="coerce").iloc[0]
        if pd.notna(fund_dd) and float(fund_dd) <= cfg.fund_drawdown_alert:
            reasons.append(f"基金{cfg.drawdown_window}日回撤{fund_dd:.2%}")
        if pd.notna(sp500_dd) and float(sp500_dd) <= cfg.sp500_drawdown_alert:
            reasons.append(f"标普回撤{sp500_dd:.2%}")
        if pd.notna(nasdaq_dd) and float(nasdaq_dd) <= cfg.nasdaq_drawdown_alert:
            reasons.append(f"纳指代理回撤{nasdaq_dd:.2%}")
        if not reasons:
            continue

        execution_score = float(pd.to_numeric(pd.Series([getattr(row, "execution_score", np.nan)]), errors="coerce").fillna(50.0).iloc[0])
        model_amount = score_to_amount(execution_score, cfg.min_dynamic_amount, cfg.max_dynamic_amount)
        amount = cap_amount_by_purchase_limit(model_amount, purchase_status)
        alerts.append(
            {
                "date": getattr(row, "date"),
                "alert_reasons": "；".join(reasons),
                "nav": getattr(row, "nav", np.nan),
                "fund_drawdown": fund_dd,
                "fund_drawdown_window": cfg.drawdown_window,
                "fund_all_time_drawdown": getattr(row, "all_time_drawdown", np.nan),
                "sp500_close": getattr(row, "sp500_close", np.nan),
                "sp500_drawdown_252": sp500_dd,
                "nasdaq_proxy": "QQQ",
                "nasdaq_proxy_close": getattr(row, "nasdaq_proxy_close", np.nan),
                "nasdaq_proxy_drawdown_252": nasdaq_dd,
                "usdcny": getattr(row, "usdcny", np.nan),
                "score": getattr(row, "score", np.nan),
                "execution_score": execution_score,
                "model_amount": model_amount,
                "suggested_amount": amount,
                "pause_state": getattr(row, "pause_state", ""),
                "pause_reason": getattr(row, "pause_reason", ""),
                "anti_smile_guard_active": getattr(row, "anti_smile_guard_active", False),
                "anti_smile_guard_reason": getattr(row, "anti_smile_guard_reason", ""),
            }
        )

    out = pd.DataFrame(alerts)
    if out.empty:
        return out
    return out.tail(max(1, int(cfg.alert_max_rows))).reset_index(drop=True)


def _validate_daily_backtest_input(df: pd.DataFrame, cfg: BacktestConfig) -> pd.Series:
    if df.empty:
        raise ValueError("daily backtest input is empty")
    required = {"date", "nav", "score"}
    missing = sorted(required.difference(df.columns))
    if missing:
        raise ValueError(f"daily backtest input missing columns: {missing}")

    dates = pd.to_datetime(df["date"], errors="coerce")
    if dates.isna().any():
        raise ValueError("daily backtest dates must be parseable")
    dates = dates.dt.normalize()
    if not dates.is_monotonic_increasing or dates.duplicated().any():
        raise ValueError("daily backtest dates must be strictly increasing and unique")

    nav = pd.to_numeric(df["nav"], errors="coerce")
    values = nav.to_numpy(dtype=float)
    if not np.isfinite(values).all() or not (values > 0).all():
        raise ValueError("daily backtest NAV must be finite and > 0")
    _validate_daily_config_amounts(cfg)
    return dates


def _run_personal_research_strategy(
    df: pd.DataFrame,
    spec: StrategySpec,
    cfg: BacktestConfig,
    *,
    contract: PersonalResearchContract,
    fee_schedule: FeeSchedule | None,
    purchase_constraints: pd.DataFrame | None,
) -> tuple[dict, pd.DataFrame]:
    """Run the explicit personal lot model while preserving legacy columns."""
    validated = contract.validate_frame(df, require_score=True)
    execution_frame = validated.copy()
    execution_nav = pd.to_numeric(execution_frame["unit_nav"], errors="coerce")
    execution_frame["nav"] = execution_nav.to_numpy(dtype=float)
    dates = _validate_daily_backtest_input(execution_frame, cfg)
    execution_score = _validated_execution_score(execution_frame, cfg)
    daily = execution_frame[["date", "nav", "score"]].copy()
    daily["date"] = dates.to_numpy()
    daily["nav"] = execution_nav.to_numpy(dtype=float)
    daily["score"] = pd.to_numeric(daily["score"], errors="coerce").to_numpy(dtype=float)
    daily["execution_score"] = execution_score.to_numpy(dtype=float)

    if spec.mode == "fixed":
        fixed_amount = spec.fixed_amount if spec.fixed_amount is not None else cfg.fixed_amount
        _validate_nonnegative_scalar(fixed_amount, "fixed_amount")
        daily["amount"] = float(fixed_amount)
    elif spec.mode == "dynamic":
        _validate_nonnegative_scalar(cfg.min_dynamic_amount, "min_dynamic_amount")
        _validate_nonnegative_scalar(cfg.max_dynamic_amount, "max_dynamic_amount")
        daily["amount"] = daily["execution_score"].map(
            lambda value: score_to_amount(value, cfg.min_dynamic_amount, cfg.max_dynamic_amount)
        )
    elif spec.mode == "pause_dynamic":
        if "pause_dynamic_amount" in execution_frame.columns:
            daily["amount"] = _validate_amount_values(
                execution_frame["pause_dynamic_amount"], "precomputed pause_dynamic_amount"
            ).to_numpy(dtype=float)
        else:
            guard = build_anti_smile_guard(execution_frame, cfg)
            pause_plan = pause_dynamic_amounts(
                daily["execution_score"],
                cfg,
                guard["anti_smile_guard_active"],
                guard["anti_smile_guard_reason"],
            )
            daily["amount"] = pause_plan["amount"].to_numpy(dtype=float)
    else:
        raise ValueError(f"未知策略模式: {spec.mode}")

    _validate_amount_values(daily["amount"], "strategy amount")
    if spec.daily_cap is not None:
        daily["amount"] = daily["amount"].clip(
            upper=_validate_nonnegative_scalar(spec.daily_cap, "daily_cap")
        )

    # A personal fee schedule is the only source that can make a fee a
    # confirmed net-return input.  Without it the gross replay still runs.
    buy_fee_rate = (
        float(fee_schedule.buy_rate)
        if fee_schedule is not None and fee_schedule.buy_rate is not None
        else 0.0
    )
    constraint_cfg = replace(cfg, fee_rate=buy_fee_rate)
    cash_budget = None if cfg.cash_budget is None else float(cfg.cash_budget)
    if purchase_constraints is not None:
        daily = _apply_purchase_constraints(
            daily,
            constraint_cfg,
            purchase_constraints,
            cash_budget,
        )
    elif cash_budget is not None:
        remaining_budget = cash_budget
        capped_amounts: list[float] = []
        budget_remaining: list[float] = []
        for raw_amount in pd.to_numeric(daily["amount"], errors="coerce").fillna(0.0):
            requested = max(float(raw_amount), 0.0)
            amount = min(requested, max(remaining_budget / (1.0 + buy_fee_rate), 0.0))
            remaining_budget = max(
                remaining_budget - amount - amount * buy_fee_rate,
                0.0,
            )
            capped_amounts.append(amount)
            budget_remaining.append(remaining_budget)
        daily["amount"] = capped_amounts
        daily["budget_remaining"] = budget_remaining
    _validate_amount_values(daily["amount"], "strategy amount")

    replay_frame = daily[["date", "nav", "score"]].copy()
    replay_frame["unit_nav"] = replay_frame["nav"]
    replay_frame.attrs = dict(validated.attrs)
    replay = calculate_personal_research_returns(
        replay_frame,
        daily["amount"],
        contract=contract,
        fee_schedule=fee_schedule,
    )
    result_daily = replay["daily"].copy()
    result_daily["signal_amount"] = daily["amount"].to_numpy(dtype=float)
    result_daily["execution_score"] = daily["execution_score"].to_numpy(dtype=float)
    result_daily.attrs["execution_nav_basis"] = "unit_nav"
    result_daily.attrs["research_only"] = True
    result_daily.attrs["production_allowed"] = False
    result_daily.attrs["calculation_status"] = replay.get(
        "calculation_status", "RESEARCH_CONTRACT_VERIFIED"
    )
    result_daily.attrs["source_evidence_status"] = replay.get(
        "source_evidence_status", "not_proven"
    )
    result_daily.attrs["gate_snapshot"] = dict(replay.get("gate_snapshot") or {})
    result_daily.attrs["input_manifest_sha256"] = replay.get("input_manifest_sha256")
    result_daily.attrs["timing_contract"] = dict(replay.get("timing_contract") or {})

    summary = dict(replay["summary"])
    closed_or_marked = summary.get("net_proceeds")
    gross_value = summary.get("gross_proceeds")
    gross_flows: list[tuple[pd.Timestamp, float]] = []
    net_flows: list[tuple[pd.Timestamp, float]] = []
    for lot in replay["lots"]:
        buy_date = pd.Timestamp(lot["buy_date"])
        buy_outflow = -float(lot["amount"])
        gross_flows.append((buy_date, buy_outflow))
        net_flows.append((buy_date, -(float(lot["amount"]) + float(lot.get("buy_fee") or 0.0))))
        if lot.get("status") == "closed":
            sell_date = pd.Timestamp(lot["sell_date"])
            gross_flows.append((sell_date, float(lot.get("gross_proceeds") or 0.0)))
            net_flows.append((sell_date, float(lot.get("net_proceeds") or lot.get("gross_proceeds") or 0.0)))
    gross_xirr = xirr(gross_flows)
    net_return_confirmed = summary.get("net_return_status") == "ok"
    net_xirr = xirr(net_flows) if net_return_confirmed else float("nan")
    summary.update(
        {
            "策略": spec.name,
            "execution_nav_basis": "unit_nav",
            "投入本金": round(float(summary.get("net_invested") or summary.get("gross_invested") or 0.0), 2),
            "期末市值": float(closed_or_marked if closed_or_marked is not None else gross_value or 0.0),
            "总收益率": summary.get("net_return")
            if summary.get("net_return") is not None
            else summary.get("gross_price_return"),
            "时间加权收益率": summary.get("net_twr")
            if summary.get("net_twr") is not None
            else summary.get("gross_twr"),
            "XIRR": net_xirr if net_return_confirmed and np.isfinite(net_xirr) else gross_xirr,
            "gross_XIRR": gross_xirr,
            "net_XIRR": net_xirr if net_return_confirmed and np.isfinite(net_xirr) else None,
            "gross_return_basis": "unit_nav_price_return",
            "net_return_status": summary.get("net_return_status"),
            "research_only": True,
            "production_allowed": False,
            "gate_unlock": False,
            "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
            "calculation_status": replay.get(
                "calculation_status", "RESEARCH_CONTRACT_VERIFIED"
            ),
            "source_evidence_status": replay.get("source_evidence_status", "not_proven"),
            "gate_snapshot": dict(replay.get("gate_snapshot") or {}),
            "input_manifest_sha256": replay.get("input_manifest_sha256"),
            "timing_contract": dict(replay.get("timing_contract") or {}),
            "lots": list(replay.get("lots") or []),
            "period_ledger": list(replay.get("period_ledger") or []),
            "daily_ledger": list(replay.get("daily_ledger") or []),
        }
    )
    return summary, result_daily


def run_strategy(
    df: pd.DataFrame,
    spec: StrategySpec,
    cfg: BacktestConfig,
    purchase_constraints: pd.DataFrame | None = None,
    *,
    research_contract: PersonalResearchContract | None = None,
    personal_contract: PersonalResearchContract | None = None,
    contract: PersonalResearchContract | None = None,
    fee_schedule: FeeSchedule | None = None,
) -> tuple[dict, pd.DataFrame]:
    """执行单个定投策略。"""
    explicit_contracts = [item for item in (research_contract, personal_contract, contract) if item is not None]
    if len({id(item) for item in explicit_contracts}) > 1:
        raise TypeError("provide only one personal research contract")
    selected_contract = (
        research_contract
        or personal_contract
        or contract
        or getattr(cfg, "personal_research_contract", None)
        or getattr(cfg, "research_contract", None)
    )
    personal_mode = (
        bool(getattr(cfg, "personal_research", False))
        or selected_contract is not None
        or fee_schedule is not None
        or getattr(cfg, "fee_schedule", None) is not None
    )
    if personal_mode:
        if selected_contract is None:
            selected_contract = DEFAULT_PERSONAL_RESEARCH_CONTRACT
        if not isinstance(selected_contract, PersonalResearchContract):
            raise TypeError("personal research contract must be PersonalResearchContract")
        selected_fee_schedule = fee_schedule or getattr(cfg, "fee_schedule", None)
        if selected_fee_schedule is not None and not isinstance(selected_fee_schedule, FeeSchedule):
            raise TypeError("fee_schedule must be FeeSchedule")
        return _run_personal_research_strategy(
            df,
            spec,
            cfg,
            contract=selected_contract,
            fee_schedule=selected_fee_schedule,
            purchase_constraints=purchase_constraints,
        )
    execution_frame = _with_execution_nav(df)
    dates = _validate_daily_backtest_input(execution_frame, cfg)
    execution_nav = _resolve_execution_nav(execution_frame)
    execution_score = _validated_execution_score(execution_frame, cfg)
    daily = execution_frame[["date", "nav", "score"]].copy()
    daily["date"] = dates.to_numpy()
    daily["nav"] = execution_nav.to_numpy(dtype=float)
    daily["score"] = pd.to_numeric(daily["score"], errors="coerce").to_numpy(dtype=float)
    daily.attrs["execution_nav_basis"] = "unit_nav"
    daily["nav_return"] = daily["nav"].pct_change(fill_method=None)
    daily["execution_score"] = execution_score.to_numpy(dtype=float)

    if spec.mode == "fixed":
        fixed_amount = spec.fixed_amount if spec.fixed_amount is not None else cfg.fixed_amount
        _validate_nonnegative_scalar(fixed_amount, "fixed_amount")
        daily["amount"] = float(fixed_amount)
    elif spec.mode == "dynamic":
        _validate_nonnegative_scalar(cfg.min_dynamic_amount, "min_dynamic_amount")
        _validate_nonnegative_scalar(cfg.max_dynamic_amount, "max_dynamic_amount")
        daily["amount"] = daily["execution_score"].map(
            lambda s: score_to_amount(s, cfg.min_dynamic_amount, cfg.max_dynamic_amount)
        )
    elif spec.mode == "pause_dynamic":
        if "pause_dynamic_amount" in execution_frame.columns:
            daily["amount"] = _validate_amount_values(
                execution_frame["pause_dynamic_amount"], "precomputed pause_dynamic_amount"
            ).to_numpy(dtype=float)
            daily["pause_state"] = execution_frame.get("pause_state", pd.Series("未知", index=execution_frame.index)).to_numpy()
            daily["pause_reason"] = execution_frame.get("pause_reason", pd.Series("", index=execution_frame.index)).to_numpy()
        else:
            anti_smile_guard = build_anti_smile_guard(execution_frame, cfg)
            pause_plan = pause_dynamic_amounts(
                daily["execution_score"],
                cfg,
                anti_smile_guard["anti_smile_guard_active"],
                anti_smile_guard["anti_smile_guard_reason"],
            )
            daily["amount"] = pause_plan["amount"].to_numpy()
            daily["pause_state"] = pause_plan["pause_state"].to_numpy()
            daily["pause_reason"] = pause_plan["pause_reason"].to_numpy()
    else:
        raise ValueError(f"未知策略模式: {spec.mode}")

    _validate_amount_values(daily["amount"], "strategy amount")
    if spec.daily_cap is not None:
        daily_cap = _validate_nonnegative_scalar(spec.daily_cap, "daily_cap")
        daily["amount"] = daily["amount"].clip(upper=float(daily_cap))
    _validate_amount_values(daily["amount"], "strategy amount")

    cash_budget = None if cfg.cash_budget is None else float(cfg.cash_budget)
    if purchase_constraints is not None:
        daily = _apply_purchase_constraints(daily, cfg, purchase_constraints, cash_budget)
    elif cash_budget is not None:
        remaining_budget = float(cash_budget)
        capped_amounts: list[float] = []
        budget_remaining: list[float] = []
        for amount in pd.to_numeric(daily["amount"], errors="coerce").fillna(0.0):
            available_amount = remaining_budget / (1.0 + float(cfg.fee_rate)) if cfg.fee_rate > 0 else remaining_budget
            buy_amount = float(min(max(float(amount), 0.0), max(available_amount, 0.0)))
            fee_amount = buy_amount * float(cfg.fee_rate)
            remaining_budget = max(remaining_budget - buy_amount - fee_amount, 0.0)
            capped_amounts.append(buy_amount)
            budget_remaining.append(remaining_budget)
        daily["amount"] = capped_amounts
        daily["budget_remaining"] = budget_remaining

    _validate_amount_values(daily["amount"], "strategy amount")

    daily["fee"] = daily["amount"] * cfg.fee_rate
    daily["cash_flow"] = daily["amount"] + daily["fee"]
    daily["shares_bought"] = daily["amount"] / daily["nav"]
    daily["total_shares"] = daily["shares_bought"].cumsum()
    daily["invested"] = daily["cash_flow"].cumsum()
    daily["market_value"] = daily["total_shares"] * daily["nav"]
    daily["profit"] = daily["market_value"] - daily["invested"]
    daily["return_pct"] = daily["market_value"] / daily["invested"] - 1
    previous_value = daily["market_value"].shift(1)
    previous_nav = daily["nav"].shift(1)
    start_value = previous_value.fillna(0.0)
    end_value_before_flow = start_value * (daily["nav"] / previous_nav)
    daily["portfolio_return"] = np.where(
        start_value > 0,
        (end_value_before_flow - start_value - daily["fee"]) / start_value,
        np.nan,
    )

    if cash_budget is not None:
        benchmark_budget = float(cash_budget)
    else:
        benchmark_daily_budget = spec.daily_cap if spec.daily_cap is not None else cfg.max_dynamic_amount
        benchmark_budget = float(len(daily) * benchmark_daily_budget)
    summary = performance_metrics(
        daily,
        daily["nav_return"],
        cfg,
        benchmark_budget=benchmark_budget,
    )
    summary["策略"] = spec.name
    summary["execution_nav_basis"] = "unit_nav"
    return summary, daily


def run_backtest(
    scored_df: pd.DataFrame,
    cfg: BacktestConfig,
    purchase_constraints: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    _validate_daily_config_amounts(cfg)
    execution_nav = _resolve_execution_nav(scored_df)
    execution_score = _validated_execution_score(scored_df, cfg)
    validated_df = scored_df.copy()
    validated_df["nav"] = execution_nav.to_numpy(dtype=float)
    validated_df["execution_score"] = execution_score.to_numpy(dtype=float)
    dynamic_amount = execution_score.map(
        lambda s: score_to_amount(s, cfg.min_dynamic_amount, cfg.max_dynamic_amount)
    )
    _validate_amount_values(dynamic_amount, "dynamic amount")
    equivalent_fixed_amount = float(dynamic_amount.mean())
    strategies = [
        StrategySpec(name=f"固定{cfg.fixed_amount:.0f}", mode="fixed", fixed_amount=cfg.fixed_amount),
        StrategySpec(name=f"等预算固定{equivalent_fixed_amount:.2f}", mode="fixed", fixed_amount=equivalent_fixed_amount),
        StrategySpec(name="QDII保守动态10-20", mode="dynamic"),
        StrategySpec(name="QDII低分暂停动态", mode="pause_dynamic"),
    ]

    summaries = []
    daily_parts = []
    for spec in strategies:
        summary, daily = run_strategy(validated_df, spec, cfg, purchase_constraints=purchase_constraints)
        summaries.append(summary)
        daily["strategy"] = spec.name
        daily_parts.append(daily)

    summary_df = pd.DataFrame(summaries)
    dynamic_budget = float(summary_df.loc[summary_df["策略"] == "QDII保守动态10-20", "投入本金"].iloc[0])
    summary_df["相对动态预算"] = summary_df["投入本金"] / dynamic_budget if dynamic_budget else np.nan
    benchmark_return = pd.to_numeric(summary_df["标的同期收益率"], errors="coerce").iloc[0]
    summary_df["相对标的收益率"] = pd.to_numeric(summary_df["总收益率"], errors="coerce") - benchmark_return
    summary_df["收益风险比"] = pd.to_numeric(summary_df["Calmar"], errors="coerce")
    summary_df["是否主策略"] = summary_df["策略"].eq(primary_strategy_name(cfg))
    daily_df = pd.concat(daily_parts, ignore_index=True)
    return summary_df, daily_df


def primary_strategy_name(cfg: BacktestConfig) -> str:
    if str(cfg.primary_strategy).lower() in ("pause", "pause_dynamic", "low_score_pause"):
        return "QDII低分暂停动态"
    return "QDII保守动态10-20"


def parse_int_list(value: str | None, default: Iterable[int]) -> tuple[int, ...]:
    if value is None:
        return tuple(int(v) for v in default)
    items = []
    for part in str(value).split(","):
        part = part.strip()
        if not part:
            continue
        items.append(int(part))
    return tuple(dict.fromkeys(items)) or tuple(int(v) for v in default)


def parse_float_list(value: str | None, default: Iterable[float]) -> tuple[float, ...]:
    if value is None:
        return tuple(float(v) for v in default)
    items = []
    for part in str(value).split(","):
        part = part.strip()
        if not part:
            continue
        items.append(float(part))
    return tuple(dict.fromkeys(items)) or tuple(float(v) for v in default)


def validate_optimization_grid(
    rolling_windows: Iterable[int],
    drawdown_windows: Iterable[int],
    signal_lags: Iterable[int],
    pause_thresholds: Iterable[float],
    pause_confirm_days: Iterable[int],
) -> tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...], tuple[float, ...], tuple[int, ...]]:
    rolling = tuple(
        sorted({int(v) for v in rolling_windows if OPT_ROLLING_WINDOW_RANGE[0] <= int(v) <= OPT_ROLLING_WINDOW_RANGE[1]})
    )
    drawdown = tuple(
        sorted({int(v) for v in drawdown_windows if OPT_DRAWDOWN_WINDOW_RANGE[0] <= int(v) <= OPT_DRAWDOWN_WINDOW_RANGE[1]})
    )
    lags = tuple(sorted({int(v) for v in signal_lags if 1 <= int(v) <= 3}))
    thresholds = tuple(
        sorted({float(v) for v in pause_thresholds if OPT_PAUSE_THRESHOLD_RANGE[0] <= float(v) <= OPT_PAUSE_THRESHOLD_RANGE[1]})
    )
    confirm_days = tuple(sorted({int(v) for v in pause_confirm_days if 2 <= int(v) <= 5}))
    if not rolling or not drawdown or not lags or not thresholds or not confirm_days:
        raise ValueError("寻优网格为空，请检查窗口、滞后或暂停阈值参数是否过于极端")
    return rolling, drawdown, lags, thresholds, confirm_days


def conservative_parameter_grid(
    base_fund_nav_signal_lag_days: int = DEFAULT_FUND_NAV_SIGNAL_LAG_DAYS,
    rolling_windows: Iterable[int] = CONSERVATIVE_OPT_ROLLING_WINDOWS,
    drawdown_windows: Iterable[int] = CONSERVATIVE_OPT_DRAWDOWN_WINDOWS,
    signal_lags: Iterable[int] = CONSERVATIVE_OPT_SIGNAL_LAGS,
    pause_thresholds: Iterable[float] = CONSERVATIVE_OPT_PAUSE_THRESHOLDS,
    pause_confirm_days: Iterable[int] = CONSERVATIVE_OPT_PAUSE_CONFIRM_DAYS,
) -> list[dict[str, float | int]]:
    """生成保守寻优网格，避免极端窗口、零滞后和过宽金额区间。"""
    rolling_windows, drawdown_windows, signal_lags, pause_thresholds, pause_confirm_days = validate_optimization_grid(
        rolling_windows,
        drawdown_windows,
        signal_lags,
        pause_thresholds,
        pause_confirm_days,
    )
    combos = []
    for rolling_window, drawdown_window, signal_lag, pause_threshold, confirm_days in product(
        rolling_windows,
        drawdown_windows,
        signal_lags,
        pause_thresholds,
        pause_confirm_days,
    ):
        if drawdown_window > rolling_window:
            continue
        combos.append(
            {
                "rolling_percentile_window": int(rolling_window),
                "drawdown_window": int(drawdown_window),
                "signal_lag_days": int(signal_lag),
                "fund_nav_signal_lag_days": int(max(signal_lag, base_fund_nav_signal_lag_days)),
                "pause_threshold": float(pause_threshold),
                "pause_confirm_days": int(confirm_days),
                "resume_threshold": float(pause_threshold + 5.0),
                "normal_threshold": float(pause_threshold + 10.0),
            }
        )
    return combos


def prepare_scored_for_config(nav_with_market: pd.DataFrame, cfg: BacktestConfig, fund_code: str | None = None) -> pd.DataFrame:
    _validate_daily_config_amounts(cfg)
    # An empty, schema-free frame is still useful to callers that inject a
    # mocked indicator builder.  There is no execution NAV to resolve in that
    # case; any actual NAV-bearing frame remains subject to the strict
    # unit_nav-only check below.
    if not nav_with_market.empty or any(
        column in nav_with_market.columns for column in ("unit_nav", "nav", "acc_nav", "adjusted_nav")
    ):
        nav_with_market = _with_execution_nav(nav_with_market)
    indicators = compute_indicators(nav_with_market, cfg.rolling_percentile_window, cfg.drawdown_window)

    # 加载共振评分（已算好存在 daily_factors 中）
    if fund_code:
        try:
            from core.db import load_daily_factors
            factors = load_daily_factors(fund_code, days=len(indicators) + 30)
            if not factors.empty and "resonance_score" in factors.columns:
                factors = factors[["snapshot_date", "resonance_score"]].copy()
                factors["date"] = pd.to_datetime(factors["snapshot_date"])
                factors = factors.drop_duplicates("date", keep="last")
                indicators["date"] = pd.to_datetime(indicators["date"])
                indicators = indicators.merge(
                    factors[["date", "resonance_score"]], on="date", how="left"
                )
                indicators["resonance_score"] = indicators["resonance_score"].fillna(50.0)
        except Exception:
            pass

    scored = compute_score(indicators)
    scored["execution_score"] = _validated_execution_score(scored, cfg).to_numpy(dtype=float)
    scored.attrs["execution_nav_basis"] = "unit_nav"
    anti_smile_guard = build_anti_smile_guard(scored, cfg)
    scored["anti_smile_guard_active"] = anti_smile_guard["anti_smile_guard_active"].to_numpy()
    scored["anti_smile_guard_reason"] = anti_smile_guard["anti_smile_guard_reason"].to_numpy()
    pause_plan = pause_dynamic_amounts(
        scored["execution_score"],
        cfg,
        scored["anti_smile_guard_active"],
        scored["anti_smile_guard_reason"],
    )
    scored["pause_dynamic_amount"] = pause_plan["amount"].to_numpy()
    scored["pause_state"] = pause_plan["pause_state"].to_numpy()
    scored["pause_reason"] = pause_plan["pause_reason"].to_numpy()
    return scored


def split_train_validation(df: pd.DataFrame, train_ratio: float = 0.60) -> tuple[pd.DataFrame, pd.DataFrame]:
    if df.empty:
        raise ValueError("没有可用于寻优的数据")
    train_ratio = min(max(float(train_ratio), 0.50), 0.75)
    split_idx = int(len(df) * float(train_ratio))
    split_idx = min(max(split_idx, 120), len(df) - 60)
    if split_idx <= 0 or split_idx >= len(df):
        raise ValueError("数据长度不足，无法做训练/验证切分")
    return df.iloc[:split_idx].reset_index(drop=True), df.iloc[split_idx:].reset_index(drop=True)


def split_train_validation_holdout(
    df: pd.DataFrame,
    train_ratio: float = 0.60,
    holdout_ratio: float = 0.20,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    if df.empty:
        raise ValueError("没有可用于寻优的数据")
    n_rows = len(df)
    min_train = 120 if n_rows >= 240 else max(30, int(n_rows * 0.45))
    min_validation = 60 if n_rows >= 240 else max(20, int(n_rows * 0.20))
    min_holdout = 60 if n_rows >= 240 else max(20, int(n_rows * 0.20))
    if n_rows < min_train + min_validation + min_holdout:
        raise ValueError("数据长度不足，无法做训练/验证/未参与寻优切分")

    train_ratio = min(max(float(train_ratio), 0.45), 0.70)
    holdout_ratio = min(max(float(holdout_ratio), 0.10), 0.30)
    max_holdout = n_rows - min_train - min_validation
    holdout_len = min(max(int(n_rows * holdout_ratio), min_holdout), max_holdout)
    max_train = n_rows - holdout_len - min_validation
    train_len = min(max(int(n_rows * train_ratio), min_train), max_train)
    validation_len = n_rows - train_len - holdout_len
    if train_len <= 0 or validation_len <= 0 or holdout_len <= 0:
        raise ValueError("数据长度不足，无法做训练/验证/未参与寻优切分")

    train_df = df.iloc[:train_len].reset_index(drop=True)
    validation_df = df.iloc[train_len: train_len + validation_len].reset_index(drop=True)
    holdout_df = df.iloc[train_len + validation_len:].reset_index(drop=True)
    return train_df, validation_df, holdout_df


def extract_strategy_summary(summary_df: pd.DataFrame, strategy_name: str) -> dict[str, object]:
    matched = summary_df[summary_df["策略"].eq(strategy_name)]
    if matched.empty:
        raise ValueError(f"寻优结果缺少策略: {strategy_name}")
    return matched.iloc[0].to_dict()


def optimization_objective(summary: dict[str, object], mode: str = "balanced") -> float:
    xirr_value = pd.to_numeric(pd.Series([summary.get("XIRR")]), errors="coerce").iloc[0]
    total_return = pd.to_numeric(pd.Series([summary.get("总收益率")]), errors="coerce").iloc[0]
    relative_return = pd.to_numeric(pd.Series([summary.get("相对标的收益率")]), errors="coerce").iloc[0]
    max_dd = pd.to_numeric(pd.Series([summary.get("最大回撤")]), errors="coerce").iloc[0]
    sharpe = pd.to_numeric(pd.Series([summary.get("Sharpe")]), errors="coerce").iloc[0]
    calmar = pd.to_numeric(pd.Series([summary.get("Calmar")]), errors="coerce").iloc[0]
    budget_use = pd.to_numeric(pd.Series([summary.get("资金利用率")]), errors="coerce").iloc[0]
    if pd.isna(xirr_value):
        xirr_value = -1.0
    if pd.isna(total_return):
        total_return = -1.0
    if pd.isna(relative_return):
        relative_return = -1.0
    if pd.isna(max_dd):
        max_dd = -1.0
    if pd.isna(sharpe):
        sharpe = 0.0
    if pd.isna(calmar):
        calmar = 0.0
    if pd.isna(budget_use):
        budget_use = 1.0
    if mode == "stable":
        # 辅仓稳健目标：少暴露、少回撤，不用高资金使用率硬换 XIRR。
        return float(
            0.22 * float(xirr_value)
            + 0.22 * float(calmar)
            + 0.18 * float(sharpe)
            + 0.18 * float(total_return)
            + 0.12 * float(relative_return)
            - 0.35 * abs(min(float(max_dd), 0.0))
            - 0.30 * max(0.0, float(budget_use) - 0.35)
            - 0.08 * max(0.0, 0.12 - float(budget_use))
        )
    # 保守均衡目标：收益风险比优先，惩罚深回撤和过低投入，避免只靠少买得到高 XIRR。
    return float(
        0.40 * float(xirr_value)
        + 0.30 * float(calmar)
        + 0.15 * float(sharpe)
        - 0.25 * abs(min(float(max_dd), 0.0))
        - 0.10 * max(0.0, 0.50 - float(budget_use))
    )


def run_parameter_optimization(
    nav_with_market: pd.DataFrame,
    cfg: BacktestConfig,
    train_ratio: float = 0.60,
    holdout_ratio: float = 0.20,
    rolling_windows: Iterable[int] = CONSERVATIVE_OPT_ROLLING_WINDOWS,
    drawdown_windows: Iterable[int] = CONSERVATIVE_OPT_DRAWDOWN_WINDOWS,
    signal_lags: Iterable[int] = CONSERVATIVE_OPT_SIGNAL_LAGS,
    pause_thresholds: Iterable[float] = CONSERVATIVE_OPT_PAUSE_THRESHOLDS,
    pause_confirm_days: Iterable[int] = CONSERVATIVE_OPT_PAUSE_CONFIRM_DAYS,
) -> pd.DataFrame:
    rows = []
    strategy_name = primary_strategy_name(cfg)
    for params in conservative_parameter_grid(
        cfg.fund_nav_signal_lag_days,
        rolling_windows=rolling_windows,
        drawdown_windows=drawdown_windows,
        signal_lags=signal_lags,
        pause_thresholds=pause_thresholds,
        pause_confirm_days=pause_confirm_days,
    ):
        opt_cfg = replace(cfg, **params)
        scored = prepare_scored_for_config(nav_with_market, opt_cfg, fund_code=cfg.fund_code)
        scored = filter_date_range(scored, cfg.start, cfg.end)
        train_df, validation_df, holdout_df = split_train_validation_holdout(
            scored,
            train_ratio=train_ratio,
            holdout_ratio=holdout_ratio,
        )
        train_summary, _ = run_backtest(train_df, opt_cfg)
        validation_summary, _ = run_backtest(validation_df, opt_cfg)
        holdout_summary, _ = run_backtest(holdout_df, opt_cfg)
        train_primary = extract_strategy_summary(train_summary, strategy_name)
        validation_primary = extract_strategy_summary(validation_summary, strategy_name)
        validation_dynamic = extract_strategy_summary(validation_summary, "QDII保守动态10-20")
        validation_pause = extract_strategy_summary(validation_summary, "QDII低分暂停动态")
        holdout_primary = extract_strategy_summary(holdout_summary, strategy_name)
        holdout_dynamic = extract_strategy_summary(holdout_summary, "QDII保守动态10-20")
        holdout_pause = extract_strategy_summary(holdout_summary, "QDII低分暂停动态")
        rows.append(
            {
                **params,
                "primary_strategy": strategy_name,
                "train_start": train_df["date"].iloc[0],
                "train_end": train_df["date"].iloc[-1],
                "validation_start": validation_df["date"].iloc[0],
                "validation_end": validation_df["date"].iloc[-1],
                "holdout_start": holdout_df["date"].iloc[0],
                "holdout_end": holdout_df["date"].iloc[-1],
                "holdout_rows": len(holdout_df),
                "train_xirr": train_primary.get("XIRR", np.nan),
                "train_sharpe": train_primary.get("Sharpe", np.nan),
                "train_calmar": train_primary.get("Calmar", np.nan),
                "train_max_drawdown": train_primary.get("最大回撤", np.nan),
                "train_budget_use": train_primary.get("资金利用率", np.nan),
                "validation_xirr": validation_primary.get("XIRR", np.nan),
                "validation_total_return": validation_primary.get("总收益率", np.nan),
                "validation_relative_return": validation_primary.get("相对标的收益率", np.nan),
                "validation_sharpe": validation_primary.get("Sharpe", np.nan),
                "validation_calmar": validation_primary.get("Calmar", np.nan),
                "validation_max_drawdown": validation_primary.get("最大回撤", np.nan),
                "validation_budget_use": validation_primary.get("资金利用率", np.nan),
                "validation_avg_daily_amount": validation_primary.get("平均每日投入", np.nan),
                "validation_invested": validation_primary.get("投入本金", np.nan),
                "validation_final_value": validation_primary.get("期末市值", np.nan),
                "validation_dynamic_xirr": validation_dynamic.get("XIRR", np.nan),
                "validation_dynamic_budget_use": validation_dynamic.get("资金利用率", np.nan),
                "validation_pause_xirr": validation_pause.get("XIRR", np.nan),
                "validation_pause_budget_use": validation_pause.get("资金利用率", np.nan),
                "holdout_xirr": holdout_primary.get("XIRR", np.nan),
                "holdout_total_return": holdout_primary.get("总收益率", np.nan),
                "holdout_relative_return": holdout_primary.get("相对标的收益率", np.nan),
                "holdout_sharpe": holdout_primary.get("Sharpe", np.nan),
                "holdout_calmar": holdout_primary.get("Calmar", np.nan),
                "holdout_max_drawdown": holdout_primary.get("最大回撤", np.nan),
                "holdout_budget_use": holdout_primary.get("资金利用率", np.nan),
                "holdout_avg_daily_amount": holdout_primary.get("平均每日投入", np.nan),
                "holdout_invested": holdout_primary.get("投入本金", np.nan),
                "holdout_final_value": holdout_primary.get("期末市值", np.nan),
                "holdout_dynamic_xirr": holdout_dynamic.get("XIRR", np.nan),
                "holdout_dynamic_budget_use": holdout_dynamic.get("资金利用率", np.nan),
                "holdout_pause_xirr": holdout_pause.get("XIRR", np.nan),
                "holdout_pause_budget_use": holdout_pause.get("资金利用率", np.nan),
                "objective_mode": cfg.optimization_objective_mode,
                "objective": optimization_objective(validation_primary, cfg.optimization_objective_mode),
            }
        )
    result = pd.DataFrame(rows)
    if result.empty:
        return result
    if cfg.optimization_objective_mode == "stable":
        sort_cols = [
            "objective",
            "validation_max_drawdown",
            "validation_relative_return",
            "validation_total_return",
            "validation_budget_use",
        ]
        ascending = [False, False, False, False, True]
    else:
        sort_cols = ["objective", "validation_calmar", "validation_sharpe", "validation_budget_use", "validation_max_drawdown"]
        ascending = [False, False, False, False, False]
    return result.sort_values(sort_cols, ascending=ascending).reset_index(drop=True)


def build_holdout_comparison(
    nav_with_market: pd.DataFrame,
    base_cfg: BacktestConfig,
    optimized_cfg: BacktestConfig,
    train_ratio: float = 0.60,
    holdout_ratio: float = 0.20,
) -> tuple[pd.DataFrame, pd.Timestamp, pd.Timestamp]:
    date_frame = filter_date_range(nav_with_market[["date"]].copy(), base_cfg.start, base_cfg.end)
    _, _, holdout_dates = split_train_validation_holdout(date_frame, train_ratio=train_ratio, holdout_ratio=holdout_ratio)
    holdout_start = pd.to_datetime(holdout_dates["date"].iloc[0])
    holdout_end = pd.to_datetime(holdout_dates["date"].iloc[-1])

    rows = []
    for config_label, cfg in (("未寻优基线", base_cfg), ("验证集最优", optimized_cfg)):
        scored = prepare_scored_for_config(nav_with_market, cfg, fund_code=cfg.fund_code)
        scored = filter_date_range(scored, cfg.start, cfg.end)
        scored_dates = pd.to_datetime(scored["date"], errors="coerce")
        holdout_mask = (scored_dates >= holdout_start) & (scored_dates <= holdout_end)
        holdout_df = scored.loc[holdout_mask].reset_index(drop=True)
        if holdout_df.empty:
            raise ValueError(f"{config_label} 在 holdout 区间没有可回测数据")

        summary_df, _ = run_backtest(holdout_df, cfg)
        primary = extract_strategy_summary(summary_df, primary_strategy_name(cfg))
        dynamic = extract_strategy_summary(summary_df, "QDII保守动态10-20")
        pause = extract_strategy_summary(summary_df, "QDII低分暂停动态")
        rows.append(
            {
                "config_label": config_label,
                "primary_strategy": primary_strategy_name(cfg),
                "holdout_start": holdout_start,
                "holdout_end": holdout_end,
                "holdout_rows": len(holdout_df),
                "holdout_xirr": primary.get("XIRR", np.nan),
                "holdout_total_return": primary.get("总收益率", np.nan),
                "holdout_relative_return": primary.get("相对标的收益率", np.nan),
                "holdout_sharpe": primary.get("Sharpe", np.nan),
                "holdout_calmar": primary.get("Calmar", np.nan),
                "holdout_max_drawdown": primary.get("最大回撤", np.nan),
                "holdout_budget_use": primary.get("资金利用率", np.nan),
                "holdout_avg_daily_amount": primary.get("平均每日投入", np.nan),
                "holdout_invested": primary.get("投入本金", np.nan),
                "holdout_final_value": primary.get("期末市值", np.nan),
                "holdout_dynamic_xirr": dynamic.get("XIRR", np.nan),
                "holdout_dynamic_budget_use": dynamic.get("资金利用率", np.nan),
                "holdout_pause_xirr": pause.get("XIRR", np.nan),
                "holdout_pause_budget_use": pause.get("资金利用率", np.nan),
            }
        )

    return pd.DataFrame(rows), holdout_start, holdout_end


def save_holdout_comparison_results(comparison_df: pd.DataFrame, cfg: BacktestConfig) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    output_path = RESULTS_DIR / f"{cfg.output_prefix}_{cfg.fund_code}_holdout_comparison.csv"
    comparison_df.to_csv(output_path, index=False, encoding="utf-8-sig")
    return output_path


def format_holdout_comparison_for_console(comparison_df: pd.DataFrame) -> pd.DataFrame:
    out = comparison_df.copy()
    if out.empty:
        return out
    if "holdout_start" in out.columns:
        out["holdout_start"] = pd.to_datetime(out["holdout_start"], errors="coerce").dt.date
    if "holdout_end" in out.columns:
        out["holdout_end"] = pd.to_datetime(out["holdout_end"], errors="coerce").dt.date
    percent_cols = [
        "holdout_xirr",
        "holdout_total_return",
        "holdout_relative_return",
        "holdout_max_drawdown",
        "holdout_budget_use",
        "holdout_dynamic_xirr",
        "holdout_dynamic_budget_use",
        "holdout_pause_xirr",
        "holdout_pause_budget_use",
    ]
    money_cols = [
        "holdout_avg_daily_amount",
        "holdout_invested",
        "holdout_final_value",
    ]
    float_cols = ["holdout_sharpe", "holdout_calmar"]
    for col in percent_cols:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").map(lambda x: "" if pd.isna(x) else f"{x:.2%}")
    for col in money_cols:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").map(lambda x: "" if pd.isna(x) else f"{x:.2f}")
    for col in float_cols:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").map(lambda x: "" if pd.isna(x) else f"{x:.4f}")
    if "holdout_rows" in out.columns:
        out["holdout_rows"] = pd.to_numeric(out["holdout_rows"], errors="coerce").fillna(0).astype(int)
    return out


def save_optimization_results(optimization_df: pd.DataFrame, cfg: BacktestConfig) -> Path:
    RESULTS_DIR.mkdir(exist_ok=True)
    output_path = RESULTS_DIR / f"{cfg.output_prefix}_{cfg.fund_code}_optimization.csv"
    optimization_df.to_csv(output_path, index=False, encoding="utf-8-sig")
    return output_path


def format_optimization_for_console(optimization_df: pd.DataFrame, top_n: int = 10) -> pd.DataFrame:
    percent_cols = [
        "train_xirr",
        "train_max_drawdown",
        "train_budget_use",
        "validation_xirr",
        "validation_total_return",
        "validation_relative_return",
        "validation_max_drawdown",
        "validation_budget_use",
        "validation_dynamic_xirr",
        "validation_dynamic_budget_use",
        "validation_pause_xirr",
        "validation_pause_budget_use",
        "holdout_xirr",
        "holdout_total_return",
        "holdout_relative_return",
        "holdout_max_drawdown",
        "holdout_budget_use",
        "holdout_dynamic_xirr",
        "holdout_dynamic_budget_use",
        "holdout_pause_xirr",
        "holdout_pause_budget_use",
    ]
    display_cols = [
        "objective_mode",
        "rolling_percentile_window",
        "drawdown_window",
        "signal_lag_days",
        "pause_threshold",
        "pause_confirm_days",
        "resume_threshold",
        "normal_threshold",
        "validation_xirr",
        "validation_sharpe",
        "validation_calmar",
        "validation_max_drawdown",
        "validation_budget_use",
        "validation_avg_daily_amount",
        "validation_relative_return",
        "validation_dynamic_xirr",
        "validation_pause_xirr",
        "holdout_start",
        "holdout_end",
        "holdout_rows",
        "holdout_xirr",
        "holdout_calmar",
        "holdout_max_drawdown",
        "holdout_budget_use",
        "holdout_relative_return",
        "holdout_dynamic_xirr",
        "holdout_pause_xirr",
        "objective",
    ]
    existing_cols = [col for col in display_cols if col in optimization_df.columns]
    out = optimization_df.head(top_n)[existing_cols].copy()
    for col in percent_cols:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").map(lambda x: "" if pd.isna(x) else f"{x:.2%}")
    numeric_cols = (
        "validation_avg_daily_amount",
        "validation_sharpe",
        "validation_calmar",
        "holdout_avg_daily_amount",
        "holdout_sharpe",
        "holdout_calmar",
        "objective",
    )
    for col in numeric_cols:
        if col in out.columns:
            out[col] = pd.to_numeric(out[col], errors="coerce").map(lambda x: "" if pd.isna(x) else f"{x:.4f}")
    if "holdout_rows" in out.columns:
        out["holdout_rows"] = pd.to_numeric(out["holdout_rows"], errors="coerce").fillna(0).astype(int)
    return out


def format_summary_for_console(summary_df: pd.DataFrame) -> pd.DataFrame:
    out = summary_df.copy()
    percent_cols = (
        "总收益率",
        "XIRR",
        "时间加权收益率",
        "年化收益率",
        "年化波动率",
        "最大回撤",
        "胜率",
        "标的同期收益率",
        "标的最大回撤",
        "预算使用率",
        "相对动态预算",
        "资金利用率",
        "相对标的收益率",
    )
    for col in percent_cols:
        if col in out.columns:
            out[col] = out[col].map(lambda x: "" if pd.isna(x) else f"{x:.2%}")
    for col in ("Sharpe", "Calmar", "换手/现金流强度", "平均仓位"):
        if col in out.columns:
            out[col] = out[col].map(lambda x: "" if pd.isna(x) else f"{x:.2f}")
    return out


_EXECUTION_REASON_OVERRIDE_KEYS = (
    "blocked_by_purchase_status",
    "blocked_by_min_purchase",
    "capped_by_daily_limit",
)


def _today_buy_reason(model_reason: object, primary_execution: dict[str, object]) -> object:
    execution_reason = primary_execution.get("execution_reason", "")
    if any(bool(primary_execution.get(key)) for key in _EXECUTION_REASON_OVERRIDE_KEYS):
        return execution_reason if str(execution_reason).strip() else model_reason
    return model_reason if str(model_reason).strip() else execution_reason


def save_outputs(
    scored_df: pd.DataFrame,
    summary_df: pd.DataFrame,
    daily_df: pd.DataFrame,
    cfg: BacktestConfig,
    purchase_status: dict[str, object] | None = None,
) -> Path:
    _validate_daily_config_amounts(cfg)
    scored_df = _with_execution_nav(scored_df)
    scored_df["execution_score"] = _validated_execution_score(scored_df, cfg).to_numpy(dtype=float)
    RESULTS_DIR.mkdir(exist_ok=True)
    prefix = f"{cfg.output_prefix}_{cfg.fund_code}"

    summary_df.to_csv(RESULTS_DIR / f"{prefix}_summary.csv", index=False, encoding="utf-8-sig")
    daily_df.to_csv(RESULTS_DIR / f"{prefix}_daily_backtest.csv", index=False, encoding="utf-8-sig")

    suggestion_cols = [
        "date",
        "nav",
        "score",
        "execution_score",
        "score_regime",
        "score_regime_raw",
        "score_fixed_weights",
        "fund_nav_score",
        "price_position_score",
        "trend_score",
        "kline_score",
        "flow_score",
        "vix_risk_score",
        "risk_appetite_score",
        "valuation_rate_score",
        "real_rate_score",
        "currency_score",
        "dxy_cycle_score",
        "growth_relative_score",
        "market_width_score",
        "credit_spread_score",
        "fund_premium_score",
        "ssf_sentiment_score",
        "qdii_purity_score",
        "score_weight_fund_nav",
        "score_weight_price_position",
        "score_weight_trend",
        "score_weight_kline",
        "score_weight_flow",
        "score_weight_risk_appetite",
        "score_weight_vix_risk",
        "score_weight_credit_spread",
        "score_weight_valuation_rate",
        "score_weight_real_rate",
        "score_weight_currency",
        "score_weight_growth_relative",
        "score_weight_market_width",
        "score_weight_fund_premium",
        "score_weight_ssf_sentiment",
        "score_weight_qdii_purity",
        "value_score",
        "drawdown_score",
        "momentum_score",
        "volatility_score",
        "sp500_score",
        "vix_score",
        "drawdown",
        "drawdown_window",
        "rolling_high",
        "all_time_high",
        "all_time_drawdown",
        "sp500_close",
        "sp500_cny_close",
        "market_price_used",
        "sp500_drawdown",
        "vix_close",
        "vix_change_20d",
        "us10y_yield",
        "us10y_real_yield",
        "us10y_real_yield_change_60d",
        "hy_credit_spread",
        "hy_credit_spread_change_20d",
        "sp500_pe",
        "sp500_forward_pe",
        "sp500_cape",
        "earnings_yield_gap",
        "usdcny",
        "usdcny_momentum_60d",
        "dxy_close",
        "dxy_source",
        "dxy_momentum_60d",
        "qqq_close",
        "nasdaq_proxy_close",
        "nasdaq_proxy_drawdown_252",
        "nasdaq_proxy_momentum_20d",
        "nasdaq_proxy_momentum_60d",
        "nasdaq_proxy_momentum_120d",
        "qqq_spy_ratio",
        "qqq_spy_ratio_spread",
        "qqq_spy_ratio_momentum_60d",
        "qdii_premium_pct",
        "qdii_purity",
        "equal_weight_ratio",
        "equal_weight_ratio_spread",
        "equal_weight_ratio_momentum_60d",
        "sp500_above_50dma_pct",
        "sp500_above_200dma_pct",
        "sp500_advance_decline_line",
        "sp500_ad_line_spread",
        "sp500_ad_line_momentum_60d",
        "sp500_new_highs_new_lows",
        "sp500_nhnl_zscore_60d",
        "market_drawdown_252",
        "market_ma200_deviation",
        "market_ma50_ma200_spread",
        "market_percentile_score",
        "market_momentum_20d",
        "market_momentum_60d",
        "market_momentum_120d",
        "rsi14",
        "bollinger_percent_b",
        "atr14_ratio",
        "market_volume",
        "volume_zscore_20d",
        "obv_momentum_20d",
        "mfi14",
        "cmf20",
        "momentum_20d",
        "momentum_60d",
        "momentum_120d",
        "volatility_20d",
        "volatility_60d",
        "sp500_momentum_20d",
        "sp500_momentum_60d",
        "sp500_momentum_120d",
        "anti_smile_guard_active",
        "anti_smile_guard_reason",
        "pause_dynamic_amount",
        "pause_state",
        "pause_reason",
    ]
    existing_cols = [col for col in suggestion_cols if col in scored_df.columns]
    suggestion = scored_df[existing_cols].copy()
    suggestion["执行评分_滞后"] = _validated_execution_score(scored_df, cfg).to_numpy(dtype=float)
    suggestion["模型建议金额_QDII保守10_20"] = suggestion["执行评分_滞后"].map(
        lambda s: score_to_amount(s, cfg.min_dynamic_amount, cfg.max_dynamic_amount)
    )
    suggestion["建议金额_QDII保守10_20"] = cap_latest_amount_by_purchase_limit(
        suggestion["模型建议金额_QDII保守10_20"],
        purchase_status,
    )
    if "pause_dynamic_amount" in scored_df.columns:
        suggestion["模型建议金额_低分暂停动态"] = _validate_amount_values(
            scored_df["pause_dynamic_amount"], "precomputed pause_dynamic_amount"
        ).to_numpy(dtype=float)
        suggestion["建议金额_低分暂停动态"] = cap_latest_amount_by_purchase_limit(
            suggestion["模型建议金额_低分暂停动态"],
            purchase_status,
        )
        suggestion["暂停状态"] = scored_df.get("pause_state", pd.Series("未知", index=scored_df.index)).to_numpy()
        suggestion["暂停原因"] = scored_df.get("pause_reason", pd.Series("", index=scored_df.index)).to_numpy()
    else:
        anti_smile_guard = build_anti_smile_guard(scored_df, cfg)
        suggestion["anti_smile_guard_active"] = anti_smile_guard["anti_smile_guard_active"].to_numpy()
        suggestion["anti_smile_guard_reason"] = anti_smile_guard["anti_smile_guard_reason"].to_numpy()
        pause_plan = pause_dynamic_amounts(
            suggestion["执行评分_滞后"],
            cfg,
            anti_smile_guard["anti_smile_guard_active"],
            anti_smile_guard["anti_smile_guard_reason"],
        )
        suggestion["模型建议金额_低分暂停动态"] = pause_plan["amount"].to_numpy()
        suggestion["建议金额_低分暂停动态"] = cap_latest_amount_by_purchase_limit(
            suggestion["模型建议金额_低分暂停动态"],
            purchase_status,
        )
        suggestion["暂停状态"] = pause_plan["pause_state"].to_numpy()
        suggestion["暂停原因"] = pause_plan["pause_reason"].to_numpy()
    if purchase_status:
        suggestion["基金简称"] = ""
        suggestion["申购状态"] = ""
        suggestion["赎回状态"] = ""
        suggestion["购买起点"] = np.nan
        suggestion["日累计限定金额"] = np.nan
        suggestion["接口日累计限定金额"] = np.nan
        suggestion["实操日累计限定金额"] = np.nan
        suggestion["申购限额来源"] = ""
        suggestion["申购手续费_pct"] = np.nan
        suggestion["申购状态净值日期"] = ""
        if not suggestion.empty:
            last_idx = suggestion.index[-1]
            interface_limit = purchase_status.get(
                "daily_purchase_limit_interface",
                purchase_status.get("daily_purchase_limit", np.nan),
            )
            effective_limit = purchase_status.get("daily_purchase_limit", np.nan)
            suggestion.loc[last_idx, "基金简称"] = purchase_status.get("fund_name", "")
            suggestion.loc[last_idx, "申购状态"] = purchase_status.get("purchase_status", "")
            suggestion.loc[last_idx, "赎回状态"] = purchase_status.get("redeem_status", "")
            suggestion.loc[last_idx, "购买起点"] = purchase_status.get("min_purchase_amount", np.nan)
            suggestion.loc[last_idx, "日累计限定金额"] = effective_limit
            suggestion.loc[last_idx, "接口日累计限定金额"] = interface_limit
            suggestion.loc[last_idx, "实操日累计限定金额"] = effective_limit
            suggestion.loc[last_idx, "申购限额来源"] = format_purchase_limit_source(
                purchase_status.get("purchase_limit_source", "接口")
            )
            suggestion.loc[last_idx, "申购手续费_pct"] = purchase_status.get("purchase_fee_pct", np.nan)
            suggestion.loc[last_idx, "申购状态净值日期"] = purchase_status.get("purchase_nav_report_date", "")
    suggestion.to_csv(RESULTS_DIR / f"{prefix}_daily_suggestion.csv", index=False, encoding="utf-8-sig")
    risk_alerts = build_risk_alerts(scored_df, cfg, purchase_status)
    risk_alerts.to_csv(RESULTS_DIR / f"{prefix}_risk_alerts.csv", index=False, encoding="utf-8-sig")

    latest_row = suggestion.tail(1).copy()
    dynamic_model_amount = pd.to_numeric(latest_row["模型建议金额_QDII保守10_20"], errors="coerce").iloc[0]
    dynamic_buy_amount = pd.to_numeric(latest_row["建议金额_QDII保守10_20"], errors="coerce").iloc[0]
    pause_model_amount = pd.to_numeric(latest_row["模型建议金额_低分暂停动态"], errors="coerce").iloc[0]
    pause_buy_amount = pd.to_numeric(latest_row["建议金额_低分暂停动态"], errors="coerce").iloc[0]
    if cfg.primary_strategy == "pause_dynamic":
        recommended_strategy = "QDII低分暂停动态"
        recommended_amount = pause_buy_amount
        alternate_amount = dynamic_buy_amount
        primary_model_amount = pause_model_amount
        primary_buy_amount = pause_buy_amount
    else:
        recommended_strategy = "QDII保守动态"
        recommended_amount = dynamic_buy_amount
        alternate_amount = pause_buy_amount
        primary_model_amount = dynamic_model_amount
        primary_buy_amount = dynamic_buy_amount
    interface_limit = np.nan
    effective_limit = np.nan
    limit_source_text = ""
    if purchase_status:
        interface_limit = purchase_status.get(
            "daily_purchase_limit_interface",
            purchase_status.get("daily_purchase_limit", np.nan),
        )
        effective_limit = purchase_status.get("daily_purchase_limit", np.nan)
        limit_source_text = format_purchase_limit_source(purchase_status.get("purchase_limit_source", "接口"))
    primary_execution = purchase_execution_status(primary_model_amount, purchase_status)
    dynamic_execution = purchase_execution_status(dynamic_model_amount, purchase_status)
    pause_execution = purchase_execution_status(pause_model_amount, purchase_status)
    latest_pause_reason = latest_row["暂停原因"].iloc[0] if "暂停原因" in latest_row.columns else ""
    today_reason = _today_buy_reason(latest_pause_reason, primary_execution)
    latest_recommendation = pd.DataFrame(
        [
            {
                "date": latest_row["date"].iloc[0],
                "recommended_strategy": recommended_strategy,
                "recommended_amount": recommended_amount,
                "alternate_amount": alternate_amount,
                "primary_strategy_name": primary_strategy_name(cfg),
                "primary_model_amount": primary_model_amount,
                "primary_buy_amount": primary_buy_amount,
                "dynamic_model_amount": dynamic_model_amount,
                "dynamic_buy_amount": dynamic_buy_amount,
                "pause_model_amount": pause_model_amount,
                "pause_buy_amount": pause_buy_amount,
                "cash_budget": cfg.cash_budget if cfg.cash_budget is not None else np.nan,
                "pause_state": latest_row["暂停状态"].iloc[0] if "暂停状态" in latest_row.columns else "",
                "pause_reason": latest_pause_reason,
                "anti_smile_guard_active": latest_row["anti_smile_guard_active"].iloc[0]
                if "anti_smile_guard_active" in latest_row.columns
                else False,
                "anti_smile_guard_reason": latest_row["anti_smile_guard_reason"].iloc[0]
                if "anti_smile_guard_reason" in latest_row.columns
                else "",
                "score": pd.to_numeric(latest_row["score"], errors="coerce").iloc[0],
                "execution_score": pd.to_numeric(latest_row["执行评分_滞后"], errors="coerce").iloc[0],
                "score_regime": latest_row["score_regime"].iloc[0] if "score_regime" in latest_row.columns else "",
                "score_regime_raw": latest_row["score_regime_raw"].iloc[0] if "score_regime_raw" in latest_row.columns else "",
                "rolling_percentile_window": cfg.rolling_percentile_window,
                "drawdown_window": cfg.drawdown_window,
                "signal_lag_days": cfg.signal_lag_days,
                "pause_threshold": cfg.pause_threshold,
                "pause_confirm_days": cfg.pause_confirm_days,
                "anti_smile_guard": cfg.anti_smile_guard,
                "anti_smile_action": cfg.anti_smile_action,
                "anti_smile_min_drawdown": cfg.anti_smile_min_drawdown,
                "anti_smile_trend_threshold": cfg.anti_smile_trend_threshold,
                "anti_smile_resume_trend": cfg.anti_smile_resume_trend,
                "score_fixed_weights": pd.to_numeric(
                    latest_row.get("score_fixed_weights", pd.Series([np.nan])), errors="coerce"
                ).iloc[0],
                "nav": pd.to_numeric(latest_row["nav"], errors="coerce").iloc[0],
                "interface_purchase_limit": interface_limit,
                "effective_purchase_limit": effective_limit,
                "purchase_limit_source": limit_source_text,
                "execution_reason": primary_execution["execution_reason"],
                "is_purchasable": primary_execution["is_purchasable"],
                "blocked_by_purchase_status": primary_execution["blocked_by_purchase_status"],
                "blocked_by_min_purchase": primary_execution["blocked_by_min_purchase"],
                "capped_by_daily_limit": primary_execution["capped_by_daily_limit"],
                "dynamic_execution_reason": dynamic_execution["execution_reason"],
                "pause_execution_reason": pause_execution["execution_reason"],
            }
        ]
    )
    latest_path = RESULTS_DIR / f"{prefix}_latest_recommendation.csv"
    latest_recommendation.to_csv(latest_path, index=False, encoding="utf-8-sig")
    simple_path = RESULTS_DIR / f"{prefix}_today_buy_amount.csv"
    latest_simple = pd.DataFrame(
        [
            {
                "date": latest_row["date"].iloc[0],
                "fund_code": cfg.fund_code,
                "action": "暂停/不买" if primary_buy_amount <= 0 else f"买入 {primary_buy_amount:.0f} 元",
                "buy_amount": primary_buy_amount,
                "model_amount": primary_model_amount,
                "strategy": primary_strategy_name(cfg),
                "pause_state": latest_row["暂停状态"].iloc[0] if "暂停状态" in latest_row.columns else "",
                "reason": today_reason,
                "model_reason": latest_pause_reason,
                "execution_reason": primary_execution["execution_reason"],
                "anti_smile": latest_row["anti_smile_guard_active"].iloc[0]
                if "anti_smile_guard_active" in latest_row.columns
                else False,
                "anti_smile_reason": latest_row["anti_smile_guard_reason"].iloc[0]
                if "anti_smile_guard_reason" in latest_row.columns
                else "",
                "limit": effective_limit,
                "limit_source": limit_source_text,
                "nav": pd.to_numeric(latest_row["nav"], errors="coerce").iloc[0],
                "score": pd.to_numeric(latest_row["score"], errors="coerce").iloc[0],
                "execution_score": pd.to_numeric(latest_row["执行评分_滞后"], errors="coerce").iloc[0],
            }
        ]
    )
    latest_simple.to_csv(simple_path, index=False, encoding="utf-8-sig")
    legacy_simple_path = RESULTS_DIR / "today_buy_amount.csv"
    latest_simple.to_csv(legacy_simple_path, index=False, encoding="utf-8-sig")
    return simple_path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="基金动态定投回测系统")
    parser.add_argument("--fund", default="017641", help="基金代码，默认 017641")
    parser.add_argument("--fund-name", default="", help="基金名称，仅用于输出说明")
    parser.add_argument("--start", default=None, help="开始日期，如 2020-01-01")
    parser.add_argument("--end", default=None, help="结束日期，如 2026-06-15")
    parser.add_argument("--fixed", type=float, default=10.0, help="固定定投金额，默认 10")
    parser.add_argument("--min-dynamic", type=float, default=10.0, help="动态定投最小金额，默认 10")
    parser.add_argument("--max-dynamic", type=float, default=20.0, help="动态定投最大金额，默认 20")
    parser.add_argument("--cash-budget", type=float, default=None, help="总预算上限，用于资金利用率和总投入约束")
    parser.add_argument(
        "--primary-strategy",
        default="dynamic",
        choices=["dynamic", "pause_dynamic"],
        help="主策略：dynamic=每日都投，pause_dynamic=低分可暂停",
    )
    parser.add_argument("--signal-lag-days", type=int, default=1, help="评分信号滞后交易日数，默认 1，避免同日净值前视")
    parser.add_argument(
        "--fund-nav-signal-lag-days",
        type=int,
        default=DEFAULT_FUND_NAV_SIGNAL_LAG_DAYS,
        help="基金净值信号可见性滞后交易日数，默认 1；执行评分取它和 --signal-lag-days 的较大值",
    )
    parser.add_argument("--fee-rate", type=float, default=0.0, help="每次申购费率，默认 0，如 0.001 表示 0.1%%")
    parser.add_argument("--risk-free-rate", type=float, default=0.0, help="Sharpe 使用的年化无风险利率，默认 0")
    parser.add_argument("--rolling-window", type=int, default=756, help="估值滚动分位窗口，默认 756 个交易日")
    parser.add_argument(
        "--drawdown-window",
        type=int,
        default=DEFAULT_DRAWDOWN_WINDOW,
        help=f"基金滚动窗口回撤窗口，默认 {DEFAULT_DRAWDOWN_WINDOW} 个交易日",
    )
    parser.add_argument(
        "--pause-threshold",
        type=float,
        default=DEFAULT_PAUSE_THRESHOLD,
        help=f"低分暂停阈值，默认 {DEFAULT_PAUSE_THRESHOLD}",
    )
    parser.add_argument(
        "--pause-confirm-days",
        type=int,
        default=DEFAULT_PAUSE_CONFIRM_DAYS,
        help=f"连续多少个低分交易日后暂停，默认 {DEFAULT_PAUSE_CONFIRM_DAYS}",
    )
    parser.add_argument(
        "--resume-threshold",
        type=float,
        default=DEFAULT_RESUME_THRESHOLD,
        help=f"暂停后恢复最低额买入阈值，默认 {DEFAULT_RESUME_THRESHOLD}",
    )
    parser.add_argument(
        "--normal-threshold",
        type=float,
        default=DEFAULT_NORMAL_THRESHOLD,
        help=f"恢复正常动态买入阈值，默认 {DEFAULT_NORMAL_THRESHOLD}",
    )
    parser.add_argument(
        "--anti-smile-guard",
        action="store_true",
        default=DEFAULT_ANTI_SMILE_GUARD,
        help="开启防左侧微笑曲线风控：下跌通道未确认企稳时压低或暂停暂停动态策略金额",
    )
    parser.add_argument(
        "--anti-smile-min-drawdown",
        type=float,
        default=DEFAULT_ANTI_SMILE_MIN_DRAWDOWN,
        help=f"防微笑触发的最小回撤阈值，默认 {DEFAULT_ANTI_SMILE_MIN_DRAWDOWN}",
    )
    parser.add_argument(
        "--anti-smile-trend-threshold",
        type=float,
        default=DEFAULT_ANTI_SMILE_TREND_THRESHOLD,
        help=f"防微笑触发的趋势分弱势阈值，默认 {DEFAULT_ANTI_SMILE_TREND_THRESHOLD}",
    )
    parser.add_argument(
        "--anti-smile-resume-trend",
        type=float,
        default=DEFAULT_ANTI_SMILE_RESUME_TREND,
        help=f"防微笑解除所需趋势分阈值，默认 {DEFAULT_ANTI_SMILE_RESUME_TREND}",
    )
    parser.add_argument(
        "--anti-smile-action",
        default=DEFAULT_ANTI_SMILE_ACTION,
        choices=["min", "pause"],
        help="防微笑触发后的动作：min=最低额；pause=暂停，默认 min",
    )
    parser.add_argument("--alert-lookback-days", type=int, default=60, help="风险报警回看自然日数，默认 60")
    parser.add_argument("--alert-max-rows", type=int, default=12, help="风险报警最多输出行数，默认 12")
    parser.add_argument("--fund-drawdown-alert", type=float, default=-0.08, help="基金滚动窗口回撤报警阈值，默认 -0.08")
    parser.add_argument("--sp500-drawdown-alert", type=float, default=-0.05, help="标普500回撤报警阈值，默认 -0.05")
    parser.add_argument("--nasdaq-drawdown-alert", type=float, default=-0.07, help="纳指代理 QQQ 回撤报警阈值，默认 -0.07")
    parser.add_argument(
        "--market-csv",
        default=DEFAULT_MARKET_CSV,
        help="可选本地市场数据 CSV；不传则使用接口源，支持 sp500/vix/usdcny/dxy/qqq/spy/rsp/credit/tips 等列",
    )
    parser.add_argument(
        "--valuation-csv",
        default=DEFAULT_VALUATION_CSV,
        help=f"可选本地标普500估值 CSV；不传则使用接口/Shiller 自动源，可传 {LOCAL_VALUATION_CSV}",
    )
    parser.add_argument(
        "--breadth-csv",
        default=DEFAULT_BREADTH_CSV,
        help=f"可选本地标普500市场宽度 CSV；不传则使用 RSP/SPY 或中性分，可传 {LOCAL_BREADTH_CSV}",
    )
    parser.add_argument(
        "--fund-purchase-csv",
        default=DEFAULT_FUND_PURCHASE_CSV,
        help="可选本地基金申购状态 CSV；不传则使用接口源，支持申购状态/日累计限定金额/购买起点",
    )
    parser.add_argument(
        "--qdii-premium-csv",
        default=DEFAULT_QDII_PREMIUM_CSV,
        help="可选本地 QDII 溢价 CSV；不传则使用接口源，支持 qdii_premium_pct/溢价率",
    )
    parser.add_argument(
        "--fast-daily",
        action="store_true",
        help="日建议快速模式：跳过外部可选因子接口，缺失项使用中性分或本地 CSV",
    )
    parser.add_argument(
        "--daily-purchase-limit",
        type=float,
        default=None,
        help="实操日申购限额覆盖；017641 默认按当前渠道 20 元处理",
    )
    parser.add_argument(
        "--us-market-data-lag-days",
        type=int,
        default=DEFAULT_US_MARKET_DATA_LAG_DAYS,
        help="美股日频市场数据可用性滞后天数，默认 1",
    )
    parser.add_argument(
        "--market-data-lag-days",
        type=int,
        default=None,
        help="旧参数兼容：同时设置美股市场数据滞后天数",
    )
    parser.add_argument(
        "--fx-data-lag-days",
        type=int,
        default=DEFAULT_FX_DATA_LAG_DAYS,
        help="美元人民币汇率可用性滞后天数，默认 1",
    )
    parser.add_argument(
        "--local-data-lag-days",
        type=int,
        default=DEFAULT_LOCAL_DATA_LAG_DAYS,
        help="本地 CSV / QDII 溢价可用性滞后天数，默认 1",
    )
    parser.add_argument(
        "--macro-data-lag-days",
        type=int,
        default=DEFAULT_MACRO_DATA_LAG_DAYS,
        help="宏观/FRED 数据可用性滞后天数，默认 1",
    )
    parser.add_argument(
        "--shiller-data-lag-days",
        type=int,
        default=DEFAULT_SHILLER_DATA_LAG_DAYS,
        help="Shiller 估值数据可用性滞后天数，默认 30",
    )
    parser.add_argument("--optimize", action="store_true", help="执行保守参数寻优，输出训练/验证结果")
    parser.add_argument("--optimize-top-n", type=int, default=10, help="寻优结果控制台输出前 N 名，默认 10")
    parser.add_argument("--optimize-train-ratio", type=float, default=0.60, help="寻优训练集比例，默认 0.60")
    parser.add_argument("--optimize-holdout-ratio", type=float, default=0.20, help="寻优后未参与寻优对比区间比例，默认 0.20")
    parser.add_argument("--optimize-rolling-windows", default=None, help="寻优滚动窗口，如 150,250")
    parser.add_argument("--optimize-drawdown-windows", default=None, help="寻优回撤窗口，如 126,150,250")
    parser.add_argument("--optimize-signal-lags", default=None, help="寻优信号滞后，如 1,2")
    parser.add_argument("--optimize-pause-thresholds", default=None, help="寻优暂停阈值，如 32.5,35,37.5")
    parser.add_argument("--optimize-pause-confirm-days", default=None, help="寻优暂停确认日数，如 2,3")
    parser.add_argument(
        "--optimization-objective-mode",
        default="balanced",
        choices=OPTIMIZATION_OBJECTIVE_MODES,
        help="寻优目标：balanced=收益风险均衡；stable=辅仓稳定优先、惩罚过高资金暴露",
    )
    parser.add_argument("--demo", action="store_true", help="使用演示数据，不访问网络")
    parser.add_argument("--output-prefix", default="fund_dca", help="输出文件名前缀")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    cfg = BacktestConfig(
        fund_code=args.fund,
        start=args.start,
        end=args.end,
        fixed_amount=args.fixed,
        min_dynamic_amount=args.min_dynamic,
        max_dynamic_amount=args.max_dynamic,
        cash_budget=args.cash_budget,
        primary_strategy=args.primary_strategy,
        rolling_percentile_window=args.rolling_window,
        drawdown_window=args.drawdown_window,
        signal_lag_days=args.signal_lag_days,
        fee_rate=args.fee_rate,
        risk_free_rate=args.risk_free_rate,
        output_prefix=args.output_prefix,
        market_csv=args.market_csv,
        valuation_csv=args.valuation_csv,
        breadth_csv=args.breadth_csv,
        fund_purchase_csv=args.fund_purchase_csv,
        qdii_premium_csv=args.qdii_premium_csv,
        fast_daily=args.fast_daily,
        daily_purchase_limit=args.daily_purchase_limit,
        us_market_data_lag_days=args.market_data_lag_days if args.market_data_lag_days is not None else args.us_market_data_lag_days,
        fx_data_lag_days=args.fx_data_lag_days,
        local_data_lag_days=args.local_data_lag_days,
        macro_data_lag_days=args.macro_data_lag_days,
        shiller_data_lag_days=args.shiller_data_lag_days,
        fund_nav_signal_lag_days=args.fund_nav_signal_lag_days,
        alert_lookback_days=args.alert_lookback_days,
        alert_max_rows=args.alert_max_rows,
        fund_drawdown_alert=args.fund_drawdown_alert,
        sp500_drawdown_alert=args.sp500_drawdown_alert,
        nasdaq_drawdown_alert=args.nasdaq_drawdown_alert,
        pause_threshold=args.pause_threshold,
        pause_confirm_days=args.pause_confirm_days,
        resume_threshold=args.resume_threshold,
        normal_threshold=args.normal_threshold,
        anti_smile_guard=args.anti_smile_guard,
        anti_smile_min_drawdown=args.anti_smile_min_drawdown,
        anti_smile_trend_threshold=args.anti_smile_trend_threshold,
        anti_smile_resume_trend=args.anti_smile_resume_trend,
        anti_smile_action=args.anti_smile_action,
        optimization_objective_mode=args.optimization_objective_mode,
    )

    if args.demo:
        nav_df = make_demo_nav()
        market_df = make_demo_market()
        purchase_status = {
            "fund_name": "演示基金",
            "purchase_status": "开放申购",
            "redeem_status": "开放赎回",
            "min_purchase_amount": cfg.min_dynamic_amount,
            "daily_purchase_limit": np.nan,
            "purchase_fee_pct": np.nan,
            "purchase_nav_report_date": "",
        }
        print("使用演示净值和市场数据运行回测。")
    else:
        nav_df = fetch_fund_nav_from_akshare(cfg.fund_code)
        market_df = fetch_market_data(
            cfg.market_csv,
            cfg.valuation_csv,
            cfg.breadth_csv,
            cfg.qdii_premium_csv,
            cfg.fund_code,
            cfg.us_market_data_lag_days,
            cfg.fx_data_lag_days,
            cfg.local_data_lag_days,
            cfg.macro_data_lag_days,
            cfg.shiller_data_lag_days,
            cfg.fast_daily,
        )
        try:
            purchase_status = fetch_fund_purchase_status_from_csv(cfg.fund_purchase_csv, cfg.fund_code)
            if purchase_status is None:
                purchase_status = fetch_fund_purchase_status(cfg.fund_code)
        except Exception as exc:
            purchase_status = None
            print(f"基金申购状态获取失败，后续仅使用实操限额覆盖（如有）：{exc}")
        print(f"已获取基金 {cfg.fund_code} 净值数据：{len(nav_df)} 条。")
        print(f"已获取标普500市场数据：{len(market_df)} 条。")

    purchase_status = apply_purchase_limit_override(purchase_status, cfg.fund_code, cfg.daily_purchase_limit)
    nav_df = add_market_indicators(nav_df, market_df)

    if args.optimize:
        print("\n开始保守参数寻优：")
        base_cfg_before_optimization = cfg
        rolling_windows = parse_int_list(args.optimize_rolling_windows, CONSERVATIVE_OPT_ROLLING_WINDOWS)
        drawdown_windows = parse_int_list(args.optimize_drawdown_windows, CONSERVATIVE_OPT_DRAWDOWN_WINDOWS)
        signal_lags = parse_int_list(args.optimize_signal_lags, CONSERVATIVE_OPT_SIGNAL_LAGS)
        pause_thresholds = parse_float_list(args.optimize_pause_thresholds, CONSERVATIVE_OPT_PAUSE_THRESHOLDS)
        pause_confirm_days = parse_int_list(args.optimize_pause_confirm_days, CONSERVATIVE_OPT_PAUSE_CONFIRM_DAYS)
        print(
            f"主策略：{primary_strategy_name(cfg)}；"
            f"寻优目标 {cfg.optimization_objective_mode}；"
            f"信号滞后 {signal_lags} 天；回撤窗口 {drawdown_windows}；分位窗口 {rolling_windows}；"
            f"暂停阈值 {pause_thresholds}；训练/验证/未参与寻优按时间顺序切分。"
        )
        optimization = run_parameter_optimization(
            nav_df,
            cfg,
            args.optimize_train_ratio,
            holdout_ratio=args.optimize_holdout_ratio,
            rolling_windows=rolling_windows,
            drawdown_windows=drawdown_windows,
            signal_lags=signal_lags,
            pause_thresholds=pause_thresholds,
            pause_confirm_days=pause_confirm_days,
        )
        optimization_path = save_optimization_results(optimization, cfg)
        if optimization.empty:
            print("寻优没有产生结果。")
        else:
            print(f"寻优组合数：{len(optimization)}")
            print(
                f"训练/验证/未参与寻优："
                f"{optimization['train_start'].iloc[0].date()} 至 {optimization['train_end'].iloc[0].date()} / "
                f"{optimization['validation_start'].iloc[0].date()} 至 {optimization['validation_end'].iloc[0].date()} / "
                f"{optimization['holdout_start'].iloc[0].date()} 至 {optimization['holdout_end'].iloc[0].date()}"
            )
            print("验证期排名前列：")
            print(format_optimization_for_console(optimization, args.optimize_top_n).to_string(index=False))
            best = optimization.iloc[0]
            best_params = {
                "rolling_percentile_window": int(best["rolling_percentile_window"]),
                "drawdown_window": int(best["drawdown_window"]),
                "signal_lag_days": int(best["signal_lag_days"]),
                "fund_nav_signal_lag_days": int(best["fund_nav_signal_lag_days"]),
                "pause_threshold": float(best["pause_threshold"]),
                "pause_confirm_days": int(best["pause_confirm_days"]),
                "resume_threshold": float(best["resume_threshold"]),
                "normal_threshold": float(best["normal_threshold"]),
            }
            cfg = replace(cfg, **best_params)
            print(
                "已采用验证期第一名参数："
                f"分位窗口 {cfg.rolling_percentile_window}；"
                f"回撤窗口 {cfg.drawdown_window}；"
                f"信号滞后 {cfg.signal_lag_days}；"
                f"暂停阈值 {cfg.pause_threshold:.1f}。"
            )
            holdout_comparison, _, _ = build_holdout_comparison(
                nav_df,
                base_cfg_before_optimization,
                cfg,
                train_ratio=args.optimize_train_ratio,
                holdout_ratio=args.optimize_holdout_ratio,
            )
            holdout_path = save_holdout_comparison_results(holdout_comparison, cfg)
            print("未参与寻优区间对比：")
            print(format_holdout_comparison_for_console(holdout_comparison).to_string(index=False))
            print(f"未参与寻优对比已保存到：{holdout_path}")
        print(f"寻优结果已保存到：{optimization_path}")

    scored = prepare_scored_for_config(nav_df, cfg, fund_code=cfg.fund_code)
    scored = filter_date_range(scored, cfg.start, cfg.end)
    summary, daily = run_backtest(scored, cfg)
    latest_recommendation_path = save_outputs(scored, summary, daily, cfg, purchase_status)

    latest = scored.iloc[-1]
    latest_model_amount = score_to_amount(latest["execution_score"], cfg.min_dynamic_amount, cfg.max_dynamic_amount)
    latest_amount = cap_amount_by_purchase_limit(latest_model_amount, purchase_status)
    latest_pause_model_amount = float(latest["pause_dynamic_amount"]) if "pause_dynamic_amount" in scored.columns else 0.0
    latest_pause_amount = cap_amount_by_purchase_limit(latest_pause_model_amount, purchase_status)
    latest_pause_state = str(latest["pause_state"]) if "pause_state" in scored.columns else "未知"
    latest_pause_reason = str(latest.get("pause_reason", ""))
    latest_anti_smile_active = bool(latest.get("anti_smile_guard_active", False))
    latest_anti_smile_reason = str(latest.get("anti_smile_guard_reason", ""))
    latest_primary_model_amount = latest_pause_model_amount if cfg.primary_strategy == "pause_dynamic" else latest_model_amount
    latest_primary_amount = latest_pause_amount if cfg.primary_strategy == "pause_dynamic" else latest_amount
    latest_primary_execution = purchase_execution_status(latest_primary_model_amount, purchase_status)
    alternate_amount = latest_amount if cfg.primary_strategy == "pause_dynamic" else latest_pause_amount
    remaining_budget = np.nan
    if cfg.cash_budget is not None and not daily.empty:
        primary_daily = daily[daily["strategy"].eq(primary_strategy_name(cfg))]
        if not primary_daily.empty and "budget_remaining" in primary_daily.columns:
            remaining_budget = pd.to_numeric(primary_daily["budget_remaining"], errors="coerce").iloc[-1]

    print("\n回测汇总：")
    print(format_summary_for_console(summary).to_string(index=False))
    print("\n最新建议：")
    if args.fund_name:
        print(f"基金：{args.fund_name}（{cfg.fund_code}）")
    print(f"日期：{latest['date'].date()}")
    print(f"单位净值：{latest['nav']:.4f}")
    print(f"综合评分：{latest['score']:.2f}")
    regime_labels = {
        "normal": "正常/震荡",
        "strong_bull": "强趋势牛市",
        "panic": "恐慌/深回撤",
    }
    current_regime = str(latest.get("score_regime", "normal"))
    raw_regime = str(latest.get("score_regime_raw", current_regime))
    regime_label = regime_labels.get(current_regime, "未知")
    raw_regime_text = ""
    if raw_regime != current_regime:
        raw_regime_text = f"；瞬时状态 {regime_labels.get(raw_regime, '未知')}"
    print(
        f"评分状态：{regime_label}{raw_regime_text}；"
        f"静态权重分 {latest.get('score_fixed_weights', np.nan):.2f}"
    )
    print(
        "当前权重："
        f"趋势 {latest.get('score_weight_trend', np.nan):.0%}；"
        f"风险偏好 {latest.get('score_weight_risk_appetite', np.nan):.0%}；"
        f"估值利率 {latest.get('score_weight_valuation_rate', np.nan):.0%}；"
        f"VIX {latest.get('score_weight_vix_risk', np.nan):.0%}；"
        f"信用利差 {latest.get('score_weight_credit_spread', np.nan):.0%}；"
        f"成长相对强弱 {latest.get('score_weight_growth_relative', np.nan):.0%}"
    )
    print(
        "评分明细："
        f"基金净值 {latest['fund_nav_score']:.2f}；"
        f"价格位置 {latest['price_position_score']:.2f}；"
        f"趋势动量 {latest['trend_score']:.2f}；"
        f"K线 {latest['kline_score']:.2f}；"
        f"量价资金 {latest['flow_score']:.2f}；"
        f"风险偏好 {latest['risk_appetite_score']:.2f}；"
        f"估值利率 {latest['valuation_rate_score']:.2f}；"
        f"实际利率 {latest['real_rate_score']:.2f}；"
        f"汇率 {latest['currency_score']:.2f}；"
        f"成长相对强弱 {latest['growth_relative_score']:.2f}；"
        f"市场宽度 {latest['market_width_score']:.2f}；"
        f"基金溢价 {latest['fund_premium_score']:.2f}；"
        f"社保情绪 {latest['ssf_sentiment_score']:.2f}；"
        f"QDII纯度 {latest['qdii_purity_score']:.2f}"
    )
    print(
        "关键因子："
        f"USDCNY {latest.get('usdcny', np.nan):.4f}；"
        f"美元指数 {latest.get('dxy_close', np.nan):.2f}（{latest.get('dxy_source', '未知来源')}）；"
        f"高收益信用利差 {latest.get('hy_credit_spread', np.nan):.2f}；"
        f"10年实际利率 {latest.get('us10y_real_yield', np.nan):.2f}；"
        f"QQQ/SPY {latest.get('qqq_spy_ratio', np.nan):.4f}；"
        f"QDII溢价 {latest.get('qdii_premium_pct', np.nan):.2f}%；"
        f"社保宽度比 {latest.get('ssf_breadth', np.nan):.2f}；"
        f"QDII纯度比 {latest.get('qdii_purity', np.nan):.2%}"
    )

    # ── 背离信号检测 ──
    divergence_warnings: list[str] = []
    qqq_spy_spread = latest.get("qqq_spy_ratio_spread", np.nan)
    mkt_m60 = latest.get("market_momentum_60d", np.nan)
    fund_m60 = latest.get("momentum_60d", np.nan)
    premium = latest.get("qdii_premium_pct", np.nan)

    # DXY 流动性冲击检测（领先指标）
    dxy_close = latest.get("dxy_close", np.nan)
    if len(scored) >= 5 and pd.notna(dxy_close):
        dxy_3d = dxy_close / scored["dxy_close"].iloc[-4] - 1 if pd.notna(scored["dxy_close"].iloc[-4]) else np.nan
        dxy_5d = dxy_close / scored["dxy_close"].iloc[-6] - 1 if len(scored) >= 6 and pd.notna(scored["dxy_close"].iloc[-6]) else np.nan
        if pd.notna(dxy_3d) and dxy_3d >= 0.03:
            divergence_warnings.append(f"⚠ DXY流动性冲击：美元指数3日暴拉{dxy_3d:.1%}（雷曼级信号）")
        elif pd.notna(dxy_5d) and dxy_5d >= 0.05:
            divergence_warnings.append(f"⚠ DXY流动性冲击：美元指数5日暴拉{dxy_5d:.1%}（极端信号）")

    # 科技 vs 大盘背离：QQQ/SPY 偏离 MA200 > 8% 且大盘在涨
    if pd.notna(qqq_spy_spread) and pd.notna(mkt_m60):
        if qqq_spy_spread < -0.08 and mkt_m60 > 0:
            divergence_warnings.append(f"科技股背离：QQQ/SPY低于200日线{qqq_spy_spread:.1%}，大盘60日涨{mkt_m60:.1%}")
        elif qqq_spy_spread > 0.12 and mkt_m60 < 0:
            divergence_warnings.append(f"科技股过热：QQQ/SPY高于200日线{qqq_spy_spread:.1%}，大盘60日跌{mkt_m60:.1%}")

    # 基金 vs 大盘背离：基金动量和大盘动量方向相反
    if pd.notna(fund_m60) and pd.notna(mkt_m60):
        if fund_m60 < -0.05 and mkt_m60 > 0.05:
            divergence_warnings.append(f"基金跑输大盘：基金60日跌{fund_m60:.1%}，大盘涨{mkt_m60:.1%}")
        elif fund_m60 > 0.10 and mkt_m60 < -0.05:
            divergence_warnings.append(f"基金逆势上涨：基金60日涨{fund_m60:.1%}，大盘跌{mkt_m60:.1%}（警惕补跌）")

    # 溢价排雷：溢价扩张 + NAV 下跌 = 散户在接盘
    if pd.notna(premium) and pd.notna(fund_m60):
        if premium > 5.0:
            divergence_warnings.append(f"🚨 溢价{premium:.1%}极高，散户疯狂追涨，立即回避")
        elif premium > 3.0 and fund_m60 < 0:
            divergence_warnings.append(f"⛔ 溢价追跌：溢价{premium:.1%}+净值跌{fund_m60:.1%}，散户抄底接盘")
        elif premium > 2.0 and fund_m60 < -0.05:
            divergence_warnings.append(f"⚠ 溢价{premium:.1%}+净值跌{fund_m60:.1%}，警惕溢价抹平")

    if divergence_warnings:
        print("背离警告：" + "；".join(divergence_warnings))
    else:
        print("背离信号：无")
    effective_signal_lag = max(int(cfg.signal_lag_days), int(cfg.fund_nav_signal_lag_days))
    print(
        f"执行评分：{latest['execution_score']:.2f}"
        f"（实际滞后 {effective_signal_lag} 个交易日；"
        f"综合评分 {cfg.signal_lag_days}，基金净值 {cfg.fund_nav_signal_lag_days}）"
    )
    print(
        "数据滞后："
        f"美股 {cfg.us_market_data_lag_days} 天；"
        f"汇率 {cfg.fx_data_lag_days} 天；"
        f"本地 {cfg.local_data_lag_days} 天；"
        f"宏观 {cfg.macro_data_lag_days} 天；"
        f"Shiller {cfg.shiller_data_lag_days} 天"
    )
    if purchase_status:
        interface_limit = purchase_status.get(
            "daily_purchase_limit_interface",
            purchase_status.get("daily_purchase_limit", np.nan),
        )
        effective_limit = purchase_status.get("daily_purchase_limit", np.nan)
        limit_source = format_purchase_limit_source(purchase_status.get("purchase_limit_source", "接口"))
        print(
            "基金申购状态："
            f"{purchase_status.get('purchase_status', '未知')}；"
            f"接口日累计限定金额 {interface_limit} 元；"
            f"实操日累计限定金额 {effective_limit} 元；"
            f"限额来源 {limit_source}；"
            f"购买起点 {purchase_status.get('min_purchase_amount', np.nan)} 元"
        )
    print("今日可执行建议：")
    print(
        f"主策略 {primary_strategy_name(cfg)}：模型值 {latest_primary_model_amount:.0f}，"
        f"实际可买 {latest_primary_amount:.0f} 元/日；"
        f"{latest_primary_execution['execution_reason']}"
    )
    if pd.notna(remaining_budget):
        print(f"剩余预算：{remaining_budget:.2f} 元（初始预算 {cfg.cash_budget:.2f} 元）")
    print(
        f"暂停策略：模型值 {latest_pause_model_amount:.0f}，实际可买 {latest_pause_amount:.0f} 元/日，"
        f"状态 {latest_pause_state}"
    )
    if cfg.anti_smile_guard:
        anti_smile_text = "触发" if latest_anti_smile_active else "未触发"
        print(
            "防微笑风控："
            f"{anti_smile_text}；动作 {cfg.anti_smile_action}；"
            f"{latest_anti_smile_reason or latest_pause_reason or '无'}"
        )
    print(f"备选策略：实际可买 {alternate_amount:.0f} 元/日")
    risk_alerts = build_risk_alerts(scored, cfg, purchase_status)
    print("\n风险报警：")
    if risk_alerts.empty:
        print(f"最近 {cfg.alert_lookback_days} 天未触发基金/标普/纳指代理回撤报警。")
    else:
        alert_view = risk_alerts[
            [
                "date",
                "alert_reasons",
                "nav",
                "fund_drawdown",
                "fund_drawdown_window",
                "fund_all_time_drawdown",
                "sp500_close",
                "sp500_drawdown_252",
                "nasdaq_proxy_close",
                "nasdaq_proxy_drawdown_252",
                "usdcny",
                "suggested_amount",
                "pause_state",
                "pause_reason",
                "anti_smile_guard_active",
                "anti_smile_guard_reason",
            ]
        ].copy()
        for col in ("fund_drawdown", "fund_all_time_drawdown", "sp500_drawdown_252", "nasdaq_proxy_drawdown_252"):
            alert_view[col] = pd.to_numeric(alert_view[col], errors="coerce").map(lambda x: "" if pd.isna(x) else f"{x:.2%}")
        print(alert_view.to_string(index=False))
    print(f"\n今天只看这个文件：{latest_recommendation_path}")
    print(f"完整结果已保存到：{RESULTS_DIR}")


if __name__ == "__main__":
    main()
