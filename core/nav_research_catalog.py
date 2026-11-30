"""Read-only local NAV cataloging and research screening.

This module deliberately stops at local technical evidence.  It does not fetch
data, infer source credibility, repair sidecars, fill calendars, or promote an
accumulated NAV column to adjusted NAV.
"""

from __future__ import annotations

import csv
import hashlib
import json
import subprocess
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Mapping

from core.backtest.canonical import canonical_json_sha256
from core.interface_observations import (
    INTERFACE_EXPLICIT_OBSERVED,
    INTERFACE_NOT_OBSERVED,
    UNKNOWN as INTERFACE_UNKNOWN,
    audit_interface_observations,
    extract_observation_records,
)
from core.nav_quality_contract import FULL_FUND_RESEARCH_STANDARD


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_NAV_DIR = ROOT / "data" / "historical" / "nav"
DEFAULT_MANIFEST_PATH = ROOT / "docs" / "nav_historical_manifest.csv"
DEFAULT_FUNDS_UNIVERSE_PATH = ROOT / "data" / "historical" / "funds_universe.csv"
DEFAULT_FUND_NAMES_PATH = ROOT / "data" / "fund_names.json"

UNKNOWN = "UNKNOWN"
SOURCE_CREDIBILITY_UNVERIFIED = "UNVERIFIED"
BACKTEST_CREDIBILITY_BLOCKED = "BACKTEST_CREDIBILITY_BLOCKED"

BASIS_CHOICES = frozenset({"unit", "acc", "adjusted", "both"})
RESEARCH_INPUT_LANES = frozenset(
    {"strict_research", "interface_observed_research_only"}
)
LANE_BASIS = {
    "unit": ("unit_nav", "unit_nav_unadjusted_research_only"),
    "acc": ("acc_nav", "acc_nav_research_only"),
    "adjusted": ("adjusted_nav", "adjusted_nav_research_candidate"),
}

# Keep the output schema explicit and stable.  The extra aliases (``code``,
# ``rows``, ``sha256``) make the catalog easy to consume beside the older
# manifest without changing that manifest.
CATALOG_FIELDS = (
    "status",
    "code",
    "fund_code",
    "name",
    "fund_name",
    "manager",
    "share_class",
    "fund_type",
    "csv_path",
    "sidecar_path",
    "manifest_path",
    "csv_exists",
    "sidecar_exists",
    "sidecar_valid",
    "csv_parse_status",
    "csv_error",
    "csv_rows",
    "rows",
    "coverage_start",
    "coverage_end",
    "start_date",
    "end_date",
    "coverage_years",
    "date_valid",
    "duplicate_date_rows",
    "date_unique",
    "non_increasing_steps",
    "date_monotonic",
    "max_gap_days",
    "calendar_gap_status",
    "columns",
    "unit_nav_column",
    "unit_nav_status",
    "unit_nav_observations",
    "unit_nav_lane",
    "unit_nav_research_basis",
    "acc_nav_column",
    "acc_nav_status",
    "acc_nav_observations",
    "acc_nav_lane",
    "acc_nav_research_basis",
    "adjusted_nav_column",
    "adjusted_nav_status",
    "adjusted_nav_observations",
    "adjusted_nav_lane",
    "adjusted_nav_semantics_proven",
    "adjusted_nav_research_basis",
    "research_input_lane",
    "interface_observation_status",
    "interface_observed_research_only",
    "interface_observation_count",
    "interface_unique_date_count",
    "interface_date_start",
    "interface_date_end",
    "interface_response_sha256",
    "interface_provenance",
    "selected_basis",
    "selected_nav_column",
    "selected_observations",
    "basis_status",
    "csv_sha256",
    "sha256",
    "sidecar_sha256",
    "declared_csv_sha256",
    "hash_status",
    "hash_verified",
    "source_id",
    "source_family",
    "source_version",
    "source_metadata_status",
    "source_metadata_known_count",
    "date_semantics",
    "currency",
    "timezone",
    "fx_status",
    "license_status",
    "local_data_quality",
    "block_reasons",
    "warning_reasons",
    "source_credibility_status",
    "research_only",
    "backtest_credibility",
    "gate_unlock",
    "production_allowed",
    "include_code",
    "audit_queue_status",
    "audit_queue_rank",
)

_UNKNOWN_VALUES = frozenset({"", "NA", "N/A", "NONE", "NULL", "UNKNOWN"})
_SOURCE_METADATA_KEYS = (
    "source_id",
    "source_family",
    "source_version",
    "date_semantics",
    "currency",
    "timezone",
    "fx_status",
    "license_status",
)


@dataclass(frozen=True)
class ScreeningConfig:
    """Local screening thresholds and queue policy."""

    basis: str = "both"
    min_observations: int = 252
    min_history_years: float = 3
    max_gap_days: int = 45
    audit_limit: int = 10
    include_codes: tuple[str, ...] = ()
    research_input_lane: str = "strict_research"

    def __post_init__(self) -> None:
        if self.basis not in BASIS_CHOICES:
            raise ValueError(f"basis must be one of {sorted(BASIS_CHOICES)}")
        if self.min_observations < 1:
            raise ValueError("min_observations must be positive")
        if self.min_history_years < 0:
            raise ValueError("min_history_years must be non-negative")
        if self.max_gap_days < 0:
            raise ValueError("max_gap_days must be non-negative")
        if self.audit_limit < 0:
            raise ValueError("audit_limit must be non-negative")
        if self.research_input_lane not in RESEARCH_INPUT_LANES:
            raise ValueError(
                "research_input_lane must be one of "
                f"{sorted(RESEARCH_INPUT_LANES)}"
            )
        object.__setattr__(
            self,
            "include_codes",
            tuple(sorted({_normalize_code(code) for code in self.include_codes if str(code).strip()})),
        )


@dataclass(frozen=True)
class ScreeningResult:
    """Catalog rows plus the derived queue and input inventory."""

    catalog: list[dict[str, Any]]
    audit_queue: list[dict[str, Any]]
    summary: dict[str, Any]
    input_files: list[dict[str, Any]]


@dataclass(frozen=True)
class ResearchCohortConfig:
    """Frozen thresholds for the research-only unit-NAV cohort."""

    required_cohort_size: int = 50
    min_history_years: float = FULL_FUND_RESEARCH_STANDARD.min_history_years
    min_observations: int = FULL_FUND_RESEARCH_STANDARD.min_observations
    max_gap_days: int = FULL_FUND_RESEARCH_STANDARD.max_gap_days
    return_basis: str = FULL_FUND_RESEARCH_STANDARD.return_basis

    def __post_init__(self) -> None:
        if self.required_cohort_size < 1:
            raise ValueError("required_cohort_size must be positive")
        if self.min_history_years < 0:
            raise ValueError("min_history_years must be non-negative")
        if self.min_observations < 1:
            raise ValueError("min_observations must be positive")
        if self.max_gap_days < 1:
            raise ValueError("max_gap_days must be positive")
        if self.return_basis != FULL_FUND_RESEARCH_STANDARD.return_basis:
            raise ValueError("research-only cohort is frozen to unit_nav_unadjusted_research_only")


