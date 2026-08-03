"""Build or verify the tracked pilot NAV manifest.

The script intentionally covers only the three force-added pilot NAV CSV files.
It does not scan the ignored data/historical/nav directory.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import subprocess
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd

from core.metrics import NAV_SOURCE_METADATA_FIELDS, classify_nav_basis, load_nav_source_metadata

DEFAULT_MANIFEST_PATH = ROOT / "docs" / "nav_historical_manifest.csv"
PILOT_NAV_PATHS = (
    ROOT / "data" / "historical" / "nav" / "012922.csv",
    ROOT / "data" / "historical" / "nav" / "017641.csv",
    ROOT / "data" / "historical" / "nav" / "021842.csv",
)
MANIFEST_FIELDS = (
    "code",
    "path",
    "rows",
    "start_date",
    "end_date",
    "columns",
    "has_unit_nav",
    "has_acc_nav",
    "has_adjusted_nav",
    "nav_eq_unit_nav",
    "acc_nav_complete_positive",
    "adjusted_nav_complete_positive",
    "nav_basis_used",
    "return_basis_candidate",
    "return_basis",
    "research_only",
    "production_allowed",
    "degraded",
    "degraded_reason",
    "date_unique",
    "date_monotonic",
    "sha256",
    "generated_from_commit",
)
CHECK_FIELDS = tuple(field for field in MANIFEST_FIELDS if field != "generated_from_commit")


class ManifestError(RuntimeError):
    """Raised when the pilot manifest cannot be built or verified."""


def _rel_path(path: Path) -> str:
    return path.resolve().relative_to(ROOT).as_posix()


def _run_git(args: list[str]) -> str:
    completed = subprocess.run(
        ["git", "-C", str(ROOT), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def _current_head() -> str:
    try:
        return _run_git(["rev-parse", "HEAD"])
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown"


def _assert_tracked(path: Path) -> None:
    rel = _rel_path(path)
    try:
        _run_git(["ls-files", "--error-unmatch", "--", rel])
    except subprocess.CalledProcessError as exc:
        raise ManifestError(f"{rel} is not tracked by git") from exc


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        columns = list(reader.fieldnames or [])
        rows = [dict(row) for row in reader]
    return columns, rows


def _to_decimal(value: str | None) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return Decimal(str(value).strip())
    except InvalidOperation:
        return None


def _positive_complete(rows: list[dict[str, str]], column: str) -> bool:
    if not rows:
        return False
    values = [_to_decimal(row.get(column)) for row in rows]
    return all(value is not None and value > 0 for value in values)


def _numeric_columns_equal(rows: list[dict[str, str]], left: str, right: str) -> bool:
    if not rows:
        return False
    for row in rows:
        left_value = _to_decimal(row.get(left))
        right_value = _to_decimal(row.get(right))
        if left_value is None or right_value is None or left_value != right_value:
            return False
    return True


def _date_flags(rows: list[dict[str, str]]) -> tuple[str, str, bool, bool]:
    parsed: list[date] = []
    for row in rows:
        raw = (row.get("date") or "").strip()
        try:
            parsed.append(date.fromisoformat(raw))
        except ValueError:
            return "", "", False, False

    if not parsed:
        return "", "", False, False

    unique = len(parsed) == len(set(parsed))
    monotonic = all(left <= right for left, right in zip(parsed, parsed[1:]))
    return parsed[0].isoformat(), parsed[-1].isoformat(), unique, monotonic


def _date_integrity(rows: list[dict[str, str]]) -> dict[str, object]:
    """Return audit facts without normalizing, sorting, or filling NAV rows."""
    parsed: list[date] = []
    invalid_dates = 0
    for row in rows:
        raw = (row.get("date") or "").strip()
        try:
            parsed.append(date.fromisoformat(raw))
        except ValueError:
            invalid_dates += 1

    duplicate_date_rows = len(parsed) - len(set(parsed))
    non_increasing_steps = sum(
        left >= right for left, right in zip(parsed, parsed[1:])
    )
    chronological = sorted(set(parsed))
    max_gap_days = max(
        (right - left).days for left, right in zip(chronological, chronological[1:])
    ) if len(chronological) > 1 else 0
    return {
        "duplicate_date_rows": int(max(duplicate_date_rows, 0)),
        "non_increasing_steps": int(non_increasing_steps),
        "invalid_date_rows": int(invalid_dates),
        "max_gap_days": int(max_gap_days),
        "coverage_start": min(parsed).isoformat() if parsed else "",
        "coverage_end": max(parsed).isoformat() if parsed else "",
        "date_valid": not invalid_dates,
        "date_unique": duplicate_date_rows == 0,
        "date_monotonic": non_increasing_steps == 0,
    }


def _bool(value: bool) -> str:
    return "true" if value else "false"


def _metadata_field_present(value: object) -> bool:
    if value in (None, ""):
        return False
    return str(value).strip().upper() not in {"NA", "N/A", "NONE", "NULL", "UNKNOWN"}


def build_manifest_rows() -> list[dict[str, str]]:
    current_head = _current_head()
    manifest_rows: list[dict[str, str]] = []

    for path in PILOT_NAV_PATHS:
        if not path.exists():
            raise ManifestError(f"{_rel_path(path)} does not exist")
        _assert_tracked(path)

        columns, rows = _read_csv(path)
        start_date, end_date, date_unique, date_monotonic = _date_flags(rows)
        column_set = set(columns)
        basis = classify_nav_basis(pd.DataFrame(rows, columns=columns), context=f"manifest:{_rel_path(path)}")

        manifest_rows.append(
            {
                "code": path.stem,
                "path": _rel_path(path),
                "rows": str(len(rows)),
                "start_date": start_date,
                "end_date": end_date,
                "columns": "|".join(columns),
                "has_unit_nav": _bool(bool(basis["has_unit_nav"])),
                "has_acc_nav": _bool(bool(basis["has_acc_nav"])),
                "has_adjusted_nav": _bool(bool(basis["has_adjusted_nav"])),
                "nav_eq_unit_nav": _bool(
                    {"nav", "unit_nav"}.issubset(column_set)
                    and _numeric_columns_equal(rows, "nav", "unit_nav")
                ),
                "acc_nav_complete_positive": _bool(bool(basis["acc_nav_complete_positive"])),
                "adjusted_nav_complete_positive": _bool(bool(basis["adjusted_nav_complete_positive"])),
                "nav_basis_used": str(basis["nav_basis_used"]),
                "return_basis_candidate": str(basis["return_basis_candidate"]),
                "return_basis": str(basis["return_basis"]),
                "research_only": _bool(bool(basis["research_only"])),
                "production_allowed": _bool(bool(basis["production_allowed"])),
                "degraded": _bool(bool(basis["degraded"])),
                "degraded_reason": str(basis["degraded_reason"]),
                "date_unique": _bool(date_unique),
                "date_monotonic": _bool(date_monotonic),
                "sha256": _sha256(path),
                "generated_from_commit": current_head,
            }
        )

    return manifest_rows


def audit_nav_integrity(paths: tuple[Path, ...] = PILOT_NAV_PATHS) -> dict[str, object]:
    """Audit NAV completeness, gaps, and basis strata for the pilot pool.

    This is deliberately an in-memory audit report.  It does not rewrite CSVs
    or promote ``acc_nav`` to adjusted NAV, and it keeps the manifest writer's
    backward-compatible schema separate from the richer diagnostics.
    """
    funds: dict[str, dict[str, object]] = {}
    basis_strata: dict[str, int] = {}
    valid_fund_count = 0
    for path in sorted(paths, key=lambda item: item.name):
        if not path.exists():
            funds[path.stem] = {"status": "missing", "path": _rel_path(path)}
            continue
        columns, rows = _read_csv(path)
        basis = classify_nav_basis(
            pd.DataFrame(rows, columns=columns),
            context=f"integrity:{_rel_path(path)}",
        )
        date_audit = _date_integrity(rows)
        source_metadata = load_nav_source_metadata(path.stem, path)
        source_metadata_fields = {
            field: source_metadata.get(field) for field in NAV_SOURCE_METADATA_FIELDS
        }
        missing_source_metadata = [
            field
            for field, value in source_metadata_fields.items()
            if not _metadata_field_present(value)
        ]
        return_basis = str(basis["return_basis"])
        basis_strata[return_basis] = basis_strata.get(return_basis, 0) + 1
        valid = bool(
            rows
            and date_audit["date_valid"]
            and date_audit["date_unique"]
            and date_audit["date_monotonic"]
            and return_basis != "no_usable_nav_research_only"
        )
        valid_fund_count += int(valid)
        funds[path.stem] = {
            "path": _rel_path(path),
            "rows": len(rows),
            "sha256": _sha256(path),
            "return_basis": return_basis,
            "nav_basis_used": str(basis["nav_basis_used"]),
            "research_only": bool(basis["research_only"]),
            "production_allowed": bool(basis["production_allowed"]),
            "source_metadata": source_metadata_fields,
            "source_metadata_missing": missing_source_metadata,
            "sha256_verified": source_metadata.get("sha256_verified"),
            "valid": valid,
            **date_audit,
        }

    return {
        "fund_count": len(funds),
        "valid_fund_count": valid_fund_count,
        "basis_strata": {key: basis_strata[key] for key in sorted(basis_strata)},
        "funds": {key: funds[key] for key in sorted(funds)},
    }


def read_manifest(path: Path = DEFAULT_MANIFEST_PATH) -> list[dict[str, str]]:
    if not path.exists():
        raise ManifestError(f"{_rel_path(path)} does not exist")
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != MANIFEST_FIELDS:
            actual = ",".join(reader.fieldnames or [])
            expected = ",".join(MANIFEST_FIELDS)
            raise ManifestError(f"manifest columns mismatch: expected {expected}; got {actual}")
        return [dict(row) for row in reader]


def write_manifest(rows: list[dict[str, str]], path: Path = DEFAULT_MANIFEST_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=MANIFEST_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def compare_manifest(existing: list[dict[str, str]], current: list[dict[str, str]]) -> list[str]:
    problems: list[str] = []
    existing_by_path = {row.get("path", ""): row for row in existing}
    current_by_path = {row.get("path", ""): row for row in current}

    missing = sorted(set(current_by_path) - set(existing_by_path))
    unexpected = sorted(set(existing_by_path) - set(current_by_path))
    problems.extend(f"missing manifest row: {path}" for path in missing)
    problems.extend(f"unexpected manifest row: {path}" for path in unexpected)

    for path in sorted(set(existing_by_path) & set(current_by_path)):
        existing_row = existing_by_path[path]
        current_row = current_by_path[path]
        for field in CHECK_FIELDS:
            if existing_row.get(field, "") != current_row.get(field, ""):
                problems.append(
                    f"{path}: {field} mismatch "
                    f"(manifest={existing_row.get(field, '')}, current={current_row.get(field, '')})"
                )

    return problems


def print_summary(rows: list[dict[str, str]]) -> None:
    for row in rows:
        print(
            "{code}: rows={rows}, range={start_date}..{end_date}, "
            "sha256={sha256}".format(
                code=row["code"],
                rows=row["rows"],
                start_date=row["start_date"],
                end_date=row["end_date"],
                sha256=row["sha256"],
            )
        )


def check_manifest(path: Path = DEFAULT_MANIFEST_PATH) -> int:
    current = build_manifest_rows()
    existing = read_manifest(path)
    problems = compare_manifest(existing, current)
    if problems:
        print("manifest check failed:", file=sys.stderr)
        for problem in problems:
            print(f"- {problem}", file=sys.stderr)
        return 1
    print(f"manifest check passed: {_rel_path(path)} covers {len(current)} pilot NAV files")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build or verify the manifest for the three tracked pilot NAV CSV files."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="write docs/nav_historical_manifest.csv")
    mode.add_argument("--check", action="store_true", help="verify manifest against current pilot NAV files")
    args = parser.parse_args(argv)

    try:
        current = build_manifest_rows()
        if args.write:
            write_manifest(current)
            print(f"wrote {_rel_path(DEFAULT_MANIFEST_PATH)} with {len(current)} rows")
            print_summary(current)
            return 0
        if args.check:
            return check_manifest()

        print_summary(current)
        if DEFAULT_MANIFEST_PATH.exists():
            problems = compare_manifest(read_manifest(), current)
            if problems:
                print(f"dry-run: {_rel_path(DEFAULT_MANIFEST_PATH)} differs; run with --check for details")
            else:
                print(f"dry-run: {_rel_path(DEFAULT_MANIFEST_PATH)} matches current pilot NAV files")
        else:
            print(f"dry-run: {_rel_path(DEFAULT_MANIFEST_PATH)} is missing; run with --write to create it")
        return 0
    except ManifestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
