#!/usr/bin/env python3
"""Fetch an explicit NAV-source target manifest into a temp-only evidence run.

This is a bounded transport helper, not a crawler and not a source-admission
tool. It never sends cookies or credentials and never stores response headers.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from collections.abc import Mapping
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

_ROOT = Path(__file__).resolve().parents[4]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.interface_observations import (  # noqa: E402
    INTERFACE_EXPLICIT_OBSERVED,
    INTERFACE_NOT_OBSERVED,
    UNKNOWN as INTERFACE_UNKNOWN,
    canonical_params_fingerprint,
    normalize_fund_code,
    normalize_nav_field,
    parse_numeric_decimal,
    parse_observation_date,
)


MAX_BODY_BYTES = 8 * 1024 * 1024
TRANSIENT_HTTP_STATUSES = {429, 500, 502, 503, 504}
TARGET_ID_RE = re.compile(r"[^A-Za-z0-9_.-]+")
MAX_CANDIDATE_URLS = 8
EASTMONEY_DATE_TIMEZONE = ZoneInfo("Asia/Shanghai")
DEFAULT_BODY_ROUTE_REJECT_MARKERS = (
    "aliyun_waf_aa",
    "acw_sc__v2",
    "<title>404",
    "<title>403",
    "页面不存在",
    ">forbidden<",
)
INTERFACE_WAF_MARKERS = (
    "challenge",
    "captcha",
    "cloudflare",
    "verify you are human",
    "access denied",
    "request blocked",
    "安全验证",
    "访问被拒绝",
)
DEFAULT_INTERFACE_FIELD_MAP = {
    "DWJZ": "unit_nav",
    "LJJZ": "acc_nav",
    "netValue": "unit_nav",
    "totalNetValue": "acc_nav",
    "unit_nav": "unit_nav",
    "acc_nav": "acc_nav",
    "adjusted_nav": "adjusted_nav",
}


def _validate_interface_parser(parser: object, target_id: str) -> None:
    """Validate a declared parser before any target request is sent."""

    if parser is None:
        return
    if not isinstance(parser, Mapping):
        raise ValueError(f"target {target_id}: interface_parser must be an object")

    parser_format = str(parser.get("format") or "json").strip()
    if parser_format not in {"json", "javascript_assignments"}:
        raise ValueError(
            f"target {target_id}: unsupported interface_parser.format {parser_format!r}"
        )
    if parser_format != "javascript_assignments":
        return

    assignment = str(parser.get("fund_code_assignment") or "").strip()
    if not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", assignment):
        raise ValueError(
            f"target {target_id}: javascript fund_code_assignment must be an identifier"
        )
    field_map = parser.get("array_field_map")
    if not isinstance(field_map, Mapping) or not field_map:
        raise ValueError(
            f"target {target_id}: javascript array_field_map must be a non-empty object"
        )
    for raw_assignment, raw_spec in field_map.items():
        assignment_name = str(raw_assignment).strip()
        if not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", assignment_name):
            raise ValueError(
                f"target {target_id}: invalid JavaScript array assignment {raw_assignment!r}"
            )
        spec = raw_spec if isinstance(raw_spec, Mapping) else {"nav_field": raw_spec}
        nav_field = normalize_nav_field(spec.get("nav_field"))
        if nav_field not in {"unit_nav", "acc_nav", "adjusted_nav"}:
            raise ValueError(
                f"target {target_id}: unknown NAV semantics for {assignment_name!r}"
            )
        for locator_name in ("date_index", "value_index"):
            locator = spec.get(locator_name)
            if locator is not None and (
                not isinstance(locator, int) or isinstance(locator, bool)
            ):
                raise ValueError(
                    f"target {target_id}: {locator_name} must be an integer"
                )
        for locator_name in ("date_field", "value_field"):
            locator = spec.get(locator_name)
            if locator is not None and not isinstance(locator, str):
                raise ValueError(
                    f"target {target_id}: {locator_name} must be a string"
                )


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_json(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _safe_target_name(target_id: str) -> str:
    value = TARGET_ID_RE.sub("_", target_id).strip("._") or "target"
    return value[:120]


def _normal_host(value: str) -> str:
    return value.strip().lower().rstrip(".")


def _validate_url(url: str, target_id: str) -> str:
    value = str(url or "").strip()
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"target {target_id}: URL must be absolute http(s)")
    if parsed.username or parsed.password:
        raise ValueError(f"target {target_id}: URL credentials are forbidden")
    if parsed.fragment:
        raise ValueError(f"target {target_id}: URL fragments are forbidden")
    return value


def _load_manifest(path: Path, max_targets: int) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    raw = path.read_bytes()
    manifest_hash = _sha256(raw)
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid UTF-8 JSON manifest: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError("manifest root must be an object")
    run_id = str(manifest.get("run_id") or "").strip()
    if not run_id:
        raise ValueError("manifest.run_id is required")
    scope = str(manifest.get("scope") or "").strip()
    if scope not in {"discovery_only", "packet_preparation"}:
        raise ValueError(
            "manifest.scope must be discovery_only or packet_preparation"
        )
    targets = manifest.get("targets")
    if not isinstance(targets, list) or not targets:
        raise ValueError("manifest.targets must be a non-empty list")
    declared_limit = manifest.get("max_targets", max_targets)
    try:
        limit = min(max_targets, int(declared_limit))
    except (TypeError, ValueError) as exc:
        raise ValueError("manifest.max_targets must be an integer") from exc
    if len(targets) > limit:
        raise ValueError(f"target count {len(targets)} exceeds bounded limit {limit}")

    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_target in targets:
        if not isinstance(raw_target, dict):
            raise ValueError("each target must be an object")
        target = dict(raw_target)
        target_id = str(target.get("target_id") or "").strip()
        fund_code = str(target.get("fund_code") or "").strip()
        source_kind = str(target.get("source_kind") or "").strip()
        source_id = str(target.get("source_id") or "").strip()
        url = str(target.get("url") or "").strip()
        raw_candidates = target.get("url_candidates")
        if raw_candidates is None:
            candidates = [url]
        else:
            if not isinstance(raw_candidates, list) or not raw_candidates:
                raise ValueError(f"target {target_id}: url_candidates must be a non-empty list")
            candidates = [str(item or "").strip() for item in raw_candidates]
            if url and url not in candidates:
                candidates.insert(0, url)
            elif not url:
                url = candidates[0]
        if not all((target_id, fund_code, source_kind, source_id, url)):
            raise ValueError("target_id, fund_code, source_kind, source_id, and url are required")
        if target_id in seen:
            raise ValueError(f"duplicate target_id: {target_id}")
        seen.add(target_id)
        if len(candidates) > MAX_CANDIDATE_URLS:
            raise ValueError(
                f"target {target_id}: at most {MAX_CANDIDATE_URLS} url candidates are allowed"
            )
        normalized_candidates: list[str] = []
        for candidate in candidates:
            normalized_candidate = _validate_url(candidate, target_id)
            if normalized_candidate in normalized_candidates:
                raise ValueError(f"target {target_id}: duplicate URL candidate")
            normalized_candidates.append(normalized_candidate)
        allowed_hosts = target.get("allowed_hosts", [])
        if allowed_hosts is None:
            allowed_hosts = []
        if not isinstance(allowed_hosts, list) or any(not str(item).strip() for item in allowed_hosts):
            raise ValueError(f"target {target_id}: allowed_hosts must be a list of host names")
        normalized_allowed_hosts = [_normal_host(str(item)) for item in allowed_hosts]
        if len(normalized_allowed_hosts) != len(set(normalized_allowed_hosts)):
            raise ValueError(f"target {target_id}: duplicate allowed host")
        if normalized_allowed_hosts:
            for candidate in normalized_candidates:
                candidate_host = _normal_host(urlparse(candidate).hostname or "")
                if candidate_host not in normalized_allowed_hosts:
                    raise ValueError(
                        f"target {target_id}: candidate host {candidate_host!r} "
                        "is outside allowed_hosts"
                    )
        body_reject_markers = target.get("body_reject_markers", [])
        if body_reject_markers is None:
            body_reject_markers = []
        if (
            not isinstance(body_reject_markers, list)
            or len(body_reject_markers) > 10
            or any(not str(item).strip() for item in body_reject_markers)
        ):
            raise ValueError(
                f"target {target_id}: body_reject_markers must be a list of at most 10 non-empty strings"
            )
        _validate_interface_parser(target.get("interface_parser"), target_id)
        target["target_id"] = target_id
        target["fund_code"] = fund_code
        target["source_kind"] = source_kind
        target["source_id"] = source_id
        target["url"] = normalized_candidates[0]
        target["url_candidates"] = normalized_candidates
        target["allowed_hosts"] = normalized_allowed_hosts
        target["body_reject_markers"] = [str(item).strip() for item in body_reject_markers]
        normalized.append(target)
    normalized.sort(key=lambda item: item["target_id"])
    return manifest, normalized, manifest_hash


def _validate_output_root(path: Path) -> Path:
    resolved = path.resolve()
    if os.name == "nt":
        allowed = Path(r"D:\tmp").resolve()
        try:
            resolved.relative_to(allowed)
        except ValueError as exc:
            raise ValueError(f"output root must be below {allowed}") from exc
    if resolved.exists():
        if any(resolved.iterdir()):
            raise ValueError(f"output root must be new and empty: {resolved}")
    else:
        resolved.mkdir(parents=True, exist_ok=False)
    (resolved / "bodies").mkdir()
    return resolved


def _host_check(target: dict[str, Any], final_url: str) -> str:
    final_host = _normal_host(urlparse(final_url).hostname or "")
    allowed = target.get("allowed_hosts") or []
    if not allowed:
        return "UNKNOWN"
    return "PASS" if final_host in allowed else "FAIL"


def _read_limited(stream: Any) -> bytes | None:
    body = stream.read(MAX_BODY_BYTES + 1)
    return None if len(body) > MAX_BODY_BYTES else body


def _body_route_rejection(
    target: dict[str, Any], result: dict[str, Any], body: bytes | None
) -> str | None:
    """Reject a generic route shell without making a field-semantic claim."""
    if body is None or result.get("outcome") not in {
        "FETCHED_HOST_VERIFIED",
        "FETCHED_HOST_UNVERIFIED",
    }:
        return None
    sample = body[:131_072].decode("utf-8", errors="replace").casefold()
    markers = list(DEFAULT_BODY_ROUTE_REJECT_MARKERS)
    declared = target.get("body_reject_markers") or []
    if isinstance(declared, list):
        markers.extend(str(item).strip() for item in declared if str(item).strip())
    for marker in markers:
        if marker.casefold() in sample:
            return marker[:160]
    return None


def _walk_json_records(value: Any, path: str = "$") -> list[tuple[dict[str, Any], str]]:
    records: list[tuple[dict[str, Any], str]] = []
    if isinstance(value, dict):
        records.append((value, path))
        for key, child in value.items():
            records.extend(_walk_json_records(child, f"{path}.{key}"))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            records.extend(_walk_json_records(child, f"{path}[{index}]"))
    return records


def _parser_field_map(parser: Mapping[str, Any] | None) -> dict[str, str]:
    parser = parser or {}
    raw = parser.get("field_map") or parser.get("nav_fields")
    if raw is None:
        return dict(DEFAULT_INTERFACE_FIELD_MAP)
    if not isinstance(raw, dict):
        raise ValueError("interface_parser.field_map must be an object")
    result: dict[str, str] = {}
    for raw_name, canonical in raw.items():
        normalized = normalize_nav_field(canonical)
        if normalized not in {"unit_nav", "acc_nav", "adjusted_nav"}:
            raise ValueError(
                f"interface_parser field {raw_name!r} has unknown NAV semantics {canonical!r}"
            )
        result[str(raw_name)] = normalized
    return result


def _first_record_value(record: Mapping[str, Any], fields: object, defaults: tuple[str, ...]) -> tuple[str, object] | tuple[None, None]:
    candidates: list[str] = []
    if isinstance(fields, str) and fields.strip():
        candidates.append(fields.strip())
    elif isinstance(fields, list):
        candidates.extend(str(item).strip() for item in fields if str(item).strip())
    candidates.extend(defaults)
    for field in candidates:
        if field in record and record[field] not in (None, ""):
            return field, record[field]
    return None, None


def _interface_body_is_waf_or_error(
    body: bytes,
    target: Mapping[str, Any] | None = None,
) -> str | None:
    sample = body[:131_072].decode("utf-8", errors="replace").casefold()
    markers = list(INTERFACE_WAF_MARKERS)
    if target:
        declared = target.get("interface_reject_markers") or []
        if isinstance(declared, list):
            markers.extend(str(item).strip() for item in declared if str(item).strip())
    for marker in markers:
        if marker.casefold() in sample:
            return marker[:160]
    return None


def _javascript_assignment_value(text: str, assignment: str) -> object:
    if not re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", str(assignment)):
        raise ValueError(f"invalid JavaScript assignment name: {assignment!r}")
    match = re.search(
        rf"\b(?:var|let|const)\s+{re.escape(str(assignment))}\s*=\s*",
        text,
    )
    if match is None:
        raise ValueError(f"missing JavaScript assignment: {assignment}")
    start = match.end()
    while start < len(text) and text[start].isspace():
        start += 1

    def reject_non_json_constant(value: str) -> object:
        raise ValueError(f"non-JSON constant in JavaScript assignment: {value}")

    try:
        value, _ = json.JSONDecoder(parse_constant=reject_non_json_constant).raw_decode(
            text, start
        )
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid JSON literal in JavaScript assignment: {assignment}") from exc
    return value


def _javascript_row_value(
    row: object,
    *,
    field: object = None,
    index: object = None,
) -> object:
    if isinstance(row, Mapping):
        return row.get(str(field)) if field is not None else None
    if isinstance(row, list) and isinstance(index, int) and not isinstance(index, bool):
        return row[index] if -len(row) <= index < len(row) else None
    return None


def _parse_javascript_date(value: object) -> str | None:
    text = str(value or "").strip()
    if text and re.fullmatch(r"[+-]?\d+(?:\.\d+)?", text):
        try:
            timestamp = float(text)
            if abs(timestamp) < 100_000_000:
                return None
            if abs(timestamp) >= 100_000_000_000:
                timestamp /= 1000
            # Eastmoney's JavaScript timestamps are epoch milliseconds.  Keep
            # the conversion identical to AKShare: interpret the epoch in UTC,
            # convert to China Standard Time, then take the calendar date.
            parsed_date = (
                datetime.fromtimestamp(timestamp, tz=timezone.utc)
                .astimezone(EASTMONEY_DATE_TIMEZONE)
                .date()
            )
            if not date(1900, 1, 1) <= parsed_date <= date(2100, 12, 31):
                return None
            return parsed_date.isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    return parse_observation_date(value)


def _parse_javascript_interface_response(
    raw_body: bytes,
    *,
    target_code: object,
    base: Mapping[str, Any],
    parser: Mapping[str, Any],
) -> dict[str, Any]:
    try:
        code_assignment = str(parser.get("fund_code_assignment") or "").strip()
        raw_field_map = parser.get("array_field_map")
        if not code_assignment or not isinstance(raw_field_map, Mapping) or not raw_field_map:
            raise ValueError("javascript_assignments requires fund_code_assignment and array_field_map")

        text = raw_body.decode("utf-8")
        raw_code = _javascript_assignment_value(text, code_assignment)
        normalized_code = normalize_fund_code(raw_code)
        target_code_normalized = normalize_fund_code(target_code)
        if normalized_code != target_code_normalized:
            return {
                **base,
                "interface_observation_status": INTERFACE_NOT_OBSERVED,
                "observations": [],
                "reasons": ["TARGET_FUND_CODE_MISMATCH"],
            }

        observations: list[dict[str, Any]] = []
        for assignment, raw_spec in raw_field_map.items():
            spec = raw_spec if isinstance(raw_spec, Mapping) else {"nav_field": raw_spec}
            nav_field = normalize_nav_field(spec.get("nav_field"))
            if nav_field not in {"unit_nav", "acc_nav", "adjusted_nav"}:
                raise ValueError(f"unknown NAV semantics for JavaScript assignment: {assignment}")
            values = _javascript_assignment_value(text, str(assignment))
            if not isinstance(values, list):
                raise ValueError(f"JavaScript assignment is not an array: {assignment}")

            date_field = spec.get("date_field", "x")
            value_field = spec.get("value_field", "y")
            date_index = spec.get("date_index")
            value_index = spec.get("value_index")
            if date_index is None and not isinstance(date_field, str):
                date_index = date_field
            if value_index is None and not isinstance(value_field, str):
                value_index = value_field
            value_locator = str(value_field) if value_index is None else f"[{value_index}]"

            for row_index, row in enumerate(values):
                raw_date = _javascript_row_value(row, field=date_field, index=date_index)
                raw_value = _javascript_row_value(row, field=value_field, index=value_index)
                parsed_date = _parse_javascript_date(raw_date)
                parsed_value = parse_numeric_decimal(raw_value)
                if parsed_date is None or parsed_value is None:
                    continue
                observations.append(
                    {
                        **base,
                        "fund_code": normalized_code,
                        "fund_code_raw": str(raw_code),
                        "fund_code_match": True,
                        "code_field_name": code_assignment,
                        "date": parsed_date,
                        "date_raw": str(raw_date),
                        "date_match": True,
                        "raw_field_name": f"{assignment}.{value_locator}",
                        "field_position": f"$.{assignment}[{row_index}].{value_locator}",
                        "raw_value": str(raw_value),
                        "value": float(parsed_value),
                        "nav_field": nav_field,
                        "observation_status": INTERFACE_EXPLICIT_OBSERVED,
                    }
                )
    except (UnicodeDecodeError, ValueError, TypeError, IndexError):
        return {
            **base,
            "interface_observation_status": INTERFACE_UNKNOWN,
            "observations": [],
            "reasons": ["RESPONSE_PARSE_FAILED"],
        }

    if observations:
        return {
            **base,
            "interface_observation_status": INTERFACE_EXPLICIT_OBSERVED,
            "observations": observations,
            "reasons": [],
        }
    return {
        **base,
        "interface_observation_status": INTERFACE_UNKNOWN,
        "observations": [],
        "reasons": ["TARGET_ROW_NOT_CONFIRMABLE"],
    }


def parse_interface_response(
    body: bytes | str,
    *,
    target_code: object,
    request_url: str,
    request_params: object = None,
    http_status: int | None,
    final_host: str | None,
    retrieved_at_utc: str,
    response_sha256: str | None = None,
    parser: Mapping[str, Any] | None = None,
    target: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Parse exact target rows from a declared JSON or JavaScript response.

    A page title, header, current-value widget, or generic endpoint text never
    creates an observation.  Only a record or declared assignment containing
    the target code, a parseable date, and a declared raw NAV field/value is
    emitted.
    """

    raw_body = body.encode("utf-8") if isinstance(body, str) else body
    actual_response_hash = hashlib.sha256(raw_body).hexdigest()
    expected_response_hash = str(response_sha256 or "").strip().lower()
    response_hash = actual_response_hash
    base = {
        "request_url": str(request_url),
        "request_params": request_params if request_params is not None else {},
        "request_params_fingerprint": canonical_params_fingerprint(
            request_params if request_params is not None else {}
        ),
        "http_status": http_status,
        "final_host": final_host,
        "retrieved_at_utc": retrieved_at_utc,
        "response_sha256": response_hash,
        "response_hash_status": "VERIFIED" if expected_response_hash else "COMPUTED",
        "target_fund_code": normalize_fund_code(target_code),
    }
    if expected_response_hash and expected_response_hash != actual_response_hash:
        return {
            **base,
            "response_sha256_expected": expected_response_hash,
            "response_hash_status": "MISMATCH",
            "interface_observation_status": INTERFACE_UNKNOWN,
            "observations": [],
            "reasons": ["RESPONSE_HASH_MISMATCH"],
        }
    if http_status is None or not 200 <= int(http_status) < 300:
        return {"interface_observation_status": INTERFACE_UNKNOWN, "observations": [], "reasons": ["HTTP_NOT_SUCCESS"], **base}
    raw_body = body.encode("utf-8") if isinstance(body, str) else body
    marker = _interface_body_is_waf_or_error(raw_body, target)
    if marker:
        return {
            "interface_observation_status": INTERFACE_UNKNOWN,
            "observations": [],
            "reasons": [f"WAF_OR_ERROR_BODY:{marker}"],
            **base,
        }
    parser = dict(parser or {})
    if parser.get("format") == "javascript_assignments":
        return _parse_javascript_interface_response(
            raw_body,
            target_code=target_code,
            base=base,
            parser=parser,
        )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"interface_observation_status": INTERFACE_UNKNOWN, "observations": [], "reasons": ["RESPONSE_PARSE_FAILED"], **base}

    field_map = _parser_field_map(parser)
    code_field_options = parser.get("fund_code_fields") or parser.get("code_fields") or (
        "fund_code", "fundCode", "code", "基金代码", "BZDM"
    )
    date_field_options = parser.get("date_fields") or (
        "date", "valuation_date", "nav_date", "FSRQ", "净值日期"
    )
    target = target or {}
    target_code_normalized = normalize_fund_code(target_code)
    observations: list[dict[str, Any]] = []
    saw_target = False
    saw_parseable_record = False
    for record, record_path in _walk_json_records(payload):
        code_field, raw_code = _first_record_value(record, parser.get("fund_code_field"), tuple(code_field_options) if isinstance(code_field_options, (list, tuple)) else (str(code_field_options),))
        if code_field is None:
            continue
        normalized_code = normalize_fund_code(raw_code)
        if normalized_code != target_code_normalized:
            continue
        saw_target = True
        date_field, raw_date = _first_record_value(record, parser.get("date_field"), tuple(date_field_options) if isinstance(date_field_options, (list, tuple)) else (str(date_field_options),))
        parsed_date = parse_observation_date(raw_date)
        found_value = False
        for raw_field, nav_field in field_map.items():
            if raw_field not in record or record[raw_field] in (None, ""):
                continue
            found_value = True
            raw_value = record[raw_field]
            parsed_value = parse_numeric_decimal(raw_value)
            if parsed_date is None or parsed_value is None:
                continue
            saw_parseable_record = True
            observations.append(
                {
                    **base,
                    "fund_code": normalized_code,
                    "fund_code_raw": str(raw_code),
                    "fund_code_match": True,
                    "code_field_name": code_field,
                    "date": parsed_date,
                    "date_raw": str(raw_date),
                    "date_match": True,
                    "raw_field_name": raw_field,
                    "field_position": f"{record_path}.{raw_field}",
                    "raw_value": str(raw_value),
                    "value": float(parsed_value),
                    "nav_field": nav_field,
                    "observation_status": INTERFACE_EXPLICIT_OBSERVED,
                }
            )
        if not found_value and date_field is not None:
            # A matching code without a declared NAV field is not evidence.
            saw_parseable_record = False

    if observations:
        return {
            "interface_observation_status": INTERFACE_EXPLICIT_OBSERVED,
            "observations": observations,
            "reasons": [],
            **base,
        }
    if saw_target and not saw_parseable_record:
        return {
            "interface_observation_status": INTERFACE_UNKNOWN,
            "observations": [],
            "reasons": ["TARGET_ROW_NOT_CONFIRMABLE"],
            **base,
        }
    return {
        "interface_observation_status": INTERFACE_NOT_OBSERVED,
        "observations": [],
        "reasons": ["TARGET_ROW_NOT_PRESENT"],
        **base,
    }


