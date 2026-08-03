"""Small, fail-closed helpers for interface-observed NAV evidence.

The helpers in this module describe what an interface returned.  They do not
make claims about economic correctness, historical completeness, licensing,
or source approval.  A row is usable by the isolated research lane only when
it can be bound back to the exact CSV date, field, and value.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable, Mapping, Sequence


INTERFACE_EXPLICIT_OBSERVED = "INTERFACE_EXPLICIT_OBSERVED"
INTERFACE_NOT_OBSERVED = "INTERFACE_NOT_OBSERVED"
UNKNOWN = "UNKNOWN"
INTERFACE_OBSERVATION_STATUSES = frozenset(
    {INTERFACE_EXPLICIT_OBSERVED, INTERFACE_NOT_OBSERVED, UNKNOWN}
)

INTERFACE_NAV_FIELDS = frozenset({"unit_nav", "acc_nav", "adjusted_nav"})

_NAV_FIELD_ALIASES = {
    "unit_nav": "unit_nav",
    "unit": "unit_nav",
    "nav": "unit_nav",
    "dwjz": "unit_nav",
    "netvalue": "unit_nav",
    "net_value": "unit_nav",
    "单位净值": "unit_nav",
    "基金净值": "unit_nav",
    "acc_nav": "acc_nav",
    "acc": "acc_nav",
    "ljjz": "acc_nav",
    "totalnetvalue": "acc_nav",
    "total_net_value": "acc_nav",
    "累计净值": "acc_nav",
    "adjusted_nav": "adjusted_nav",
    "adjusted": "adjusted_nav",
    "复权净值": "adjusted_nav",
    "复权单位净值": "adjusted_nav",
    "总回报净值": "adjusted_nav",
}


def normalize_fund_code(value: object) -> str:
    """Normalize a code for comparison without inventing a code."""

    text = str(value or "").strip()
    if text.isdigit() and len(text) <= 6:
        return text.zfill(6)
    return text


def normalize_nav_field(value: object) -> str:
    """Return an explicitly declared canonical NAV field, or ``""``."""

    text = str(value or "").strip()
    if not text:
        return ""
    return _NAV_FIELD_ALIASES.get(text.casefold(), _NAV_FIELD_ALIASES.get(text, ""))


def valid_sha256(value: object) -> bool:
    text = str(value or "").strip().lower()
    return len(text) == 64 and all(char in "0123456789abcdef" for char in text)


def canonical_params_fingerprint(value: object) -> str:
    """Hash request parameters without retaining credentials or headers."""

    try:
        payload = json.dumps(
            value if value is not None else {},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("request parameters must be JSON-serializable") from exc
    return hashlib.sha256(payload).hexdigest()


def parse_observation_date(value: object) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed.date().isoformat()


def utc_timestamp_is_explicit(value: object) -> bool:
    text = str(value or "").strip()
    if not text:
        return False
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def parse_positive_decimal(value: object) -> Decimal | None:
    if value is None or not str(value).strip():
        return None
    try:
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    if not parsed.is_finite() or parsed <= 0:
        return None
    return parsed


def parse_numeric_decimal(value: object) -> Decimal | None:
    if value is None or not str(value).strip():
        return None
    try:
        parsed = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def extract_observation_records(metadata: Mapping[str, object]) -> list[dict[str, object]]:
    """Read the supported observation JSONL/sidecar keys in stable order."""

    for key in ("interface_observations", "observation_rows", "observations"):
        value = metadata.get(key)
        if isinstance(value, list):
            return [dict(item) for item in value if isinstance(item, Mapping)]
    return []


def _record_status(record: Mapping[str, object], default: str) -> str:
    value = str(
        record.get("observation_status")
        or record.get("interface_observation_status")
        or default
        or UNKNOWN
    ).strip().upper()
    return value if value in INTERFACE_OBSERVATION_STATUSES else UNKNOWN


def _record_value(record: Mapping[str, object]) -> object:
    if "raw_value" in record:
        return record.get("raw_value")
    if "value" in record:
        return record.get("value")
    return record.get("normalized_value")


def _row_value_matches(left: object, right: Decimal) -> bool:
    try:
        value = float(left)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(value):
        return False
    return abs(value - float(right)) <= max(1e-12, abs(float(right)) * 1e-10)


def audit_interface_observations(
    target_code: object,
    rows: Iterable[Mapping[str, object]],
    observations: Sequence[Mapping[str, object]],
    *,
    expected_field: str,
    response_status: str = UNKNOWN,
    minimum_observations: int = 252,
    adjusted_nav_semantics_proven: bool = False,
) -> dict[str, object]:
    """Bind interface observations to CSV rows for one NAV field.

    ``rows`` must contain ``date`` and the canonical ``expected_field``.  The
    function returns diagnostics instead of raising so catalogues and bridge
    diagnostics can preserve the exact rejection reason.  The metrics module
    wraps it in a raising validator for callers that need a contract boundary.
    """

    code = normalize_fund_code(target_code)
    expected = normalize_nav_field(expected_field)
    result: dict[str, object] = {
        "code": code,
        "status": UNKNOWN,
        "valid": False,
        "interface_observed_research_only": False,
        "row_count": 0,
        "observed_row_count": 0,
        "unique_date_count": 0,
        "date_start": None,
        "date_end": None,
        "response_sha256": [],
        "observations": [],
        "reasons": [],
        "source_credibility": "UNVERIFIED",
    }
    reasons: list[str] = []
    if expected not in INTERFACE_NAV_FIELDS:
        reasons.append("INTERFACE_NAV_FIELD_UNKNOWN")

    row_map: dict[str, Mapping[str, object]] = {}
    row_count = 0
    for row in rows:
        row_count += 1
        row_date = parse_observation_date(row.get("date"))
        if row_date is None:
            reasons.append("CSV_DATE_INVALID")
            continue
        if row_date in row_map:
            reasons.append("CSV_DATE_DUPLICATE")
            continue
        row_map[row_date] = row
        value = parse_positive_decimal(row.get(expected))
        if value is None:
            reasons.append(f"CSV_{expected.upper()}_INVALID")
    result["row_count"] = row_count

    default_status = str(response_status or UNKNOWN).strip().upper()
    if default_status not in INTERFACE_OBSERVATION_STATUSES:
        default_status = UNKNOWN
    bound: dict[str, dict[str, object]] = {}
    all_response_hashes: set[str] = set()
    saw_parseable_response = default_status == INTERFACE_NOT_OBSERVED
    saw_target_row = False

    for raw_record in observations:
        record = dict(raw_record)
        status = _record_status(record, default_status)
        if status == INTERFACE_NOT_OBSERVED:
            saw_parseable_response = True
            continue
        if status != INTERFACE_EXPLICIT_OBSERVED:
            continue
        saw_parseable_response = True
        record_code = normalize_fund_code(
            record.get("fund_code") or record.get("code") or record.get("target_fund_code")
        )
        code_match = record.get("fund_code_match")
        if code_match is False or not record_code or record_code != code:
            continue
        saw_target_row = True
        record_date = parse_observation_date(
            record.get("date") or record.get("valuation_date") or record.get("nav_date")
        )
        field = normalize_nav_field(
            record.get("nav_field")
            or record.get("normalized_nav_field")
            or record.get("field_semantics")
        )
        raw_value = _record_value(record)
        parsed_value = parse_numeric_decimal(raw_value)
        response_hash = str(
            record.get("response_sha256") or record.get("raw_response_sha256") or ""
        ).strip().lower()
        record_reasons: list[str] = []
        if record_date is None:
            record_reasons.append("OBSERVATION_DATE_INVALID")
        if record.get("date_match") is False:
            record_reasons.append("OBSERVATION_DATE_NOT_MATCHED")
        if field != expected:
            record_reasons.append("OBSERVATION_NAV_FIELD_MISMATCH")
        if parsed_value is None:
            record_reasons.append("OBSERVATION_VALUE_NOT_NUMERIC")
        if not valid_sha256(response_hash):
            record_reasons.append("OBSERVATION_RESPONSE_SHA256_INVALID")
        if not str(record.get("request_url") or record.get("requested_url") or record.get("url") or "").strip():
            record_reasons.append("OBSERVATION_REQUEST_URL_MISSING")
        if not str(record.get("final_host") or "").strip():
            record_reasons.append("OBSERVATION_FINAL_HOST_MISSING")
        try:
            http_status = int(record.get("http_status"))
        except (TypeError, ValueError):
            http_status = 0
        if not 200 <= http_status < 300:
            record_reasons.append("OBSERVATION_HTTP_STATUS_NOT_SUCCESS")
        if not utc_timestamp_is_explicit(
            record.get("retrieved_at_utc") or record.get("observed_at_utc") or record.get("retrieved_at")
        ):
            record_reasons.append("OBSERVATION_RETRIEVED_AT_NOT_UTC")
        if not str(record.get("raw_field_name") or record.get("field_name") or "").strip():
            record_reasons.append("OBSERVATION_RAW_FIELD_NAME_MISSING")
        if not str(record.get("field_position") or record.get("field_locus") or record.get("json_path") or "").strip():
            record_reasons.append("OBSERVATION_FIELD_POSITION_MISSING")
        if not (
            str(record.get("request_params_fingerprint") or "").strip()
            or "request_params" in record
            or "params" in record
        ):
            record_reasons.append("OBSERVATION_REQUEST_PARAMS_MISSING")
        if record_reasons:
            reasons.extend(record_reasons)
            continue
        if record_date not in row_map:
            reasons.append("OBSERVATION_DATE_NOT_IN_CSV")
            continue
        if not _row_value_matches(row_map[record_date].get(expected), parsed_value):
            reasons.append("OBSERVATION_VALUE_NOT_BOUND_TO_CSV")
            continue
        if record_date in bound:
            reasons.append("OBSERVATION_DATE_DUPLICATE")
            continue
        all_response_hashes.add(response_hash)
        normalized_record = dict(record)
        normalized_record.update(
            {
                "fund_code": code,
                "fund_code_match": True,
                "date": record_date,
                "date_match": True,
                "nav_field": expected,
                "raw_value": str(raw_value),
                "value": float(parsed_value),
                "response_sha256": response_hash,
                "observation_status": INTERFACE_EXPLICIT_OBSERVED,
            }
        )
        bound[record_date] = normalized_record

    if expected == "adjusted_nav" and not adjusted_nav_semantics_proven:
        reasons.append("ADJUSTED_NAV_SEMANTICS_NOT_PROVEN")

    dates = sorted(bound)
    if not dates:
        if saw_parseable_response and not saw_target_row:
            result["status"] = INTERFACE_NOT_OBSERVED
        else:
            result["status"] = UNKNOWN
    else:
        result["status"] = INTERFACE_EXPLICIT_OBSERVED
    if row_count < minimum_observations:
        reasons.append(f"OBSERVATIONS_BELOW_MINIMUM:{minimum_observations}")
    if len(dates) < row_count:
        reasons.append("OBSERVATION_ROWS_NOT_FULLY_BOUND")
    if len(dates) < minimum_observations:
        reasons.append(f"UNIQUE_OBSERVATION_DATES_BELOW_MINIMUM:{minimum_observations}")
    if len(dates) != len(set(dates)):
        reasons.append("OBSERVATION_DATE_DUPLICATE")

    result.update(
        {
            "valid": bool(
                expected in INTERFACE_NAV_FIELDS
                and row_count >= minimum_observations
                and len(dates) == row_count
                and len(dates) >= minimum_observations
                and not reasons
                and result["status"] == INTERFACE_EXPLICIT_OBSERVED
            ),
            "interface_observed_research_only": bool(
                result["status"] == INTERFACE_EXPLICIT_OBSERVED
                and not reasons
                and len(dates) >= minimum_observations
            ),
            "observed_row_count": len(dates),
            "unique_date_count": len(dates),
            "date_start": dates[0] if dates else None,
            "date_end": dates[-1] if dates else None,
            "response_sha256": sorted(all_response_hashes),
            "observations": [bound[item] for item in dates],
            "reasons": sorted(set(reasons)),
        }
    )
    return result
