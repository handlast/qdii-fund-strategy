"""Build an exploratory A-share panel from BaoStock unadjusted daily bars."""

from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Iterable
from contextlib import contextmanager
from datetime import timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from functools import partial
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import shutil
import socket
import tempfile
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from core.backtest.replay import sha256_file


CN = timezone(timedelta(hours=8))
ROOT = Path("data/cn_equity_panel")
START = "2018-01-01"
END = "2026-12-01"
DECISION_HOUR = 16
RAW_FIELDS = "date,code,open,high,low,close,preclose,volume,amount,adjustflag,turn,tradestatus,isST"
BASIC_FIELDS = {"code", "code_name", "type", "ipoDate", "outDate"}
PRICES = ("open", "high", "low", "close", "preclose")
FLAGS = (
    "is_limit_up",
    "is_limit_down",
    "is_one_word_up",
    "is_one_word_down",
    "is_open_limit_up",
    "is_open_limit_down",
)
CHINEXT_TRANSITION = pd.Timestamp("2020-08-24")
MAIN_REGISTRATION = pd.Timestamp("2023-04-10")
MAIN_ST_TRANSITION = pd.Timestamp("2026-07-06")
BSE_OPEN = pd.Timestamp("2021-11-15")
BSE_CODE_SWITCH = pd.Timestamp("2025-10-09")
CHINEXT_GRANDFATHERED = frozenset({"sz.300090", "sz.300156", "sz.300216"})


class SourceEvidenceError(RuntimeError):
    """The provider returned insufficient coverage or an unsuccessful response."""


@contextmanager
def atomic_path(destination: Path):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=destination.parent, prefix=".writing-", delete=False
    ) as handle:
        temporary = Path(handle.name)
    try:
        yield temporary
        with temporary.open("rb+") as handle:
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def write_json(path: Path, payload: dict) -> None:
    with atomic_path(path) as temporary:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
            encoding="utf-8",
        )


def write_parquet(path: Path, table: pd.DataFrame | pa.Table) -> None:
    if isinstance(table, pd.DataFrame):
        table = pa.Table.from_pandas(table, preserve_index=False)
    with atomic_path(path) as temporary:
        pq.write_table(table, temporary, compression="zstd")


def board(ticker: str) -> str | None:
    if re.fullmatch(r"bj\.(?:(?:43|8\d)\d{4}|920\d{3})", ticker):
        return "bse"
    if re.fullmatch(r"sh\.688\d{3}", ticker):
        return "star"
    if re.fullmatch(r"sz\.30[01]\d{3}", ticker):
        return "chinext"
    if re.fullmatch(r"(?:sh\.60[0135]|sz\.00[0123])\d{3}", ticker):
        return "main"
    return None


def limit_prices(preclose: float, percent: int) -> tuple[float, float]:
    reference = Decimal(str(preclose))
    tick = Decimal("0.01")
    base = reference.quantize(tick, rounding=ROUND_HALF_UP)
    rate = Decimal(percent) / Decimal(100)
    up = (reference * (1 + rate)).quantize(tick, rounding=ROUND_HALF_UP)
    down = (reference * (1 - rate)).quantize(tick, rounding=ROUND_HALF_UP)
    return float(max(up, base + tick)), float(max(tick, min(down, base - tick)))


