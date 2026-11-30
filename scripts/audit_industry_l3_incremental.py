"""Read-only incremental quality audit for industry-report L3 output.

The audit compares q1 ``infoCode`` values in raw daily files with the L3
JSONL output for the same dates. It checks structural fields, API errors,
direction distribution, and the required ``logic``/``signals`` shapes. The
direction gate uses normal-confidence rows; low-confidence rows remain in the
full-sample observation and are not mixed into the hard direction gate.

No network, model call, source approval, factor registration, or Gate change
is performed. The optional output file is an audit report only; input files
are never rewritten.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RAW_DIR = ROOT / "data" / "reports" / "industry_raw_json"
DEFAULT_L3_DIR = ROOT / "data" / "reports" / "industry_l3"
DEFAULT_SINCE_DATE = "2026-08-14"

REPORT_SCHEMA = "industry_l3_incremental_quality/2"
DATE_FILE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.(json|jsonl)$")
VALID_DIRECTIONS = ("看多", "中性", "看空")
MAX_LOGIC_LENGTH = 20
MAX_SIGNALS = 3
ERROR_RATE_LIMIT = 0.03
BULL_RATIO_MIN = 0.30
BULL_RATIO_MAX = 0.95
MIN_DIRECTION_SAMPLE = 10
DIRECTION_ELIGIBLE_CONFIDENCE = "normal"
ROLLING_DIRECTION_WINDOW_Q1_DATES = 3
MIN_ROLLING_DIRECTION_SAMPLE = 50

CONTROLS = {
    "research_only": True,
    "selection_eligible": False,
    "gate_unlock": False,
    "shadow_allowed": False,
    "production_allowed": False,
}


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_json(value: object) -> str:
    return _sha256_bytes(_canonical_json(value))


def _as_date(value: str | date) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _dated_files(directory: Path, suffix: str) -> dict[date, Path]:
    if not directory.exists():
        return {}
    result: dict[date, Path] = {}
    for path in directory.iterdir():
        if not path.is_file() or path.suffix != suffix:
            continue
        match = DATE_FILE_RE.fullmatch(path.name)
        if not match or f".{match.group(2)}" != suffix:
            continue
        result[_as_date(match.group(1))] = path
    return result


def _manifest_entries(files: list[Path]) -> list[dict[str, object]]:
    entries = []
    for path in sorted(files, key=lambda item: item.name):
        content = path.read_bytes()
        entries.append(
            {
                "name": path.name,
                "size": len(content),
                "sha256": _sha256_bytes(content),
            }
        )
    return entries


def _manifest_hash(entries: list[dict[str, object]]) -> str:
    return _sha256_json(entries)


def _issue(
    issues: list[dict[str, object]],
    issue_type: str,
    dt: str,
    file_name: str | None,
    *,
    count: int = 1,
    examples: list[str] | None = None,
    detail: str | None = None,
) -> None:
    item: dict[str, object] = {
        "date": dt,
        "file": file_name,
        "type": issue_type,
        "count": count,
    }
    if examples:
        item["examples"] = sorted(dict.fromkeys(examples))[:5]
    if detail:
        item["detail"] = detail
    issues.append(item)


def _observation(
    observations: list[dict[str, object]],
    observation_type: str,
    dt: str,
    file_name: str | None,
    count: int,
    *,
    detail: str | None = None,
) -> None:
    item: dict[str, object] = {
        "date": dt,
        "file": file_name,
        "type": observation_type,
        "count": count,
    }
    if detail:
        item["detail"] = detail
    observations.append(item)


def _load_raw_q1(
    path: Path | None,
    dt: str,
    issues: list[dict[str, object]],
) -> tuple[list[str], dict[str, object]]:
    daily: dict[str, object] = {
        "raw_q1_rows": 0,
        "raw_q1_info_codes": [],
        "raw_parse_error": False,
        "raw_date": None,
    }
    if path is None:
        return [], daily
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        daily["raw_parse_error"] = True
        _issue(issues, "raw_parse_error", dt, path.name, detail=str(exc)[:200])
        return [], daily
    if not isinstance(payload, dict):
        daily["raw_parse_error"] = True
        _issue(issues, "raw_payload_not_object", dt, path.name)
        return [], daily
    raw_date = payload.get("date")
    daily["raw_date"] = raw_date
    if raw_date != dt:
        _issue(issues, "invalid_raw_date", dt, path.name, detail=f"payload_date={raw_date!r}")
    items = payload.get("items")
    if not isinstance(items, list):
        daily["raw_parse_error"] = True
        _issue(issues, "raw_items_not_list", dt, path.name)
        return [], daily

    codes: list[str] = []
    invalid_indexes: list[str] = []
    for index, item in enumerate(items):
        if not isinstance(item, dict) or item.get("qtype") != 1 or isinstance(item.get("qtype"), bool):
            continue
        daily["raw_q1_rows"] = int(daily["raw_q1_rows"]) + 1
        code = item.get("infoCode") if isinstance(item, dict) else None
        if not isinstance(code, str) or not code.strip():
            invalid_indexes.append(str(index))
            continue
        codes.append(code.strip())
    if invalid_indexes:
        _issue(
            issues,
            "invalid_raw_info_code",
            dt,
            path.name,
            count=len(invalid_indexes),
            examples=invalid_indexes,
        )
    duplicates = [code for code, count in Counter(codes).items() if count > 1]
    if duplicates:
        _issue(
            issues,
            "duplicate_raw_info_code",
            dt,
            path.name,
            count=sum(Counter(codes)[code] - 1 for code in duplicates),
            examples=duplicates,
        )
    daily["raw_q1_info_codes"] = sorted(codes)
    daily["raw_duplicate_info_codes"] = sorted(duplicates)
    daily["raw_duplicate_rows"] = sum(Counter(codes)[code] - 1 for code in duplicates)
    return codes, daily


def _load_l3_rows(
    path: Path | None,
    dt: str,
    issues: list[dict[str, object]],
    observations: list[dict[str, object]],
) -> tuple[list[dict[str, Any]], dict[str, object]]:
    daily: dict[str, object] = {
        "l3_rows": 0,
        "l3_json_rows": 0,
        "l3_error_rows": 0,
        "l3_success_rows": 0,
        "l3_info_codes": [],
        "direction_counts": {direction: 0 for direction in VALID_DIRECTIONS},
        "direction_eligible_counts": {direction: 0 for direction in VALID_DIRECTIONS},
        "direction_excluded_counts": {direction: 0 for direction in VALID_DIRECTIONS},
        "logic_missing_or_non_string": 0,
        "logic_over_20": 0,
        "signals_over_3": 0,
        "invalid_signal_rows": 0,
        "invalid_direction_rows": 0,
    }
    if path is None:
        return [], daily
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        _issue(issues, "l3_read_error", dt, path.name, detail=str(exc)[:200])
        return [], daily

    parsed_rows: list[dict[str, Any]] = []
    codes: list[str] = []
    invalid_code_examples: list[str] = []
    missing_field_counts: Counter[str] = Counter()
    invalid_direction_examples: list[str] = []
    invalid_signal_examples: list[str] = []
    missing_logic_examples: list[str] = []
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        daily["l3_rows"] = int(daily["l3_rows"]) + 1
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            _issue(
                issues,
                "bad_json_line",
                dt,
                path.name,
                examples=[str(line_number)],
                detail=str(exc)[:200],
            )
            continue
        if not isinstance(row, dict):
            _issue(issues, "l3_row_not_object", dt, path.name, examples=[str(line_number)])
            continue
        daily["l3_json_rows"] = int(daily["l3_json_rows"]) + 1
        parsed_rows.append(row)

        missing = [field for field in ("date", "infoCode", "title", "result", "l2") if field not in row]
        for field in missing:
            missing_field_counts[field] += 1
        if row.get("date") != dt:
            _issue(issues, "invalid_l3_date", dt, path.name, examples=[str(line_number)])
        code = row.get("infoCode")
        if not isinstance(code, str) or not code.strip():
            invalid_code_examples.append(str(line_number))
        else:
            codes.append(code.strip())
        if "title" in row and not isinstance(row.get("title"), str):
            _issue(issues, "invalid_l3_title", dt, path.name, examples=[str(line_number)])
        result = row.get("result")
        if not isinstance(result, dict):
            _issue(issues, "invalid_result", dt, path.name, examples=[str(line_number)])
            continue
        if "l2" in row and not isinstance(row.get("l2"), dict):
            _issue(issues, "invalid_l2", dt, path.name, examples=[str(line_number)])

        if result.get("error"):
            daily["l3_error_rows"] = int(daily["l3_error_rows"]) + 1
            continue
        daily["l3_success_rows"] = int(daily["l3_success_rows"]) + 1
        direction = result.get("direction")
        if direction in VALID_DIRECTIONS:
            counts = daily["direction_counts"]
            assert isinstance(counts, dict)
            counts[direction] = int(counts[direction]) + 1
            l2 = row.get("l2")
            confidence = l2.get("confidence") if isinstance(l2, dict) else None
            confidence_counts = (
                daily["direction_eligible_counts"]
                if confidence == DIRECTION_ELIGIBLE_CONFIDENCE
                else daily["direction_excluded_counts"]
            )
            assert isinstance(confidence_counts, dict)
            confidence_counts[direction] = int(confidence_counts[direction]) + 1
        else:
            daily["invalid_direction_rows"] = int(daily["invalid_direction_rows"]) + 1
            invalid_direction_examples.append(str(line_number))

        signals = result.get("signals")
        if not isinstance(signals, list):
            daily["invalid_signal_rows"] = int(daily["invalid_signal_rows"]) + 1
            invalid_signal_examples.append(str(line_number))
        else:
            if len(signals) > MAX_SIGNALS:
                daily["signals_over_3"] = int(daily["signals_over_3"]) + 1
            if any(not isinstance(signal, str) or not signal.strip() for signal in signals):
                daily["invalid_signal_rows"] = int(daily["invalid_signal_rows"]) + 1
                invalid_signal_examples.append(str(line_number))

        logic = result.get("logic")
        if not isinstance(logic, str) or not logic.strip():
            daily["logic_missing_or_non_string"] = int(daily["logic_missing_or_non_string"]) + 1
            missing_logic_examples.append(str(line_number))
        elif len(logic) > MAX_LOGIC_LENGTH:
            daily["logic_over_20"] = int(daily["logic_over_20"]) + 1

    for field, count in sorted(missing_field_counts.items()):
        _issue(issues, "missing_l3_field", dt, path.name, count=count, examples=[field])
    if invalid_code_examples:
        _issue(issues, "invalid_l3_info_code", dt, path.name, count=len(invalid_code_examples), examples=invalid_code_examples)
    duplicates = [code for code, count in Counter(codes).items() if count > 1]
    if duplicates:
        counts = Counter(codes)
        _issue(
            issues,
            "duplicate_l3_info_code",
            dt,
            path.name,
            count=sum(counts[code] - 1 for code in duplicates),
            examples=duplicates,
        )
    if invalid_direction_examples:
        _issue(
            issues,
            "invalid_direction",
            dt,
            path.name,
            count=len(invalid_direction_examples),
            examples=invalid_direction_examples,
        )
    if invalid_signal_examples:
        _issue(
            issues,
            "invalid_signals",
            dt,
            path.name,
            count=len(invalid_signal_examples),
            examples=invalid_signal_examples,
        )
    if missing_logic_examples:
        _issue(
            issues,
            "missing_logic",
            dt,
            path.name,
            count=len(missing_logic_examples),
            examples=missing_logic_examples,
        )
    if int(daily["logic_over_20"]):
        _observation(observations, "logic_over_20", dt, path.name, int(daily["logic_over_20"]))
    if int(daily["signals_over_3"]):
        _observation(observations, "signals_over_3", dt, path.name, int(daily["signals_over_3"]))
    daily["l3_info_codes"] = sorted(codes)
    daily["l3_duplicate_info_codes"] = sorted(duplicates)
    daily["l3_duplicate_rows"] = sum(Counter(codes)[code] - 1 for code in duplicates)
    return parsed_rows, daily


def _audit_day(
    dt: date,
    raw_path: Path | None,
    l3_path: Path | None,
    issues: list[dict[str, object]],
    observations: list[dict[str, object]],
) -> dict[str, object]:
    date_text = dt.isoformat()
    raw_codes, raw_daily = _load_raw_q1(raw_path, date_text, issues)
    l3_rows, l3_daily = _load_l3_rows(l3_path, date_text, issues, observations)
    if raw_path is None and l3_path is not None:
        _issue(issues, "missing_raw_file", date_text, None)
    if raw_path is not None and l3_path is None and raw_codes:
        _issue(issues, "missing_l3_file", date_text, None, count=len(raw_codes))
    l3_codes = [
        str(row.get("infoCode")).strip()
        for row in l3_rows
        if isinstance(row.get("infoCode"), str) and row.get("infoCode", "").strip()
    ]
    raw_set = set(raw_codes)
    l3_set = set(l3_codes)
    missing = sorted(raw_set - l3_set)
    extra = sorted(l3_set - raw_set)
    if missing:
        _issue(issues, "missing_l3_info_code", date_text, l3_path.name if l3_path else None, count=len(missing), examples=missing)
    if extra:
        _issue(issues, "extra_l3_info_code", date_text, l3_path.name if l3_path else None, count=len(extra), examples=extra)
    if not raw_daily["raw_parse_error"] and not raw_codes and l3_codes:
        _issue(issues, "l3_without_raw_q1", date_text, l3_path.name if l3_path else None, count=len(l3_codes), examples=l3_codes)
    parsed_rows = int(l3_daily["l3_json_rows"])
    errors = int(l3_daily["l3_error_rows"])
    successes = int(l3_daily["l3_success_rows"])
    error_rate = errors / parsed_rows if parsed_rows else 0.0
    if parsed_rows and error_rate > ERROR_RATE_LIMIT:
        _issue(
            issues,
            "error_rate",
            date_text,
            l3_path.name if l3_path else None,
            count=errors,
            detail=f"rate={error_rate:.6f}; total={parsed_rows}",
        )
    counts = l3_daily["direction_counts"]
    assert isinstance(counts, dict)
    bull_ratio = int(counts["看多"]) / successes if successes else None
    eligible_counts = l3_daily["direction_eligible_counts"]
    assert isinstance(eligible_counts, dict)
    excluded_counts = l3_daily["direction_excluded_counts"]
    assert isinstance(excluded_counts, dict)
    eligible_rows = sum(int(eligible_counts[direction]) for direction in VALID_DIRECTIONS)
    excluded_rows = sum(int(excluded_counts[direction]) for direction in VALID_DIRECTIONS)
    eligible_bull_ratio = (
        int(eligible_counts["看多"]) / eligible_rows if eligible_rows else None
    )
    if successes >= MIN_DIRECTION_SAMPLE and bull_ratio is not None and (
        bull_ratio < BULL_RATIO_MIN or bull_ratio > BULL_RATIO_MAX
    ):
        _observation(
            observations,
            "direction_ratio_full_sample",
            date_text,
            l3_path.name if l3_path else None,
            1,
            detail=f"bull_ratio={bull_ratio:.6f}; n={successes}",
        )
    if eligible_rows >= MIN_DIRECTION_SAMPLE and eligible_bull_ratio is not None and (
        eligible_bull_ratio < BULL_RATIO_MIN or eligible_bull_ratio > BULL_RATIO_MAX
    ):
        _issue(
            issues,
            "direction_ratio",
            date_text,
            l3_path.name if l3_path else None,
            detail=(
                f"confidence={DIRECTION_ELIGIBLE_CONFIDENCE}; "
                f"bull_ratio={eligible_bull_ratio:.6f}; n={eligible_rows}"
            ),
        )

    return {
        "date": date_text,
        "raw_file": raw_path.name if raw_path else None,
        "l3_file": l3_path.name if l3_path else None,
        "raw_date": raw_daily.get("raw_date"),
        "raw_date_matches_file": raw_daily.get("raw_date") == date_text if raw_path else None,
        "raw_q1_rows": int(raw_daily["raw_q1_rows"]),
        "l3_rows": int(l3_daily["l3_rows"]),
        "l3_json_rows": parsed_rows,
        "l3_success_rows": successes,
        "l3_error_rows": errors,
        "error_rate": round(error_rate, 6),
        "matched_rows": len(raw_set & l3_set),
        "missing_l3_rows": len(missing),
        "extra_l3_rows": len(extra),
        "duplicate_raw_rows": int(raw_daily.get("raw_duplicate_rows", 0)),
        "duplicate_l3_rows": int(l3_daily.get("l3_duplicate_rows", 0)),
        "direction_counts": counts,
        "direction_eligible_counts": eligible_counts,
        "direction_excluded_counts": excluded_counts,
        "direction_eligible_rows": eligible_rows,
        "direction_excluded_rows": excluded_rows,
        "bull_ratio": round(bull_ratio, 6) if bull_ratio is not None else None,
        "direction_eligible_bull_ratio": (
            round(eligible_bull_ratio, 6) if eligible_bull_ratio is not None else None
        ),
        "direction_check": (
            "daily_eligible" if eligible_rows >= MIN_DIRECTION_SAMPLE else "rolling_pending"
        ),
        "direction_rolling_q1_dates": [],
        "direction_rolling_eligible_rows": 0,
        "direction_rolling_bull_ratio": None,
        "logic_missing_or_non_string": int(l3_daily["logic_missing_or_non_string"]),
        "logic_over_20": int(l3_daily["logic_over_20"]),
        "signals_over_3": int(l3_daily["signals_over_3"]),
        "invalid_signal_rows": int(l3_daily["invalid_signal_rows"]),
        "invalid_direction_rows": int(l3_daily["invalid_direction_rows"]),
    }


def _apply_rolling_direction_checks(
    daily: list[dict[str, object]],
    issues: list[dict[str, object]],
) -> int:
    """Apply the fallback direction gate to recent q1-active dates."""
    q1_indexes = [
        index for index, row in enumerate(daily) if int(row["raw_q1_rows"]) > 0
    ]
    checked = 0
    for index, row in enumerate(daily):
        if int(row["raw_q1_rows"]) <= 0:
            row["direction_check"] = "not_applicable"
            continue
        if int(row["direction_eligible_rows"]) >= MIN_DIRECTION_SAMPLE:
            row["direction_check"] = "daily_eligible"
            continue

        window_indexes = [item for item in q1_indexes if item <= index][
            -ROLLING_DIRECTION_WINDOW_Q1_DATES:
        ]
        window_dates = [str(daily[item]["date"]) for item in window_indexes]
        eligible_rows = 0
        bull_rows = 0
        for item in window_indexes:
            eligible_counts = daily[item]["direction_eligible_counts"]
            assert isinstance(eligible_counts, dict)
            eligible_rows += sum(int(eligible_counts[direction]) for direction in VALID_DIRECTIONS)
            bull_rows += int(eligible_counts["看多"])
        rolling_bull_ratio = bull_rows / eligible_rows if eligible_rows else None
        row["direction_rolling_q1_dates"] = window_dates
        row["direction_rolling_eligible_rows"] = eligible_rows
        row["direction_rolling_bull_ratio"] = (
            round(rolling_bull_ratio, 6) if rolling_bull_ratio is not None else None
        )
        if (
            len(window_indexes) < ROLLING_DIRECTION_WINDOW_Q1_DATES
            or eligible_rows < MIN_ROLLING_DIRECTION_SAMPLE
            or rolling_bull_ratio is None
        ):
            row["direction_check"] = "rolling_insufficient_sample"
            continue

        row["direction_check"] = "rolling_eligible"
        checked += 1
        if rolling_bull_ratio < BULL_RATIO_MIN or rolling_bull_ratio > BULL_RATIO_MAX:
            _issue(
                issues,
                "direction_ratio_rolling",
                str(row["date"]),
                row.get("l3_file") if isinstance(row.get("l3_file"), str) else None,
                detail=(
                    f"confidence={DIRECTION_ELIGIBLE_CONFIDENCE}; "
                    f"bull_ratio={rolling_bull_ratio:.6f}; n={eligible_rows}; "
                    f"q1_dates={','.join(window_dates)}"
                ),
            )
    return checked


def audit_range(
    raw_dir: Path,
    l3_dir: Path,
    since_date: str | date,
    end_date: str | date | None = None,
) -> dict[str, object]:
    """Audit dates strictly after ``since_date`` through ``end_date``.

    When ``end_date`` is omitted, the latest dated raw or L3 file is used.
    The returned dictionary contains no runtime timestamp, so the report hash
    is stable for an unchanged input tree.
    """
    since = _as_date(since_date)
    raw_files = _dated_files(raw_dir, ".json")
    l3_files = _dated_files(l3_dir, ".jsonl")
    discovered_dates = sorted(set(raw_files) | set(l3_files))
    if end_date is None:
        end = max(discovered_dates, default=since)
    else:
        end = _as_date(end_date)
    if end < since:
        raise ValueError("end_date must be on or after since_date")
    dates = [dt for dt in discovered_dates if since < dt <= end]

    issues: list[dict[str, object]] = []
    observations: list[dict[str, object]] = []
    daily: list[dict[str, object]] = []
    for dt in dates:
        daily.append(_audit_day(dt, raw_files.get(dt), l3_files.get(dt), issues, observations))
    rolling_direction_checks = _apply_rolling_direction_checks(daily, issues)

    summary: dict[str, object] = {
        "dates_scanned": len(dates),
        "raw_files": sum(1 for dt in dates if dt in raw_files),
        "l3_files": sum(1 for dt in dates if dt in l3_files),
        "q1_dates": sum(1 for row in daily if int(row["raw_q1_rows"]) > 0),
        "q1_rows": sum(int(row["raw_q1_rows"]) for row in daily),
        "l3_rows": sum(int(row["l3_rows"]) for row in daily),
        "l3_json_rows": sum(int(row["l3_json_rows"]) for row in daily),
        "l3_success_rows": sum(int(row["l3_success_rows"]) for row in daily),
        "l3_error_rows": sum(int(row["l3_error_rows"]) for row in daily),
        "matched_rows": sum(int(row["matched_rows"]) for row in daily),
        "missing_l3_rows": sum(int(row["missing_l3_rows"]) for row in daily),
        "extra_l3_rows": sum(int(row["extra_l3_rows"]) for row in daily),
        "direction_daily_eligible_checks": sum(
            row["direction_check"] == "daily_eligible" for row in daily
        ),
        "direction_rolling_checks": rolling_direction_checks,
        "issue_count": len(issues),
        "observation_count": len(observations),
    }
    if not raw_dir.exists():
        _issue(issues, "raw_dir_missing", "", None, detail=str(raw_dir))
    if not l3_dir.exists() and summary["q1_rows"]:
        _issue(issues, "l3_dir_missing", "", None, detail=str(l3_dir))
    summary["issue_count"] = len(issues)

    issues.sort(key=lambda item: _canonical_json(item))
    observations.sort(key=lambda item: _canonical_json(item))
    daily.sort(key=lambda item: str(item["date"]))
    status = "HOLD" if issues else ("PASS_NO_Q1_INCREMENT" if not summary["q1_rows"] else "PASS")
    raw_entries = _manifest_entries([raw_files[dt] for dt in dates if dt in raw_files])
    l3_entries = _manifest_entries([l3_files[dt] for dt in dates if dt in l3_files])
    report: dict[str, object] = {
        "schema": REPORT_SCHEMA,
        "status": status,
        "scope": {
            "since_date_exclusive": since.isoformat(),
            "end_date_inclusive": end.isoformat(),
        },
        "inputs": {
            "raw_file_count": sum(1 for dt in dates if dt in raw_files),
            "l3_file_count": sum(1 for dt in dates if dt in l3_files),
            "raw_files": raw_entries,
            "l3_files": l3_entries,
            "raw_manifest_sha256": _manifest_hash(raw_entries),
            "l3_manifest_sha256": _manifest_hash(l3_entries),
        },
        "summary": summary,
        "daily": daily,
        "issues": issues,
        "observations": observations,
        "thresholds": {
            "error_rate_max_exclusive": ERROR_RATE_LIMIT,
            "bull_ratio_min_inclusive": BULL_RATIO_MIN,
            "bull_ratio_max_inclusive": BULL_RATIO_MAX,
            "direction_min_sample": MIN_DIRECTION_SAMPLE,
            "direction_eligible_confidence": DIRECTION_ELIGIBLE_CONFIDENCE,
            "direction_rolling_window_q1_dates": ROLLING_DIRECTION_WINDOW_Q1_DATES,
            "direction_rolling_min_sample": MIN_ROLLING_DIRECTION_SAMPLE,
            "logic_max_length_observation": MAX_LOGIC_LENGTH,
            "signals_max_count_observation": MAX_SIGNALS,
        },
        "controls": dict(CONTROLS),
    }
    report["report_sha256"] = _sha256_json(report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--l3-dir", type=Path, default=DEFAULT_L3_DIR)
    parser.add_argument("--since-date", default=DEFAULT_SINCE_DATE)
    parser.add_argument("--end-date", default=None)
    parser.add_argument("--output", type=Path, default=None, help="write the JSON audit report here")
    args = parser.parse_args(argv)
    try:
        report = audit_range(args.raw_dir, args.l3_dir, args.since_date, args.end_date)
    except (OSError, ValueError) as exc:
        print(f"audit error: {exc}", file=sys.stderr)
        return 2
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")
    return 1 if report["status"] == "HOLD" else 0


if __name__ == "__main__":
    sys.exit(main())
