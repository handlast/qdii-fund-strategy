"""Research-only Laya gold allocation v2.

The policy keeps a fixed 10% strategic gold sleeve and allows a tactical
sleeve of at most 5%. It uses only non-equity assets:

* 000216: Huaan Gold ETF Feeder A, the implementation instrument;
* 511010: Treasury ETF, the non-gold reserve asset;
* Au99.99: the Shanghai Gold Exchange signal series;
* FRED DFII10, DTWEXBGS and DEXCHUS: macro state inputs;
* the frozen Laya report predictions already present in the repository.

All signals are formed after a close and execute at the next available NAV.
FRED observations receive a conservative two-business-day availability lag.
Laya report dates are date-only, so a report is unavailable on its publication
date and becomes eligible on the next date in the NAV calendar.

This module is deliberately standalone and research-only. It does not connect
to a broker, write positions, change a Gate, or authorize production trading.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import io
import json
import math
import random
import re
import shutil
import statistics
import subprocess
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import requests

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data/research/laya_gold_macro_v1"
RAW_DIR = DATA_DIR / "raw"
CLEAN_DIR = DATA_DIR / "clean"
OUTPUT_DIR = ROOT / "reports/laya_gold_timing_v2"

LAYA_PREDICTIONS = ROOT / "reports/laya_gold_timing/base_laya_predictions.jsonl"

TRAIN_START = date(2023, 1, 3)
TRAIN_END = date(2024, 12, 31)
TEST_START = date(2025, 1, 2)
TEST_END = date(2026, 11, 27)

STRATEGIC_WEIGHT = 0.10
MAX_TOTAL_GOLD_WEIGHT = 0.15
MAX_TACTICAL_WEIGHT = round(MAX_TOTAL_GOLD_WEIGHT - STRATEGIC_WEIGHT, 10)
ALLOCATION_DRIFT_TOLERANCE = 0.005
FORCED_REBALANCE_WEIGHT = MAX_TOTAL_GOLD_WEIGHT + ALLOCATION_DRIFT_TOLERANCE

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
)
REQUEST_TIMEOUT_SECONDS = 45
MAX_RESPONSE_BYTES = 32 * 1024 * 1024

GOLD_RE = re.compile(r"黄金|金价|贵金属|COMEX|伦敦金", re.I)
EXCLUDE_GOLD_RE = re.compile(r"黄金珠宝|黄金窗口|黄金发展期|黄金期|黄金十年|黄金坑|金九")
NAV_RE = re.compile(r"var Data_netWorthTrend\s*=\s*(\[.*?\]);", re.S)

FEATURE_WEIGHTS = {
    "gold_trend": 0.40,
    "real_yield": 0.20,
    "broad_dollar": 0.15,
    "usdcny": 0.05,
    "laya": 0.20,
}
FRED_AVAILABILITY_LAGS = {
    "DFII10": 2,
    "DTWEXBGS": 5,
    "DEXCHUS": 5,
}


class DataError(RuntimeError):
    """Raised when a source cannot satisfy the research data contract."""


@dataclass(frozen=True)
class StrategyPolicy:
    entry_score: float
    exit_score: float
    tactical_weight: float = MAX_TACTICAL_WEIGHT
    trailing_stop: float | None = 0.12
    min_holding_days: int = 7
    rebalance_band: float = 0.01
    buy_fee: float = 0.0006
    sell_fee: float = 0.0010
    min_trade_amount: float = 100.0

    def __post_init__(self) -> None:
        if self.exit_score >= self.entry_score:
            raise ValueError("exit_score must be below entry_score")
        if not 0 < self.tactical_weight <= MAX_TACTICAL_WEIGHT + 1e-12:
            raise ValueError("tactical_weight must be in (0, 0.05]")
        if self.trailing_stop is not None and not 0 < self.trailing_stop < 1:
            raise ValueError("trailing_stop must be in (0, 1)")
        if self.min_holding_days < 0:
            raise ValueError("min_holding_days cannot be negative")
        if not 0 <= self.rebalance_band < 1:
            raise ValueError("rebalance_band must be in [0, 1)")
        if min(self.buy_fee, self.sell_fee, self.min_trade_amount) < 0:
            raise ValueError("fees and minimum trade amount cannot be negative")


@dataclass
class SimulationResult:
    ledger: list[dict[str, Any]]
    decisions: list[dict[str, Any]]
    trades: list[dict[str, Any]]
    metrics: dict[str, Any]


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, prefix=f".{path.name}.", suffix=".tmp"
    ) as stream:
        stream.write(payload)
        temporary = Path(stream.name)
    temporary.replace(path)


def write_text(path: Path, text: str) -> None:
    _atomic_write(path, text.encode("utf-8"))


def write_json(path: Path, payload: Any) -> None:
    write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _request(
    url: str,
    *,
    method: str = "GET",
    data: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    merged_headers = (
        {}
        if "fred.stlouisfed.org" in url
        else {"User-Agent": USER_AGENT, "Accept": "*/*"}
    )
    if headers:
        merged_headers.update(headers)
    if data is not None:
        merged_headers.setdefault(
            "Content-Type", "application/x-www-form-urlencoded; charset=UTF-8"
        )
    requested_at = iso_now()
    started = time.monotonic()
    try:
        response = requests.request(
            method,
            url,
            data=data,
            headers=merged_headers,
            timeout=(
                4,
                8 if "fred.stlouisfed.org" in url else REQUEST_TIMEOUT_SECONDS,
            ),
            allow_redirects=True,
        )
        response.raise_for_status()
        payload = response.content
        status = int(response.status_code)
        content_type = str(response.headers.get("Content-Type") or "")
        final_url = str(response.url)
        transport = "requests"
    except (requests.ConnectionError, requests.Timeout) as exc:
        curl = shutil.which("curl")
        if curl is None:
            raise DataError(f"HTTP failure for {url}: {exc}") from exc
        command = [
            curl,
            "--fail",
            "--location",
            "--silent",
            "--show-error",
            "--compressed",
            "--http1.1",
            "--max-time",
            str(REQUEST_TIMEOUT_SECONDS),
            "--user-agent",
            USER_AGENT,
        ]
        for key, value in merged_headers.items():
            command.extend(["--header", f"{key}: {value}"])
        if method != "GET":
            command.extend(["--request", method])
        for key, value in (data or {}).items():
            command.extend(["--data-urlencode", f"{key}={value}"])
        marker = "\n__CODEX_CURL_META__"
        command.extend(
            [
                "--write-out",
                marker + "%{http_code}\\t%{url_effective}\\t%{content_type}",
                url,
            ]
        )
        completed = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=REQUEST_TIMEOUT_SECONDS + 5,
        )
        if completed.returncode != 0:
            message = completed.stderr.decode("utf-8", errors="replace").strip()
            raise DataError(
                f"requests and curl failed for {url}: {exc}; curl: {message}"
            ) from exc
        payload, separator, metadata = completed.stdout.rpartition(
            marker.encode("utf-8")
        )
        if not separator:
            raise DataError(f"curl metadata missing for {url}")
        status_text, final_url_bytes, content_type_bytes = metadata.split(b"\t", 2)
        status = int(status_text)
        final_url = final_url_bytes.decode("utf-8", errors="replace")
        content_type = content_type_bytes.decode("utf-8", errors="replace")
        transport = "curl-fallback"
    except requests.RequestException as exc:
        raise DataError(f"HTTP failure for {url}: {exc}") from exc
    if len(payload) > MAX_RESPONSE_BYTES:
        raise DataError(f"response exceeds {MAX_RESPONSE_BYTES} bytes: {url}")
    elapsed_ms = round((time.monotonic() - started) * 1000)
    if status < 200 or status >= 300 or not payload:
        raise DataError(f"invalid response status={status} bytes={len(payload)} url={url}")
    return {
        "requested_url": url,
        "final_url": final_url,
        "method": method,
        "requested_at": requested_at,
        "received_at": iso_now(),
        "status": status,
        "content_type": content_type,
        "bytes": len(payload),
        "elapsed_ms": elapsed_ms,
        "transport": transport,
        "sha256": sha256_bytes(payload),
        "body": payload,
    }


def _save_capture(path: Path, capture: dict[str, Any]) -> dict[str, Any]:
    _atomic_write(path, capture["body"])
    return {
        key: value
        for key, value in capture.items()
        if key != "body"
    } | {"raw_path": str(path.relative_to(ROOT))}


def _bond_api_url(page: int) -> str:
    params = {
        "type": "RPTA_WEB_TREASURYYIELD",
        "sty": "ALL",
        "st": "SOLAR_DATE",
        "sr": "-1",
        "token": "894050c76af8597a853f5b408b759f5d",
        "p": str(page),
        "ps": "500",
        "pageNo": str(page),
        "pageNum": str(page),
    }
    return "https://datacenter.eastmoney.com/api/data/get?" + urlencode(params)


def fetch_sources(*, refresh: bool = False) -> dict[str, Any]:
    """Fetch and preserve all raw inputs used by v2."""
    source_manifest_path = RAW_DIR / "sources.json"
    required = [
        RAW_DIR / "sge_au9999.json",
        RAW_DIR / "eastmoney_000216_nav.js",
        RAW_DIR / "eastmoney_511010_nav.js",
        RAW_DIR / "fred_dfii10.csv",
        RAW_DIR / "fred_dtwed_bgs.csv",
        RAW_DIR / "fred_dexchus.csv",
        RAW_DIR / "eastmoney_bond_zh_us_rate_pages.json",
    ]
    if not refresh and source_manifest_path.is_file() and all(
        path.is_file() for path in required
    ):
        return json.loads(source_manifest_path.read_text(encoding="utf-8"))

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    entries: list[dict[str, Any]] = []

    sge = _request(
        "https://www.sge.com.cn/graph/Dailyhq",
        method="POST",
        data={"instid": "Au99.99"},
        headers={
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Origin": "https://www.sge.com.cn",
            "Referer": "https://www.sge.com.cn/sjzx/mrhq",
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    entries.append(_save_capture(RAW_DIR / "sge_au9999.json", sge))

    for code, filename in (
        ("000216", "eastmoney_000216_nav.js"),
        ("511010", "eastmoney_511010_nav.js"),
    ):
        capture = _request(
            f"https://fund.eastmoney.com/pingzhongdata/{code}.js",
            headers={"Referer": f"https://fund.eastmoney.com/{code}.html"},
        )
        entries.append(_save_capture(RAW_DIR / filename, capture))

    fred_series = {
        "DFII10": "fred_dfii10.csv",
        "DTWEXBGS": "fred_dtwed_bgs.csv",
        "DEXCHUS": "fred_dexchus.csv",
    }
    for series_id, filename in fred_series.items():
        capture = _request(
            "https://fred.stlouisfed.org/graph/fredgraph.csv"
            f"?id={series_id}&cosd=2019-01-01"
        )
        entries.append(
            _save_capture(RAW_DIR / filename, capture) | {"series_id": series_id}
        )

    first_bond_page = _request(_bond_api_url(1))
    first_payload = json.loads(first_bond_page["body"])
    page_count = int(first_payload["result"]["pages"])
    if not 1 <= page_count <= 64:
        raise DataError(f"unexpected bond page count: {page_count}")
    bond_pages = [first_bond_page]
    for page in range(2, page_count + 1):
        bond_pages.append(_request(_bond_api_url(page)))
    wrapped_pages = []
    for page_number, capture in enumerate(bond_pages, 1):
        wrapped_pages.append(
            {
                **{
                    key: value
                    for key, value in capture.items()
                    if key != "body"
                },
                "page": page_number,
                "body_text": capture["body"].decode("utf-8"),
            }
        )
    wrapped_path = RAW_DIR / "eastmoney_bond_zh_us_rate_pages.json"
    wrapped_payload = {
        "source": "Eastmoney RPTA_WEB_TREASURYYIELD",
        "akshare_function": "bond_zh_us_rate",
        "pages": wrapped_pages,
    }
    write_json(wrapped_path, wrapped_payload)
    entries.append(
        {
            "source": "Eastmoney China/United States government bond yields",
            "akshare_function": "bond_zh_us_rate",
            "page_count": page_count,
            "raw_path": str(wrapped_path.relative_to(ROOT)),
            "sha256": sha256_file(wrapped_path),
            "page_sha256": [item["sha256"] for item in wrapped_pages],
        }
    )

    source_manifest = {
        "schema": "laya-gold-macro-source-manifest-v1",
        "fetched_at": iso_now(),
        "research_only": True,
        "sources": entries,
        "notes": {
            "sge": "AKShare spot_hist_sge(Au99.99) underlying source.",
            "fund_nav": "Eastmoney pingzhongdata Data_netWorthTrend.",
            "fred": (
                "DFII10 is the 10-year TIPS real yield; DTWEXBGS is the broad "
                "trade-weighted dollar index, not DXY; DEXCHUS is USD/CNY."
            ),
            "bond": "AKShare bond_zh_us_rate underlying Eastmoney pages.",
        },
    }
    write_json(source_manifest_path, source_manifest)
    return source_manifest


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_sge(path: Path = RAW_DIR / "sge_au9999.json") -> dict[date, float]:
    payload = _read_json(path)
    rows = payload.get("time")
    if not isinstance(rows, list):
        raise DataError("SGE payload is missing the time array")
    result: dict[date, float] = {}
    for row in rows:
        if not isinstance(row, list) or len(row) < 3:
            raise DataError("invalid SGE row")
        day = date.fromisoformat(str(row[0]))
        close = float(row[2])
        if not math.isfinite(close) or close <= 0:
            raise DataError(f"invalid SGE close on {day}")
        result[day] = close
    if len(result) < 1_000:
        raise DataError(f"insufficient SGE history: {len(result)} rows")
    return dict(sorted(result.items()))


def parse_eastmoney_nav(path: Path) -> dict[date, float]:
    text = path.read_text(encoding="utf-8")
    match = NAV_RE.search(text)
    if not match:
        raise DataError(f"missing Data_netWorthTrend in {path}")
    rows = json.loads(match.group(1))
    result: dict[date, float] = {}
    for row in rows:
        timestamp_ms = int(row["x"])
        day = eastmoney_timestamp_date(timestamp_ms)
        value = float(row["y"])
        if not math.isfinite(value) or value <= 0:
            continue
        result[day] = value
    if len(result) < 1_000:
        raise DataError(f"insufficient NAV history in {path}: {len(result)} rows")
    return dict(sorted(result.items()))


def eastmoney_timestamp_date(timestamp_ms: int) -> date:
    return (
        datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc)
        .astimezone(ZoneInfo("Asia/Shanghai"))
        .date()
    )


def parse_fred(path: Path, series_id: str) -> dict[date, float]:
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if series_id not in (reader.fieldnames or []):
            raise DataError(f"{series_id} missing from {path}")
        result: dict[date, float] = {}
        for row in reader:
            raw_value = (row.get(series_id) or "").strip()
            if raw_value in {"", "."}:
                continue
            day = date.fromisoformat(str(row["observation_date"]))
            value = float(raw_value)
            if math.isfinite(value):
                result[day] = value
    if not result:
        raise DataError(f"empty FRED series: {series_id}")
    return dict(sorted(result.items()))


def parse_bond_pages(
    path: Path = RAW_DIR / "eastmoney_bond_zh_us_rate_pages.json",
) -> dict[date, dict[str, float | None]]:
    payload = _read_json(path)
    result: dict[date, dict[str, float | None]] = {}
    for page in payload.get("pages", []):
        raw = json.loads(page["body_text"])
        for row in raw["result"]["data"]:
            day = datetime.fromisoformat(str(row["SOLAR_DATE"])).date()

            def number(column: str) -> float | None:
                value = row.get(column)
                if value is None:
                    return None
                parsed = float(value)
                return parsed if math.isfinite(parsed) else None

            result[day] = {
                "cn_10y_yield": number("EMM00166466"),
                "us_10y_nominal_yield": number("EMG00001310"),
            }
    if not result:
        raise DataError("empty bond source")
    return dict(sorted(result.items()))


def add_business_days(day: date, count: int) -> date:
    current = day
    remaining = count
    while remaining:
        current += timedelta(days=1)
        if current.weekday() < 5:
            remaining -= 1
    return current


def load_laya_reports(path: Path = LAYA_PREDICTIONS) -> list[dict[str, Any]]:
    if not path.is_file():
        raise FileNotFoundError(f"missing frozen Laya predictions: {path}")
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            report_id = str(value["report_id"])
            title = str(value.get("title") or "")
            if report_id in seen or not GOLD_RE.search(title) or EXCLUDE_GOLD_RE.search(
                title
            ):
                continue
            predicted = value.get("predicted") or {}
            probabilities = predicted.get("trend_probabilities") or {}
            if any(label not in probabilities for label in ("改善", "恶化")):
                raise DataError(f"invalid Laya trend probabilities at line {line_number}")
            bull = float(probabilities["改善"]) - float(probabilities["恶化"])
            risk = float(predicted["risk_true_probability"])
            evidence = float(predicted["evidence_raw_score"])
            if not all(math.isfinite(number) for number in (bull, risk, evidence)):
                raise DataError(f"non-finite Laya feature at line {line_number}")
            seen.add(report_id)
            result.append(
                {
                    "report_id": report_id,
                    "published_at": date.fromisoformat(str(value["published_at"])),
                    "title": title,
                    "bull_score": max(-1.0, min(1.0, bull)),
                    "risk_probability": max(0.0, min(1.0, risk)),
                    "evidence_score": max(1.0, min(5.0, evidence)),
                }
            )
    if not result:
        raise DataError(f"no gold-related reports in {path}")
    result.sort(key=lambda row: (row["published_at"], row["report_id"]))
    return result


def _asof(
    series: Sequence[tuple[date, float]], decision_day: date
) -> tuple[date, float] | None:
    if not series:
        return None
    keys = [item[0] for item in series]
    location = bisect.bisect_right(keys, decision_day) - 1
    return series[location] if location >= 0 else None


def _fred_available_series(
    observations: dict[date, float], *, lag_business_days: int = 2
) -> list[tuple[date, float]]:
    by_available: dict[date, float] = {}
    for observed, value in observations.items():
        available = add_business_days(observed, lag_business_days)
        by_available[available] = value
    return sorted(by_available.items())


def _laya_feature(
    reports: Sequence[dict[str, Any]], decision_day: date, lookback_days: int = 60
) -> dict[str, Any]:
    eligible = [
        report
        for report in reports
        if report["published_at"] < decision_day
        and (decision_day - report["published_at"]).days <= lookback_days
    ]
    if not eligible:
        return {
            "laya_score": None,
            "laya_report_count": 0,
            "laya_last_report_age_days": None,
        }
    weighted_bull = 0.0
    weighted_risk = 0.0
    total_weight = 0.0
    for report in eligible:
        age = (decision_day - report["published_at"]).days
        decay = math.exp(-age / max(lookback_days / 2, 1))
        weight = decay * report["evidence_score"]
        weighted_bull += weight * report["bull_score"]
        weighted_risk += weight * report["risk_probability"]
        total_weight += weight
    bull = weighted_bull / total_weight
    risk = weighted_risk / total_weight
    return {
        "laya_score": clip(bull - risk, -1.0, 1.0),
        "laya_report_count": len(eligible),
        "laya_last_report_age_days": min(
            (decision_day - report["published_at"]).days for report in eligible
        ),
    }


def clip(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _sge_history_feature(
    sge_dates: Sequence[date],
    sge_closes: Sequence[float],
    decision_day: date,
) -> dict[str, Any]:
    location = bisect.bisect_right(sge_dates, decision_day) - 1
    if location < 0:
        return {
            "sge_close": None,
            "sge_momentum_20d": None,
            "sge_momentum_60d": None,
            "sge_above_ma200": None,
            "sge_age_days": None,
        }
    age = (decision_day - sge_dates[location]).days
    close = sge_closes[location]
    momentum_20 = (
        close / sge_closes[location - 20] - 1.0 if location >= 20 else None
    )
    momentum_60 = (
        close / sge_closes[location - 60] - 1.0 if location >= 60 else None
    )
    above_ma200 = (
        close >= statistics.fmean(sge_closes[location - 199 : location + 1])
        if location >= 199
        else None
    )
    return {
        "sge_close": close,
        "sge_momentum_20d": momentum_20,
        "sge_momentum_60d": momentum_60,
        "sge_above_ma200": above_ma200,
        "sge_age_days": age,
    }


def _component_scores(row: dict[str, Any]) -> dict[str, float | None]:
    trend = None
    if (
        row["sge_momentum_20d"] is not None
        and row["sge_momentum_60d"] is not None
        and row["sge_above_ma200"] is not None
    ):
        trend = (
            0.50 * math.tanh(row["sge_momentum_20d"] / 0.04)
            + 0.35 * math.tanh(row["sge_momentum_60d"] / 0.10)
            + (0.15 if row["sge_above_ma200"] else -0.15)
        )
        trend = clip(trend, -1.0, 1.0)

    real_yield = (
        -math.tanh(row["real_yield_change_20d"] / 0.25)
        if row["real_yield_change_20d"] is not None
        else None
    )
    broad_dollar = (
        -math.tanh(row["broad_dollar_change_20d"] / 0.015)
        if row["broad_dollar_change_20d"] is not None
        else None
    )
    usdcny = (
        math.tanh(row["usdcny_change_20d"] / 0.03)
        if row["usdcny_change_20d"] is not None
        else None
    )
    return {
        "gold_trend": trend,
        "real_yield": real_yield,
        "broad_dollar": broad_dollar,
        "usdcny": usdcny,
        "laya": row["laya_score"],
    }


def _weighted_score(
    components: dict[str, float | None], weights: dict[str, float]
) -> float | None:
    if any(components.get(name) is None for name in weights):
        return None
    total_weight = sum(weights.values())
    value = sum(
        float(components[name]) * weight for name, weight in weights.items()
    )
    return clip(value / total_weight, -1.0, 1.0)


def build_panel(*, max_lookback_stale_days: int = 14) -> list[dict[str, Any]]:
    """Build a causal daily panel from preserved raw sources."""
    sge = parse_sge()
    gold_nav = parse_eastmoney_nav(RAW_DIR / "eastmoney_000216_nav.js")
    safe_nav = parse_eastmoney_nav(RAW_DIR / "eastmoney_511010_nav.js")
    real_yield = parse_fred(RAW_DIR / "fred_dfii10.csv", "DFII10")
    broad_dollar = parse_fred(RAW_DIR / "fred_dtwed_bgs.csv", "DTWEXBGS")
    usdcny = parse_fred(RAW_DIR / "fred_dexchus.csv", "DEXCHUS")
    bonds = parse_bond_pages()
    reports = load_laya_reports()

    sge_dates = list(sge)
    sge_closes = [sge[day] for day in sge_dates]
    real_available = _fred_available_series(
        real_yield, lag_business_days=FRED_AVAILABILITY_LAGS["DFII10"]
    )
    dollar_available = _fred_available_series(
        broad_dollar, lag_business_days=FRED_AVAILABILITY_LAGS["DTWEXBGS"]
    )
    cny_available = _fred_available_series(
        usdcny, lag_business_days=FRED_AVAILABILITY_LAGS["DEXCHUS"]
    )
    bond_dates = list(bonds)

    common_dates = sorted(set(gold_nav) & set(safe_nav))
    if not common_dates:
        raise DataError("no common NAV calendar")
    panel: list[dict[str, Any]] = []
    for day in common_dates:
        if day < date(2021, 1, 1) or day.weekday() >= 5:
            continue
        sge_feature = _sge_history_feature(sge_dates, sge_closes, day)
        if (
            sge_feature["sge_age_days"] is None
            or sge_feature["sge_age_days"] > 3
        ):
            continue

        real_now = _asof(real_available, day)
        real_prior = _asof(real_available, day - timedelta(days=20))
        dollar_now = _asof(dollar_available, day)
        dollar_prior = _asof(dollar_available, day - timedelta(days=20))
        cny_now = _asof(cny_available, day)
        cny_prior = _asof(cny_available, day - timedelta(days=20))
        bond_location = bisect.bisect_right(bond_dates, day) - 1
        bond_row = bonds[bond_dates[bond_location]] if bond_location >= 0 else {}

        row: dict[str, Any] = {
            "date": day,
            "fund_nav": gold_nav[day],
            "safe_nav": safe_nav[day],
            **sge_feature,
            "real_yield": real_now[1] if real_now else None,
            "real_yield_change_20d": (
                real_now[1] - real_prior[1]
                if real_now and real_prior
                else None
            ),
            "real_yield_age_days": (
                (day - real_now[0]).days if real_now else None
            ),
            "broad_dollar": dollar_now[1] if dollar_now else None,
            "broad_dollar_change_20d": (
                dollar_now[1] / dollar_prior[1] - 1.0
                if dollar_now and dollar_prior and dollar_prior[1] != 0
                else None
            ),
            "broad_dollar_age_days": (
                (day - dollar_now[0]).days if dollar_now else None
            ),
            "usdcny": cny_now[1] if cny_now else None,
            "usdcny_change_20d": (
                cny_now[1] / cny_prior[1] - 1.0
                if cny_now and cny_prior and cny_prior[1] != 0
                else None
            ),
            "usdcny_age_days": (day - cny_now[0]).days if cny_now else None,
            "cn_10y_yield": bond_row.get("cn_10y_yield"),
            "us_10y_nominal_yield": bond_row.get("us_10y_nominal_yield"),
            **_laya_feature(reports, day),
        }

        for field in (
            "real_yield_age_days",
            "broad_dollar_age_days",
            "usdcny_age_days",
        ):
            age = row[field]
            if age is not None and age > max_lookback_stale_days:
                row[field.replace("_age_days", "")] = None
        if row["real_yield_age_days"] is not None and row["real_yield_age_days"] > max_lookback_stale_days:
            row["real_yield_change_20d"] = None
        if row["broad_dollar_age_days"] is not None and row["broad_dollar_age_days"] > max_lookback_stale_days:
            row["broad_dollar_change_20d"] = None
        if row["usdcny_age_days"] is not None and row["usdcny_age_days"] > max_lookback_stale_days:
            row["usdcny_change_20d"] = None

        components = _component_scores(row)
        row.update({f"component_{key}": value for key, value in components.items()})
        row["macro_score"] = _weighted_score(
            components, {key: value for key, value in FEATURE_WEIGHTS.items() if key != "laya"}
        )
        row["full_score"] = _weighted_score(components, FEATURE_WEIGHTS)
        panel.append(row)

    if len(panel) < 500:
        raise DataError(f"clean panel is too short: {len(panel)} rows")
    return panel


def write_panel_and_manifest(panel: Sequence[dict[str, Any]]) -> dict[str, Any]:
    CLEAN_DIR.mkdir(parents=True, exist_ok=True)
    panel_path = CLEAN_DIR / "daily_panel.csv"
    fields = list(panel[0])
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in panel:
        writer.writerow(
            {
                key: (
                    value.isoformat()
                    if isinstance(value, date)
                    else ("" if value is None else value)
                )
                for key, value in row.items()
            }
        )
    write_text(panel_path, buffer.getvalue())

    source_manifest = _read_json(RAW_DIR / "sources.json")
    manifest = {
        "schema": "laya-gold-macro-data-manifest-v1",
        "created_at": iso_now(),
        "research_only": True,
        "trade_execution": False,
        "panel": {
            "path": str(panel_path.relative_to(ROOT)),
            "sha256": sha256_file(panel_path),
            "rows": len(panel),
            "start": panel[0]["date"].isoformat(),
            "end": panel[-1]["date"].isoformat(),
            "fields": fields,
        },
        "raw_sources": source_manifest,
        "instrument": {
            "gold_code": "000216",
            "gold_name": "华安黄金ETF联接A",
            "safe_code": "511010",
            "safe_name": "国债ETF",
            "equity_exposure": False,
        },
        "allocation_policy": {
            "strategic_weight": STRATEGIC_WEIGHT,
            "max_tactical_weight": MAX_TACTICAL_WEIGHT,
            "new_order_target_cap": MAX_TOTAL_GOLD_WEIGHT,
            "allocation_drift_tolerance": ALLOCATION_DRIFT_TOLERANCE,
            "forced_rebalance_weight": FORCED_REBALANCE_WEIGHT,
        },
        "availability_rules": {
            "same_day_report_visible": False,
            "report_eligible": "published_at < decision date",
            "fred_lag_business_days": FRED_AVAILABILITY_LAGS,
            "maximum_macro_age_days": 14,
            "sge_maximum_age_days": 3,
            "execution": "signal after T close; next available NAV close",
        },
        "laya_predictions": {
            "path": str(LAYA_PREDICTIONS.relative_to(ROOT)),
            "sha256": sha256_file(LAYA_PREDICTIONS),
        },
        "not_used": [
            "A-share or global equity prices",
            "gold equities",
            "futures, leverage, or derivatives",
            "same-day or future Laya reports",
            "FRED observations before their conservative availability lag",
        ],
    }
    manifest_path = DATA_DIR / "manifest.json"
    write_json(manifest_path, manifest)
    checksum_lines = []
    for path in sorted(DATA_DIR.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS.txt":
            checksum_lines.append(
                f"{sha256_file(path)}  {path.relative_to(DATA_DIR).as_posix()}"
            )
    write_text(DATA_DIR / "SHA256SUMS.txt", "\n".join(checksum_lines) + "\n")
    return manifest


def _metric_from_values(values: Sequence[float]) -> dict[str, Any]:
    if len(values) < 2 or values[0] <= 0:
        raise ValueError("at least two positive portfolio values are required")
    returns = [
        values[index] / values[index - 1] - 1.0
        for index in range(1, len(values))
    ]
    log_returns = [math.log1p(value) for value in returns]
    years = len(returns) / 252.0
    total_return = values[-1] / values[0] - 1.0
    annualized_return = (
        (1.0 + total_return) ** (1.0 / years) - 1.0 if years > 0 else 0.0
    )
    drawdowns = []
    peak = values[0]
    for value in values:
        peak = max(peak, value)
        drawdowns.append(value / peak - 1.0)
    volatility = statistics.stdev(returns) * math.sqrt(252.0) if len(returns) > 1 else 0.0
    mean_return = statistics.fmean(returns)
    sharpe = (
        mean_return / statistics.stdev(returns) * math.sqrt(252.0)
        if len(returns) > 1 and statistics.stdev(returns) > 0
        else 0.0
    )
    return {
        "total_return": total_return,
        "annualized_return": annualized_return,
        "annualized_log_growth": statistics.fmean(log_returns) * 252.0,
        "annualized_volatility": volatility,
        "sharpe": sharpe,
        "max_drawdown": min(drawdowns),
        "observations": len(values),
    }


def performance(ledger: Sequence[dict[str, Any]]) -> dict[str, Any]:
    result = _metric_from_values([float(row["nav"]) for row in ledger])
    result["average_total_gold_weight"] = statistics.fmean(
        float(row["total_gold_weight"]) for row in ledger
    )
    result["average_tactical_weight"] = statistics.fmean(
        float(row["tactical_weight"]) for row in ledger
    )
    result["max_total_gold_weight"] = max(
        float(row["total_gold_weight"]) for row in ledger
    )
    result["days_above_target_cap"] = sum(
        float(row["total_gold_weight"]) > MAX_TOTAL_GOLD_WEIGHT + 1e-8
        for row in ledger
    )
    result["days_above_forced_rebalance"] = sum(
        float(row["total_gold_weight"]) > FORCED_REBALANCE_WEIGHT + 1e-8
        for row in ledger
    )
    gross_turnover = sum(float(row["gross_trade_amount"]) for row in ledger)
    years = max(len(ledger) / 252.0, 1e-12)
    result["annualized_turnover"] = gross_turnover / statistics.fmean(
        float(row["nav"]) for row in ledger
    ) / years
    result["trade_count"] = sum(
        1 for row in ledger if float(row["gross_trade_amount"]) > 0
    )
    result["fee_paid"] = sum(float(row["fee"]) for row in ledger)
    return result


def _years_in_range(
    ledger: Sequence[dict[str, Any]], start: date, end: date
) -> dict[str, float]:
    result: dict[str, float] = {}
    years = sorted({row["date"].year for row in ledger if start <= row["date"] <= end})
    prior_nav: float | None = None
    for year in years:
        points = [
            row
            for row in ledger
            if row["date"].year == year and start <= row["date"] <= end
        ]
        if not points:
            continue
        begin = prior_nav if prior_nav is not None else points[0]["nav"]
        result[str(year)] = points[-1]["nav"] / begin - 1.0
        prior_nav = points[-1]["nav"]
    return result


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(float(value))


def _signal_decision(
    row: dict[str, Any],
    policy: StrategyPolicy,
    *,
    tactical_on: bool,
    tactical_cost: float | None,
    peak_price: float | None,
    last_buy_date: date | None,
    score_key: str,
) -> dict[str, Any]:
    score = row.get(score_key)
    price = float(row["fund_nav"])
    current_profit = price / tactical_cost - 1.0 if tactical_on and tactical_cost else 0.0
    if not _is_finite_number(score):
        return {
            "target_tactical_weight": policy.tactical_weight if tactical_on else 0.0,
            "reason": "data_stale_hold",
            "score": None,
        }
    numeric_score = float(score)
    if tactical_on:
        if numeric_score <= policy.exit_score:
            return {
                "target_tactical_weight": 0.0,
                "reason": "take_profit" if current_profit > 0 else "tactical_exit",
                "score": numeric_score,
            }
        if (
            policy.trailing_stop is not None
            and peak_price is not None
            and peak_price > 0
            and price / peak_price - 1.0 <= -policy.trailing_stop
            and current_profit > 0
        ):
            return {
                "target_tactical_weight": 0.0,
                "reason": "trailing_take_profit",
                "score": numeric_score,
            }
        if (
            last_buy_date is not None
            and (row["date"] - last_buy_date).days < policy.min_holding_days
        ):
            return {
                "target_tactical_weight": policy.tactical_weight,
                "reason": "signal_hold",
                "score": numeric_score,
            }
        return {
            "target_tactical_weight": policy.tactical_weight,
            "reason": "signal_hold",
            "score": numeric_score,
        }
    if numeric_score >= policy.entry_score:
        return {
            "target_tactical_weight": policy.tactical_weight,
            "reason": "tactical_enter",
            "score": numeric_score,
        }
    return {
        "target_tactical_weight": 0.0,
        "reason": "no_entry_signal",
        "score": numeric_score,
    }


def run_tactical(
    panel: Sequence[dict[str, Any]],
    policy: StrategyPolicy,
    *,
    start: date = TEST_START,
    end: date = TEST_END,
    initial_cash: float = 10_000.0,
    score_key: str = "full_score",
    random_seed: int | None = None,
) -> SimulationResult:
    if initial_cash <= 0:
        raise ValueError("initial_cash must be positive")
    rows = [row for row in panel if start <= row["date"] <= end]
    if len(rows) < 2:
        raise ValueError("empty or too-short simulation range")
    randomizer = random.Random(random_seed) if random_seed is not None else None

    first_price = float(rows[0]["fund_nav"])
    first_safe = float(rows[0]["safe_nav"])
    strategic_amount = initial_cash * STRATEGIC_WEIGHT
    strategic_fee = strategic_amount * policy.buy_fee
    strategic_units = strategic_amount / first_price
    safe_units = (initial_cash - strategic_amount - strategic_fee) / first_safe
    tactical_units = 0.0
    tactical_cost: float | None = None
    peak_price: float | None = None
    last_buy_date: date | None = None
    pending: dict[str, Any] | None = None
    ledger: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    trades: list[dict[str, Any]] = []

    for index, row in enumerate(rows):
        day = row["date"]
        price = float(row["fund_nav"])
        safe_price = float(row["safe_nav"])
        portfolio_value = (
            strategic_units * price + tactical_units * price + safe_units * safe_price
        )
        gross_trade = 0.0
        fee = 0.0
        action = "HOLD"
        reason = "initial_core"
        executed_signal_date: date | None = None
        requested_amount = 0.0

        if index == 0:
            decisions.append(
                {
                    "signal_date": None,
                    "execution_date": day,
                    "score": None,
                    "action": "BUY",
                    "reason": "initial_strategic_core",
                    "gross_trade_amount": strategic_amount,
                    "fee": strategic_fee,
                    "target_tactical_weight": 0.0,
                }
            )
            action = "BUY"
            reason = "initial_strategic_core"
            gross_trade = strategic_amount
            fee = strategic_fee
        elif pending is not None:
            strategic_value_before = strategic_units * price
            total_gold_value_before = (
                strategic_value_before + tactical_units * price
            )
            current_total_gold_weight = (
                total_gold_value_before / portfolio_value
            )
            tactical_weight_before_trade = (
                tactical_units * price / portfolio_value
            )
            core_weight_before = strategic_value_before / portfolio_value
            desired_total_weight = min(
                MAX_TOTAL_GOLD_WEIGHT,
                core_weight_before + float(pending["target_tactical_weight"]),
            )
            if desired_total_weight >= current_total_gold_weight:
                requested_amount = (
                    desired_total_weight * portfolio_value - total_gold_value_before
                ) / (1.0 + desired_total_weight * policy.buy_fee)
            else:
                requested_amount = -(
                    total_gold_value_before - desired_total_weight * portfolio_value
                ) / (1.0 - desired_total_weight * policy.sell_fee)
            minimum = max(
                policy.min_trade_amount, portfolio_value * policy.rebalance_band
            )
            cap_breach = current_total_gold_weight > MAX_TOTAL_GOLD_WEIGHT + 1e-8
            force_trim = current_total_gold_weight > FORCED_REBALANCE_WEIGHT + 1e-8
            executable = abs(requested_amount) >= minimum or (
                force_trim and requested_amount < 0
            )
            if executable and requested_amount > 0:
                amount = min(requested_amount, safe_units * safe_price)
                buy_fee = amount * policy.buy_fee
                if amount + buy_fee > safe_units * safe_price:
                    amount = safe_units * safe_price / (1.0 + policy.buy_fee)
                    buy_fee = amount * policy.buy_fee
                old_units = tactical_units
                tactical_units += amount / price
                safe_units -= (amount + buy_fee) / safe_price
                if old_units == 0:
                    tactical_cost = price
                else:
                    tactical_cost = (
                        old_units * float(tactical_cost) + amount
                    ) / tactical_units
                peak_price = max(peak_price or price, price)
                last_buy_date = day
                action = "BUY"
                reason = str(pending["reason"])
                gross_trade = amount
                fee = buy_fee
            elif executable and requested_amount < 0 and tactical_units > 0:
                if (
                    last_buy_date is not None
                    and (day - last_buy_date).days < policy.min_holding_days
                    and not force_trim
                ):
                    action = "HOLD"
                    reason = "minimum_holding_period"
                else:
                    amount = min(-requested_amount, tactical_units * price)
                    sell_fee = amount * policy.sell_fee
                    tactical_units -= amount / price
                    safe_units += (amount - sell_fee) / safe_price
                    if tactical_units <= 1e-12:
                        tactical_units = 0.0
                        tactical_cost = None
                        peak_price = None
                        last_buy_date = None
                    action = "SELL"
                    reason = str(pending["reason"])
                    gross_trade = amount
                    fee = sell_fee
            else:
                reason = (
                    "below_minimum_trade"
                    if not executable
                    else str(pending["reason"])
                )
            if (cap_breach or force_trim) and requested_amount < 0:
                reason = "risk_cap_trim"
            decisions.append(
                {
                    "signal_date": pending["signal_date"],
                    "execution_date": day,
                    "score": pending["score"],
                    "action": action,
                    "reason": reason,
                    "gross_trade_amount": gross_trade,
                    "fee": fee,
                    "target_tactical_weight": pending["target_tactical_weight"],
                }
            )
            if action in {"BUY", "SELL"}:
                trades.append(
                    {
                        "signal_date": pending["signal_date"],
                        "execution_date": day,
                        "action": action,
                        "reason": reason,
                        "amount": gross_trade,
                        "fee": fee,
                        "fund_nav": price,
                        "total_gold_weight_before": current_total_gold_weight,
                        "tactical_weight_before": tactical_weight_before_trade,
                        "total_gold_weight_after": (
                            (strategic_units + tactical_units) * price
                            / (
                                strategic_units * price
                                + tactical_units * price
                                + safe_units * safe_price
                            )
                        ),
                    }
                )
            executed_signal_date = pending["signal_date"]

        portfolio_value = (
            strategic_units * price + tactical_units * price + safe_units * safe_price
        )
        core_weight_before_guard = strategic_units * price / portfolio_value
        total_weight_before_guard = (
            strategic_units + tactical_units
        ) * price / portfolio_value
        if core_weight_before_guard > FORCED_REBALANCE_WEIGHT + 1e-8:
            core_value = strategic_units * price
            sell_amount = (core_value - STRATEGIC_WEIGHT * portfolio_value) / (
                1.0 - STRATEGIC_WEIGHT * policy.sell_fee
            )
            guard_fee = sell_amount * policy.sell_fee
            strategic_units -= sell_amount / price
            safe_units += (sell_amount - guard_fee) / safe_price
            gross_trade += sell_amount
            fee += guard_fee
            if action in {"HOLD", "BUY"}:
                action = "SELL"
            reason = "strategic_risk_rebalance"
            decisions.append(
                {
                    "signal_date": None,
                    "execution_date": day,
                    "score": None,
                    "action": "SELL",
                    "reason": "strategic_risk_rebalance",
                    "gross_trade_amount": sell_amount,
                    "fee": guard_fee,
                    "target_tactical_weight": 0.0,
                }
            )
            trades.append(
                {
                    "signal_date": None,
                    "execution_date": day,
                    "action": "SELL",
                    "reason": "strategic_risk_rebalance",
                    "amount": sell_amount,
                    "fee": guard_fee,
                    "fund_nav": price,
                    "total_gold_weight_before": total_weight_before_guard,
                    "total_gold_weight_after": (
                        (strategic_units + tactical_units) * price
                        / (
                            strategic_units * price
                            + tactical_units * price
                            + safe_units * safe_price
                        )
                    ),
                }
            )
            portfolio_value = (
                strategic_units * price
                + tactical_units * price
                + safe_units * safe_price
            )
        strategic_value = strategic_units * price
        tactical_value = tactical_units * price
        total_gold_weight = (strategic_value + tactical_value) / portfolio_value
        if total_gold_weight > FORCED_REBALANCE_WEIGHT + 1e-8:
            raise AssertionError(
                "total gold weight exceeded the forced-rebalance threshold: "
                f"date={day} weight={total_gold_weight:.8f} "
                f"action={action} reason={reason}"
            )
        tactical_on = tactical_value > 0
        if tactical_on:
            peak_price = max(peak_price or price, price)

        ledger.append(
            {
                "date": day,
                "nav": portfolio_value,
                "strategic_value": strategic_value,
                "tactical_value": tactical_value,
                "safe_value": safe_units * safe_price,
                "total_gold_weight": total_gold_weight,
                "strategic_weight": strategic_value / portfolio_value,
                "tactical_weight": tactical_value / portfolio_value,
                "full_score": row.get("full_score"),
                "macro_score": row.get("macro_score"),
                "action": action,
                "reason": reason,
                "gross_trade_amount": gross_trade,
                "fee": fee,
                "signal_date": executed_signal_date,
            }
        )

        if randomizer is not None and score_key == "full_score":
            score_for_signal = row.get(score_key)
            if _is_finite_number(score_for_signal):
                row_for_signal = dict(row)
                row_for_signal[score_key] = randomizer.uniform(-1.0, 1.0)
            else:
                row_for_signal = row
        else:
            row_for_signal = row
        pending = {
            "signal_date": day,
            **_signal_decision(
                row_for_signal,
                policy,
                tactical_on=tactical_on,
                tactical_cost=tactical_cost,
                peak_price=peak_price,
                last_buy_date=last_buy_date,
                score_key=score_key,
            ),
        }

    return SimulationResult(
        ledger=ledger,
        decisions=decisions,
        trades=trades,
        metrics={
            **performance(ledger),
            "yearly": _years_in_range(ledger, start, end),
        },
    )


def run_static(
    panel: Sequence[dict[str, Any]],
    *,
    gold_weight: float,
    start: date = TEST_START,
    end: date = TEST_END,
    initial_cash: float = 10_000.0,
    buy_fee: float = 0.0006,
) -> SimulationResult:
    if not 0 <= gold_weight <= 1:
        raise ValueError("gold_weight must be in [0, 1]")
    rows = [row for row in panel if start <= row["date"] <= end]
    if len(rows) < 2:
        raise ValueError("empty or too-short simulation range")
    first = rows[0]
    gold_amount = initial_cash * gold_weight
    fee = gold_amount * buy_fee
    gold_units = gold_amount / float(first["fund_nav"])
    safe_units = (initial_cash - gold_amount - fee) / float(first["safe_nav"])
    ledger = []
    for index, row in enumerate(rows):
        nav = gold_units * float(row["fund_nav"]) + safe_units * float(row["safe_nav"])
        gold_value = gold_units * float(row["fund_nav"])
        ledger.append(
            {
                "date": row["date"],
                "nav": nav,
                "strategic_value": gold_value,
                "tactical_value": 0.0,
                "safe_value": safe_units * float(row["safe_nav"]),
                "total_gold_weight": gold_value / nav,
                "strategic_weight": gold_value / nav,
                "tactical_weight": 0.0,
                "gross_trade_amount": gold_amount if index == 0 else 0.0,
                "fee": fee if index == 0 else 0.0,
            }
        )
    return SimulationResult(
        ledger=ledger,
        decisions=[],
        trades=[],
        metrics={
            **performance(ledger),
            "yearly": _years_in_range(ledger, start, end),
        },
    )


def fit_policy(panel: Sequence[dict[str, Any]]) -> tuple[StrategyPolicy, list[dict[str, Any]]]:
    """Select only on the declared training window and objective."""
    records: list[dict[str, Any]] = []
    candidates: list[tuple[StrategyPolicy, SimulationResult]] = []
    for entry_score in (0.05, 0.10, 0.20):
        for exit_score in (-0.10, 0.00):
            for trailing_stop in (None, 0.10, 0.15):
                policy = StrategyPolicy(
                    entry_score=entry_score,
                    exit_score=exit_score,
                    trailing_stop=trailing_stop,
                )
                result = run_tactical(
                    panel,
                    policy,
                    start=TRAIN_START,
                    end=TRAIN_END,
                )
                candidates.append((policy, result))
                records.append(
                    {
                        **asdict(policy),
                        **result.metrics,
                        "train_trades": len(result.trades),
                    }
                )
    if not candidates:
        raise AssertionError("training grid unexpectedly empty")

    def rank(item: tuple[StrategyPolicy, SimulationResult]) -> tuple[float, float, float]:
        metrics = item[1].metrics
        return (
            -float(metrics["annualized_log_growth"]),
            -float(metrics["max_drawdown"]),
            float(metrics["annualized_turnover"]),
        )

    stable = [
        item
        for item in candidates
        if item[1].metrics["annualized_log_growth"] > 0
        and len(item[1].trades) >= 2
    ]
    selected_policy, _ = min(stable or candidates, key=rank)
    records.sort(
        key=lambda row: (
            -float(row["annualized_log_growth"]),
            -float(row["max_drawdown"]),
            float(row["annualized_turnover"]),
        )
    )
    return selected_policy, records


def _write_csv(path: Path, rows: Sequence[dict[str, Any]]) -> None:
    if not rows:
        write_text(path, "")
        return
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                key: (
                    value.isoformat()
                    if isinstance(value, date)
                    else (
                        ""
                        if value is None
                        else (
                            json.dumps(value, ensure_ascii=False)
                            if isinstance(value, dict)
                            else value
                        )
                    )
                )
                for key, value in row.items()
            }
        )
    write_text(path, buffer.getvalue())


def freeze_policy(
    panel: Sequence[dict[str, Any]],
    policy: StrategyPolicy,
    training_grid: Sequence[dict[str, Any]],
    manifest: dict[str, Any],
) -> dict[str, Any]:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    _write_csv(OUTPUT_DIR / "training_grid.csv", training_grid)
    payload = {
        "schema": "laya-gold-timing-policy-v2",
        "status": "frozen",
        "research_only": True,
        "trade_execution": False,
        "objective": "maximize annualized mean(log(1+r)) after modeled costs",
        "selection_rule": (
            "training only; prefer positive log growth and at least two trades; "
            "then rank log growth, drawdown, turnover"
        ),
        "train_start": TRAIN_START.isoformat(),
        "train_end": TRAIN_END.isoformat(),
        "test_start": TEST_START.isoformat(),
        "test_end": TEST_END.isoformat(),
        "core_weight": STRATEGIC_WEIGHT,
        "max_total_gold_weight": MAX_TOTAL_GOLD_WEIGHT,
        "allocation_drift_tolerance": ALLOCATION_DRIFT_TOLERANCE,
        "forced_rebalance_weight": FORCED_REBALANCE_WEIGHT,
        "parameters": asdict(policy),
        "feature_weights": FEATURE_WEIGHTS,
        "execution": "next available NAV after each T-close signal",
        "same_day_report_allowed": False,
        "test_used_for_fit": False,
        "data_manifest_sha256": sha256_file(DATA_DIR / "manifest.json"),
        "panel_sha256": sha256_file(CLEAN_DIR / "daily_panel.csv"),
        "laya_predictions_sha256": manifest["laya_predictions"]["sha256"],
    }
    write_json(OUTPUT_DIR / "policy.json", payload)
    return payload


def _report_id_split() -> dict[str, Any]:
    reports = load_laya_reports()
    train_ids = {
        report["report_id"] for report in reports if report["published_at"] <= TRAIN_END
    }
    test_ids = {
        report["report_id"]
        for report in reports
        if TEST_START <= report["published_at"] <= TEST_END
    }
    if train_ids & test_ids:
        raise DataError("train/test report ID overlap detected")
    return {
        "train_report_count": len(train_ids),
        "test_report_count": len(test_ids),
        "report_id_overlap": len(train_ids & test_ids),
        "train_ids_sha256": sha256_bytes(
            "\n".join(sorted(train_ids)).encode("utf-8")
        ),
        "test_ids_sha256": sha256_bytes(
            "\n".join(sorted(test_ids)).encode("utf-8")
        ),
    }


def evaluate(
    panel: Sequence[dict[str, Any]],
    policy: StrategyPolicy,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    full = run_tactical(panel, policy, start=TEST_START, end=TEST_END)
    macro = run_tactical(
        panel,
        policy,
        start=TEST_START,
        end=TEST_END,
        score_key="macro_score",
    )
    core = run_static(panel, gold_weight=STRATEGIC_WEIGHT)
    static_15 = run_static(panel, gold_weight=MAX_TOTAL_GOLD_WEIGHT)
    bond_only = run_static(panel, gold_weight=0.0)
    stress_parameters = asdict(policy) | {"buy_fee": 0.006, "sell_fee": 0.015}
    stress_policy = StrategyPolicy(**stress_parameters)
    stress = run_tactical(
        panel,
        stress_policy,
        start=TEST_START,
        end=TEST_END,
    )
    random_metrics: list[dict[str, Any]] = []
    for seed in range(200):
        random_metrics.append(
            run_tactical(
                panel,
                policy,
                start=TEST_START,
                end=TEST_END,
                random_seed=seed,
            ).metrics
    )
    random_log_growth = sorted(
        float(row["annualized_log_growth"]) for row in random_metrics
    )
    full_log = float(full.metrics["annualized_log_growth"])
    random_percentile = sum(value <= full_log for value in random_log_growth) / len(
        random_log_growth
    )

    cases = {
        "laya_core10_tactical5": full.metrics,
        "macro_only_core10_tactical5": macro.metrics,
        "core_gold_10pct": core.metrics,
        "static_gold_15pct": static_15.metrics,
        "bond_only": bond_only.metrics,
        "stress_fees": stress.metrics,
        "random_placebo_median": {
            "annualized_log_growth": statistics.median(
                float(row["annualized_log_growth"]) for row in random_metrics
            ),
            "median_annualized_return": statistics.median(
                float(row["annualized_return"]) for row in random_metrics
            ),
        },
    }
    split = _report_id_split()
    acceptance = {
        "positive_out_of_sample": full.metrics["annualized_log_growth"] > 0,
        "positive_under_stress_fees": stress.metrics["annualized_log_growth"] > 0,
        "beats_core_10pct": full.metrics["annualized_log_growth"]
        > core.metrics["annualized_log_growth"],
        "beats_static_15pct": full.metrics["annualized_log_growth"]
        > static_15.metrics["annualized_log_growth"],
        "beats_bond_only": full.metrics["annualized_log_growth"]
        > bond_only.metrics["annualized_log_growth"],
        "beats_macro_only": full.metrics["annualized_log_growth"]
        > macro.metrics["annualized_log_growth"],
        "beats_random_median": full_log
        > cases["random_placebo_median"]["annualized_log_growth"],
        "random_placebo_percentile": random_percentile,
        "recommended_for_live_trading": False,
        "recommendation_gate": (
            "manual research only; no production promotion without independent "
            "replication, actual fee verification, point-in-time source review, "
            "and a live shadow period"
        ),
    }

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    _write_csv(OUTPUT_DIR / "test_ledger.csv", full.ledger)
    _write_csv(OUTPUT_DIR / "test_decisions.csv", full.decisions)
    _write_csv(OUTPUT_DIR / "test_trades.csv", full.trades)
    split_manifest = {
        "schema": "laya-gold-timing-split-manifest-v2",
        "train_start": TRAIN_START.isoformat(),
        "train_end": TRAIN_END.isoformat(),
        "test_start": TEST_START.isoformat(),
        "test_end": TEST_END.isoformat(),
        **split,
        "test_used_for_fit": False,
        "same_day_report_allowed": False,
        "execution": "next available NAV close",
        "pristine_blind_holdout": False,
        "holdout_caveat": (
            "2025-2026 results were inspected while fixing execution semantics; "
            "the period is causal for each simulated decision but no longer a "
            "single-touch blind holdout. Require a forward shadow after 2026-12-01."
        ),
        "data_panel_sha256": manifest["panel"]["sha256"],
        "policy_sha256": sha256_file(OUTPUT_DIR / "policy.json"),
    }
    write_json(OUTPUT_DIR / "split_manifest.json", split_manifest)

    result = {
        "schema": "laya-gold-timing-evaluation-v2",
        "status": "exploratory_verified",
        "research_only": True,
        "trade_execution": False,
        "policy": asdict(policy),
        "cases": cases,
        "train": {
            **run_tactical(
                panel, policy, start=TRAIN_START, end=TRAIN_END
            ).metrics,
        },
        "test": full.metrics,
        "split_manifest": split_manifest,
        "acceptance": acceptance,
        "data_manifest": {
            "path": str((DATA_DIR / "manifest.json").relative_to(ROOT)),
            "sha256": sha256_file(DATA_DIR / "manifest.json"),
        },
    }
    write_json(OUTPUT_DIR / "summary.json", result)
    write_summary_markdown(result, full)
    return result


def write_summary_markdown(result: dict[str, Any], full: SimulationResult) -> None:
    cases = result["cases"]
    labels = {
        "laya_core10_tactical5": "Laya：10%战略 + 最多5%战术",
        "macro_only_core10_tactical5": "宏观/趋势：10% + 最多5%",
        "core_gold_10pct": "初始黄金10%，不再平衡",
        "static_gold_15pct": "初始黄金15%，不再平衡",
        "bond_only": "债券ETF 100%",
        "stress_fees": "Laya：0.60%申购 + 1.50%赎回压力测试",
    }
    lines = [
        "# Laya 黄金配置 v2",
        "",
        "研究用途，仅输出人工复核信号；不连接券商、不自动下单，不改变 Gate。",
        "",
        f"- 训练：{TRAIN_START} 至 {TRAIN_END}",
        f"- 测试：{TEST_START} 至 {TEST_END}",
        "- 标的：`000216` 黄金ETF联接A；非黄金资产：`511010` 国债ETF。",
        "- 战略仓初始 10%，拉雅不能以卖出清空；战术仓最多 5%。"
        "新订单目标上限 15%，价格漂移允许到 15.5%，"
        "越线触发减仓，避免每天产生不足最低交易额的微调。",
        "- 信号在 T 日收盘后形成，下一可用净值日成交；同日研报不可见。",
        "- FRED 可得性滞后：实际利率 2 个工作日，H.10 美元/人民币序列 5 个工作日；"
        "超过 14 天的宏观值视为失效。",
        "- 目标为扣费后的年化 `mean(log(1+r))`，同时报告回撤、换手和随机安慰剂。",
        "- 主场景按 0.06% 申购、0.10% 赎回建模；压力场景另按 0.60% 和 1.50% 重算。",
        "",
        "| 方案 | 总收益 | 年化 | 年化对数增长 | Sharpe | 最大回撤 | 年换手 | 交易数 | 平均黄金仓位 | 最大黄金仓位 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key, label in labels.items():
        row = cases[key]
        lines.append(
            f"| {label} | {row['total_return']:.2%} | "
            f"{row['annualized_return']:.2%} | "
            f"{row['annualized_log_growth']:.2%} | {row['sharpe']:.3f} | "
            f"{row['max_drawdown']:.2%} | {row['annualized_turnover']:.2f} | "
            f"{row['trade_count']} | {row['average_total_gold_weight']:.2%} | "
            f"{row['max_total_gold_weight']:.2%} |"
        )
    acceptance = result["acceptance"]
    laya_increment = (
        result["test"]["annualized_log_growth"]
        - cases["macro_only_core10_tactical5"]["annualized_log_growth"]
    )
    if (
        acceptance["beats_core_10pct"]
        and acceptance["beats_static_15pct"]
        and acceptance["beats_macro_only"]
        and acceptance["beats_random_median"]
    ):
        verdict = "现有样本支持继续做独立复现，但仍不足以实盘"
    elif acceptance["beats_core_10pct"] and acceptance["beats_static_15pct"]:
        verdict = "宏观/趋势叠加有研究价值，但拉雅没有提供可证明的增量"
    else:
        verdict = "现有样本不足以证明主动择时有稳定增量"
    reasons = sorted({trade["reason"] for trade in full.trades})
    lines.extend(
        [
            "",
            "## 交易规则",
            "",
            "- 战略 10% 从初始建仓后不因信号卖出。",
            "- 评分权重：黄金趋势 40%、美国实际利率 20%、广义美元 15%、"
            "人民币汇率 5%、Laya 20%；任一必需项缺失时不新增判断。",
            "- 综合评分转强时把战术仓从 0 调到最多 5%；评分转弱时先退战术仓。",
            "- 战术仓盈利且评分转弱，原因标记为 `take_profit`；亏损退出标记为 `tactical_exit`。",
            "- 可选跟踪止盈仅在盈利时生效；7 天最短持有期用于避免短期赎回费。",
            "- 数据缺失、Laya 过期或宏观值过旧时保持原战术仓，不猜方向。",
            "- 人工查询入口：`python scripts/laya_gold_timing_v2.py recommend "
            "--portfolio-value 10000 --gold-value 1000`，可另传 "
            "`--tactical-cost`、`--tactical-peak-price` 和 `--last-buy-date`。",
            "",
            f"测试期实际出现的退出/进入原因：{', '.join(reasons) if reasons else '无交易'}。",
            "",
            f"对 200 条固定随机评分安慰剂，本策略收益分位为 "
            f"{acceptance['random_placebo_percentile']:.1%}。",
            (
                "Laya 相对“仅宏观/趋势”的年化复利差为 "
                f"{laya_increment:.2%}。"
            ),
            "",
            f"结论：{verdict}。即使某项回测胜出，也仍是 research-only，"
            "不能据此自动交易或解除生产 Gate。",
            "",
            "## 数据入口",
            "",
            "- `spot_hist_sge(Au99.99)`：沿用项目 AKShare 文档所描述的上海黄金交易所"
            " `Dailyhq` 数据源；保存原始 JSON。",
            "- `bond_zh_us_rate`：沿用项目 AKShare 文档所描述的东方财富中美国债收益率"
            "分页接口；保存每页原始响应。",
            "- `000216`、`511010`：沿用 AKShare 开放式基金净值入口所对应的东方财富"
            " `pingzhongdata` 序列，按上海时区解析日期。",
            "- `DFII10`：FRED 美国 10 年期 TIPS 实际收益率，是新增宏观接口。",
            "- `DTWEXBGS`：FRED 广义贸易加权美元指数，是新增宏观接口；它不是 DXY。",
            "- `DEXCHUS`：FRED 美元兑人民币汇率，是新增宏观接口。",
            "- 原始响应、最终 URL、抓取时间、传输方式和 SHA-256 位于"
            " `data/research/laya_gold_macro_v1/raw/sources.json`。",
            "",
            "## 已知边界",
            "",
            "- Laya 截止到本地冻结预测文件的最后日期；预测文件不覆盖时，战术层只保持原仓位。",
            "- 基础 Laya 模型的预训练语料截止时间无法从本地完整证明，可能仍有预训练信息泄漏风险。",
            "- 2025-2026 已在本轮实现与执行语义修正过程中被查看，因此是逐决策因果回放，"
            "但不再是只查看一次的纯净盲测；独立证据必须来自 2026-12-01 之后的影子运行。",
            "- FRED 滞后是保守约定，不替代对每条序列实际发布时间和修订历史的核验。",
            "- 国际金价、上海金溢价、央行购金、ETF 流量、期货持仓和期权数据尚未纳入；"
            "这些属于下一轮增量验证，不是当前结论的隐含输入。",
            "- 模型使用收盘/净值成交的理想化假设，未模拟申购确认、巨额限制、平台停售和盘中滑点。",
            "- 基金申购优惠费率和持有期赎回费率需在每次执行前按实际渠道复核。",
            "- 本模块没有使用 A 股、黄金股、期货或杠杆资产。",
            "",
        ]
    )
    write_text(OUTPUT_DIR / "summary.md", "\n".join(lines))


def _latest_recommendation(
    panel: Sequence[dict[str, Any]],
    policy: StrategyPolicy,
    *,
    portfolio_value: float,
    gold_value: float,
    tactical_cost: float | None,
    tactical_peak_price: float | None,
    last_buy_date: date | None,
    score_key: str = "full_score",
) -> dict[str, Any]:
    if portfolio_value <= 0 or not 0 <= gold_value <= portfolio_value + 1e-8:
        raise ValueError("invalid portfolio values")
    row = panel[-1]
    tactical_on = gold_value > portfolio_value * STRATEGIC_WEIGHT + 1e-8
    decision = _signal_decision(
        row,
        policy,
        tactical_on=tactical_on,
        tactical_cost=tactical_cost,
        peak_price=tactical_peak_price,
        last_buy_date=last_buy_date,
        score_key=score_key,
    )
    target_total_weight = STRATEGIC_WEIGHT + decision["target_tactical_weight"]
    target_value = portfolio_value * target_total_weight
    delta = target_value - gold_value
    minimum = max(policy.min_trade_amount, portfolio_value * policy.rebalance_band)
    if abs(delta) < minimum:
        action = "HOLD"
        amount = 0.0
        reason = (
            str(decision["reason"])
            if decision["reason"] in {"data_stale_hold", "no_entry_signal"}
            else "below_minimum_trade"
        )
    else:
        action = "BUY" if delta > 0 else "SELL"
        amount = abs(delta)
        reason = str(decision["reason"])
        if action == "SELL" and gold_value - STRATEGIC_WEIGHT * portfolio_value <= 0:
            action = "HOLD"
            amount = 0.0
            reason = "strategic_core_cannot_sell"
    return {
        "schema": "laya-gold-recommendation-v2",
        "as_of": row["date"].isoformat(),
        "research_only": True,
        "execution": "next available NAV close; manual review required",
        "instrument": "000216",
        "score_key": score_key,
        "score": decision["score"],
        "laya_report_count_60d": row["laya_report_count"],
        "laya_last_report_age_days": row["laya_last_report_age_days"],
        "action": action,
        "buy_amount": round(amount, 2) if action == "BUY" else 0.0,
        "sell_amount": round(amount, 2) if action == "SELL" else 0.0,
        "target_total_gold_weight": round(target_total_weight, 10),
        "target_strategic_weight": STRATEGIC_WEIGHT,
        "target_tactical_weight": round(
            float(decision["target_tactical_weight"]), 10
        ),
        "reason": reason,
        "take_profit_rule": (
            "take-profit only reduces the tactical sleeve when the causal score "
            "weakens or a profitable trailing stop triggers; strategic 10% stays"
        ),
    }


def verify_artifacts(
    panel: Sequence[dict[str, Any]],
    policy: StrategyPolicy,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    expected_panel_hash = manifest["panel"]["sha256"]
    actual_panel_hash = sha256_file(CLEAN_DIR / "daily_panel.csv")
    overlap = _report_id_split()
    ages = [
        value
        for row in panel
        for key in (
            "sge_age_days",
            "real_yield_age_days",
            "broad_dollar_age_days",
            "usdcny_age_days",
            "laya_last_report_age_days",
        )
        if (value := row.get(key)) is not None
    ]
    checks = {
        "panel_hash_matches": expected_panel_hash == actual_panel_hash,
        "zero_train_test_report_overlap": overlap["report_id_overlap"] == 0,
        "strategic_weight_is_10pct": STRATEGIC_WEIGHT == 0.10,
        "max_total_weight_is_15pct": MAX_TOTAL_GOLD_WEIGHT == 0.15,
        "tactical_policy_within_5pct": policy.tactical_weight <= 0.05,
        "train_ends_before_test": TRAIN_END < TEST_START,
        "same_day_report_disallowed": not manifest["availability_rules"][
            "same_day_report_visible"
        ],
        "fred_lags_meet_minimum": all(
            int(manifest["availability_rules"]["fred_lag_business_days"].get(key, -1))
            >= minimum
            for key, minimum in (("DFII10", 2), ("DTWEXBGS", 5), ("DEXCHUS", 5))
        ),
        "no_equity_instrument": manifest["instrument"]["equity_exposure"] is False,
        "no_weekend_rows": all(row["date"].weekday() < 5 for row in panel),
        "no_negative_information_ages": all(int(age) >= 0 for age in ages),
        "sge_never_older_than_3_days": all(
            row["sge_age_days"] is None or row["sge_age_days"] <= 3
            for row in panel
        ),
        "macro_never_older_than_14_days": all(
            row.get(key) is None or row[key] <= 14
            for row in panel
            for key in (
                "real_yield_age_days",
                "broad_dollar_age_days",
                "usdcny_age_days",
            )
        ),
        "laya_never_same_day": all(
            row["laya_report_count"] == 0
            or (
                row["laya_last_report_age_days"] is not None
                and row["laya_last_report_age_days"] >= 1
            )
            for row in panel
        ),
        "panel_dates_increasing": all(
            panel[index - 1]["date"] < panel[index]["date"]
            for index in range(1, len(panel))
        ),
    }
    failed = [name for name, passed in checks.items() if not passed]
    result = {
        "schema": "laya-gold-timing-verification-v2",
        "status": "PASS" if not failed else "FAIL",
        "checks": checks,
        "failed": failed,
        "research_only": True,
        "gate_changed": False,
        "positions_db_changed": False,
    }
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    write_json(OUTPUT_DIR / "verification.json", result)
    if failed:
        raise DataError(f"artifact verification failed: {failed}")
    return result


def write_directory_checksums(directory: Path) -> None:
    checksum_lines = []
    for path in sorted(directory.rglob("*")):
        if path.is_file() and path.name != "SHA256SUMS.txt":
            checksum_lines.append(
                f"{sha256_file(path)}  {path.relative_to(directory).as_posix()}"
            )
    write_text(directory / "SHA256SUMS.txt", "\n".join(checksum_lines) + "\n")


def run_pipeline(*, refresh: bool = False) -> dict[str, Any]:
    fetch_sources(refresh=refresh)
    panel = build_panel()
    manifest = write_panel_and_manifest(panel)
    policy, training_grid = fit_policy(panel)
    freeze_policy(panel, policy, training_grid, manifest)
    result = evaluate(panel, policy, manifest)
    verify_artifacts(panel, policy, manifest)
    recommendation = _latest_recommendation(
        panel,
        policy,
        portfolio_value=10_000.0,
        gold_value=1_500.0,
        tactical_cost=float(panel[-1]["fund_nav"]),
        tactical_peak_price=float(panel[-1]["fund_nav"]),
        last_buy_date=None,
    )
    write_json(OUTPUT_DIR / "recommendation.json", recommendation)
    write_directory_checksums(OUTPUT_DIR)
    return {
        "policy": asdict(policy),
        "data_manifest": manifest,
        "evaluation": result,
        "recommendation": recommendation,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=(
            "fetch",
            "build-panel",
            "fit",
            "evaluate",
            "recommend",
            "run",
            "verify",
        ),
        nargs="?",
        default="run",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="re-fetch raw sources even when the source manifest exists",
    )
    parser.add_argument("--portfolio-value", type=float, default=10_000.0)
    parser.add_argument("--gold-value", type=float, default=1_500.0)
    parser.add_argument("--tactical-cost", type=float)
    parser.add_argument("--tactical-peak-price", type=float)
    parser.add_argument("--last-buy-date", type=date.fromisoformat)
    args = parser.parse_args()

    if args.command == "fetch":
        manifest = fetch_sources(refresh=args.refresh)
        print(json.dumps({"status": "PASS", "sources": len(manifest["sources"])}))
        return
    if args.command == "build-panel":
        fetch_sources(refresh=args.refresh)
        panel = build_panel()
        manifest = write_panel_and_manifest(panel)
        print(
            json.dumps(
                {
                    "status": "PASS",
                    "rows": manifest["panel"]["rows"],
                    "start": manifest["panel"]["start"],
                    "end": manifest["panel"]["end"],
                    "sha256": manifest["panel"]["sha256"],
                }
            )
        )
        return
    if args.command == "fit":
        fetch_sources(refresh=False)
        panel = build_panel()
        manifest = write_panel_and_manifest(panel)
        policy, grid = fit_policy(panel)
        freeze_policy(panel, policy, grid, manifest)
        print(json.dumps({"status": "PASS", "policy": asdict(policy)}))
        return
    if args.command == "evaluate":
        panel = build_panel()
        manifest = _read_json(DATA_DIR / "manifest.json")
        policy_payload = _read_json(OUTPUT_DIR / "policy.json")
        policy = StrategyPolicy(**policy_payload["parameters"])
        result = evaluate(panel, policy, manifest)
        print(json.dumps({"status": "PASS", "test": result["test"]}))
        return
    if args.command == "verify":
        panel = build_panel()
        manifest = _read_json(DATA_DIR / "manifest.json")
        policy_payload = _read_json(OUTPUT_DIR / "policy.json")
        policy = StrategyPolicy(**policy_payload["parameters"])
        result = verify_artifacts(panel, policy, manifest)
        print(json.dumps(result))
        return
    if args.command == "recommend":
        panel = build_panel()
        policy_payload = _read_json(OUTPUT_DIR / "policy.json")
        policy = StrategyPolicy(**policy_payload["parameters"])
        result = _latest_recommendation(
            panel,
            policy,
            portfolio_value=args.portfolio_value,
            gold_value=args.gold_value,
            tactical_cost=args.tactical_cost,
            tactical_peak_price=args.tactical_peak_price,
            last_buy_date=args.last_buy_date,
        )
        write_json(OUTPUT_DIR / "recommendation.json", result)
        write_directory_checksums(OUTPUT_DIR)
        print(json.dumps(result, ensure_ascii=False))
        return

    result = run_pipeline(refresh=args.refresh)
    print(
        json.dumps(
            {
                "status": "PASS",
                "policy": result["policy"],
                "test": result["evaluation"]["test"],
                "acceptance": result["evaluation"]["acceptance"],
                "recommendation": result["recommendation"],
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