# Short alias for callers that use the evidence vocabulary directly.
parse_interface_observations = parse_interface_response


def _fetch_once(target: dict[str, Any], timeout: float, user_agent: str) -> tuple[dict[str, Any], bytes | None, bool]:
    request = Request(
        target["url"],
        headers={"Accept": "*/*", "User-Agent": user_agent},
        method="GET",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            status = int(response.getcode())
            final_url = str(response.geturl())
            body = _read_limited(response)
            content_type = str(response.headers.get("Content-Type", ""))
            host_check = _host_check(target, final_url)
            if body is None:
                outcome = "RESPONSE_TOO_LARGE"
            elif host_check == "FAIL":
                outcome = "FINAL_HOST_NOT_ALLOWED"
            elif host_check == "PASS":
                outcome = "FETCHED_HOST_VERIFIED"
            else:
                outcome = "FETCHED_HOST_UNVERIFIED"
            retryable = status in TRANSIENT_HTTP_STATUSES
            return {
                "http_status": status,
                "final_url": final_url,
                "final_host": _normal_host(urlparse(final_url).hostname or ""),
                "content_type": content_type,
                "host_check": host_check,
                "outcome": outcome,
            }, body, retryable
    except HTTPError as exc:
        body = _read_limited(exc)
        status = int(exc.code)
        final_url = str(exc.geturl() or target["url"])
        host_check = _host_check(target, final_url)
        outcome = (
            "FINAL_HOST_NOT_ALLOWED"
            if host_check == "FAIL"
            else ("HTTP_ERROR" if body is not None else "HTTP_ERROR_NO_BODY")
        )
        return {
            "http_status": status,
            "final_url": final_url,
            "final_host": _normal_host(urlparse(final_url).hostname or ""),
            "content_type": str(exc.headers.get("Content-Type", "")) if exc.headers else "",
            "host_check": host_check,
            "outcome": outcome,
        }, body, status in TRANSIENT_HTTP_STATUSES
    except (TimeoutError, URLError, OSError) as exc:
        return {
            "http_status": None,
            "final_url": None,
            "final_host": None,
            "content_type": "",
            "host_check": "UNKNOWN",
            "outcome": "NETWORK_ERROR",
            "error_class": type(exc).__name__,
            "error_message": str(exc)[:500],
        }, None, True


def _fetch_target(
    target: dict[str, Any], *, retries: int, timeout: float, retry_delay: float, user_agent: str
) -> tuple[dict[str, Any], bytes | None]:
    candidate_attempts: list[dict[str, Any]] = []
    candidates = target.get("url_candidates") or [target["url"]]
    last_result: dict[str, Any] | None = None
    for candidate_index, candidate_url in enumerate(candidates):
        candidate_target = dict(target)
        candidate_target["url"] = candidate_url
        attempts: list[dict[str, Any]] = []
        for attempt in range(retries + 1):
            result, body, retryable = _fetch_once(candidate_target, timeout, user_agent)
            attempts.append({"attempt": attempt + 1, **result})
            if not retryable or attempt >= retries:
                result["attempts"] = attempts
                break
            time.sleep(retry_delay * (2**attempt))
        else:
            raise AssertionError("unreachable")

        body_route_reason = _body_route_rejection(candidate_target, result, body)
        if body_route_reason is not None:
            result["outcome"] = "BODY_ROUTE_REJECTED"
            result["body_route_reason"] = body_route_reason
            body = None

        candidate_attempts.append({
            "candidate_index": candidate_index,
            "requested_url": candidate_url,
            "http_status": result.get("http_status"),
            "final_url": result.get("final_url"),
            "final_host": result.get("final_host"),
            "host_check": result.get("host_check"),
            "outcome": result.get("outcome"),
            "body_route_reason": result.get("body_route_reason"),
            "attempt_count": len(attempts),
        })
        last_result = result
        if result.get("outcome") in {"FETCHED_HOST_VERIFIED", "FETCHED_HOST_UNVERIFIED"}:
            result["selected_candidate_index"] = candidate_index
            result["selected_url"] = candidate_url
            result["candidate_attempts"] = candidate_attempts
            return result, body

    if last_result is None:
        raise AssertionError("target has no URL candidates")
    last_result["selected_candidate_index"] = None
    last_result["selected_url"] = None
    last_result["candidate_attempts"] = candidate_attempts
    # A failed candidate body is transport noise, not selected evidence.  Do
    # not let an HTTP error page, redirect shell, or unapproved-host response
    # reach the evidence directory when every candidate fails.
    return last_result, None


def _stable_candidate_attempts(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Keep route outcomes while excluding retry-count noise from fingerprints."""
    stable_keys = (
        "candidate_index",
        "requested_url",
        "final_url",
        "final_host",
        "http_status",
        "host_check",
        "outcome",
        "body_route_reason",
    )
    return [
        {key: attempt.get(key) for key in stable_keys}
        for attempt in (record.get("candidate_attempts") or [])
        if isinstance(attempt, dict)
    ]


def _interface_result_for_fetch(
    target: Mapping[str, Any],
    result: Mapping[str, Any],
    body: bytes | None,
    *,
    retrieved_at_utc: str,
    dry_run: bool,
) -> dict[str, Any]:
    """Parse only the selected response body into row-level observations."""

    base = {
        "request_url": str(
            result.get("selected_url") or result.get("final_url") or target.get("url") or ""
        ),
        "request_params": target.get(
            "interface_request_params", target.get("request_params", {})
        ),
        "http_status": result.get("http_status"),
        "final_host": result.get("final_host"),
        "retrieved_at_utc": retrieved_at_utc,
        "response_sha256": result.get("body_sha256"),
        "target_fund_code": normalize_fund_code(target.get("fund_code")),
    }
    if dry_run:
        return {
            **base,
            "interface_observation_status": INTERFACE_UNKNOWN,
            "observations": [],
            "reasons": ["DRY_RUN_NOT_FETCHED"],
        }
    if body is None:
        return {
            **base,
            "interface_observation_status": INTERFACE_UNKNOWN,
            "observations": [],
            "reasons": ["SELECTED_RESPONSE_BODY_UNAVAILABLE"],
        }
    return parse_interface_response(
        body,
        target_code=target.get("fund_code"),
        request_url=base["request_url"],
        request_params=base["request_params"],
        http_status=result.get("http_status"),
        final_host=result.get("final_host"),
        retrieved_at_utc=retrieved_at_utc,
        response_sha256=result.get("body_sha256"),
        parser=target.get("interface_parser"),
        target=target,
    )


def _attach_interface_result(
    record: dict[str, Any],
    interface_result: Mapping[str, Any],
) -> None:
    observations = [
        dict(item)
        for item in (interface_result.get("observations") or [])
        if isinstance(item, Mapping)
    ]
    dates = sorted(
        {
            str(item.get("date")).strip()
            for item in observations
            if str(item.get("date") or "").strip()
        }
    )
    response_hash = str(interface_result.get("response_sha256") or "").strip().lower()
    response_hashes = [response_hash] if response_hash else []
    record.update(
        {
            "interface_observation_status": str(
                interface_result.get("interface_observation_status") or INTERFACE_UNKNOWN
            ),
            "interface_observation_reasons": [
                str(reason) for reason in (interface_result.get("reasons") or [])
            ],
            "interface_observation_count": len(observations),
            "interface_unique_date_count": len(dates),
            "interface_date_start": dates[0] if dates else None,
            "interface_date_end": dates[-1] if dates else None,
            "interface_response_sha256": response_hashes,
            "interface_response_hash_status": str(
                interface_result.get("response_hash_status") or "UNKNOWN"
            ),
            "interface_observation_nav_field_counts": dict(
                sorted(
                    Counter(
                        str(item.get("nav_field") or "UNKNOWN")
                        for item in observations
                    ).items()
                )
            ),
            "interface_observations": observations,
            # This is an observation flag, not a CSV-bound admission decision.
            "interface_observed_research_only": bool(
                interface_result.get("interface_observation_status")
                == INTERFACE_EXPLICIT_OBSERVED
                and observations
            ),
        }
    )


def _write_interface_artifacts(
    output_root: Path,
    records: list[dict[str, Any]],
) -> tuple[dict[str, Any], str, str]:
    """Write row observations plus a target-level line/index contract."""

    lines: list[str] = []
    index_rows: list[dict[str, Any]] = []
    for record in records:
        start_line = len(lines) + 1
        observations = record.get("interface_observations") or []
        if observations:
            for observation in observations:
                lines.append(
                    json.dumps(
                        {
                            "record_type": "observation",
                            "target_id": record.get("target_id"),
                            **dict(observation),
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                    )
                )
        else:
            lines.append(
                json.dumps(
                    {
                        "record_type": "response_summary",
                        "target_id": record.get("target_id"),
                        "fund_code": record.get("fund_code"),
                        "target_fund_code": record.get("fund_code"),
                        "interface_observation_status": record.get(
                            "interface_observation_status", INTERFACE_UNKNOWN
                        ),
                        "interface_observation_reasons": record.get(
                            "interface_observation_reasons", []
                        ),
                        "request_url": record.get("selected_url")
                        or record.get("requested_url"),
                        "request_params_fingerprint": record.get(
                            "interface_request_params_fingerprint"
                        ),
                        "http_status": record.get("http_status"),
                        "final_host": record.get("final_host"),
                        "retrieved_at_utc": record.get("retrieved_at_utc"),
                        "response_sha256": (record.get("interface_response_sha256") or [None])[0],
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
        end_line = len(lines)
        index_rows.append(
            {
                "target_id": record.get("target_id"),
                "fund_code": record.get("fund_code"),
                "interface_observation_status": record.get(
                    "interface_observation_status", INTERFACE_UNKNOWN
                ),
                "observation_count": int(record.get("interface_observation_count") or 0),
                "unique_date_count": int(record.get("interface_unique_date_count") or 0),
                "date_start": record.get("interface_date_start"),
                "date_end": record.get("interface_date_end"),
                "response_sha256": list(record.get("interface_response_sha256") or []),
                "request_url": record.get("selected_url") or record.get("requested_url"),
                "request_params_fingerprint": record.get(
                    "interface_request_params_fingerprint"
                ),
                "http_status": record.get("http_status"),
                "final_host": record.get("final_host"),
                "retrieved_at_utc": record.get("retrieved_at_utc"),
                "jsonl_line_start": start_line,
                "jsonl_line_end": end_line,
            }
        )

    jsonl_bytes = ("\n".join(lines) + "\n").encode("utf-8")
    jsonl_path = output_root / "interface_observations.jsonl"
    jsonl_path.write_bytes(jsonl_bytes)
    jsonl_hash = _sha256(jsonl_bytes)
    index_payload: dict[str, Any] = {
        "schema": "nav-source-harvester/interface-observation-index/1",
        "observation_file": "interface_observations.jsonl",
        "observation_file_sha256": jsonl_hash,
        "target_count": len(index_rows),
        "observation_count": sum(int(row["observation_count"]) for row in index_rows),
        "unique_date_count": sum(int(row["unique_date_count"]) for row in index_rows),
        "status_counts": dict(
            sorted(
                Counter(
                    str(row["interface_observation_status"])
                    for row in index_rows
                ).items()
            )
        ),
        "targets": index_rows,
    }
    index_bytes = json.dumps(
        index_payload, ensure_ascii=False, indent=2, sort_keys=True
    ).encode("utf-8")
    index_path = output_root / "interface_observation_index.json"
    index_path.write_bytes(index_bytes)
    return index_payload, jsonl_hash, _sha256(index_bytes)


def _scorecard(
    records: list[dict[str, Any]], *, dry_run: bool, unique_response_count: int
) -> dict[str, Any]:
    """Build a transport-only scorecard for bounded round comparison."""
    success_outcomes = {"FETCHED_HOST_VERIFIED", "FETCHED_HOST_UNVERIFIED"}
    candidate_attempts = [
        attempt
        for record in records
        for attempt in (record.get("candidate_attempts") or [])
        if isinstance(attempt, dict)
    ]

    def counter_dict(values: list[Any]) -> dict[str, int]:
        return {str(key): count for key, count in sorted(Counter(values).items(), key=lambda item: str(item[0]))}

    final_outcomes = Counter(str(record.get("outcome") or "UNKNOWN") for record in records)
    http_statuses = Counter(
        "none" if record.get("http_status") is None else str(record.get("http_status"))
        for record in records
    )
    selected_indices = Counter(
        str(record["selected_candidate_index"])
        for record in records
        if record.get("selected_candidate_index") is not None
    )
    selected_indices["not_selected"] = sum(
        record.get("selected_candidate_index") is None for record in records
    )

    def is_timeout(record: dict[str, Any]) -> bool:
        error_class = str(record.get("error_class") or "")
        return error_class in {"TimeoutError", "socket.timeout"}

    def is_transient(record: dict[str, Any]) -> bool:
        return (
            record.get("outcome") == "NETWORK_ERROR"
            or record.get("http_status") in TRANSIENT_HTTP_STATUSES
        )

    final_host_rejects = sum(record.get("outcome") == "FINAL_HOST_NOT_ALLOWED" for record in records)
    body_route_rejected_targets = sum(
        any(attempt.get("outcome") == "BODY_ROUTE_REJECTED" for attempt in (record.get("candidate_attempts") or []))
        for record in records
    )
    candidate_host_rejects = sum(
        attempt.get("host_check") == "FAIL" for attempt in candidate_attempts
    )
    candidate_body_rejections = sum(
        attempt.get("outcome") == "BODY_ROUTE_REJECTED" for attempt in candidate_attempts
    )
    candidate_transient_attempts = sum(
        attempt.get("http_status") in TRANSIENT_HTTP_STATUSES
        or attempt.get("outcome") == "NETWORK_ERROR"
        for attempt in candidate_attempts
    )

    return {
        "target_count": len(records),
        "attempted_target_count": 0 if dry_run else len(records),
        "not_attempted_target_count": sum(
            record.get("outcome") == "NOT_FETCHED_DRY_RUN" for record in records
        ),
        "success_target_count": sum(record.get("outcome") in success_outcomes for record in records),
        "unverified_success_target_count": sum(
            record.get("outcome") == "FETCHED_HOST_UNVERIFIED" for record in records
        ),
        "failure_target_count": sum(
            record.get("outcome") not in success_outcomes
            and record.get("outcome") != "NOT_FETCHED_DRY_RUN"
            for record in records
        ),
        "transient_failure_target_count": sum(is_transient(record) for record in records),
        "permanent_failure_target_count": sum(
            record.get("outcome") not in success_outcomes
            and record.get("outcome") != "NOT_FETCHED_DRY_RUN"
            and not is_transient(record)
            for record in records
        ),
        "timeout_target_count": sum(is_timeout(record) for record in records),
        "host_reject_target_count": final_host_rejects,
        "unexpected_host_candidate_count": candidate_host_rejects,
        "body_route_rejection_target_count": body_route_rejected_targets,
        "http_200_body_route_rejection_count": sum(
            attempt.get("outcome") == "BODY_ROUTE_REJECTED"
            and attempt.get("http_status") == 200
            for attempt in candidate_attempts
        ),
        "candidate_attempt_count": len(candidate_attempts),
        "transport_attempt_count": sum(
            int(attempt.get("attempt_count") or 0) for attempt in candidate_attempts
        ),
        "candidate_fallback_target_count": sum(
            record.get("selected_candidate_index") not in (None, 0) for record in records
        ),
        "not_selected_target_count": selected_indices.get("not_selected", 0),
        "selected_route_index_counts": dict(sorted(selected_indices.items(), key=lambda item: item[0])),
        "candidate_attempts_by_outcome": counter_dict(
            [attempt.get("outcome") or "UNKNOWN" for attempt in candidate_attempts]
        ),
        "candidate_attempts_by_http_status": counter_dict(
            [
                "none" if attempt.get("http_status") is None else attempt.get("http_status")
                for attempt in candidate_attempts
            ]
        ),
        "candidate_transient_attempt_count": candidate_transient_attempts,
        "candidate_body_route_rejection_count": candidate_body_rejections,
        "http_status_counts": dict(sorted(http_statuses.items(), key=lambda item: item[0])),
        "final_outcome_counts": dict(sorted(final_outcomes.items(), key=lambda item: item[0])),
        "exact_body_duplicate_count": sum(record.get("duplicate_of") is not None for record in records),
        "unique_response_count": unique_response_count,
        "selected_body_count": sum(bool(record.get("body_sha256")) for record in records),
        "interface_observation_status_counts": dict(
            sorted(
                Counter(
                    str(record.get("interface_observation_status") or INTERFACE_UNKNOWN)
                    for record in records
                ).items()
            )
        ),
        "interface_observation_count": sum(
            int(record.get("interface_observation_count") or 0) for record in records
        ),
        "interface_unique_date_count": sum(
            int(record.get("interface_unique_date_count") or 0) for record in records
        ),
        "interface_response_hash_status_counts": dict(
            sorted(
                Counter(
                    str(record.get("interface_response_hash_status") or "UNKNOWN")
                    for record in records
                ).items()
            )
        ),
        "interface_observation_nav_field_counts": dict(
            sorted(
                Counter(
                    str(field)
                    for record in records
                    for field, count in (
                        record.get("interface_observation_nav_field_counts") or {}
                    ).items()
                    for _ in range(int(count or 0))
                ).items()
            )
        ),
        "declared_source_identity_target_count": sum(bool(record.get("source_id")) for record in records),
        "field_semantics_status": "NOT_PARSED_BY_TRANSPORT_HELPER",
        "as_of_coverage_status": "NOT_PARSED_BY_TRANSPORT_HELPER",
    }


def _run(args: argparse.Namespace) -> dict[str, Any]:
    manifest_path = Path(args.manifest).resolve()
    manifest, targets, manifest_hash = _load_manifest(manifest_path, args.max_targets)
    output_root = _validate_output_root(Path(args.output_root))
    records: list[dict[str, Any]] = []
    for target in targets:
        record: dict[str, Any] = {
            "target_id": target["target_id"],
            "fund_code": target["fund_code"],
            "source_kind": target["source_kind"],
            "source_id": target["source_id"],
            "requested_url": target["url"],
            "candidate_url_count": len(target.get("url_candidates") or [target["url"]]),
            "retrieved_at_utc": _utc_now(),
        }
        if args.dry_run:
            result, body = {
                "http_status": None,
                "final_url": None,
                "final_host": None,
                "content_type": "",
                "host_check": "UNKNOWN",
                "outcome": "NOT_FETCHED_DRY_RUN",
                "selected_candidate_index": None,
                "selected_url": None,
                "candidate_attempts": [],
            }, None
        else:
            result, body = _fetch_target(
                target,
                retries=args.retries,
                timeout=args.timeout,
                retry_delay=args.retry_delay,
                user_agent=args.user_agent,
            )
        record.update(result)
        if body is not None:
            body_hash = _sha256(body)
            body_name = f"{_safe_target_name(target['target_id'])}-{body_hash[:16]}.bin"
            body_path = output_root / "bodies" / body_name
            body_path.write_bytes(body)
            record.update({
                "body_bytes": len(body),
                "body_sha256": body_hash,
                "body_path": f"bodies/{body_name}",
            })
        else:
            record.update({"body_bytes": 0, "body_sha256": None, "body_path": None})
        request_params = target.get(
            "interface_request_params", target.get("request_params", {})
        )
        record["interface_request_params_fingerprint"] = canonical_params_fingerprint(
            request_params
        )
        interface_result = _interface_result_for_fetch(
            target,
            record,
            body,
            retrieved_at_utc=str(record["retrieved_at_utc"]),
            dry_run=bool(args.dry_run),
        )
        _attach_interface_result(record, interface_result)
        records.append(record)

    first_by_hash: dict[str, str] = {}
    for record in records:
        body_hash = record.get("body_sha256")
        if not body_hash:
            record["duplicate_of"] = None
        elif body_hash in first_by_hash:
            record["duplicate_of"] = first_by_hash[body_hash]
        else:
            first_by_hash[body_hash] = record["target_id"]
            record["duplicate_of"] = None

    interface_index, interface_jsonl_hash, interface_index_hash = _write_interface_artifacts(
        output_root, records
    )
    for record, index_row in zip(records, interface_index["targets"]):
        record.update(
            {
                "interface_observation_jsonl_path": "interface_observations.jsonl",
                "interface_observation_index_path": "interface_observation_index.json",
                "interface_observation_jsonl_line_start": index_row["jsonl_line_start"],
                "interface_observation_jsonl_line_end": index_row["jsonl_line_end"],
            }
        )

    records_path = output_root / "fetch_records.json"
    records_bytes = json.dumps(records, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    records_path.write_bytes(records_bytes)
    records_hash = _sha256(records_bytes)
    stable_records = []
    stable_keys = (
        "target_id",
        "fund_code",
        "source_kind",
        "source_id",
        "requested_url",
        "candidate_url_count",
        "selected_candidate_index",
        "selected_url",
        "final_url",
        "final_host",
        "http_status",
        "content_type",
        "host_check",
        "outcome",
        "body_route_reason",
        "body_bytes",
        "body_sha256",
        "duplicate_of",
        "interface_observation_status",
        "interface_observation_reasons",
        "interface_observation_count",
        "interface_unique_date_count",
        "interface_response_hash_status",
        "interface_observation_nav_field_counts",
        "interface_date_start",
        "interface_date_end",
        "interface_response_sha256",
        "interface_request_params_fingerprint",
    )
    for record in records:
        stable_record = {key: record.get(key) for key in stable_keys}
        stable_record["candidate_attempts"] = _stable_candidate_attempts(record)
        stable_record["interface_observations"] = [
            {
                key: observation.get(key)
                for key in (
                    "fund_code",
                    "date",
                    "nav_field",
                    "raw_field_name",
                    "field_position",
                    "raw_value",
                    "value",
                    "response_sha256",
                    "request_url",
                    "request_params_fingerprint",
                    "http_status",
                    "final_host",
                    "observation_status",
                )
            }
            for observation in (record.get("interface_observations") or [])
            if isinstance(observation, dict)
        ]
        stable_records.append(stable_record)
    stable_evidence_hash = _sha256(_canonical_json(stable_records))
    scorecard = _scorecard(
        records, dry_run=bool(args.dry_run), unique_response_count=len(first_by_hash)
    )
    verified = sum(record["outcome"] == "FETCHED_HOST_VERIFIED" for record in records)
    unverified = sum(record["outcome"] == "FETCHED_HOST_UNVERIFIED" for record in records)
    failures = sum(
        record.get("outcome") not in {"FETCHED_HOST_VERIFIED", "FETCHED_HOST_UNVERIFIED", "NOT_FETCHED_DRY_RUN"}
        for record in records
    )
    status = "HARVEST_COMPLETED_NO_ADMISSION" if failures == 0 else "PARTIAL_HARVEST_REPAIR_PENDING"
    run_manifest = {
        "schema": "nav-source-harvester/1",
        "run_id": str(manifest["run_id"]),
        "scope": str(manifest.get("scope") or "UNKNOWN"),
        "input_manifest_sha256": manifest_hash,
        "target_count": len(targets),
        "config": {
            "dry_run": bool(args.dry_run),
            "max_targets": args.max_targets,
            "retries": args.retries,
            "timeout_seconds": args.timeout,
            "retry_delay_seconds": args.retry_delay,
            "max_candidate_urls": MAX_CANDIDATE_URLS,
        },
        "fetch_records_sha256": records_hash,
        "interface_observation_jsonl_sha256": interface_jsonl_hash,
        "interface_observation_index_sha256": interface_index_hash,
        "interface_observation_status_counts": interface_index["status_counts"],
        "interface_observation_count": interface_index["observation_count"],
        "interface_unique_date_count": interface_index["unique_date_count"],
        # Transport parsing is provenance only; CSV binding is a later lane.
        "interface_observed_research_only": False,
        "stable_evidence_sha256": stable_evidence_hash,
        "verified_fetch_count": verified,
        "unverified_fetch_count": unverified,
        "failure_count": failures,
        "research_only": True,
        "gate_unlock": False,
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
        "repo_writes": [],
        "scorecard": scorecard,
        "status": status,
    }
    (output_root / "run_manifest.json").write_bytes(
        json.dumps(run_manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    )
    summary = {
        "output_root": str(output_root),
        "run_id": run_manifest["run_id"],
        "input_manifest_sha256": manifest_hash,
        "fetch_records_sha256": records_hash,
        "interface_observation_jsonl_sha256": interface_jsonl_hash,
        "interface_observation_index_sha256": interface_index_hash,
        "interface_observation_status_counts": interface_index["status_counts"],
        "interface_observation_count": interface_index["observation_count"],
        "interface_unique_date_count": interface_index["unique_date_count"],
        "interface_observed_research_only": False,
        "stable_evidence_sha256": stable_evidence_hash,
        "target_count": len(targets),
        "verified_fetch_count": verified,
        "unverified_fetch_count": unverified,
        "failure_count": failures,
        "exact_body_duplicate_count": sum(record["duplicate_of"] is not None for record in records),
        "candidate_fallback_target_count": sum(
            record.get("selected_candidate_index") not in (None, 0) for record in records
        ),
        "status": status,
        "scorecard": scorecard,
        "research_only": True,
        "gate_unlock": False,
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
    }
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", help="JSON target manifest")
    parser.add_argument("--output-root", required=True, help="new output directory below D:\\tmp")
    parser.add_argument("--max-targets", type=int, default=50)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--retry-delay", type=float, default=0.5)
    parser.add_argument("--user-agent", default="nav-source-harvester/1.0")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.max_targets < 1 or args.retries < 0 or args.timeout <= 0 or args.retry_delay < 0:
        parser.error("max-targets/retries/timeout/retry-delay out of range")
    try:
        summary = _run(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.exit(2, f"nav-source-harvester: {exc}\n")
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