@dataclass(frozen=True)
class ResearchCohortResult:
    """Deterministic, non-mutating selection result for a research-only cohort."""

    selected_codes: tuple[str, ...]
    eligible_codes: tuple[str, ...]
    rejected_codes: dict[str, tuple[str, ...]]
    selected_records: tuple[dict[str, Any], ...]
    input_files: tuple[dict[str, Any], ...]
    input_hash: str
    cohort_count: int
    eligible_count: int
    required_cohort_size: int
    min_history_years: float
    min_observations: int
    max_gap_days: int
    cohort_status: str
    result_hash: str

    def _payload(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "artifact_type": "NAV_RESEARCH_ONLY_COHORT",
            "selected_codes": list(self.selected_codes),
            "eligible_codes": list(self.eligible_codes),
            "rejected_codes": {
                code: list(reasons)
                for code, reasons in sorted(self.rejected_codes.items())
            },
            "selected_records": [dict(record) for record in self.selected_records],
            "input_files": [dict(record) for record in self.input_files],
            "input_hash": self.input_hash,
            "cohort_count": self.cohort_count,
            "eligible_count": self.eligible_count,
            "required_cohort_size": self.required_cohort_size,
            "minimum_history_years": self.min_history_years,
            "minimum_observations": self.min_observations,
            "max_gap_days": self.max_gap_days,
            "criteria": {
                "return_basis": "unit_nav_unadjusted_research_only",
                "minimum_history_years": self.min_history_years,
                "minimum_observations": self.min_observations,
                "max_gap_days": self.max_gap_days,
                "dates_strictly_increasing": True,
                "nav_values_finite_positive": True,
                "csv_hash_verified": True,
                "mixed_acc_nav_rejected": True,
                "mixed_adjusted_nav_rejected": True,
            },
            "cohort_status": self.cohort_status,
            "selection_basis": "unit_nav_unadjusted_research_only",
            "source_credibility": SOURCE_CREDIBILITY_UNVERIFIED,
            "source_credibility_status": SOURCE_CREDIBILITY_UNVERIFIED,
            "strict_evidence_status": "PENDING_STRICT_AUDIT",
            "research_only": True,
            "backtest_credibility": BACKTEST_CREDIBILITY_BLOCKED,
            "gate_unlock": False,
            "optimization_allowed": False,
            "shadow_allowed": False,
            "production_allowed": False,
        }

    def to_dict(self) -> dict[str, Any]:
        payload = self._payload()
        payload["result_hash"] = self.result_hash
        return payload


@dataclass(frozen=True)
class _CsvRead:
    ok: bool
    columns: list[str]
    rows: list[dict[str, str | None]]
    error: str = ""


@dataclass(frozen=True)
class _DateAudit:
    valid: bool
    unique: bool
    monotonic: bool
    duplicate_rows: int
    non_increasing_steps: int
    invalid_rows: int
    start: str
    end: str
    max_gap_days: int
    coverage_years: float


@dataclass(frozen=True)
class _Lane:
    column: str
    status: str
    lane: str
    observations: int
    reason: str
    basis: str


@dataclass(frozen=True)
class _Sidecar:
    path: Path | None
    exists: bool
    valid: bool
    metadata: dict[str, Any]
    error: str = ""


def _normalize_code(value: object) -> str:
    text = str(value or "").strip()
    if text.isdigit() and len(text) <= 6:
        return text.zfill(6)
    return text


def _code_aliases(value: object) -> set[str]:
    text = str(value or "").strip()
    aliases = {text} if text else set()
    normalized = _normalize_code(text)
    if normalized:
        aliases.add(normalized)
    return aliases


def _is_known(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return value.strip().upper() not in _UNKNOWN_VALUES
    return True


def _text(value: object) -> str:
    if not _is_known(value):
        return UNKNOWN
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value).strip()


def _pick(mapping: Mapping[str, Any], *keys: str) -> object:
    for key in keys:
        if key in mapping and _is_known(mapping[key]):
            return mapping[key]
    nested = mapping.get("fund")
    if isinstance(nested, Mapping):
        for key in keys:
            if key in nested and _is_known(nested[key]):
                return nested[key]
    return None


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _relative_path(path: Path | None) -> str:
    if path is None:
        return ""
    resolved = path.resolve()
    try:
        return resolved.relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def _read_csv(path: Path) -> _CsvRead:
    if not path.exists():
        return _CsvRead(False, [], [], "CSV_MISSING")
    if path.stat().st_size == 0:
        return _CsvRead(False, [], [], "CSV_EMPTY")
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            columns = [str(column).strip() for column in (reader.fieldnames or [])]
            if not columns:
                return _CsvRead(False, [], [], "CSV_NO_HEADER")
            if len(columns) != len(set(columns)):
                return _CsvRead(False, columns, [], "CSV_DUPLICATE_COLUMNS")
            rows: list[dict[str, str | None]] = []
            for row in reader:
                if None in row:
                    return _CsvRead(False, columns, rows, "CSV_ROW_WIDTH_MISMATCH")
                rows.append({column: row.get(column) for column in columns})
    except (OSError, UnicodeError, csv.Error) as exc:
        return _CsvRead(False, [], [], f"CSV_PARSE_ERROR:{type(exc).__name__}")
    if not rows:
        return _CsvRead(False, columns, [], "CSV_EMPTY")
    return _CsvRead(True, columns, rows)


def _read_sidecar(path: Path | None) -> _Sidecar:
    if path is None or not path.exists():
        return _Sidecar(path, False, False, {}, "SIDECAR_MISSING")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        return _Sidecar(path, True, False, {}, f"SIDECAR_INVALID_JSON:{type(exc).__name__}")
    if not isinstance(payload, Mapping):
        return _Sidecar(path, True, False, {}, "SIDECAR_TOP_LEVEL_NOT_OBJECT")
    return _Sidecar(path, True, True, dict(payload))


def _to_positive_decimal(value: object) -> Decimal | None:
    if value is None or not str(value).strip():
        return None
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or number <= 0:
        return None
    return number


def _date_audit(rows: Iterable[Mapping[str, object]], columns: set[str]) -> _DateAudit:
    rows_list = list(rows)
    parsed: list[date] = []
    invalid_rows = 0
    if "date" not in columns:
        invalid_rows = len(rows_list) or 1
    else:
        for row in rows_list:
            raw = str(row.get("date") or "").strip()
            try:
                parsed.append(date.fromisoformat(raw))
            except ValueError:
                invalid_rows += 1

    duplicate_rows = max(len(parsed) - len(set(parsed)), 0)
    non_increasing = sum(left >= right for left, right in zip(parsed, parsed[1:]))
    unique_dates = sorted(set(parsed))
    max_gap = max(
        (right - left).days for left, right in zip(unique_dates, unique_dates[1:])
    ) if len(unique_dates) > 1 else 0
    start = min(parsed).isoformat() if parsed else ""
    end = max(parsed).isoformat() if parsed else ""
    coverage_years = ((max(parsed) - min(parsed)).days + 1) / 365.2425 if parsed else 0.0
    return _DateAudit(
        valid=invalid_rows == 0 and bool(parsed),
        unique=duplicate_rows == 0,
        monotonic=non_increasing == 0,
        duplicate_rows=duplicate_rows,
        non_increasing_steps=non_increasing,
        invalid_rows=invalid_rows,
        start=start,
        end=end,
        max_gap_days=max_gap,
        coverage_years=coverage_years,
    )