def limit_labels(
    frame: pd.DataFrame, ticker: str, listed: pd.Timestamp
) -> pd.DataFrame:
    segment = board(ticker)
    if segment is None:
        raise ValueError(f"unsupported stock code: {ticker}")
    dates = frame["trade_date"]
    unknown = (
        frame["is_suspended"].isna()
        | frame["raw_preclose"].isna()
        | frame["raw_preclose"].le(0)
    )
    legacy_first = frame["list_days"].eq(1)
    if segment == "bse":
        rate = pd.Series(30, index=frame.index)
        unknown |= dates.lt(BSE_OPEN)
        unrestricted = legacy_first & (listed > BSE_OPEN)
    elif segment == "star":
        rate = pd.Series(20, index=frame.index)
        unrestricted = frame["list_days"].le(5)
    else:
        high_band = (
            dates.ge(CHINEXT_TRANSITION)
            if segment == "chinext"
            else pd.Series(False, index=frame.index)
        )
        grandfathered = dates.ge(CHINEXT_TRANSITION) & (ticker in CHINEXT_GRANDFATHERED)
        high_band &= ~grandfathered
        st_band = ~high_band & dates.lt(MAIN_ST_TRANSITION)
        st_band &= ~grandfathered
        known_st = frame["is_st"].eq(True).fillna(False)
        rate = pd.Series(
            np.where(high_band, 20, np.where(st_band & known_st, 5, 10)),
            index=frame.index,
        )
        unknown |= st_band & frame["is_st"].isna()
        reform = CHINEXT_TRANSITION if segment == "chinext" else MAIN_REGISTRATION
        unrestricted = frame["list_days"].le(5) & (listed >= reform)
        unknown |= legacy_first & ~unrestricted

    prices = [
        (np.nan, np.nan) if bad or none else limit_prices(close, int(pct))
        for close, pct, bad, none in zip(
            frame["raw_preclose"], rate, unknown, unrestricted, strict=True
        )
    ]
    up, down = np.asarray(prices, dtype=float).T
    exception = frame["raw_high"].gt(up) | frame["raw_low"].lt(down)
    unknown |= exception & ~frame["is_suspended"].fillna(True)
    state = np.select(
        [unknown.to_numpy(dtype=bool), unrestricted.to_numpy(dtype=bool)],
        ["unknown", "unrestricted"],
        default="standard",
    )
    frame["limit_state"] = state
    frame["upper_limit"] = np.where(unknown, np.nan, up)
    frame["lower_limit"] = np.where(unknown, np.nan, down)
    can_trade = ~frame["is_suspended"].fillna(True)
    up_close = frame["raw_close"].eq(up) & can_trade
    down_close = frame["raw_close"].eq(down) & can_trade
    flat = frame["raw_open"].eq(frame["raw_high"]) & frame["raw_open"].eq(
        frame["raw_low"]
    )
    flag_values = (
        up_close,
        down_close,
        up_close & flat,
        down_close & flat,
        frame["raw_open"].eq(up) & can_trade,
        frame["raw_open"].eq(down) & can_trade,
    )
    for name, values in zip(FLAGS, flag_values, strict=True):
        frame[name] = values.astype("boolean").mask(unknown)
    return frame


def normalize_history(
    raw: pd.DataFrame,
    ticker: str,
    listed: pd.Timestamp,
    calendar: pd.DatetimeIndex,
    start: str | None = None,
) -> pd.DataFrame:
    if raw.empty or set(raw.columns) != set(RAW_FIELDS.split(",")):
        raise SourceEvidenceError(f"{ticker}: empty history or missing daily fields")
    if not raw["code"].eq(ticker).all() or not raw["adjustflag"].eq("3").all():
        raise SourceEvidenceError(
            f"{ticker}: returned code or adjustment basis differs"
        )
    frame = (
        raw.rename(
            columns={
                "date": "trade_date",
                "code": "ticker",
                **{k: f"raw_{k}" for k in PRICES},
            }
        )
        .sort_values("trade_date", kind="stable")
        .reset_index(drop=True)
    )
    frame["trade_date"] = pd.to_datetime(frame["trade_date"], format="%Y-%m-%d")
    dates = frame["trade_date"]
    sessions = calendar.get_indexer(dates)
    first_session = int(calendar.searchsorted(listed))
    required_start = first_session
    if start is not None:
        required_start = max(
            required_start, int(calendar.searchsorted(pd.Timestamp(start)))
        )
    if dates.duplicated().any() or (sessions < first_session).any():
        raise SourceEvidenceError(f"{ticker}: duplicate or out-of-lifetime market date")
    if sessions[0] > required_start or (np.diff(sessions) != 1).any():
        raise SourceEvidenceError(
            f"{ticker}: missing session from IPO or internal daily history"
        )
    frame["list_days"] = (sessions - first_session + 1).astype("int32")
    for col in ["volume", "amount", "turn", *(f"raw_{k}" for k in PRICES)]:
        frame[col] = pd.to_numeric(
            frame[col].replace("", np.nan), errors="raise"
        ).astype("float64")
    frame["is_st"] = frame.pop("isST").map({"0": False, "1": True}).astype("boolean")
    status = frame.pop("tradestatus").map({"0": True, "1": False}).astype("boolean")
    frame["is_suspended"] = status | frame["volume"].eq(0)
    traded = frame["is_suspended"].eq(False).fillna(False)
    prices = frame[[f"raw_{k}" for k in PRICES if k != "preclose"]]
    if (~np.isfinite(prices[traded]) | prices[traded].le(0)).any().any():
        raise SourceEvidenceError(
            f"{ticker}: invalid unadjusted price on a trading day"
        )
    previous_close = frame.loc[traded, "raw_close"].shift()
    reference = frame.loc[traded, "raw_preclose"]
    if (~np.isfinite(reference.iloc[1:]) | reference.iloc[1:].le(0)).any():
        raise SourceEvidenceError(
            f"{ticker}: missing or invalid tradable ex-date reference price"
        )
    steps = previous_close.div(reference)
    if len(steps):
        steps.iloc[0] = 1.0
    # Use the ex-date reference published in the daily bar. Empty/suspended
    # rows cannot supply a new executable return or a corporate-action link.
    frame["adj_factor"] = steps.cumprod().reindex(frame.index).ffill()
    estimate = frame["raw_close"] * frame["volume"] / (frame["turn"] / 100)
    cap = estimate.where(traded & frame["turn"].gt(0))
    frame["float_mkt_cap"] = cap.where(
        ~frame["is_suspended"].fillna(False), cap.ffill()
    )
    frame["available_at"] = dates.dt.tz_localize(CN) + pd.Timedelta(hours=DECISION_HOUR)
    frame = frame.drop(columns="adjustflag")
    return limit_labels(frame, ticker, listed)


