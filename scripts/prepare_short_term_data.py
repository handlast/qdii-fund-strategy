"""Prepare reproducible daily market data for the short-term ETF scanner.

The default run is offline. It reads the local domestic ETF CSVs, normalizes
columns, rejects invalid market rows, de-duplicates by ETF and trading date,
and writes clean per-ETF CSVs plus an auditable manifest.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sqlite3
import statistics
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_ROOT = ROOT / "data"
DEFAULT_OUTPUT_ROOT = DEFAULT_DATA_ROOT / "short_term"
DEFAULT_REGISTRY = DEFAULT_DATA_ROOT / "research" / "unified_etf_registry.json"
SCHEMA_VERSION = "short-term-etf-clean-v1"

STANDARD_FIELDS = (
    "date",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "amount",
)
PRICE_FIELDS = ("open", "high", "low", "close")
OUTPUT_FIELDS = (
    "instrument_id",
    "etf_name",
    *STANDARD_FIELDS,
    "missing_fields",
    "source_name",
)

_NORMALIZED_ALIASES = {
    "date": {
        "date",
        "datetime",
        "timestamp",
        "time",
        "day",
        "日期",
        "交易日期",
        "时间",
    },
    "open": {"open", "开盘", "开盘价"},
    "high": {"high", "最高", "最高价"},
    "low": {"low", "最低", "最低价"},
    "close": {"close", "收盘", "收盘价"},
    "volume": {"volume", "vol", "成交量", "成交数量"},
    "amount": {
        "amount",
        "turnover",
        "turnovervalue",
        "成交额",
        "成交金额",
        "成交总值",
    },
    "instrument_id": {
        "etfcode",
        "code",
        "symbol",
        "基金代码",
        "证券代码",
        "代码",
    },
    "etf_name": {"etfname", "name", "基金名称", "证券名称", "名称"},
}

# The project backfill defines these local aliases. US-listed SPY/QQQ/RSP are
# deliberately outside the A-share exchange-traded ETF scope for this task.
DOMESTIC_RAW_ETFS = {
    "hs300": ("510300", "沪深300ETF"),
    "zz500": ("510500", "中证500ETF"),
    "sz50": ("510050", "上证50ETF"),
    "cyb": ("159915", "创业板ETF"),
    "gold": ("518880", "黄金ETF"),
    "nasdaq": ("513100", "纳指ETF"),
    "kgi": ("513050", "中概互联ETF"),
}
EXCLUDED_US_ETF_SOURCES = ("spy.csv", "qqq.csv", "rsp.csv")
RESEARCH_PRICE_ROOTS = (
    DEFAULT_DATA_ROOT / "research" / "etf_hfq_2019_2022",
    DEFAULT_DATA_ROOT / "research" / "etf_hfq_2023_2026",
)
PROTECTED_DB_NAMES = {"positions.db", "positions.db-shm", "positions.db-wal"}


class PreparationError(RuntimeError):
    """Raised when a source cannot be interpreted without guessing."""


@dataclass(frozen=True)
class SourceSpec:
    path: Path
    instrument_id: str
    etf_name: str
    source_kind: str
    priority: int


@dataclass
class CsvCleanResult:
    spec: SourceSpec
    fieldnames: list[str]
    missing_fields: list[str]
    accepted_rows: list[dict[str, Any]]
    rejected_rows: list[dict[str, Any]]
    raw_rows: int


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _canonical_header(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).strip().casefold()
    return re.sub(r"[\s_\-./]+", "", text)


def _canonical_column_map(fieldnames: Sequence[str]) -> dict[str, str]:
    canonical_map: dict[str, str] = {}
    for fieldname in fieldnames:
        normalized = _canonical_header(fieldname)
        for canonical, aliases in _NORMALIZED_ALIASES.items():
            if normalized in {_canonical_header(alias) for alias in aliases}:
                if canonical in canonical_map:
                    raise PreparationError(
                        f"columns {canonical_map[canonical]!r} and {fieldname!r} "
                        f"both map to {canonical!r}"
                    )
                canonical_map[canonical] = fieldname
                break
    return canonical_map


def _parse_date(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError("missing_date")
    iso_candidate = text[:10] if len(text) >= 10 else text
    for fmt, candidate in (
        ("%Y-%m-%d", iso_candidate),
        ("%Y/%m/%d", text),
        ("%Y%m%d", text),
    ):
        try:
            return datetime.strptime(candidate, fmt).date().isoformat()
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("invalid_date") from exc
    return parsed.date().isoformat()


def _parse_number(value: Any, field: str) -> float:
    text = str(value or "").strip().replace(",", "")
    if not text or text.casefold() in {"nan", "none", "null", "--", "-"}:
        raise ValueError(f"missing_{field}")
    try:
        number = float(text)
    except ValueError as exc:
        raise ValueError(f"invalid_{field}") from exc
    if not math.isfinite(number):
        raise ValueError(f"invalid_{field}")
    return number


def _row_source(view: SourceSpec, data_root: Path) -> str:
    try:
        return view.path.resolve().relative_to(data_root.resolve()).as_posix()
    except ValueError:
        return view.path.resolve().as_posix()


def clean_csv_file(
    spec: SourceSpec, data_root: Path = DEFAULT_DATA_ROOT
) -> CsvCleanResult:
    """Read and validate one ETF CSV without imputing absent fields."""

    if not spec.path.is_file():
        raise PreparationError(f"source CSV does not exist: {spec.path}")
    try:
        handle = spec.path.open("r", encoding="utf-8-sig", newline="")
    except OSError as exc:
        raise PreparationError(f"cannot open source CSV: {spec.path}") from exc

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    raw_rows = 0
    with handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        if not fieldnames:
            raise PreparationError(f"source CSV has no header: {spec.path}")
        canonical_map = _canonical_column_map(fieldnames)
        missing_required = {"date", "close"} - set(canonical_map)
        if missing_required:
            missing = ", ".join(sorted(missing_required))
            raise PreparationError(
                f"source CSV lacks required column(s) {missing}: {spec.path}"
            )

        missing_fields = [
            field for field in STANDARD_FIELDS if field not in canonical_map
        ]
        for raw in reader:
            if not any(str(value or "").strip() for value in raw.values()):
                continue
            raw_rows += 1
            row_number = reader.line_num
            if None in raw:
                rejected.append(
                    {
                        "source_path": _row_source(spec, data_root),
                        "source_line": row_number,
                        "instrument_id": spec.instrument_id,
                        "date": "",
                        "reason": "extra_columns",
                        "details": str(raw[None]),
                    }
                )
                continue

            try:
                date_text = _parse_date(raw[canonical_map["date"]])
            except ValueError as exc:
                rejected.append(
                    {
                        "source_path": _row_source(spec, data_root),
                        "source_line": row_number,
                        "instrument_id": spec.instrument_id,
                        "date": "",
                        "reason": str(exc),
                        "details": str(raw.get(canonical_map["date"], "")),
                    }
                )
                continue

            instrument_id = spec.instrument_id
            etf_name = spec.etf_name
            if "instrument_id" in canonical_map:
                instrument_id = str(raw[canonical_map["instrument_id"]] or "").strip()
            if "etf_name" in canonical_map:
                etf_name = str(raw[canonical_map["etf_name"]] or "").strip()
                if not etf_name:
                    etf_name = spec.etf_name

            if not re.fullmatch(r"\d{6}", instrument_id):
                rejected.append(
                    {
                        "source_path": _row_source(spec, data_root),
                        "source_line": row_number,
                        "instrument_id": instrument_id,
                        "date": date_text,
                        "reason": "invalid_instrument_id",
                        "details": instrument_id,
                    }
                )
                continue

            numeric: dict[str, float | None] = {}
            row_errors: list[str] = []
            for field in (*PRICE_FIELDS, "volume", "amount"):
                if field not in canonical_map:
                    numeric[field] = None
                    continue
                try:
                    numeric[field] = _parse_number(raw[canonical_map[field]], field)
                except ValueError as exc:
                    numeric[field] = None
                    row_errors.append(str(exc))

            for field in PRICE_FIELDS:
                value = numeric[field]
                if value is not None and value <= 0:
                    row_errors.append(f"nonpositive_price:{field}")
            for field in ("volume", "amount"):
                value = numeric[field]
                if value is not None and value < 0:
                    row_errors.append(f"negative_{field}")

            high = numeric["high"]
            low = numeric["low"]
            close = numeric["close"]
            if high is not None and low is not None and high < low:
                row_errors.append("high_below_low")
            if (
                high is not None
                and low is not None
                and close is not None
                and not low <= close <= high
            ):
                row_errors.append("close_outside_low_high")

            if row_errors:
                rejected.append(
                    {
                        "source_path": _row_source(spec, data_root),
                        "source_line": row_number,
                        "instrument_id": instrument_id,
                        "date": date_text,
                        "reason": ";".join(row_errors),
                        "details": json.dumps(
                            {
                                field: raw.get(canonical_map[field], "")
                                for field in (*STANDARD_FIELDS,)
                                if field in canonical_map
                            },
                            ensure_ascii=False,
                            sort_keys=True,
                        ),
                    }
                )
                continue

            accepted.append(
                {
                    "instrument_id": instrument_id,
                    "etf_name": etf_name,
                    "date": date_text,
                    **numeric,
                    "missing_fields": ",".join(missing_fields),
                    "source_name": _row_source(spec, data_root),
                    "source_priority": spec.priority,
                    "source_line": row_number,
                }
            )

    if raw_rows == 0:
        raise PreparationError(f"source CSV has no data rows: {spec.path}")
    return CsvCleanResult(
        spec=spec,
        fieldnames=fieldnames,
        missing_fields=missing_fields,
        accepted_rows=accepted,
        rejected_rows=rejected,
        raw_rows=raw_rows,
    )


def deduplicate_rows(
    rows: Iterable[dict[str, Any]],
    *,
    data_root: Path = DEFAULT_DATA_ROOT,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep the last valid row for each ETF/date and log every dropped duplicate."""

    kept: dict[tuple[str, str], dict[str, Any]] = {}
    duplicates: list[dict[str, Any]] = []
    for row in rows:
        key = (str(row["instrument_id"]), str(row["date"]))
        prior = kept.get(key)
        if prior is not None:
            duplicates.append(
                {
                    "source_path": row["source_name"],
                    "source_line": row["source_line"],
                    "instrument_id": row["instrument_id"],
                    "date": row["date"],
                    "reason": "duplicate_date",
                    "details": (
                        f"kept_source={prior['source_name']}:{prior['source_line']}"
                    ),
                }
            )
        kept[key] = row
    accepted = sorted(
        kept.values(), key=lambda row: (row["instrument_id"], row["date"])
    )
    return accepted, duplicates


