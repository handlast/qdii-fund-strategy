"""Fail-closed, offline NAV truth audit for research inputs.

The auditor deliberately separates transport, source identity, field meaning,
as-of timing, local coverage, hashes, and licensing.  A successful AKShare
request is therefore reported only under ``transport``; it cannot promote a
field to ``adjusted_nav`` or prove an official source.

This module never edits NAV files or sidecars and never performs network I/O.
Its report writer is intended for a temporary directory (normally
``D:\\tmp``), not ``data/**`` or ``results/**``.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import platform
import subprocess
import sys
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import urlparse

import pandas as pd

from core.backtest.canonical import canonical_json_sha256
from core.data_fetcher import load_nav_csv_with_metadata
from core.metrics import validate_nav_dataframe


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_NAV_DIR = ROOT / "data" / "historical" / "nav"
DEFAULT_OUTPUT_DIR = Path(r"D:\tmp\nav_truth_audit")

UNKNOWN = "UNKNOWN"
PASS = "PASS"
FAIL = "FAIL"

SOURCE_FIELDS: tuple[str, ...] = (
    "source_id",
    "source_family",
    "source_version",
    "currency",
    "timezone",
    "date_semantics",
)

DATE_ALIASES: tuple[str, ...] = (
    "date",
    "fsrq",
    "valuation_date",
    "nav_date",
    "估值日",
    "净值日期",
)

UNIT_ALIASES: tuple[str, ...] = (
    "unit_nav",
    "nav",
    "dwjz",
    "netvalue",
    "单位净值",
    "基金净值",
)

ACC_ALIASES: tuple[str, ...] = (
    "acc_nav",
    "ljjz",
    "totalnetvalue",
    "累计净值",
)

ADJUSTED_ALIASES: tuple[str, ...] = (
    "adjusted_nav",
    "复权净值",
    "复权单位净值",
    "总回报净值",
    "totalreturnnav",
    "totalreturn_net_value",
)

SEMANTIC_ALIASES: dict[str, tuple[str, ...]] = {
    "unit_nav": UNIT_ALIASES,
    "acc_nav": ACC_ALIASES,
    "adjusted_nav": ADJUSTED_ALIASES,
}

AUDIT_STATUSES: tuple[str, ...] = (PASS, FAIL, UNKNOWN)


@dataclass(frozen=True)
class AuditConfig:
    """Strict defaults for the unit-NAV pilot and later cohort admission."""

    basis: str = "unit_nav"
    min_history_years: float = 5.0
    max_gap_days: int = 45
    max_reported_intervals: int = 20
    required_cohort_size: int = 50

    def __post_init__(self) -> None:
        if self.basis != "unit_nav":
            raise ValueError("the NAV truth pilot is frozen to unit_nav")
        if self.min_history_years < 0:
            raise ValueError("min_history_years must be non-negative")
        if self.max_gap_days < 1:
            raise ValueError("max_gap_days must be positive")
        if self.max_reported_intervals < 1:
            raise ValueError("max_reported_intervals must be positive")
        if self.required_cohort_size < 1:
            raise ValueError("required_cohort_size must be positive")


@dataclass(frozen=True)
class AuditReport:
    """Serializable result of one deterministic audit run."""

    rows: list[dict[str, Any]]
    summary: dict[str, Any]
    baseline: dict[str, Any]
    input_files: list[dict[str, str]]
    config: dict[str, Any]
    result_hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "artifact_type": "NAV_TRUTH_AUDIT",
            "rows": self.rows,
            "summary": self.summary,
            "baseline": self.baseline,
            "input_files": self.input_files,
            "config": self.config,
            "result_hash": self.result_hash,
        }


def _text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    text = str(value).strip()
    if text.lower() in {"", "na", "n/a", "none", "null", "unknown"}:
        return ""
    return text


def _normalize_code(value: object) -> str:
    text = _text(value)
    if text.isdigit() and len(text) < 6:
        return text.zfill(6)
    return text


def _normalize_label(value: object) -> str:
    return "".join(
        ch for ch in _text(value).lower().replace("-", "_").replace(" ", "")
        if ch not in {"/", "\\", ":"}
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_value(value: object) -> object:
    if isinstance(value, Mapping):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, (pd.Timestamp,)):
        return value.isoformat()
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return value


def _relative_path(path: Path | None, root: Path = ROOT) -> str:
    if path is None:
        return ""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except (OSError, ValueError):
        return path.resolve().as_posix()


def _read_records(path: Path | None, label: str) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Read a small JSON/CSV evidence index without guessing missing fields."""

    if path is None:
        return {}, []
    if not path.is_file():
        return {}, [f"{label}:MISSING:{path}"]
    try:
        if path.suffix.lower() == ".csv":
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                payload: object = list(csv.DictReader(handle))
        else:
            payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        return {}, [f"{label}:INVALID:{type(exc).__name__}"]

    if isinstance(payload, Mapping):
        for key in ("records", "items", "funds", "targets", "checks", "coverage_records"):
            if key in payload:
                payload = payload[key]
                break
        else:
            selected_codes = payload.get("selected_codes")
            if isinstance(selected_codes, list):
                payload = [{"fund_code": code} for code in selected_codes]
            elif all(isinstance(value, Mapping) for value in payload.values()):
                # A mapping keyed by fund code is a useful offline shorthand.
                payload = [dict(value, fund_code=key) for key, value in payload.items()]
            else:
                payload = [payload]
    if not isinstance(payload, list):
        return {}, [f"{label}:TOP_LEVEL_NOT_LIST"]

    result: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    for index, item in enumerate(payload):
        if not isinstance(item, Mapping):
            errors.append(f"{label}:ROW_NOT_OBJECT:{index}")
            continue
        row = dict(item)
        code = _normalize_code(
            row.get("fund_code")
            or row.get("code")
            or row.get("share_class_code")
        )
        if not code:
            errors.append(f"{label}:CODE_MISSING:{index}")
            continue
        if code in result:
            errors.append(f"{label}:DUPLICATE_CODE:{code}")
            continue
        result[code] = row
    return result, errors


def _sidecar_path(csv_path: Path) -> Path:
    preferred = csv_path.with_suffix(".metadata.json")
    if preferred.exists():
        return preferred
    return Path(f"{csv_path}.metadata.json")


def _read_sidecar(path: Path) -> tuple[bool, bool, dict[str, Any], str]:
    if not path.is_file():
        return False, False, {}, "SIDECAR_MISSING"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        return True, False, {}, f"SIDECAR_INVALID:{type(exc).__name__}"
    if not isinstance(payload, Mapping):
        return True, False, {}, "SIDECAR_TOP_LEVEL_NOT_OBJECT"
    return True, True, dict(payload), ""