class _FiniteSocket(socket.socket):
    def __init__(self, *args, proxy: tuple[str, int] | None = None, **kwargs):
        super().__init__(*args, **kwargs)
        self._http_proxy = proxy
        self.settimeout(60)

    def connect(self, address):
        if self._http_proxy is None:
            return super().connect(address)
        super().connect(self._http_proxy)
        host, port = address
        request = (
            f"CONNECT {host}:{port} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Proxy-Connection: keep-alive\r\n\r\n"
        ).encode("ascii")
        self.sendall(request)
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = super().recv(4096)
            if not chunk:
                raise ConnectionError("HTTP proxy closed during CONNECT")
            response += chunk
        status_line = response.split(b"\r\n", 1)[0]
        if b" 200 " not in status_line:
            raise ConnectionError(
                f"HTTP proxy CONNECT failed: {status_line.decode('ascii', 'replace')}"
            )

    def recv(self, *args, **kwargs):
        data = super().recv(*args, **kwargs)
        if not data:
            raise ConnectionError(
                "BaoStock peer closed before sending a complete reply"
            )
        return data


def _proxy_address(value: str | None) -> tuple[str, int] | None:
    if not value:
        return None
    parsed = urlsplit(value if "://" in value else f"http://{value}")
    if parsed.scheme != "http" or not parsed.hostname:
        raise ValueError(
            "BaoStock proxy must be an HTTP URL, for example http://127.0.0.1:7897"
        )
    if parsed.username or parsed.password:
        raise ValueError("authenticated BaoStock proxy URLs are not supported")
    port = parsed.port or 80
    return parsed.hostname, port


@contextmanager
def source_session(proxy_url: str | None = None):
    import baostock as source
    from baostock.common import contants
    from baostock.util import socketutil

    # The synchronous SDK can loop on a socket EOF. Bound only its own sockets.
    original = socketutil.socket
    original_page_count = contants.BAOSTOCK_PER_PAGE_COUNT
    proxy = _proxy_address(proxy_url)
    contants.BAOSTOCK_PER_PAGE_COUNT = 20_000
    socketutil.socket = SimpleNamespace(
        socket=partial(_FiniteSocket, proxy=proxy),
        AF_INET=socket.AF_INET,
        SOCK_STREAM=socket.SOCK_STREAM,
    )
    logged_in = False
    try:
        result = source.login()
        if result.error_code != "0":
            raise SourceEvidenceError(
                f"BaoStock login: {result.error_code} {result.error_msg}"
            )
        logged_in = True
        yield source
    finally:
        try:
            if logged_in:
                source.logout()
        finally:
            socketutil.socket = original
            contants.BAOSTOCK_PER_PAGE_COUNT = original_page_count


