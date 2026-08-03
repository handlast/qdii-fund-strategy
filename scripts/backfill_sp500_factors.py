"""Backfill local S&P 500 valuation and breadth inputs.

This script is intentionally not part of the normal daily profile. By default
it only uses local cache/files. Use --fetch-online explicitly to refresh online
sources.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR, LOCAL_BREADTH_CSV, LOCAL_VALUATION_CSV, SHILLER_CACHE_FILE
from core.data_fetcher import (
    fetch_shiller_valuation,
    fetch_us_etf_from_akshare,
    fetch_yfinance_ohlcv,
    normalize_sp500_breadth_csv,
    normalize_sp500_valuation_csv,
    parse_shiller_excel,
)

VALUATION_COLS = ["sp500_pe", "sp500_forward_pe", "sp500_cape"]
BREADTH_COLS = [
    "sp500_above_50dma_pct",
    "sp500_above_200dma_pct",
    "sp500_advance_decline_line",
    "sp500_new_highs_new_lows",
]


def parse_date(value: str) -> date:
    text = value.strip()
    if len(text) == 8 and text.isdigit():
        return date.fromisoformat(f"{text[:4]}-{text[4:6]}-{text[6:8]}")
    return date.fromisoformat(text)


def filter_range(df: pd.DataFrame, start: date, end: date) -> pd.DataFrame:
    out = df.copy()
    out["date"] = pd.to_datetime(out["date"])
    mask = (out["date"] >= pd.Timestamp(start)) & (out["date"] <= pd.Timestamp(end))
    return out.loc[mask].drop_duplicates("date").sort_values("date").reset_index(drop=True)


def write_csv_with_metadata(
    df: pd.DataFrame,
    out_path: Path,
    columns: list[str],
    metadata: dict[str, object],
    write_data: bool,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rows = len(df)
    metadata = {
        **metadata,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "output_path": str(out_path),
        "row_count": rows,
        "start_date": df["date"].min().date().isoformat() if rows else "",
        "end_date": df["date"].max().date().isoformat() if rows else "",
        "columns": ["date", *columns],
    }
    if write_data and rows:
        df[["date", *columns]].to_csv(out_path, index=False, encoding="utf-8-sig")
        metadata["write_status"] = "written"
    elif rows:
        metadata["write_status"] = "dry_run"
    else:
        metadata["write_status"] = "no_rows_in_requested_range"

    meta_path = out_path.with_suffix(out_path.suffix + ".metadata.json")
    meta_path.write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"metadata -> {meta_path}")


def load_valuation(args: argparse.Namespace, start: date, end: date) -> tuple[pd.DataFrame, dict[str, object]]:
    if args.valuation_csv:
        df = normalize_sp500_valuation_csv(args.valuation_csv)
        if df is None:
            return pd.DataFrame(columns=["date", *VALUATION_COLS]), {
                "source": "csv",
                "source_path": str(args.valuation_csv),
                "errors": ["CSV missing or empty"],
            }
        return filter_range(df, start, end), {
            "source": "csv",
            "source_path": str(args.valuation_csv),
            "proxy": False,
            "notes": "User-provided valuation CSV normalized by core.data_fetcher.",
        }

    errors: list[str] = []
    if args.fetch_online:
        try:
            df = fetch_shiller_valuation()
            return filter_range(df, start, end), {
                "source": "shiller_online",
                "source_url": "https://www.irrationalexuberance.com/shiller_downloads/ie_data.xls",
                "proxy": False,
                "notes": "Monthly Shiller PE/CAPE data. sp500_forward_pe is not provided.",
            }
        except Exception as exc:
            errors.append(f"shiller_online: {exc}")

    if SHILLER_CACHE_FILE.exists():
        try:
            df = parse_shiller_excel(SHILLER_CACHE_FILE)
            return filter_range(df, start, end), {
                "source": "shiller_local_cache",
                "source_path": str(SHILLER_CACHE_FILE),
                "proxy": False,
                "errors": errors,
                "notes": "Monthly Shiller PE/CAPE parsed from local cache. sp500_forward_pe is not provided.",
            }
        except Exception as exc:
            errors.append(f"shiller_local_cache: {exc}")

    return pd.DataFrame(columns=["date", *VALUATION_COLS]), {
        "source": "none",
        "proxy": False,
        "errors": errors or ["No valuation source available"],
    }


def fetch_proxy_etfs(fetch_online: bool) -> pd.DataFrame:
    if not fetch_online:
        raise RuntimeError("proxy ETF breadth requires --fetch-online")
    frames = []
    errors = []
    for symbol, prefix in (("SPY", "spy"), ("RSP", "rsp")):
        try:
            frames.append(fetch_us_etf_from_akshare(symbol, prefix))
        except Exception as exc:
            errors.append(f"akshare:{symbol}: {exc}")
            try:
                frames.append(fetch_yfinance_ohlcv(symbol, prefix))
            except Exception as yf_exc:
                errors.append(f"yfinance:{symbol}: {yf_exc}")
    if len(frames) != 2:
        raise RuntimeError("; ".join(errors))
    return pd.merge(frames[0], frames[1], on="date", how="inner").sort_values("date").reset_index(drop=True)


def build_proxy_breadth(args: argparse.Namespace, start: date, end: date) -> tuple[pd.DataFrame, dict[str, object]]:
    etf = fetch_proxy_etfs(args.fetch_online)
    df = etf[["date", "spy_close", "rsp_close"]].copy()
    df["equal_weight_ratio"] = df["rsp_close"] / df["spy_close"]
    ratio = df["equal_weight_ratio"]
    rank_50 = ratio.rolling(50, min_periods=25).rank(pct=True)
    rank_200 = ratio.rolling(200, min_periods=80).rank(pct=True)
    df["sp500_above_50dma_pct"] = (rank_50 * 100).clip(0, 100)
    df["sp500_above_200dma_pct"] = (rank_200 * 100).clip(0, 100)
    df["sp500_advance_decline_line"] = ratio.pct_change(fill_method=None).fillna(0).cumsum() * 10000
    df["sp500_new_highs_new_lows"] = (
        (ratio / ratio.rolling(252, min_periods=80).max() - 1)
        - (ratio / ratio.rolling(252, min_periods=80).min() - 1)
    ) * 100
    df = filter_range(df[["date", *BREADTH_COLS]], start, end)
    return df, {
        "source": "proxy_etf_rsp_spy",
        "proxy": True,
        "proxy_fields": BREADTH_COLS,
        "source_symbols": ["RSP", "SPY"],
        "notes": (
            "Proxy breadth derived from RSP/SPY equal-weight relative strength. "
            "It is not true S&P 500 constituent breadth and should be treated as an approximation."
        ),
    }


def load_breadth(args: argparse.Namespace, start: date, end: date) -> tuple[pd.DataFrame, dict[str, object]]:
    if args.breadth_csv:
        df = normalize_sp500_breadth_csv(args.breadth_csv)
        if df is None:
            return pd.DataFrame(columns=["date", *BREADTH_COLS]), {
                "source": "csv",
                "source_path": str(args.breadth_csv),
                "errors": ["CSV missing or empty"],
            }
        return filter_range(df, start, end), {
            "source": "csv",
            "source_path": str(args.breadth_csv),
            "proxy": False,
            "notes": "User-provided S&P 500 breadth CSV normalized by core.data_fetcher.",
        }

    if args.allow_proxy_breadth:
        try:
            return build_proxy_breadth(args, start, end)
        except Exception as exc:
            return pd.DataFrame(columns=["date", *BREADTH_COLS]), {
                "source": "proxy_etf_rsp_spy",
                "proxy": True,
                "errors": [str(exc)],
            }

    return pd.DataFrame(columns=["date", *BREADTH_COLS]), {
        "source": "none",
        "proxy": False,
        "notes": "No reliable local S&P 500 constituent breadth source configured. Use --breadth-csv for true breadth or --allow-proxy-breadth to write marked ETF proxy data.",
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Backfill S&P 500 valuation/breadth CSV inputs")
    parser.add_argument("--start-date", default="2021-01-01")
    parser.add_argument("--end-date", default=date.today().isoformat())
    parser.add_argument("--valuation-csv", default=None, help="Optional real valuation CSV source")
    parser.add_argument("--breadth-csv", default=None, help="Optional real S&P 500 breadth CSV source")
    parser.add_argument("--fetch-online", action="store_true", help="Allow online source refresh/fetch")
    parser.add_argument("--allow-proxy-breadth", action="store_true", help="Allow marked RSP/SPY proxy breadth output")
    parser.add_argument("--valuation-out", default=str(LOCAL_VALUATION_CSV))
    parser.add_argument("--breadth-out", default=str(LOCAL_BREADTH_CSV))
    parser.add_argument("--dry-run", action="store_true", help="Only write metadata, not CSV data")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    start = parse_date(args.start_date)
    end = parse_date(args.end_date)
    if start > end:
        raise SystemExit(f"start date after end date: {start} > {end}")

    print(f"S&P 500 factor backfill range: {start} ~ {end}")
    print(f"online fetch: {args.fetch_online}")

    valuation, valuation_meta = load_valuation(args, start, end)
    for col in VALUATION_COLS:
        if col not in valuation.columns:
            valuation[col] = np.nan
    write_csv_with_metadata(
        valuation,
        Path(args.valuation_out),
        VALUATION_COLS,
        {**valuation_meta, "requested_start_date": start.isoformat(), "requested_end_date": end.isoformat()},
        write_data=not args.dry_run,
    )
    print(f"valuation rows in range: {len(valuation)}")

    breadth, breadth_meta = load_breadth(args, start, end)
    for col in BREADTH_COLS:
        if col not in breadth.columns:
            breadth[col] = np.nan
    write_csv_with_metadata(
        breadth,
        Path(args.breadth_out),
        BREADTH_COLS,
        {**breadth_meta, "requested_start_date": start.isoformat(), "requested_end_date": end.isoformat()},
        write_data=not args.dry_run,
    )
    print(f"breadth rows in range: {len(breadth)}")

    if valuation.empty:
        print("valuation not updated: no rows in requested range from configured source")
    if breadth.empty:
        print("breadth not updated: no rows in requested range from configured source")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
