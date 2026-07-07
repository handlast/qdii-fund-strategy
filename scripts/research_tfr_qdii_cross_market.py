"""Research-only TFR QDII cross-market factor study.

This script is isolated from production daily strategy code. It only reads
local NAV, fund universe, market proxy, macro, valuation, and breadth files,
and writes research outputs under results/research/ only when --write is passed.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.metrics import classify_nav_basis

DATA_DIR = _ROOT / "data"
RESULTS_DIR = _ROOT / "results" / "research"
NAV_DIR = DATA_DIR / "historical" / "nav"

HORIZONS = (5, 20, 60)
TRAIN_START = pd.Timestamp("2021-01-01")
TRAIN_END = pd.Timestamp("2024-12-31")
TEST_START = pd.Timestamp("2025-01-01")
TEST_END = pd.Timestamp("2026-12-31")

SIGNAL_LAG_ASSUMPTION = (
    "signal_t_maps_to_strict_next_available_nav_date; searchsorted_side=right; "
    "no_same_day_nav; QDII_NAV_may_publish_T+1_or_T+2"
)

QDII_THEMES = (
    "美国科技/纳指",
    "全球成长/全球配置",
    "港股科技/港股互联网",
    "黄金/油气/商品类 QDII",
    "其他海外",
)

QDII_KEYWORDS = (
    "QDII",
    "海外",
    "境外",
    "全球",
    "国际",
    "美国",
    "美股",
    "纳斯达克",
    "纳指",
    "标普",
    "S&P",
    "SP500",
    "恒生",
    "港股",
    "香港",
    "中概",
    "中国互联网",
    "亚洲",
    "亚太",
    "印度",
    "越南",
    "德国",
    "日本",
    "黄金",
    "油气",
    "原油",
    "商品",
    "美元",
)

COMMODITY_KEYWORDS = ("黄金", "金", "油气", "原油", "石油", "商品", "资源", "能源")
HK_TECH_KEYWORDS = ("恒生科技", "港股科技", "港股互联网", "香港科技", "中国互联网", "中概", "港股", "香港", "恒生")
US_TECH_KEYWORDS = ("纳斯达克", "纳指", "NASDAQ", "美国科技", "美股科技", "标普", "S&P", "SP500", "美国", "美股")
GLOBAL_KEYWORDS = ("全球", "国际", "海外", "全球配置", "全球精选", "全球成长", "世界")


@dataclass(frozen=True)
class FactorMeta:
    factor: str
    family: str
    source: str
    path: str
    description: str
    economic_direction: str = "higher_is_better"
    is_proxy: bool = False
    proxy_note: str = ""


@dataclass
class SourceInventory:
    source: str
    kind: str
    path: str
    status: str
    rows: int = 0
    columns: str = ""
    factors: int = 0
    start_date: str = ""
    end_date: str = ""
    is_proxy: bool = False
    notes: str = ""

    def to_row(self) -> dict[str, object]:
        return {
            "source": self.source,
            "kind": self.kind,
            "path": self.path,
            "status": self.status,
            "rows": self.rows,
            "columns": self.columns,
            "factors": self.factors,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "is_proxy": self.is_proxy,
            "notes": self.notes,
        }


def repair_mojibake(text: object) -> str:
    raw = str(text or "")
    try:
        repaired = raw.encode("latin1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return raw
    raw_cjk = sum("\u4e00" <= ch <= "\u9fff" for ch in raw)
    repaired_cjk = sum("\u4e00" <= ch <= "\u9fff" for ch in repaired)
    return repaired if repaired_cjk > raw_cjk else raw


def parse_timestamp(value: object) -> pd.Timestamp | None:
    if value is None:
        return None
    try:
        ts = pd.Timestamp(str(value)[:10])
    except Exception:
        return None
    return None if pd.isna(ts) else ts.normalize()


def split_label(value: object) -> str:
    ts = parse_timestamp(value)
    if ts is None:
        return "other"
    if TRAIN_START <= ts <= TRAIN_END:
        return "train"
    if TEST_START <= ts <= TEST_END:
        return "test"
    return "other"


def finite_float(value: object) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return np.nan
    return out if math.isfinite(out) else np.nan


def load_fund_names(data_dir: Path) -> dict[str, str]:
    path = data_dir / "fund_names.json"
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(payload, dict):
        return {}
    return {str(code).zfill(6): repair_mojibake(name) for code, name in payload.items()}


def load_funds_universe(data_dir: Path) -> pd.DataFrame:
    path = data_dir / "historical" / "funds_universe.csv"
    if not path.exists():
        return pd.DataFrame(columns=["code", "name", "type"])
    try:
        df = pd.read_csv(path, dtype={"code": str})
    except Exception:
        return pd.DataFrame(columns=["code", "name", "type"])
    if "code" not in df.columns:
        return pd.DataFrame(columns=["code", "name", "type"])
    df["code"] = df["code"].astype(str).str.zfill(6)
    if "name" not in df.columns:
        df["name"] = ""
    if "type" not in df.columns:
        df["type"] = ""
    df["name"] = df["name"].map(repair_mojibake)
    df["type"] = df["type"].fillna("").astype(str)
    return df[["code", "name", "type"]].drop_duplicates("code", keep="first")


def normalized_text(text: object) -> str:
    return str(text or "").upper().replace("（", "(").replace("）", ")")


def has_any_keyword(text: str, keywords: tuple[str, ...]) -> bool:
    upper = normalized_text(text)
    return any(keyword.upper() in upper for keyword in keywords)


def is_qdii_candidate(code: str, name: str, fund_type: str, universe_codes: set[str]) -> bool:
    combined = f"{name} {fund_type}"
    return code in universe_codes or has_any_keyword(combined, QDII_KEYWORDS)


def classify_qdii_theme(name: str, fund_type: str = "") -> str:
    combined = f"{name} {fund_type}"
    if has_any_keyword(combined, COMMODITY_KEYWORDS):
        return "黄金/油气/商品类 QDII"
    if has_any_keyword(combined, HK_TECH_KEYWORDS):
        return "港股科技/港股互联网"
    if has_any_keyword(combined, US_TECH_KEYWORDS):
        return "美国科技/纳指"
    if has_any_keyword(combined, GLOBAL_KEYWORDS):
        return "全球成长/全球配置"
    return "其他海外"


def normalize_share_class_name(name: str, fallback_code: str) -> str:
    if not name:
        return fallback_code
    base = normalized_text(name)
    base = re.sub(r"\s+", "", base)
    base = re.sub(r"\((后端|前端|A|B|C|D|E|I|R|Y)\)$", "", base)
    base = re.sub(r"(人民币|美元现汇|美元现钞|美元)?(A|B|C|D|E|I|R|Y)(类)?$", r"\1", base)
    base = re.sub(r"(A/B|A类|B类|C类|D类|E类|I类|R类|Y类)$", "", base)
    return base or fallback_code


def count_csv_rows(path: Path) -> int:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            return max(sum(1 for _ in handle) - 1, 0)
    except OSError:
        return 0


def select_qdii_pool(data_dir: Path, min_nav_rows: int = 250) -> tuple[pd.DataFrame, SourceInventory]:
    nav_dir = data_dir / "historical" / "nav"
    names = load_fund_names(data_dir)
    universe = load_funds_universe(data_dir)
    universe_names = dict(zip(universe["code"], universe["name"]))
    universe_types = dict(zip(universe["code"], universe["type"]))
    universe_codes = set(universe["code"])

    inventory = SourceInventory("qdii_fund_pool", "nav_csv_pool", str(nav_dir), "ok")
    if not nav_dir.exists():
        inventory.status = "missing"
        return pd.DataFrame(), inventory

    candidates: list[dict[str, object]] = []
    too_short = 0
    non_qdii = 0
    missing_name = 0
    for path in sorted(nav_dir.glob("*.csv")):
        inventory.rows += 1
        code = path.stem.zfill(6)
        nav_rows = count_csv_rows(path)
        if nav_rows < min_nav_rows:
            too_short += 1
            continue
        name = universe_names.get(code) or names.get(code, "")
        fund_type = universe_types.get(code, "")
        if not name:
            missing_name += 1
        if not is_qdii_candidate(code, name, fund_type, universe_codes):
            non_qdii += 1
            continue
        candidates.append(
            {
                "code": code,
                "name": name,
                "fund_type": fund_type,
                "theme": classify_qdii_theme(name, fund_type),
                "nav_rows": nav_rows,
                "dedupe_key": normalize_share_class_name(name, code),
                "from_universe": code in universe_codes,
            }
        )

    selected: dict[str, dict[str, object]] = {}
    for item in sorted(candidates, key=lambda row: (-int(row["nav_rows"]), str(row["code"]))):
        selected.setdefault(str(item["dedupe_key"]), item)

    rows = sorted(selected.values(), key=lambda row: (str(row["theme"]), str(row["code"])))
    out = pd.DataFrame(rows)
    inventory.factors = int(out["theme"].nunique()) if not out.empty else 0
    inventory.columns = "code,name,fund_type,theme,nav_rows,dedupe_key,from_universe"
    inventory.notes = (
        f"min_nav_rows={min_nav_rows}; candidates_before_dedupe={len(candidates)}; "
        f"deduped={len(out)}; too_short={too_short}; non_qdii={non_qdii}; "
        f"missing_name={missing_name}; A/C_share_classes_deduped_by_name"
    )
    if out.empty:
        inventory.status = "empty"
    return out, inventory


def load_nav_wide(nav_dir: Path, funds: pd.DataFrame) -> tuple[pd.DataFrame, SourceInventory]:
    inventory = SourceInventory("qdii_nav_wide", "nav_csv", str(nav_dir), "ok")
    frames: dict[str, pd.Series] = {}
    nav_basis_by_code: dict[str, str] = {}
    return_basis_by_code: dict[str, str] = {}
    degraded_by_code: dict[str, bool] = {}
    degraded_reason_by_code: dict[str, str] = {}
    for code in list(funds.get("code", [])):
        path = nav_dir / f"{str(code).zfill(6)}.csv"
        if not path.exists():
            continue
        try:
            df = pd.read_csv(path)
        except Exception:
            continue
        if "date" not in df.columns:
            continue
        basis = classify_nav_basis(df, context=f"qdii_nav_wide:{path}")
        nav_basis = str(basis["nav_basis_used"])
        if not nav_basis or nav_basis not in df.columns:
            continue
        df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
        df[nav_basis] = pd.to_numeric(df[nav_basis], errors="coerce")
        df = df.dropna(subset=["date", nav_basis]).sort_values("date").drop_duplicates("date", keep="last")
        if df.empty:
            continue
        normalized_code = str(code).zfill(6)
        frames[normalized_code] = df.set_index("date")[nav_basis].astype(float)
        nav_basis_by_code[normalized_code] = nav_basis
        return_basis_by_code[normalized_code] = str(basis["return_basis"])
        degraded_by_code[normalized_code] = bool(basis["degraded"])
        degraded_reason_by_code[normalized_code] = str(basis["degraded_reason"])

    if not frames:
        inventory.status = "empty"
        return pd.DataFrame(), inventory

    nav_wide = pd.DataFrame(frames).sort_index().replace([np.inf, -np.inf], np.nan)
    basis_counts = {basis: list(nav_basis_by_code.values()).count(basis) for basis in sorted(set(nav_basis_by_code.values()))}
    return_basis_counts = {
        basis: list(return_basis_by_code.values()).count(basis)
        for basis in sorted(set(return_basis_by_code.values()))
    }
    degraded_count = sum(1 for value in degraded_by_code.values() if value)
    nav_wide.attrs["nav_basis_by_code"] = nav_basis_by_code
    nav_wide.attrs["return_basis_by_code"] = return_basis_by_code
    nav_wide.attrs["degraded_by_code"] = degraded_by_code
    nav_wide.attrs["degraded_reason_by_code"] = degraded_reason_by_code
    nav_wide.attrs["nav_basis_counts"] = basis_counts
    nav_wide.attrs["return_basis_counts"] = return_basis_counts
    nav_wide.attrs["research_only"] = True
    nav_wide.attrs["production_allowed"] = False
    nav_wide.attrs["degraded_count"] = degraded_count
    inventory.rows = int(nav_wide.shape[0])
    inventory.factors = int(nav_wide.shape[1])
    inventory.columns = ",".join(nav_wide.columns[:10])
    inventory.start_date = nav_wide.index.min().date().isoformat()
    inventory.end_date = nav_wide.index.max().date().isoformat()
    inventory.notes = (
        "research_only=true; production_allowed=false; "
        f"nav_basis_counts={basis_counts}; return_basis_counts={return_basis_counts}; "
        f"degraded_count={degraded_count}; execution_price_basis=unit_nav"
    )
    return nav_wide, inventory


def build_forward_return_panel(nav_wide: pd.DataFrame, horizon: int) -> pd.DataFrame:
    frames: dict[str, pd.Series] = {}
    for code in nav_wide.columns:
        nav = nav_wide[code].dropna()
        frames[code] = nav.shift(-horizon) / nav - 1.0
    return pd.DataFrame(frames).sort_index().replace([np.inf, -np.inf], np.nan)


def first_existing(paths: list[Path]) -> Path:
    for path in paths:
        if path.exists():
            return path
    return paths[0]


def read_numeric_csv(path: Path, source: str, kind: str = "csv", is_proxy: bool = False) -> tuple[pd.DataFrame, SourceInventory]:
    inventory = SourceInventory(source, kind, str(path), "ok", is_proxy=is_proxy)
    if not path.exists():
        inventory.status = "missing"
        return pd.DataFrame(), inventory
    try:
        raw = pd.read_csv(path)
    except Exception as exc:
        inventory.status = "parse_error"
        inventory.notes = str(exc)
        return pd.DataFrame(), inventory

    date_col = next((c for c in raw.columns if str(c).lower() in {"date", "datetime", "trade_date", "日期"}), None)
    if date_col is None:
        inventory.status = "missing_date"
        inventory.columns = ",".join(map(str, raw.columns))
        return pd.DataFrame(), inventory

    raw["date"] = pd.to_datetime(raw[date_col], errors="coerce").dt.normalize()
    numeric: dict[str, pd.Series] = {}
    for col in raw.columns:
        if col in {date_col, "date"}:
            continue
        values = pd.to_numeric(raw[col], errors="coerce")
        if values.notna().any():
            numeric[str(col)] = values

    if not numeric:
        inventory.status = "no_numeric_columns"
        inventory.columns = ",".join(map(str, raw.columns))
        return pd.DataFrame(), inventory

    frame = pd.DataFrame({"date": raw["date"], **numeric}).dropna(subset=["date"])
    frame = frame.groupby("date").mean(numeric_only=True).sort_index()
    inventory.rows = int(frame.shape[0])
    inventory.columns = ",".join(frame.columns)
    inventory.start_date = frame.index.min().date().isoformat() if not frame.empty else ""
    inventory.end_date = frame.index.max().date().isoformat() if not frame.empty else ""
    return frame, inventory


def choose_value_column(frame: pd.DataFrame, preferred: str | None = None) -> str | None:
    if frame.empty:
        return None
    candidates = []
    if preferred:
        candidates.append(preferred)
    candidates.extend(["value", "close", "Close", "CLOSE"])
    candidates.extend([c for c in frame.columns if str(c).lower().endswith("_close")])
    for col in candidates:
        if col in frame.columns:
            return col
    return str(frame.columns[0])


def clean_factor(series: pd.Series) -> pd.Series:
    out = pd.to_numeric(series, errors="coerce").astype(float)
    return out.replace([np.inf, -np.inf], np.nan).dropna()


def add_factor(
    factors: dict[str, pd.Series],
    metas: dict[str, FactorMeta],
    name: str,
    series: pd.Series,
    meta: FactorMeta,
) -> None:
    cleaned = clean_factor(series)
    if cleaned.count() < 10 or cleaned.nunique() < 2:
        return
    factors[name] = cleaned
    metas[name] = meta


def add_price_proxy_factors(
    factors: dict[str, pd.Series],
    metas: dict[str, FactorMeta],
    base: str,
    close: pd.Series,
    path: Path,
    family: str,
    source: str,
    description: str,
    is_proxy: bool,
    proxy_note: str = "",
) -> None:
    close = clean_factor(close)
    returns = close.pct_change(fill_method=None)
    for window in (5, 20, 60):
        factor = f"{base}_mom_{window}d"
        add_factor(
            factors,
            metas,
            factor,
            close.pct_change(window, fill_method=None),
            FactorMeta(factor, family, source, str(path), f"{description} {window}D momentum", "higher_is_better", is_proxy, proxy_note),
        )
    factor = f"{base}_vol_20d_inv"
    add_factor(
        factors,
        metas,
        factor,
        -(returns.rolling(20, min_periods=15).std() * math.sqrt(252)),
        FactorMeta(factor, "risk_appetite", source, str(path), f"{description} inverse 20D realized volatility", "higher_is_better", is_proxy, proxy_note),
    )
    factor = f"{base}_drawdown_20d"
    add_factor(
        factors,
        metas,
        factor,
        close / close.rolling(20, min_periods=15).max() - 1.0,
        FactorMeta(factor, "risk_appetite", source, str(path), f"{description} 20D drawdown; closer to zero is better", "higher_is_better", is_proxy, proxy_note),
    )


def add_macro_level_and_change(
    factors: dict[str, pd.Series],
    metas: dict[str, FactorMeta],
    base: str,
    series: pd.Series,
    path: Path,
    family: str,
    source: str,
    description: str,
    level_sign: float = 1.0,
    change_mode: str = "pct",
    direction: str = "higher_is_better",
    is_proxy: bool = False,
) -> None:
    values = clean_factor(series)
    level_factor = f"{base}_level" if level_sign > 0 else f"{base}_level_inv"
    add_factor(
        factors,
        metas,
        level_factor,
        values * level_sign,
        FactorMeta(level_factor, family, source, str(path), description, direction, is_proxy),
    )
    for window in (20, 60):
        changed = values.pct_change(window, fill_method=None) if change_mode == "pct" else values.diff(window)
        factor = f"{base}_chg_{window}d" if level_sign > 0 else f"{base}_chg_{window}d_inv"
        add_factor(
            factors,
            metas,
            factor,
            changed * level_sign,
            FactorMeta(factor, family, source, str(path), f"{description} {window}D change", direction, is_proxy),
        )


def load_cross_market_factors(data_dir: Path) -> tuple[pd.DataFrame, dict[str, FactorMeta], list[SourceInventory]]:
    factors: dict[str, pd.Series] = {}
    metas: dict[str, FactorMeta] = {}
    inventory: list[SourceInventory] = []
    price_closes: dict[str, pd.Series] = {}

    etf_dir = data_dir / "raw" / "market" / "etf"
    price_sources = [
        ("sp500_spy_proxy", etf_dir / "spy.csv", "spy_close", "overseas_index_trend", "SPY ETF", "S&P 500 via SPY ETF proxy", True, "SPY ETF close proxy, not index constituent data"),
        ("nasdaq_qqq_proxy", etf_dir / "qqq.csv", "qqq_close", "overseas_index_trend", "QQQ ETF", "Nasdaq 100 via QQQ ETF proxy", True, "QQQ ETF close proxy"),
        ("nasdaq_local_etf_proxy", etf_dir / "nasdaq.csv", "close", "overseas_index_trend", "local Nasdaq ETF", "local Nasdaq-themed ETF proxy", True, "local ETF proxy, not Nasdaq index itself"),
        ("sp500_equal_weight_rsp_proxy", etf_dir / "rsp.csv", "rsp_close", "overseas_breadth", "RSP ETF", "S&P 500 equal-weight RSP proxy", True, "RSP ETF proxy for equal-weight breadth"),
        ("gold_etf_proxy", etf_dir / "gold.csv", "close", "theme_proxy", "gold ETF", "gold ETF proxy", True, "local gold ETF proxy"),
    ]
    for base, path, preferred, family, source, desc, is_proxy, proxy_note in price_sources:
        frame, inv = read_numeric_csv(path, source, "price_csv", is_proxy=is_proxy)
        inventory.append(inv)
        col = choose_value_column(frame, preferred)
        if col is None:
            continue
        close = frame[col]
        price_closes[base] = close
        before = len(factors)
        add_price_proxy_factors(factors, metas, base, close, path, family, source, desc, is_proxy, proxy_note)
        inv.factors = len(factors) - before

    macro_dir = data_dir / "raw" / "market" / "macro"
    macro_specs = [
        ("vix", first_existing([macro_dir / "vix.csv", data_dir / "vix_history.csv"]), "value", "risk_appetite", "VIX", "VIX inverse risk appetite", -1.0, "pct", "higher_is_better"),
        ("dxy", macro_dir / "dxy.csv", "value", "currency", "DXY", "US dollar index, empirical sign", 1.0, "pct", "empirical_sign"),
        ("usdcny", macro_dir / "usdcny.csv", "value", "currency", "USD/CNY", "USD/CNY, empirical sign for RMB QDII returns", 1.0, "pct", "empirical_sign"),
        ("us10y", macro_dir / "us10y.csv", "value", "us_rates", "US10Y", "US 10Y yield inverse", -1.0, "diff", "higher_is_better"),
        ("tips10y", macro_dir / "tips10y.csv", "value", "us_rates", "US10Y real yield", "US 10Y real yield inverse", -1.0, "diff", "higher_is_better"),
        ("yield_spread_us", macro_dir / "yield_spread_us.csv", "value", "us_rates", "US yield spread", "US yield curve spread", 1.0, "diff", "empirical_sign"),
        ("credit_spread", macro_dir / "credit_spread.csv", "value", "risk_appetite", "credit spread", "credit spread inverse risk appetite", -1.0, "diff", "higher_is_better"),
    ]
    for base, path, preferred, family, source, desc, sign, change_mode, direction in macro_specs:
        frame, inv = read_numeric_csv(path, source, "macro_csv")
        inventory.append(inv)
        col = choose_value_column(frame, preferred)
        if col is None:
            continue
        before = len(factors)
        add_macro_level_and_change(factors, metas, base, frame[col], path, family, source, desc, sign, change_mode, direction)
        inv.factors = len(factors) - before

    commodity_specs = [
        ("gold_macro", macro_dir / "gold.csv", "value", "gold price macro"),
        ("crude_oil", macro_dir / "crude_oil.csv", "value", "crude oil price macro"),
    ]
    for base, path, preferred, desc in commodity_specs:
        frame, inv = read_numeric_csv(path, desc, "macro_csv")
        inventory.append(inv)
        col = choose_value_column(frame, preferred)
        if col is None:
            continue
        before = len(factors)
        add_price_proxy_factors(factors, metas, base, frame[col], path, "theme_proxy", desc, desc, False)
        inv.factors = len(factors) - before

    valuation_path = data_dir / "sp500_valuation.csv"
    valuation, inv = read_numeric_csv(valuation_path, "sp500_valuation", "valuation_csv")
    inventory.append(inv)
    before = len(factors)
    for col in ("sp500_pe", "sp500_forward_pe", "sp500_cape"):
        if col not in valuation.columns:
            continue
        factor = f"{col}_inv"
        values = clean_factor(valuation[col])
        add_factor(
            factors,
            metas,
            factor,
            -values,
            FactorMeta(factor, "valuation", "sp500_valuation", str(valuation_path), f"inverse {col}; lower valuation is better"),
        )
        factor_chg = f"{col}_chg_12m_inv"
        add_factor(
            factors,
            metas,
            factor_chg,
            -values.diff(12),
            FactorMeta(factor_chg, "valuation", "sp500_valuation", str(valuation_path), f"inverse 12M change in {col}"),
        )
    inv.factors = len(factors) - before

    breadth_path = data_dir / "sp500_breadth.csv"
    breadth, inv = read_numeric_csv(breadth_path, "sp500_breadth_proxy", "breadth_csv", is_proxy=True)
    inventory.append(inv)
    before = len(factors)
    breadth_proxy_note = "proxy_etf_rsp_spy / local breadth proxy; not true S&P 500 constituent breadth"
    for col in ("sp500_above_50dma_pct", "sp500_above_200dma_pct", "sp500_new_highs_new_lows"):
        if col in breadth.columns:
            factor = f"{col}_proxy"
            add_factor(
                factors,
                metas,
                factor,
                breadth[col],
                FactorMeta(factor, "overseas_breadth", "sp500_breadth", str(breadth_path), f"{col} proxy", "higher_is_better", True, breadth_proxy_note),
            )
    if "sp500_advance_decline_line" in breadth.columns:
        factor = "sp500_advance_decline_line_chg_20d_proxy"
        add_factor(
            factors,
            metas,
            factor,
            breadth["sp500_advance_decline_line"].diff(20),
            FactorMeta(factor, "overseas_breadth", "sp500_breadth", str(breadth_path), "20D change in advance-decline proxy", "higher_is_better", True, breadth_proxy_note),
        )
    inv.factors = len(factors) - before

    if "sp500_spy_proxy" in price_closes and "sp500_equal_weight_rsp_proxy" in price_closes:
        rel = clean_factor(price_closes["sp500_equal_weight_rsp_proxy"]).div(clean_factor(price_closes["sp500_spy_proxy"]), fill_value=np.nan)
        for window in (20, 60):
            factor = f"rsp_spy_relative_mom_{window}d_proxy"
            add_factor(
                factors,
                metas,
                factor,
                rel.pct_change(window, fill_method=None),
                FactorMeta(factor, "overseas_breadth", "RSP/SPY", "data/raw/market/etf/rsp.csv + spy.csv", f"RSP versus SPY relative momentum {window}D", "higher_is_better", True, breadth_proxy_note),
            )

    if "sp500_spy_proxy" in price_closes and "nasdaq_qqq_proxy" in price_closes:
        spy = clean_factor(price_closes["sp500_spy_proxy"])
        qqq = clean_factor(price_closes["nasdaq_qqq_proxy"])
        proxy = pd.concat([spy / spy.dropna().iloc[0], qqq / qqq.dropna().iloc[0]], axis=1).mean(axis=1)
        add_price_proxy_factors(
            factors,
            metas,
            "global_growth_proxy",
            proxy,
            etf_dir,
            "overseas_index_trend",
            "SPY/QQQ blended proxy",
            "global growth proxy from SPY and QQQ",
            True,
            "simple SPY/QQQ blend proxy, not a global index",
        )

    missing_hk = SourceInventory(
        "hstech_proxy",
        "price_csv",
        str(etf_dir / "hstech.csv"),
        "missing",
        is_proxy=True,
        notes="No local Hang Seng Tech proxy file found; HK tech funds are evaluated without a dedicated HSTECH factor.",
    )
    if not (etf_dir / "hstech.csv").exists() and not (etf_dir / "hangseng_tech.csv").exists():
        inventory.append(missing_hk)

    if not factors:
        return pd.DataFrame(), metas, inventory
    frame = pd.DataFrame(factors).sort_index().replace([np.inf, -np.inf], np.nan)
    return frame, metas, inventory


def map_signal_to_next_nav_date(signal: pd.Series, nav_calendar: pd.DatetimeIndex) -> pd.DataFrame:
    if signal.empty or nav_calendar.empty:
        return pd.DataFrame(columns=["signal_date", "factor_value", "calendar_lag_days"])
    calendar = pd.DatetimeIndex(nav_calendar).sort_values()
    rows: list[dict[str, object]] = []
    cleaned = clean_factor(signal).sort_index()
    for signal_date, value in cleaned.items():
        signal_ts = pd.Timestamp(signal_date).normalize()
        loc = calendar.searchsorted(signal_ts, side="right")
        if loc >= len(calendar):
            continue
        anchor = pd.Timestamp(calendar[loc]).normalize()
        rows.append(
            {
                "anchor_date": anchor,
                "signal_date": signal_ts,
                "factor_value": float(value),
                "calendar_lag_days": int((anchor - signal_ts).days),
            }
        )
    if not rows:
        return pd.DataFrame(columns=["signal_date", "factor_value", "calendar_lag_days"])
    mapped = pd.DataFrame(rows).sort_values(["anchor_date", "signal_date"])
    mapped = mapped.drop_duplicates("anchor_date", keep="last").set_index("anchor_date").sort_index()
    return mapped


def spearman_corr(left: pd.Series, right: pd.Series, min_obs: int) -> tuple[float, int]:
    aligned = pd.concat([left, right], axis=1).replace([np.inf, -np.inf], np.nan).dropna()
    n_obs = int(len(aligned))
    if n_obs < min_obs:
        return np.nan, n_obs
    if aligned.iloc[:, 0].nunique() < 2 or aligned.iloc[:, 1].nunique() < 2:
        return np.nan, n_obs
    return float(aligned.iloc[:, 0].corr(aligned.iloc[:, 1], method="spearman")), n_obs


def summarize_aligned(
    aligned: pd.DataFrame,
    split: str,
    min_obs: int,
) -> dict[str, object]:
    if split in {"train", "test"}:
        mask = aligned["signal_date"].map(split_label) == split
        sample = aligned.loc[mask]
    elif split == "full":
        sample = aligned
    else:
        sample = aligned.iloc[0:0]

    ic, n_obs = spearman_corr(sample["factor_value"], sample["forward_return"], min_obs)
    row: dict[str, object] = {
        "split": split,
        "sample_count": n_obs,
        "date_count": n_obs,
        "spearman_ic": ic,
        "icir": np.nan,
        "positive_ic_ratio": np.nan,
        "start_signal_date": "",
        "end_signal_date": "",
        "mean_calendar_lag_days": np.nan,
        "status": "ok" if math.isfinite(ic) else "insufficient_samples",
    }
    if sample.empty:
        return row

    row["start_signal_date"] = pd.Timestamp(sample["signal_date"].min()).date().isoformat()
    row["end_signal_date"] = pd.Timestamp(sample["signal_date"].max()).date().isoformat()
    row["mean_calendar_lag_days"] = float(sample["calendar_lag_days"].mean())

    yearly_ics: list[float] = []
    for _, group in sample.groupby(sample["signal_date"].dt.year):
        yearly_ic, _ = spearman_corr(group["factor_value"], group["forward_return"], min_obs)
        if math.isfinite(yearly_ic):
            yearly_ics.append(yearly_ic)
    if yearly_ics:
        row["positive_ic_ratio"] = float(np.mean(np.array(yearly_ics) > 0))
        if len(yearly_ics) > 1:
            std = float(np.std(yearly_ics, ddof=1))
            row["icir"] = float(np.mean(yearly_ics) / std) if std > 0 else np.nan
        else:
            row["icir"] = np.nan
    elif math.isfinite(ic):
        row["positive_ic_ratio"] = 1.0 if ic > 0 else 0.0
    return row


def yearly_detail_rows(
    aligned: pd.DataFrame,
    base: dict[str, object],
    min_obs: int,
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    if aligned.empty:
        return rows
    for year, group in aligned.groupby(aligned["signal_date"].dt.year):
        ic, n_obs = spearman_corr(group["factor_value"], group["forward_return"], min_obs)
        row = dict(base)
        row.update(
            {
                "period_type": "calendar_year",
                "period": int(year),
                "split": split_label(pd.Timestamp(int(year), 7, 1)),
                "sample_count": n_obs,
                "spearman_ic": ic,
                "status": "ok" if math.isfinite(ic) else "insufficient_samples",
                "start_signal_date": pd.Timestamp(group["signal_date"].min()).date().isoformat(),
                "end_signal_date": pd.Timestamp(group["signal_date"].max()).date().isoformat(),
                "mean_forward_return": float(group["forward_return"].mean()),
                "mean_factor_value": float(group["factor_value"].mean()),
                "mean_calendar_lag_days": float(group["calendar_lag_days"].mean()),
                "signal_lag": SIGNAL_LAG_ASSUMPTION,
            }
        )
        rows.append(row)
    return rows


def direction_label(ic: object, threshold: float = 0.02) -> str:
    try:
        value = float(ic)
    except (TypeError, ValueError):
        return "insufficient"
    if not math.isfinite(value) or abs(value) < threshold:
        return "flat"
    return "positive" if value > 0 else "negative"


def evaluate_time_series_ic(
    factors: pd.DataFrame,
    metas: dict[str, FactorMeta],
    nav_wide: pd.DataFrame,
    funds: pd.DataFrame,
    horizons: tuple[int, ...] = HORIZONS,
    min_obs: int = 20,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    summary_rows: list[dict[str, object]] = []
    detail_rows: list[dict[str, object]] = []
    nav_calendar = pd.DatetimeIndex(nav_wide.index).sort_values()
    theme_map = {theme: list(funds.loc[funds["theme"] == theme, "code"].astype(str).str.zfill(6)) for theme in QDII_THEMES}
    theme_map["ALL_QDII_EQUAL"] = list(funds["code"].astype(str).str.zfill(6))

    for horizon in horizons:
        forward_panel = build_forward_return_panel(nav_wide, horizon)
        for theme, codes in theme_map.items():
            valid_codes = [code for code in codes if code in forward_panel.columns]
            if not valid_codes:
                continue
            theme_forward = forward_panel[valid_codes].mean(axis=1, skipna=True)
            theme_count = forward_panel[valid_codes].count(axis=1)
            theme_forward[theme_count < 1] = np.nan

            for factor in factors.columns:
                meta = metas[factor]
                mapped = map_signal_to_next_nav_date(factors[factor], nav_calendar)
                if mapped.empty:
                    continue
                aligned = mapped.join(theme_forward.rename("forward_return"), how="inner").dropna(subset=["factor_value", "forward_return"])
                if aligned.empty:
                    continue
                aligned["theme_fund_count"] = theme_count.reindex(aligned.index)

                base = {
                    "ic_type": "time_series_theme",
                    "branch": "TFR_QDII",
                    "theme": theme,
                    "factor": factor,
                    "factor_family": meta.family,
                    "source": meta.source,
                    "source_path": meta.path,
                    "horizon": horizon,
                    "pool_size": len(valid_codes),
                    "is_proxy": meta.is_proxy,
                    "proxy_note": meta.proxy_note,
                    "economic_direction": meta.economic_direction,
                    "signal_lag": SIGNAL_LAG_ASSUMPTION,
                    "notes": "cross-market factor to QDII theme equal-weight forward return; no production signal",
                }
                for split in ("full", "train", "test"):
                    row = dict(base)
                    row.update(summarize_aligned(aligned, split, min_obs))
                    row["direction_label"] = direction_label(row["spearman_ic"])
                    row["mean_theme_fund_count"] = float(aligned["theme_fund_count"].mean())
                    summary_rows.append(row)
                detail_rows.extend(yearly_detail_rows(aligned, base, min_obs))

    return pd.DataFrame(summary_rows), pd.DataFrame(detail_rows)


def build_conclusions(summary: pd.DataFrame) -> dict[str, pd.DataFrame]:
    if summary.empty:
        empty = pd.DataFrame()
        return {"directional": empty, "candidates": empty, "explain_only": empty}
    test = summary[(summary["split"] == "test") & (summary["status"] == "ok")].copy()
    train = summary[(summary["split"] == "train") & (summary["status"] == "ok")][
        ["theme", "factor", "horizon", "spearman_ic"]
    ].rename(columns={"spearman_ic": "train_ic"})
    merged = test.merge(train, on=["theme", "factor", "horizon"], how="left")
    merged["abs_test_ic"] = merged["spearman_ic"].abs()
    merged["same_train_test_sign"] = np.sign(merged["spearman_ic"]) == np.sign(merged["train_ic"])
    directional = merged[merged["abs_test_ic"] >= 0.05].sort_values("abs_test_ic", ascending=False)
    candidates = directional[
        directional["same_train_test_sign"].fillna(False)
        & (directional["sample_count"] >= 20)
        & (directional["pool_size"] >= 2)
    ].sort_values("abs_test_ic", ascending=False)
    explain_only = directional[
        (~directional["same_train_test_sign"].fillna(False))
        | (directional["factor_family"].isin(["valuation", "overseas_breadth"]))
        | (directional["pool_size"] < 2)
    ].sort_values("abs_test_ic", ascending=False)
    return {
        "directional": directional,
        "candidates": candidates,
        "explain_only": explain_only,
    }


def format_float(value: object, digits: int = 4) -> str:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return ""
    return f"{out:.{digits}f}" if math.isfinite(out) else ""


def render_table(frame: pd.DataFrame, columns: list[str], max_rows: int = 15) -> list[str]:
    if frame.empty:
        return ["No rows."]
    lines = ["| " + " | ".join(columns) + " |", "|" + "|".join(["---"] * len(columns)) + "|"]
    for _, row in frame.head(max_rows).iterrows():
        cells = []
        for col in columns:
            value = row.get(col, "")
            if isinstance(value, (float, np.floating)):
                cells.append(format_float(value))
            else:
                cells.append(str(value))
        lines.append("| " + " | ".join(cells) + " |")
    return lines


def write_report(
    path: Path,
    summary: pd.DataFrame,
    detail: pd.DataFrame,
    inventory: pd.DataFrame,
    funds: pd.DataFrame,
    nav_wide: pd.DataFrame,
    factor_count: int,
) -> None:
    conclusions = build_conclusions(summary)
    theme_counts = funds.groupby("theme")["code"].count().reindex(QDII_THEMES, fill_value=0)
    lines = [
        "# TFR QDII Cross-Market Factor Research",
        "",
        "Scope: research-only Targeted Factor Routing QDII branch. No daily_strategy, daily pipeline, fetch, LLM/news, or buy amount logic was touched.",
        "",
        "## Signal Timing",
        "",
        f"- signal_lag: `{SIGNAL_LAG_ASSUMPTION}`",
        "- Signal date t is mapped to the strictly next available NAV date; same-day NAV is never used.",
        "- Forward returns are computed from that NAV anchor to the future NAV observation at 5D/20D/60D.",
        "",
        "## Pool",
        "",
        f"- Selected funds after NAV>=250 and A/C dedupe: {len(funds)}",
        f"- NAV coverage: {nav_wide.index.min().date().isoformat() if not nav_wide.empty else ''} to {nav_wide.index.max().date().isoformat() if not nav_wide.empty else ''}",
    ]
    for theme, count in theme_counts.items():
        lines.append(f"- {theme}: {int(count)}")

    lines.extend(
        [
            "",
            "## Factor Inputs",
            "",
            f"- Cross-market factor count: {factor_count}",
            "- `sp500_breadth` and `RSP/SPY` breadth are proxy inputs, not true S&P 500 constituent breadth.",
            "- Hang Seng Tech dedicated proxy is used only if a local file exists; missing local files are reported as missing.",
            "",
        ]
    )
    inv_cols = ["source", "status", "rows", "factors", "is_proxy", "notes"]
    lines.extend(render_table(inventory, inv_cols, max_rows=30))

    lines.extend(["", "## Sample-Out Directional Factors", ""])
    cols = ["theme", "factor", "horizon", "spearman_ic", "train_ic", "sample_count", "direction_label", "is_proxy"]
    lines.extend(render_table(conclusions["directional"], cols, max_rows=20))

    lines.extend(["", "## QDII Candidate Factors", ""])
    lines.append("Candidate means sample-out |IC|>=0.05, train/test same sign, at least 20 test observations, and theme pool size >=2. This is still research-only.")
    lines.extend(render_table(conclusions["candidates"], cols, max_rows=20))

    lines.extend(["", "## Explain-Only Factors", ""])
    lines.append("Explain-only includes directional but train/test-unstable, valuation/breadth proxy-heavy, or too-narrow theme evidence.")
    lines.extend(render_table(conclusions["explain_only"], cols, max_rows=20))

    lines.extend(
        [
            "",
            "## Output Files",
            "",
            "- `tfr_qdii_cross_market_summary.csv`: split-level time-series IC.",
            "- `tfr_qdii_cross_market_detail.csv`: calendar-year IC detail.",
            "- `tfr_qdii_cross_market_report.md`: this report.",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_research(
    data_dir: Path = DATA_DIR,
    results_dir: Path = RESULTS_DIR,
    min_nav_rows: int = 250,
    min_obs: int = 20,
    write: bool = False,
) -> dict[str, object]:
    funds, pool_inventory = select_qdii_pool(data_dir, min_nav_rows=min_nav_rows)
    nav_wide, nav_inventory = load_nav_wide(data_dir / "historical" / "nav", funds)
    if funds.empty or nav_wide.empty:
        raise RuntimeError("No QDII NAV data available after pool filtering")

    factors, metas, inventories = load_cross_market_factors(data_dir)
    if factors.empty:
        raise RuntimeError("No local cross-market factors found")

    summary, detail = evaluate_time_series_ic(factors, metas, nav_wide, funds, HORIZONS, min_obs=min_obs)
    inventory_df = pd.DataFrame([pool_inventory.to_row(), nav_inventory.to_row(), *[item.to_row() for item in inventories]])

    if not summary.empty:
        summary = summary.sort_values(["split", "theme", "horizon", "factor"]).reset_index(drop=True)
    if not detail.empty:
        detail = detail.sort_values(["theme", "horizon", "factor", "period"]).reset_index(drop=True)

    if write:
        results_dir.mkdir(parents=True, exist_ok=True)
        summary.to_csv(results_dir / "tfr_qdii_cross_market_summary.csv", index=False, encoding="utf-8-sig")
        detail.to_csv(results_dir / "tfr_qdii_cross_market_detail.csv", index=False, encoding="utf-8-sig")
        write_report(
            results_dir / "tfr_qdii_cross_market_report.md",
            summary,
            detail,
            inventory_df,
            funds,
            nav_wide,
            factor_count=int(factors.shape[1]),
        )

    return {
        "funds": funds,
        "nav_wide": nav_wide,
        "factors": factors,
        "summary": summary,
        "detail": detail,
        "inventory": inventory_df,
        "factor_meta": metas,
        "conclusions": build_conclusions(summary),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Research-only TFR QDII cross-market factor IC study")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--min-nav-rows", type=int, default=250)
    parser.add_argument("--min-obs", type=int, default=20)
    parser.add_argument("--write", action="store_true", help="Write research outputs under results/research/.")
    args = parser.parse_args()

    result = run_research(
        data_dir=args.data_dir,
        results_dir=args.results_dir,
        min_nav_rows=args.min_nav_rows,
        min_obs=args.min_obs,
        write=args.write,
    )
    print(
        "TFR QDII cross-market research complete: "
        f"funds={len(result['funds'])}, "
        f"factors={result['factors'].shape[1]}, "
        f"summary_rows={len(result['summary'])}, "
        f"detail_rows={len(result['detail'])}"
    )
    if args.write:
        print(f"Wrote {args.results_dir / 'tfr_qdii_cross_market_report.md'}")
        print(f"Wrote {args.results_dir / 'tfr_qdii_cross_market_summary.csv'}")
        print(f"Wrote {args.results_dir / 'tfr_qdii_cross_market_detail.csv'}")
    else:
        print("Dry-run only; pass --write to write research outputs.")


if __name__ == "__main__":
    main()
