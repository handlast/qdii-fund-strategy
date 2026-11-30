"""Research-only QDII holdings look-through model.

This module deliberately sits outside the production scoring registry.  It
scans the complete local NAV directory, keeps candidate discovery separate
from approved profile routing, and fails closed when holdings chronology or
underlying bars are not available.

The default local data currently contains a static holdings snapshot without
publication dates.  Such rows are retained for current-observation coverage
but are never used by the out-of-sample path.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.backtest.fund_profile import FundProfileRegistry, normalize_code


MODEL_ID = "qdii_fund_lookthrough_v1"
ARTIFACT_TYPE = "QDII_FUND_LOOKTHROUGH_RESEARCH"
ROUTES = (
    "equity_qdii",
    "bond_credit_qdii",
    "commodity_resource_qdii",
    "fof_or_feeder",
)
HORIZONS = (20, 60, 120)
HOLDING_DATE_COLUMNS = ("report_date", "publication_date", "available_date")
MIN_COVERAGE = 0.80

DEFAULT_NAV_DIR = ROOT / "data" / "historical" / "nav"
DEFAULT_NAMES = ROOT / "data" / "fund_names.json"
DEFAULT_UNIVERSE = ROOT / "data" / "historical" / "funds_universe.csv"
DEFAULT_POOL = ROOT / "config" / "us_qdii_candidate_pool.csv"
DEFAULT_PROFILES = ROOT / "config" / "fund_profiles.csv"
DEFAULT_HOLDINGS = ROOT / "data" / "reports" / "fund_holdings.csv"
DEFAULT_KLINES_DIR = ROOT / "data" / "historical" / "underlying"
DEFAULT_OUTPUT_DIR = ROOT / "data" / "research" / MODEL_ID

QDII_TERMS = (
    "QDII",
    "全球",
    "海外",
    "恒生",
    "港股",
    "纳斯达克",
    "标普",
    "MSCI",
    "美元债",
    "亚太",
    "欧洲",
    "日本",
    "美国",
    "原油",
    "黄金",
    "REIT",
)
FOF_TERMS = ("FOF", "联接", "联接基金", "FEEDER", "基金中基金")
BOND_TERMS = ("债", "信用", "收益债", "短债", "固收", "FIXED INCOME")
COMMODITY_TERMS = ("商品", "原油", "黄金", "资源", "能源", "贵金属", "COMMODITY", "OIL", "GOLD")


@dataclass(frozen=True)
class FactorSpec:
    name: str
    source: str
    direction: int
    economic_logic: str
    group: str


FACTOR_SPECS: tuple[FactorSpec, ...] = (
    FactorSpec("holding_momentum_20", "holdings_kline", 1, "短期趋势延续", "20d"),
    FactorSpec("holding_momentum_60", "holdings_kline", 1, "中期趋势延续", "60d"),
    FactorSpec("holding_momentum_120", "holdings_kline", 1, "长期趋势延续", "120d"),
    FactorSpec("holding_ma_trend_20", "holdings_kline", 1, "价格位于短期均线之上", "20d"),
    FactorSpec("holding_slope_20", "holdings_kline", 1, "持仓价格趋势斜率", "20d"),
    FactorSpec("holding_up_ratio_20", "holdings_kline", 1, "持仓上涨广度", "20d"),
    FactorSpec("holding_trend_consistency_20", "holdings_kline", 1, "持仓趋势一致性", "20d"),
    FactorSpec("relative_region_strength_20", "holdings_kline", 1, "相对地区基准强弱", "20d"),
    FactorSpec("weighted_volatility_60", "holdings_kline", -1, "波动率惩罚", "60d"),
    FactorSpec("weighted_downside_volatility_60", "holdings_kline", -1, "下行波动惩罚", "60d"),
    FactorSpec("weighted_drawdown_120", "holdings_kline", 1, "回撤越小越好", "120d"),
    FactorSpec("holding_concentration_hhi", "holdings", -1, "集中度惩罚", "risk"),
    FactorSpec("correlation_concentration", "holdings_kline", -1, "相关性集中度惩罚", "risk"),
    FactorSpec("nav_momentum_20", "fund_nav", 1, "基金净值短期动量", "20d"),
    FactorSpec("nav_momentum_60", "fund_nav", 1, "基金净值中期动量", "60d"),
    FactorSpec("nav_momentum_120", "fund_nav", 1, "基金净值长期动量", "120d"),
    FactorSpec("nav_trend_quality", "fund_nav", 1, "净值趋势的稳定性", "risk"),
    FactorSpec("nav_tracking_deviation", "fund_nav_holdings", -1, "基金净值与穿透组合偏离惩罚", "risk"),
    FactorSpec("disclosure_freshness", "holdings_metadata", -1, "披露越旧越差", "data_quality"),
    FactorSpec("underlying_kline_coverage", "holdings_kline", 1, "底层行情覆盖率", "data_quality"),
)
FACTOR_BY_NAME = {spec.name: spec for spec in FACTOR_SPECS}
FACTOR_NAMES = tuple(spec.name for spec in FACTOR_SPECS)
HOLDING_FACTOR_NAMES = tuple(spec.name for spec in FACTOR_SPECS if spec.source in {"holdings_kline", "holdings", "fund_nav_holdings", "holdings_metadata"})
FOF_NOT_APPLICABLE = frozenset(HOLDING_FACTOR_NAMES)


def _finite(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _as_code(value: object) -> str | None:
    try:
        return normalize_code(value)
    except ValueError:
        text = str(value).strip()
        if text.isdigit() and len(text) <= 6:
            return text.zfill(6)
        return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _relative(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT.resolve())).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def _read_json_mapping(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return {}
    if not isinstance(raw, Mapping):
        return {}
    result: dict[str, str] = {}
    for code, name in raw.items():
        normalized = _as_code(code)
        if normalized and str(name).strip():
            result[normalized] = str(name).strip()
    return result


def _read_table(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    try:
        return pd.read_csv(path, dtype=str)
    except (OSError, UnicodeError, pd.errors.ParserError, ValueError):
        return pd.DataFrame()


def _name_is_qdii(name: str) -> bool:
    # Identity discovery is deliberately stricter than asset-route inference.
    # The existing repair workflow admits names with an explicit QDII marker;
    # geographic words such as "美国" or "全球" alone are not proof of QDII.
    return "QDII" in name.upper()


def classify_route(name: str, *, universe_type: str = "") -> str:
    """Classify the asset sub-route without using it as approval evidence."""
    text = f"{name} {universe_type}".upper()
    if any(term.upper() in text for term in FOF_TERMS):
        return "fof_or_feeder"
    if any(term.upper() in text for term in COMMODITY_TERMS):
        return "commodity_resource_qdii"
    if universe_type.lower() == "bond" or any(term.upper() in text for term in BOND_TERMS):
        return "bond_credit_qdii"
    return "equity_qdii"


def discover_qdii_candidates(
    nav_dir: Path = DEFAULT_NAV_DIR,
    *,
    names_path: Path = DEFAULT_NAMES,
    universe_path: Path = DEFAULT_UNIVERSE,
    pool_path: Path = DEFAULT_POOL,
    profile_path: Path = DEFAULT_PROFILES,
) -> tuple[list[dict[str, object]], dict[str, object]]:
    """Build a union inventory; no current 135-fund universe cap is used."""
    names = _read_json_mapping(names_path)
    universe = _read_table(universe_path)
    pool = _read_table(pool_path)
    profile_registry = FundProfileRegistry.from_csv(profile_path)

    name_by_code = dict(names)
    type_by_code: dict[str, str] = {}
    source_flags: dict[str, set[str]] = {}
    for row in universe.to_dict("records"):
        code = _as_code(row.get("code", row.get("fund_code", "")))
        if not code:
            continue
        value = str(row.get("name", row.get("fund_name", "")) or "").strip()
        if value and code not in name_by_code:
            name_by_code[code] = value
        type_by_code[code] = str(row.get("type", "") or "")
        source_flags.setdefault(code, set()).add(_relative(universe_path))
    for row in pool.to_dict("records"):
        code = _as_code(row.get("fund_code", row.get("code", "")))
        if not code:
            continue
        value = str(row.get("fund_name", row.get("name", "")) or "").strip()
        if value and code not in name_by_code:
            name_by_code[code] = value
        source_flags.setdefault(code, set()).add(_relative(pool_path))
    for code in names:
        source_flags.setdefault(code, set()).add(_relative(names_path))

    nav_codes: set[str] = set()
    nav_files: dict[str, Path] = {}
    if nav_dir.exists():
        for path in sorted(nav_dir.glob("*.csv")):
            code = _as_code(path.stem)
            if code:
                nav_codes.add(code)
                nav_files[code] = path

    candidate_codes: set[str] = set()
    for code, name in name_by_code.items():
        resolution = profile_registry.resolve(code, "2099-12-31")
        is_profile_qdii = bool(resolution.profile and resolution.profile.route == "qdii_fund")
        is_pool = code in set(pool.get("fund_code", pd.Series(dtype=str)).map(_as_code).dropna()) if not pool.empty and "fund_code" in pool else False
        if _name_is_qdii(name) or is_profile_qdii or is_pool:
            candidate_codes.add(code)
    for code in nav_codes:
        if _name_is_qdii(name_by_code.get(code, "")):
            candidate_codes.add(code)

    records: list[dict[str, object]] = []
    for code in sorted(candidate_codes):
        name = name_by_code.get(code, "UNKNOWN")
        profile = profile_registry.resolve(code, "2099-12-31")
        records.append({
            "fund_code": code,
            "name": name,
            "universe_type": type_by_code.get(code, ""),
            "asset_route": classify_route(name, universe_type=type_by_code.get(code, "")),
            "nav_path": str(nav_files[code]) if code in nav_files else None,
            "nav_present": code in nav_files,
            "identity_sources": sorted(source_flags.get(code, set())),
            "profile_status": profile.status,
            "profile_route": profile.profile.route if profile.profile else None,
            "profile_reason_codes": list(profile.reason_codes),
            "formal_scoring_eligible": profile.status == "approved" and profile.profile is not None and profile.profile.route == "qdii_fund",
        })
    inventory = {
        "nav_file_count": len(nav_files),
        "nav_codes_scanned": len(nav_codes),
        "candidate_count": len(records),
        "candidate_with_nav_count": sum(bool(row["nav_present"]) for row in records),
        "candidate_without_nav_count": sum(not bool(row["nav_present"]) for row in records),
        "name_source_count": len(names),
        "universe_row_count": len(universe),
        "candidate_pool_row_count": len(pool),
    }
    return records, inventory


def load_nav_series(path: Path) -> pd.Series | None:
    try:
        frame = pd.read_csv(path)
    except (OSError, UnicodeError, pd.errors.ParserError, ValueError):
        return None
    if "date" not in frame.columns:
        return None
    value_column = next((column for column in ("nav", "unit_nav", "close") if column in frame.columns), None)
    if value_column is None:
        return None
    dates = pd.to_datetime(frame["date"], errors="coerce")
    values = pd.to_numeric(frame[value_column], errors="coerce")
    valid = pd.DataFrame({"date": dates, "value": values}).dropna()
    if valid.empty:
        return None
    valid = valid.sort_values("date").drop_duplicates("date", keep="last")
    return pd.Series(valid["value"].to_numpy(dtype=float), index=pd.DatetimeIndex(valid["date"]), name=value_column)


def load_nav_panel(records: Sequence[Mapping[str, object]]) -> dict[str, pd.Series]:
    panel: dict[str, pd.Series] = {}
    for row in records:
        path = row.get("nav_path")
        if path:
            series = load_nav_series(Path(str(path)))
            if series is not None:
                panel[str(row["fund_code"])] = series
    return panel


def _normalise_holdings(frame: pd.DataFrame) -> pd.DataFrame:
    aliases = {
        "fund_code": ("fund_code", "基金代码", "code"),
        "security_code": ("security_code", "stock_code", "underlying_code", "证券代码", "股票代码"),
        "security_name": ("security_name", "stock_name", "underlying_name", "证券名称", "股票名称"),
        "weight_pct": ("weight_pct", "weight", "weight_percent", "占净值比例", "持仓占比"),
    }
    result = pd.DataFrame(index=frame.index)
    for target, choices in aliases.items():
        source = next((column for column in choices if column in frame.columns), None)
        result[target] = frame[source] if source else pd.NA
    for column in HOLDING_DATE_COLUMNS:
        result[column] = frame[column] if column in frame.columns else pd.NaT
    for column in ("exchange", "currency", "timezone", "security_type", "region", "source"):
        result[column] = frame[column] if column in frame.columns else pd.NA
    result["fund_code"] = result["fund_code"].map(_as_code)
    result["security_code"] = result["security_code"].map(lambda value: str(value).strip() if pd.notna(value) else None)
    result["weight_pct"] = pd.to_numeric(result["weight_pct"], errors="coerce")
    for column in HOLDING_DATE_COLUMNS:
        result[column] = pd.to_datetime(result[column], errors="coerce")
    result = result.dropna(subset=["fund_code", "security_code", "weight_pct"])
    result = result[result["weight_pct"] > 0]
    return result.reset_index(drop=True)


def holding_paths(path: Path | None) -> list[Path]:
    if path is None:
        path = DEFAULT_HOLDINGS
    if path.is_file():
        return [path]
    if not path.exists():
        return []
    files = [item for item in sorted(path.glob("*.csv")) if item.name == "fund_holdings.csv" or re.fullmatch(r"holdings_\d{4}Q\d\.csv", item.name)]
    return files


def load_holdings(path: Path | None = None) -> tuple[pd.DataFrame, list[Path]]:
    paths = holding_paths(path)
    frames: list[pd.DataFrame] = []
    for source in paths:
        frame = _normalise_holdings(_read_table(source))
        if not frame.empty:
            frame["source_path"] = str(source)
            frames.append(frame)
    return (pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()), paths


def visible_holdings(holdings: pd.DataFrame, fund_code: str, as_of: pd.Timestamp) -> tuple[pd.DataFrame, str, str, pd.Timestamp | None]:
    subset = holdings[holdings["fund_code"] == fund_code].copy() if not holdings.empty else pd.DataFrame()
    if subset.empty:
        return subset, "missing", "holdings_not_found", None
    has_dates = subset[list(HOLDING_DATE_COLUMNS)].notna().all(axis=1)
    chronology = (
        (subset["report_date"] <= subset["publication_date"])
        & (subset["publication_date"] <= subset["available_date"])
        & (subset["available_date"] <= as_of)
    )
    dated = subset[has_dates & chronology]
    if not dated.empty:
        latest = dated["report_date"].max()
        selected = dated[dated["report_date"] == latest].copy()
        return selected, "historical_visible", "", selected["available_date"].max()
    static = subset[~has_dates]
    if not static.empty:
        return static, "static_current_only", "disclosure_dates_missing", None
    return subset.iloc[0:0], "missing", "no_fully_visible_dated_snapshot", None


def _infer_mapping(code: str, row: Mapping[str, object]) -> dict[str, object]:
    text = f"{code} {row.get('security_name', '')}".upper()
    exchange = str(row.get("exchange") or "").strip() or None
    if exchange is None:
        domestic_suffix = re.fullmatch(r"\d+(?:\.|)(SH|SZ)", code.upper())
        if domestic_suffix:
            exchange = "SSE" if domestic_suffix.group(1) == "SH" else "SZSE"
        elif code.endswith(".HK") or "港" in text:
            exchange = "HKEX"
        elif code.endswith(".US") or re.fullmatch(r"[A-Z]{1,5}", code):
            exchange = "US"
        elif code.startswith(("6", "68")):
            exchange = "SSE"
        elif code.startswith(("0", "3")):
            exchange = "SZSE"
        elif code.startswith(("4", "8")):
            exchange = "BSE"
    security_type = str(row.get("security_type") or "").strip() or ("ETF" if "ETF" in text else "STOCK")
    currency = str(row.get("currency") or "").strip() or ({"HKEX": "HKD", "US": "USD"}.get(exchange, "CNY" if exchange else None))
    timezone_name = str(row.get("timezone") or "").strip() or ({"HKEX": "Asia/Hong_Kong", "US": "America/New_York"}.get(exchange, "Asia/Shanghai" if exchange else None))
    return {
        "security_code": code,
        "exchange": exchange,
        "security_type": security_type,
        "currency": currency,
        "timezone": timezone_name,
    }


def _kline_path(kline_dir: Path | None, code: str) -> Path | None:
    if kline_dir is None or not kline_dir.exists():
        return None
    candidates = [kline_dir / f"{code}.csv"]
    if "." in code:
        candidates.append(kline_dir / f"{code.split('.')[0]}.csv")
    suffix = re.fullmatch(r"(\d+)(?:\.|)(?:SH|SZ)", code.upper())
    if suffix:
        candidates.append(kline_dir / f"{suffix.group(1)}.csv")
    return next((path for path in candidates if path.exists()), None)


def load_kline_series(path: Path | None) -> pd.Series | None:
    if path is None:
        return None
    try:
        frame = pd.read_csv(path)
    except (OSError, UnicodeError, pd.errors.ParserError, ValueError):
        return None
    if "date" not in frame.columns:
        return None
    value_column = next((column for column in ("adj_close", "close", "nav", "unit_nav", "收盘") if column in frame.columns), None)
    if value_column is None:
        return None
    dates = pd.to_datetime(frame["date"], errors="coerce")
    values = pd.to_numeric(frame[value_column], errors="coerce")
    valid = pd.DataFrame({"date": dates, "value": values}).dropna()
    if valid.empty:
        return None
    valid = valid.sort_values("date").drop_duplicates("date", keep="last")
    return pd.Series(valid["value"].to_numpy(dtype=float), index=pd.DatetimeIndex(valid["date"]), name=value_column)


def build_underlying_mapping(holdings: pd.DataFrame, kline_dir: Path | None) -> tuple[list[dict[str, object]], dict[str, pd.Series], dict[str, str]]:
    if holdings.empty:
        return [], {}, {}
    rows: list[dict[str, object]] = []
    series_by_code: dict[str, pd.Series] = {}
    hashes: dict[str, str] = {}
    for code, group in holdings.groupby("security_code", sort=True):
        first = group.iloc[0].to_dict()
        mapping = _infer_mapping(str(code), first)
        path = _kline_path(kline_dir, str(code))
        series = load_kline_series(path)
        mapping.update({
            "source_path": str(path) if path else None,
            "source_sha256": _sha256(path) if path else None,
            "match_status": "matched" if series is not None else "missing_data",
            "match_failure_reason": None if series is not None else ("kline_source_not_found" if path is None else "kline_parse_failed"),
        })
        rows.append(mapping)
        if series is not None:
            series_by_code[str(code)] = series
        if path is not None and path.exists():
            hashes[_relative(path)] = _sha256(path)
    return rows, series_by_code, hashes


def _series_at(series: pd.Series, as_of: pd.Timestamp, horizon: int) -> tuple[float, np.ndarray] | None:
    index = pd.DatetimeIndex(series.index)
    position = int(index.searchsorted(as_of, side="right")) - 1
    if position < horizon or position < 0:
        return None
    window = series.iloc[position - horizon : position + 1].to_numpy(dtype=float)
    if len(window) != horizon + 1 or not np.isfinite(window).all() or window[0] <= 0:
        return None
    return float(window[-1]), window


def _weighted(values: Mapping[str, float], weights: Mapping[str, float], denominator: float) -> float | None:
    if denominator <= 0:
        return None
    return float(sum(values[code] * weights[code] for code in values) / denominator)


def _weighted_returns(
    holding_rows: pd.DataFrame,
    bars: Mapping[str, pd.Series],
    as_of: pd.Timestamp,
    horizon: int,
) -> tuple[float | None, float, dict[str, tuple[float, np.ndarray]]]:
    weights = {str(row.security_code): float(row.weight_pct) for row in holding_rows.itertuples()}
    total_weight = sum(weights.values())
    observations: dict[str, tuple[float, np.ndarray]] = {}
    for code in weights:
        series = bars.get(code)
        if series is not None:
            observed = _series_at(series, as_of, horizon)
            if observed is not None:
                observations[code] = observed
    valid_weight = sum(weights[code] for code in observations)
    values = {code: observed[0] / observed[1][0] - 1.0 for code, observed in observations.items()}
    return _weighted(values, weights, valid_weight), (valid_weight / total_weight if total_weight else 0.0), observations


def _nav_return(series: pd.Series | None, as_of: pd.Timestamp, horizon: int) -> float | None:
    if series is None:
        return None
    observed = _series_at(series, as_of, horizon)
    return None if observed is None else observed[0] / observed[1][0] - 1.0


def _factor_values(
    *,
    fund_code: str,
    route: str,
    as_of: pd.Timestamp,
    nav: pd.Series | None,
    holding_rows: pd.DataFrame,
    bars: Mapping[str, pd.Series],
    benchmark: pd.Series | None = None,
    latest_available: pd.Timestamp | None = None,
) -> tuple[dict[str, float], dict[str, str], dict[str, object]]:
    values: dict[str, float] = {}
    statuses = {name: "missing_data" for name in FACTOR_NAMES}
    meta: dict[str, object] = {"underlying_coverage": 0.0, "holding_count": int(len(holding_rows)), "reasons": []}
    if route == "fof_or_feeder":
        for name in FOF_NOT_APPLICABLE:
            statuses[name] = "not_applicable"
        meta["reasons"] = ["fof_or_feeder_not_lookthrough_scored"]
    if holding_rows.empty:
        meta["reasons"] = ["holdings_snapshot_missing"]
    else:
        h20, coverage20, observations20 = _weighted_returns(holding_rows, bars, as_of, 20)
        h60, coverage60, observations60 = _weighted_returns(holding_rows, bars, as_of, 60)
        h120, coverage120, observations120 = _weighted_returns(holding_rows, bars, as_of, 120)
        meta["underlying_coverage"] = float(min(coverage20, coverage60, coverage120))
        if meta["underlying_coverage"] < MIN_COVERAGE:
            meta["reasons"] = ["underlying_kline_coverage_below_threshold"]
        for name, value, coverage in (("holding_momentum_20", h20, coverage20), ("holding_momentum_60", h60, coverage60), ("holding_momentum_120", h120, coverage120)):
            if value is not None and coverage >= MIN_COVERAGE:
                values[name] = value
                statuses[name] = "valid"
        weights = {str(row.security_code): float(row.weight_pct) for row in holding_rows.itertuples()}
        total_weight = sum(weights.values())
        if total_weight > 0:
            normalized = {code: weight / total_weight for code, weight in weights.items()}
            values["holding_concentration_hhi"] = float(sum(weight * weight for weight in normalized.values()))
            statuses["holding_concentration_hhi"] = "valid"
        if observations20:
            trend_values: dict[str, float] = {}
            slope_values: dict[str, float] = {}
            up_values: dict[str, float] = {}
            consistency_values: dict[str, float] = {}
            vol_values: dict[str, float] = {}
            downside_values: dict[str, float] = {}
            dd_values: dict[str, float] = {}
            valid_weights = {code: weights[code] for code in observations20}
            valid_total = sum(valid_weights.values())
            for code, (_last, window) in observations20.items():
                trend_values[code] = float(window[-1] / np.mean(window) - 1.0)
                log_values = np.log(window[-min(len(window), 20):])
                slope_values[code] = float(np.polyfit(np.arange(len(log_values)), log_values, 1)[0])
                returns = window[1:] / window[:-1] - 1.0
                up_values[code] = float(np.mean(returns > 0))
                consistency_values[code] = float(window[-1] > np.mean(window[-min(len(window), 20):]))
                vol_values[code] = float(np.std(returns, ddof=1) * math.sqrt(252)) if len(returns) > 1 else 0.0
                negative = returns[returns < 0]
                downside_values[code] = float(np.std(negative, ddof=1) * math.sqrt(252)) if len(negative) > 1 else 0.0
                dd_values[code] = float(window[-1] / np.max(window) - 1.0)
            if valid_total and len(observations20) / max(len(weights), 1) >= MIN_COVERAGE:
                for name, source in (("holding_ma_trend_20", trend_values), ("holding_slope_20", slope_values), ("holding_up_ratio_20", up_values), ("holding_trend_consistency_20", consistency_values), ("weighted_volatility_60", vol_values), ("weighted_downside_volatility_60", downside_values), ("weighted_drawdown_120", dd_values)):
                    if name in {"weighted_volatility_60", "weighted_downside_volatility_60", "weighted_drawdown_120"}:
                        source = {}
                        source_bars = observations60 if name != "weighted_drawdown_120" else observations120
                        for code, (_last, window) in source_bars.items():
                            returns = window[1:] / window[:-1] - 1.0
                            if name == "weighted_volatility_60":
                                source[code] = float(np.std(returns, ddof=1) * math.sqrt(252)) if len(returns) > 1 else 0.0
                            elif name == "weighted_downside_volatility_60":
                                negative = returns[returns < 0]
                                source[code] = float(np.std(negative, ddof=1) * math.sqrt(252)) if len(negative) > 1 else 0.0
                            else:
                                source[code] = float(window[-1] / np.max(window) - 1.0)
                        coverage = coverage60 if name != "weighted_drawdown_120" else coverage120
                        if coverage < MIN_COVERAGE:
                            continue
                    value = _weighted(source, weights, sum(weights[code] for code in source))
                    if value is not None:
                        values[name] = value
                        statuses[name] = "valid"
        if len(observations60) >= 2 and len(observations60) / max(len(weights), 1) >= MIN_COVERAGE:
            pair_values: list[tuple[float, float, float]] = []
            for left, left_obs in observations60.items():
                for right, right_obs in observations60.items():
                    if left >= right:
                        continue
                    left_returns = left_obs[1][1:] / left_obs[1][:-1] - 1.0
                    right_returns = right_obs[1][1:] / right_obs[1][:-1] - 1.0
                    if len(left_returns) > 2 and np.std(left_returns) > 0 and np.std(right_returns) > 0:
                        correlation = abs(float(np.corrcoef(left_returns, right_returns)[0, 1]))
                        pair_values.append((weights[left], weights[right], correlation))
            denominator = sum(left * right for left, right, _ in pair_values)
            if pair_values and denominator > 0:
                values["correlation_concentration"] = float(sum(left * right * corr for left, right, corr in pair_values) / denominator)
                statuses["correlation_concentration"] = "valid"
        if benchmark is not None and h20 is not None and _nav_return(benchmark, as_of, 20) is not None and coverage20 >= MIN_COVERAGE:
            values["relative_region_strength_20"] = float(h20 - _nav_return(benchmark, as_of, 20))
            statuses["relative_region_strength_20"] = "valid"
    for horizon, name in ((20, "nav_momentum_20"), (60, "nav_momentum_60"), (120, "nav_momentum_120")):
        value = _nav_return(nav, as_of, horizon)
        if value is not None:
            values[name] = value
            statuses[name] = "valid"
    if nav is not None:
        observed = _series_at(nav, as_of, min(120, max(1, len(nav) - 1)))
        if observed is not None:
            returns = observed[1][1:] / observed[1][:-1] - 1.0
            if len(returns) > 1:
                volatility = float(np.std(returns, ddof=1))
                values["nav_trend_quality"] = float(np.mean(returns) / volatility) if volatility > 0 else 0.0
                statuses["nav_trend_quality"] = "valid"
    if latest_available is not None:
        values["disclosure_freshness"] = float(max((as_of - latest_available).days, 0))
        statuses["disclosure_freshness"] = "valid"
    coverage = float(meta["underlying_coverage"])
    if holding_rows.empty is False:
        values["underlying_kline_coverage"] = coverage
        statuses["underlying_kline_coverage"] = "valid" if coverage >= MIN_COVERAGE else "missing_data"
    if values.get("holding_momentum_20") is not None and nav is not None:
        holding_return = values["holding_momentum_20"]
        nav_return = _nav_return(nav, as_of, 20)
        if nav_return is not None:
            values["nav_tracking_deviation"] = float(nav_return - holding_return)
            statuses["nav_tracking_deviation"] = "valid"
    return values, statuses, meta


def strict_forward_return(series: pd.Series, decision_date: object, horizon: int) -> float | None:
    """Return the NAV return strictly after the decision date."""
    if horizon <= 0:
        raise ValueError("horizon must be positive")
    as_of = pd.Timestamp(decision_date)
    index = pd.DatetimeIndex(series.index)
    start = int(index.searchsorted(as_of, side="right"))
    end = start + horizon - 1
    if start >= len(series) or end >= len(series):
        return None
    first = _finite(series.iloc[start])
    last = _finite(series.iloc[end])
    if first is None or last is None or first <= 0:
        return None
    return float(last / first - 1.0)


def _spearman(x: Sequence[float], y: Sequence[float]) -> float | None:
    if len(x) < 3 or len(y) != len(x):
        return None
    xr = pd.Series(x).rank(method="average").to_numpy()
    yr = pd.Series(y).rank(method="average").to_numpy()
    if np.std(xr) == 0 or np.std(yr) == 0:
        return None
    return float(np.corrcoef(xr, yr)[0, 1])


def rolling_oos_validation(
    records: Sequence[Mapping[str, object]],
    nav_panel: Mapping[str, pd.Series],
    holdings: pd.DataFrame,
    bars: Mapping[str, pd.Series],
    *,
    as_of: pd.Timestamp,
    min_cross_section: int = 3,
) -> dict[str, object]:
    """Compute factor IC on visible dated snapshots and strict forward NAV."""
    dated_dates: set[pd.Timestamp] = set()
    if not holdings.empty:
        for value in holdings["available_date"].dropna().unique():
            timestamp = pd.Timestamp(value)
            if timestamp <= as_of:
                dated_dates.add(timestamp.normalize())
    decision_dates = sorted(dated_dates)
    fold_records: list[dict[str, object]] = []
    factor_observations: dict[str, list[float]] = {name: [] for name in FACTOR_NAMES}
    factor_returns: dict[str, list[float]] = {name: [] for name in FACTOR_NAMES}
    for decision in decision_dates:
        for horizon in HORIZONS:
            rows_by_factor: dict[str, list[float]] = {name: [] for name in FACTOR_NAMES}
            returns_by_factor: dict[str, list[float]] = {name: [] for name in FACTOR_NAMES}
            for record in records:
                code = str(record["fund_code"])
                route = str(record["asset_route"])
                visible, status, _reason, latest = visible_holdings(holdings, code, decision)
                if status != "historical_visible":
                    continue
                values, statuses, _meta = _factor_values(
                    fund_code=code,
                    route=route,
                    as_of=decision,
                    nav=nav_panel.get(code),
                    holding_rows=visible,
                    bars=bars,
                    latest_available=latest,
                )
                forward = strict_forward_return(nav_panel.get(code, pd.Series(dtype=float)), decision, horizon)
                if forward is None:
                    continue
                for name, value in values.items():
                    if statuses.get(name) == "valid" and math.isfinite(value):
                        rows_by_factor[name].append(value)
                        returns_by_factor[name].append(forward)
            ic_by_factor: dict[str, float | None] = {}
            n_by_factor: dict[str, int] = {}
            for name in FACTOR_NAMES:
                n = len(rows_by_factor[name])
                n_by_factor[name] = n
                ic = _spearman(rows_by_factor[name], returns_by_factor[name]) if n >= min_cross_section else None
                ic_by_factor[name] = ic
                if ic is not None:
                    factor_observations[name].append(ic)
                    factor_returns[name].extend(returns_by_factor[name])
            fold_records.append({
                "decision_date": decision.strftime("%Y-%m-%d"),
                "horizon": horizon,
                "factor_ic": ic_by_factor,
                "cross_section_count": n_by_factor,
            })
    summary: dict[str, object] = {}
    for name in FACTOR_NAMES:
        ics = factor_observations[name]
        summary[name] = {
            "status": "valid" if ics else "insufficient_data",
            "ic_mean": float(np.mean(ics)) if ics else None,
            "ic_std": float(np.std(ics, ddof=1)) if len(ics) > 1 else None,
            "ic_observation_count": len(ics),
            "forward_return_observation_count": len(factor_returns[name]),
        }
    return {
        "decision_dates": [date.strftime("%Y-%m-%d") for date in decision_dates],
        "fold_count": len(fold_records),
        "folds": fold_records,
        "factor_summary": summary,
        "strict_forward_rule": "target observations start at the first NAV date strictly after decision_date",
        "min_cross_section": min_cross_section,
    }


def _percentile(values: Mapping[str, float]) -> dict[str, float]:
    finite = {code: value for code, value in values.items() if math.isfinite(value)}
    if not finite:
        return {}
    ordered = sorted(finite, key=lambda item: (finite[item], item))
    denominator = max(len(ordered) - 1, 1)
    return {code: index / denominator for index, code in enumerate(ordered)}


def select_factors(oos: Mapping[str, object], *, min_oos_observations: int = 3, max_factors: int = 20) -> dict[str, object]:
    summaries = oos.get("factor_summary", {})
    usable = [
        name for name in FACTOR_NAMES
        if isinstance(summaries.get(name), Mapping) and int(summaries[name].get("ic_observation_count", 0)) >= min_oos_observations
    ]
    # Cluster factors by their rolling OOS IC paths before admitting them.
    # This makes duplicate admission deterministic even when raw factor
    # values are unavailable in a sparse round.
    vectors: dict[str, dict[str, float]] = {name: {} for name in usable}
    for fold_index, fold in enumerate(oos.get("folds", [])):
        if not isinstance(fold, Mapping):
            continue
        factor_ic = fold.get("factor_ic", {})
        if not isinstance(factor_ic, Mapping):
            continue
        fold_key = f"{fold.get('decision_date', fold_index)}|{fold.get('horizon', '')}"
        for name in usable:
            value = _finite(factor_ic.get(name))
            if value is not None:
                vectors[name][fold_key] = value
    clusters: list[dict[str, object]] = []
    cluster_by_name: dict[str, int] = {}
    for name in sorted(usable, key=lambda item: (-abs(float(summaries[item].get("ic_mean") or 0.0)), item)):
        assigned: int | None = None
        for index, cluster in enumerate(clusters):
            representative = str(cluster["representative"])
            common_keys = sorted(set(vectors.get(name, {})) & set(vectors.get(representative, {})))
            left = [vectors[name][key] for key in common_keys]
            right = [vectors[representative][key] for key in common_keys]
            correlation = float(np.corrcoef(left, right)[0, 1]) if len(common_keys) >= 3 and np.std(left) > 0 and np.std(right) > 0 else 0.0
            if abs(correlation) >= 0.80:
                assigned = index
                break
        if assigned is None:
            assigned = len(clusters)
            clusters.append({"representative": name, "members": []})
        clusters[assigned]["members"].append(name)
        cluster_by_name[name] = assigned
    selected = [str(cluster["representative"]) for cluster in clusters[:max_factors]]
    status = "selected" if selected else "insufficient_data"
    weights = {name: 1.0 / len(selected) for name in selected} if selected else {}
    return {
        "status": status,
        "method": "source_audit_then_oos_ic_then_abs_ic_path_correlation_clustering",
        "min_oos_observations": min_oos_observations,
        "selected_factors": selected,
        "weights": weights,
        "directions": {name: FACTOR_BY_NAME[name].direction for name in selected},
        "correlation_threshold": 0.80,
        "correlation_clusters": clusters,
        "cluster_by_factor": cluster_by_name,
    }


def _source_manifest(paths: Iterable[Path]) -> dict[str, str]:
    result: dict[str, str] = {}
    for path in sorted({item.resolve() for item in paths if item.exists() and item.is_file()}):
        result[_relative(path)] = _sha256(path)
    return result


def _factor_audit(
    records: Sequence[Mapping[str, object]],
    factor_values: Mapping[str, Mapping[str, float]],
    factor_statuses: Mapping[str, Mapping[str, str]],
    oos: Mapping[str, object],
) -> list[dict[str, object]]:
    output: list[dict[str, object]] = []
    summaries = oos.get("factor_summary", {})
    for spec in FACTOR_SPECS:
        statuses = [str(row.get(spec.name, "missing_data")) for row in factor_statuses.values()]
        output.append({
            "factor": spec.name,
            "source": spec.source,
            "direction": "higher_is_better" if spec.direction > 0 else "lower_is_better",
            "economic_logic": spec.economic_logic,
            "candidate_count": len(records),
            "valid_count": sum(status == "valid" for status in statuses),
            "missing_count": sum(status == "missing_data" for status in statuses),
            "not_applicable_count": sum(status == "not_applicable" for status in statuses),
            "finite_value_count": sum(spec.name in values and math.isfinite(values[spec.name]) for values in factor_values.values()),
            "oos": summaries.get(spec.name, {"status": "insufficient_data", "ic_observation_count": 0}),
        })
    return output


def _rank_records(
    records: Sequence[Mapping[str, object]],
    factor_values: Mapping[str, Mapping[str, float]],
    factor_statuses: Mapping[str, Mapping[str, str]],
    selected: Sequence[str],
) -> tuple[list[dict[str, object]], dict[str, list[dict[str, object]]]]:
    output = [dict(record) for record in records]
    for record in output:
        code = str(record["fund_code"])
        values = factor_values.get(code, {})
        statuses = factor_statuses.get(code, {})
        route = str(record["asset_route"])
        valid = [name for name in FACTOR_NAMES if statuses.get(name) == "valid" and name in values]
        missing = [name for name in FACTOR_NAMES if statuses.get(name) == "missing_data"]
        not_applicable = [name for name in FACTOR_NAMES if statuses.get(name) == "not_applicable"]
        selected_valid = [name for name in selected if statuses.get(name) == "valid" and name in values]
        record.update({
            "valid_factors": valid,
            "missing_factors": missing,
            "not_applicable_factors": not_applicable,
            "factor_status_by_name": {name: statuses.get(name, "missing_data") for name in FACTOR_NAMES},
            "factor_values": {name: values[name] for name in valid},
            "score_status": "unavailable",
            "ranking_unavailable_reason": "profile_not_approved",
            "total_score": None,
            "subscores": {str(horizon): None for horizon in HORIZONS},
        })
        if not bool(record.get("formal_scoring_eligible")):
            continue
        if route == "fof_or_feeder":
            record["ranking_unavailable_reason"] = "fof_or_feeder_not_lookthrough_scored"
            continue
        if not selected:
            record["ranking_unavailable_reason"] = "factor_selection_insufficient_data"
            continue
        if len(selected_valid) != len(selected):
            record["ranking_unavailable_reason"] = "missing_required_factor"
            continue
        record["score_status"] = "scored"
    rankings: dict[str, list[dict[str, object]]] = {}
    for horizon in HORIZONS:
        horizon_factors = [name for name in selected if FACTOR_BY_NAME[name].group == f"{horizon}d" or (horizon == 20 and FACTOR_BY_NAME[name].group in {"risk", "data_quality"})]
        per_factor: dict[str, dict[str, float]] = {}
        for name in horizon_factors:
            normalized: dict[str, float] = {}
            for route in ROUTES:
                raw = {
                    str(record["fund_code"]): float(factor_values[str(record["fund_code"])] [name]) * FACTOR_BY_NAME[name].direction
                    for record in output
                    if record["score_status"] == "scored"
                    and str(record["asset_route"]) == route
                    and name in factor_values.get(str(record["fund_code"]), {})
                }
                normalized.update(_percentile(raw))
            per_factor[name] = normalized
        route_scores: dict[str, float] = {}
        for record in output:
            if record["score_status"] != "scored":
                continue
            code = str(record["fund_code"])
            route = str(record["asset_route"])
            route_codes = {str(other["fund_code"]) for other in output if other["score_status"] == "scored" and str(other["asset_route"]) == route}
            values = [per_factor[name][code] for name in horizon_factors if code in per_factor.get(name, {}) and code in route_codes]
            if values:
                route_scores[code] = float(np.mean(values))
        for record in output:
            code = str(record["fund_code"])
            if code in route_scores:
                record["subscores"][str(horizon)] = route_scores[code]
        rankings[str(horizon)] = sorted(
            [
                {"fund_code": str(record["fund_code"]), "name": record["name"], "asset_route": record["asset_route"], "score": record["subscores"][str(horizon)]}
                for record in output if record["subscores"][str(horizon)] is not None
            ],
            key=lambda item: (-float(item["score"]), item["fund_code"]),
        )
    for record in output:
        scores = [record["subscores"][str(horizon)] for horizon in HORIZONS if record["subscores"][str(horizon)] is not None]
        if scores and len(scores) == len(HORIZONS):
            record["total_score"] = float(0.25 * scores[0] + 0.50 * scores[1] + 0.25 * scores[2])
            record["score_status"] = "scored"
            record["ranking_unavailable_reason"] = None
    return output, rankings


def build_report(
    *,
    nav_dir: Path = DEFAULT_NAV_DIR,
    names_path: Path = DEFAULT_NAMES,
    universe_path: Path = DEFAULT_UNIVERSE,
    pool_path: Path = DEFAULT_POOL,
    profile_path: Path = DEFAULT_PROFILES,
    holdings_path: Path | None = DEFAULT_HOLDINGS,
    klines_dir: Path | None = DEFAULT_KLINES_DIR,
    as_of: object | None = None,
    min_oos_observations: int = 3,
) -> dict[str, object]:
    records, inventory = discover_qdii_candidates(
        nav_dir,
        names_path=names_path,
        universe_path=universe_path,
        pool_path=pool_path,
        profile_path=profile_path,
    )
    nav_panel = load_nav_panel(records)
    all_nav_dates = [date for series in nav_panel.values() for date in series.index]
    decision = pd.Timestamp(as_of) if as_of is not None else (max(all_nav_dates).normalize() if all_nav_dates else pd.Timestamp.utcnow().normalize())
    holdings, holdings_files = load_holdings(holdings_path)
    mapping, bars, kline_hashes = build_underlying_mapping(holdings, klines_dir)
    factor_values: dict[str, dict[str, float]] = {}
    factor_statuses: dict[str, dict[str, str]] = {}
    factor_meta: dict[str, dict[str, object]] = {}
    for record in records:
        code = str(record["fund_code"])
        visible, holding_status, holding_reason, latest_available = visible_holdings(holdings, code, decision)
        values, statuses, meta = _factor_values(
            fund_code=code,
            route=str(record["asset_route"]),
            as_of=decision,
            nav=nav_panel.get(code),
            holding_rows=visible if holding_status == "historical_visible" else (visible if holding_status == "static_current_only" else pd.DataFrame()),
            bars=bars,
            latest_available=latest_available,
        )
        factor_values[code] = values
        factor_statuses[code] = statuses
        factor_meta[code] = {
            **meta,
            "holding_disclosure_status": holding_status,
            "holding_reason": holding_reason,
            "latest_available_date": latest_available.strftime("%Y-%m-%d") if latest_available is not None else None,
            "nav_coverage_start": nav_panel[code].index.min().strftime("%Y-%m-%d") if code in nav_panel else None,
            "nav_coverage_end": nav_panel[code].index.max().strftime("%Y-%m-%d") if code in nav_panel else None,
            "nav_observation_count": len(nav_panel[code]) if code in nav_panel else 0,
        }
        record_sources: list[dict[str, str]] = []
        nav_path = Path(str(record["nav_path"])) if record.get("nav_path") else None
        if nav_path is not None and nav_path.exists():
            record_sources.append({"path": _relative(nav_path), "sha256": _sha256(nav_path)})
        if not visible.empty and "source_path" in visible.columns:
            for raw_path in sorted({str(value) for value in visible["source_path"].dropna()}):
                source_path = Path(raw_path)
                if source_path.exists():
                    record_sources.append({"path": _relative(source_path), "sha256": _sha256(source_path)})
        record.update({
            "nav_coverage": {"start": factor_meta[code]["nav_coverage_start"], "end": factor_meta[code]["nav_coverage_end"], "observation_count": factor_meta[code]["nav_observation_count"]},
            "holdings": {"disclosure_status": holding_status, "disclosure_reason": holding_reason, "latest_available_date": factor_meta[code]["latest_available_date"], "row_count": int(len(visible))},
            "underlying": {"holding_count": int(len(visible)), "mapping_count": len(mapping), "kline_coverage": meta.get("underlying_coverage", 0.0)},
            "data_sources": record_sources,
        })
    oos = rolling_oos_validation(records, nav_panel, holdings, bars, as_of=decision)
    factor_audit = _factor_audit(records, factor_values, factor_statuses, oos)
    selection = select_factors(oos, min_oos_observations=min_oos_observations)
    ranked_records, rankings = _rank_records(records, factor_values, factor_statuses, selection["selected_factors"])
    source_paths = [nav_dir / path.name for path in nav_dir.glob("*.csv")] if nav_dir.exists() else []
    source_paths.extend([names_path, universe_path, pool_path, profile_path, *holdings_files])
    source_manifest = _source_manifest(source_paths)
    source_manifest.update(kline_hashes)
    route_summary: dict[str, dict[str, int]] = {}
    for route in ROUTES:
        subset = [record for record in ranked_records if record["asset_route"] == route]
        route_summary[route] = {
            "candidate_count": len(subset),
            "with_nav_count": sum(bool(record["nav_coverage"]["observation_count"]) for record in subset),
            "historical_holdings_count": sum(record["holdings"]["disclosure_status"] == "historical_visible" for record in subset),
            "static_current_only_count": sum(record["holdings"]["disclosure_status"] == "static_current_only" for record in subset),
            "missing_holdings_count": sum(record["holdings"]["disclosure_status"] == "missing" for record in subset),
            "scored_count": sum(record["score_status"] == "scored" for record in subset),
        }
    report = {
        "artifact_type": ARTIFACT_TYPE,
        "model_id": MODEL_ID,
        "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "decision_date": decision.strftime("%Y-%m-%d"),
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
        "shadow_allowed": False,
        "optimization_allowed": False,
        "policy": {
            "candidate_discovery": "union of all historical NAV filenames, fund names, fund universe, candidate pool, and profile rows",
            "history_rule": "report_date <= publication_date <= available_date <= decision_date",
            "static_holdings_rule": "static holdings without all three disclosure dates are current-observation only and excluded from OOS",
            "missing_data_rule": "missing holdings, disclosure dates, or underlying bars remain missing_data and are never replaced by zero",
            "normalization_rule": "scores are normalized independently within each asset sub-route",
            "forward_return_rule": "strict_forward_return uses NAV observations strictly after the decision date",
        },
        "inventory": inventory,
        "route_summary": route_summary,
        "factor_library": [spec.__dict__ for spec in FACTOR_SPECS],
        "factor_audit": factor_audit,
        "factor_selection": selection,
        "oos_validation": oos,
        "underlying_mapping": mapping,
        "records": ranked_records,
        "rankings": rankings,
        "source_files": source_manifest,
        "source_file_count": len(source_manifest),
    }
    return report


def _markdown(report: Mapping[str, object]) -> str:
    inventory = report["inventory"]
    routes = report["route_summary"]
    selection = report["factor_selection"]
    lines = [
        f"# QDII 持仓穿透选基研究（{report['model_id']}）",
        "",
        "本报告仅用于研究；不替换 `qdii_fund_v1`，不修改 Gate，不允许生产使用。",
        "",
        f"- 决策日：`{report['decision_date']}`",
        f"- QDII 候选：{inventory['candidate_count']} 只",
        f"- 扫描历史 NAV 文件：{inventory['nav_file_count']} 个",
        f"- 候选中有 NAV：{inventory['candidate_with_nav_count']} 只",
        f"- OOS 折数：{report['oos_validation']['fold_count']}",
        f"- 因子选择状态：`{selection['status']}`；入选 {len(selection['selected_factors'])} 个",
        "",
        "## 子路由覆盖",
        "",
        "| 子路由 | 候选 | NAV | 历史持仓 | 静态持仓 | 缺失持仓 | 可评分 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for route, counts in routes.items():
        lines.append(f"| {route} | {counts['candidate_count']} | {counts['with_nav_count']} | {counts['historical_holdings_count']} | {counts['static_current_only_count']} | {counts['missing_holdings_count']} | {counts['scored_count']} |")
    lines.extend([
        "",
        "## 数据边界",
        "",
        "当前本机静态持仓表缺少 `report_date`、`publication_date`、`available_date`，因此不能进入历史 OOS；底层 K 线缺失时也不会把因子填为 0。排名为空代表数据或画像门槛未满足，并非收益为零。",
        "",
        "## 20/60/120 日排名",
        "",
    ])
    rankings = report["rankings"]
    for horizon in ("20", "60", "120"):
        lines.append(f"### {horizon} 日")
        rows = rankings.get(horizon, [])
        if not rows:
            lines.append("暂无满足正式评分条件的基金。")
        else:
            lines.append("| 基金代码 | 名称 | 子路由 | 子分数 |\n|---|---|---|---:|")
            lines.extend(f"| {row['fund_code']} | {row['name']} | {row['asset_route']} | {row['score']:.4f} |" for row in rows)
        lines.append("")
    return "\n".join(lines)


def write_report(report: Mapping[str, object], output_dir: Path = DEFAULT_OUTPUT_DIR) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "report.json"
    markdown_path = output_dir / "report.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    markdown_path.write_text(_markdown(report), encoding="utf-8")
    return json_path, markdown_path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nav-dir", type=Path, default=DEFAULT_NAV_DIR)
    parser.add_argument("--names", type=Path, default=DEFAULT_NAMES)
    parser.add_argument("--universe", type=Path, default=DEFAULT_UNIVERSE)
    parser.add_argument("--pool", type=Path, default=DEFAULT_POOL)
    parser.add_argument("--profiles", type=Path, default=DEFAULT_PROFILES)
    parser.add_argument("--holdings", type=Path, default=DEFAULT_HOLDINGS)
    parser.add_argument("--klines-dir", type=Path, default=DEFAULT_KLINES_DIR)
    parser.add_argument("--as-of", default=None)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--min-oos-observations", type=int, default=3)
    args = parser.parse_args(argv)
    report = build_report(
        nav_dir=args.nav_dir,
        names_path=args.names,
        universe_path=args.universe,
        pool_path=args.pool,
        profile_path=args.profiles,
        holdings_path=args.holdings,
        klines_dir=args.klines_dir,
        as_of=args.as_of,
        min_oos_observations=args.min_oos_observations,
    )
    json_path, markdown_path = write_report(report, args.output_dir)
    print(json.dumps({
        "model_id": report["model_id"],
        "candidate_count": report["inventory"]["candidate_count"],
        "nav_file_count": report["inventory"]["nav_file_count"],
        "scored_count": sum(row["score_status"] == "scored" for row in report["records"]),
        "report": str(json_path),
        "markdown": str(markdown_path),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
