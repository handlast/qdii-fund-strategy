"""Research-only K-line factors for explicit benchmark proxies.

Fund NAV files are intentionally unit-NAV-only and must not be treated as
OHLCV.  This module accepts an independently sourced benchmark/index OHLCV
frame and keeps its proxy identity in ``DataFrame.attrs``.  It does not fetch
data, write caches, or create a synthetic OHLCV series from several
benchmark components.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping

import numpy as np
import pandas as pd


KLINE_PROXY_FACTORS = (
    "atr_pct_14",
    "adx_14",
    "obv_ratio_60",
)

REQUIRED_OHLCV_COLUMNS = frozenset({"date", "open", "high", "low", "close", "volume"})
OHLCV_COLUMNS = ("date", "open", "high", "low", "close", "volume")


@dataclass(frozen=True)
class BenchmarkComponent:
    """One declared benchmark component; it is not a synthetic instrument."""

    component_id: str
    label: str
    weight: float
    kline_status: str
    source: str
    note: str = ""


@dataclass(frozen=True)
class FundBenchmarkSpec:
    fund_code: str
    benchmark_text: str
    components: tuple[BenchmarkComponent, ...]

    @property
    def total_weight(self) -> float:
        return sum(component.weight for component in self.components)


# These are declarations from the two fixed funds' disclosed benchmark text.
# They are deliberately not data files and do not claim that every component
# has an OHLCV source.
FUND_BENCHMARK_SPECS: Mapping[str, FundBenchmarkSpec] = {
    "121002": FundBenchmarkSpec(
        fund_code="121002",
        benchmark_text="5%同业存款利率 + 20%中债综合指数收益率 + 75%沪深300指数收益率",
        components=(
            BenchmarkComponent(
                "deposit_rate",
                "同业存款利率",
                0.05,
                "no_ohlcv",
                "official_benchmark_text",
                "利率序列，不是OHLCV",
            ),
            BenchmarkComponent(
                "china_bond_composite",
                "中债综合指数",
                0.20,
                "close_only",
                "akshare.bond_composite_index_cbond",
                "接口返回指数值/收益率序列，不是OHLCV",
            ),
            BenchmarkComponent(
                "000300",
                "沪深300指数",
                0.75,
                "ohlcv_available",
                "akshare.index_zh_a_hist",
            ),
        ),
    ),
    "162201": FundBenchmarkSpec(
        fund_code="162201",
        benchmark_text="65%中信成长风格指数 + 35%上证国债指数",
        components=(
            BenchmarkComponent(
                "citi_growth_style",
                "中信成长风格指数",
                0.65,
                "code_unresolved",
                "official_benchmark_text",
                "需先确认指数代码与可用日线字段",
            ),
            BenchmarkComponent(
                "000012",
                "上证国债指数",
                0.35,
                "close_only",
                "akshare.index_zh_a_hist",
                "收盘指数序列不能提供真实高低价和成交量",
            ),
        ),
    ),
}


def benchmark_spec(fund_code: str) -> FundBenchmarkSpec:
    """Return the frozen benchmark declaration for one of the two funds."""

    code = str(fund_code).zfill(6)
    try:
        return FUND_BENCHMARK_SPECS[code]
    except KeyError as exc:
        raise KeyError(f"no frozen benchmark proxy spec for fund {code}") from exc


def normalize_ohlcv(frame: pd.DataFrame, *, context: str = "ohlcv") -> pd.DataFrame:
    """Validate and sort OHLCV without filling, resampling, or dropping rows."""

    if not isinstance(frame, pd.DataFrame):
        raise TypeError(f"{context}: expected pandas.DataFrame")
    missing = REQUIRED_OHLCV_COLUMNS - set(frame.columns)
    if missing:
        raise ValueError(f"{context}: missing required columns {sorted(missing)}")

    out = frame[list(OHLCV_COLUMNS)].copy()
    out["date"] = pd.to_datetime(out["date"], errors="coerce").dt.normalize()
    if out["date"].isna().any():
        raise ValueError(f"{context}: date contains null or unparseable values")
    for column in ("open", "high", "low", "close", "volume"):
        out[column] = pd.to_numeric(out[column], errors="coerce")
    values = out[["open", "high", "low", "close", "volume"]].to_numpy(dtype=float)
    if not np.isfinite(values).all():
        raise ValueError(f"{context}: OHLCV values must be finite")
    if (out[["open", "high", "low", "close"]] <= 0).any().any():
        raise ValueError(f"{context}: OHLC prices must be strictly positive")
    if (out["volume"] < 0).any():
        raise ValueError(f"{context}: volume must be non-negative")
    if (out["high"] < out[["open", "close"]].max(axis=1)).any():
        raise ValueError(f"{context}: high must cover open and close")
    if (out["low"] > out[["open", "close"]].min(axis=1)).any():
        raise ValueError(f"{context}: low must cover open and close")
    if out["date"].duplicated().any():
        dates = out.loc[out["date"].duplicated(keep=False), "date"].dt.strftime("%Y-%m-%d")
        raise ValueError(f"{context}: duplicate dates: {sorted(set(dates))[:5]}")

    attrs = dict(frame.attrs)
    out = out.sort_values("date").reset_index(drop=True)
    out.attrs.update(attrs)
    out.attrs["input_columns"] = list(OHLCV_COLUMNS)
    out.attrs["ohlcv_validated"] = True
    return out


def _wilder(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def compute_kline_proxy_factors(
    frame: pd.DataFrame,
    *,
    proxy_for: str,
    proxy_id: str,
    source: str,
    min_periods: int | None = None,
) -> pd.DataFrame:
    """Compute ATR, ADX, and OBV factors from one explicit benchmark OHLCV.

    ``proxy_for`` is the fund code whose environment is being diagnosed; it
    never means that the benchmark OHLCV is the fund's own price.  All rolling
    operations are backward-looking and missing dates remain missing.
    """

    ohlcv = normalize_ohlcv(frame, context="kline_proxy")
    period = 14
    minimum = period if min_periods is None else int(min_periods)
    if minimum <= 0:
        raise ValueError("min_periods must be positive")

    high, low, close, volume = (
        ohlcv["high"],
        ohlcv["low"],
        ohlcv["close"],
        ohlcv["volume"],
    )
    previous_close = close.shift(1)
    true_range = pd.concat(
        [high - low, (high - previous_close).abs(), (low - previous_close).abs()],
        axis=1,
    ).max(axis=1, skipna=False)
    atr = _wilder(true_range, period)

    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0.0), 0.0)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0.0), 0.0)
    smoothed_tr = _wilder(true_range, period)
    plus_di = 100.0 * _wilder(plus_dm, period) / smoothed_tr.replace(0.0, np.nan)
    minus_di = 100.0 * _wilder(minus_dm, period) / smoothed_tr.replace(0.0, np.nan)
    di_sum = (plus_di + minus_di).replace(0.0, np.nan)
    dx = 100.0 * (plus_di - minus_di).abs() / di_sum
    adx = _wilder(dx, period)

    direction = np.sign(close.diff())
    obv = (direction.fillna(0.0) * volume).cumsum()
    obv_mean = obv.rolling(60, min_periods=60).mean()
    # Preserve an explicit NaN around a zero rolling denominator; a zero OBV
    # ratio is not a meaningful signal.
    obv_ratio = obv / obv_mean.replace(0.0, np.nan)

    out = ohlcv[["date"]].copy()
    out["atr_pct_14"] = atr / close
    out["adx_14"] = adx
    out["obv_ratio_60"] = obv_ratio
    if minimum != period:
        # Recompute the warm-up gate explicitly for tests and callers that
        # want a longer research warm-up without changing formula periods.
        out.loc[: minimum - 2, list(KLINE_PROXY_FACTORS)] = np.nan
    out.attrs.update(ohlcv.attrs)
    out.attrs.update(
        {
            "proxy_for": str(proxy_for).zfill(6),
            "proxy_id": str(proxy_id),
            "proxy_kind": "benchmark_index",
            "source": source,
            "research_only": True,
            "gate_unlock": False,
            "production_allowed": False,
            "factor_set": list(KLINE_PROXY_FACTORS),
            "formula_periods": {"atr": 14, "adx": 14, "obv_ratio": 60},
        }
    )
    return out


def proxy_coverage(fund_code: str, available_proxy_ids: set[str]) -> dict[str, object]:
    """Report declared benchmark weight covered by actual OHLCV inputs.

    No renormalization is performed.  A 75% equity proxy therefore reports
    0.75 coverage rather than pretending to cover the full benchmark.
    """

    spec = benchmark_spec(fund_code)
    available = {str(value) for value in available_proxy_ids}
    covered = sum(
        component.weight
        for component in spec.components
        if component.component_id in available and component.kline_status == "ohlcv_available"
    )
    return {
        "fund_code": spec.fund_code,
        "benchmark_text": spec.benchmark_text,
        "declared_weight": spec.total_weight,
        "covered_weight": covered,
        "uncovered_weight": spec.total_weight - covered,
        "available_proxy_ids": sorted(available),
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }


def finite_factor_row(frame: pd.DataFrame, row: int = -1) -> dict[str, float]:
    """Return only finite computed values for a diagnostic/report row."""

    result: dict[str, float] = {}
    for name in KLINE_PROXY_FACTORS:
        value = frame[name].iloc[row]
        if pd.notna(value) and math.isfinite(float(value)):
            result[name] = float(value)
    return result
