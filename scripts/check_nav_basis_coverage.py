"""Read-only NAV basis coverage inventory.

This checker scans local metadata and NAV CSV files only. It does not fetch
network data, create directories, or write data/results artifacts.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any, TextIO


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd

from core.interface_observations import (
    INTERFACE_EXPLICIT_OBSERVED,
    INTERFACE_NOT_OBSERVED,
    UNKNOWN as INTERFACE_UNKNOWN,
    audit_interface_observations,
    extract_observation_records,
)
from core.metrics import classify_nav_basis


DEFAULT_MANIFEST_PATH = ROOT / "docs" / "nav_historical_manifest.csv"
DEFAULT_NAV_DIR = ROOT / "data" / "historical" / "nav"
DEFAULT_FUNDS_UNIVERSE_PATH = ROOT / "data" / "historical" / "funds_universe.csv"
DEFAULT_FUND_NAMES_PATH = ROOT / "data" / "fund_names.json"

OUTPUT_FIELDS = (
    "code",
    "source",
    "rows",
    "date_start",
    "date_end",
    "has_unit_nav",
    "has_acc_nav",
    "acc_nav_complete_positive",
    "has_adjusted_nav",
    "adjusted_nav_complete_positive",
    "nav_basis_used",
    "return_basis",
    "research_only",
    "production_allowed",
    "degraded",
    "degraded_reason",
    "in_manifest",
    "has_nav_file",
    "in_universe",
    "fund_name",
    "interface_observation_status",
    "interface_observed_research_only",
    "interface_observation_count",
    "interface_unique_date_count",
    "interface_date_start",
    "interface_date_end",
    "interface_response_sha256",
    "interface_provenance",
)


class CoverageError(RuntimeError):
    """Raised when local coverage inventory input cannot be read."""


def _normalize_code(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if text.lower().endswith(".csv") or "/" in text or "\\" in text:
        text = Path(text).stem
    return text.zfill(6) if text.isdigit() else text


def _truthy(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _codes(rows: list[dict[str, Any]]) -> list[str]:
    return sorted(
        code for row in rows if (code := _normalize_code(row.get("code")))
    )


def _read_dict_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            return [dict(row) for row in csv.DictReader(handle)]
    except OSError as exc:
        raise CoverageError(f"failed to read CSV: {path}") from exc


def read_manifest(path: Path = DEFAULT_MANIFEST_PATH) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for row in _read_dict_csv(path):
        code = _normalize_code(row.get("code") or row.get("path"))
        if code:
            rows[code] = row
    return rows


def read_funds_universe(path: Path = DEFAULT_FUNDS_UNIVERSE_PATH) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for row in _read_dict_csv(path):
        code = _normalize_code(row.get("code") or row.get("fund_code") or row.get("symbol"))
        if code:
            rows[code] = row
    return rows


def read_fund_names(path: Path = DEFAULT_FUND_NAMES_PATH) -> dict[str, str]:
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CoverageError(f"failed to read fund names JSON: {path}") from exc

    names: dict[str, str] = {}
    if isinstance(raw, dict):
        for code, name in raw.items():
            normalized = _normalize_code(code)
            if normalized:
                names[normalized] = str(name)
    elif isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            code = _normalize_code(item.get("code") or item.get("fund_code") or item.get("symbol"))
            name = item.get("name") or item.get("fund_name")
            if code and name is not None:
                names[code] = str(name)
    return names


def list_nav_files(nav_dir: Path = DEFAULT_NAV_DIR) -> dict[str, Path]:
    if not nav_dir.exists():
        return {}
    if not nav_dir.is_dir():
        raise CoverageError(f"NAV path is not a directory: {nav_dir}")
    files: dict[str, Path] = {}
    for path in sorted(nav_dir.glob("*.csv")):
        code = _normalize_code(path.stem)
        if code:
            files[code] = path
    return files


def _read_nav_frame(path: Path) -> pd.DataFrame:
    try:
        return pd.read_csv(path, dtype=str)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()
    except (OSError, pd.errors.ParserError) as exc:
        raise CoverageError(f"failed to read NAV CSV: {path}") from exc


def _date_range(df: pd.DataFrame) -> tuple[str, str]:
    if df.empty or "date" not in df.columns:
        return "", ""
    dates = pd.to_datetime(df["date"], errors="coerce").dropna()
    if dates.empty:
        return "", ""
    return dates.min().date().isoformat(), dates.max().date().isoformat()


def _basis_reason(basis: dict[str, object]) -> str:
    reason = str(basis.get("degraded_reason") or "")
    if not bool(basis.get("degraded")):
        return reason

    selected = str(basis.get("nav_basis_used") or "")
    details: list[str] = []
    if bool(basis.get("has_adjusted_nav")) and not bool(basis.get("adjusted_nav_complete_positive")):
        details.append("adjusted_nav_incomplete_or_non_positive")
    if (
        bool(basis.get("has_acc_nav"))
        and not bool(basis.get("acc_nav_complete_positive"))
        and selected != "acc_nav"
    ):
        details.append("acc_nav_incomplete_or_non_positive")
    if details:
        return ";".join(details)
    return reason


def _source(code: str, manifest: dict[str, dict[str, str]], nav_files: dict[str, Path], universe: dict[str, dict[str, str]]) -> str:
    parts: list[str] = []
    if code in manifest:
        parts.append("manifest")
    if code in nav_files:
        parts.append("nav_file")
    if code in universe:
        parts.append("universe")
    return "+".join(parts)


def _fund_name(code: str, universe: dict[str, dict[str, str]], fund_names: dict[str, str]) -> str:
    row = universe.get(code, {})
    name = row.get("name") or row.get("fund_name")
    if name:
        return str(name)
    return fund_names.get(code, "")


def _row_from_missing_file(
    code: str,
    source: str,
    in_manifest: bool,
    in_universe: bool,
    fund_name: str,
) -> dict[str, Any]:
    basis = classify_nav_basis(pd.DataFrame(), context=f"nav_coverage:{code}:missing_file")
    return {
        "code": code,
        "source": source,
        "rows": 0,
        "date_start": "",
        "date_end": "",
        "has_unit_nav": bool(basis["has_unit_nav"]),
        "has_acc_nav": bool(basis["has_acc_nav"]),
        "acc_nav_complete_positive": bool(basis["acc_nav_complete_positive"]),
        "has_adjusted_nav": bool(basis["has_adjusted_nav"]),
        "adjusted_nav_complete_positive": bool(basis["adjusted_nav_complete_positive"]),
        "nav_basis_used": "",
        "return_basis": str(basis["return_basis"]),
        "research_only": True,
        "production_allowed": False,
        "degraded": True,
        "degraded_reason": "missing_nav_file",
        "in_manifest": in_manifest,
        "has_nav_file": False,
        "in_universe": in_universe,
        "fund_name": fund_name,
        "interface_observation_status": INTERFACE_UNKNOWN,
        "interface_observed_research_only": False,
        "interface_observation_count": 0,
        "interface_unique_date_count": 0,
        "interface_date_start": "",
        "interface_date_end": "",
        "interface_response_sha256": [],
        "interface_provenance": [],
    }


def _row_from_nav_file(
    code: str,
    path: Path,
    source: str,
    in_manifest: bool,
    in_universe: bool,
    fund_name: str,
) -> dict[str, Any]:
    df = _read_nav_frame(path)
    date_start, date_end = _date_range(df)
    basis = classify_nav_basis(df, context=f"nav_coverage:{path}")
    sidecar: dict[str, object] = {}
    sidecar_path = path.with_suffix(".metadata.json")
    if sidecar_path.is_file():
        try:
            payload = json.loads(sidecar_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                sidecar = payload
        except (OSError, UnicodeError, json.JSONDecodeError):
            sidecar = {}
    lane_specs = (
        ("unit_nav", "unit_nav" if "unit_nav" in df.columns else "nav"),
        ("acc_nav", "acc_nav"),
        ("adjusted_nav", "adjusted_nav"),
    )
    interface_audits: dict[str, dict[str, object]] = {}
    for canonical, column in lane_specs:
        if column not in df.columns:
            continue
        rows = []
        for row in df.to_dict(orient="records"):
            normalized = dict(row)
            normalized[canonical] = row.get(column)
            rows.append(normalized)
        interface_audits[canonical] = audit_interface_observations(
            code,
            rows,
            extract_observation_records(sidecar),
            expected_field=canonical,
            response_status=str(
                sidecar.get("interface_observation_status") or INTERFACE_UNKNOWN
            ),
            minimum_observations=252,
            adjusted_nav_semantics_proven=bool(
                sidecar.get("adjusted_nav_semantics_proven") is True
            ),
        )
    selected_interface = interface_audits.get(str(basis.get("nav_basis_used") or ""), {})
    if not selected_interface:
        selected_interface = next(iter(interface_audits.values()), {})
    audit_statuses = [str(item.get("status") or INTERFACE_UNKNOWN) for item in interface_audits.values()]
    if INTERFACE_EXPLICIT_OBSERVED in audit_statuses:
        interface_status = INTERFACE_EXPLICIT_OBSERVED
    elif INTERFACE_NOT_OBSERVED in audit_statuses:
        interface_status = INTERFACE_NOT_OBSERVED
    else:
        interface_status = INTERFACE_UNKNOWN
    return {
        "code": code,
        "source": source,
        "rows": int(len(df)),
        "date_start": date_start,
        "date_end": date_end,
        "has_unit_nav": bool(basis["has_unit_nav"]),
        "has_acc_nav": bool(basis["has_acc_nav"]),
        "acc_nav_complete_positive": bool(basis["acc_nav_complete_positive"]),
        "has_adjusted_nav": bool(basis["has_adjusted_nav"]),
        "adjusted_nav_complete_positive": bool(basis["adjusted_nav_complete_positive"]),
        "nav_basis_used": str(basis["nav_basis_used"]),
        "return_basis": str(basis["return_basis"]),
        "research_only": True,
        "production_allowed": False,
        "degraded": bool(basis["degraded"]),
        "degraded_reason": _basis_reason(basis),
        "in_manifest": in_manifest,
        "has_nav_file": True,
        "in_universe": in_universe,
        "fund_name": fund_name,
        "interface_observation_status": interface_status,
        "interface_observed_research_only": bool(
            any(bool(item.get("valid")) for item in interface_audits.values())
        ),
        "interface_observation_count": int(selected_interface.get("observed_row_count") or 0),
        "interface_unique_date_count": int(selected_interface.get("unique_date_count") or 0),
        "interface_date_start": selected_interface.get("date_start") or "",
        "interface_date_end": selected_interface.get("date_end") or "",
        "interface_response_sha256": list(selected_interface.get("response_sha256") or []),
        "interface_provenance": list(selected_interface.get("observations") or []),
    }


def build_coverage_rows(
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    nav_dir: Path = DEFAULT_NAV_DIR,
    funds_universe_path: Path = DEFAULT_FUNDS_UNIVERSE_PATH,
    fund_names_path: Path = DEFAULT_FUND_NAMES_PATH,
) -> list[dict[str, Any]]:
    manifest = read_manifest(manifest_path)
    nav_files = list_nav_files(nav_dir)
    universe = read_funds_universe(funds_universe_path)
    fund_names = read_fund_names(fund_names_path)

    codes = sorted(set(manifest) | set(nav_files) | set(universe))
    rows: list[dict[str, Any]] = []
    for code in codes:
        source = _source(code, manifest, nav_files, universe)
        in_manifest = code in manifest
        in_universe = code in universe
        name = _fund_name(code, universe, fund_names)
        if code in nav_files:
            rows.append(_row_from_nav_file(code, nav_files[code], source, in_manifest, in_universe, name))
        else:
            rows.append(_row_from_missing_file(code, source, in_manifest, in_universe, name))
    return rows


def build_coverage_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    unit_only_rows = [
        row
        for row in rows
        if str(row.get("nav_basis_used") or "") in {"unit_nav", "nav"}
        and _truthy(row.get("degraded"))
    ]
    unit_only_in_universe_rows = [
        row for row in unit_only_rows if _truthy(row.get("in_universe"))
    ]
    unit_only_out_universe_rows = [
        row for row in unit_only_rows if not _truthy(row.get("in_universe"))
    ]
    acc_complete_rows = [
        row for row in rows if _truthy(row.get("acc_nav_complete_positive"))
    ]
    adjusted_complete_rows = [
        row for row in rows if _truthy(row.get("adjusted_nav_complete_positive"))
    ]
    missing_in_universe_rows = [
        row
        for row in rows
        if _truthy(row.get("in_universe"))
        and not _truthy(row.get("has_nav_file"))
    ]

    return {
        "unit_only_in_universe": len(unit_only_in_universe_rows),
        "unit_only_out_universe": len(unit_only_out_universe_rows),
        "acc_nav_complete_codes": _codes(acc_complete_rows),
        "adjusted_nav_complete_codes": _codes(adjusted_complete_rows),
        "missing_in_universe": len(missing_in_universe_rows),
        "missing_in_universe_codes": _codes(missing_in_universe_rows),
    }


def _format_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    return str(value)


def write_csv(rows: list[dict[str, Any]], stream: TextIO) -> None:
    writer = csv.DictWriter(stream, fieldnames=OUTPUT_FIELDS, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({field: _format_value(row.get(field, "")) for field in OUTPUT_FIELDS})


def write_json(rows: list[dict[str, Any]], stream: TextIO) -> None:
    json.dump([{field: row.get(field, "") for field in OUTPUT_FIELDS} for row in rows], stream, ensure_ascii=False, indent=2)
    stream.write("\n")


def write_table(rows: list[dict[str, Any]], stream: TextIO) -> None:
    table = [{field: _format_value(row.get(field, "")) for field in OUTPUT_FIELDS} for row in rows]
    widths = {
        field: max(len(field), *(len(row[field]) for row in table)) if table else len(field)
        for field in OUTPUT_FIELDS
    }
    stream.write("  ".join(field.ljust(widths[field]) for field in OUTPUT_FIELDS) + "\n")
    stream.write("  ".join("-" * widths[field] for field in OUTPUT_FIELDS) + "\n")
    for row in table:
        stream.write("  ".join(row[field].ljust(widths[field]) for field in OUTPUT_FIELDS) + "\n")


def write_rows(rows: list[dict[str, Any]], output_format: str, stream: TextIO) -> None:
    if output_format == "json":
        write_json(rows, stream)
    elif output_format == "csv":
        write_csv(rows, stream)
    elif output_format == "table":
        write_table(rows, stream)
    else:
        raise CoverageError(f"unsupported output format: {output_format}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only NAV basis coverage inventory; writes nothing and never fetches network data."
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST_PATH)
    parser.add_argument("--nav-dir", type=Path, default=DEFAULT_NAV_DIR)
    parser.add_argument("--funds-universe", type=Path, default=DEFAULT_FUNDS_UNIVERSE_PATH)
    parser.add_argument("--fund-names", type=Path, default=DEFAULT_FUND_NAMES_PATH)
    parser.add_argument("--format", choices=("table", "csv", "json"), default="table")
    args = parser.parse_args(argv)

    try:
        rows = build_coverage_rows(
            manifest_path=args.manifest,
            nav_dir=args.nav_dir,
            funds_universe_path=args.funds_universe,
            fund_names_path=args.fund_names,
        )
        write_rows(rows, args.format, sys.stdout)
        return 0
    except CoverageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