def _read_nav_csv(path: Path) -> tuple[list[str], list[dict[str, str]], list[str]]:
    if not path.is_file():
        return [], [], ["CSV_MISSING"]
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            raw_rows = list(csv.reader(handle))
    except (OSError, UnicodeError, csv.Error) as exc:
        return [], [], [f"CSV_READ_ERROR:{type(exc).__name__}"]
    if not raw_rows:
        return [], [], ["CSV_EMPTY"]
    columns = raw_rows[0]
    errors: list[str] = []
    if len(columns) != len(set(columns)):
        errors.append("CSV_DUPLICATE_HEADER")
    rows: list[dict[str, str]] = []
    for row_number, raw in enumerate(raw_rows[1:], start=2):
        if len(raw) != len(columns):
            errors.append(f"CSV_ROW_WIDTH:{row_number}")
        values = raw[: len(columns)] + [""] * max(0, len(columns) - len(raw))
        rows.append(dict(zip(columns, values)))
    return columns, rows, errors


def _date_column(columns: Sequence[str]) -> str:
    by_normalized = {_normalize_label(column): column for column in columns}
    for alias in DATE_ALIASES:
        selected = by_normalized.get(_normalize_label(alias))
        if selected:
            return selected
    return ""


def _parse_date(value: object) -> pd.Timestamp | None:
    text = _text(value)
    if not text:
        return None
    parsed = pd.to_datetime(text, errors="coerce")
    if pd.isna(parsed):
        return None
    try:
        return pd.Timestamp(parsed).normalize()
    except (TypeError, ValueError):
        return None


def _decimal(value: object) -> Decimal | None:
    text = _text(value)
    if not text:
        return None
    try:
        result = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    if not result.is_finite() or result <= 0:
        return None
    return result


def _aliases_in(columns: Sequence[str], aliases: Sequence[str]) -> list[str]:
    normalized = {_normalize_label(alias) for alias in aliases}
    return [column for column in columns if _normalize_label(column) in normalized]


def _family_audit(
    columns: Sequence[str],
    rows: Sequence[Mapping[str, str]],
    aliases: Sequence[str],
    *,
    family: str,
    max_reported: int,
) -> dict[str, Any]:
    present = _aliases_in(columns, aliases)
    if not present:
        return {
            "status": UNKNOWN,
            "columns": [],
            "selected_column": "",
            "observations": 0,
            "invalid_rows": [],
            "missing_rows": len(rows),
            "conflicts": [],
            "reason": f"{family.upper()}_FIELD_NOT_FOUND",
        }

    priority = {_normalize_label(alias): index for index, alias in enumerate(aliases)}
    present.sort(key=lambda column: priority.get(_normalize_label(column), len(priority)))
    invalid_rows: list[int] = []
    missing_rows: list[int] = []
    conflicts: list[dict[str, Any]] = []
    observations = 0
    for index, row in enumerate(rows, start=2):
        values: dict[str, Decimal | None] = {column: _decimal(row.get(column, "")) for column in present}
        non_empty = [column for column in present if _text(row.get(column, ""))]
        valid = [value for value in values.values() if value is not None]
        if not non_empty:
            missing_rows.append(index)
            continue
        if len(valid) != len(non_empty):
            invalid_rows.append(index)
            continue
        observations += 1
        if len({value for value in valid}) > 1:
            conflicts.append(
                {
                    "row": index,
                    "columns": {column: str(values[column]) for column in present if values[column] is not None},
                }
            )

    incomplete = [
        index
        for index, row in enumerate(rows, start=2)
        if any(_text(row.get(column, "")) == "" for column in present)
    ]
    if conflicts:
        status = FAIL
        reason = f"{family.upper()}_FIELD_VALUE_CONFLICT"
    elif invalid_rows:
        status = FAIL
        reason = f"{family.upper()}_NAV_NOT_FINITE_POSITIVE"
    elif missing_rows:
        status = FAIL
        reason = f"{family.upper()}_NAV_MISSING"
    elif incomplete:
        # Do not fill one alias from another; the disagreement is unresolved.
        status = UNKNOWN
        reason = f"{family.upper()}_FIELD_INCOMPLETE"
    else:
        status = PASS
        reason = ""
    return {
        "status": status,
        "columns": present,
        "selected_column": present[0],
        "observations": observations,
        "invalid_rows": invalid_rows[:max_reported],
        "missing_rows": len(missing_rows),
        "conflicts": conflicts[:max_reported],
        "reason": reason,
    }


def classify_field_semantics(columns: Iterable[str]) -> dict[str, Any]:
    """Map raw labels without changing the input or promoting ``LJJZ``.

    This pure helper is useful for reviewing an endpoint response before any
    CSV is accepted.  ``adjusted_nav`` remains a *candidate* until sidecar or
    official proof is supplied; the label alone does not prove its meaning.
    """

    mapping: dict[str, str] = {}
    for column in columns:
        normalized = _normalize_label(column)
        if normalized in {_normalize_label(item) for item in UNIT_ALIASES}:
            mapping[str(column)] = "unit_nav"
        elif normalized in {_normalize_label(item) for item in ACC_ALIASES}:
            mapping[str(column)] = "acc_nav"
        elif normalized in {_normalize_label(item) for item in ADJUSTED_ALIASES}:
            mapping[str(column)] = "adjusted_nav_candidate"
    return {
        "mapping": mapping,
        "unit_nav_columns": [key for key, value in mapping.items() if value == "unit_nav"],
        "acc_nav_columns": [key for key, value in mapping.items() if value == "acc_nav"],
        "adjusted_nav_candidate_columns": [
            key for key, value in mapping.items() if value == "adjusted_nav_candidate"
        ],
        "adjusted_nav_proven": False,
        "field_discipline": {
            "DWJZ": "unit_nav",
            "LJJZ": "acc_nav",
            "explicit_adjusted_nav_only": True,
        },
    }


def _adjusted_proven(sidecar: Mapping[str, Any]) -> bool:
    if sidecar.get("adjusted_nav_semantics_proven") is True:
        return True
    proof = sidecar.get("adjusted_nav_proof")
    return isinstance(proof, Mapping) and (
        proof.get("explicit") is True
        or _text(proof.get("status")).lower() == "proven"
    )


