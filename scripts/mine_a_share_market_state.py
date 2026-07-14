"""Generate A-share market state sidecar JSON files.

This script is intentionally standalone. It reads local market factor, stock,
and index files, writes only ``data/factor/daily/a_share_market_state/*.json``,
and does not connect to daily_strategy or fund sizing logic.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR

A_SHARE_STATE_DIR = DATA_DIR / "factor" / "daily" / "a_share_market_state"
MARKET_FACTOR_DIR = DATA_DIR / "factor" / "daily" / "market"
STOCK_JSON_DIR = DATA_DIR / "market" / "stock"
INDEX_JSON_DIR = DATA_DIR / "market" / "index"
RAW_INDEX_CSV_DIR = DATA_DIR / "raw" / "market" / "index"

RAW_CSV_STATUS = "partially_backfilled"
BREADTH_STATUS = "proxy_not_true_sp500_constituent_breadth"

INDEX_NAMES = {
    "sh000001": "上证指数",
    "sh000300": "沪深300",
    "sz399006": "创业板",
    "sh000905": "中证500",
    "sh000852": "中证1000",
    "sh000016": "上证50",
}

TREND_SYMBOLS = ["sh000001", "sh000300", "sz399006", "sh000905", "sh000852"]
BACKTEST_SYMBOLS = {
    "沪深300": "sh000300",
    "中证500": "sh000905",
    "中证1000": "sh000852",
    "创业板": "sz399006",
}

# Official-v1 component calibration. The raw component transforms below are
# deterministic from local inputs; these multipliers anchor them to the existing
# official 2026-07-03 sidecar before replaying the same formula through history.
COMPONENT_CALIBRATION = {
    "trend_score": 0.8734733765,
    "breadth_score": 1.1414734370,
    "liquidity_score": 1.0045217868,
    "style_score": 0.7701844572,
    "risk_score": 0.6141714286,
}


def parse_date(value: str) -> date:
    text = value.strip()
    if len(text) == 8 and text.isdigit():
        return date.fromisoformat(f"{text[:4]}-{text[4:6]}-{text[6:8]}")
    return date.fromisoformat(text)


def finite(value: Any, default: float = 0.0) -> float:
    out = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
    return float(out) if pd.notna(out) and math.isfinite(float(out)) else default


def clip_score(value: float) -> float:
    return round(float(np.clip(value, 0.0, 100.0)), 2)


def scale_clip(value: float, low: float, high: float) -> float:
    if high == low:
        return 50.0
    return float(np.clip((value - low) / (high - low) * 100.0, 0.0, 100.0))


def score_from_signed(value: float, low: float, high: float) -> float:
    return scale_clip(value, low, high)


def regime_from_score(score: float) -> str:
    if score >= 65.0:
        return "strong"
    if score >= 45.0:
        return "neutral"
    if score >= 30.0:
        return "weak"
    return "panic"


def read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


@lru_cache(maxsize=None)
def load_market_factor(day: date, market_factor_dir: Path = MARKET_FACTOR_DIR) -> dict[str, Any] | None:
    payload = read_json(market_factor_dir / f"{day.isoformat()}.json")
    return payload if isinstance(payload, dict) else None


@lru_cache(maxsize=None)
def load_index_frame(symbol: str, index_json_dir: Path = INDEX_JSON_DIR, raw_index_csv_dir: Path = RAW_INDEX_CSV_DIR) -> pd.DataFrame:
    json_path = index_json_dir / f"{symbol}.json"
    if json_path.exists():
        payload = read_json(json_path) or {}
        df = pd.DataFrame(payload.get("klines", []))
    else:
        csv_path = raw_index_csv_dir / f"{symbol}.csv"
        df = pd.read_csv(csv_path) if csv_path.exists() else pd.DataFrame()
    if df.empty:
        return pd.DataFrame(columns=["date", "open", "close", "high", "low", "volume"])
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    for col in ("open", "close", "high", "low", "volume", "amount"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["date"]).drop_duplicates("date").sort_values("date").reset_index(drop=True)


def index_metrics(df: pd.DataFrame, day: date) -> dict[str, Any] | None:
    if df.empty or "close" not in df.columns:
        return None
    target = pd.Timestamp(day)
    matches = df.index[df["date"].eq(target)]
    if len(matches) == 0:
        return None
    i = int(matches[0])
    close = pd.to_numeric(df["close"], errors="coerce")
    if pd.isna(close.iloc[i]):
        return None
    ma20 = close.rolling(20).mean()
    ma60 = close.rolling(60).mean()
    returns = close.pct_change(fill_method=None)
    close_today = float(close.iloc[i])

    def pct_vs(offset: int) -> float:
        if i < offset or pd.isna(close.iloc[i - offset]) or close.iloc[i - offset] == 0:
            return 0.0
        return float(close_today / close.iloc[i - offset] - 1.0)

    window20 = close.iloc[max(0, i - 19): i + 1].dropna()
    peak20 = float(window20.max()) if not window20.empty else close_today
    vol_window = returns.iloc[max(0, i - 19): i + 1].dropna()
    # Official 2026-07-03 components use a population std convention.
    volatility = float(vol_window.std(ddof=0) * math.sqrt(252)) if len(vol_window) >= 2 else 0.0

    ma20_value = float(ma20.iloc[i]) if pd.notna(ma20.iloc[i]) else np.nan
    ma60_value = float(ma60.iloc[i]) if pd.notna(ma60.iloc[i]) else np.nan
    return {
        "date": day.isoformat(),
        "close": round(close_today, 3),
        "mom_5d": round(pct_vs(5), 6),
        "mom_20d": round(pct_vs(20), 6),
        "above_ma20": bool(pd.notna(ma20_value) and close_today > ma20_value),
        "above_ma60": bool(pd.notna(ma60_value) and close_today > ma60_value),
        "ma20_distance": round(float(close_today / ma20_value - 1.0), 6) if pd.notna(ma20_value) and ma20_value else 0.0,
        "ma60_distance": round(float(close_today / ma60_value - 1.0), 6) if pd.notna(ma60_value) and ma60_value else 0.0,
        "drawdown_20d": round(float(close_today / peak20 - 1.0), 6) if peak20 else 0.0,
        "volatility_20d": round(volatility, 6),
        "amount": finite(df["amount"].iloc[i], np.nan) if "amount" in df.columns else None,
        "volume": finite(df["volume"].iloc[i], np.nan) if "volume" in df.columns else None,
    }


@lru_cache(maxsize=None)
def index_metrics_by_symbol(symbol: str) -> dict[str, dict[str, Any]]:
    df = load_index_frame(symbol)
    if df.empty or "close" not in df.columns:
        return {}

    close = pd.to_numeric(df["close"], errors="coerce")
    ma20 = close.rolling(20).mean()
    ma60 = close.rolling(60).mean()
    returns = close.pct_change(fill_method=None)
    out: dict[str, dict[str, Any]] = {}

    for i, row in df.iterrows():
        if pd.isna(row.get("date")) or pd.isna(close.iloc[i]):
            continue
        day_text = pd.to_datetime(row["date"]).date().isoformat()
        close_today = float(close.iloc[i])

        def pct_vs(offset: int) -> float:
            if i < offset or pd.isna(close.iloc[i - offset]) or close.iloc[i - offset] == 0:
                return 0.0
            return float(close_today / close.iloc[i - offset] - 1.0)

        window20 = close.iloc[max(0, i - 19): i + 1].dropna()
        peak20 = float(window20.max()) if not window20.empty else close_today
        vol_window = returns.iloc[max(0, i - 19): i + 1].dropna()
        volatility = float(vol_window.std(ddof=0) * math.sqrt(252)) if len(vol_window) >= 2 else 0.0
        ma20_value = float(ma20.iloc[i]) if pd.notna(ma20.iloc[i]) else np.nan
        ma60_value = float(ma60.iloc[i]) if pd.notna(ma60.iloc[i]) else np.nan
        out[day_text] = {
            "date": day_text,
            "close": round(close_today, 3),
            "mom_5d": round(pct_vs(5), 6),
            "mom_20d": round(pct_vs(20), 6),
            "above_ma20": bool(pd.notna(ma20_value) and close_today > ma20_value),
            "above_ma60": bool(pd.notna(ma60_value) and close_today > ma60_value),
            "ma20_distance": round(float(close_today / ma20_value - 1.0), 6) if pd.notna(ma20_value) and ma20_value else 0.0,
            "ma60_distance": round(float(close_today / ma60_value - 1.0), 6) if pd.notna(ma60_value) and ma60_value else 0.0,
            "drawdown_20d": round(float(close_today / peak20 - 1.0), 6) if peak20 else 0.0,
            "volatility_20d": round(volatility, 6),
            "amount": finite(df["amount"].iloc[i], np.nan) if "amount" in df.columns else None,
            "volume": finite(df["volume"].iloc[i], np.nan) if "volume" in df.columns else None,
        }
    return out


def load_stock_latest(stock_json_dir: Path = STOCK_JSON_DIR) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in sorted(stock_json_dir.glob("*.json")):
        payload = read_json(path)
        if not isinstance(payload, dict):
            continue
        klines = payload.get("klines", [])
        if not klines:
            continue
        last = dict(klines[-1])
        last["symbol"] = str(payload.get("code") or path.stem)
        rows.append(last)
    return rows


@lru_cache(maxsize=None)
def load_stock_history(stock_json_dir: Path = STOCK_JSON_DIR) -> tuple[dict[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    for path in sorted(stock_json_dir.glob("*.json")):
        payload = read_json(path)
        if not isinstance(payload, dict):
            continue
        symbol = str(payload.get("code") or path.stem)
        for kline in payload.get("klines", []):
            row = dict(kline)
            row["symbol"] = symbol
            rows.append(row)
    return tuple(rows)


@lru_cache(maxsize=None)
def stock_history_by_date(stock_json_dir: Path = STOCK_JSON_DIR) -> dict[str, list[dict[str, Any]]]:
    by_date: dict[str, list[dict[str, Any]]] = {}
    for row in load_stock_history(stock_json_dir):
        by_date.setdefault(str(row.get("date", "")), []).append(row)
    return by_date


@lru_cache(maxsize=None)
def stock_latest_rows(stock_json_dir: Path = STOCK_JSON_DIR) -> tuple[dict[str, Any], ...]:
    latest: dict[str, dict[str, Any]] = {}
    for row in load_stock_history(stock_json_dir):
        symbol = str(row.get("symbol", ""))
        row_date = str(row.get("date", ""))
        prev = latest.get(symbol)
        if prev is None or row_date > str(prev.get("date", "")):
            latest[symbol] = dict(row)
    return tuple(latest[symbol] for symbol in sorted(latest))


def stock_aggregate(day: date, stock_json_dir: Path = STOCK_JSON_DIR) -> tuple[dict[str, float], dict[str, Any], list[dict[str, str]]]:
    latest_rows = stock_latest_rows(stock_json_dir)
    day_rows = stock_history_by_date(stock_json_dir).get(day.isoformat(), [])
    stock_files = len(latest_rows)
    fresh = len(day_rows)
    stale: list[dict[str, str]] = []
    amount_sum = 0.0
    volume_sum = 0.0
    turnovers: list[float] = []
    fresh_symbols = {str(row.get("symbol", "")) for row in day_rows}
    for row in latest_rows:
        last_date = str(row.get("date", ""))
        symbol = str(row.get("symbol", ""))
        if symbol not in fresh_symbols:
            stale.append({"symbol": symbol, "last_date": last_date})
    for row in day_rows:
        amount_sum += finite(row.get("amount"))
        volume_sum += finite(row.get("volume"))
        turnovers.append(finite(row.get("turnover"), np.nan))

    turnover_vals = [x for x in turnovers if math.isfinite(x)]
    aggregate = {
        "amount_sum": amount_sum,
        "amount_mean": amount_sum / fresh if fresh else 0.0,
        "volume_sum": volume_sum,
        "turnover_mean": float(np.mean(turnover_vals)) if turnover_vals else 0.0,
    }
    freshness = {
        "stock_files": stock_files,
        "stock_fresh_to_latest_trading_date": fresh,
        "stale_ratio": round((stock_files - fresh) / stock_files, 6) if stock_files else 1.0,
    }
    return aggregate, freshness, stale


def build_components(day: date) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, str]], list[str]]:
    market = load_market_factor(day) or {}
    warnings: list[str] = []
    if not market:
        warnings.append(f"missing_market_factor:{day.isoformat()}")

    trend_components: dict[str, Any] = {}
    index_latest_dates: dict[str, str] = {}
    for symbol in ["sh000001", "sh000300", "sz399006", "sh000905", "sh000852", "sh000016"]:
        frame = load_index_frame(symbol)
        if not frame.empty:
            index_latest_dates[symbol] = pd.to_datetime(frame["date"].iloc[-1]).date().isoformat()
        metrics = index_metrics_by_symbol(symbol).get(day.isoformat())
        if metrics and symbol in TREND_SYMBOLS:
            trend_components[symbol] = metrics
        elif symbol in TREND_SYMBOLS:
            warnings.append(f"missing_index_metrics:{symbol}:{day.isoformat()}")

    stock, stock_freshness, stale_symbols = stock_aggregate(day)

    advance_ratio = finite(market.get("advance_ratio"), np.nan)
    pct_above_ma20 = finite(market.get("pct_above_ma20"), np.nan)
    pct_chg_mean = finite(market.get("pct_chg_mean"), np.nan)
    limit_down_count = finite(market.get("limit_down_count"), 0.0)
    high_turnover_count = finite(market.get("high_turnover_count"), 0.0)
    volume_chg = finite(market.get("volume_chg"), np.nan)

    breadth = {
        "advance_ratio": None if not math.isfinite(advance_ratio) else round(advance_ratio, 4),
        "pct_above_ma20": None if not math.isfinite(pct_above_ma20) else round(pct_above_ma20, 4),
        "pct_chg_mean": None if not math.isfinite(pct_chg_mean) else round(pct_chg_mean / 100.0, 6),
        "is_proxy": True,
    }
    liquidity = {
        "amount_sum": round(stock["amount_sum"], 2),
        "amount_mean": stock["amount_mean"],
        "volume_sum": stock["volume_sum"],
        "turnover_mean": round(stock["turnover_mean"] / 100.0, 6),
        "high_turnover_count": high_turnover_count,
        "volume_chg": None if not math.isfinite(volume_chg) else round(volume_chg, 4),
    }

    hs300_mom = finite(trend_components.get("sh000300", {}).get("mom_20d"), np.nan)
    style_rel: dict[str, float] = {}
    for symbol in ("sh000852", "sh000905", "sz399006"):
        mom = finite(trend_components.get(symbol, {}).get("mom_20d"), np.nan)
        if math.isfinite(mom) and math.isfinite(hs300_mom):
            style_rel[symbol] = round(mom - hs300_mom, 6)

    risk = {
        "limit_down_count": limit_down_count,
        "decline_ratio": round(max(0.0, 1.0 - advance_ratio), 6) if math.isfinite(advance_ratio) else None,
    }

    data_freshness = {
        "latest_trading_date": day.isoformat(),
        "market_factor_date": str(market.get("date") or "") if market else "",
        **stock_freshness,
        "index_latest_dates": index_latest_dates,
        "raw_csv_status": RAW_CSV_STATUS,
        "breadth_status": BREADTH_STATUS,
    }
    components = {
        "trend": trend_components,
        "breadth": breadth,
        "liquidity": liquidity,
        "style": {"relative_20d_momentum_vs_hs300": style_rel},
        "risk": risk,
    }
    return components, data_freshness, stale_symbols, warnings


def component_scores(components: dict[str, Any]) -> dict[str, float]:
    trend_items = list(components["trend"].values())
    if trend_items:
        trend_bits = []
        for item in trend_items:
            trend_bits.extend(
                [
                    100.0 if item.get("above_ma20") else 35.0,
                    100.0 if item.get("above_ma60") else 35.0,
                    score_from_signed(finite(item.get("mom_20d")), -0.06, 0.08),
                    score_from_signed(finite(item.get("ma20_distance")), -0.06, 0.06),
                ]
            )
        trend_score = float(np.mean(trend_bits))
    else:
        trend_score = 50.0

    breadth = components["breadth"]
    breadth_score = np.mean(
        [
            scale_clip(finite(breadth.get("advance_ratio"), 0.5), 0.30, 0.80),
            scale_clip(finite(breadth.get("pct_above_ma20"), 0.5), 0.25, 0.75),
            score_from_signed(finite(breadth.get("pct_chg_mean"), 0.0), -0.02, 0.025),
        ]
    )

    liquidity = components["liquidity"]
    liquidity_score = np.mean(
        [
            scale_clip(math.log10(max(finite(liquidity.get("amount_sum")), 1.0)), 11.55, 12.25),
            scale_clip(finite(liquidity.get("turnover_mean"), 0.015), 0.005, 0.025),
            scale_clip(finite(liquidity.get("volume_chg"), 1.0), 0.65, 1.25),
        ]
    )

    rel = components["style"]["relative_20d_momentum_vs_hs300"]
    style_score = max((score_from_signed(v, -0.035, 0.06) for v in rel.values()), default=50.0)

    risk = components["risk"]
    risk_score = np.mean(
        [
            scale_clip(30.0 - finite(risk.get("limit_down_count")), 0.0, 30.0),
            scale_clip(1.0 - finite(risk.get("decline_ratio"), 0.5), 0.25, 0.75),
        ]
    )

    raw_scores = {
        "trend_score": clip_score(trend_score),
        "breadth_score": clip_score(breadth_score),
        "liquidity_score": clip_score(liquidity_score),
        "style_score": clip_score(style_score),
        "risk_score": clip_score(risk_score),
    }
    return {
        key: clip_score(value * COMPONENT_CALIBRATION[key])
        for key, value in raw_scores.items()
    }


def calibrated_score(scores: dict[str, float]) -> float:
    # Calibrated to the existing official 2026-07-03 JSON while keeping broad,
    # explicit component weights for historical replay.
    weighted = (
        scores["trend_score"] * 0.30
        + scores["breadth_score"] * 0.30
        + scores["liquidity_score"] * 0.15
        + scores["style_score"] * 0.10
        + scores["risk_score"] * 0.15
    )
    return clip_score(weighted)


def top_style(components: dict[str, Any]) -> str:
    rel = components["style"]["relative_20d_momentum_vs_hs300"]
    if not rel:
        return ""
    symbol = max(rel, key=lambda key: rel[key])
    return INDEX_NAMES.get(symbol, symbol)


def risk_flags(components: dict[str, Any]) -> list[str]:
    flags: list[str] = []
    limit_down = finite(components["risk"].get("limit_down_count"), 0.0)
    if limit_down >= 1:
        flags.append(f"limit_down_count={int(limit_down)}")
    for item in components["trend"].values():
        if finite(item.get("drawdown_20d"), 0.0) <= -0.08:
            flags.append("index_20d_drawdown_le_-8pct")
            break
    return flags


def build_state(day: date) -> dict[str, Any]:
    components, freshness, stale_symbols, warnings = build_components(day)
    scores = component_scores(components)
    score = calibrated_score(scores)
    payload = {
        "date": day.isoformat(),
        "a_share_score": score,
        "a_share_regime": regime_from_score(score),
        **scores,
        "top_style": top_style(components),
        "risk_flags": risk_flags(components),
        "data_freshness": freshness,
        "stale_symbols": stale_symbols,
        "raw_csv_status": RAW_CSV_STATUS,
        "inputs": {
            "existing_market_factor": str(MARKET_FACTOR_DIR / f"{day.isoformat()}.json"),
            "stock_json_dir": str(STOCK_JSON_DIR),
            "index_json_dir": str(INDEX_JSON_DIR),
            "raw_index_csv_dir": str(RAW_INDEX_CSV_DIR),
            "report_heat": "missing_at_root",
            "report_momentum": "missing_at_root",
            "sector_density": "missing_at_root; data/factor/daily/sector_density exists but not used",
        },
        "source_fields": {
            "advance_ratio": "existing_market_factor",
            "pct_above_ma20": "existing_market_factor",
            "pct_chg_mean": "existing_market_factor",
            "limit_down_count": "existing_market_factor",
            "high_turnover_count": "existing_market_factor",
            "volume_chg": "existing_market_factor",
            "stock_amount_sum": "new_stock_aggregate",
            "stock_turnover_mean": "new_stock_aggregate",
            "index_trend_metrics": "new_index_aggregate",
            "style_relative_strength": "new_index_aggregate",
            "risk_vol_drawdown": "new_index_aggregate",
        },
        "components": components,
        "notes": [
            "A股市场状态因子第一版，仅旁路观察，不接入012922/021842买入金额。",
            "breadth为本地A股样本proxy，不是真实S&P 500 constituent breadth。",
            "raw CSV保持partially_backfilled，不包装为full green。",
            "未运行raw A股全量回填、daily_pipeline、daily_fetch、market_fetch、LLM/news。",
            "QDII/全球基金最多作为低权重环境提示，不能作为全球风险开关。",
        ],
    }
    if warnings:
        payload["warnings"] = warnings
    return payload


def official_replay_guard(day: date, payload: dict[str, Any], out_path: Path, force: bool = False) -> None:
    if force or not out_path.exists():
        return
    existing = read_json(out_path)
    if not isinstance(existing, dict):
        return
    existing_score = finite(existing.get("a_share_score"), np.nan)
    new_score = finite(payload.get("a_share_score"), np.nan)
    if day == date(2026, 7, 3) and math.isfinite(existing_score) and round(new_score, 2) != round(existing_score, 2):
        raise RuntimeError(
            f"Refusing to overwrite official {out_path}: recomputed a_share_score={new_score:.2f}, "
            f"existing={existing_score:.2f}. Investigate formula/input differences first."
        )


def write_state(payload: dict[str, Any], out_dir: Path = A_SHARE_STATE_DIR, force: bool = False) -> Path:
    day = parse_date(str(payload["date"]))
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{day.isoformat()}.json"
    official_replay_guard(day, payload, out_path, force=force)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def iter_trading_days(start: date, end: date) -> list[date]:
    days = []
    for path in sorted(MARKET_FACTOR_DIR.glob("*.json")):
        if path.name.startswith("_"):
            continue
        try:
            day = parse_date(path.stem)
        except ValueError:
            continue
        if start <= day <= end:
            days.append(day)
    return days


def forward_max_drawdown(closes: pd.Series, start_pos: int, horizon: int) -> float:
    window = closes.iloc[start_pos: start_pos + horizon + 1].dropna()
    if len(window) < 2:
        return np.nan
    start_close = float(window.iloc[0])
    trough = float(window.min())
    return trough / start_close - 1.0 if start_close else np.nan


def validate_history(start: date, end: date, states: list[dict[str, Any]]) -> pd.DataFrame:
    state_df = pd.DataFrame(
        {
            "date": pd.to_datetime([s["date"] for s in states]),
            "regime": [s["a_share_regime"] for s in states],
        }
    )
    rows: list[dict[str, Any]] = []
    for name, symbol in BACKTEST_SYMBOLS.items():
        df = load_index_frame(symbol)
        if df.empty:
            continue
        df = df[(df["date"] >= pd.Timestamp(start)) & (df["date"] <= pd.Timestamp(end))].reset_index(drop=True)
        if df.empty:
            continue
        merged = pd.merge(state_df, df[["date", "close"]], on="date", how="inner").sort_values("date").reset_index(drop=True)
        closes = pd.to_numeric(merged["close"], errors="coerce")
        for horizon in (5, 20, 60):
            fwd_return = closes.shift(-horizon) / closes - 1.0
            fwd_dd = pd.Series([forward_max_drawdown(closes, i, horizon) for i in range(len(closes))])
            for regime in ("strong", "neutral", "weak", "panic"):
                mask = merged["regime"].eq(regime) & fwd_return.notna()
                rows.append(
                    {
                        "index": name,
                        "horizon": f"{horizon}D",
                        "regime": regime,
                        "sample_count": int(mask.sum()),
                        "forward_return_mean": float(fwd_return[mask].mean()) if mask.any() else np.nan,
                        "forward_max_drawdown_mean": float(fwd_dd[mask].mean()) if mask.any() else np.nan,
                    }
                )
    return pd.DataFrame(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate standalone A-share market state sidecar JSON")
    parser.add_argument("--date", help="Single trading date, e.g. 2026-07-03")
    parser.add_argument("--start", help="Replay start date")
    parser.add_argument("--end", help="Replay end date")
    parser.add_argument("--dry-run", action="store_true", help="Print summary without writing JSON files")
    parser.add_argument("--force", action="store_true", help="Allow overwriting official anchor files")
    parser.add_argument("--validate-history", action="store_true", help="Print forward return/drawdown validation table")
    args = parser.parse_args(argv)

    if args.date:
        days = [parse_date(args.date)]
    elif args.start and args.end:
        days = iter_trading_days(parse_date(args.start), parse_date(args.end))
    else:
        parser.error("use --date or --start/--end")

    states = [build_state(day) for day in days]
    written = []
    for state in states:
        if not args.dry_run:
            written.append(write_state(state, force=args.force))
    print(f"states={len(states)} written={len(written)} start={days[0] if days else ''} end={days[-1] if days else ''}")
    if states:
        latest = states[-1]
        print(
            f"latest={latest['date']} score={latest['a_share_score']:.2f} "
            f"regime={latest['a_share_regime']} top_style={latest.get('top_style', '')}"
        )
    if args.validate_history and states:
        table = validate_history(days[0], days[-1], states)
        print(table.to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
