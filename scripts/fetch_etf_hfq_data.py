"""Fetch research-only HFQ ETF closes for the 27-ETF pool plus 511010."""

from __future__ import annotations

import argparse
import hashlib
import json
import socket
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "data" / "research" / "unified_etf_registry.json"
OUTPUT = ROOT / "data" / "research" / "etf_hfq_2023_2026"
START = "2023-01-03"
END = "2026-11-27"
SAFE_CODE = "511010"


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load_universe(registry_path: Path = REGISTRY) -> list[dict[str, str]]:
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    rows = registry.get("etfs")
    if not isinstance(rows, list):
        raise ValueError("registry is missing the etfs list")
    universe = [
        {"etf_code": str(row["etf_code"]).strip(), "etf_name": str(row["etf_name"])}
        for row in rows
    ]
    codes = [row["etf_code"] for row in universe]
    if len(codes) != 27 or len(set(codes)) != 27:
        raise ValueError("the registry must contain exactly 27 unique ETFs")
    universe.append({"etf_code": SAFE_CODE, "etf_name": "国债ETF"})
    if len(universe) != 28:
        raise ValueError("the research universe must contain exactly 28 ETFs")
    return universe


def normalize_frame(
    raw: pd.DataFrame,
    code: str,
    provider: str,
    *,
    start: str = START,
    end: str = END,
    require_requested_start: bool = True,
) -> pd.DataFrame:
    if raw is None or raw.empty:
        raise ValueError(f"{code}: provider returned an empty table")
    date_column = next(
        (column for column in ("date", "日期") if column in raw.columns), None
    )
    close_column = next(
        (column for column in ("close", "收盘", "收盘价") if column in raw.columns),
        None,
    )
    if date_column is None or close_column is None:
        raise ValueError(
            f"{code}: provider columns lack a date/close pair: {list(raw.columns)}"
        )
    dates = pd.to_datetime(raw[date_column], errors="coerce")
    closes = pd.to_numeric(raw[close_column], errors="coerce")
    if dates.isna().any() or closes.isna().any():
        raise ValueError(f"{code}: provider returned invalid dates or closes")
    frame = pd.DataFrame(
        {"date": dates.dt.normalize(), "close": closes, "etf_code": code}
    )
    frame = frame.loc[frame["date"].between(start, end)].sort_values("date")
    if frame.empty:
        raise ValueError(f"{code}: no observations in the requested range")
    if frame["date"].duplicated().any():
        raise ValueError(f"{code}: duplicate trading dates")
    close_values = frame["close"].to_numpy(dtype=float)
    if (frame["close"] <= 0).any() or not np.isfinite(close_values).all():
        raise ValueError(f"{code}: closes must be finite and positive")
    if require_requested_start and frame["date"].iloc[0].strftime("%Y-%m-%d") != start:
        raise ValueError(f"{code}: missing first requested trading date {start}")
    if frame["date"].iloc[-1].strftime("%Y-%m-%d") != end:
        raise ValueError(f"{code}: missing last requested trading date {end}")
    frame.attrs["provider"] = provider
    return frame.reset_index(drop=True)


def fetch_akshare_em(
    code: str,
    *,
    start: str = START,
    end: str = END,
    require_requested_start: bool = True,
) -> pd.DataFrame:
    import akshare as ak

    raw = ak.fund_etf_hist_em(
        symbol=code,
        period="daily",
        start_date=start.replace("-", ""),
        end_date=end.replace("-", ""),
        adjust="hfq",
    )
    return normalize_frame(
        raw,
        code,
        "akshare.fund_etf_hist_em:hfq",
        start=start,
        end=end,
        require_requested_start=require_requested_start,
    )


def fetch_akshare_tx(
    code: str,
    *,
    start: str = START,
    end: str = END,
    require_requested_start: bool = True,
) -> pd.DataFrame:
    import akshare as ak

    exchange = "sh" if code.startswith(("5", "6", "9")) else "sz"
    raw = ak.stock_zh_a_hist_tx(
        symbol=f"{exchange}{code}",
        start_date=start.replace("-", ""),
        end_date=end.replace("-", ""),
        adjust="hfq",
        timeout=15,
    )
    return normalize_frame(
        raw,
        code,
        "akshare.stock_zh_a_hist_tx:hfq",
        start=start,
        end=end,
        require_requested_start=require_requested_start,
    )