def _adjusted_semantics_proven(metadata: Mapping[str, Any]) -> bool:
    if metadata.get("adjusted_nav_semantics_proven") is True:
        return True
    proof = metadata.get("adjusted_nav_proof")
    return isinstance(proof, Mapping) and (
        proof.get("explicit") is True
        or str(proof.get("status", "")).strip().lower() == "proven"
    )


def _evaluate_lane(
    rows: list[Mapping[str, object]],
    columns: set[str],
    column: str,
    basis: str,
    min_observations: int,
    *,
    semantics_proven: bool = True,
) -> _Lane:
    if column not in columns:
        return _Lane("", "UNAVAILABLE", "UNAVAILABLE", 0, "MISSING_COLUMN", basis)
    observations = sum(1 for row in rows if _to_positive_decimal(row.get(column)) is not None)
    if observations != len(rows):
        return _Lane(
            column,
            "INVALID_VALUES",
            "BLOCKED",
            observations,
            "NAV_NOT_COMPLETE_POSITIVE",
            basis,
        )
    if not semantics_proven:
        return _Lane(
            column,
            "SEMANTICS_NOT_PROVEN",
            "BLOCKED",
            observations,
            "ADJUSTED_NAV_SEMANTICS_NOT_PROVEN",
            basis,
        )
    if observations < min_observations:
        return _Lane(
            column,
            "TOO_SHORT",
            "BLOCKED",
            observations,
            "NAV_OBSERVATIONS_BELOW_MINIMUM",
            basis,
        )
    return _Lane(column, "AVAILABLE", "PASS", observations, "", basis)


def _declared_csv_hash(metadata: Mapping[str, Any]) -> str:
    for key in ("csv_sha256", "sha256", "nav_sha256", "file_sha256", "hash"):
        value = metadata.get(key)
        if _is_known(value):
            return str(value).strip().lower()
    return ""


def _read_json_records(path: Path | None) -> tuple[dict[str, dict[str, Any]], str]:
    if path is None or not path.exists():
        return {}, ""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        return {}, f"{_relative_path(path)}:{type(exc).__name__}"

    records: dict[str, dict[str, Any]] = {}
    if isinstance(payload, Mapping):
        for raw_code, value in payload.items():
            if isinstance(value, Mapping):
                record = dict(value)
                record.setdefault("code", raw_code)
            else:
                record = {"code": raw_code, "name": value}
            records[_normalize_code(raw_code)] = record
        return records, ""
    if isinstance(payload, list):
        for item in payload:
            if not isinstance(item, Mapping):
                continue
            raw_code = _pick(item, "code", "fund_code", "fund_id")
            if _is_known(raw_code):
                records[_normalize_code(raw_code)] = dict(item)
        return records, ""
    return {}, f"{_relative_path(path)}:JSON_TOP_LEVEL_NOT_OBJECT_OR_LIST"


def _read_csv_records(path: Path | None) -> tuple[dict[str, dict[str, Any]], str]:
    if path is None or not path.exists():
        return {}, ""
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            records: dict[str, dict[str, Any]] = {}
            for row in reader:
                raw_code = _pick(row, "code", "fund_code", "fund_id", "id")
                if _is_known(raw_code):
                    records[_normalize_code(raw_code)] = dict(row)
    except (OSError, UnicodeError, csv.Error) as exc:
        return {}, f"{_relative_path(path)}:{type(exc).__name__}"
    return records, ""


def _manifest_records(path: Path | None) -> tuple[dict[str, dict[str, Any]], str]:
    return _read_csv_records(path)


def _name_from_records(code: str, *records: Mapping[str, Any]) -> str:
    for record in records:
        value = _pick(record, "fund_name", "name", "fund")
        if _is_known(value) and not isinstance(value, Mapping):
            return _text(value)
    return UNKNOWN


def _record_field(code: str, key_aliases: tuple[str, ...], *records: Mapping[str, Any]) -> str:
    for record in records:
        value = _pick(record, *key_aliases)
        if _is_known(value):
            return _text(value)
    return UNKNOWN


def _source_metadata_status(metadata: Mapping[str, Any], extra: Mapping[str, str]) -> tuple[str, int]:
    values: dict[str, object] = dict(metadata)
    values.update(extra)
    known = sum(1 for key in _SOURCE_METADATA_KEYS if _is_known(values.get(key)))
    if known == 0:
        return UNKNOWN, known
    if known < len(_SOURCE_METADATA_KEYS):
        return "PARTIAL", known
    return "COMPLETE", known


def _input_files(
    nav_dir: Path,
    optional_paths: Iterable[Path | None],
) -> list[dict[str, Any]]:
    paths: set[Path] = set()
    if nav_dir.exists():
        paths.update(path for path in nav_dir.glob("*.csv") if path.is_file())
        paths.update(path for path in nav_dir.glob("*.metadata.json") if path.is_file())
    paths.update(path for path in optional_paths if path is not None and path.is_file())
    result: list[dict[str, Any]] = []
    for path in sorted(paths, key=lambda item: _relative_path(item)):
        result.append(
            {
                "path": _relative_path(path),
                "sha256": _sha256(path),
                "size_bytes": path.stat().st_size,
            }
        )
    return result


def _git_head() -> str:
    try:
        completed = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return UNKNOWN
    return completed.stdout.strip() or UNKNOWN


def _sidecar_map(nav_dir: Path) -> tuple[dict[str, list[Path]], list[Path]]:
    mapping: dict[str, list[Path]] = {}
    for path in sorted(nav_dir.glob("*.metadata.json"), key=lambda item: item.name):
        stem = path.name[: -len(".metadata.json")]
        code = Path(stem[:-4] if stem.endswith(".csv") else stem).stem
        mapping.setdefault(_normalize_code(code), []).append(path)
    return mapping, [path for paths in mapping.values() for path in paths]


def _choose_sidecar(csv_path: Path | None, candidates: list[Path]) -> Path | None:
    if csv_path is None or not candidates:
        return candidates[0] if candidates else None
    preferred = (
        csv_path.with_suffix(".metadata.json"),
        Path(f"{csv_path}.metadata.json"),
    )
    for path in preferred:
        if path in candidates:
            return path
    return sorted(candidates, key=lambda item: item.name)[0]


def _row_csv_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def _selected_lanes(basis: str) -> tuple[str, ...]:
    if basis == "both":
        return ("unit", "acc", "adjusted")
    return (basis,)


def _interface_audit_for_lane(
    code: str,
    rows: list[Mapping[str, object]],
    lane_name: str,
    lane: _Lane,
    metadata: Mapping[str, Any],
    *,
    minimum_observations: int,
) -> dict[str, object]:
    canonical_field = {
        "unit": "unit_nav",
        "acc": "acc_nav",
        "adjusted": "adjusted_nav",
    }[lane_name]
    if not lane.column:
        return {
            "code": code,
            "status": INTERFACE_UNKNOWN,
            "valid": False,
            "interface_observed_research_only": False,
            "row_count": 0,
            "observed_row_count": 0,
            "unique_date_count": 0,
            "date_start": None,
            "date_end": None,
            "response_sha256": [],
            "observations": [],
            "reasons": ["INTERFACE_NAV_COLUMN_UNAVAILABLE"],
            "source_credibility": SOURCE_CREDIBILITY_UNVERIFIED,
        }
    normalized_rows = []
    for row in rows:
        normalized = dict(row)
        normalized[canonical_field] = row.get(lane.column)
        normalized_rows.append(normalized)
    result = audit_interface_observations(
        code,
        normalized_rows,
        extract_observation_records(metadata),
        expected_field=canonical_field,
        response_status=str(
            metadata.get("interface_observation_status") or INTERFACE_UNKNOWN
        ),
        minimum_observations=minimum_observations,
        adjusted_nav_semantics_proven=_adjusted_semantics_proven(metadata),
    )
    result["selected_column"] = lane.column
    result["return_basis"] = lane.basis
    return result