def _read_records(result, label: str, fields: set[str]) -> pd.DataFrame:
    from baostock.common.contants import BAOSTOCK_PER_PAGE_COUNT

    if result.error_code == "0":
        # Read through the SDK iterator. get_data() uses pandas.DataFrame.append
        # for paginated responses, which breaks on pandas 2.
        rows = []
        while result.error_code == "0" and result.next():
            rows.append(result.get_row_data())
        if result.error_code == "0" and len(result.data) == BAOSTOCK_PER_PAGE_COUNT:
            # next() can swallow receive errors without advancing the last page.
            raise SourceEvidenceError(f"{label}: BaoStock did not finish paging")
        if result.error_code == "0" and fields <= set(result.fields):
            return pd.DataFrame(rows, columns=result.fields)
    raise SourceEvidenceError(
        f"{label}: {result.error_code} {result.error_msg}, expected {sorted(fields)}"
    )


def records(
    result,
    label: str,
    fields: set[str],
    *,
    source=None,
    request=None,
) -> pd.DataFrame:
    last_error = None
    for attempt in range(3):
        try:
            return _read_records(result, label, fields)
        except SourceEvidenceError as exc:
            last_error = exc
            if request is None or source is None or attempt == 2:
                break
            time.sleep(2**attempt)
            login = source.login()
            if login.error_code != "0":
                raise SourceEvidenceError(
                    f"{label}: reconnect login {login.error_code} {login.error_msg}"
                ) from exc
            print(
                f"retrying {label} after transient disconnect ({attempt + 1}/3)",
                flush=True,
            )
            result = request()
    raise last_error


def query_history(source, ticker: str, start: str, end: str) -> pd.DataFrame:
    def request():
        return source.query_history_k_data_plus(
            ticker, RAW_FIELDS, start, end, frequency="d", adjustflag="3"
        )

    return records(
        request(),
        f"{ticker} {start} to {end}",
        set(RAW_FIELDS.split(",")),
        source=source,
        request=request,
    )


def _cached_target_reached(path: Path, ticker: str, target: str) -> bool:
    try:
        frame = pd.read_parquet(path)
    except (OSError, ValueError):
        return False
    if frame.empty or not set(RAW_FIELDS.split(",")).issubset(frame.columns):
        return False
    if not frame["code"].eq(ticker).all() or not frame["adjustflag"].eq("3").all():
        return False
    return pd.to_datetime(frame["date"]).max() >= pd.Timestamp(target)


