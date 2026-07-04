"""Audit coverage for daily signal factor inputs.

Outputs:
    results/signal_factor_coverage.json
    results/signal_factor_coverage.csv
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent

EXPECTED_VALUATION = ("sp500_pe", "sp500_forward_pe", "sp500_cape")
EXPECTED_BREADTH = (
    "sp500_above_50dma_pct",
    "sp500_above_200dma_pct",
    "sp500_advance_decline_line",
    "sp500_new_highs_new_lows",
)
EXPECTED_VIX = ("vix_close",)
EXPECTED_INDEX_KLINE = ("date", "open", "close", "high", "low", "volume")
EXPECTED_STOCK_KLINE = (*EXPECTED_INDEX_KLINE, "amount", "pct_chg", "turnover")
EXPECTED_MARKET_FACTOR = (
    "date",
    "momentum_5d",
    "momentum_20d",
    "volatility_20d",
    "volume_chg",
    "max_drawdown_20d",
    "advance_ratio",
    "pct_chg_mean",
    "limit_up_count",
    "limit_down_count",
    "high_turnover_count",
    "pct_above_ma20",
    "volume_price_div",
    "market_rsi",
)
EXPECTED_REPORT_ITEM = ("stock_code", "title", "rating", "broker", "date")


def parse_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    text = text.split("T", 1)[0].split(" ", 1)[0].replace("/", "-")
    if len(text) == 8 and text.isdigit():
        text = f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    for fmt in ("%Y-%m-%d", "%m-%d-%Y", "%m-%d-%y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def month_key(d: date) -> date:
    return date(d.year, d.month, 1)


def expected_date_set(start: date, end: date, basis: str) -> set[date]:
    if start > end:
        return set()
    if basis == "month":
        cur = date(start.year, start.month, 1)
        last = date(end.year, end.month, 1)
        out: set[date] = set()
        while cur <= last:
            out.add(cur)
            year = cur.year + (1 if cur.month == 12 else 0)
            month = 1 if cur.month == 12 else cur.month + 1
            cur = date(year, month, 1)
        return out

    out = set()
    cur = start
    while cur <= end:
        if basis != "business_day" or cur.weekday() < 5:
            out.add(cur)
        cur += timedelta(days=1)
    return out


def coverage_stats(dates: set[date], as_of: date, basis: str) -> dict[str, object]:
    recent_start = as_of - timedelta(days=365 * 3)
    expected = expected_date_set(recent_start, as_of, basis)
    actual = {month_key(d) if basis == "month" else d for d in dates if recent_start <= d <= as_of}
    covered = expected & actual
    pct = round(len(covered) / len(expected) * 100, 2) if expected else 0.0
    return {
        "recent_3y_start": recent_start.isoformat(),
        "recent_3y_end": as_of.isoformat(),
        "coverage_basis": basis,
        "expected_recent_3y_count": len(expected),
        "covered_recent_3y_count": len(covered),
        "recent_3y_coverage_pct": pct,
    }


def read_sidecar_metadata(path: Path) -> dict[str, object] | None:
    candidates = [
        path.with_suffix(path.suffix + ".metadata.json"),
        path.with_suffix(".metadata.json"),
        path.with_name(f"{path.stem}_metadata.json"),
        path.with_suffix(path.suffix + ".meta.json"),
    ]
    for candidate in candidates:
        if not candidate.exists():
            continue
        try:
            return json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return {"metadata_error": str(exc), "metadata_path": str(candidate)}
    return None


def base_result(name: str, path: Path, kind: str, basis: str, as_of: date) -> dict[str, object]:
    return {
        "source": name,
        "kind": kind,
        "path": str(path),
        "exists": path.exists(),
        "status": "missing",
        "file_count": 0,
        "row_count": 0,
        "start_date": "",
        "end_date": "",
        "missing_fields": [],
        "empty_fields": [],
        "duplicate_dates": 0,
        **coverage_stats(set(), as_of, basis),
        "notes": "",
    }


def finish_result(result: dict[str, object], dates: set[date], basis: str, as_of: date) -> dict[str, object]:
    if dates:
        result["start_date"] = min(dates).isoformat()
        result["end_date"] = max(dates).isoformat()
    result.update(coverage_stats(dates, as_of, basis))
    return result


def audit_csv_file(
    name: str,
    path: Path,
    expected_fields: tuple[str, ...],
    as_of: date,
    basis: str = "business_day",
    date_candidates: tuple[str, ...] = ("date", "Date", "DATE", "日期", "observation_date"),
    field_aliases: dict[str, tuple[str, ...]] | None = None,
) -> dict[str, object]:
    result = base_result(name, path, "csv", basis, as_of)
    meta = read_sidecar_metadata(path)
    if meta is not None:
        result["metadata"] = meta
    if not path.exists():
        result["missing_fields"] = ["date", *expected_fields]
        return result
    result["status"] = "ok"
    result["file_count"] = 1
    result["file_size_bytes"] = path.stat().st_size
    if path.stat().st_size == 0:
        result["status"] = "empty_file"
        result["missing_fields"] = ["date", *expected_fields]
        return result

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            columns = list(reader.fieldnames or [])
            date_col = next((col for col in date_candidates if col in columns), None)
            aliases = field_aliases or {}
            missing = [
                field
                for field in expected_fields
                if field not in columns and not any(alias in columns for alias in aliases.get(field, ()))
            ]
            if date_col is None:
                missing.insert(0, "date")
            rows = list(reader)
    except Exception as exc:
        result["status"] = "parse_error"
        result["notes"] = str(exc)
        return result

    result["columns"] = columns
    result["row_count"] = len(rows)
    result["missing_fields"] = missing
    if not rows:
        result["status"] = "empty_file"
        return result

    empty_fields = []
    for field in expected_fields:
        candidates = [field, *(field_aliases or {}).get(field, ())]
        present = [candidate for candidate in candidates if candidate in columns]
        if present and all(
            all(str(row.get(candidate, "")).strip() == "" for candidate in present)
            for row in rows
        ):
            empty_fields.append(field)
    result["empty_fields"] = empty_fields

    dates = {d for row in rows if date_col for d in [parse_date(row.get(date_col))] if d}
    duplicate_dates = len(rows) - len(dates) if date_col else 0
    result["duplicate_dates"] = max(0, duplicate_dates)
    if not dates:
        result["status"] = "no_dates"
    return finish_result(result, dates, basis, as_of)


def audit_market_json_dir(
    name: str,
    path: Path,
    expected_kline_fields: tuple[str, ...],
    as_of: date,
    required_top_fields: tuple[str, ...],
) -> dict[str, object]:
    result = base_result(name, path, "json_dir", "business_day", as_of)
    if not path.exists():
        result["missing_fields"] = list(required_top_fields)
        return result

    files = sorted(p for p in path.glob("*.json") if not p.name.startswith("_"))
    result["exists"] = True
    result["status"] = "ok" if files else "empty_dir"
    result["file_count"] = len(files)
    missing_fields: set[str] = set()
    dates: list[date] = []
    row_count = 0
    duplicate_dates = 0
    parse_errors: list[str] = []
    per_file: list[dict[str, object]] = []

    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            parse_errors.append(f"{f.name}: {exc}")
            continue
        for field in required_top_fields:
            if field not in data:
                missing_fields.add(field)
        rows = data.get("klines", [])
        if not isinstance(rows, list):
            missing_fields.add("klines")
            continue
        seen_in_file: set[date] = set()
        file_dates: set[date] = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            row_count += 1
            for field in expected_kline_fields:
                if field not in row:
                    missing_fields.add(f"klines.{field}")
            dt = parse_date(row.get("date"))
            if not dt:
                continue
            if dt in seen_in_file:
                duplicate_dates += 1
            seen_in_file.add(dt)
            file_dates.add(dt)
            dates.append(dt)
        file_cov = coverage_stats(file_dates, as_of, "business_day")
        per_file.append({
            "file": f.name,
            "row_count": len(rows),
            "start_date": min(file_dates).isoformat() if file_dates else "",
            "end_date": max(file_dates).isoformat() if file_dates else "",
            "recent_3y_coverage_pct": file_cov["recent_3y_coverage_pct"],
        })

    if parse_errors:
        result["status"] = "parse_error"
        result["notes"] = "; ".join(parse_errors[:5])
    result["row_count"] = row_count
    result["missing_fields"] = sorted(missing_fields)
    result["duplicate_dates"] = duplicate_dates
    result = finish_result(result, set(dates), "business_day", as_of)
    if per_file:
        coverages = sorted(float(item["recent_3y_coverage_pct"]) for item in per_file)
        short_files = [
            item for item in per_file
            if float(item["recent_3y_coverage_pct"]) < 80.0
        ]
        result["per_file_recent_3y_min_pct"] = coverages[0]
        result["per_file_recent_3y_median_pct"] = coverages[len(coverages) // 2]
        result["per_file_recent_3y_ge80_count"] = len(per_file) - len(short_files)
        result["per_file_recent_3y_ge80_pct"] = round((len(per_file) - len(short_files)) / len(per_file) * 100, 2)
        result["short_history_file_count"] = len(short_files)
        result["sample_short_history_files"] = short_files[:10]
    return result


def audit_factor_json_dir(
    name: str,
    path: Path,
    expected_fields: tuple[str, ...],
    as_of: date,
    basis: str = "calendar_day",
) -> dict[str, object]:
    result = base_result(name, path, "factor_json_dir", basis, as_of)
    if not path.exists():
        result["missing_fields"] = list(expected_fields)
        return result

    files = sorted(p for p in path.glob("*.json") if not p.name.startswith("_") and p.stem != "dynamic_pool")
    result["exists"] = True
    result["status"] = "ok" if files else "empty_dir"
    result["file_count"] = len(files)
    result["row_count"] = len(files)
    missing_fields: set[str] = set()
    dates: list[date] = []
    duplicate_dates = 0
    parse_errors: list[str] = []

    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            parse_errors.append(f"{f.name}: {exc}")
            continue
        if isinstance(data, dict):
            for field in expected_fields:
                if field not in data:
                    missing_fields.add(field)
            dt = parse_date(data.get("date")) or parse_date(f.stem)
        else:
            missing_fields.add("<top-level-dict>")
            dt = parse_date(f.stem)
        if dt:
            dates.append(dt)
    if dates:
        duplicate_dates = len(dates) - len(set(dates))
    if parse_errors:
        result["status"] = "parse_error"
        result["notes"] = "; ".join(parse_errors[:5])
    result["missing_fields"] = sorted(missing_fields)
    result["duplicate_dates"] = duplicate_dates
    return finish_result(result, set(dates), basis, as_of)


def audit_report_raw(name: str, path: Path, as_of: date) -> dict[str, object]:
    result = base_result(name, path, "report_raw_json_dir", "calendar_day", as_of)
    if not path.exists():
        result["missing_fields"] = ["items"]
        return result
    files = sorted(p for p in path.glob("*.json") if not p.name.startswith("_"))
    result["exists"] = True
    result["status"] = "ok" if files else "empty_dir"
    result["file_count"] = len(files)
    dates: list[date] = []
    missing_fields: set[str] = set()
    item_count = 0
    parse_errors: list[str] = []
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            parse_errors.append(f"{f.name}: {exc}")
            continue
        file_date = parse_date(data.get("date") if isinstance(data, dict) else None) or parse_date(f.stem)
        if file_date:
            dates.append(file_date)
        items = data.get("items", []) if isinstance(data, dict) else []
        if not isinstance(items, list):
            missing_fields.add("items")
            continue
        item_count += len(items)
        for item in items:
            if not isinstance(item, dict):
                continue
            for field in EXPECTED_REPORT_ITEM:
                if field not in item:
                    missing_fields.add(f"items.{field}")
    if parse_errors:
        result["status"] = "parse_error"
        result["notes"] = "; ".join(parse_errors[:5])
    result["row_count"] = item_count
    result["missing_fields"] = sorted(missing_fields)
    return finish_result(result, set(dates), "calendar_day", as_of)


def report_derived_signal_status(path: Path) -> tuple[date | None, bool, bool]:
    file_date = parse_date(path.stem)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return file_date, False, False

    if isinstance(data, dict):
        file_date = parse_date(data.get("date")) or file_date
        if path.parent.name == "report_heat":
            return file_date, int(data.get("report_count") or 0) > 0, True
        if path.parent.name == "sector_density":
            sectors = data.get("sectors", [])
            return file_date, int(data.get("sector_count") or 0) > 0 or bool(sectors), True
        if path.parent.name == "report_momentum":
            signal_fields = (
                "rating_upgrades",
                "rating_downgrades",
                "new_coverage_count",
                "consensus_count",
                "coverage_count",
            )
            return file_date, any(float(data.get(field) or 0) != 0 for field in signal_fields), True
    return file_date, False, False


def compare_report_raw_derived(sources: dict[str, dict[str, object]], data_dir: Path, as_of: date) -> dict[str, object]:
    raw_dirs = (
        data_dir / "reports" / "raw_json",
        data_dir / "raw" / "signal" / "reports_daily",
    )
    raw_dates: set[date] = set()
    raw_file_count = 0
    for raw_dir in raw_dirs:
        if raw_dir.exists():
            files = [p for p in raw_dir.glob("*.json") if not p.name.startswith("_")]
            raw_file_count += len(files)
            raw_dates.update(dt for dt in (parse_date(p.stem) for p in files) if dt)
    derived_dates: set[date] = set()
    nonzero_derived_dates: set[date] = set()
    zero_fill_derived_dates: set[date] = set()
    for rel in (
        ("factor", "daily", "report_heat"),
        ("factor", "daily", "sector_density"),
        ("factor", "daily", "report_momentum"),
    ):
        d = data_dir.joinpath(*rel)
        if d.exists():
            for p in d.glob("*.json"):
                if p.name.startswith("_"):
                    continue
                dt, has_signal, is_informational = report_derived_signal_status(p)
                if not dt:
                    continue
                derived_dates.add(dt)
                if has_signal:
                    nonzero_derived_dates.add(dt)
                elif is_informational:
                    zero_fill_derived_dates.add(dt)
    result = base_result("reports.raw_vs_derived_consistency", data_dir / "reports", "consistency", "calendar_day", as_of)
    legacy_derived_no_raw_dates = nonzero_derived_dates - raw_dates
    result["exists"] = any(raw_dir.exists() for raw_dir in raw_dirs)
    result["status"] = "ok"
    result["file_count"] = raw_file_count
    result["row_count"] = len(raw_dates | derived_dates)
    result["raw_date_count"] = len(raw_dates)
    result["derived_date_count"] = len(derived_dates)
    result["nonzero_derived_date_count"] = len(nonzero_derived_dates)
    result["zero_fill_date_count"] = len(zero_fill_derived_dates)
    result["raw_only_date_count"] = len(raw_dates - nonzero_derived_dates)
    result["derived_only_date_count"] = len(legacy_derived_no_raw_dates)
    result["legacy_derived_no_raw_date_count"] = len(legacy_derived_no_raw_dates)
    result["sample_raw_only_dates"] = [d.isoformat() for d in sorted(raw_dates - derived_dates)[:10]]
    result["sample_derived_only_dates"] = [d.isoformat() for d in sorted(legacy_derived_no_raw_dates)[:10]]
    result["sample_legacy_derived_no_raw_dates"] = [d.isoformat() for d in sorted(legacy_derived_no_raw_dates)[:10]]
    result["sample_zero_fill_dates"] = [d.isoformat() for d in sorted(zero_fill_derived_dates)[:10]]
    result["zero_fill_classification"] = "zero_fill / informational"
    if legacy_derived_no_raw_dates:
        result["notes"] = "legacy_derived_no_raw: nonzero derived report factors contain dates without matching raw_json or reports_daily raw support"
    return finish_result(result, raw_dates | derived_dates, "calendar_day", as_of)


def audit_signal_factor_coverage(
    data_dir: Path,
    results_dir: Path,
    as_of: date | None = None,
    write: bool = True,
) -> dict[str, object]:
    as_of = as_of or date.today()
    sources: dict[str, dict[str, object]] = {}

    sources["sp500_valuation"] = audit_csv_file(
        "sp500_valuation",
        data_dir / "sp500_valuation.csv",
        EXPECTED_VALUATION,
        as_of,
        basis="month",
    )
    sources["sp500_valuation_auto"] = audit_csv_file(
        "sp500_valuation_auto",
        data_dir / "sp500_valuation_auto.csv",
        ("sp500_pe", "sp500_cape"),
        as_of,
        basis="month",
    )
    sources["sp500_breadth"] = audit_csv_file(
        "sp500_breadth",
        data_dir / "sp500_breadth.csv",
        EXPECTED_BREADTH,
        as_of,
        basis="business_day",
    )
    sources["vix_history"] = audit_csv_file(
        "vix_history",
        data_dir / "vix_history.csv",
        EXPECTED_VIX,
        as_of,
        basis="business_day",
        date_candidates=("date", "Date", "DATE"),
        field_aliases={"vix_close": ("CLOSE", "close", "Close")},
    )
    sources["market.index"] = audit_market_json_dir(
        "market.index",
        data_dir / "market" / "index",
        EXPECTED_INDEX_KLINE,
        as_of,
        required_top_fields=("symbol", "name", "fetched_at", "kline_count", "klines"),
    )
    sources["market.stock"] = audit_market_json_dir(
        "market.stock",
        data_dir / "market" / "stock",
        EXPECTED_STOCK_KLINE,
        as_of,
        required_top_fields=("code", "report_count", "fetched_at", "kline_count", "klines"),
    )
    sources["factor.daily.market"] = audit_factor_json_dir(
        "factor.daily.market",
        data_dir / "factor" / "daily" / "market",
        EXPECTED_MARKET_FACTOR,
        as_of,
        basis="business_day",
    )
    sources["factor.daily.policy"] = audit_factor_json_dir(
        "factor.daily.policy",
        data_dir / "factor" / "daily",
        ("date",),
        as_of,
        basis="calendar_day",
    )
    sources["reports.raw_json"] = audit_report_raw(
        "reports.raw_json",
        data_dir / "reports" / "raw_json",
        as_of,
    )
    for name in ("report_heat", "sector_density", "report_momentum"):
        sources[f"factor.daily.{name}"] = audit_factor_json_dir(
            f"factor.daily.{name}",
            data_dir / "factor" / "daily" / name,
            ("date",),
            as_of,
            basis="calendar_day",
        )
    sources["reports.raw_vs_derived_consistency"] = compare_report_raw_derived(sources, data_dir, as_of)

    issues = []
    for name, item in sources.items():
        if item.get("status") != "ok":
            issues.append(f"{name}: status={item.get('status')}")
        if item.get("missing_fields"):
            issues.append(f"{name}: missing_fields={','.join(item['missing_fields'])}")
        if float(item.get("recent_3y_coverage_pct", 0.0)) < 80.0:
            issues.append(f"{name}: recent_3y_coverage_pct={item.get('recent_3y_coverage_pct')}")
        if "per_file_recent_3y_ge80_pct" in item and float(item.get("per_file_recent_3y_ge80_pct", 0.0)) < 80.0:
            issues.append(f"{name}: per_file_recent_3y_ge80_pct={item.get('per_file_recent_3y_ge80_pct')}")
        if item.get("notes"):
            issues.append(f"{name}: {item.get('notes')}")

    output = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "as_of": as_of.isoformat(),
        "data_dir": str(data_dir),
        "sources": sources,
        "issues": issues,
    }
    if write:
        results_dir.mkdir(parents=True, exist_ok=True)
        json_path = results_dir / "signal_factor_coverage.json"
        csv_path = results_dir / "signal_factor_coverage.csv"
        json_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
        write_csv_summary(csv_path, sources)
        output["json_path"] = str(json_path)
        output["csv_path"] = str(csv_path)
    return output


def write_csv_summary(path: Path, sources: dict[str, dict[str, object]]) -> None:
    fields = [
        "source",
        "kind",
        "path",
        "exists",
        "status",
        "file_count",
        "row_count",
        "start_date",
        "end_date",
        "coverage_basis",
        "expected_recent_3y_count",
        "covered_recent_3y_count",
        "recent_3y_coverage_pct",
        "per_file_recent_3y_min_pct",
        "per_file_recent_3y_median_pct",
        "per_file_recent_3y_ge80_count",
        "per_file_recent_3y_ge80_pct",
        "short_history_file_count",
        "missing_fields",
        "empty_fields",
        "duplicate_dates",
        "notes",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for item in sources.values():
            row = {field: item.get(field, "") for field in fields}
            for field in ("missing_fields", "empty_fields"):
                if isinstance(row[field], list):
                    row[field] = ";".join(row[field])
            writer.writerow(row)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Audit daily signal factor coverage")
    parser.add_argument("--data-dir", default=str(_ROOT / "data"))
    parser.add_argument("--results-dir", default=str(_ROOT / "results"))
    parser.add_argument("--as-of", default=date.today().isoformat())
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    as_of = parse_date(args.as_of)
    if as_of is None:
        raise SystemExit(f"invalid --as-of date: {args.as_of}")
    result = audit_signal_factor_coverage(Path(args.data_dir), Path(args.results_dir), as_of)
    print(f"coverage json: {result['json_path']}")
    print(f"coverage csv: {result['csv_path']}")
    print(f"issues: {len(result['issues'])}")
    for issue in result["issues"][:20]:
        print(f"  {issue}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