def _build_row(
    code: str,
    *,
    csv_path: Path | None,
    manifest_path: Path | None,
    sidecar: _Sidecar,
    local_records: tuple[Mapping[str, Any], ...],
    name_record: Mapping[str, Any],
    config: ScreeningConfig,
    input_errors: tuple[str, ...],
) -> dict[str, Any]:
    metadata = sidecar.metadata
    csv_hash = _sha256(csv_path) if csv_path is not None and csv_path.exists() else ""
    sidecar_hash = _sha256(sidecar.path) if sidecar.path is not None and sidecar.path.exists() else ""
    declared_hash = _declared_csv_hash(metadata) if sidecar.valid else ""
    if not sidecar.exists:
        hash_status = "MISSING_SIDECAR"
    elif not sidecar.valid:
        hash_status = "INVALID_SIDECAR"
    elif not csv_hash:
        hash_status = "CSV_MISSING"
    elif not declared_hash:
        hash_status = "UNDECLARED"
    elif declared_hash == csv_hash.lower():
        hash_status = "VERIFIED"
    else:
        hash_status = "MISMATCH"
    hash_verified = hash_status == "VERIFIED"

    csv_result = _read_csv(csv_path) if csv_path is not None else _CsvRead(False, [], [], "CSV_MISSING")
    rows = csv_result.rows
    columns = set(csv_result.columns)
    dates = _date_audit(rows, columns) if csv_result.ok else _DateAudit(
        False, True, True, 0, 0, 0, "", "", 0, 0.0
    )

    unit_column = "unit_nav" if "unit_nav" in columns else ("nav" if "nav" in columns else "")
    unit_lane = _evaluate_lane(
        rows,
        columns,
        unit_column,
        "unit_nav_unadjusted_research_only",
        config.min_observations,
    ) if unit_column else _Lane(
        "", "UNAVAILABLE", "UNAVAILABLE", 0, "MISSING_UNIT_NAV_AND_LEGACY_NAV", "unit_nav_unadjusted_research_only"
    )
    acc_lane = _evaluate_lane(
        rows,
        columns,
        "acc_nav",
        "acc_nav_research_only",
        config.min_observations,
    )
    adjusted_proven = _adjusted_semantics_proven(metadata) if sidecar.valid else False
    adjusted_lane = _evaluate_lane(
        rows,
        columns,
        "adjusted_nav",
        "adjusted_nav_research_candidate",
        config.min_observations,
        semantics_proven=adjusted_proven,
    )
    interface_audits = {
        lane_name: _interface_audit_for_lane(
            code,
            rows,
            lane_name,
            lane,
            metadata,
            minimum_observations=config.min_observations,
        )
        for lane_name, lane in (
            ("unit", unit_lane),
            ("acc", acc_lane),
            ("adjusted", adjusted_lane),
        )
    }

    blocks: list[str] = []
    warnings: list[str] = []
    if csv_path is None or not csv_path.exists():
        blocks.append("CSV_MISSING")
    elif not csv_result.ok:
        blocks.append(csv_result.error or "CSV_PARSE_ERROR")
    if not sidecar.exists:
        blocks.append("SIDECAR_MISSING")
    elif not sidecar.valid:
        blocks.append(sidecar.error or "SIDECAR_INVALID")
    if hash_status == "MISMATCH":
        blocks.append("CSV_SHA256_MISMATCH")
    if csv_result.ok:
        if dates.invalid_rows:
            blocks.append("DATE_INVALID_OR_MISSING")
        if dates.duplicate_rows:
            blocks.append("DATE_DUPLICATE")
        if dates.non_increasing_steps:
            blocks.append("DATE_NOT_STRICTLY_INCREASING")
    for lane_name in _selected_lanes(config.basis):
        lane = {"unit": unit_lane, "acc": acc_lane, "adjusted": adjusted_lane}[lane_name]
        if lane.lane != "PASS":
            blocks.append(f"{lane_name.upper()}_BASIS:{lane.reason or lane.status}")
    if config.basis == "both" and any(
        lane.lane == "PASS" for lane in (unit_lane, acc_lane, adjusted_lane)
    ):
        # A passing lane is enough for ``both``; the lanes remain separate.
        blocks = [reason for reason in blocks if not reason.startswith(("UNIT_BASIS:", "ACC_BASIS:", "ADJUSTED_BASIS:"))]
    elif config.basis == "both" and not any(
        lane.lane == "PASS" for lane in (unit_lane, acc_lane, adjusted_lane)
    ):
        blocks.append("NO_SELECTED_NAV_BASIS")

    selected_interface = next(
        (
            interface_audits[lane_name]
            for lane_name in _selected_lanes(config.basis)
            if bool(interface_audits[lane_name].get("valid"))
        ),
        None,
    )
    if selected_interface is None:
        selected_interface = next(
            (
                interface_audits[lane_name]
                for lane_name in _selected_lanes(config.basis)
                if interface_audits[lane_name].get("status")
                in {INTERFACE_EXPLICIT_OBSERVED, INTERFACE_NOT_OBSERVED}
            ),
            interface_audits[_selected_lanes(config.basis)[0]],
        )
    if config.research_input_lane == "interface_observed_research_only":
        if not bool(selected_interface.get("valid")):
            interface_reasons = list(selected_interface.get("reasons") or [])
            if any(
                str(reason).startswith(
                    ("OBSERVATIONS_BELOW_MINIMUM", "UNIQUE_OBSERVATION_DATES_BELOW_MINIMUM")
                )
                for reason in interface_reasons
            ) and not any(
                str(reason).startswith(
                    (
                        "CSV_",
                        "OBSERVATION_",
                        "ADJUSTED_NAV_SEMANTICS_NOT_PROVEN",
                    )
                )
                for reason in interface_reasons
            ):
                blocks.append("COLD_START_NOT_ADMITTED")
            else:
                blocks.append("INTERFACE_OBSERVATION_CONTRACT_REJECTED")

    if hash_status == "UNDECLARED":
        warnings.append("CSV_SHA256_UNDECLARED")
    if dates.valid and dates.coverage_years < config.min_history_years:
        warnings.append("HISTORY_SHORTER_THAN_MIN_YEARS")
    if dates.valid and dates.max_gap_days > config.max_gap_days:
        warnings.append("MAX_DATE_GAP_EXCEEDS_THRESHOLD")
    if "adjusted_nav" in columns and not adjusted_proven:
        warnings.append("ADJUSTED_NAV_SEMANTICS_NOT_PROVEN")

    fund_name = _name_from_records(code, metadata, *local_records, name_record)
    manager = _record_field(code, ("manager", "manager_name", "fund_manager", "management_company"), metadata, *local_records)
    share_class = _record_field(code, ("share_class", "share", "class", "share_type"), metadata, *local_records)
    fund_type = _record_field(code, ("fund_type", "type", "category"), metadata, *local_records)
    source_values = {
        "source_id": _record_field(code, ("source_id",), metadata, *local_records),
        "source_family": _record_field(code, ("source_family",), metadata, *local_records),
        "source_version": _record_field(code, ("source_version",), metadata, *local_records),
        "date_semantics": _record_field(code, ("date_semantics", "date_type"), metadata, *local_records),
        "currency": _record_field(code, ("currency", "ccy"), metadata, *local_records),
        "timezone": _record_field(code, ("timezone", "time_zone", "tz"), metadata, *local_records),
        "fx_status": _record_field(code, ("fx_status", "fx_basis", "fx_evidence_status", "fx"), metadata, *local_records),
        "license_status": _record_field(code, ("license_status", "license", "license_compliance", "permission_status"), metadata, *local_records),
    }
    source_status, source_known_count = _source_metadata_status(metadata, source_values)
    if source_status != "COMPLETE":
        warnings.append("UNKNOWN_SOURCE_METADATA")
    for key in ("date_semantics", "currency", "timezone", "license_status", "fx_status"):
        if source_values[key] == UNKNOWN:
            warnings.append(f"UNKNOWN_{key.upper()}")
    if fund_name == UNKNOWN:
        warnings.append("UNKNOWN_FUND_NAME")
    if manager == UNKNOWN:
        warnings.append("UNKNOWN_MANAGER")
    if share_class == UNKNOWN:
        warnings.append("UNKNOWN_SHARE_CLASS")
    if input_errors:
        warnings.extend(f"OPTIONAL_INPUT_ERROR:{error}" for error in input_errors)

    selected = next(
        (lane for lane in (unit_lane, acc_lane, adjusted_lane) if lane.lane == "PASS"),
        None,
    )
    if config.basis != "both":
        selected = {"unit": unit_lane, "acc": acc_lane, "adjusted": adjusted_lane}[config.basis]
    if config.research_input_lane == "interface_observed_research_only" and selected_interface.get("valid"):
        selected_observation_count = int(selected_interface.get("unique_date_count") or 0)
    else:
        selected_observation_count = selected.observations if selected else 0
    if config.research_input_lane == "interface_observed_research_only" and "COLD_START_NOT_ADMITTED" in blocks:
        status = "COLD_START_NOT_ADMITTED"
    else:
        status = "BLOCKED" if blocks else "RESEARCH_CANDIDATE"
    local_quality = "BLOCKED" if blocks else ("WARN" if warnings else "PASS")
    interface_statuses = [
        str(audit.get("status") or INTERFACE_UNKNOWN)
        for audit in interface_audits.values()
    ]
    if any(status_value == INTERFACE_EXPLICIT_OBSERVED for status_value in interface_statuses):
        aggregate_interface_status = INTERFACE_EXPLICIT_OBSERVED
    elif any(status_value == INTERFACE_NOT_OBSERVED for status_value in interface_statuses):
        aggregate_interface_status = INTERFACE_NOT_OBSERVED
    else:
        aggregate_interface_status = INTERFACE_UNKNOWN
    row: dict[str, Any] = {field: "" for field in CATALOG_FIELDS}
    row.update(
        {
            "status": status,
            "code": code,
            "fund_code": code,
            "name": fund_name,
            "fund_name": fund_name,
            "manager": manager,
            "share_class": share_class,
            "fund_type": fund_type,
            "csv_path": _relative_path(csv_path),
            "sidecar_path": _relative_path(sidecar.path),
            "manifest_path": _relative_path(manifest_path),
            "csv_exists": csv_path is not None and csv_path.exists(),
            "sidecar_exists": sidecar.exists,
            "sidecar_valid": sidecar.valid,
            "csv_parse_status": "PASS" if csv_result.ok else "BLOCKED",
            "csv_error": csv_result.error,
            "csv_rows": len(rows),
            "rows": len(rows),
            "coverage_start": dates.start,
            "coverage_end": dates.end,
            "start_date": dates.start,
            "end_date": dates.end,
            "coverage_years": round(dates.coverage_years, 6),
            "date_valid": dates.valid,
            "duplicate_date_rows": dates.duplicate_rows,
            "date_unique": dates.unique,
            "non_increasing_steps": dates.non_increasing_steps,
            "date_monotonic": dates.monotonic,
            "max_gap_days": dates.max_gap_days,
            "calendar_gap_status": UNKNOWN,
            "columns": sorted(columns),
            "unit_nav_column": unit_lane.column,
            "unit_nav_status": unit_lane.status,
            "unit_nav_observations": unit_lane.observations,
            "unit_nav_lane": unit_lane.lane,
            "unit_nav_research_basis": unit_lane.basis,
            "acc_nav_column": acc_lane.column,
            "acc_nav_status": acc_lane.status,
            "acc_nav_observations": acc_lane.observations,
            "acc_nav_lane": acc_lane.lane,
            "acc_nav_research_basis": acc_lane.basis,
            "adjusted_nav_column": adjusted_lane.column,
            "adjusted_nav_status": adjusted_lane.status,
            "adjusted_nav_observations": adjusted_lane.observations,
            "adjusted_nav_lane": adjusted_lane.lane,
            "adjusted_nav_semantics_proven": adjusted_proven,
            "adjusted_nav_research_basis": adjusted_lane.basis,
            "research_input_lane": config.research_input_lane,
            "interface_observation_status": aggregate_interface_status,
            "interface_observed_research_only": bool(
                any(bool(audit.get("valid")) for audit in interface_audits.values())
            ),
            "interface_observation_count": int(
                selected_interface.get("observed_row_count") or 0
            ),
            "interface_unique_date_count": int(
                selected_interface.get("unique_date_count") or 0
            ),
            "interface_date_start": selected_interface.get("date_start"),
            "interface_date_end": selected_interface.get("date_end"),
            "interface_response_sha256": list(
                selected_interface.get("response_sha256") or []
            ),
            "interface_provenance": list(
                selected_interface.get("observations") or []
            ),
            "selected_basis": selected.basis if selected else UNKNOWN,
            "selected_nav_column": selected.column if selected else UNKNOWN,
            "selected_observations": selected_observation_count,
            "basis_status": "PASS"
            if selected
            and selected.lane == "PASS"
            and (
                config.research_input_lane != "interface_observed_research_only"
                or bool(selected_interface.get("valid"))
            )
            else "BLOCKED",
            "csv_sha256": csv_hash,
            "sha256": csv_hash,
            "sidecar_sha256": sidecar_hash,
            "declared_csv_sha256": declared_hash,
            "hash_status": hash_status,
            "hash_verified": hash_verified,
            "source_id": source_values["source_id"],
            "source_family": source_values["source_family"],
            "source_version": source_values["source_version"],
            "source_metadata_status": source_status,
            "source_metadata_known_count": source_known_count,
            **source_values,
            "local_data_quality": local_quality,
            "block_reasons": sorted(set(blocks)),
            "warning_reasons": sorted(set(warnings)),
            "source_credibility_status": SOURCE_CREDIBILITY_UNVERIFIED,
            "research_only": True,
            "backtest_credibility": BACKTEST_CREDIBILITY_BLOCKED,
            "gate_unlock": False,
            "production_allowed": False,
            "include_code": code in config.include_codes,
            "audit_queue_status": "NOT_SELECTED",
            "audit_queue_rank": "",
        }
    )
    return row