def _mean_last_nonempty(rows: Sequence[Mapping[str, Any]], field: str) -> float | None:
    relevant = [rows[index] for index in range(max(0, len(rows) - 20), len(rows))]
    values = [
        float(row[field])
        for row in relevant
        if row.get(field) is not None and math.isfinite(float(row[field]))
    ]
    return sum(values) / len(values) if values else None


def _format_number(value: Any) -> str:
    if value is None:
        return ""
    return format(float(value), ".12g")


def _write_csv(
    path: Path, fieldnames: Sequence[str], rows: Iterable[Mapping[str, Any]]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fieldnames})


def _analyze_instrument(
    rows: list[dict[str, Any]],
    calendar: Sequence[str],
    *,
    gap_threshold: float,
    volume_multiplier: float,
) -> tuple[list[str], list[dict[str, Any]]]:
    dates = {row["date"] for row in rows}
    first_date, last_date = rows[0]["date"], rows[-1]["date"]
    missing_dates = [
        day for day in calendar if first_date <= day <= last_date and day not in dates
    ]

    anomalies: list[dict[str, Any]] = []
    recent_volumes: list[float] = []
    previous_close: float | None = None
    for row in rows:
        gap_basis = (
            "open_to_previous_close" if row["open"] is not None else "close_to_close"
        )
        current_gap_price = row["open"] if row["open"] is not None else row["close"]
        if previous_close and current_gap_price is not None:
            gap = float(current_gap_price) / previous_close - 1.0
            if abs(gap) >= gap_threshold:
                anomalies.append(
                    {
                        "instrument_id": row["instrument_id"],
                        "date": row["date"],
                        "type": "price_gap",
                        "observed_value": gap,
                        "threshold": gap_threshold,
                        "details": gap_basis,
                    }
                )

        volume = row["volume"]
        if volume is not None:
            volume = float(volume)
            if volume == 0:
                anomalies.append(
                    {
                        "instrument_id": row["instrument_id"],
                        "date": row["date"],
                        "type": "zero_volume",
                        "observed_value": 0.0,
                        "threshold": 0.0,
                        "details": "valid row retained",
                    }
                )
            elif len(recent_volumes) >= 10:
                baseline = statistics.median(recent_volumes[-20:])
                if baseline > 0 and volume >= volume_multiplier * baseline:
                    anomalies.append(
                        {
                            "instrument_id": row["instrument_id"],
                            "date": row["date"],
                            "type": "volume_spike",
                            "observed_value": volume,
                            "threshold": volume_multiplier * baseline,
                            "details": f"{volume_multiplier:g}x_prior20_median",
                        }
                    )
            recent_volumes.append(volume)

        if row["close"] is not None:
            previous_close = float(row["close"])
    return missing_dates, anomalies