def _declared_semantics(record: Mapping[str, Any]) -> tuple[dict[str, str], str]:
    raw = (
        record.get("official_nav_fields")
        or record.get("official_field_semantics")
        or record.get("field_semantics")
    )
    if isinstance(raw, Mapping):
        mapping: dict[str, str] = {}
        for key, value in raw.items():
            key_text = str(key)
            value_text = _text(value).lower()
            key_semantic = _normalize_label(key_text)
            if key_semantic in {"unit_nav", "unit"}:
                mapping[value_text] = key_semantic
            elif key_semantic in {"acc_nav", "acc"}:
                mapping[value_text] = key_semantic
            elif key_semantic in {"adjusted_nav", "adjusted", "total_return_nav"}:
                mapping[value_text] = key_semantic
            else:
                mapping[key_text] = value_text
    elif isinstance(raw, list):
        mapping = {}
        for item in raw:
            if isinstance(item, Mapping):
                key = _text(item.get("field") or item.get("name"))
                value = _text(item.get("meaning") or item.get("semantic")).lower()
                if key and value:
                    mapping[key] = value
            elif _text(item):
                key = _text(item)
                normalized_key = _normalize_label(key)
                if normalized_key in {_normalize_label(value) for value in UNIT_ALIASES}:
                    mapping[key] = "unit_nav"
                elif normalized_key in {_normalize_label(value) for value in ACC_ALIASES}:
                    mapping[key] = "acc_nav"
                elif normalized_key in {_normalize_label(value) for value in ADJUSTED_ALIASES}:
                    mapping[key] = "adjusted_nav"
    elif isinstance(raw, str):
        mapping = {}
        for token in raw.replace(";", ",").split(","):
            token = token.strip()
            if not token:
                continue
            if "=" in token:
                key, value = token.split("=", 1)
                mapping[key.strip()] = value.strip().lower()
            else:
                normalized_key = _normalize_label(token)
                if normalized_key in {_normalize_label(value) for value in UNIT_ALIASES}:
                    mapping[token] = "unit_nav"
                elif normalized_key in {_normalize_label(value) for value in ACC_ALIASES}:
                    mapping[token] = "acc_nav"
                elif normalized_key in {_normalize_label(value) for value in ADJUSTED_ALIASES}:
                    mapping[token] = "adjusted_nav"
    else:
        mapping = {}
    if not mapping:
        return {}, UNKNOWN

    normalized: dict[str, str] = {}
    for raw_key, meaning in mapping.items():
        if meaning in {"unit", "unit_nav", "dwjz", "netvalue", "单位净值"}:
            normalized[raw_key] = "unit_nav"
        elif meaning in {"acc", "acc_nav", "ljjz", "totalnetvalue", "累计净值"}:
            normalized[raw_key] = "acc_nav"
        elif meaning in {"adjusted", "adjusted_nav", "复权净值", "total_return_nav", "总回报净值"}:
            normalized[raw_key] = "adjusted_nav"
        else:
            normalized[raw_key] = meaning or UNKNOWN
    return normalized, PASS


def _official_field_audit(
    official: Mapping[str, Any] | None,
    *,
    local: Mapping[str, Any],
    adjusted: Mapping[str, Any],
    sidecar: Mapping[str, Any],
) -> dict[str, Any]:
    if not official:
        return {
            "status": UNKNOWN,
            "source": UNKNOWN,
            "mapping": {},
            "reason": "OFFICIAL_FIELD_RECORD_MISSING",
            "adjusted_nav_status": UNKNOWN,
        }
    mapping, mapping_status = _declared_semantics(official)
    if mapping_status != PASS:
        official_status = UNKNOWN
        reason = "OFFICIAL_FIELD_SEMANTICS_MISSING"
    else:
        wrong_acc = any(value == "adjusted_nav" and _normalize_label(key) in {
            _normalize_label(item) for item in ACC_ALIASES
        } for key, value in mapping.items())
        expected_unit = any(value == "unit_nav" for value in mapping.values())
        expected_acc = any(value == "acc_nav" for value in mapping.values())
        if wrong_acc:
            official_status = FAIL
            reason = "LJJZ_CANNOT_BE_ADJUSTED_NAV"
        elif expected_unit:
            official_status = PASS
            reason = ""
        else:
            official_status = UNKNOWN
            reason = "OFFICIAL_UNIT_NAV_FIELD_NOT_DECLARED"

    adjusted_proven = _adjusted_proven(sidecar) or bool(
        official.get("adjusted_nav_semantics_proven") is True
    )
    if adjusted.get("columns") and adjusted_proven and adjusted.get("status") == PASS:
        adjusted_status = PASS
    elif adjusted.get("columns"):
        adjusted_status = UNKNOWN
    else:
        adjusted_status = UNKNOWN

    local_status = str(local.get("status") or UNKNOWN)
    if local_status == FAIL or official_status == FAIL:
        status = FAIL
    elif local_status == PASS and official_status == PASS:
        status = PASS
    else:
        status = UNKNOWN
    return {
        "status": status,
        "source": "official_manager_or_csrc",
        "mapping": mapping,
        "reason": reason,
        "adjusted_nav_status": adjusted_status,
        "adjusted_nav_proven": adjusted_proven,
    }


def _transport_audit(record: Mapping[str, Any] | None) -> dict[str, Any]:
    required = ("endpoint", "params", "fetched_at", "upstream_host", "response_fields", "http_status")
    if not record:
        return {"status": UNKNOWN, "reason": "TRANSPORT_RECORD_MISSING"}
    missing = [key for key in required if key not in record or record.get(key) in (None, "")]
    try:
        http_status = int(record.get("http_status"))
    except (TypeError, ValueError):
        http_status = None
    if http_status != 200:
        return {
            "status": FAIL,
            "http_status": http_status,
            "missing": missing,
            "reason": "TRANSPORT_HTTP_STATUS_NOT_200",
        }
    if missing:
        return {
            "status": UNKNOWN,
            "http_status": http_status,
            "missing": missing,
            "reason": "TRANSPORT_RECORD_INCOMPLETE",
        }
    return {
        "status": PASS,
        "adapter": _text(record.get("adapter") or record.get("client") or "AKShare"),
        "endpoint": _text(record.get("endpoint")),
        "params": _json_value(record.get("params")),
        "fetched_at": _text(record.get("fetched_at")),
        "upstream_host": _text(record.get("upstream_host")),
        "response_fields": _json_value(record.get("response_fields")),
        "http_status": http_status,
        "reason": "TRANSPORT_ONLY_NOT_SOURCE_PROOF",
    }


def _official_identity_audit(
    code: str,
    official: Mapping[str, Any] | None,
    sidecar: Mapping[str, Any],
) -> dict[str, Any]:
    missing_source = [field for field in SOURCE_FIELDS if not _text(sidecar.get(field))]
    declared_family = _text(sidecar.get("source_family")).lower()
    if declared_family in {
        "akshare",
        "aggregator",
        "eastmoney",
        "tiantian",
        "third_party_aggregator",
    }:
        return {
            "status": FAIL,
            "reason": "AGGREGATOR_CANNOT_PROVE_OFFICIAL_SOURCE",
            "source_family": declared_family,
            "missing_source_fields": missing_source,
        }
    if not official:
        return {
            "status": UNKNOWN,
            "reason": "OFFICIAL_IDENTITY_RECORD_MISSING",
            "missing_source_fields": missing_source,
        }
    source_type = _text(
        official.get("source_type")
        or official.get("official_source_family")
        or official.get("evidence_type")
    ).lower()
    allowed = {
        "official_manager",
        "fund_manager",
        "manager_official",
        "csrc",
        "official_csrc",
        "regulator",
    }
    if source_type not in allowed:
        return {
            "status": FAIL,
            "reason": "OFFICIAL_SOURCE_TYPE_NOT_ALLOWED",
            "source_type": source_type or UNKNOWN,
            "missing_source_fields": missing_source,
        }
    required = {
        "fund_code": code,
        "name": official.get("name") or official.get("official_name") or official.get("fund_name"),
        "share_class": official.get("share_class") or official.get("share_class_name"),
        "manager": official.get("manager") or official.get("management_company"),
        "official_url": official.get("official_url") or official.get("url"),
    }
    missing_identity = [key for key, value in required.items() if not _text(value)]
    url = _text(required["official_url"])
    parsed = urlparse(url) if url else None
    if url and (parsed is None or parsed.scheme not in {"http", "https"} or not parsed.netloc):
        return {
            "status": FAIL,
            "reason": "OFFICIAL_URL_INVALID",
            "missing_identity_fields": missing_identity,
            "missing_source_fields": missing_source,
        }
    if _normalize_code(required["fund_code"]) != code:
        return {
            "status": FAIL,
            "reason": "OFFICIAL_CODE_MISMATCH",
            "missing_identity_fields": missing_identity,
            "missing_source_fields": missing_source,
        }
    if missing_identity or missing_source:
        return {
            "status": UNKNOWN,
            "reason": "IDENTITY_OR_SOURCE_METADATA_INCOMPLETE",
            "missing_identity_fields": missing_identity,
            "missing_source_fields": missing_source,
        }
    return {
        "status": PASS,
        "source_type": source_type,
        "fund_code": code,
        "name": _text(required["name"]),
        "share_class": _text(required["share_class"]),
        "manager": _text(required["manager"]),
        "official_url": url,
        "reason": "",
    }


