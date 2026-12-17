"""评分计算：指标生成、因子评分、牛熊判断、金额映射。"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.config import (
    DEFAULT_DAILY_PURCHASE_LIMIT_OVERRIDES,
    DEFAULT_DRAWDOWN_WINDOW, DEFAULT_PAUSE_THRESHOLD, DEFAULT_PAUSE_CONFIRM_DAYS,
    DEFAULT_RESUME_THRESHOLD, DEFAULT_NORMAL_THRESHOLD,
    DEFAULT_ANTI_SMILE_GUARD, DEFAULT_ANTI_SMILE_MIN_DRAWDOWN,
    DEFAULT_ANTI_SMILE_TREND_THRESHOLD, DEFAULT_ANTI_SMILE_RESUME_TREND,
    DEFAULT_ANTI_SMILE_ACTION,
    PANIC_ENTER_DRAWDOWN, PANIC_EXIT_DRAWDOWN,
    PANIC_ENTER_VIX, PANIC_EXIT_VIX,
    PANIC_ENTER_CREDIT_SPREAD, PANIC_EXIT_CREDIT_SPREAD,
    DXY_SHOCK_3D_THRESHOLD, DXY_SHOCK_5D_THRESHOLD,
    STRONG_BULL_ENTER_DRAWDOWN, STRONG_BULL_EXIT_DRAWDOWN,
    STRONG_BULL_ENTER_MA200_DEVIATION, STRONG_BULL_EXIT_MA200_DEVIATION,
    STRONG_BULL_ENTER_VIX, STRONG_BULL_EXIT_VIX,
    SCORE_COMPONENTS, NORMAL_SCORE_WEIGHTS, STRONG_BULL_SCORE_WEIGHTS, PANIC_SCORE_WEIGHTS,
    VALUATION_ABSOLUTE_WEIGHT, VALUATION_RELATIVE_WINDOW,
    BacktestConfig,
)
from core.utils import (
    scale_clip, clean_score, weighted_score, rolling_percentile_low_is_good,
    rolling_zscore, first_available_series,
    relative_strength_index, average_true_range, on_balance_volume,
    money_flow_index, chaikin_money_flow, rolling_drawdown,
)


# ── 市场指标 ─────────────────────────────────────────────────────────────────

def add_market_indicators(nav_df: pd.DataFrame, market_df: pd.DataFrame | None = None) -> pd.DataFrame:
    df = nav_df.copy().sort_values("date")
    if market_df is not None and not market_df.empty:
        market = market_df.copy().sort_values("date")
        df = pd.merge_asof(df, market, on="date", direction="backward")

    if "sp500_close" in df.columns:
        df["sp500_high"] = df["sp500_close"].cummax()
        df["sp500_drawdown"] = df["sp500_close"] / df["sp500_high"] - 1
        for days in (20, 60, 120):
            df[f"sp500_momentum_{days}d"] = df["sp500_close"].pct_change(days, fill_method=None)
    else:
        df["sp500_close"] = np.nan
        df["sp500_drawdown"] = np.nan
        for days in (20, 60, 120):
            df[f"sp500_momentum_{days}d"] = np.nan

    if "vix_close" not in df.columns:
        df["vix_close"] = np.nan

    if "usdcny" in df.columns:
        df["sp500_cny_close"] = df["sp500_close"] * df["usdcny"]
        if "sp500_open" in df.columns:
            df["sp500_cny_open"] = df["sp500_open"] * df["usdcny"]
        if "sp500_high_price" in df.columns:
            df["sp500_cny_high_price"] = df["sp500_high_price"] * df["usdcny"]
        if "sp500_low_price" in df.columns:
            df["sp500_cny_low_price"] = df["sp500_low_price"] * df["usdcny"]

    market_close = first_available_series(df, ["sp500_cny_close", "sp500_close"])
    market_high = first_available_series(df, ["sp500_cny_high_price", "sp500_high_price", "sp500_cny_close", "sp500_close"])
    market_low = first_available_series(df, ["sp500_cny_low_price", "sp500_low_price", "sp500_cny_close", "sp500_close"])
    market_volume = first_available_series(df, ["sp500_volume", "spy_volume", "rsp_volume"])
    market_return = market_close.pct_change(fill_method=None)

    df["market_price_used"] = market_close
    df["market_return"] = market_return
    df["market_high_252"] = market_close.rolling(252, min_periods=60).max()
    df["market_drawdown_252"] = market_close / df["market_high_252"] - 1
    df["market_ma50"] = market_close.rolling(50, min_periods=25).mean()
    df["market_ma200"] = market_close.rolling(200, min_periods=80).mean()
    df["market_ma200_deviation"] = market_close / df["market_ma200"] - 1
    df["market_ma50_ma200_spread"] = df["market_ma50"] / df["market_ma200"] - 1
    df["market_percentile_score"] = rolling_percentile_low_is_good(market_close, 756)
    for days in (20, 60, 120):
        df[f"market_momentum_{days}d"] = market_close.pct_change(days, fill_method=None)

    price_drawdown_score = scale_clip(-df["market_drawdown_252"], 0.03, 0.25)
    ma200_discount_score = scale_clip(-df["market_ma200_deviation"], -0.08, 0.20)
    df["price_position_score"] = weighted_score(
        [(price_drawdown_score, 0.40), (df["market_percentile_score"], 0.35), (ma200_discount_score, 0.25)],
        df.index,
    )

    m20_score = scale_clip(-df["market_momentum_20d"], -0.06, 0.10)
    m60_score = scale_clip(-df["market_momentum_60d"], -0.12, 0.18)
    m120_guard = scale_clip(df["market_momentum_120d"], -0.25, 0.08)
    ma_trend_score = scale_clip(df["market_ma50_ma200_spread"], -0.08, 0.06)
    df["trend_score"] = weighted_score(
        [(m20_score, 0.25), (m60_score, 0.25), (m120_guard, 0.25), (ma_trend_score, 0.25)],
        df.index,
    )

    df["rsi14"] = relative_strength_index(market_close, 14)
    bb_mid = market_close.rolling(20, min_periods=20).mean()
    bb_std = market_close.rolling(20, min_periods=20).std()
    df["bollinger_percent_b"] = (market_close - (bb_mid - 2 * bb_std)) / (4 * bb_std).replace(0, np.nan)
    df["atr14"] = average_true_range(market_high, market_low, market_close, 14)
    df["atr14_ratio"] = df["atr14"] / market_close
    rsi_score = scale_clip(70 - df["rsi14"], 0, 40)
    bollinger_score = scale_clip(1 - df["bollinger_percent_b"], 0, 1)
    atr_score = scale_clip(df["atr14_ratio"], 0.01, 0.05, invert=True)
    df["kline_score"] = weighted_score([(rsi_score, 0.45), (bollinger_score, 0.35), (atr_score, 0.20)], df.index)

    df["market_volume"] = market_volume
    df["volume_zscore_20d"] = rolling_zscore(np.log(market_volume.replace(0, np.nan)), 20)
    df["obv"] = on_balance_volume(market_close, market_volume)
    # OBV is cumulative and can cross zero; pct_change can flip the sign or
    # divide by zero. Normalize the 20-day OBV change by total traded volume so
    # the signal is bounded and preserves the direction of net flow.
    volume_20d = market_volume.rolling(20, min_periods=20).sum().replace(0, np.nan)
    df["obv_momentum_20d"] = (df["obv"].diff(20) / volume_20d).replace(
        [np.inf, -np.inf], np.nan
    )
    df["mfi14"] = money_flow_index(market_high, market_low, market_close, market_volume, 14)
    df["cmf20"] = chaikin_money_flow(market_high, market_low, market_close, market_volume, 20)
    capitulation = pd.Series(np.where(market_return < 0, df["volume_zscore_20d"], -df["volume_zscore_20d"]), index=df.index)
    volume_score = scale_clip(capitulation, -1.0, 2.0)
    mfi_score = scale_clip(80 - df["mfi14"], 0, 60)
    cmf_score = scale_clip(df["cmf20"], -0.20, 0.20)
    obv_score = scale_clip(df["obv_momentum_20d"], -0.08, 0.08)
    df["flow_score"] = weighted_score([(mfi_score, 0.35), (cmf_score, 0.25), (volume_score, 0.20), (obv_score, 0.20)], df.index)

    df["vix_change_20d"] = df["vix_close"].pct_change(20, fill_method=None)
    vix_level_score = scale_clip(df["vix_close"], 12, 35)
    vix_change_score = scale_clip(df["vix_change_20d"], -0.10, 0.80)
    vix_zone_score = pd.Series(np.select(
        [df["vix_close"] >= 40, df["vix_close"] >= 30, df["vix_close"] >= 20],
        [100.0, 85.0, 55.0], default=25.0,
    ), index=df.index)
    df["vix_risk_score"] = weighted_score([(vix_level_score, 0.50), (vix_change_score, 0.25), (vix_zone_score, 0.25)], df.index)
    df["vix_score"] = df["vix_risk_score"]

    for col in ("sp500_pe", "sp500_forward_pe", "sp500_cape"):
        if col not in df.columns:
            df[col] = np.nan
    us10y = df["us10y_yield"] if "us10y_yield" in df.columns else pd.Series(np.nan, index=df.index)
    pe_for_yield = first_available_series(df, ["sp500_pe", "sp500_cape"])
    df["earnings_yield_gap"] = 100 / pe_for_yield - us10y
    pe_score = adaptive_valuation_score(df["sp500_pe"], 15, 30)
    cape_score = adaptive_valuation_score(df["sp500_cape"], 20, 38)
    rate_score = scale_clip(us10y, 2.0, 5.5, invert=True)
    gap_score = scale_clip(df["earnings_yield_gap"], -1.0, 3.0)
    df["valuation_rate_score"] = weighted_score(
        [(pe_score, 0.35), (cape_score, 0.30), (rate_score, 0.20), (gap_score, 0.15)],
        df.index,
    )

    real_yield = df["us10y_real_yield"] if "us10y_real_yield" in df.columns else pd.Series(np.nan, index=df.index)
    df["us10y_real_yield_change_60d"] = real_yield.diff(60)
    real_yield_level_score = scale_clip(real_yield, -0.5, 2.5, invert=True)
    real_yield_change_score = scale_clip(df["us10y_real_yield_change_60d"], -0.6, 0.8, invert=True)
    df["real_rate_score"] = weighted_score([(real_yield_level_score, 0.70), (real_yield_change_score, 0.30)], df.index)

    if "usdcny" not in df.columns:
        df["usdcny"] = np.nan
    if "dxy_close" not in df.columns:
        df["dxy_close"] = np.nan
    df["usdcny_momentum_60d"] = df["usdcny"].pct_change(60, fill_method=None)
    df["dxy_momentum_60d"] = df["dxy_close"].pct_change(60, fill_method=None)
    usdcny_percentile_score = rolling_percentile_low_is_good(df["usdcny"], 756)
    usdcny_momentum_score = scale_clip(-df["usdcny_momentum_60d"], -0.04, 0.04)
    dxy_percentile_score = rolling_percentile_low_is_good(df["dxy_close"], 756)
    dxy_momentum_score = scale_clip(-df["dxy_momentum_60d"], -0.05, 0.05)
    df["dxy_cycle_score"] = weighted_score([(dxy_percentile_score, 0.60), (dxy_momentum_score, 0.40)], df.index)
    df["currency_score"] = weighted_score(
        [(usdcny_percentile_score, 0.40), (usdcny_momentum_score, 0.25), (df["dxy_cycle_score"], 0.35)],
        df.index,
    )

    if "hy_credit_spread" not in df.columns:
        df["hy_credit_spread"] = np.nan
    df["hy_credit_spread_change_20d"] = df["hy_credit_spread"].diff(20)
    credit_level_score = scale_clip(df["hy_credit_spread"], 3.0, 8.0)
    credit_change_score = scale_clip(df["hy_credit_spread_change_20d"], -0.4, 1.5)
    df["credit_spread_score"] = weighted_score([(credit_level_score, 0.70), (credit_change_score, 0.30)], df.index)
    df["risk_appetite_score"] = weighted_score([(df["vix_risk_score"], 0.55), (df["credit_spread_score"], 0.45)], df.index)

    if {"qqq_close", "spy_close"}.issubset(df.columns):
        df["nasdaq_proxy_close"] = df["qqq_close"]
        df["nasdaq_proxy_high_252"] = df["nasdaq_proxy_close"].rolling(252, min_periods=60).max()
        df["nasdaq_proxy_drawdown_252"] = df["nasdaq_proxy_close"] / df["nasdaq_proxy_high_252"] - 1
        for days in (20, 60, 120):
            df[f"nasdaq_proxy_momentum_{days}d"] = df["nasdaq_proxy_close"].pct_change(days, fill_method=None)
        df["qqq_spy_ratio"] = df["qqq_close"] / df["spy_close"]
        df["qqq_spy_ratio_ma200"] = df["qqq_spy_ratio"].rolling(200, min_periods=80).mean()
        df["qqq_spy_ratio_spread"] = df["qqq_spy_ratio"] / df["qqq_spy_ratio_ma200"] - 1
        df["qqq_spy_ratio_momentum_60d"] = df["qqq_spy_ratio"].pct_change(60, fill_method=None)
    else:
        df["nasdaq_proxy_close"] = np.nan
        df["nasdaq_proxy_drawdown_252"] = np.nan
        for days in (20, 60, 120):
            df[f"nasdaq_proxy_momentum_{days}d"] = np.nan
        df["qqq_spy_ratio"] = np.nan
        df["qqq_spy_ratio_spread"] = np.nan
        df["qqq_spy_ratio_momentum_60d"] = np.nan
    qqq_spread_score = scale_clip(-df["qqq_spy_ratio_spread"], -0.12, 0.18)
    qqq_momentum_score = scale_clip(-df["qqq_spy_ratio_momentum_60d"], -0.10, 0.16)
    qqq_guard_score = scale_clip(df["qqq_spy_ratio_momentum_60d"], -0.20, 0.08)
    df["growth_relative_score"] = weighted_score(
        [(qqq_spread_score, 0.45), (qqq_momentum_score, 0.35), (qqq_guard_score, 0.20)],
        df.index,
    )

    if {"rsp_close", "spy_close"}.issubset(df.columns):
        df["equal_weight_ratio"] = df["rsp_close"] / df["spy_close"]
        df["equal_weight_ratio_ma200"] = df["equal_weight_ratio"].rolling(200, min_periods=80).mean()
        df["equal_weight_ratio_spread"] = df["equal_weight_ratio"] / df["equal_weight_ratio_ma200"] - 1
        df["equal_weight_ratio_momentum_60d"] = df["equal_weight_ratio"].pct_change(60, fill_method=None)
    else:
        df["equal_weight_ratio"] = np.nan
        df["equal_weight_ratio_spread"] = np.nan
        df["equal_weight_ratio_momentum_60d"] = np.nan
    for col in ("sp500_above_50dma_pct", "sp500_above_200dma_pct", "sp500_advance_decline_line", "sp500_new_highs_new_lows"):
        if col not in df.columns:
            df[col] = np.nan
    df["sp500_ad_line_ma200"] = df["sp500_advance_decline_line"].rolling(200, min_periods=80).mean()
    ad_line_base = df["sp500_ad_line_ma200"].abs().replace(0, np.nan)
    ad_line_lag = df["sp500_advance_decline_line"].shift(60).abs().replace(0, np.nan)
    df["sp500_ad_line_spread"] = (df["sp500_advance_decline_line"] - df["sp500_ad_line_ma200"]) / ad_line_base
    df["sp500_ad_line_momentum_60d"] = (df["sp500_advance_decline_line"] - df["sp500_advance_decline_line"].shift(60)) / ad_line_lag
    df["sp500_nhnl_zscore_60d"] = rolling_zscore(df["sp500_new_highs_new_lows"], 60)
    above_50_score = scale_clip(df["sp500_above_50dma_pct"], 25, 80)
    above_200_score = scale_clip(df["sp500_above_200dma_pct"], 20, 80)
    ad_line_score = scale_clip(df["sp500_ad_line_spread"], -0.08, 0.08)
    ad_momentum_score = scale_clip(df["sp500_ad_line_momentum_60d"], -0.08, 0.08)
    nhnl_score = scale_clip(df["sp500_nhnl_zscore_60d"], -1.5, 1.5)
    df["market_width_score"] = weighted_score(
        [(above_50_score, 0.25), (above_200_score, 0.35), (ad_line_score, 0.15),
         (ad_momentum_score, 0.10), (nhnl_score, 0.15)],
        df.index,
    )

    if "qdii_premium_pct" not in df.columns:
        df["qdii_premium_pct"] = np.nan
    qdii_premium_score = scale_clip(df["qdii_premium_pct"], -3.0, 8.0, invert=True)
    df["fund_premium_score"] = weighted_score([(qdii_premium_score, 1.0)], df.index)

    # 社保基金情绪因子
    if "ssf_breadth" in df.columns:
        breadth_score = scale_clip(df["ssf_breadth"], 0.30, 0.70)
        value_change_score = scale_clip(df["ssf_value_change"].fillna(0), -0.15, 0.15)
        df["ssf_sentiment_score"] = weighted_score(
            [(breadth_score, 0.6), (value_change_score, 0.4)], df.index
        )
    else:
        df["ssf_sentiment_score"] = 50.0

    if "qdii_purity" in df.columns:
        df["qdii_purity_score"] = scale_clip(df["qdii_purity"], 0.50, 1.00)
    else:
        df["qdii_purity_score"] = 50.0

    df["sp500_score"] = weighted_score(
        [(df["price_position_score"], 0.45), (df["trend_score"], 0.35), (df["market_width_score"], 0.20)],
        df.index,
    )
    return df.reset_index(drop=True)


def filter_date_range(df: pd.DataFrame, start: str | None, end: str | None) -> pd.DataFrame:
    out = df.copy()
    if start:
        out = out[out["date"] >= pd.to_datetime(start)]
    if end:
        out = out[out["date"] <= pd.to_datetime(end)]
    out = out.reset_index(drop=True)
    if out.empty:
        raise ValueError("指定日期范围内没有净值数据")
    return out


# ── 评分权重 ─────────────────────────────────────────────────────────────────

def normalize_score_weights(weights: dict[str, float]) -> dict[str, float]:
    normalized = {component: max(0.0, float(weights.get(component, 0.0))) for component in SCORE_COMPONENTS}
    total = sum(normalized.values())
    if total <= 0:
        raise ValueError("评分权重之和必须大于 0")
    return {component: weight / total for component, weight in normalized.items()}


SCORE_WEIGHT_REGIMES = {
    "normal": normalize_score_weights(NORMAL_SCORE_WEIGHTS),
    "strong_bull": normalize_score_weights(STRONG_BULL_SCORE_WEIGHTS),
    "panic": normalize_score_weights(PANIC_SCORE_WEIGHTS),
}


def score_weight_column(component: str) -> str:
    return f"score_weight_{component.removesuffix('_score')}"


def score_from_component_weights(df: pd.DataFrame, weights: dict[str, float]) -> pd.Series:
    score = pd.Series(0.0, index=df.index)
    for component, weight in weights.items():
        if weight <= 0:
            continue
        score += clean_score(df[component]).reindex(df.index) * weight
    return score.clip(0, 100)


def classify_score_regime(
    market_drawdown: pd.Series,
    ma200_deviation: pd.Series,
    vix_close: pd.Series,
    credit_spread: pd.Series,
    dxy_change_3d: pd.Series | None = None,
    dxy_change_5d: pd.Series | None = None,
) -> pd.Series:
    """带滞回的市场状态机，避免临界阈值附近频繁切换权重。

    DXY 冲击是领先指标：美元指数短期暴拉 = 全球美元流动性枯竭，
    比 VIX/信用利差提前 1-2 天触发 panic。
    """
    regimes: list[str] = []
    current = "normal"

    for idx in market_drawdown.index:
        drawdown = market_drawdown.loc[idx]
        ma200_dev = ma200_deviation.loc[idx]
        vix = vix_close.loc[idx]
        credit = credit_spread.loc[idx]
        dxy3 = dxy_change_3d.loc[idx] if dxy_change_3d is not None else np.nan
        dxy5 = dxy_change_5d.loc[idx] if dxy_change_5d is not None else np.nan

        dxy_shock = (
            (pd.notna(dxy3) and dxy3 >= DXY_SHOCK_3D_THRESHOLD)
            or (pd.notna(dxy5) and dxy5 >= DXY_SHOCK_5D_THRESHOLD)
        )
        panic_enter = (
            (pd.notna(drawdown) and drawdown <= PANIC_ENTER_DRAWDOWN)
            or (pd.notna(vix) and vix >= PANIC_ENTER_VIX)
            or (pd.notna(credit) and credit >= PANIC_ENTER_CREDIT_SPREAD)
            or dxy_shock
        )
        drawdown_safe = pd.notna(drawdown) and drawdown >= PANIC_EXIT_DRAWDOWN
        vix_safe = pd.notna(vix) and vix <= PANIC_EXIT_VIX
        credit_safe = pd.notna(credit) and credit <= PANIC_EXIT_CREDIT_SPREAD
        no_exit_breach = (
            (pd.isna(drawdown) or drawdown_safe)
            and (pd.isna(vix) or vix_safe)
            and (pd.isna(credit) or credit_safe)
        )
        # A missing indicator is neutral, but missing every relevant
        # indicator must not release the panic state. At least one observed
        # metric must actively confirm recovery, and a dollar shock still
        # vetoes panic exit.
        panic_exit = (
            not dxy_shock
            and no_exit_breach
            and (drawdown_safe or vix_safe or credit_safe)
        )
        bull_enter = (
            (pd.notna(drawdown) and drawdown >= STRONG_BULL_ENTER_DRAWDOWN)
            and (pd.notna(ma200_dev) and ma200_dev >= STRONG_BULL_ENTER_MA200_DEVIATION)
            and (pd.notna(vix) and vix < STRONG_BULL_ENTER_VIX)
            and not panic_enter
        )
        bull_exit = (
            (pd.notna(drawdown) and drawdown < STRONG_BULL_EXIT_DRAWDOWN)
            or (pd.notna(ma200_dev) and ma200_dev < STRONG_BULL_EXIT_MA200_DEVIATION)
            or (pd.notna(vix) and vix >= STRONG_BULL_EXIT_VIX)
            or panic_enter
        )

        if current == "panic":
            if panic_exit:
                current = "strong_bull" if bull_enter else "normal"
        elif current == "strong_bull":
            if panic_enter:
                current = "panic"
            elif bull_exit:
                current = "normal"
        else:
            if panic_enter:
                current = "panic"
            elif bull_enter:
                current = "strong_bull"

        regimes.append(current)

    return pd.Series(regimes, index=market_drawdown.index)


def adaptive_valuation_score(
    value: pd.Series,
    low: float,
    high: float,
    absolute_weight: float = VALUATION_ABSOLUTE_WEIGHT,
    relative_window: int = VALUATION_RELATIVE_WINDOW,
) -> pd.Series:
    absolute_score = scale_clip(pd.to_numeric(value, errors="coerce"), low, high, invert=True)
    relative_score = rolling_percentile_low_is_good(pd.to_numeric(value, errors="coerce"), relative_window)
    relative_weight = max(0.0, 1.0 - float(absolute_weight))
    return weighted_score(
        [(absolute_score, max(0.0, float(absolute_weight))), (relative_score, relative_weight)],
        value.index,
    )


# ── 基金指标 ─────────────────────────────────────────────────────────────────

def compute_indicators(nav_df: pd.DataFrame, rolling_window: int = 756, drawdown_window: int = 252) -> pd.DataFrame:
    df = nav_df.copy().sort_values("date").reset_index(drop=True)
    df["return"] = df["nav"].pct_change(fill_method=None)

    df["all_time_high"] = df["nav"].cummax()
    df["all_time_drawdown"] = df["nav"] / df["all_time_high"].replace(0, np.nan) - 1
    df["rolling_high"], df["drawdown"] = rolling_drawdown(df["nav"], drawdown_window)
    df["drawdown_window"] = int(drawdown_window)

    for days in (20, 60, 120):
        df[f"momentum_{days}d"] = df["nav"].pct_change(days, fill_method=None)

    for days in (20, 60):
        df[f"volatility_{days}d"] = df["return"].rolling(days, min_periods=max(10, days // 2)).std() * math.sqrt(252)

    df["value_score"] = rolling_percentile_low_is_good(df["nav"], rolling_window)
    df["drawdown_score"] = scale_clip(-df["drawdown"], 0.03, 0.35)

    m20_score = scale_clip(-df["momentum_20d"], -0.08, 0.12, invert=False)
    m60_score = scale_clip(-df["momentum_60d"], -0.15, 0.20, invert=False)
    m120_guard = scale_clip(df["momentum_120d"], -0.25, 0.10)
    df["momentum_score"] = (m20_score * 0.35 + m60_score * 0.35 + m120_guard * 0.30).clip(0, 100)

    vol20_score = scale_clip(df["volatility_20d"], 0.10, 0.45, invert=True)
    vol60_score = scale_clip(df["volatility_60d"], 0.10, 0.40, invert=True)
    df["volatility_score"] = (vol20_score * 0.5 + vol60_score * 0.5).clip(0, 100)
    df["fund_nav_score"] = weighted_score(
        [(df["value_score"], 0.35), (df["drawdown_score"], 0.35), (df["momentum_score"], 0.20), (df["volatility_score"], 0.10)],
        df.index,
    )

    return df


def compute_score(indicator_df: pd.DataFrame) -> pd.DataFrame:
    df = indicator_df.copy()
    legacy_cols = ["value_score", "drawdown_score", "momentum_score", "volatility_score", "sp500_score", "vix_score"]
    score_cols = ["dxy_cycle_score", *SCORE_COMPONENTS, *legacy_cols]
    for col in score_cols:
        if col not in df.columns:
            df[col] = 50.0
        df[col] = clean_score(df[col], 50.0)

    market_drawdown = pd.to_numeric(df.get("market_drawdown_252", pd.Series(np.nan, index=df.index)), errors="coerce")
    ma200_deviation = pd.to_numeric(df.get("market_ma200_deviation", pd.Series(np.nan, index=df.index)), errors="coerce")
    vix_close = pd.to_numeric(df.get("vix_close", pd.Series(np.nan, index=df.index)), errors="coerce")
    credit_spread = pd.to_numeric(df.get("hy_credit_spread", pd.Series(np.nan, index=df.index)), errors="coerce")

    # DXY 短期冲击检测：美元指数暴力拉升 = 全球流动性枯竭（领先指标）
    dxy = pd.to_numeric(df.get("dxy_close", pd.Series(np.nan, index=df.index)), errors="coerce")
    dxy_change_3d = dxy.pct_change(3)
    dxy_change_5d = dxy.pct_change(5)
    dxy_shock = dxy_change_3d.ge(DXY_SHOCK_3D_THRESHOLD) | dxy_change_5d.ge(DXY_SHOCK_5D_THRESHOLD)

    panic_market = (
        market_drawdown.le(PANIC_ENTER_DRAWDOWN)
        | vix_close.ge(PANIC_ENTER_VIX)
        | credit_spread.ge(PANIC_ENTER_CREDIT_SPREAD)
        | dxy_shock.fillna(False)
    )
    strong_bull_market = (
        market_drawdown.ge(STRONG_BULL_ENTER_DRAWDOWN)
        & ma200_deviation.ge(STRONG_BULL_ENTER_MA200_DEVIATION)
        & vix_close.lt(STRONG_BULL_ENTER_VIX)
        & ~panic_market
    )
    df["score_regime_raw"] = np.select(
        [panic_market.fillna(False), strong_bull_market.fillna(False)],
        ["panic", "strong_bull"], default="normal",
    )
    df["score_regime"] = classify_score_regime(market_drawdown, ma200_deviation, vix_close, credit_spread, dxy_change_3d, dxy_change_5d)

    regime_scores = {
        regime: score_from_component_weights(df, weights)
        for regime, weights in SCORE_WEIGHT_REGIMES.items()
    }
    df["score_fixed_weights"] = regime_scores["normal"]
    df["score"] = regime_scores["normal"].copy()
    for regime in ("strong_bull", "panic"):
        mask = df["score_regime"].eq(regime)
        df.loc[mask, "score"] = regime_scores[regime].loc[mask]

    for component in SCORE_COMPONENTS:
        weight_col = score_weight_column(component)
        df[weight_col] = SCORE_WEIGHT_REGIMES["normal"][component]
        for regime in ("strong_bull", "panic"):
            df.loc[df["score_regime"].eq(regime), weight_col] = SCORE_WEIGHT_REGIMES[regime][component]

    df["score"] = df["score"].clip(0, 100)
    df["score_fixed_weights"] = df["score_fixed_weights"].clip(0, 100)
    return df


# ── 金额映射 ─────────────────────────────────────────────────────────────────

def score_to_amount(score: float, min_amount: float = 10.0, max_amount: float = 100.0) -> float:
    if pd.isna(score):
        return min_amount
    amount = min_amount + (max_amount - min_amount) * float(score) / 100.0
    return float(math.floor(amount + 0.5))


def apply_purchase_limit_override(
    purchase_status: dict[str, object] | None,
    fund_code: str,
    daily_purchase_limit: float | None = None,
) -> dict[str, object] | None:
    override = daily_purchase_limit
    source = "manual_cli"
    if override is None:
        override = DEFAULT_DAILY_PURCHASE_LIMIT_OVERRIDES.get(str(fund_code).zfill(6))
        source = "fund_override"
    if override is None:
        return purchase_status

    limit = pd.to_numeric(pd.Series([override]), errors="coerce").iloc[0]
    if pd.isna(limit) or float(limit) <= 0:
        return purchase_status

    status = dict(purchase_status or {})
    interface_limit = status.get("daily_purchase_limit", np.nan)
    status.setdefault("fund_name", "")
    status.setdefault("fund_type", "")
    status.setdefault("purchase_status", "未知")
    status.setdefault("redeem_status", "未知")
    status.setdefault("next_open_date", pd.NaT)
    status.setdefault("min_purchase_amount", np.nan)
    status.setdefault("purchase_fee_pct", np.nan)
    status.setdefault("purchase_nav_report_date", "")
    status["daily_purchase_limit_interface"] = interface_limit
    status["daily_purchase_limit"] = float(limit)
    status["purchase_limit_source"] = source
    return status


def format_purchase_limit_source(source: object) -> str:
    labels = {
        "akshare": "接口", "csv": "本地CSV",
        "manual_cli": "命令行手动覆盖", "fund_override": "基金实操限额覆盖",
    }
    return labels.get(str(source), str(source))


def purchase_execution_status(amount: float, purchase_status: dict[str, object] | None) -> dict[str, object]:
    original_amount = pd.to_numeric(pd.Series([amount]), errors="coerce").iloc[0]
    if pd.isna(original_amount):
        original_amount = 0.0
    original_amount = max(float(original_amount), 0.0)
    if not purchase_status:
        return {
            "buy_amount": original_amount, "execution_reason": "无申购状态数据，按模型金额执行",
            "is_purchasable": True, "blocked_by_purchase_status": False,
            "blocked_by_min_purchase": False, "capped_by_daily_limit": False,
        }

    status = str(purchase_status.get("purchase_status", "")).strip()
    if any(word in status for word in ("暂停", "关闭", "不可")):
        return {
            "buy_amount": 0.0, "execution_reason": f"申购状态为{status or '不可申购'}，不买",
            "is_purchasable": False, "blocked_by_purchase_status": True,
            "blocked_by_min_purchase": False, "capped_by_daily_limit": False,
        }

    limit = pd.to_numeric(pd.Series([purchase_status.get("daily_purchase_limit")]), errors="coerce").iloc[0]
    min_purchase = pd.to_numeric(pd.Series([purchase_status.get("min_purchase_amount")]), errors="coerce").iloc[0]
    buy_amount = original_amount
    capped_by_daily_limit = False
    if pd.notna(limit) and float(limit) > 0 and buy_amount > float(limit):
        buy_amount = float(limit)
        capped_by_daily_limit = True

    blocked_by_min_purchase = False
    if buy_amount > 0 and pd.notna(min_purchase) and float(min_purchase) > 0 and buy_amount < float(min_purchase):
        buy_amount = 0.0
        blocked_by_min_purchase = True

    if blocked_by_min_purchase:
        reason = f"建议金额低于购买起点{float(min_purchase):.0f}元，不买"
    elif capped_by_daily_limit:
        reason = f"超过实操日限额{float(limit):.0f}元，已截断"
    else:
        reason = "申购状态可买，按建议金额执行"
    return {
        "buy_amount": float(buy_amount), "execution_reason": reason,
        "is_purchasable": buy_amount > 0, "blocked_by_purchase_status": False,
        "blocked_by_min_purchase": blocked_by_min_purchase, "capped_by_daily_limit": capped_by_daily_limit,
    }


def cap_amount_by_purchase_limit(amount: float, purchase_status: dict[str, object] | None) -> float:
    return float(purchase_execution_status(amount, purchase_status)["buy_amount"])


def cap_latest_amount_by_purchase_limit(amounts: pd.Series, purchase_status: dict[str, object] | None) -> pd.Series:
    out = pd.to_numeric(amounts, errors="coerce").copy()
    if out.empty or not purchase_status:
        return out
    out.iloc[-1] = cap_amount_by_purchase_limit(float(out.iloc[-1]), purchase_status)
    return out


def build_anti_smile_guard(scored_df: pd.DataFrame, cfg: BacktestConfig) -> pd.DataFrame:
    """识别仍在下跌通道里的左侧补仓风险，所有信号按执行滞后处理。"""
    idx = scored_df.index
    out = pd.DataFrame({
        "anti_smile_guard_active": pd.Series(False, index=idx),
        "anti_smile_guard_reason": pd.Series("", index=idx),
    })
    if not cfg.anti_smile_guard or scored_df.empty:
        return out

    lag_days = max(int(cfg.signal_lag_days), int(cfg.fund_nav_signal_lag_days))

    def shifted(col: str, default: float = np.nan) -> pd.Series:
        if col not in scored_df.columns:
            return pd.Series(default, index=idx, dtype=float)
        return pd.to_numeric(scored_df[col], errors="coerce").shift(lag_days)

    fund_drawdown = shifted("drawdown")
    fund_m60 = shifted("momentum_60d")
    fund_m120 = shifted("momentum_120d")
    trend_score = shifted("trend_score", 50.0).fillna(50.0)
    market_drawdown = shifted("market_drawdown_252")
    market_ma200_deviation = shifted("market_ma200_deviation")
    market_m60 = shifted("market_momentum_60d")
    market_m120 = shifted("market_momentum_120d")
    nasdaq_drawdown = shifted("nasdaq_proxy_drawdown_252")
    nasdaq_m60 = shifted("nasdaq_proxy_momentum_60d")

    drawdown_threshold = min(float(cfg.anti_smile_min_drawdown), -0.01)
    trend_threshold = float(cfg.anti_smile_trend_threshold)
    resume_trend = float(cfg.anti_smile_resume_trend)

    fund_underwater = fund_drawdown.le(drawdown_threshold)
    market_underwater = market_drawdown.le(drawdown_threshold) | nasdaq_drawdown.le(drawdown_threshold)
    fund_downtrend = fund_m60.lt(0) & fund_m120.lt(0)
    market_downtrend = (
        (market_ma200_deviation.lt(0) & market_m60.lt(0))
        | (market_m60.lt(0) & market_m120.lt(0))
        | nasdaq_m60.lt(0)
    )
    trend_weak = trend_score.lt(trend_threshold)
    rebound_confirmed = trend_score.ge(resume_trend) & (
        fund_m60.ge(0) | market_m60.ge(0) | nasdaq_m60.ge(0) | market_ma200_deviation.ge(0)
    )
    active = (fund_underwater | market_underwater) & (fund_downtrend | market_downtrend | trend_weak) & ~rebound_confirmed

    reasons: list[str] = []
    for i in idx:
        if not bool(active.loc[i]):
            reasons.append("")
            continue
        parts = []
        if pd.notna(fund_drawdown.loc[i]) and float(fund_drawdown.loc[i]) <= drawdown_threshold:
            parts.append(f"基金回撤{float(fund_drawdown.loc[i]):.2%}")
        if bool(fund_downtrend.loc[i]):
            parts.append("基金60/120日动量未转正")
        if bool(trend_weak.loc[i]):
            parts.append(f"市场趋势分{float(trend_score.loc[i]):.1f}低于{trend_threshold:.1f}")
        if pd.notna(market_ma200_deviation.loc[i]) and float(market_ma200_deviation.loc[i]) < 0:
            parts.append(f"市场低于200日线{float(market_ma200_deviation.loc[i]):.2%}")
        if pd.notna(nasdaq_m60.loc[i]) and float(nasdaq_m60.loc[i]) < 0:
            parts.append(f"纳指代理60日动量{float(nasdaq_m60.loc[i]):.2%}")
        reasons.append("；".join(parts) if parts else "下跌通道未确认企稳")

    out["anti_smile_guard_active"] = active.fillna(False).astype(bool).to_numpy()
    out["anti_smile_guard_reason"] = reasons
    return out