def fetch_akshare(
    code: str,
    *,
    start: str = START,
    end: str = END,
    require_requested_start: bool = True,
) -> pd.DataFrame:
    errors: list[str] = []
    for fetcher in (fetch_akshare_em, fetch_akshare_tx):
        try:
            return fetcher(
                code,
                start=start,
                end=end,
                require_requested_start=require_requested_start,
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{fetcher.__name__}: {type(exc).__name__}: {exc}")
            time.sleep(0.5)
    raise RuntimeError(f"{code}: AKShare HFQ fetch failed: {'; '.join(errors)}")


def fetch_baostock(
    code: str,
    *,
    start: str = START,
    end: str = END,
    require_requested_start: bool = True,
) -> pd.DataFrame:
    import baostock as bs

    exchange = "sh" if code.startswith(("5", "6", "9")) else "sz"
    previous_timeout = socket.gettimeout()
    socket.setdefaulttimeout(8)
    try:
        login = bs.login()
        if login.error_code != "0":
            raise RuntimeError(f"Baostock login failed: {login.error_msg}")
        result = bs.query_history_k_data_plus(
            f"{exchange}.{code}",
            "date,code,close",
            start_date=start,
            end_date=end,
            frequency="d",
            adjustflag="1",
        )
        if result.error_code != "0":
            raise RuntimeError(f"{code}: Baostock query failed: {result.error_msg}")
        rows: list[list[str]] = []
        while result.next():
            rows.append(result.get_row_data())
        raw = pd.DataFrame(rows, columns=result.fields)
        return normalize_frame(
            raw,
            code,
            "baostock.query_history_k_data_plus:hfq",
            start=start,
            end=end,
            require_requested_start=require_requested_start,
        )
    finally:
        bs.logout()
        socket.setdefaulttimeout(previous_timeout)


def fetch_one(
    code: str,
    provider: str,
    *,
    start: str = START,
    end: str = END,
    require_requested_start: bool = True,
) -> pd.DataFrame:
    if provider == "baostock":
        return fetch_baostock(
            code,
            start=start,
            end=end,
            require_requested_start=require_requested_start,
        )
    if provider == "akshare":
        return fetch_akshare(
            code,
            start=start,
            end=end,
            require_requested_start=require_requested_start,
        )
    try:
        return fetch_akshare(
            code,
            start=start,
            end=end,
            require_requested_start=require_requested_start,
        )
    except RuntimeError as exc:
        print(f"  AKShare fallback for {code}: {exc}", flush=True)
        return fetch_baostock(
            code,
            start=start,
            end=end,
            require_requested_start=require_requested_start,
        )


def write_csv(frame: pd.DataFrame, path: Path) -> None:
    frame.to_csv(path, index=False, lineterminator="\n")


def build_check(
    universe: list[dict[str, str]],
    frames: dict[str, pd.DataFrame],
    failures: list[dict[str, str]],
    safe_dates: pd.DatetimeIndex,
    files: dict[str, Path],
    *,
    start: str,
    end: str,
    full_calendar: bool,
) -> dict[str, Any]:
    assets: list[dict[str, Any]] = []
    missing_codes = [
        row["etf_code"] for row in universe if row["etf_code"] not in frames
    ]
    for row in universe:
        code = row["etf_code"]
        frame = frames.get(code)
        if frame is None:
            continue
        dates = pd.DatetimeIndex(frame["date"])
        assets.append(
            {
                "etf_code": code,
                "etf_name": row["etf_name"],
                "provider": frame.attrs.get("provider"),
                "start_date": str(dates[0].date()),
                "end_date": str(dates[-1].date()),
                "trading_days": len(frame),
                "aligned_with_511010": bool(dates.equals(safe_dates)),
                "empty": frame.empty,
                "nan_closes": int(frame["close"].isna().sum()),
                "negative_closes": int((frame["close"] < 0).sum()),
                "nonpositive_closes": int((frame["close"] <= 0).sum()),
                "file": str(files[code].relative_to(ROOT)) if code in files else None,
                "file_sha256": sha256(files[code]) if code in files else None,
            }
        )
    aligned = sum(item["aligned_with_511010"] for item in assets)
    return {
        "schema": "etf-hfq-data-check-v1",
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "provider": "AKShare Eastmoney/Tencent with Baostock fallback",
        "adjust": "hfq",
        "price_field": "close",
        "start": start,
        "end": end,
        "calendar_policy": (
            "all assets exactly aligned with 511010"
            if full_calendar
            else "ragged before listing; every observation must be on a 511010 date"
        ),
        "requested_count": len(universe),
        "success_count": len(frames),
        "aligned_count": aligned,
        "complete": not failures and len(frames) == len(universe),
        "date_aligned": aligned == len(universe),
        "checks": {
            "empty_tables": [item["etf_code"] for item in assets if item["empty"]],
            "nan_close_codes": [
                item["etf_code"] for item in assets if item["nan_closes"] > 0
            ],
            "nonpositive_close_codes": [
                item["etf_code"] for item in assets if item["nonpositive_closes"] > 0
            ],
            "calendar_mismatch_codes": [
                item["etf_code"] for item in assets if not item["aligned_with_511010"]
            ],
            "missing_codes": missing_codes,
            "failures": failures,
        },
        "assets": assets,
    }


def run(
    *,
    registry_path: Path = REGISTRY,
    output_dir: Path = OUTPUT,
    provider: str = "auto",
    sleep_seconds: float = 0.15,
    force: bool = False,
    start: str = START,
    end: str = END,
    full_calendar: bool = True,
) -> dict[str, Any]:
    check_path = output_dir / "data_check.json"
    if check_path.exists() and not force:
        raise FileExistsError(f"refusing to overwrite completed data set: {check_path}")
    universe = load_universe(registry_path)
    frames: dict[str, pd.DataFrame] = {}
    failures: list[dict[str, str]] = []
    for index, row in enumerate(universe, start=1):
        code = row["etf_code"]
        print(f"[{index:02d}/{len(universe)}] {code} {row['etf_name']}", flush=True)
        try:
            frames[code] = fetch_one(
                code,
                provider,
                start=start,
                end=end,
                require_requested_start=full_calendar or code == SAFE_CODE,
            )
            print(f"  rows={len(frames[code])}", flush=True)
        except Exception as exc:  # noqa: BLE001
            failures.append({"etf_code": code, "error": str(exc)})
            print(f"  FAILED: {exc}", flush=True)
        if index < len(universe) and sleep_seconds > 0:
            time.sleep(sleep_seconds)

    safe_frame = frames.get(SAFE_CODE)
    if safe_frame is not None:
        safe_dates = pd.DatetimeIndex(safe_frame["date"])
        for code, frame in frames.items():
            dates = pd.DatetimeIndex(frame["date"])
            if full_calendar and not dates.equals(safe_dates):
                failures.append(
                    {
                        "etf_code": code,
                        "error": "trading dates do not exactly align with 511010",
                    }
                )
            elif not full_calendar:
                extra_dates = dates.difference(safe_dates)
                if len(extra_dates):
                    failures.append(
                        {
                            "etf_code": code,
                            "error": (
                                "trading dates are not a subset of 511010: "
                                f"{[str(date.date()) for date in extra_dates[:3]]}"
                            ),
                        }
                    )
                if len(dates) == 0 or dates[-1] != safe_dates[-1]:
                    failures.append(
                        {
                            "etf_code": code,
                            "error": "trading history does not reach the requested end date",
                        }
                    )
    else:
        safe_dates = pd.DatetimeIndex([])

    output_dir.mkdir(parents=True, exist_ok=True)
    files: dict[str, Path] = {}
    for code, frame in frames.items():
        path = output_dir / f"{code}.csv"
        write_csv(frame, path)
        files[code] = path
    if frames:
        columns = [row["etf_code"] for row in universe if row["etf_code"] in frames]
        wide = pd.concat(
            [frames[code].set_index("date")["close"].rename(code) for code in columns],
            axis=1,
        ).sort_index()
        wide.index.name = "date"
        wide.to_csv(
            output_dir / "etf_hfq_close.csv",
            lineterminator="\n",
        )
        files["panel"] = output_dir / "etf_hfq_close.csv"

    check = build_check(
        universe,
        frames,
        failures,
        safe_dates,
        files,
        start=start,
        end=end,
        full_calendar=full_calendar,
    )
    check_path.write_text(
        json.dumps(check, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    if not check["complete"] or (full_calendar and not check["date_aligned"]):
        raise RuntimeError(
            f"HFQ coverage incomplete: success={check['success_count']}/"
            f"{check['requested_count']} aligned={check['aligned_count']}/"
            f"{check['requested_count']}; see {check_path}"
        )
    return check


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, default=REGISTRY)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument(
        "--provider", choices=("auto", "akshare", "baostock"), default="auto"
    )
    parser.add_argument("--sleep-seconds", type=float, default=0.15)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--start", default=START)
    parser.add_argument("--end", default=END)
    parser.add_argument(
        "--allow-ragged-listings",
        action="store_true",
        help="allow assets to begin after --start when they listed later",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    check = run(
        registry_path=args.registry,
        output_dir=args.output_dir,
        provider=args.provider,
        sleep_seconds=args.sleep_seconds,
        force=args.force,
        start=args.start,
        end=args.end,
        full_calendar=not args.allow_ragged_listings,
    )
    print(
        json.dumps(
            {
                "complete": check["complete"],
                "date_aligned": check["date_aligned"],
                "success_count": check["success_count"],
                "trading_days": check["assets"][0]["trading_days"]
                if check["assets"]
                else 0,
                "output_dir": str(args.output_dir),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