def prefetch_histories(
    tasks: list[dict],
    source,
    *,
    refresh: bool = False,
) -> None:
    missing = [
        task
        for task in tasks
        if refresh
        or not Path(task["path"]).is_file()
        or not _cached_target_reached(
            Path(task["path"]),
            task["ticker"],
            task["target_last_session"],
        )
    ]
    step = max(1, len(tasks) // 20)
    completed = len(tasks) - len(missing)
    for task in missing:
        path = Path(task["path"])
        existing = None
        query_start = task["query_start"]
        if path.is_file() and not refresh:
            try:
                existing = pd.read_parquet(path)
            except (OSError, ValueError):
                existing = None
        if existing is not None and not existing.empty:
            last_date = pd.to_datetime(existing["date"]).max()
            query_start = (last_date + pd.Timedelta(days=1)).date().isoformat()
        frame = query_history(
            source,
            task["ticker"],
            query_start,
            task["end"],
        )
        if frame.empty:
            raise SourceEvidenceError(f"{task['ticker']}: empty source history")
        if existing is not None and not existing.empty:
            frame = (
                pd.concat([existing, frame], ignore_index=True)
                .drop_duplicates(["code", "date"], keep="last")
                .sort_values("date", kind="stable")
            )
        write_parquet(path, frame)
        completed += 1
        if completed == len(tasks) or completed % step == 0:
            print(f"history cache {completed}/{len(tasks)}", flush=True)


def cached_parquet(path: Path, query) -> pd.DataFrame:
    if path.is_file():
        return pd.read_parquet(path)
    frame = query()
    if frame.empty:
        raise SourceEvidenceError(f"empty source result for {path.name}")
    write_parquet(path, frame)
    return frame


def exchange_calendar(source, cache: Path, end: str) -> pd.DatetimeIndex:
    calendar_data = cached_parquet(
        cache,
        lambda: records(
            source.query_trade_dates("1990-12-19", end),
            "calendar",
            {"calendar_date", "is_trading_day"},
            source=source,
            request=lambda: source.query_trade_dates("1990-12-19", end),
        ),
    )
    calendar = pd.DatetimeIndex(
        pd.to_datetime(
            calendar_data.loc[calendar_data["is_trading_day"].eq("1"), "calendar_date"]
        )
    ).sort_values()
    if (
        calendar.has_duplicates
        or len(calendar) == 0
        or (pd.Timestamp(end) - calendar[-1]).days > 10
    ):
        raise SourceEvidenceError("empty, duplicate or stale exchange calendar")
    return calendar


def discover(
    source, cache: Path, start: str, end: str
) -> tuple[pd.DataFrame, pd.DatetimeIndex, dict]:
    calendar = exchange_calendar(source, cache / "exchange_calendar.parquet", end)
    active = calendar[(calendar >= start) & (calendar <= end)]
    if len(active) == 0:
        raise SourceEvidenceError("no sessions in requested scope")
    snapshots = pd.Series(
        sorted(
            {
                active[0],
                active[-1],
                *pd.Series(active).groupby(active.year).max().tolist(),
            }
        )
    )
    seen: dict[str, list[str]] = {}
    snapshot_counts = {}
    for n, day in enumerate(snapshots.dt.strftime("%Y-%m-%d"), 1):
        entries = cached_parquet(
            cache / "universe" / f"{day}.parquet",
            lambda: records(
                source.query_all_stock(day),
                f"universe {day}",
                {"code", "tradeStatus"},
                source=source,
                request=lambda: source.query_all_stock(day),
            ),
        )
        codes = sorted({value for value in entries["code"] if board(value) is not None})
        if not codes:
            raise SourceEvidenceError(f"universe {day}: no recognized A-shares")
        snapshot_counts[day] = len(codes)
        for ticker in codes:
            seen.setdefault(ticker, []).append(day)
        if n == 1 or n % 12 == 0:
            print(
                f"checked {n}/{len(snapshots)} historical membership snapshots",
                flush=True,
            )
    basic = cached_parquet(
        cache / "stock_basic.parquet",
        lambda: records(
            source.query_stock_basic(),
            "stock_basic",
            BASIC_FIELDS,
            source=source,
            request=lambda: source.query_stock_basic(),
        ),
    )
    basic = basic.loc[basic["type"].eq("1") & basic["code"].map(board).notna()].copy()
    basic = basic[["code", "code_name", "ipoDate", "outDate"]].drop_duplicates()
    if basic["code"].duplicated().any():
        raise SourceEvidenceError(
            "conflicting listing lifetimes for the same stock code"
        )
    basic["ipo_date"] = pd.to_datetime(
        basic.pop("ipoDate").replace("", None), errors="raise"
    )
    basic["out_date"] = pd.to_datetime(
        basic.pop("outDate").replace("", None), errors="raise"
    )
    basic = basic.loc[
        basic["ipo_date"].le(end)
        & (basic["out_date"].isna() | basic["out_date"].ge(start))
    ]
    basic = (
        basic.rename(columns={"code": "ticker"})
        .sort_values("ticker")
        .reset_index(drop=True)
    )
    without_lifetime = sorted(set(seen) - set(basic["ticker"]))
    if without_lifetime:
        raise SourceEvidenceError(
            f"monthly membership lacks listing dates: {without_lifetime[:10]}"
        )
    basic["board"] = basic["ticker"].map(board)
    basic["first_snapshot"] = pd.to_datetime(
        basic["ticker"].map(lambda x: min(seen.get(x, []), default=None))
    )
    basic["last_snapshot"] = pd.to_datetime(
        basic["ticker"].map(lambda x: max(seen.get(x, []), default=None))
    )
    basic["delisted_in_window"] = basic["out_date"].between(start, end)
    diagnostics = {
        "snapshot_counts": snapshot_counts,
        "basic_only_tickers": int(basic["first_snapshot"].isna().sum()),
        "probe_snapshot_policy": "annual_plus_endpoints",
        "baostock_market_coverage": ["sh", "sz"],
        "baostock_bse_supported": False,
    }
    return basic, calendar, diagnostics


def sample_universe(
    universe: pd.DataFrame, size: int, *, require_bse: bool
) -> pd.DataFrame:
    if size < 60:
        raise ValueError("mixed sample requires at least 60 tickers")
    rng = np.random.default_rng(20261202)
    shuffled = universe.iloc[rng.permutation(len(universe))]
    delisted = shuffled[shuffled["delisted_in_window"]]
    if len(delisted) < 20:
        raise SourceEvidenceError(
            "historical source has fewer than 20 delisted candidates"
        )
    current_st = shuffled[
        shuffled["code_name"].fillna("").str.contains("ST", case=False)
    ]
    if len(current_st) < 20:
        raise SourceEvidenceError("historical source has fewer than 20 ST candidates")
    quotas = {
        "main": 12,
        "star": 12,
        "chinext": 12,
        **({"bse": 12} if require_bse else {}),
    }
    if any(shuffled["board"].eq(name).sum() < count for name, count in quotas.items()):
        raise SourceEvidenceError(
            "historical source cannot supply the mixed board sample"
        )
    prioritized = pd.concat(
        [
            delisted.head(20),
            current_st.head(20),
            *(
                shuffled[shuffled["board"].eq(name)].head(count)
                for name, count in quotas.items()
            ),
            shuffled,
        ]
    )
    selection = prioritized.drop_duplicates("ticker").head(size).sort_values("ticker")
    if len(selection) != size:
        raise SourceEvidenceError(
            f"only {len(selection)} eligible source candidates for {size} tickers"
        )
    return selection


def publish_panel(
    out: Path,
    universe: pd.DataFrame,
    calendar: pd.DatetimeIndex,
    histories: Iterable[tuple[str, pd.DataFrame]],
    *,
    start: str,
    end: str,
    metadata: dict,
) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    counts: Counter = Counter()
    missing: Counter = Counter()
    evidence = {}
    files = {}
    with tempfile.TemporaryDirectory(dir=out, prefix=".panel-") as work:
        writers: dict[int, pq.ParquetWriter] = {}
        try:
            for ticker, frame in histories:
                frame = frame[frame["trade_date"].between(start, end)].copy()
                if frame.empty:
                    raise SourceEvidenceError(
                        f"{ticker}: no bars in requested coverage"
                    )
                counts["rows"] += len(frame)
                counts["historical_st_tickers"] += int(
                    frame["is_st"].fillna(False).any()
                )
                counts["suspended_rows"] += int(
                    frame["is_suspended"].fillna(False).sum()
                )
                counts["unknown_limit_rows"] += int(
                    frame["limit_state"].eq("unknown").sum()
                )
                missing.update(
                    {col: int(n) for col, n in frame.isna().sum().items() if n}
                )
                evidence[ticker] = (
                    frame["trade_date"].min(),
                    frame["trade_date"].max(),
                )
                for year, part in frame.groupby(frame["trade_date"].dt.year, sort=True):
                    part["trade_date"] = part["trade_date"].dt.date
                    table = pa.Table.from_pandas(part, preserve_index=False)
                    if year not in writers:
                        writers[year] = pq.ParquetWriter(
                            Path(work) / f"{year}.parquet",
                            table.schema,
                            compression="zstd",
                        )
                    writers[year].write_table(table)
        finally:
            for writer in writers.values():
                writer.close()
        if set(evidence) != set(universe["ticker"]) or not writers:
            raise SourceEvidenceError(
                "published history does not cover the selected universe"
            )
        if (
            metadata["scope"] in {"mixed_smoke", "shsz_diagnostic"}
            and counts["historical_st_tickers"] < 20
        ):
            raise SourceEvidenceError(
                "price smoke has fewer than 20 observed historical ST stocks"
            )
        for year in sorted(writers):
            relative = f"panel_daily/year={year}.parquet"
            table = (
                pq.ParquetFile(Path(work) / f"{year}.parquet")
                .read()
                .sort_by([("trade_date", "ascending"), ("ticker", "ascending")])
            )
            write_parquet(out / relative, table)
            files[relative] = {
                "rows": table.num_rows,
                "sha256": sha256_file(out / relative),
            }

    universe = universe.copy()
    for slot, name in enumerate(("first_bar_date", "last_bar_date")):
        universe[name] = universe["ticker"].map(lambda ticker: evidence[ticker][slot])
    write_parquet(out / "stock_universe.parquet", universe)
    manifest = {
        **metadata,
        "schema_version": 1,
        "start": start,
        "end": end,
        "calendar": calendar[(calendar >= start) & (calendar <= end)]
        .strftime("%Y-%m-%d")
        .tolist(),
        "availability": {
            "timezone": "+08:00",
            "hour": DECISION_HOUR,
            "historic_release_log": "unverified",
        },
        "adjustment": "listing_to_date_traded_close_over_exchange_reference_preclose",
        "float_mkt_cap": "estimate_from_rounded_turn_percent; past_value_on_suspension_only",
        "ticker_count": len(universe),
        "delisted_count": int(universe["delisted_in_window"].sum()),
        "board_counts": universe["board"].value_counts().to_dict(),
        "observations": dict(counts),
        "missing_by_column": dict(missing),
        "stock_universe_sha256": sha256_file(out / "stock_universe.parquet"),
        "shards": files,
    }
    write_json(out / "manifest_panel.json", manifest)
    expected = set(files)
    stale = [
        path
        for path in (out / "panel_daily").glob("year=*.parquet")
        if str(path.relative_to(out)).replace("\\", "/") not in expected
    ]
    if stale:
        stamp = f"{pd.Timestamp.now():%Y%m%d-%H%M%S}-{time.time_ns() % 1_000_000}"
        trash = out / "cache_trash" / f"stale-shards-{stamp}"
        trash.mkdir(parents=True, exist_ok=False)
        for path in stale:
            shutil.move(str(path), str(trash / path.name))
    return manifest


def cache_directory(root: Path, start: str, end: str) -> Path:
    source_version = version("baostock")
    current = root / "raw_cache" / f"baostock-{source_version}_{start}"
    if current.exists():
        return current
    legacy = sorted(
        (
            path
            for path in (root / "raw_cache").glob(
                f"baostock-{source_version}_{start}_*"
            )
            if path.is_dir()
        ),
        key=lambda path: len(list((path / "bars").glob("*.parquet"))),
        reverse=True,
    )
    if not legacy:
        return current
    try:
        os.replace(legacy[0], current)
        return current
    except OSError:
        return legacy[0]


def build(
    root: Path,
    *,
    start: str,
    end: str,
    scope: str,
    proxy_url: str | None = None,
    refresh_raw: bool = False,
) -> Path:
    start, end = (
        pd.Timestamp(start).date().isoformat(),
        pd.Timestamp(end).date().isoformat(),
    )
    if start > end:
        raise ValueError("start date must be on or before end date")
    all_market = scope != "shsz_diagnostic"
    if scope == "full":
        panel_path = root / "smoke" / "manifest_panel.json"
        result_path = root / "smoke" / "exploratory_results" / "result.json"
        if not panel_path.is_file() or not result_path.is_file():
            raise SourceEvidenceError(
                "full pull requires both mixed smoke and its research replay result"
            )
        panel = json.loads(panel_path.read_text(encoding="utf-8"))
        accepted = json.loads(result_path.read_text(encoding="utf-8"))
        if (
            (panel.get("scope"), panel.get("start"), panel.get("end"))
            != ("mixed_smoke", start, end)
            or accepted.get("reproducibility", {}).get("status") != "pass"
            or accepted.get("calculation", {}).get("status") != "pass"
            or accepted.get("input_manifest_sha256") != sha256_file(panel_path)
        ):
            raise SourceEvidenceError(
                "full pull requires a verified mixed smoke from this cache root"
            )
    cache = cache_directory(root, start, end)
    out = (
        root
        if scope == "full"
        else root / ("smoke" if all_market else "shsz_diagnostic")
    )
    with source_session(proxy_url) as source:
        # A small first request distinguishes login from usable historical data.
        sample = query_history(source, "sh.600519", end, end)
        if sample.empty:
            raise SourceEvidenceError(
                "BaoStock lacks an SH reference bar at the requested end session"
            )
        universe, calendar, diagnostics = discover(source, cache, start, end)
        if not all_market:
            universe = universe[universe["board"].ne("bse")]
        if scope != "full":
            universe = sample_universe(
                universe,
                200,
                require_bse=all_market and universe["board"].eq("bse").any(),
            )
        history_tasks = []
        for stock in universe.itertuples(index=False):
            query_start = max(pd.Timestamp(start), stock.ipo_date).date().isoformat()
            if pd.notna(stock.out_date) and stock.out_date <= pd.Timestamp(end):
                target_index = (
                    int(calendar.searchsorted(stock.out_date, side="left")) - 1
                )
            else:
                target_index = len(calendar) - 1
            target_last_session = calendar[max(target_index, 0)].date().isoformat()
            history_tasks.append(
                {
                    "ticker": stock.ticker,
                    "query_start": query_start,
                    "end": end,
                    "target_last_session": target_last_session,
                    "path": str(cache / "bars" / f"{stock.ticker}.parquet"),
                }
            )
        prefetch_histories(
            history_tasks,
            source,
            refresh=refresh_raw,
        )

        def histories():
            for n, stock in enumerate(universe.itertuples(index=False), 1):
                ticker = stock.ticker
                file = cache / "bars" / f"{ticker}.parquet"
                last = (
                    min(pd.Timestamp(end), stock.out_date)
                    if pd.notna(stock.out_date)
                    else pd.Timestamp(end)
                )
                if not file.is_file():
                    raise SourceEvidenceError(f"{ticker}: missing cached history")
                raw = pd.read_parquet(file)
                frame = normalize_history(
                    raw, ticker, stock.ipo_date, calendar, start=start
                )
                observed_to = frame["trade_date"].iloc[-1]
                if (
                    pd.isna(stock.out_date) or stock.out_date > pd.Timestamp(end)
                ) and observed_to < last:
                    raise SourceEvidenceError(
                        f"{ticker}: active history ends early at {observed_to.date()}"
                    )
                if n == 1 or n % 25 == 0:
                    print(f"checked {n}/{len(universe)} ticker histories", flush=True)
                yield ticker, frame

        publish_panel(
            out,
            universe,
            calendar,
            histories(),
            start=start,
            end=end,
            metadata={
                "scope": scope,
                "source": "BaoStock",
                "source_version": version("baostock"),
                "captured_at": pd.Timestamp.now(tz=CN).isoformat(),
                "universe_diagnostics": diagnostics,
                "coverage_status": "shsz_source_complete_bse_not_supported",
                "coverage_scope": "Shanghai and Shenzhen A-shares",
                "unsupported_markets": {"bse": "BaoStock 0.9.4 rejects bj.* codes"},
            },
        )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--start", default=START)
    parser.add_argument("--end", default=END)
    parser.add_argument(
        "--scope",
        choices=["mixed_smoke", "full", "shsz_diagnostic"],
        default="mixed_smoke",
    )
    parser.add_argument("--proxy", help="HTTP CONNECT proxy for BaoStock's TCP API")
    parser.add_argument(
        "--refresh-raw",
        action="store_true",
        help="re-download cached ticker histories instead of appending only missing dates",
    )
    args = parser.parse_args()
    try:
        path = build(
            args.root,
            start=args.start,
            end=args.end,
            scope=args.scope,
            proxy_url=args.proxy,
            refresh_raw=args.refresh_raw,
        )
    except SourceEvidenceError as exc:
        parser.exit(2, f"Source coverage blocked: {exc}\n")
    print(path / "manifest_panel.json")


if __name__ == "__main__":
    main()