def _official_check_record(
    code: str,
    official: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Return the required official-check columns, preserving UNKNOWNs."""

    official = official or {}
    return {
        "fund_code": _normalize_code(official.get("fund_code") or code) or UNKNOWN,
        "name": _text(official.get("name") or official.get("official_name") or official.get("fund_name")) or UNKNOWN,
        "share_class": _text(official.get("share_class") or official.get("share_class_name")) or UNKNOWN,
        "manager": _text(official.get("manager") or official.get("management_company")) or UNKNOWN,
        "official_url": _text(official.get("official_url") or official.get("url")) or UNKNOWN,
        "official_nav_fields": _json_value(
            official.get("official_nav_fields")
            or official.get("official_field_semantics")
            or official.get("field_semantics")
            or UNKNOWN
        ),
        "adjusted_nav_terms": _text(
            official.get("adjusted_nav_terms")
            or official.get("adjusted_terms")
            or official.get("total_return_terms")
        ) or UNKNOWN,
        "publication_date": _text(official.get("publication_date") or official.get("published_at")) or UNKNOWN,
        "first_visible_datetime": _text(
            official.get("first_visible_datetime") or official.get("first_visible_time")
        ) or UNKNOWN,
        "revision_policy": _text(official.get("revision_policy") or official.get("revision_rule")) or UNKNOWN,
        "inception_date": _text(
            official.get("inception_date")
            or official.get("share_class_inception_date")
            or official.get("fund_inception_date")
        ) or UNKNOWN,
        "inception_evidence_locator": _text(
            official.get("inception_evidence_locator")
            or official.get("share_class_inception_evidence_locator")
        ) or UNKNOWN,
        "access_result": _text(
            official.get("access_result")
            or official.get("access_status")
            or official.get("http_status")
        ) or UNKNOWN,
        "evidence_locator": _text(
            official.get("evidence_locator")
            or official.get("page_locator")
            or official.get("locator")
        ) or UNKNOWN,
        "source_type": _text(
            official.get("source_type")
            or official.get("official_source_family")
            or official.get("evidence_type")
        ) or UNKNOWN,
    }


def _license_audit(
    official: Mapping[str, Any] | None,
    sidecar: Mapping[str, Any],
) -> dict[str, Any]:
    value = _text(
        sidecar.get("license_status")
        or (official or {}).get("license_status")
        or (official or {}).get("license")
    ).lower()
    evidence = _text(
        sidecar.get("license_evidence_url")
        or sidecar.get("license_evidence_locator")
        or (official or {}).get("license_evidence_url")
        or (official or {}).get("license_evidence_locator")
    )
    if value in {"denied", "prohibited", "not_permitted", "forbidden"}:
        status = FAIL
        reason = "LICENSE_NOT_PERMITTED"
    elif value in {"verified", "permitted", "allowed", "permission_granted", "documented_permission"} and evidence:
        status = PASS
        reason = ""
    elif value:
        status = UNKNOWN
        reason = "LICENSE_STATUS_NOT_SUFFICIENTLY_PROVEN"
    else:
        status = UNKNOWN
        reason = "LICENSE_STATUS_UNKNOWN"
    return {"status": status, "license_status": value or UNKNOWN, "evidence": evidence, "reason": reason}


def _coverage_evidence_audit(record: Mapping[str, Any] | None) -> dict[str, Any]:
    """Validate explicit official calendar and pagination evidence only."""

    if not record:
        return {
            "status": UNKNOWN,
            "calendar_status": UNKNOWN,
            "pagination_status": UNKNOWN,
            "reason": [
                "OFFICIAL_COVERAGE_RECORD_MISSING",
                "OFFICIAL_CALENDAR_NOT_PROVEN",
                "PAGINATION_TERMINATION_NOT_PROVEN",
                "OFFICIAL_COVERAGE_INTERVAL_NOT_PROVEN",
            ],
        }

    def section(*keys: str) -> Mapping[str, Any]:
        for key in keys:
            value = record.get(key)
            if isinstance(value, Mapping):
                return value
        return {}

    def text(*values: object) -> str:
        for value in values:
            parsed = _text(value)
            if parsed:
                return parsed
        return ""

    calendar = section("official_calendar", "calendar", "calendar_evidence")
    pagination = section("pagination", "official_pagination", "pagination_evidence")
    calendar_status = text(
        calendar.get("status"),
        calendar.get("verification_status"),
        record.get("calendar_status"),
        record.get("official_calendar_status"),
    ).upper()
    calendar_locator = text(
        calendar.get("evidence_locator"),
        calendar.get("locator"),
        record.get("calendar_evidence_locator"),
        record.get("calendar_locator"),
    )
    pagination_status = text(
        pagination.get("termination_status"),
        pagination.get("status"),
        pagination.get("verification_status"),
        record.get("pagination_termination_status"),
        record.get("pagination_status"),
    ).upper()
    pagination_locator = text(
        pagination.get("termination_evidence_locator"),
        pagination.get("evidence_locator"),
        pagination.get("locator"),
        record.get("pagination_evidence_locator"),
        record.get("pagination_locator"),
    )
    raw_total = (
        pagination.get("total_pages")
        or record.get("total_pages")
        or record.get("page_count")
    )
    total_pages: int | None
    try:
        total_pages = int(raw_total)
    except (TypeError, ValueError):
        total_pages = None
    raw_pages = (
        pagination.get("observed_pages")
        or pagination.get("pages_observed")
        or record.get("observed_pages")
        or record.get("pages_observed")
    )
    observed_pages: list[int] = []
    if isinstance(raw_pages, (list, tuple)):
        for value in raw_pages:
            try:
                page = int(value)
            except (TypeError, ValueError):
                continue
            if page > 0:
                observed_pages.append(page)
    single_page = bool(
        pagination.get("single_page")
        or record.get("single_page")
    )
    page_complete = (
        total_pages is not None
        and total_pages >= 1
        and (
            sorted(set(observed_pages)) == list(range(1, total_pages + 1))
            or (total_pages == 1 and single_page)
        )
    )
    coverage = section("coverage", "official_coverage")
    coverage_start = text(
        coverage.get("start"),
        coverage.get("coverage_start"),
        record.get("coverage_start"),
        record.get("official_start"),
    )
    coverage_end = text(
        coverage.get("end"),
        coverage.get("coverage_end"),
        record.get("coverage_end"),
        record.get("official_end"),
    )
    coverage_locator = text(
        coverage.get("evidence_locator"),
        coverage.get("locator"),
        record.get("coverage_evidence_locator"),
        record.get("evidence_locator"),
    )
    explicit_calendar = calendar_status in {PASS, "VERIFIED", "EXPLICIT"} and bool(calendar_locator)
    explicit_pagination = (
        pagination_status in {PASS, "VERIFIED", "EXPLICIT"}
        and bool(pagination_locator)
        and page_complete
    )
    interval_explicit = bool(coverage_start and coverage_end and coverage_locator)
    reasons: list[str] = []
    if not explicit_calendar:
        reasons.append("OFFICIAL_CALENDAR_NOT_PROVEN")
    if not explicit_pagination:
        reasons.append("PAGINATION_TERMINATION_NOT_PROVEN")
    if not interval_explicit:
        reasons.append("OFFICIAL_COVERAGE_INTERVAL_NOT_PROVEN")
    return {
        "status": PASS if explicit_calendar and explicit_pagination and interval_explicit else UNKNOWN,
        "calendar_status": calendar_status or UNKNOWN,
        "calendar_evidence_locator": calendar_locator or UNKNOWN,
        "pagination_status": pagination_status or UNKNOWN,
        "pagination_evidence_locator": pagination_locator or UNKNOWN,
        "total_pages": total_pages if total_pages is not None else UNKNOWN,
        "observed_pages": sorted(set(observed_pages)),
        "coverage_start": coverage_start or UNKNOWN,
        "coverage_end": coverage_end or UNKNOWN,
        "coverage_evidence_locator": coverage_locator or UNKNOWN,
        "reason": reasons,
    }


def _coverage_audit(
    rows: Sequence[Mapping[str, str]],
    dates: Sequence[pd.Timestamp | None],
    unit: Mapping[str, Any],
    config: AuditConfig,
    coverage_record: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    invalid_dates = [index for index, value in enumerate(dates, start=2) if value is None]
    valid_dates = [value for value in dates if value is not None]
    duplicate_dates: list[str] = []
    non_increasing: list[str] = []
    gaps: list[dict[str, Any]] = []
    for index in range(1, len(valid_dates)):
        previous = valid_dates[index - 1]
        current = valid_dates[index]
        assert previous is not None and current is not None
        distance = int((current - previous).days)
        if distance <= 0:
            non_increasing.append(current.strftime("%Y-%m-%d"))
        if distance > 1:
            gaps.append({
                "start": previous.strftime("%Y-%m-%d"),
                "end": current.strftime("%Y-%m-%d"),
                "missing_calendar_days": distance - 1,
            })
    seen: set[str] = set()
    for value in valid_dates:
        key = value.strftime("%Y-%m-%d")
        if key in seen and key not in duplicate_dates:
            duplicate_dates.append(key)
        seen.add(key)
    if valid_dates:
        start = min(valid_dates)
        end = max(valid_dates)
        history_years = round((end - start).days / 365.2425, 6)
        max_gap = max(
            [int((valid_dates[index] - valid_dates[index - 1]).days) for index in range(1, len(valid_dates))]
            or [0]
        )
    else:
        start = end = None
        history_years = 0.0
        max_gap = 0

    evidence = _coverage_evidence_audit(coverage_record)
    severe = bool(invalid_dates or duplicate_dates or non_increasing)
    if history_years < config.min_history_years:
        severe = True
    if max_gap > config.max_gap_days:
        severe = True
    if severe:
        status = FAIL
    elif evidence["status"] != PASS:
        # A local interval is never completeness proof without explicit
        # official calendar, pagination termination, and bounds evidence.
        status = UNKNOWN
    else:
        status = PASS
    reason: list[str] = []
    if invalid_dates:
        reason.append("DATE_INVALID_OR_MISSING")
    if duplicate_dates:
        reason.append("DATE_DUPLICATE")
    if non_increasing:
        reason.append("DATE_NOT_STRICTLY_INCREASING")
    if history_years < config.min_history_years:
        reason.append("HISTORY_SHORTER_THAN_THRESHOLD")
    if max_gap > config.max_gap_days:
        reason.append("MAX_DATE_GAP_EXCEEDS_THRESHOLD")
    if gaps and evidence["calendar_status"] not in {PASS, "VERIFIED", "EXPLICIT"}:
        reason.append("CALENDAR_GAPS_NOT_EXPLAINED")
    if evidence["status"] != PASS and not severe:
        reason.extend(evidence["reason"])
    if unit.get("status") != PASS:
        reason.append("UNIT_NAV_VALUES_NOT_COMPLETE_POSITIVE")
        status = FAIL
    official_start = _parse_date(evidence.get("coverage_start"))
    official_end = _parse_date(evidence.get("coverage_end"))
    if (
        status == PASS
        and valid_dates
        and official_start is not None
        and official_end is not None
        and (valid_dates[0] < official_start or valid_dates[-1] > official_end)
    ):
        status = FAIL
        reason.append("LOCAL_INTERVAL_OUTSIDE_OFFICIAL_COVERAGE")
    return {
        "status": status,
        "row_count": len(rows),
        "valid_date_count": len(valid_dates),
        "coverage_start": start.strftime("%Y-%m-%d") if start is not None else "",
        "coverage_end": end.strftime("%Y-%m-%d") if end is not None else "",
        "history_years": history_years,
        "max_gap_days": max_gap,
        "missing_interval_count": len(gaps),
        "missing_intervals": gaps[: config.max_reported_intervals],
        "calendar_gap_status": (
            PASS if evidence["calendar_status"] in {PASS, "VERIFIED", "EXPLICIT"} else UNKNOWN
        ),
        "official_evidence": evidence,
        "reason": list(dict.fromkeys(reason)),
        "no_date_filling": True,
    }


def _hash_audit(csv_path: Path, sidecar: Mapping[str, Any], sidecar_ok: bool) -> dict[str, Any]:
    if not csv_path.is_file():
        return {"status": FAIL, "csv_sha256": "", "declared_sha256": "", "reason": "CSV_MISSING"}
    digest = _sha256(csv_path)
    declared = _text(sidecar.get("sha256")).lower() if sidecar_ok else ""
    if not sidecar_ok:
        return {
            "status": FAIL,
            "csv_sha256": digest,
            "declared_sha256": declared,
            "reason": "SIDECAR_MISSING_OR_INVALID",
        }
    if not declared:
        return {
            "status": FAIL,
            "csv_sha256": digest,
            "declared_sha256": "",
            "reason": "SIDECAR_SHA256_MISSING",
        }
    if declared != digest:
        return {
            "status": FAIL,
            "csv_sha256": digest,
            "declared_sha256": declared,
            "reason": "CSV_SHA256_MISMATCH",
        }
    return {
        "status": PASS,
        "csv_sha256": digest,
        "declared_sha256": declared,
        "reason": "",
    }


def _as_of_audit(
    official: Mapping[str, Any] | None,
    checks: Mapping[str, Any] | None,
    dates: Sequence[pd.Timestamp | None],
) -> dict[str, Any]:
    raw_checks: object = (checks or {}).get("checks") if checks else None
    if raw_checks is None and official:
        raw_checks = official.get("as_of_checks")
    if isinstance(raw_checks, Mapping):
        raw_checks = [raw_checks]
    if not isinstance(raw_checks, list) or not raw_checks:
        return {
            "status": UNKNOWN,
            "checked_count": 0,
            "violations": [],
            "reason": "AS_OF_CHECKS_MISSING",
            "future_nav_not_used": UNKNOWN,
        }
    violations: list[dict[str, Any]] = []
    checked = 0
    for item in raw_checks:
        if not isinstance(item, Mapping):
            continue
        signal = _parse_date(item.get("signal_date") or item.get("as_of"))
        visible = _parse_date(item.get("visible_nav_date") or item.get("nav_date"))
        if signal is None or visible is None:
            continue
        checked += 1
        if visible >= signal:
            violations.append({
                "signal_date": signal.strftime("%Y-%m-%d"),
                "visible_nav_date": visible.strftime("%Y-%m-%d"),
                "reason": "FUTURE_OR_SAME_DAY_NAV",
            })
    if violations:
        return {
            "status": FAIL,
            "checked_count": checked,
            "violations": violations,
            "reason": "FUTURE_NAV_USED_OR_DECLARED_VISIBLE",
            "future_nav_not_used": False,
        }
    if checked == 0:
        return {
            "status": UNKNOWN,
            "checked_count": 0,
            "violations": [],
            "reason": "AS_OF_CHECKS_INVALID",
            "future_nav_not_used": UNKNOWN,
        }
    official = official or {}
    first_visible = _text(
        official.get("first_visible_datetime")
        or official.get("first_visible_time")
        or official.get("publication_date")
        or official.get("published_at")
    )
    revision = _text(official.get("revision_policy") or official.get("revision_rule"))
    if not first_visible or not revision:
        return {
            "status": UNKNOWN,
            "checked_count": checked,
            "violations": [],
            "reason": "PUBLICATION_OR_REVISION_RULE_UNKNOWN",
            "future_nav_not_used": True,
            "release_evidence": first_visible or UNKNOWN,
        }
    return {
        "status": PASS,
        "checked_count": checked,
        "violations": [],
        "reason": "",
        "future_nav_not_used": True,
        "release_evidence": first_visible,
        "revision_policy": revision,
    }


def _sample_list(value: object) -> list[Mapping[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, Mapping)]
    if isinstance(value, Mapping):
        result: list[Mapping[str, Any]] = []
        for key, item in value.items():
            if isinstance(item, Mapping):
                result.append(dict(item, date=key))
        return result
    return []


def _sample_value(sample: Mapping[str, Any], aliases: Sequence[str]) -> Decimal | None:
    for alias in aliases:
        for key, value in sample.items():
            if _normalize_label(key) == _normalize_label(alias):
                return _decimal(value)
    return None


def _sample_date(sample: Mapping[str, Any]) -> pd.Timestamp | None:
    for key in DATE_ALIASES:
        for actual, value in sample.items():
            if _normalize_label(actual) == _normalize_label(key):
                return _parse_date(value)
    return None


def _sample_comparison(
    official: Mapping[str, Any] | None,
    transport: Mapping[str, Any] | None,
) -> dict[str, Any]:
    official_samples = _sample_list((official or {}).get("official_samples") or (official or {}).get("samples"))
    transport_samples = _sample_list((transport or {}).get("sample_rows") or (transport or {}).get("samples"))
    if not official_samples or not transport_samples:
        return {"status": UNKNOWN, "compared_count": 0, "conflicts": [], "reason": "SAMPLE_EVIDENCE_MISSING"}
    official_by_date = {
        value.strftime("%Y-%m-%d"): sample
        for sample in official_samples
        if (value := _sample_date(sample)) is not None
    }
    transport_by_date = {
        value.strftime("%Y-%m-%d"): sample
        for sample in transport_samples
        if (value := _sample_date(sample)) is not None
    }
    common = sorted(set(official_by_date) & set(transport_by_date))
    if not common:
        return {"status": UNKNOWN, "compared_count": 0, "conflicts": [], "reason": "SAMPLE_DATES_DO_NOT_OVERLAP"}
    tolerance_raw = (official or {}).get("documented_rounding_tolerance")
    if tolerance_raw is None:
        tolerance_raw = (official or {}).get("rounding_tolerance")
    try:
        tolerance = Decimal(str(tolerance_raw)) if tolerance_raw is not None else Decimal("0")
    except InvalidOperation:
        tolerance = Decimal("0")
    conflicts: list[dict[str, Any]] = []
    compared = 0
    for date_value in common:
        expected = _sample_value(official_by_date[date_value], UNIT_ALIASES)
        observed = _sample_value(transport_by_date[date_value], UNIT_ALIASES)
        if expected is None or observed is None:
            continue
        compared += 1
        difference = abs(expected - observed)
        if difference != 0 and (tolerance <= 0 or difference > tolerance):
            conflicts.append({
                "date": date_value,
                "official_unit_nav": str(expected),
                "transport_unit_nav": str(observed),
                "difference": str(difference),
            })
    if conflicts:
        return {
            "status": FAIL,
            "compared_count": compared,
            "conflicts": conflicts,
            "reason": "OFFICIAL_AND_AKSHARE_SAMPLE_CONFLICT",
            "auto_repair": False,
        }
    if compared == 0:
        return {"status": UNKNOWN, "compared_count": 0, "conflicts": [], "reason": "SAMPLE_NAV_VALUE_MISSING"}
    return {
        "status": PASS,
        "compared_count": compared,
        "conflicts": [],
        "reason": "",
        "documented_rounding_tolerance": str(tolerance) if tolerance > 0 else "",
        "auto_repair": False,
    }


def _library_validation(
    csv_path: Path,
    columns: Sequence[str],
    rows: Sequence[Mapping[str, str]],
    dates: Sequence[pd.Timestamp | None],
    unit: Mapping[str, Any],
    acc: Mapping[str, Any],
    adjusted: Mapping[str, Any],
) -> dict[str, Any]:
    """Run the existing loader/validator on an in-memory canonical copy.

    The copy is never written.  Raw labels remain visible in the audit row,
    while the shared validator supplies a second technical check.
    """

    try:
        loaded = load_nav_csv_with_metadata(csv_path)
        canonical: dict[str, list[object]] = {
            "date": list(dates),
        }
        for family, result in (("unit_nav", unit), ("acc_nav", acc), ("adjusted_nav", adjusted)):
            selected = result.get("selected_column")
            if not selected:
                continue
            canonical[family] = [row.get(selected, "") for row in rows]
        frame = pd.DataFrame(canonical)
        validate_nav_dataframe(frame, context=f"nav_truth_audit:{csv_path.name}")
        return {"status": PASS, "loaded_columns": list(loaded.columns), "reason": ""}
    except Exception as exc:  # the raw audit still reports granular failures
        return {
            "status": FAIL,
            "loaded_columns": [],
            "reason": f"SHARED_NAV_VALIDATOR:{type(exc).__name__}",
        }


def audit_nav_file(
    code: str,
    csv_path: Path,
    *,
    sidecar_path: Path | None = None,
    official: Mapping[str, Any] | None = None,
    transport: Mapping[str, Any] | None = None,
    as_of: Mapping[str, Any] | None = None,
    coverage_record: Mapping[str, Any] | None = None,
    config: AuditConfig | None = None,
) -> dict[str, Any]:
    """Audit one CSV without modifying it or choosing a replacement value."""

    config = config or AuditConfig()
    code = _normalize_code(code)
    sidecar_path = sidecar_path or _sidecar_path(csv_path)
    sidecar_exists, sidecar_valid, sidecar, sidecar_error = _read_sidecar(sidecar_path)
    columns, rows, csv_errors = _read_nav_csv(csv_path)
    date_column = _date_column(columns)
    dates = [_parse_date(row.get(date_column, "")) for row in rows] if date_column else [None] * len(rows)
    unit = _family_audit(columns, rows, UNIT_ALIASES, family="unit_nav", max_reported=config.max_reported_intervals)
    acc = _family_audit(columns, rows, ACC_ALIASES, family="acc_nav", max_reported=config.max_reported_intervals)
    adjusted = _family_audit(
        columns,
        rows,
        ADJUSTED_ALIASES,
        family="adjusted_nav",
        max_reported=config.max_reported_intervals,
    )
    local_semantics = _official_field_audit(
        None,
        local=unit,
        adjusted=adjusted,
        sidecar=sidecar,
    )
    field_semantics = _official_field_audit(
        official,
        local=unit,
        adjusted=adjusted,
        sidecar=sidecar,
    )
    field_semantics["local"] = {
        "unit_nav": unit,
        "acc_nav": acc,
        "adjusted_nav": adjusted,
    }
    if not official:
        local_semantics["local_status"] = unit["status"]
        local_semantics["local_mapping"] = classify_field_semantics(columns)["mapping"]
        local_semantics["unit_nav"] = unit
        local_semantics["acc_nav"] = acc
        local_semantics["adjusted_nav"] = adjusted
        local_semantics["conflicts"] = unit.get("conflicts", [])
    coverage = _coverage_audit(rows, dates, unit, config, coverage_record)
    hash_result = _hash_audit(csv_path, sidecar, sidecar_valid)
    transport_result = _transport_audit(transport)
    identity_result = _official_identity_audit(code, official, sidecar)
    license_result = _license_audit(official, sidecar)
    as_of_result = _as_of_audit(official, as_of, dates)
    sample_result = _sample_comparison(official, transport)
    official_check = _official_check_record(code, official)
    shared_validation = (
        _library_validation(csv_path, columns, rows, dates, unit, acc, adjusted)
        if csv_path.is_file() and rows
        else {"status": UNKNOWN, "loaded_columns": [], "reason": "CSV_NOT_AUDITABLE"}
    )

    statuses = {
        "transport": transport_result["status"],
        "identity": identity_result["status"],
        "field_semantics": field_semantics["status"],
        "as_of": as_of_result["status"],
        "coverage": coverage["status"],
        "hash": hash_result["status"],
        "license": license_result["status"],
    }
    if FAIL in statuses.values():
        overall = "BLOCKED"
    elif all(value == PASS for value in statuses.values()):
        overall = "READY_FOR_UNIT_NAV_RESEARCH"
    else:
        overall = "NOT_READY"
    return {
        "code": code,
        "csv_path": _relative_path(csv_path),
        "sidecar_path": _relative_path(sidecar_path),
        "csv_exists": csv_path.is_file(),
        "sidecar_exists": sidecar_exists,
        "sidecar_valid": sidecar_valid,
        "columns": list(columns),
        "date_column": date_column or UNKNOWN,
        "csv_errors": csv_errors,
        "sidecar_error": sidecar_error,
        "source_fields": {field: _text(sidecar.get(field)) or UNKNOWN for field in SOURCE_FIELDS},
        "official_check": official_check,
        "transport": transport_result,
        "identity": identity_result,
        "field_semantics": field_semantics,
        "local_field_semantics": local_semantics,
        "as_of": as_of_result,
        "coverage": coverage,
        "hash": hash_result,
        "license": license_result,
        "sample_comparison": sample_result,
        "shared_validator": shared_validation,
        "statuses": statuses,
        "overall_status": overall,
        "research_only": True,
        "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
        "optimization_allowed": False,
        "gate_unlock": False,
        "production_allowed": False,
        "input_was_modified": False,
        "no_date_filling": True,
        "no_conflict_repair": True,
    }


def _git_output(repo_root: Path, args: Sequence[str]) -> str:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=repo_root,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        return f"UNKNOWN:{type(exc).__name__}"
    if result.returncode != 0:
        return f"UNKNOWN:exit_{result.returncode}"
    return result.stdout.strip()


def _versions() -> dict[str, str]:
    try:
        akshare = version("akshare")
    except PackageNotFoundError:
        akshare = UNKNOWN
    return {
        "python": platform.python_version(),
        "akshare": akshare,
    }


def _input_inventory(paths: Iterable[Path]) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for path in sorted({Path(item) for item in paths}, key=lambda item: str(item).lower()):
        key = str(path.resolve()).lower()
        if key in seen or not path.is_file():
            continue
        seen.add(key)
        result.append({"path": _relative_path(path), "sha256": _sha256(path)})
    return result


def _record_for(records: Mapping[str, dict[str, Any]], code: str) -> dict[str, Any] | None:
    return records.get(code)


def audit_nav_directory(
    nav_dir: Path = DEFAULT_NAV_DIR,
    *,
    codes: Iterable[str] = (),
    target_list_path: Path | None = None,
    official_records_path: Path | None = None,
    transport_records_path: Path | None = None,
    as_of_records_path: Path | None = None,
    coverage_records_path: Path | None = None,
    config: AuditConfig | None = None,
    repo_root: Path = ROOT,
) -> AuditReport:
    """Audit a fixed target set from local files and offline evidence records."""

    config = config or AuditConfig()
    nav_dir = Path(nav_dir)
    target_records, target_errors = _read_records(target_list_path, "target_list")
    official_records, official_errors = _read_records(official_records_path, "official_records")
    transport_records, transport_errors = _read_records(transport_records_path, "transport_records")
    as_of_records, as_of_errors = _read_records(as_of_records_path, "as_of_records")
    coverage_records, coverage_errors = _read_records(coverage_records_path, "coverage_records")
    explicit_codes = {_normalize_code(code) for code in codes if _normalize_code(code)}
    if target_records:
        out_of_target_codes = sorted(explicit_codes - set(target_records))
        if out_of_target_codes:
            target_errors.append(
                "target_list:CODE_OUTSIDE_FIXED_TARGET_LIST:"
                + ",".join(out_of_target_codes)
            )
        selected_codes = set(target_records)
    else:
        selected_codes = explicit_codes
    if not selected_codes:
        selected_codes = {
            _normalize_code(path.stem)
            for path in nav_dir.glob("*.csv")
            if path.is_file() and _normalize_code(path.stem)
        }

    fixed_codes = set(selected_codes) if (target_records or explicit_codes) else set()
    if fixed_codes:
        for label, records, errors in (
            ("official_records", official_records, official_errors),
            ("transport_records", transport_records, transport_errors),
            ("as_of_records", as_of_records, as_of_errors),
            ("coverage_records", coverage_records, coverage_errors),
        ):
            outside = sorted(set(records) - fixed_codes)
            if outside:
                errors.append(
                    f"{label}:CODE_OUTSIDE_FIXED_TARGET_LIST:" + ",".join(outside)
                )

    input_paths: list[Path] = [
        path
        for path in (target_list_path, official_records_path, transport_records_path, as_of_records_path)
        if path is not None
    ]
    input_paths.extend([coverage_records_path] if coverage_records_path is not None else [])
    rows: list[dict[str, Any]] = []
    for code in sorted(selected_codes):
        csv_path = nav_dir / f"{code}.csv"
        sidecar_path = _sidecar_path(csv_path)
        input_paths.extend([csv_path, sidecar_path])
        row = audit_nav_file(
            code,
            csv_path,
            sidecar_path=sidecar_path,
            official=_record_for(official_records, code),
            transport=_record_for(transport_records, code),
            as_of=_record_for(as_of_records, code),
            coverage_record=_record_for(coverage_records, code),
            config=config,
        )
        row["target_record"] = target_records.get(code, {})
        rows.append(row)

    input_files = _input_inventory(input_paths)
    input_hash = canonical_json_sha256(input_files)
    category_counts: dict[str, dict[str, int]] = {}
    for category in ("transport", "identity", "field_semantics", "as_of", "coverage", "hash", "license"):
        counts = {status: 0 for status in AUDIT_STATUSES}
        for row in rows:
            status = str(row["statuses"].get(category) or UNKNOWN)
            counts[status] = counts.get(status, 0) + 1
        category_counts[category] = counts
    ready_codes = [row["code"] for row in rows if row["overall_status"] == "READY_FOR_UNIT_NAV_RESEARCH"]
    overall_counts = {
        status: sum(1 for row in rows if row["overall_status"] == status)
        for status in ("READY_FOR_UNIT_NAV_RESEARCH", "NOT_READY", "BLOCKED")
    }
    summary: dict[str, Any] = {
        "schema_version": 1,
        "target_code_count": len(rows),
        "ready_count": len(ready_codes),
        "ready_codes": ready_codes,
        "overall_counts": overall_counts,
        "category_status_counts": category_counts,
        "input_hash": input_hash,
        "input_file_count": len(input_files),
        "accepted_cohort_size": len(ready_codes),
        "required_cohort_size": config.required_cohort_size,
        "cohort_status": (
            "READY_FOR_RESEARCH"
            if len(ready_codes) >= config.required_cohort_size
            else "BLOCKED_INSUFFICIENT_ACCEPTED_COHORT"
        ),
        "field_discipline": {
            "DWJZ": "unit_nav",
            "LJJZ": "acc_nav",
            "adjusted_nav": "only_when_explicitly_proven",
        },
        "research_only": True,
        "source_credibility_status": "UNVERIFIED",
        "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
        "optimization_allowed": False,
        "gate_unlock": False,
        "production_allowed": False,
        "network_used": False,
        "packet_assembled": False,
        "no_sidecar_repair": True,
        "no_date_filling": True,
        "no_conflict_repair": True,
        "input_errors": (
            target_errors
            + official_errors
            + transport_errors
            + as_of_errors
            + coverage_errors
        ),
    }
    stable_result = {"rows": rows, "summary": summary, "config": asdict(config)}
    result_hash = canonical_json_sha256(stable_result)
    baseline = {
        "git_head": _git_output(repo_root, ["rev-parse", "HEAD"]),
        "git_status": _git_output(repo_root, ["status", "--short", "--branch"]),
        "versions": _versions(),
        "repo_root": _relative_path(repo_root),
        "gate_snapshot": {
            "research_only": True,
            "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
            "optimization_allowed": False,
            "gate_unlock": False,
            "production_allowed": False,
        },
    }
    return AuditReport(
        rows=rows,
        summary=summary | {"result_hash": result_hash},
        baseline=baseline,
        input_files=input_files,
        config=asdict(config),
        result_hash=result_hash,
    )


def build_audit_report(*args: Any, **kwargs: Any) -> AuditReport:
    """Compatibility alias for callers that prefer a builder name."""

    return audit_nav_directory(*args, **kwargs)


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(_json_value(payload), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def write_audit_report(report: AuditReport, output_dir: Path = DEFAULT_OUTPUT_DIR) -> dict[str, Path]:
    """Write deterministic, non-packet audit outputs to a temporary directory."""

    output_dir = Path(output_dir)
    for forbidden_root in (ROOT / "data", ROOT / "results"):
        try:
            output_dir.resolve().relative_to(forbidden_root.resolve())
        except (OSError, ValueError):
            continue
        raise ValueError("NAV truth audit outputs cannot be written under data/** or results/**")
    output_dir.mkdir(parents=True, exist_ok=True)
    payload = report.to_dict()
    report_path = output_dir / "audit_report.json"
    summary_path = output_dir / "audit_summary.json"
    rows_path = output_dir / "audit_rows.csv"
    manifest_path = output_dir / "run_manifest.json"
    _write_json(report_path, payload)
    _write_json(summary_path, {"summary": report.summary, "result_hash": report.result_hash})
    fields = sorted({key for row in report.rows for key in row})
    with rows_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for row in report.rows:
            writer.writerow({
                key: json.dumps(_json_value(row.get(key)), ensure_ascii=False, sort_keys=True)
                if isinstance(row.get(key), (Mapping, list, tuple))
                else _json_value(row.get(key))
                for key in fields
            })
    manifest = {
        "schema_version": 1,
        "artifact_type": "NAV_TRUTH_AUDIT_RUN",
        "input_hash": report.summary["input_hash"],
        "result_hash": report.result_hash,
        "input_files": report.input_files,
        "config": report.config,
        "baseline": report.baseline,
        "output_files": ["audit_report.json", "audit_summary.json", "audit_rows.csv", "run_manifest.json"],
        "network_used": False,
        "packet_assembled": False,
        "repo_writes": False,
        "research_only": True,
        "gate_unlock": False,
    }
    _write_json(manifest_path, manifest)
    return {
        "audit_report": report_path,
        "audit_summary": summary_path,
        "audit_rows": rows_path,
        "run_manifest": manifest_path,
    }


__all__ = [
    "AuditConfig",
    "AuditReport",
    "DEFAULT_NAV_DIR",
    "DEFAULT_OUTPUT_DIR",
    "audit_nav_directory",
    "audit_nav_file",
    "build_audit_report",
    "classify_field_semantics",
    "write_audit_report",
]
