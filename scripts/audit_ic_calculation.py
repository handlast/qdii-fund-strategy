"""Research-only audit for IC calculation alignment and coverage.

This script separates market-level time-series IC from fund-level
cross-sectional IC. It does not fetch data, run pipelines, or touch trading
amount logic.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

DATA_DIR = _ROOT / "data"
RESULTS_DIR = _ROOT / "results" / "research"
NAV_DIR = DATA_DIR / "historical" / "nav"

DATE_JSON_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.json$")
HORIZONS = (5, 20, 60)
TRAIN_START = pd.Timestamp("2021-01-01")
TRAIN_END = pd.Timestamp("2024-12-31")
TEST_START = pd.Timestamp("2025-01-01")
TEST_END = pd.Timestamp("2026-12-31")

MARKET_JSON_SOURCES = (
    ("policy_daily", DATA_DIR / "factor" / "daily"),
    ("market", DATA_DIR / "factor" / "daily" / "market"),
    ("report_heat", DATA_DIR / "factor" / "daily" / "report_heat"),
    ("report_momentum", DATA_DIR / "factor" / "daily" / "report_momentum"),
    ("sector_density", DATA_DIR / "factor" / "daily" / "sector_density"),
    ("a_share_market_state", DATA_DIR / "factor" / "daily" / "a_share_market_state"),
)

EXCLUDED_FUND_KEYWORDS = (
    "QDII",
    "FOF",
    "REIT",
    "REITS",
    "BOND",
    "MONEY",
    "债",
    "货币",
    "现金",
    "商品",
    "黄金",
    "原油",
    "油气",
    "海外",
    "境外",
    "全球",
    "美国",
    "纳斯达克",
    "恒生",
    "港股",
    "亚太",
    "美元",
)


@dataclass
class Coverage:
    source: str
    kind: str
    path: str
    status: str = "ok"
    files_seen: int = 0
    files_read: int = 0
    rows_read: int = 0
    factors: int = 0
    start_date: str = ""
    end_date: str = ""
    skipped_dynamic_pool: int = 0
    skipped_metadata: int = 0
    skipped_non_date_json: int = 0
    skipped_directories: int = 0
    skipped_bad_json: int = 0
    skipped_missing_date: int = 0
    skipped_no_numeric_fields: int = 0
    skipped_right_edge: int = 0
    skipped_insufficient_sample: int = 0
    warnings: list[str] = field(default_factory=list)
    notes: str = ""

    def to_row(self) -> dict[str, object]:
        return {
            "source": self.source,
            "kind": self.kind,
            "path": self.path,
            "status": self.status,
            "files_seen": self.files_seen,
            "files_read": self.files_read,
            "rows_read": self.rows_read,
            "factors": self.factors,
            "start_date": self.start_date,
            "end_date": self.end_date,
            "skipped_dynamic_pool": self.skipped_dynamic_pool,
            "skipped_metadata": self.skipped_metadata,
            "skipped_non_date_json": self.skipped_non_date_json,
            "skipped_directories": self.skipped_directories,
            "skipped_bad_json": self.skipped_bad_json,
            "skipped_missing_date": self.skipped_missing_date,
            "skipped_no_numeric_fields": self.skipped_no_numeric_fields,
            "skipped_right_edge": self.skipped_right_edge,
            "skipped_insufficient_sample": self.skipped_insufficient_sample,
            "warnings": " | ".join(self.warnings[:5]),
            "notes": self.notes,
        }


def is_finite_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def parse_timestamp(value: object) -> pd.Timestamp | None:
    try:
        ts = pd.Timestamp(str(value)[:10])
    except Exception:
        return None
    return None if pd.isna(ts) else ts.normalize()


def split_label(date_value: object) -> str:
    ts = parse_timestamp(date_value)
    if ts is None:
        return "other"
    if TRAIN_START <= ts <= TRAIN_END:
        return "train"
    if TEST_START <= ts <= TEST_END:
        return "test"
    return "other"


def top_level_numeric_fields(payload: dict[str, Any]) -> dict[str, float]:
    return {
        str(key): float(value)
        for key, value in payload.items()
        if key != "date" and is_finite_number(value)
    }


def load_market_json_source(path: Path, source: str) -> tuple[pd.DataFrame, Coverage]:
    coverage = Coverage(source=source, kind="date_json_dir", path=str(path))
    rows: list[dict[str, object]] = []

    if not path.exists():
        coverage.status = "missing"
        return pd.DataFrame(), coverage

    for file_path in sorted(path.iterdir()):
        coverage.files_seen += 1
        if file_path.is_dir():
            coverage.skipped_directories += 1
            continue
        if file_path.name == "dynamic_pool.json":
            coverage.skipped_dynamic_pool += 1
            continue
        if file_path.name == "_metadata.json":
            coverage.skipped_metadata += 1
            continue
        if not DATE_JSON_RE.match(file_path.name):
            coverage.skipped_non_date_json += 1
            continue

        file_date = parse_timestamp(file_path.stem)
        try:
            payload = json.loads(file_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            coverage.skipped_bad_json += 1
            continue

        json_date = parse_timestamp(payload.get("date")) if isinstance(payload, dict) else None
        if json_date is None:
            coverage.skipped_missing_date += 1
            continue
        if file_date is not None and json_date != file_date:
            coverage.warnings.append(
                f"{file_path.name}: filename_date={file_path.stem}, json_date={json_date.date()}"
            )

        numeric = top_level_numeric_fields(payload)
        if not numeric:
            coverage.skipped_no_numeric_fields += 1
            continue

        row: dict[str, object] = {"date": file_date or json_date}
        row.update({f"{source}.{key}": value for key, value in numeric.items()})
        rows.append(row)
        coverage.files_read += 1

    if not rows:
        coverage.status = "empty"
        return pd.DataFrame(), coverage

    df = pd.DataFrame(rows).set_index("date").sort_index()
    df = df.groupby(level=0).mean(numeric_only=True)
    coverage.rows_read = int(df.shape[0])
    coverage.factors = int(df.shape[1])
    coverage.start_date = df.index.min().date().isoformat()
    coverage.end_date = df.index.max().date().isoformat()
    return df, coverage


def load_mined_csv(path: Path) -> tuple[pd.DataFrame, Coverage]:
    source = f"mined.{path.stem}"
    coverage = Coverage(source=source, kind="csv", path=str(path))
    coverage.files_seen = 1

    if not path.exists():
        coverage.status = "missing"
        return pd.DataFrame(), coverage

    try:
        df = pd.read_csv(path)
    except Exception as exc:
        coverage.status = "parse_error"
        coverage.notes = str(exc)
        return pd.DataFrame(), coverage

    if "date" not in df.columns:
        coverage.status = "missing_date"
        coverage.skipped_missing_date = int(len(df))
        return pd.DataFrame(), coverage

    df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
    df = df.dropna(subset=["date"])
    numeric_cols = [col for col in df.columns if col != "date" and pd.api.types.is_numeric_dtype(df[col])]
    if not numeric_cols:
        coverage.status = "no_numeric_fields"
        coverage.skipped_no_numeric_fields = int(len(df))
        return pd.DataFrame(), coverage

    out = df[["date", *numeric_cols]].groupby("date").mean(numeric_only=True).sort_index()
    out = out.rename(columns={col: f"{source}.{col}" for col in numeric_cols})
    coverage.files_read = 1
    coverage.rows_read = int(out.shape[0])
    coverage.factors = int(out.shape[1])
    coverage.start_date = out.index.min().date().isoformat()
    coverage.end_date = out.index.max().date().isoformat()
    return out, coverage


def load_market_signals(data_dir: Path) -> tuple[pd.DataFrame, list[Coverage]]:
    frames: list[pd.DataFrame] = []
    coverage_rows: list[Coverage] = []

    for source, default_path in MARKET_JSON_SOURCES:
        rel = default_path.relative_to(DATA_DIR)
        frame, coverage = load_market_json_source(data_dir / rel, source)
        coverage_rows.append(coverage)
        if not frame.empty:
            frames.append(frame)

    mined_dir = data_dir / "factor" / "mined"
    if mined_dir.exists():
        for csv_path in sorted(mined_dir.glob("*.csv")):
            frame, coverage = load_mined_csv(csv_path)
            coverage_rows.append(coverage)
            if not frame.empty:
                frames.append(frame)
    else:
        coverage_rows.append(Coverage("mined", "csv_dir", str(mined_dir), status="missing"))

    if not frames:
        return pd.DataFrame(), coverage_rows

    signals = pd.concat(frames, axis=1).sort_index()
    signals = signals.replace([np.inf, -np.inf], np.nan)
    return signals, coverage_rows


def repair_mojibake(text: object) -> str:
    raw = str(text or "")
    try:
        repaired = raw.encode("latin1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return raw
    raw_cjk = sum("\u4e00" <= ch <= "\u9fff" for ch in raw)
    repaired_cjk = sum("\u4e00" <= ch <= "\u9fff" for ch in repaired)
    return repaired if repaired_cjk > raw_cjk else raw


def load_fund_names(data_dir: Path) -> dict[str, str]:
    path = data_dir / "fund_names.json"
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return {str(code).zfill(6): repair_mojibake(name) for code, name in payload.items()}


def is_excluded_fund_name(name: str) -> bool:
    upper_name = name.upper()
    return any(keyword.upper() in upper_name for keyword in EXCLUDED_FUND_KEYWORDS)


def normalize_share_class_name(name: str, fallback_code: str) -> str:
    if not name:
        return fallback_code
    base = re.sub(r"\s+", "", name.upper())
    base = re.sub(r"\((后端|前端|人民币|美元现汇|美元现钞)\)$", "", base)
    base = re.sub(r"\((A|B|C|D|E|I|R|Y)\)$", "", base)
    base = re.sub(r"(A/B|A类|B类|C类|D类|E类|I类|R类|Y类)$", "", base)
    base = re.sub(r"(?<![A-Z])(A|B|C|D|E|I|R|Y)$", "", base)
    return base or fallback_code


def count_csv_rows(path: Path) -> int:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            return max(sum(1 for _ in handle) - 1, 0)
    except OSError:
        return 0


def select_fund_pool(
    nav_dir: Path,
    data_dir: Path,
    min_nav_rows: int = 250,
) -> tuple[list[str], Coverage, dict[str, str]]:
    names = load_fund_names(data_dir)
    coverage = Coverage(source="fund_pool", kind="nav_csv_pool", path=str(nav_dir))
    if not nav_dir.exists():
        coverage.status = "missing"
        return [], coverage, names

    candidates: list[dict[str, object]] = []
    excluded_by_name = 0
    too_short = 0
    missing_names = 0
    for path in sorted(nav_dir.glob("*.csv")):
        coverage.files_seen += 1
        code = path.stem.zfill(6)
        row_count = count_csv_rows(path)
        if row_count < min_nav_rows:
            too_short += 1
            continue
        name = names.get(code, "")
        if not name:
            missing_names += 1
        if name and is_excluded_fund_name(name):
            excluded_by_name += 1
            continue
        candidates.append(
            {
                "code": code,
                "row_count": row_count,
                "base_name": normalize_share_class_name(name, code),
            }
        )

    selected_by_base: dict[str, dict[str, object]] = {}
    for item in sorted(candidates, key=lambda x: (-int(x["row_count"]), str(x["code"]))):
        selected_by_base.setdefault(str(item["base_name"]), item)

    selected_codes = sorted(str(item["code"]) for item in selected_by_base.values())
    coverage.files_read = len(selected_codes)
    coverage.rows_read = len(selected_codes)
    coverage.factors = 0
    coverage.notes = (
        f"min_nav_rows={min_nav_rows}; pre_dedupe={len(candidates)}; "
        f"deduped={len(selected_codes)}; too_short={too_short}; "
        f"excluded_by_name={excluded_by_name}; missing_names={missing_names}"
    )
    return selected_codes, coverage, names


def load_nav_wide(nav_dir: Path, codes: list[str]) -> tuple[pd.DataFrame, Coverage]:
    coverage = Coverage(source="nav_wide", kind="nav_csv", path=str(nav_dir))
    frames: dict[str, pd.Series] = {}
    for code in codes:
        path = nav_dir / f"{code}.csv"
        coverage.files_seen += 1
        try:
            df = pd.read_csv(path, parse_dates=["date"])
        except Exception:
            continue
        if "date" not in df.columns or "nav" not in df.columns:
            continue
        df = df[["date", "nav"]].dropna()
        df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
        df = df.dropna(subset=["date"]).sort_values("date").drop_duplicates("date", keep="last")
        if len(df) < 250:
            continue
        frames[code] = df.set_index("date")["nav"].astype(float)
        coverage.files_read += 1

    if not frames:
        coverage.status = "empty"
        return pd.DataFrame(), coverage

    nav_wide = pd.DataFrame(frames).sort_index()
    nav_wide = nav_wide.replace([np.inf, -np.inf], np.nan)
    coverage.rows_read = int(nav_wide.shape[0])
    coverage.factors = int(nav_wide.shape[1])
    coverage.start_date = nav_wide.index.min().date().isoformat()
    coverage.end_date = nav_wide.index.max().date().isoformat()
    return nav_wide, coverage


def build_forward_return_panel(nav_wide: pd.DataFrame, horizon: int) -> pd.DataFrame:
    return nav_wide.shift(-horizon) / nav_wide - 1.0


def build_nav_factor_panels(nav_wide: pd.DataFrame) -> dict[str, pd.DataFrame]:
    returns = nav_wide.pct_change(fill_method=None)
    mom_252 = nav_wide / nav_wide.shift(252) - 1.0
    vol_252 = returns.rolling(252, min_periods=180).std() * math.sqrt(252)
    return {
        "nav_mom_20d": nav_wide / nav_wide.shift(20) - 1.0,
        "nav_mom_60d": nav_wide / nav_wide.shift(60) - 1.0,
        "nav_mom_120d": nav_wide / nav_wide.shift(120) - 1.0,
        "nav_vol_60d": returns.rolling(60, min_periods=45).std() * math.sqrt(252),
        "nav_drawdown_120d": nav_wide / nav_wide.rolling(120, min_periods=90).max() - 1.0,
        "nav_return_vol_252d": mom_252 / vol_252.replace(0.0, np.nan),
    }


def spearman_ic(left: pd.Series, right: pd.Series, min_obs: int) -> tuple[float, int]:
    aligned = pd.concat([left, right], axis=1).replace([np.inf, -np.inf], np.nan).dropna()
    n_obs = int(len(aligned))
    if n_obs < min_obs:
        return np.nan, n_obs
    if aligned.iloc[:, 0].nunique() < 2 or aligned.iloc[:, 1].nunique() < 2:
        return np.nan, n_obs
    return float(aligned.iloc[:, 0].corr(aligned.iloc[:, 1], method="spearman")), n_obs


def compute_cross_section_ic_series(
    factor_panel: pd.DataFrame,
    forward_returns: pd.DataFrame,
    min_funds: int = 100,
) -> tuple[pd.Series, pd.Series, int]:
    common_dates = factor_panel.index.intersection(forward_returns.index)
    ic_by_date: dict[pd.Timestamp, float] = {}
    fund_count_by_date: dict[pd.Timestamp, int] = {}
    skipped_insufficient = 0

    for date_value in common_dates:
        ic, n_obs = spearman_ic(factor_panel.loc[date_value], forward_returns.loc[date_value], min_funds)
        if np.isnan(ic):
            skipped_insufficient += 1
            continue
        ic_by_date[pd.Timestamp(date_value)] = ic
        fund_count_by_date[pd.Timestamp(date_value)] = n_obs

    return (
        pd.Series(ic_by_date, dtype=float).sort_index(),
        pd.Series(fund_count_by_date, dtype=float).sort_index(),
        skipped_insufficient,
    )


def summarize_ic_series(
    ic_series: pd.Series,
    fund_counts: pd.Series | None,
    split: str,
    base_row: dict[str, object],
) -> dict[str, object]:
    if split in {"train", "test"}:
        mask = [split_label(idx) == split for idx in ic_series.index]
        values = ic_series.loc[mask]
    elif split == "full":
        values = ic_series
    else:
        values = ic_series.iloc[0:0]

    row = dict(base_row)
    row["split"] = split
    row["date_count"] = int(values.count())
    row["sample_count"] = int(values.count())
    if values.empty:
        row.update(
            {
                "spearman_ic": np.nan,
                "icir": np.nan,
                "positive_ic_ratio": np.nan,
                "start_date": "",
                "end_date": "",
                "mean_fund_count": np.nan,
                "min_fund_count": np.nan,
                "max_fund_count": np.nan,
                "status": "no_samples",
            }
        )
        return row

    std = values.std(ddof=1)
    row["spearman_ic"] = float(values.mean())
    row["icir"] = float(values.mean() / std) if std and math.isfinite(float(std)) else np.nan
    row["positive_ic_ratio"] = float((values > 0).mean())
    row["start_date"] = values.index.min().date().isoformat()
    row["end_date"] = values.index.max().date().isoformat()
    row["status"] = "ok"
    if fund_counts is not None and not fund_counts.empty:
        counts = fund_counts.reindex(values.index).dropna()
        row["mean_fund_count"] = float(counts.mean()) if not counts.empty else np.nan
        row["min_fund_count"] = float(counts.min()) if not counts.empty else np.nan
        row["max_fund_count"] = float(counts.max()) if not counts.empty else np.nan
    else:
        row["mean_fund_count"] = np.nan
        row["min_fund_count"] = np.nan
        row["max_fund_count"] = np.nan
    return row


def summarize_time_series_ic(
    aligned: pd.DataFrame,
    split: str,
    min_obs: int = 20,
) -> dict[str, object]:
    if split in {"train", "test"}:
        sub = aligned.loc[[split_label(idx) == split for idx in aligned.index]]
    elif split == "full":
        sub = aligned
    else:
        sub = aligned.iloc[0:0]

    if len(sub) < min_obs or sub.iloc[:, 0].nunique() < 2 or sub.iloc[:, 1].nunique() < 2:
        return {
            "split": split,
            "sample_count": int(len(sub)),
            "date_count": int(len(sub)),
            "spearman_ic": np.nan,
            "icir": np.nan,
            "positive_ic_ratio": np.nan,
            "start_date": "",
            "end_date": "",
            "status": "insufficient_samples",
        }

    yearly_ics: list[float] = []
    for _, group in sub.groupby(sub.index.year):
        if len(group) >= min_obs and group.iloc[:, 0].nunique() >= 2 and group.iloc[:, 1].nunique() >= 2:
            yearly_ics.append(float(group.iloc[:, 0].corr(group.iloc[:, 1], method="spearman")))

    ic = float(sub.iloc[:, 0].corr(sub.iloc[:, 1], method="spearman"))
    year_std = float(np.nanstd(yearly_ics, ddof=1)) if len(yearly_ics) > 1 else np.nan
    return {
        "split": split,
        "sample_count": int(len(sub)),
        "date_count": int(len(sub)),
        "spearman_ic": ic,
        "icir": ic / year_std if year_std and math.isfinite(year_std) else np.nan,
        "positive_ic_ratio": float(np.mean(np.array(yearly_ics) > 0)) if yearly_ics else (1.0 if ic > 0 else 0.0),
        "start_date": sub.index.min().date().isoformat(),
        "end_date": sub.index.max().date().isoformat(),
        "status": "ok",
    }


def build_market_forward_returns(
    nav_wide: pd.DataFrame,
    horizon: int,
    min_funds: int = 100,
) -> tuple[pd.Series, pd.Series]:
    panel = build_forward_return_panel(nav_wide, horizon)
    counts = panel.count(axis=1)
    market = panel.mean(axis=1, skipna=True)
    market[counts < min_funds] = np.nan
    return market, counts


def map_signal_to_nav_dates(signal: pd.Series, nav_calendar: pd.DatetimeIndex) -> pd.Series:
    if signal.empty or nav_calendar.empty:
        return pd.Series(dtype=float)
    dates = pd.DatetimeIndex(signal.dropna().index).sort_values()
    locs = nav_calendar.searchsorted(dates, side="left")
    mapped: dict[pd.Timestamp, float] = {}
    for original_date, loc in zip(dates, locs):
        if loc >= len(nav_calendar):
            continue
        anchor = pd.Timestamp(nav_calendar[loc]).normalize()
        mapped[anchor] = float(signal.loc[original_date])
    return pd.Series(mapped, dtype=float).sort_index()


def evaluate_market_time_series_ic(
    signals: pd.DataFrame,
    nav_wide: pd.DataFrame,
    horizons: tuple[int, ...] = HORIZONS,
    min_obs: int = 20,
    min_funds: int = 100,
) -> tuple[list[dict[str, object]], list[Coverage]]:
    rows: list[dict[str, object]] = []
    coverages: list[Coverage] = []
    nav_calendar = pd.DatetimeIndex(nav_wide.index).sort_values()

    for horizon in horizons:
        target, target_counts = build_market_forward_returns(nav_wide, horizon, min_funds=min_funds)
        coverage = Coverage(
            source=f"market_forward_return_{horizon}d",
            kind="equal_weight_forward_return",
            path=str(NAV_DIR),
            rows_read=int(target.notna().sum()),
            factors=1,
            skipped_right_edge=int(target.isna().tail(horizon).sum()) if len(target) >= horizon else len(target),
            skipped_insufficient_sample=int((target_counts < min_funds).sum()),
        )
        if target.notna().any():
            coverage.start_date = target.dropna().index.min().date().isoformat()
            coverage.end_date = target.dropna().index.max().date().isoformat()
        coverages.append(coverage)

        for factor_name in signals.columns:
            mapped_signal = map_signal_to_nav_dates(signals[factor_name], nav_calendar)
            aligned = pd.concat(
                [mapped_signal.rename("signal"), target.rename("forward_return")],
                axis=1,
                join="inner",
            ).replace([np.inf, -np.inf], np.nan).dropna()
            if aligned.empty:
                continue
            for split in ("full", "train", "test"):
                stats = summarize_time_series_ic(aligned, split=split, min_obs=min_obs)
                stats.update(
                    {
                        "ic_type": "market_time_series",
                        "source": factor_name.split(".", 1)[0],
                        "factor": factor_name,
                        "horizon": horizon,
                        "pool_size": int(nav_wide.shape[1]),
                        "mean_fund_count": float(target_counts.reindex(aligned.index).mean()),
                        "min_fund_count": float(target_counts.reindex(aligned.index).min()),
                        "max_fund_count": float(target_counts.reindex(aligned.index).max()),
                        "notes": "market-level signal mapped to next NAV date; target starts after anchor date",
                    }
                )
                rows.append(stats)
    return rows, coverages


def evaluate_fund_cross_section_ic(
    nav_wide: pd.DataFrame,
    horizons: tuple[int, ...] = HORIZONS,
    min_funds: int = 100,
) -> tuple[list[dict[str, object]], list[Coverage]]:
    rows: list[dict[str, object]] = []
    coverages: list[Coverage] = []
    factor_panels = build_nav_factor_panels(nav_wide)
    coverages.append(
        Coverage(
            source="nav_factor_panels",
            kind="fund_level_factors",
            path=str(NAV_DIR),
            rows_read=int(nav_wide.shape[0]),
            factors=len(factor_panels),
            start_date=nav_wide.index.min().date().isoformat() if not nav_wide.empty else "",
            end_date=nav_wide.index.max().date().isoformat() if not nav_wide.empty else "",
            notes="NAV-derived fund-level factors only; market-level signals are not included",
        )
    )

    for horizon in horizons:
        forward_returns = build_forward_return_panel(nav_wide, horizon)
        for factor_name, factor_panel in factor_panels.items():
            ic_series, fund_counts, skipped = compute_cross_section_ic_series(
                factor_panel,
                forward_returns,
                min_funds=min_funds,
            )
            coverages.append(
                Coverage(
                    source=f"cross_section_{factor_name}_{horizon}d",
                    kind="cross_section_ic_dates",
                    path=str(NAV_DIR),
                    rows_read=int(ic_series.count()),
                    factors=1,
                    start_date=ic_series.index.min().date().isoformat() if not ic_series.empty else "",
                    end_date=ic_series.index.max().date().isoformat() if not ic_series.empty else "",
                    skipped_right_edge=horizon,
                    skipped_insufficient_sample=skipped,
                    notes=f"min_funds_per_date={min_funds}; forward return uses shift(-{horizon})",
                )
            )
            base = {
                "ic_type": "fund_cross_section",
                "source": "nav",
                "factor": factor_name,
                "horizon": horizon,
                "pool_size": int(nav_wide.shape[1]),
                "notes": "fund-level NAV factor; factor uses history up to t only",
            }
            for split in ("full", "train", "test"):
                rows.append(summarize_ic_series(ic_series, fund_counts, split=split, base_row=base))
    return rows, coverages


def format_float(value: object, digits: int = 4) -> str:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(f):
        return ""
    return f"{f:.{digits}f}"


def write_report(
    report_path: Path,
    summary: pd.DataFrame,
    coverage: pd.DataFrame,
    pool_size: int,
    nav_start: str,
    nav_end: str,
) -> None:
    market = summary[summary["ic_type"] == "market_time_series"]
    cross = summary[summary["ic_type"] == "fund_cross_section"]
    skipped = coverage[
        [
            "skipped_dynamic_pool",
            "skipped_metadata",
            "skipped_non_date_json",
            "skipped_directories",
            "skipped_bad_json",
            "skipped_missing_date",
            "skipped_no_numeric_fields",
            "skipped_right_edge",
            "skipped_insufficient_sample",
        ]
    ].sum(numeric_only=True)

    lines = [
        "# IC Calculation Audit",
        "",
        "Scope: research-only IC calculation audit. No pipeline, fetch, LLM/news, GP/GA, or trading amount logic was run.",
        "",
        "## Method",
        "",
        "- Market-level signals are evaluated only as time-series IC against equal-weight eligible fund-pool forward returns.",
        "- Fund-level factors are evaluated only as cross-sectional IC from NAV-derived factor panels.",
        "- Forward returns use NAV dates strictly after the signal/factor date via `shift(-horizon)`.",
        "- Weekend and holiday market signals are mapped to the next available NAV date before computing future returns.",
        "- Market positive ratio is the share of calendar-year time-series ICs above zero; cross-sectional positive ratio is the share of daily cross-sectional ICs above zero.",
        "- Date JSON files are read only when the filename strictly matches `YYYY-MM-DD.json`; `dynamic_pool.json` and `_metadata.json` are skipped.",
        "- Train/test split is fixed: 2021-2024 train, 2025-2026 test.",
        "",
        "## Pool",
        "",
        f"- Default fund pool after NAV>=250, name exclusion, and A/C dedupe: {pool_size} funds.",
        f"- NAV coverage: {nav_start} to {nav_end}.",
        "- Exclusions: QDII, bond, money-market, FOF, commodity, REIT, overseas/global/HK/US-like fund names.",
        "",
        "## Skip Summary",
        "",
    ]
    for key, value in skipped.items():
        if int(value):
            lines.append(f"- {key}: {int(value)}")
    if not any(int(value) for value in skipped):
        lines.append("- No skipped inputs recorded.")

    def add_top_rows(title: str, frame: pd.DataFrame) -> None:
        lines.extend(["", f"## {title}", ""])
        if frame.empty:
            lines.append("No rows.")
            return
        cols = ["ic_type", "split", "factor", "horizon", "spearman_ic", "positive_ic_ratio", "date_count", "status"]
        sample = frame[frame["split"].isin(["train", "test"])].copy()
        sample["abs_ic"] = sample["spearman_ic"].abs()
        sample["status_rank"] = np.where(sample["status"] == "ok", 0, 1)
        sample = sample.sort_values(["status_rank", "abs_ic"], ascending=[True, False]).head(12)
        lines.append("| type | split | factor | h | IC | pos_ratio | dates | status |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---|".replace("---:", "---"))
        for _, row in sample[cols].iterrows():
            lines.append(
                f"| {row['ic_type']} | {row['split']} | {row['factor']} | {int(row['horizon'])} | "
                f"{format_float(row['spearman_ic'])} | {format_float(row['positive_ic_ratio'])} | "
                f"{int(row['date_count']) if pd.notna(row['date_count']) else 0} | {row['status']} |"
            )

    add_top_rows("Market Time-Series IC", market)
    add_top_rows("Fund Cross-Section IC", cross)

    warnings = coverage["warnings"].dropna()
    warnings = warnings[warnings.astype(str).str.len() > 0]
    lines.extend(["", "## Warnings", ""])
    if warnings.empty:
        lines.append("No filename/date mismatch warnings recorded.")
    else:
        for warning in warnings.head(20):
            lines.append(f"- {warning}")

    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run_audit(
    data_dir: Path = DATA_DIR,
    results_dir: Path = RESULTS_DIR,
    min_nav_rows: int = 250,
    min_cross_section_funds: int = 100,
    min_market_funds: int = 100,
    write: bool = True,
) -> dict[str, object]:
    market_signals, coverage_rows = load_market_signals(data_dir)
    selected_codes, pool_coverage, _ = select_fund_pool(data_dir / "historical" / "nav", data_dir, min_nav_rows)
    nav_wide, nav_coverage = load_nav_wide(data_dir / "historical" / "nav", selected_codes)
    coverage_rows.extend([pool_coverage, nav_coverage])

    if nav_wide.empty:
        raise RuntimeError("No NAV data available after fund-pool filtering")

    market_rows, market_cov = evaluate_market_time_series_ic(
        market_signals,
        nav_wide,
        min_obs=20,
        min_funds=min_market_funds,
    )
    cross_rows, cross_cov = evaluate_fund_cross_section_ic(
        nav_wide,
        min_funds=min_cross_section_funds,
    )
    coverage_rows.extend(market_cov)
    coverage_rows.extend(cross_cov)

    summary = pd.DataFrame([*market_rows, *cross_rows])
    coverage = pd.DataFrame([row.to_row() for row in coverage_rows])

    if write:
        results_dir.mkdir(parents=True, exist_ok=True)
        summary.to_csv(results_dir / "ic_calculation_audit_summary.csv", index=False, encoding="utf-8-sig")
        coverage.to_csv(results_dir / "ic_input_coverage.csv", index=False, encoding="utf-8-sig")
        write_report(
            results_dir / "ic_calculation_audit_report.md",
            summary,
            coverage,
            pool_size=int(nav_wide.shape[1]),
            nav_start=nav_coverage.start_date,
            nav_end=nav_coverage.end_date,
        )

    return {
        "summary": summary,
        "coverage": coverage,
        "pool_size": int(nav_wide.shape[1]),
        "nav_start": nav_coverage.start_date,
        "nav_end": nav_coverage.end_date,
        "market_signal_count": int(market_signals.shape[1]) if not market_signals.empty else 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Research-only audit for IC calculation alignment")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--results-dir", type=Path, default=RESULTS_DIR)
    parser.add_argument("--min-nav-rows", type=int, default=250)
    parser.add_argument("--min-cross-section-funds", type=int, default=100)
    parser.add_argument("--min-market-funds", type=int, default=100)
    args = parser.parse_args()

    result = run_audit(
        data_dir=args.data_dir,
        results_dir=args.results_dir,
        min_nav_rows=args.min_nav_rows,
        min_cross_section_funds=args.min_cross_section_funds,
        min_market_funds=args.min_market_funds,
        write=True,
    )
    print(
        "IC audit complete: "
        f"pool_size={result['pool_size']}, "
        f"nav={result['nav_start']}..{result['nav_end']}, "
        f"market_signals={result['market_signal_count']}"
    )
    print(f"Wrote {args.results_dir / 'ic_calculation_audit_report.md'}")
    print(f"Wrote {args.results_dir / 'ic_calculation_audit_summary.csv'}")
    print(f"Wrote {args.results_dir / 'ic_input_coverage.csv'}")


if __name__ == "__main__":
    main()