def _discover(nav_dir: Path) -> tuple[dict[str, Path], dict[str, list[Path]]]:
    csv_paths = {
        _normalize_code(path.stem): path
        for path in sorted(nav_dir.glob("*.csv"), key=lambda item: item.name)
        if path.is_file()
    } if nav_dir.exists() else {}
    sidecars, _ = _sidecar_map(nav_dir) if nav_dir.exists() else ({}, [])
    return csv_paths, sidecars


def _rank_key(row: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        0 if row.get("local_data_quality") == "PASS" else 1,
        0 if row.get("hash_status") == "VERIFIED" else 1,
        -int(row.get("source_metadata_known_count") or 0),
        0 if row.get("unit_nav_lane") == "PASS" else 1,
        0 if float(row.get("coverage_years") or 0) >= 3 else 1,
        int(row.get("max_gap_days") or 0),
        -float(row.get("coverage_years") or 0),
        str(row.get("code") or ""),
    )


def _cohort_flag(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "y"}


def _cohort_sha256(value: object) -> bool:
    text = str(value or "").strip().lower()
    return len(text) == 64 and all(character in "0123456789abcdef" for character in text)


def _cohort_number(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _cohort_row_reasons(
    row: Mapping[str, Any],
    config: ResearchCohortConfig,
) -> list[str]:
    reasons: list[str] = []

    if row.get("selected_basis") != config.return_basis:
        reasons.append("RETURN_BASIS_NOT_UNIT_NAV_UNADJUSTED_RESEARCH_ONLY")
    if row.get("unit_nav_column") != "unit_nav":
        reasons.append("UNIT_NAV_COLUMN_NOT_EXPLICIT")
    if row.get("selected_nav_column") not in {None, "", "unit_nav"}:
        reasons.append("SELECTED_NAV_COLUMN_NOT_UNIT_NAV")
    if row.get("research_input_lane") not in {None, "", "strict_research"}:
        reasons.append("RESEARCH_INPUT_LANE_NOT_STRICT")
    if row.get("unit_nav_lane") != "PASS":
        reasons.append("UNIT_NAV_LANE_NOT_PASS")
    if row.get("unit_nav_status") not in {None, "", "AVAILABLE", "PASS"}:
        reasons.append("NAV_VALUES_NOT_FINITE_POSITIVE")
    if row.get("csv_parse_status") not in {None, "", "PASS"}:
        reasons.append("CSV_PARSE_NOT_PASS")

    columns = {str(value).strip() for value in (row.get("columns") or [])}
    acc_column = _text(row.get("acc_nav_column"))
    adjusted_column = _text(row.get("adjusted_nav_column"))
    if "acc_nav" in columns or acc_column not in {"", UNKNOWN}:
        reasons.append("MIXED_ACC_NAV_BASIS")
    if "adjusted_nav" in columns or adjusted_column not in {"", UNKNOWN}:
        reasons.append("MIXED_ADJUSTED_NAV_BASIS")
    if _cohort_flag(row.get("has_acc_nav")):
        reasons.append("MIXED_ACC_NAV_BASIS")
    if _cohort_flag(row.get("has_adjusted_nav")):
        reasons.append("MIXED_ADJUSTED_NAV_BASIS")
    if "nav" in columns and "unit_nav" not in columns:
        reasons.append("UNIT_NAV_COLUMN_NOT_EXPLICIT")

    for field, reason in (
        ("csv_exists", "CSV_MISSING"),
        ("sidecar_exists", "SIDECAR_MISSING"),
        ("sidecar_valid", "SIDECAR_INVALID"),
        ("date_valid", "DATE_INVALID_OR_MISSING"),
        ("date_unique", "DATE_DUPLICATE"),
        ("date_monotonic", "DATE_NOT_STRICTLY_INCREASING"),
    ):
        if field not in row or not _cohort_flag(row[field]):
            reasons.append(reason)

    if row.get("hash_status") != "VERIFIED" or not _cohort_flag(row.get("hash_verified")):
        reasons.append("CSV_SHA256_NOT_VERIFIED")
    if not _cohort_sha256(row.get("csv_sha256")):
        reasons.append("CSV_SHA256_MISSING_OR_INVALID")
    if not _cohort_sha256(row.get("sidecar_sha256")):
        reasons.append("SIDECAR_SHA256_MISSING_OR_INVALID")

    observations = _cohort_number(row.get("unit_nav_observations"))
    if observations is None or observations != int(observations):
        reasons.append("NAV_OBSERVATIONS_NOT_INTEGER")
    elif int(observations) < config.min_observations:
        reasons.append("NAV_OBSERVATIONS_BELOW_MINIMUM")
    selected_observations = row.get("selected_observations")
    if selected_observations in {None, ""}:
        reasons.append("SELECTED_OBSERVATIONS_MISSING")
    else:
        selected_count = _cohort_number(selected_observations)
        if selected_count is None or int(selected_count) != selected_count:
            reasons.append("SELECTED_OBSERVATIONS_NOT_INTEGER")
        elif int(selected_count) < config.min_observations:
            reasons.append("NAV_OBSERVATIONS_BELOW_MINIMUM")
    csv_rows = row.get("csv_rows")
    if csv_rows in {None, ""}:
        reasons.append("CSV_ROW_COUNT_MISSING")
    elif observations is not None:
        csv_count = _cohort_number(csv_rows)
        if csv_count is None or int(csv_count) != csv_count or int(csv_count) != int(observations):
            reasons.append("NAV_OBSERVATION_COUNT_MISMATCH")

    history_years = _cohort_number(row.get("coverage_years"))
    if history_years is None or history_years < config.min_history_years:
        reasons.append("HISTORY_BELOW_MINIMUM")
    max_gap_days = _cohort_number(row.get("max_gap_days"))
    if max_gap_days is None or max_gap_days > config.max_gap_days:
        reasons.append("MAX_DATE_GAP_EXCEEDS_THRESHOLD")

    # Preserve stable reason order even when a row contains duplicate indicators.
    return list(dict.fromkeys(reasons))


def select_research_only_cohort(
    catalog: Iterable[Mapping[str, Any]],
    *,
    config: ResearchCohortConfig | None = None,
    input_files: Iterable[Mapping[str, Any]] = (),
    input_hash: str = "",
) -> ResearchCohortResult:
    """Select a frozen unit-NAV-only cohort without reading or mutating files.

    The input is the catalog produced by :func:`screen_nav_directory`.  A row
    is admitted only when its catalog evidence proves explicit unit NAV,
    complete positive values, strict dates, the frozen coverage thresholds,
    and a verified CSV/sidecar hash.  Accumulated or adjusted NAV columns are
    never admitted to this cohort.
    """

    config = config or ResearchCohortConfig()
    rows = list(catalog)
    rejected: dict[str, list[str]] = {}
    accepted: list[tuple[str, Mapping[str, Any]]] = []
    seen_codes: set[str] = set()
    for row in rows:
        code = _normalize_code(row.get("code") or row.get("fund_code"))
        if not code:
            continue
        if code in seen_codes:
            rejected.setdefault(code, []).append("DUPLICATE_CODE")
            continue
        seen_codes.add(code)
        reasons = _cohort_row_reasons(row, config)
        if reasons:
            rejected[code] = reasons
        else:
            accepted.append((code, row))

    ordered = sorted(accepted, key=lambda item: _rank_key(item[1]))
    selected = ordered[: config.required_cohort_size]
    selected_codes = tuple(code for code, _ in selected)
    eligible_codes = tuple(code for code, _ in ordered)
    for code, _ in ordered[config.required_cohort_size :]:
        rejected[code] = ["COHORT_RANKED_OUT"]

    normalized_input_files = tuple(
        dict(record)
        for record in sorted(
            (dict(record) for record in input_files),
            key=lambda record: str(record.get("path") or ""),
        )
    )
    aggregate_input_hash = str(input_hash or "").strip()
    if not aggregate_input_hash and normalized_input_files:
        aggregate_input_hash = canonical_json_sha256(list(normalized_input_files))
    cohort_count = len(selected_codes)
    cohort_status = (
        "READY_FOR_RESEARCH"
        if cohort_count >= config.required_cohort_size
        else "BLOCKED_INSUFFICIENT_ACCEPTED_COHORT"
    )
    selected_records = tuple(
        {
            "code": code,
            "csv_path": str(row.get("csv_path") or ""),
            "sidecar_path": str(row.get("sidecar_path") or ""),
            "csv_sha256": str(row.get("csv_sha256") or ""),
            "sidecar_sha256": str(row.get("sidecar_sha256") or ""),
            "coverage_start": str(row.get("coverage_start") or ""),
            "coverage_end": str(row.get("coverage_end") or ""),
            "coverage_years": row.get("coverage_years"),
            "observations": row.get("unit_nav_observations"),
            "quality_rank": rank,
            "return_basis": config.return_basis,
            "research_only": True,
        }
        for rank, (code, row) in enumerate(selected, start=1)
    )
    provisional = ResearchCohortResult(
        selected_codes=selected_codes,
        eligible_codes=eligible_codes,
        rejected_codes={code: tuple(reasons) for code, reasons in sorted(rejected.items())},
        selected_records=selected_records,
        input_files=normalized_input_files,
        input_hash=aggregate_input_hash,
        cohort_count=cohort_count,
        eligible_count=len(eligible_codes),
        required_cohort_size=config.required_cohort_size,
        min_history_years=config.min_history_years,
        min_observations=config.min_observations,
        max_gap_days=config.max_gap_days,
        cohort_status=cohort_status,
        result_hash="",
    )
    result_hash = canonical_json_sha256(provisional._payload())
    return ResearchCohortResult(
        selected_codes=provisional.selected_codes,
        eligible_codes=provisional.eligible_codes,
        rejected_codes=provisional.rejected_codes,
        selected_records=provisional.selected_records,
        input_files=provisional.input_files,
        input_hash=provisional.input_hash,
        cohort_count=provisional.cohort_count,
        eligible_count=provisional.eligible_count,
        required_cohort_size=provisional.required_cohort_size,
        min_history_years=provisional.min_history_years,
        min_observations=provisional.min_observations,
        max_gap_days=provisional.max_gap_days,
        cohort_status=provisional.cohort_status,
        result_hash=result_hash,
    )


def select_audit_queue(
    catalog: Iterable[dict[str, Any]],
    *,
    audit_limit: int = 10,
    include_codes: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Select a deterministic, capped queue from research candidates."""
    if audit_limit < 0:
        raise ValueError("audit_limit must be non-negative")
    rows = list(catalog)
    include = {_normalize_code(code) for code in include_codes if str(code).strip()}
    candidates = [row for row in rows if row.get("status") == "RESEARCH_CANDIDATE"]
    ordered = sorted(candidates, key=_rank_key)
    included = [row for row in ordered if _normalize_code(row.get("code")) in include]
    included_ids = {id(row) for row in included}
    remaining = [row for row in ordered if id(row) not in included_ids]
    selected = (included + remaining)[:audit_limit]
    queue: list[dict[str, Any]] = []
    selected_ids = {id(row) for row in selected}
    for rank, row in enumerate(selected, start=1):
        row["status"] = "ADVANCED_AUDIT_QUEUE"
        row["audit_queue_status"] = "ADVANCED_AUDIT_QUEUE"
        row["audit_queue_rank"] = rank
        queue_row = dict(row)
        queue_row["status"] = "ADVANCED_AUDIT_QUEUE"
        queue_row["audit_queue_status"] = "ADVANCED_AUDIT_QUEUE"
        queue_row["audit_queue_rank"] = rank
        queue.append(queue_row)
    for row in rows:
        if id(row) not in selected_ids and row.get("audit_queue_status") == "NOT_SELECTED":
            if row.get("status") == "BLOCKED" and _normalize_code(row.get("code")) in include:
                row["audit_queue_status"] = "INCLUDED_BUT_BLOCKED"
            elif row.get("status") == "RESEARCH_CANDIDATE":
                row["audit_queue_status"] = "NOT_SELECTED_CAP_OR_RANK"
    return queue


def _summary(catalog: list[dict[str, Any]], queue: list[dict[str, Any]], config: ScreeningConfig) -> dict[str, Any]:
    status_counts: dict[str, int] = {}
    quality_counts: dict[str, int] = {}
    for row in catalog:
        status = str(row["status"])
        quality = str(row["local_data_quality"])
        status_counts[status] = status_counts.get(status, 0) + 1
        quality_counts[quality] = quality_counts.get(quality, 0) + 1
    included_blocked = [
        row["code"]
        for row in catalog
        if row.get("audit_queue_status") == "INCLUDED_BUT_BLOCKED"
    ]
    return {
        "schema_version": 1,
        "parameters": {
            "basis": config.basis,
            "min_observations": config.min_observations,
            "min_history_years": config.min_history_years,
                "max_gap_days": config.max_gap_days,
                "audit_limit": config.audit_limit,
                "include_codes": list(config.include_codes),
                "research_input_lane": config.research_input_lane,
            },
        "catalog_row_count": len(catalog),
        "research_candidate_count": (
            status_counts.get("RESEARCH_CANDIDATE", 0)
            + status_counts.get("ADVANCED_AUDIT_QUEUE", 0)
        ),
        "blocked_count": status_counts.get("BLOCKED", 0),
        "advanced_audit_queue_count": len(queue),
        "status_counts": {key: status_counts[key] for key in sorted(status_counts)},
        "local_data_quality_counts": {key: quality_counts[key] for key in sorted(quality_counts)},
        "included_codes_in_queue": [row["code"] for row in queue if row.get("include_code")],
        "included_codes_blocked": sorted(included_blocked),
        "source_credibility_status": SOURCE_CREDIBILITY_UNVERIFIED,
        "interface_observed_research_only": bool(
            any(row.get("interface_observed_research_only") is True for row in catalog)
        ),
        "interface_observation_status_counts": {
            key: sum(
                str(row.get("interface_observation_status") or INTERFACE_UNKNOWN) == key
                for row in catalog
            )
            for key in (INTERFACE_EXPLICIT_OBSERVED, INTERFACE_NOT_OBSERVED, INTERFACE_UNKNOWN)
        },
        "full_fund_research_quality_standard": FULL_FUND_RESEARCH_STANDARD.as_dict(),
        "research_only": True,
        "backtest_credibility": BACKTEST_CREDIBILITY_BLOCKED,
        "gate_unlock": False,
        "production_allowed": False,
    }


def screen_nav_directory(
    nav_dir: Path = DEFAULT_NAV_DIR,
    *,
    config: ScreeningConfig | None = None,
    manifest_path: Path | None = None,
    funds_universe_path: Path | None = None,
    fund_names_path: Path | None = None,
) -> ScreeningResult:
    """Scan local NAV files and return catalog and queue without writing input."""
    config = config or ScreeningConfig()
    nav_dir = Path(nav_dir)
    manifest_records, manifest_error = _manifest_records(manifest_path)
    universe_records, universe_error = _read_csv_records(funds_universe_path)
    name_records, names_error = _read_json_records(fund_names_path)
    input_errors = tuple(error for error in (manifest_error, universe_error, names_error) if error)
    csv_by_code, sidecar_candidates = _discover(nav_dir)

    codes = (
        set(csv_by_code)
        | set(sidecar_candidates)
        | set(universe_records)
        | set(manifest_records)
        | set(config.include_codes)
    )
    catalog: list[dict[str, Any]] = []
    for code in sorted(codes):
        csv_path = csv_by_code.get(code)
        sidecar_path = _choose_sidecar(csv_path, sidecar_candidates.get(code, []))
        if sidecar_path is None:
            sidecar_path = (
                csv_path.with_suffix(".metadata.json")
                if csv_path is not None
                else nav_dir / f"{code}.metadata.json"
            )
        sidecar = _read_sidecar(sidecar_path)
        manifest_record = manifest_records.get(code, {})
        universe_record = universe_records.get(code, {})
        name_record = name_records.get(code, {})
        row = _build_row(
            code,
            csv_path=csv_path,
            manifest_path=manifest_path if manifest_record else None,
            sidecar=sidecar,
            local_records=(universe_record, manifest_record),
            name_record=name_record,
            config=config,
            input_errors=input_errors,
        )
        catalog.append(row)

    input_files = _input_files(nav_dir, (manifest_path, funds_universe_path, fund_names_path))
    input_hash = hashlib.sha256(
        "\n".join(f"{item['path']}\t{item['sha256']}" for item in input_files).encode("utf-8")
    ).hexdigest()
    queue = select_audit_queue(catalog, audit_limit=config.audit_limit, include_codes=config.include_codes)
    summary = _summary(catalog, queue, config)
    summary["input_file_count"] = len(input_files)
    summary["input_hash"] = input_hash
    return ScreeningResult(catalog, queue, summary, input_files)


def build_catalog(
    nav_dir: Path = DEFAULT_NAV_DIR,
    *,
    basis: str = "both",
    min_observations: int = 252,
    min_history_years: float = 3,
    max_gap_days: int = 45,
    manifest_path: Path | None = None,
    funds_universe_path: Path | None = None,
    fund_names_path: Path | None = None,
    include_codes: Iterable[str] = (),
    research_input_lane: str = "strict_research",
) -> list[dict[str, Any]]:
    """Convenience API returning only the catalog rows."""
    result = screen_nav_directory(
        nav_dir,
        config=ScreeningConfig(
            basis=basis,
            min_observations=min_observations,
            min_history_years=min_history_years,
            max_gap_days=max_gap_days,
            include_codes=tuple(include_codes),
            research_input_lane=research_input_lane,
        ),
        manifest_path=manifest_path,
        funds_universe_path=funds_universe_path,
        fund_names_path=fund_names_path,
    )
    return result.catalog


def write_catalog_csv(rows: Iterable[Mapping[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CATALOG_FIELDS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: _row_csv_value(row.get(field, "")) for field in CATALOG_FIELDS})


def write_catalog_json(rows: Iterable[Mapping[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = [{field: row.get(field, "") for field in CATALOG_FIELDS} for row in rows]
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_summary(summary: Mapping[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dict(summary), ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def build_run_manifest(
    result: ScreeningResult,
    *,
    run_id: str,
    output_dir: Path,
    nav_dir: Path,
    manifest_path: Path | None,
    funds_universe_path: Path | None,
    fund_names_path: Path | None,
    config: ScreeningConfig,
    cohort: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    input_hash = str(result.summary.get("input_hash") or "")
    return {
        "schema_version": 1,
        "run_id": run_id,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "output_directory": output_dir.as_posix(),
        "scan_directories": {"nav_dir": _relative_path(nav_dir)},
        "optional_inputs": {
            "manifest": _relative_path(manifest_path),
            "funds_universe": _relative_path(funds_universe_path),
            "fund_names": _relative_path(fund_names_path),
        },
        "current_git_head": _git_head(),
        "parameters": {
            "basis": config.basis,
            "min_observations": config.min_observations,
            "min_history_years": config.min_history_years,
            "max_gap_days": config.max_gap_days,
            "audit_limit": config.audit_limit,
            "include_codes": list(config.include_codes),
            "research_input_lane": config.research_input_lane,
        },
        "full_fund_research_quality_standard": FULL_FUND_RESEARCH_STANDARD.as_dict(),
        "input_file_count": len(result.input_files),
        "input_hash": input_hash,
        "input_files": result.input_files,
        "artifact_type": "NAV_RESEARCH_SCREENING_CATALOG",
        "adjusted_nav_evidence_packet": False,
        "interface_observed_research_only": config.research_input_lane
        == "interface_observed_research_only",
        "source_credibility_status": SOURCE_CREDIBILITY_UNVERIFIED,
        "source_approval_status": "not_approved",
        "research_only_cohort": dict(cohort) if cohort is not None else None,
        "gate_unlock": False,
        "production_allowed": False,
        "research_only": True,
    }


def create_run_directory(output_root: Path) -> tuple[str, Path]:
    """Create a fresh UTC run directory without overwriting an older run."""
    output_root = Path(output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    base = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for suffix in range(1000):
        run_id = base if suffix == 0 else f"{base}_{suffix:02d}"
        path = output_root / run_id
        try:
            path.mkdir()
        except FileExistsError:
            continue
        return run_id, path
    raise RuntimeError(f"could not create a fresh run directory under {output_root}")


__all__ = [
    "BACKTEST_CREDIBILITY_BLOCKED",
    "CATALOG_FIELDS",
    "DEFAULT_FUND_NAMES_PATH",
    "DEFAULT_FUNDS_UNIVERSE_PATH",
    "DEFAULT_MANIFEST_PATH",
    "DEFAULT_NAV_DIR",
    "ScreeningConfig",
    "ScreeningResult",
    "ResearchCohortConfig",
    "ResearchCohortResult",
    "build_catalog",
    "build_run_manifest",
    "create_run_directory",
    "screen_nav_directory",
    "select_audit_queue",
    "select_research_only_cohort",
    "write_catalog_csv",
    "write_catalog_json",
    "write_summary",
]