def _load_registry(path: Path) -> dict[str, str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PreparationError(f"cannot read ETF registry: {path}") from exc
    entries = payload.get("etfs")
    if not isinstance(entries, list):
        raise PreparationError("ETF registry must contain an etfs list")
    result: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise PreparationError("ETF registry entry must be an object")
        code = str(entry.get("etf_code", "")).strip()
        name = str(entry.get("etf_name", "")).strip()
        if not re.fullmatch(r"\d{6}", code) or not name:
            raise PreparationError(f"invalid ETF registry entry: {entry!r}")
        if code in result:
            raise PreparationError(f"duplicate ETF registry code: {code}")
        result[code] = name
    if not result:
        raise PreparationError("ETF registry is empty")
    result.setdefault("511010", "国债ETF")
    return result


def default_sources(
    data_root: Path, registry_path: Path
) -> tuple[list[SourceSpec], list[str]]:
    registry = _load_registry(registry_path)
    specs: list[SourceSpec] = []
    skipped: list[str] = []
    priority = 0

    raw_dir = data_root / "raw" / "market" / "etf"
    for alias, (code, name) in DOMESTIC_RAW_ETFS.items():
        path = raw_dir / f"{alias}.csv"
        if path.is_file():
            specs.append(SourceSpec(path, code, name, "local_ohlcv_csv", priority))
            priority += 1
        else:
            skipped.append(f"{path}: configured domestic ETF cache is absent")
    for name in EXCLUDED_US_ETF_SOURCES:
        path = raw_dir / name
        if path.is_file():
            skipped.append(
                f"{path}: US-listed ETF excluded from the CN exchange-traded scope"
            )

    for research_root in RESEARCH_PRICE_ROOTS:
        if not research_root.is_dir():
            skipped.append(
                f"{research_root}: research ETF snapshot directory is absent"
            )
            continue
        for path in sorted(research_root.glob("*.csv")):
            stem = path.stem
            if stem in registry:
                specs.append(
                    SourceSpec(
                        path,
                        stem,
                        registry[stem],
                        "code_close_snapshot",
                        priority,
                    )
                )
                priority += 1
            elif stem == "etf_hfq_close":
                skipped.append(
                    f"{path}: wide aggregate skipped to avoid duplicating per-ETF sources"
                )
            elif re.fullmatch(r"\d{6}", stem):
                skipped.append(f"{path}: ETF code is outside the configured registry")
    return specs, skipped


def _scan_databases(data_root: Path) -> tuple[list[dict[str, Any]], list[str]]:
    databases: list[dict[str, Any]] = []
    protected: list[str] = []
    candidates = sorted(
        path
        for path in data_root.rglob("*")
        if path.is_file()
        and (
            path.suffix.casefold() in {".db", ".sqlite", ".sqlite3"}
            or path.name.casefold().endswith((".db", ".sqlite", ".sqlite3"))
        )
    )
    for path in candidates:
        relative = path.relative_to(data_root).as_posix()
        if (
            path.name.casefold() in PROTECTED_DB_NAMES
            or path.name.casefold().startswith("positions.db")
        ):
            protected.append(relative)
            continue
        record: dict[str, Any] = {
            "path": relative,
            "bytes": path.stat().st_size,
            "tables": [],
            "market_like_tables": [],
            "status": "scanned",
        }
        try:
            uri = f"{path.resolve().as_uri()}?mode=ro"
            with sqlite3.connect(uri, uri=True, timeout=2.0) as connection:
                tables = [
                    str(row[0])
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master "
                        "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                    )
                ]
                for table in tables:
                    quoted = table.replace('"', '""')
                    columns = [
                        str(row[1])
                        for row in connection.execute(f'PRAGMA table_info("{quoted}")')
                    ]
                    record["tables"].append({"name": table, "columns": columns})
                    canonical = {_canonical_header(column) for column in columns}
                    date_like = {
                        _canonical_header(alias)
                        for aliases in (_NORMALIZED_ALIASES["date"],)
                        for alias in aliases
                    }
                    close_like = {
                        _canonical_header(alias)
                        for alias in _NORMALIZED_ALIASES["close"]
                    }
                    if canonical & date_like and canonical & close_like:
                        record["market_like_tables"].append(table)
        except sqlite3.Error as exc:
            record["status"] = "unreadable"
            record["error"] = f"{type(exc).__name__}: {exc}"
        databases.append(record)
    return databases, protected


def _scan_cache(data_root: Path) -> dict[str, Any]:
    cache_root = data_root / "cache"
    files = sorted(path for path in cache_root.rglob("*") if path.is_file())
    market_suffixes = {".csv", ".parquet", ".feather"}
    market_files = [
        path.relative_to(data_root).as_posix()
        for path in files
        if path.suffix.casefold() in market_suffixes
    ]
    return {
        "path": cache_root.relative_to(data_root).as_posix(),
        "files_scanned": len(files),
        "market_data_candidates": market_files,
        "status": "market_data_found" if market_files else "no_market_data",
    }


def prepare_short_term_data(
    *,
    data_root: Path = DEFAULT_DATA_ROOT,
    output_root: Path = DEFAULT_OUTPUT_ROOT,
    registry_path: Path = DEFAULT_REGISTRY,
    gap_threshold: float = 0.08,
    volume_multiplier: float = 5.0,
    liquidity_floor_cny: float = 20_000_000.0,
) -> dict[str, Any]:
    """Run the deterministic local ETF cleaning pipeline."""

    if not 0 < gap_threshold < 1:
        raise PreparationError("gap threshold must be between 0 and 1")
    if volume_multiplier <= 0:
        raise PreparationError("volume multiplier must be positive")
    if liquidity_floor_cny < 0:
        raise PreparationError("liquidity floor must be nonnegative")

    specs, skipped_sources = default_sources(data_root, registry_path)
    if not specs:
        raise PreparationError("no configured ETF price sources were found")

    all_valid_rows: list[dict[str, Any]] = []
    rejected_rows: list[dict[str, Any]] = []
    source_records: list[dict[str, Any]] = []
    for spec in specs:
        result = clean_csv_file(spec, data_root)
        all_valid_rows.extend(result.accepted_rows)
        rejected_rows.extend(result.rejected_rows)
        source_records.append(
            {
                "path": _row_source(spec, data_root),
                "sha256": _sha256(spec.path),
                "source_kind": spec.source_kind,
                "instrument_id": spec.instrument_id,
                "raw_rows": result.raw_rows,
                "valid_rows_before_dedupe": len(result.accepted_rows),
                "rejected_rows": len(result.rejected_rows),
                "present_columns": result.fieldnames,
                "missing_standard_fields": result.missing_fields,
            }
        )

    clean_rows, duplicates = deduplicate_rows(all_valid_rows, data_root=data_root)
    rejected_rows.extend(duplicates)
    if not clean_rows:
        raise PreparationError(
            "all ETF source rows were rejected; no clean data written"
        )

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in clean_rows:
        grouped[str(row["instrument_id"])].append(row)
    for rows in grouped.values():
        rows.sort(key=lambda row: str(row["date"]))

    calendar = sorted({str(row["date"]) for rows in grouped.values() for row in rows})
    clean_dir = output_root / "clean"
    clean_dir.mkdir(parents=True, exist_ok=True)

    missing_dates_rows: list[dict[str, str]] = []
    anomaly_rows: list[dict[str, Any]] = []
    instrument_records: list[dict[str, Any]] = []
    all_output_rows: list[dict[str, Any]] = []
    for code in sorted(grouped):
        rows = grouped[code]
        missing_dates, anomalies = _analyze_instrument(
            rows,
            calendar,
            gap_threshold=gap_threshold,
            volume_multiplier=volume_multiplier,
        )
        for day in missing_dates:
            missing_dates_rows.append({"instrument_id": code, "date": day})
        anomaly_rows.extend(anomalies)

        output_path = clean_dir / f"{code}.csv"
        _write_csv(output_path, OUTPUT_FIELDS, rows)
        output_rows = [
            {
                field: _format_number(row.get(field))
                if field in PRICE_FIELDS + ("volume", "amount")
                else row.get(field, "")
                for field in OUTPUT_FIELDS
            }
            for row in rows
        ]
        all_output_rows.extend(output_rows)

        avg_amount = _mean_last_nonempty(rows, "amount")
        avg_volume = _mean_last_nonempty(rows, "volume")
        if avg_amount is None:
            liquidity_status = "unverified_missing_amount"
        elif avg_amount >= liquidity_floor_cny:
            liquidity_status = "pass"
        else:
            liquidity_status = "below_min_20d_avg_amount"
        source_paths = sorted({str(row["source_name"]) for row in rows})
        missing_fields = sorted(
            {
                field
                for row in rows
                for field in str(row["missing_fields"]).split(",")
                if field
            }
        )
        rejected_for_code = sum(
            1 for row in rejected_rows if row["instrument_id"] == code
        )
        duplicate_for_code = sum(
            1
            for row in rejected_rows
            if row["instrument_id"] == code and row["reason"] == "duplicate_date"
        )
        instrument_records.append(
            {
                "instrument_id": code,
                "etf_name": rows[0]["etf_name"],
                "market": "CN_EXCHANGE",
                "asset_type": "ETF",
                "output_path": output_path.relative_to(output_root).as_posix(),
                "output_sha256": _sha256(output_path),
                "source_paths": source_paths,
                "start_date": rows[0]["date"],
                "end_date": rows[-1]["date"],
                "effective_rows": len(rows),
                "rejected_rows": rejected_for_code,
                "deduplicated_rows": duplicate_for_code,
                "missing_standard_fields": missing_fields,
                "missing_trading_day_count": len(missing_dates),
                "missing_trading_day_sample": missing_dates[:10],
                "last_20_avg_amount": avg_amount,
                "last_20_avg_volume": avg_volume,
                "liquidity_status": liquidity_status,
                "anomaly_count": len(anomalies),
            }
        )

    rejected_path = output_root / "rejected_rows.csv"
    missing_path = output_root / "missing_dates.csv"
    anomalies_path = output_root / "anomalies.csv"
    all_clean_path = clean_dir / "all_etf_daily.csv"
    _write_csv(
        rejected_path,
        (
            "source_path",
            "source_line",
            "instrument_id",
            "date",
            "reason",
            "details",
        ),
        rejected_rows,
    )
    _write_csv(missing_path, ("instrument_id", "date"), missing_dates_rows)
    _write_csv(
        anomalies_path,
        (
            "instrument_id",
            "date",
            "type",
            "observed_value",
            "threshold",
            "details",
        ),
        anomaly_rows,
    )
    _write_csv(all_clean_path, OUTPUT_FIELDS, all_output_rows)

    databases, protected_databases = _scan_databases(data_root)
    cache_scan = _scan_cache(data_root)
    reason_counts = Counter(
        reason for row in rejected_rows for reason in row["reason"].split(";")
    )
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "scope": "CN_EXCHANGE_LISTED_ETF_DAILY_MARKET_DATA_ONLY",
        "research_only": True,
        "network_calls": 0,
        "standard_columns": list(STANDARD_FIELDS),
        "rules": {
            "required_row_fields": ["date", "close"],
            "optional_fields": ["open", "high", "low", "volume", "amount"],
            "missing_optional_columns": "preserved_empty_and_listed_in_missing_fields",
            "duplicate_policy": "keep_last_valid_row_by_source_order_then_log",
            "price_rule": "all present price fields must be finite and positive",
            "ohlc_rules": [
                "high must be greater than or equal to low",
                "close must be inside low/high when all three are present",
            ],
            "volume_amount_rule": "present values must be finite and nonnegative",
            "price_gap_threshold": gap_threshold,
            "volume_spike_multiplier": volume_multiplier,
            "liquidity_floor_cny_20d_avg_amount": liquidity_floor_cny,
        },
        "input_roots": {
            "data_root": str(data_root.resolve()),
            "registry": {
                "path": str(registry_path.resolve()),
                "sha256": _sha256(registry_path),
            },
        },
        "sources": source_records,
        "skipped_sources": skipped_sources,
        "database_scan": {
            "databases": databases,
            "protected_databases_excluded": protected_databases,
        },
        "cache_scan": cache_scan,
        "summary": {
            "source_files": len(source_records),
            "raw_rows": sum(record["raw_rows"] for record in source_records),
            "valid_rows_before_dedupe": len(all_valid_rows),
            "invalid_rows_rejected": len(rejected_rows) - len(duplicates),
            "duplicates_dropped": len(duplicates),
            "rejected_rows_total": len(rejected_rows),
            "clean_rows": len(clean_rows),
            "instrument_count": len(instrument_records),
            "start_date": calendar[0],
            "end_date": calendar[-1],
            "rejection_reason_counts": dict(sorted(reason_counts.items())),
        },
        "instruments": instrument_records,
        "logs": {
            "rejected_rows": {
                "path": rejected_path.relative_to(output_root).as_posix(),
                "sha256": _sha256(rejected_path),
            },
            "missing_dates": {
                "path": missing_path.relative_to(output_root).as_posix(),
                "sha256": _sha256(missing_path),
            },
            "anomalies": {
                "path": anomalies_path.relative_to(output_root).as_posix(),
                "sha256": _sha256(anomalies_path),
            },
            "combined_clean_csv": {
                "path": all_clean_path.relative_to(output_root).as_posix(),
                "sha256": _sha256(all_clean_path),
            },
        },
    }
    manifest_path = output_root / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=DEFAULT_DATA_ROOT)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)
    parser.add_argument("--gap-threshold", type=float, default=0.08)
    parser.add_argument("--volume-multiplier", type=float, default=5.0)
    parser.add_argument("--liquidity-floor-cny", type=float, default=20_000_000.0)
    args = parser.parse_args(argv)
    try:
        manifest = prepare_short_term_data(
            data_root=args.data_root,
            output_root=args.output_root,
            registry_path=args.registry,
            gap_threshold=args.gap_threshold,
            volume_multiplier=args.volume_multiplier,
            liquidity_floor_cny=args.liquidity_floor_cny,
        )
    except (OSError, ValueError, PreparationError) as exc:
        print(f"short-term ETF preparation blocked: {exc}")
        return 2
    summary = manifest["summary"]
    print(
        "short-term ETF preparation: "
        f"instruments={summary['instrument_count']}, "
        f"raw={summary['raw_rows']}, clean={summary['clean_rows']}, "
        f"rejected={summary['rejected_rows_total']}, "
        f"duplicates={summary['duplicates_dropped']}, "
        f"output={args.output_root.resolve()}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
