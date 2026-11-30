#!/usr/bin/env python3
"""Assemble conservative per-target evidence records from frozen observations.

The assembler records only directly visible markers. It never infers
publication timing, historical completeness, license, or adjusted NAV.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import html
import io
import json
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qs, urlsplit


CLAIMS = ("identity", "field_semantics", "as_of", "coverage", "license")
CLAIM_ROUTE_SCOPES: dict[str, tuple[str, ...]] = {
    "identity": (
        "fund_detail_candidate",
        "fund_catalog_candidate",
        "manager_discovery",
    ),
    "field_semantics": (
        "fund_detail_candidate",
        "official_api_candidate",
        "historical_nav_candidate",
        "official_download_candidate",
        "official_nav_download_candidate",
        "official_nav_history_script_candidate",
        "official_nav_range_script_candidate",
    ),
    "as_of": (
        "fund_detail_candidate",
        "official_visibility_calendar_candidate",
        "official_publication_candidate",
        "official_nav_history_script_candidate",
        "official_dynamic_endpoint_definition",
    ),
    "coverage": (
        "historical_nav_candidate",
        "official_download_candidate",
        "official_nav_download_candidate",
        "official_nav_history_script_candidate",
        "official_nav_range_script_candidate",
        "official_calendar_candidate",
        "official_visibility_calendar_candidate",
        "official_dynamic_endpoint_definition",
        "official_event_candidate",
    ),
    "license": (
        "official_license_candidate",
        "official_terms_candidate",
        "official_legal_candidate",
    ),
}
DYNAMIC_ENDPOINT_SCOPES = frozenset({"official_dynamic_endpoint_definition"})
CREDENTIAL_BLOCK_STATUSES = frozenset({
    "CREDENTIAL_REQUIRED",
    "LICENSE_REQUIRED",
    "BLOCKED_INSUFFICIENT_AUTHORIZATION",
})
FIELD_MARKERS = (
    "单位净值",
    "基金单位净值",
    "份额净值",
    "累计净值",
    "份额累计净值",
    "调整后净值",
    "复权净值",
)
STRUCTURED_SCOPES = {
    "official_api_candidate",
    "historical_nav_candidate",
    "official_download_candidate",
    "official_nav_download_candidate",
    "official_nav_history_script_candidate",
    "official_event_candidate",
    "official_publication_candidate",
}
JSON_DISCOVERY_SCOPES = {"manager_discovery"}
CATALOG_SCOPE = "fund_catalog_candidate"
APPLICATION_SUCCESS_CODES = {"ETS-5BP00000"}
FIELD_ALIAS_LABELS = {
    "unit_nav": (
        "单位净值",
        "单位净值(元)",
        "基金单位净值",
        "基金单位净值(元)",
        "份额净值",
        "份额净值(元)",
        "DWJZ",
        "unit_nav",
        "unitNav",
        "danweijingzhiName",
    ),
    "acc_nav": (
        "累计净值",
        "累计净值(元)",
        "份额累计净值",
        "份额累计净值(元)",
        "LJJZ",
        "acc_nav",
        "accNav",
        "accumulatedNetValue",
        "leijiJingzhiName",
    ),
    "adjusted_nav": (
        "调整后净值",
        "复权净值",
        "adjusted_nav",
        "adjustedNav",
        "totalReturnNav",
    ),
}
EXPLICIT_CURRENCY_SUFFIXES = frozenset({
    "元",
    "人民币",
    "美元",
    "港币",
    "港元",
    "欧元",
    "英镑",
    "日元",
    "澳元",
    "加元",
    "新加坡元",
    "瑞士法郎",
})
DATE_LABELS = (
    "截止时间",
    "净值日期",
    "日期",
    "date",
)
NAME_STOPWORDS = {"基金", "证券投资", "型", "人民币", "美元", "现汇", "现钞", "qdii", "lof"}
SHARE_CLASS_PATTERNS = (
    re.compile(r"(?<![A-Za-z])([ABC]\d?)\s*类\s*(?:基金)?\s*(?:人民币|美元|美元现汇|美元现钞)?\s*份额?", re.IGNORECASE),
    re.compile(r"(?<![A-Za-z])([ABC]\d?)\s*份额", re.IGNORECASE),
    re.compile(r"(?:人民币|美元|美元现汇|美元现钞)\s*[（(]\s*([ABC]\d?)\s*类?\s*[）)]", re.IGNORECASE),
    re.compile(r"(?:人民币|美元|美元现汇|美元现钞)\s*([ABC]\d?)\b", re.IGNORECASE),
    re.compile(r"([ABC]\d?)\s*(?:人民币|美元|美元现汇|美元现钞)", re.IGNORECASE),
    re.compile(r"QDII(?:-[A-Z]+)?\)\s*([ABC]\d?)", re.IGNORECASE),
    re.compile(r"([ABC]\d?)\s*\(\s*QDII(?:-[A-Z]+)?\s*\)", re.IGNORECASE),
)
CURRENCY_SHARE_CLASS_PATTERNS = (
    re.compile(r"[（(]\s*(人民币|美元现汇|美元现钞|美元)\s*[）)]", re.IGNORECASE),
)
CATALOG_CODE_KEYS = ("code", "fundcode", "fundCode", "fund_code")
CATALOG_NAME_KEYS = (
    "name",
    "fundname",
    "fundName",
    "fundfullname",
    "fundFullName",
    "fName",
)
CATALOG_CLASS_KEYS = (
    "class",
    "className",
    "fundClass",
    "shareClass",
    "share_class",
    "shareclass",
)
CATALOG_MANAGER_KEYS = (
    "manager",
    "managerName",
    "manager_name",
    "fundManager",
    "fund_manager",
)


def compact(value: str) -> str:
    value = html.unescape(value or "")
    value = value.replace("（", "(").replace("）", ")").replace("【", "[").replace("】", "]")
    return re.sub(r"\s+", "", value).lower()


def field_key(value: str) -> str:
    """Normalize a raw field label without broad semantic guessing."""
    return re.sub(r"[\s_\-():：（）\[\]【】]", "", compact(value))


def field_semantic_for_label(label: str) -> str | None:
    key = field_key(label)
    for semantic, aliases in FIELD_ALIAS_LABELS.items():
        if key in {field_key(alias) for alias in aliases}:
            return semantic
    # Official exports may declare the currency in the header, e.g.
    # ``单位净值(美元)``.  Keep this deliberately finite and explicit: a
    # currency-qualified unit/accumulated NAV label is still a source label,
    # while arbitrary text containing "净值" must not become NAV semantics.
    normalized = compact(label)
    match = re.fullmatch(r"(单位净值|基金单位净值|份额净值)\(([^()]+)\)", normalized)
    if match and match.group(2) in EXPLICIT_CURRENCY_SUFFIXES:
        return "unit_nav"
    match = re.fullmatch(r"(累计净值|份额累计净值)\(([^()]+)\)", normalized)
    if match and match.group(2) in EXPLICIT_CURRENCY_SUFFIXES:
        return "acc_nav"
    return None


def share_class_label(value: str) -> str:
    """Return one explicit A/B/C-style class from a catalog hint.

    Catalogs use equivalent labels such as ``C`` and ``人民币C``.  The
    output schema stores the class code; this helper only canonicalizes that
    scope hint and never invents a class when the hint is ambiguous.
    """
    text = compact(str(value or "")).upper()
    if text in {"", "UNKNOWN"}:
        return "UNKNOWN"
    matches = list(dict.fromkeys(re.findall(r"(?<![A-Z])([ABC]\d?)(?![A-Z])", text)))
    return matches[0] if len(matches) == 1 else "UNKNOWN"


def is_date_label(label: str) -> bool:
    return field_key(label) in {field_key(item) for item in DATE_LABELS}


def name_normalized(value: str) -> str:
    value = compact(value)
    for old, new in (
        ("纳斯达克", "纳指"),
        ("债券", "债"),
        ("美元现汇", "美元"),
        ("美元现钞", "美元"),
        ("人民币", ""),
        ("美元", ""),
        ("证券投资", ""),
        ("基金", ""),
    ):
        value = value.replace(old, new)
    return value


def name_tokens(value: str) -> list[str]:
    normalized = name_normalized(value)
    tokens: list[str] = []
    for match in re.finditer(r"[a-z0-9]+|[\u4e00-\u9fff]+", normalized):
        token = match.group(0)
        if re.fullmatch(r"[\u4e00-\u9fff]+", token):
            tokens.extend(token[index:index + 2] for index in range(max(1, len(token) - 1)))
        else:
            tokens.append(token)
    return [token for token in tokens if token not in NAME_STOPWORDS]


def name_observed(text: str, expected_name: str) -> bool:
    normalized_text = name_normalized(text)
    tokens = name_tokens(expected_name)
    matched = sum(token in normalized_text for token in tokens)
    return bool(tokens) and matched / len(tokens) >= 0.8


def code_present(text: str, code: str) -> bool:
    return re.search(rf"(?<!\d){re.escape(code)}(?!\d)", text) is not None


def marker_locator(text: str, marker: str) -> str:
    offset = text.find(marker)
    if offset < 0:
        return "UNKNOWN"
    return f"decoded_body_text_offset={offset}; marker={marker!r}"


def _target_route_matches(observation: Mapping[str, Any], target: Mapping[str, Any]) -> bool:
    """Keep route triage target-bound without treating a URL as identity."""
    target_code = str(target.get("fund_code") or "")
    observed_code = str(observation.get("fund_code") or "")
    if observed_code:
        return observed_code == target_code
    target_manager = str(target.get("manager_key") or "")
    observed_manager = str(observation.get("manager_key") or "")
    return bool(target_manager and observed_manager == target_manager)


def _route_signal(observation: Mapping[str, Any]) -> str:
    return " ".join(
        str(observation.get(key) or "")
        for key in ("status", "method", "scope", "error", "failure_reason", "blocker")
    ).upper()


def claim_gap_assessment(
    *,
    claim_status: Mapping[str, Any],
    record: Mapping[str, Any],
    target: Mapping[str, Any],
    observations: list[dict[str, Any]],
    manifest: Mapping[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Describe the smallest next route action without upgrading a claim.

    This is deliberately advisory. It consumes frozen route metadata only;
    it never treats a candidate scope, URL, or dynamic-endpoint definition as
    evidence and never changes ``claim_status``.
    """
    matched = [
        item for item in observations
        if _target_route_matches(item, target)
    ]
    browser = (manifest or {}).get("browser", {})
    browser_blocked = (
        isinstance(browser, Mapping)
        and str(browser.get("status") or "").upper() == "BROWSER_BLOCKED"
    )
    observed_coverage = record.get("observed_coverage")
    interval_observed = isinstance(observed_coverage, Mapping) and any(
        observed_coverage.get(key) not in (None, "UNKNOWN", "")
        for key in ("start", "end")
    )
    assessment: dict[str, dict[str, Any]] = {}

    for claim in CLAIMS:
        eligible_scopes = CLAIM_ROUTE_SCOPES[claim]
        candidates = [
            item for item in matched
            if item.get("scope") in eligible_scopes
        ]
        candidate_ids = list(dict.fromkeys(
            str(item.get("route_id"))
            for item in candidates
            if item.get("route_id") not in (None, "UNKNOWN")
        ))
        candidate_by_id = {
            str(item.get("route_id")): item
            for item in candidates
            if item.get("route_id") not in (None, "UNKNOWN")
        }
        observed_scopes = list(dict.fromkeys(
            str(item.get("scope"))
            for item in candidates
            if item.get("scope") not in (None, "UNKNOWN")
        ))
        untried_scopes = [
            scope for scope in eligible_scopes if scope not in observed_scopes
        ]
        successful_ids = [
            route_id for route_id in candidate_ids
            if str(candidate_by_id[route_id].get("status") or "").upper() == "PASS"
        ]
        failed_ids = [route_id for route_id in candidate_ids if route_id not in successful_ids]
        raw_claim_ids = record.get(f"{claim}_observation_ids")
        claim_ids = {
            str(value)
            for value in raw_claim_ids
            if value not in (None, "UNKNOWN")
        } if isinstance(raw_claim_ids, (list, tuple, set)) else set()
        progressing_ids = [
            route_id for route_id in successful_ids if route_id in claim_ids
        ]
        dynamic_ids = list(dict.fromkeys(
            str(item.get("route_id"))
            for item in candidates
            if item.get("scope") in DYNAMIC_ENDPOINT_SCOPES
            and item.get("route_id") not in (None, "UNKNOWN")
        ))
        credential_ids = list(dict.fromkeys(
            str(item.get("route_id"))
            for item in candidates
            if str(item.get("status") or "").upper() in CREDENTIAL_BLOCK_STATUSES
            or any(
                token in _route_signal(item)
                for token in (
                    "CREDENTIAL_REQUIRED",
                    "LICENSE_REQUIRED",
                    "INSUFFICIENT_AUTHORIZATION",
                )
            )
        ))
        status = str(claim_status.get(claim) or "UNKNOWN").upper()
        item: dict[str, Any] = {
            "status": status,
            "gap_code": "CLAIM_CLOSED" if status == "PASS" else "UNKNOWN",
            "eligible_scopes": list(eligible_scopes),
            "observed_candidate_route_ids": candidate_ids,
            "observed_candidate_scopes": observed_scopes,
            "untried_scopes": untried_scopes,
            "progressing_route_ids": progressing_ids,
            "no_progress_route_ids": (
                [route_id for route_id in successful_ids if route_id not in progressing_ids]
                if status != "PASS" else []
            ),
            "failed_route_ids": failed_ids,
            "route_strategy": (
                "CLAIM_CLOSED"
                if status == "PASS"
                else "TRY_UNTRIED_SCOPE" if untried_scopes else "STOP_NO_UNTRIED_SCOPE"
            ),
            "next_route_scope": untried_scopes[0] if untried_scopes else None,
            "blocking_route_ids": [],
            "stop_before_retry": False,
            "next_action": "NONE" if status == "PASS" else "",
        }
        if status == "PASS":
            assessment[claim] = item
            continue

        if credential_ids:
            item.update({
                "gap_code": "CREDENTIAL_OR_LICENSE_REQUIRED",
                "blocking_route_ids": credential_ids,
                "stop_before_retry": True,
                "route_strategy": "STOP_AT_BOUNDARY",
                "next_route_scope": None,
                "next_action": (
                    "Stop this route; obtain explicit scoped authorization or a public "
                    "no-login alternative before any retry."
                ),
            })
        elif dynamic_ids and claim in {"field_semantics", "as_of", "coverage"}:
            item.update({
                "gap_code": "DYNAMIC_ENDPOINT_NOT_CALLED",
                "blocking_route_ids": dynamic_ids,
                "stop_before_retry": True,
                "route_strategy": "STOP_AT_BOUNDARY",
                "next_route_scope": None,
                "next_action": (
                    "Do not replay the declared dynamic endpoint; capture an already "
                    "authorized GET alternative or obtain explicit authorization."
                ),
            })
        elif browser_blocked and not candidate_ids:
            item.update({
                "gap_code": "BROWSER_BLOCKED",
                "stop_before_retry": True,
                "route_strategy": "STOP_AT_BOUNDARY",
                "next_route_scope": None,
                "next_action": (
                    "Use only already-allowlisted no-login HTTPS GET routes; do not "
                    "initialize a browser or broaden "
                    "the route list."
                ),
            })
        elif claim == "identity":
            components = record.get("identity_components")
            target_binding = (
                components.get("target_binding")
                if isinstance(components, Mapping)
                else "UNKNOWN"
            )
            item.update({
                "gap_code": (
                    "TARGET_BINDING_INCOMPLETE"
                    if target_binding != "PASS"
                    else "IDENTITY_EVIDENCE_NOT_CAPTURED"
                ),
                "next_action": (
                    "Capture one official target-bound object containing code, name, "
                    "share class, and manager in the same binding."
                ),
            })
        elif claim == "field_semantics":
            nav_fields = record.get("official_nav_fields")
            item.update({
                "gap_code": (
                    "FIELD_SEMANTICS_NOT_CAPTURED"
                    if not isinstance(nav_fields, Mapping)
                    or not any(
                        nav_fields.get(key) not in (None, "UNKNOWN", "")
                        for key in ("unit_nav", "acc_nav", "adjusted_nav")
                    )
                    else "UNIT_NAV_FIELD_NOT_DECLARED"
                ),
                "next_action": (
                    "Capture one explicit official unit-NAV field label/key and retain "
                    "its frozen locator; acc NAV alone does not close strict field "
                    "semantics, and adjusted NAV must not be inferred."
                ),
            })
        elif claim == "as_of":
            item.update({
                "gap_code": "PUBLICATION_METADATA_NOT_CAPTURED",
                "next_action": (
                    "Capture official publication/first-visible and revision evidence "
                    "tied to the signal-date check."
                ),
            })
        elif claim == "coverage":
            item.update({
                "gap_code": (
                    "OBSERVED_INTERVAL_NOT_COMPLETENESS"
                    if interval_observed
                    else "COVERAGE_COMPLETENESS_NOT_PROVEN"
                ),
                "next_action": (
                    "Capture pagination termination, calendar, and event coverage; "
                    "do not treat the observed date range as complete history."
                ),
            })
        elif claim == "license":
            item.update({
                "gap_code": "LICENSE_EVIDENCE_NOT_CAPTURED",
                "next_action": (
                    "Capture official research-use/retention terms; if access is "
                    "restricted, stop and request permission."
                ),
            })
        if (
            status != "PASS"
            and not item["stop_before_retry"]
            and candidate_ids
            and not untried_scopes
        ):
            item.update({
                "route_strategy": "STOP_NO_UNTRIED_SCOPE",
                "stop_before_retry": True,
                "next_route_scope": None,
                "next_action": (
                    "Do not retry the observed routes; no untried eligible route scope "
                    "remains for this claim. Record the claim as not ready."
                ),
            })
        elif (
            status != "PASS"
            and not item["stop_before_retry"]
            and item["no_progress_route_ids"]
            and item["next_route_scope"]
        ):
            item["next_action"] = (
                f"Do not retry no-progress routes; freeze one bounded route in "
                f"{item['next_route_scope']} next. "
                + str(item["next_action"])
            )
        assessment[claim] = item
    return assessment


def share_class_observations(text: str, code: str, expected: str) -> list[dict[str, Any]]:
    """Find every class label close to the target code.

    A target-code DOM element such as ``data-id=003721`` is preferred over a
    page-wide window. This prevents a neighboring currency share class from
    being attached to the target merely because it has the same A/B/C code.
    The wider fallback handles ordinary title/description pages where the
    code and the class explanation are separated by markup. A page listing A
    and C classes remains ambiguous when the catalog has no expected class.
    """
    anchors = [match.start() for match in re.finditer(rf"(?<!\d){re.escape(code)}(?!\d)", text)]
    if not anchors:
        return []

    patterns = (
        re.compile(
            rf"(?<![A-Za-z])([ABC]\d?)\s*(?=<[^>]*>\s*{re.escape(code)}\b|{re.escape(code)}\b)",
            re.IGNORECASE,
        ),
        *SHARE_CLASS_PATTERNS,
        *CURRENCY_SHARE_CLASS_PATTERNS,
    )

    def collect_fragment(fragment: str, fragment_offset: int) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        seen: set[tuple[str, str, int]] = set()
        for pattern in patterns:
            for match in pattern.finditer(fragment):
                label = match.group(1).upper()
                marker = re.sub(r"\s+", " ", match.group(0)).strip()
                offset = fragment_offset + match.start()
                key = (label, marker, offset)
                if key in seen:
                    continue
                seen.add(key)
                found.append({"label": label, "marker": marker, "offset": offset})
        return found

    # Many 99fund detail pages bind the class and target code in the title,
    # for example ``人民币A(001668)``.  Prefer that target-local binding over
    # the page's related-fund list, which intentionally contains both A and C
    # siblings.  The code-specific pattern prevents a neighboring product
    # from being promoted merely because it is close in the HTML body.
    title_class_pattern = re.compile(
        rf"(?:人民币|美元现汇|美元现钞|美元|港币|港元|欧元|英镑|日元|澳元|加元|新加坡元|瑞士法郎)?"
        rf"\s*([ABC]\d?)\s*\(\s*{re.escape(code)}\s*\)",
        re.IGNORECASE,
    )
    for title_match in re.finditer(r"(?is)<title\b[^>]*>(.*?)</title\s*>", text):
        title_text = title_match.group(1)
        if not re.search(rf"(?<!\d){re.escape(code)}(?!\d)", title_text):
            continue
        class_match = title_class_pattern.search(title_text)
        if class_match:
            marker = re.sub(r"\s+", " ", class_match.group(0)).strip()
            return [{
                "label": class_match.group(1).upper(),
                "marker": marker,
                "offset": title_match.start(1) + class_match.start(),
            }]

    bound_pattern = re.compile(
        rf"(?is)<(?P<tag>li|option|tr|a|div|span)\b"
        rf"(?=[^>]*\bdata-id\s*=\s*['\"]{re.escape(code)}['\"])[^>]*>"
        rf".*?</(?P=tag)\s*>"
    )
    bound: list[dict[str, Any]] = []
    for match in bound_pattern.finditer(text):
        bound.extend(collect_fragment(match.group(0), match.start()))
    if bound:
        return bound

    def collect(radius: int) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        seen: set[tuple[str, str, int]] = set()
        for anchor in anchors:
            start = max(0, anchor - radius)
            end = min(len(text), anchor + radius)
            window = text[start:end]
            for item in collect_fragment(window, start):
                key = (item["label"], item["marker"], item["offset"])
                if key in seen:
                    continue
                seen.add(key)
                found.append(item)
        return found

    narrow = collect(350)
    if narrow:
        return narrow
    wide = collect(2500)
    return wide


def load_body(root: Path, observation: dict[str, Any]) -> str:
    return _decoded_body_text(load_raw_body(root, observation))


def _decoded_body_text(raw: bytes) -> str:
    raw = decode_body_bytes(raw)
    declared_codecs: list[str] = []
    for declared in re.finditer(
        rb"charset\s*=\s*['\"]?\s*([A-Za-z0-9._-]+)",
        raw,
        re.IGNORECASE,
    ):
        declared_name = declared.group(1).decode("ascii", errors="ignore").lower()
        declared_codec = {
            "gb2312": "gb18030",
            "gbk": "gb18030",
            "gb18030": "gb18030",
            "utf8": "utf-8",
            "utf-8": "utf-8",
            "big5": "big5",
        }.get(declared_name)
        if declared_codec is not None and declared_codec not in declared_codecs:
            declared_codecs.append(declared_codec)
    if declared_codecs:
        candidates = [
            (codec, raw.decode(codec, errors="replace"))
            for codec in declared_codecs
        ]
        replacement_counts = [
            text.count("\ufffd")
            for _, text in candidates
        ]
        best_count = min(replacement_counts)
        best = [
            text for (_, text), count in zip(candidates, replacement_counts)
            if count == best_count
        ]
        if len(best) == 1:
            return best[0]
        # Conflicting declarations with no unique best decode must not feed
        # identity or field parsing. Keep the downstream claim UNKNOWN.
        return ""
    utf8 = raw.decode("utf-8", errors="replace")
    if utf8.count("�") > max(20, len(utf8) // 5000):
        return raw.decode("gb18030", errors="replace")
    return utf8


def load_raw_body(root: Path, observation: dict[str, Any]) -> bytes:
    return (root / observation["body_path"]).read_bytes()


def decode_body_bytes(raw: bytes) -> bytes:
    if raw.startswith(b"\x1f\x8b"):
        import gzip

        raw = gzip.decompress(raw)
    return raw


def json_field_observations(payload: Any) -> list[dict[str, str]]:
    """Return only exact, recognized JSON keys and their JSON paths."""
    found: list[dict[str, str]] = []

    def visit(value: Any, path: str, depth: int = 0) -> None:
        if depth > 16:
            return
        if isinstance(value, dict):
            for key, child in value.items():
                raw_label = str(key)
                semantic = field_semantic_for_label(raw_label)
                child_path = f"{path}[{raw_label!r}]"
                if semantic:
                    found.append({
                        "semantic": semantic,
                        "raw_label": raw_label,
                        "locator": f"json_path={child_path}",
                    })
                visit(child, child_path, depth + 1)
        elif isinstance(value, list):
            for index, child in enumerate(value[:10000]):
                visit(child, f"{path}[{index}]", depth + 1)

    visit(payload, "$")
    unique: list[dict[str, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in found:
        key = (item["semantic"], item["raw_label"], item["locator"])
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def json_observed_coverage(payload: Any, observation: Mapping[str, Any]) -> dict[str, Any] | None:
    """Record an explicit date/value interval from a known JSON series.

    The ChinaAMC detail page binds ``ShowData`` to the arrays named
    ``danweijingzhiName`` and ``leijiJingzhiName`` before rendering the two
    NAV charts.  Only the full ``zoust_all.js`` series is summarized here;
    shorter overlapping range endpoints remain payload observations without
    inflating the aggregate coverage count.
    """
    request_url = str(observation.get("request_url") or "").lower()
    if not request_url.rstrip("/").endswith("/zoust_all.js"):
        return None
    if not isinstance(payload, dict):
        return None
    date_values = payload.get("ShowData")
    unit_values = payload.get("danweijingzhiName")
    acc_values = payload.get("leijiJingzhiName")
    if not all(isinstance(value, list) for value in (date_values, unit_values, acc_values)):
        return None
    pair_count = min(len(date_values), len(unit_values), len(acc_values))
    dates = [
        parsed
        for value in date_values[:pair_count]
        for parsed in [_date_value(value)]
        if parsed is not None
    ]
    if not dates:
        return None
    return {
        "date_field": "ShowData",
        "nav_fields": ["danweijingzhiName", "leijiJingzhiName"],
        "start": min(dates),
        "end": max(dates),
        "data_row_count": pair_count,
        "date_rows": len(dates),
        "duplicate_date_rows": len(dates) - len(set(dates)),
        "completeness_status": "UNKNOWN",
    }


def parse_json_download(raw: bytes, observation: dict[str, Any]) -> dict[str, Any] | None:
    content_type = str(observation.get("content_type") or "").lower()
    decoded = decode_body_bytes(raw)
    text = decoded.decode("utf-8", errors="replace")
    if "json" not in content_type and text.lstrip("\ufeff \r\n\t")[:1] not in "[{":
        return None
    record: dict[str, Any] = {
        "format": "json",
        "parse_status": "UNKNOWN",
        "raw_json_text": text,
        "decoded_body_sha256": hashlib.sha256(decoded).hexdigest(),
        "field_observations": [],
    }
    try:
        payload = json.loads(text.lstrip("\ufeff"))
    except (TypeError, ValueError) as exc:
        record.update({
            "parse_status": "JSON_PARSE_ERROR",
            "parse_error": f"{type(exc).__name__}: {exc}",
        })
        return record
    record.update({
        "parse_status": "PASS",
        "json_top_level_type": type(payload).__name__,
        "field_observations": json_field_observations(payload),
    })
    observed_coverage = json_observed_coverage(payload, observation)
    if observed_coverage is not None:
        record["observed_coverage"] = observed_coverage
    if isinstance(payload, dict) and payload.get("code") is not None:
        application_code = str(payload.get("code"))
        record["application_code"] = application_code
        record["application_message"] = str(payload.get("message") or "")
        record["application_status"] = (
            "PASS" if application_code in APPLICATION_SUCCESS_CODES else "ERROR"
        )
    else:
        record["application_status"] = "NOT_APPLICABLE"
    return record


def parse_efunds_history_script(raw: bytes, observation: dict[str, Any]) -> dict[str, Any] | None:
    """Parse one frozen Efunds ``*_all.js`` NAV series without executing JS.

    The historical script is a quoted, semicolon-delimited series whose
    frozen header fixes the positional layout to date, change, unit NAV,
    cumulative NAV, and percentage change.  The source order is retained;
    staging remains responsible for rejecting a non-increasing source.
    """
    if observation.get("scope") != "official_nav_history_script_candidate":
        return None
    code = str(observation.get("fund_code") or "")
    source_url = str(
        observation.get("final_url") or observation.get("request_url") or ""
    )
    path = urlsplit(source_url).path.rstrip("/")
    path_match = re.fullmatch(r"/market/2\.0/his/(?P<code>\d{6})_all\.js", path)
    if path_match is None or path_match.group("code") != code:
        return None

    text = _decoded_body_text(raw)
    assignment = re.search(
        rf"(?<![\w$])mk_{re.escape(code)}_all\s*=\s*(['\"])",
        text,
    )
    record: dict[str, Any] = {
        "format": "javascript_nav_series",
        "parse_status": "UNKNOWN",
        "field_observations": [],
        "nav_rows": [],
    }
    if assignment is None:
        record.update({
            "parse_status": "JS_HISTORY_ASSIGNMENT_MISSING",
            "parse_error": f"mk_{code}_all assignment was not found",
        })
        return record

    series = _read_quoted_value(text, assignment.end() - 1)
    if series is None:
        record.update({
            "parse_status": "JS_HISTORY_STRING_INVALID",
            "parse_error": f"mk_{code}_all quoted value could not be decoded",
        })
        return record

    segments = series.split(";")
    if not segments or segments[0].strip() != "0_1_2_3_4":
        record.update({
            "parse_status": "JS_HISTORY_HEADER_INVALID",
            "parse_error": "expected frozen positional header 0_1_2_3_4",
        })
        return record

    numeric = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
    rows: list[dict[str, Any]] = []
    for row_index, segment in enumerate(segments[1:], start=1):
        if not segment:
            continue
        fields = segment.split("_")
        if len(fields) != 5:
            record.update({
                "parse_status": "JS_HISTORY_ROW_INVALID",
                "parse_error": f"row {row_index} does not contain five fields",
            })
            return record
        parsed_date = _date_value(fields[0])
        if parsed_date is None or not numeric.fullmatch(fields[2]) or not numeric.fullmatch(fields[3]):
            record.update({
                "parse_status": "JS_HISTORY_ROW_INVALID",
                "parse_error": f"row {row_index} has an invalid date or NAV value",
            })
            return record
        rows.append({
            "date": parsed_date,
            "raw_date": fields[0],
            "unit_nav": fields[2],
            "acc_nav": fields[3],
            "row_locator": (
                f"decoded_body_text_offset={assignment.start()}; "
                f"javascript_assignment=mk_{code}_all; row={row_index}"
            ),
        })
    dates = [str(row["date"]) for row in rows]
    record.update({
        "parse_status": "PASS",
        "nav_rows": rows,
        "observed_coverage": {
            "start": min(dates) if dates else "UNKNOWN",
            "end": max(dates) if dates else "UNKNOWN",
            "data_row_count": len(rows),
            "date_rows": len(dates),
            "duplicate_date_rows": len(dates) - len(set(dates)),
            "completeness_status": "UNKNOWN",
        },
    })
    return record


class _HTMLTableParser(HTMLParser):
    """Collect table rows without interpreting page-wide HTML text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self.table_attributes: list[dict[str, str]] = []
        self._table_depth = 0
        self._current_table: list[list[str]] | None = None
        self._current_table_attributes: dict[str, str] | None = None
        self._current_row: list[str] | None = None
        self._current_cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "table":
            if self._table_depth == 0:
                self._current_table = []
                self._current_table_attributes = {
                    key.lower(): value or ""
                    for key, value in attrs
                }
            self._table_depth += 1
        elif self._table_depth and tag == "tr" and self._current_row is None:
            self._current_row = []
        elif self._table_depth and tag in {"th", "td"} and self._current_row is not None:
            self._current_cell = []

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in {"th", "td"} and self._current_cell is not None:
            if self._current_row is not None:
                self._current_row.append("".join(self._current_cell))
            self._current_cell = None
        elif tag == "tr" and self._current_row is not None:
            if self._current_table is not None and self._current_row:
                self._current_table.append(self._current_row)
            self._current_row = None
        elif tag == "table" and self._table_depth:
            self._table_depth -= 1
            if self._table_depth == 0 and self._current_table is not None:
                self.tables.append(self._current_table)
                self.table_attributes.append(self._current_table_attributes or {})
                self._current_table = None
                self._current_table_attributes = None

    def handle_data(self, data: str) -> None:
        if self._current_cell is not None:
            self._current_cell.append(data)


def _html_cell(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value or "")).strip()


def _html_date(value: str) -> str | None:
    match = re.search(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{8}", value or "")
    if not match:
        return None
    try:
        raw = match.group(0)
        if raw.isdigit():
            raw = f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"
        return date.fromisoformat(raw.replace("/", "-")).isoformat()
    except ValueError:
        return None


def _html_number_assignments(
    text: str,
    variable: str,
) -> tuple[int | None, str, str]:
    """Read repeated literal JavaScript pagination assignments without executing JS."""

    pattern = re.compile(
        rf"\b(?:(?:var|let|const)\s+)?{re.escape(variable)}\s*=\s*"
        rf"(?P<quote>['\"]?)(?P<value>[0-9]{{1,6}})(?P=quote)"
    )
    matches = list(pattern.finditer(text))
    if not matches:
        return None, "UNKNOWN", "UNKNOWN"
    values = [int(match.group("value")) for match in matches]
    locators = [
        (
            f"decoded_html_offset={match.start()}; "
            f"javascript_assignment={variable}; value={match.group('value')!r}"
        )
        for match in matches
    ]
    locator = "; ".join(locators)
    distinct = set(values)
    if len(distinct) != 1 or next(iter(distinct)) < 1:
        return None, f"CONFLICT: {locator}", "CONFLICT"
    return values[0], locator, "EXPLICIT"


def _html_dynamic_pagination(text: str) -> dict[str, Any] | None:
    """Record a declared POST/pageIndex boundary; never call or reconstruct it."""

    form = re.search(r"(?is)<form\b(?P<attrs>[^>]*)>", text)
    if form is None:
        return None
    attrs = form.group("attrs")
    method_match = re.search(r"\bmethod\s*=\s*['\"]([^'\"]+)['\"]", attrs, re.IGNORECASE)
    method = (method_match.group(1) if method_match else "GET").upper()
    if method != "POST":
        return None
    action_match = re.search(r"\baction\s*=\s*['\"]([^'\"]*)['\"]", attrs, re.IGNORECASE)
    page_matches = list(re.finditer(r"\bname\s*=\s*['\"]pageIndex['\"]", text, re.IGNORECASE))
    if not page_matches:
        return None

    literal_values: set[int] = set()
    dynamic_expressions: set[str] = set()
    locators: list[str] = []
    for match in page_matches:
        window_start = max(form.start(), match.start() - 180)
        window_end = min(len(text), match.end() + 180)
        window = text[window_start:window_end]
        for value_match in re.finditer(
            r"\bvalue\s*=\s*['\"]\s*([0-9]{1,6})\s*['\"]",
            window,
            re.IGNORECASE,
        ):
            literal_values.add(int(value_match.group(1)))
        for expression_match in re.finditer(
            r"\+\s*([A-Za-z_$][A-Za-z0-9_$]*)\s*\+",
            window,
        ):
            dynamic_expressions.add(expression_match.group(1))
        locators.append(
            f"decoded_html_offset={match.start()}; page_parameter='pageIndex'"
        )

    method_offset = form.start() + (method_match.start() if method_match else 0)
    return {
        "method": method,
        "action": action_match.group(1) if action_match else "UNKNOWN",
        "method_locator": f"decoded_html_offset={method_offset}; form_method={method!r}",
        "page_parameter": "pageIndex",
        "page_parameter_locators": list(dict.fromkeys(locators)),
        "declared_page_values": sorted(literal_values),
        "dynamic_page_expressions": sorted(dynamic_expressions),
        "status": "DYNAMIC_ENDPOINT_NOT_CALLED",
        "network_called": False,
    }


def _html_pagination(text: str, observation: Mapping[str, Any]) -> dict[str, Any]:
    """Return explicit page bounds and record, but never call, POST pagination.

    A page count is transport metadata.  It is useful for freezing the next
    finite GET route list, but it is not a completeness claim by itself.  A
    JavaScript ``totalPage/currentPage`` assignment is treated like visible
    HTML pagination text: it is retained with its locator, while a form
    submission is retained only as a dynamic boundary.
    """

    text_totals: list[tuple[int, str]] = []
    for match in re.finditer(r"共\s*([0-9]{1,6})\s*页", text):
        candidate = int(match.group(1))
        if candidate > 0:
            text_totals.append((
                candidate,
                f"decoded_html_offset={match.start()}; marker={match.group(0)!r}",
            ))
    script_total, script_total_locator, script_total_status = _html_number_assignments(
        text, "totalPage"
    )
    total_candidates = [*text_totals]
    if script_total is not None:
        total_candidates.append((script_total, script_total_locator))
    distinct_totals = {value for value, _locator in total_candidates}
    total_pages: int | None = None
    total_locator = "UNKNOWN"
    total_source = "UNKNOWN"
    if len(distinct_totals) == 1:
        total_pages = next(iter(distinct_totals))
        total_locator = "; ".join(
            dict.fromkeys(locator for _value, locator in total_candidates)
        )
        total_source = (
            "javascript_assignment" if script_total is not None and not text_totals else
            "html_text" if text_totals else "UNKNOWN"
        )
    elif len(distinct_totals) > 1 or script_total_status == "CONFLICT":
        total_locator = f"CONFLICT: {script_total_locator}"
        total_source = "CONFLICT"

    current_page: int | None = None
    page_locator = "UNKNOWN"
    active_page_locator = "UNKNOWN"
    current_page_assignment, current_page_assignment_locator, current_page_status = (
        _html_number_assignments(text, "currentPage")
    )
    source_url = str(observation.get("final_url") or observation.get("request_url") or "")
    query = parse_qs(urlsplit(source_url).query)
    for key, values in query.items():
        if key.lower() not in {"page", "pageno", "pageindex", "page_number"}:
            continue
        if values and str(values[0]).isdigit() and int(values[0]) > 0:
            current_page = int(values[0])
            page_locator = f"request_url_query={key}={values[0]}"
            break

    active_page = re.compile(
        r"(?is)<(?P<tag>a|li|span|option)\b(?P<attrs>[^>]*)>"
        r"(?P<body>.*?)</(?P=tag)>"
    )
    for match in active_page.finditer(text):
        attrs = match.group("attrs")
        if not re.search(
            r"(?:aria-current\s*=\s*['\"]?page|class\s*=\s*['\"][^'\"]*"
            r"(?:active|current|on|cur)[^'\"]*['\"])",
            attrs,
            re.IGNORECASE,
        ):
            continue
        visible = _html_cell(_visible_html_text(match.group(0)))
        if visible.isdigit() and int(visible) > 0:
            current_page = int(visible)
            active_page_locator = (
                f"decoded_html_offset={match.start()}; "
                f"active_page_markup={visible!r}"
            )
            if page_locator == "UNKNOWN":
                page_locator = active_page_locator
            break

    if current_page is None:
        active_number = re.compile(
            r"(?is)<(?:a|li|span|option)\b[^>]*\bclass\s*=\s*['\"][^'\"]*"
            r"\b(?:active|current|on|cur)\b[^'\"]*['\"][^>]*>\s*"
            r"([0-9]{1,6})\s*</(?:a|li|span|option)>"
        )
        match = active_number.search(text)
        if match is not None:
            current_page = int(match.group(1))
            active_page_locator = (
                f"decoded_html_offset={match.start()}; "
                f"active_page_markup={match.group(1)!r}"
            )
            page_locator = active_page_locator

    if current_page is None and current_page_assignment is not None:
        current_page = current_page_assignment
        page_locator = current_page_assignment_locator
    dynamic_pagination = _html_dynamic_pagination(text)
    status = "EXPLICIT_TOTAL" if total_pages is not None else (
        "CONFLICT" if total_source == "CONFLICT" or current_page_status == "CONFLICT" else "UNKNOWN"
    )
    return {
        "total_pages": total_pages if total_pages is not None else "UNKNOWN",
        "current_page": current_page if current_page is not None else "UNKNOWN",
        "page_locator": page_locator,
        "active_page_locator": active_page_locator,
        "total_pages_locator": total_locator,
        "total_pages_source": total_source,
        "current_page_assignment_locator": current_page_assignment_locator,
        "status": status,
        "termination_status": "UNKNOWN",
        "dynamic_endpoint": dynamic_pagination or "UNKNOWN",
    }


def extract_official_inception_date(
    raw: bytes, observation: Mapping[str, Any]
) -> dict[str, str] | None:
    """Extract a target-detail inception date from one local label/value unit.

    This helper intentionally does not search a page-wide date list.  It only
    accepts a date next to an explicit inception label in one table row or a
    compact label/value fragment on an official detail route.
    """

    if observation.get("scope") != "fund_detail_candidate":
        return None
    text = _decoded_body_text(raw)
    parser = _HTMLTableParser()
    try:
        parser.feed(text)
        parser.close()
    except (TypeError, ValueError):
        parser.tables = []
    labels = ("基金成立日期", "基金成立日", "成立日期", "成立日", "成立时间")
    for table_index, rows in enumerate(parser.tables):
        for row_index, row in enumerate(rows):
            cells = [_html_cell(value) for value in row]
            for cell_index, cell in enumerate(cells):
                if not any(label in cell for label in labels):
                    continue
                for value_index, value in enumerate(cells):
                    if value_index == cell_index:
                        continue
                    parsed = _html_date(value)
                    if parsed is not None:
                        return {
                            "inception_date": parsed,
                            "inception_evidence_locator": (
                                f"html_table={table_index}; row={row_index}; "
                                f"label_column={cell_index}; value_column={value_index}; "
                                f"label={cell!r}"
                            ),
                        }

    visible = _visible_html_text(text)
    label_pattern = re.compile(
        r"(?:基金成立日期|基金成立日|成立日期|成立日|成立时间)"
        r"\s*[:：]?\s*(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{8})"
    )
    match = label_pattern.search(visible)
    if match:
        parsed = _html_date(match.group(1))
        if parsed is not None:
            return {
                "inception_date": parsed,
                "inception_evidence_locator": (
                    f"decoded_visible_text_offset={match.start()}; "
                    f"marker={match.group(0)!r}"
                ),
            }
    return None


def parse_html_nav_table(raw: bytes, observation: dict[str, Any]) -> dict[str, Any] | None:
    """Parse only a target route's explicit NAV table headers and date rows.

    This parser does not infer semantics from page text. It requires a local
    HTML table row containing recognized headers; observed bounds remain
    incomplete unless independent pagination/calendar evidence exists.
    """
    text = _decoded_body_text(raw)
    content_type = str(observation.get("content_type") or "").lower()
    if "html" not in content_type and "<table" not in text.lower():
        return None
    parser = _HTMLTableParser()
    try:
        parser.feed(text)
        parser.close()
    except (TypeError, ValueError):
        return None

    for table_index, rows in enumerate(parser.tables):
        for header_row_index, raw_header in enumerate(rows):
            header = [_html_cell(item) for item in raw_header]
            semantic_columns = {
                index: semantic
                for index, label in enumerate(header)
                if (semantic := field_semantic_for_label(label)) is not None
            }
            if not semantic_columns:
                continue
            date_column = next(
                (index for index, label in enumerate(header) if is_date_label(label)),
                None,
            )
            unit_column = next(
                (index for index, semantic in semantic_columns.items() if semantic == "unit_nav"),
                None,
            )
            acc_column = next(
                (index for index, semantic in semantic_columns.items() if semantic == "acc_nav"),
                None,
            )
            field_observations = [
                {
                    "semantic": semantic,
                    "raw_label": header[index],
                    "locator": (
                        f"html_table={table_index}; header_row={header_row_index}; "
                        f"column={index}; header={header[index]!r}"
                    ),
                }
                for index, semantic in semantic_columns.items()
            ]
            dates: list[str] = []
            nav_rows: list[dict[str, Any]] = []
            if date_column is not None:
                data_sources: list[tuple[int, int, list[str]]] = [
                    (table_index, row_index, row)
                    for row_index, row in enumerate(
                        rows[header_row_index + 1:],
                        start=header_row_index + 1,
                    )
                ]
                if not data_sources:
                    header_attrs = (
                        parser.table_attributes[table_index]
                        if table_index < len(parser.table_attributes)
                        else {}
                    )
                    header_id = header_attrs.get("id", "")
                    header_classes = set(header_attrs.get("class", "").split())
                    for companion_index, companion_rows in enumerate(parser.tables):
                        if companion_index == table_index:
                            continue
                        companion_attrs = (
                            parser.table_attributes[companion_index]
                            if companion_index < len(parser.table_attributes)
                            else {}
                        )
                        companion_id = companion_attrs.get("id", "")
                        companion_classes = set(companion_attrs.get("class", "").split())
                        paired_by_id = bool(
                            header_id and companion_id == f"{header_id}_1"
                        )
                        paired_by_class = (
                            "table-head" in header_classes
                            and "table-cont" in companion_classes
                        )
                        if not (paired_by_id or paired_by_class):
                            continue
                        data_sources.extend(
                            (companion_index, row_index, row)
                            for row_index, row in enumerate(companion_rows)
                        )
                        break
                for source_table_index, row_index, row in data_sources:
                    if date_column < len(row):
                        parsed_date = _html_date(_html_cell(row[date_column]))
                        if parsed_date is not None:
                            dates.append(parsed_date)
                            nav_row: dict[str, Any] = {
                                "date": parsed_date,
                                "raw_date": _html_cell(row[date_column]),
                                "row_locator": (
                                    f"html_table={source_table_index}; "
                                    f"header_table={table_index}; header_row={header_row_index}; "
                                    f"row={row_index}"
                                    if source_table_index != table_index
                                    else (
                                        f"html_table={table_index}; header_row={header_row_index}; "
                                        f"row={row_index}"
                                    )
                                ),
                            }
                            if unit_column is not None and unit_column < len(row):
                                nav_row["unit_nav"] = _html_cell(row[unit_column])
                            if acc_column is not None and acc_column < len(row):
                                nav_row["acc_nav"] = _html_cell(row[acc_column])
                            nav_rows.append(nav_row)
            duplicate_date_rows = len(dates) - len(set(dates))
            pagination = _html_pagination(text, observation)
            record: dict[str, Any] = {
                "format": "html_table",
                "parse_status": "PASS",
                "field_observations": field_observations,
                "html_table_locator": f"html_table={table_index}; header_row={header_row_index}",
                "nav_rows": nav_rows,
                "pagination": pagination,
                "page_count": pagination["total_pages"],
                "page_number": pagination["current_page"],
                "page_locator": pagination["page_locator"],
            }
            if dates:
                record["observed_coverage"] = {
                    "start": min(dates),
                    "end": max(dates),
                    "data_row_count": len(dates),
                    "date_rows": len(dates),
                    "duplicate_date_rows": duplicate_date_rows,
                    "completeness_status": "UNKNOWN",
                }
            return record
    return None


def _event_semantic_for_label(label: str) -> str | None:
    normalized = _html_cell(label)
    if "权益登记日" in normalized:
        return "dividend_record_date"
    if "分红发放日" in normalized:
        return "dividend_payment_date"
    if "每份分红" in normalized:
        return "dividend_amount_per_share"
    if normalized == "年份":
        return "dividend_year"
    return None


def parse_html_event_or_publication(
    raw: bytes,
    observation: dict[str, Any],
) -> dict[str, Any] | None:
    """Retain target-local event/publication rows without making absence claims."""

    scope = str(observation.get("scope") or "")
    if scope not in {"official_event_candidate", "official_publication_candidate"}:
        return None
    text = _decoded_body_text(raw)
    content_type = str(observation.get("content_type") or "").lower()
    if "html" not in content_type and "<html" not in text.lower():
        return None
    pagination = _html_pagination(text, observation)

    if scope == "official_event_candidate":
        parser = _HTMLTableParser()
        try:
            parser.feed(text)
            parser.close()
        except (TypeError, ValueError):
            return None
        header_info: tuple[int, int, dict[int, str], list[str]] | None = None
        for table_index, rows in enumerate(parser.tables):
            for row_index, row in enumerate(rows):
                header = [_html_cell(item) for item in row]
                semantic_columns = {
                    index: semantic
                    for index, label in enumerate(header)
                    if (semantic := _event_semantic_for_label(label)) is not None
                }
                if len(semantic_columns) >= 2:
                    header_info = (table_index, row_index, semantic_columns, header)
                    break
            if header_info is not None:
                break
        if header_info is None:
            return None
        table_index, header_row_index, semantic_columns, header = header_info
        event_field_observations = [
            {
                "semantic": semantic,
                "raw_label": header[index],
                "locator": (
                    f"html_table={table_index}; header_row={header_row_index}; "
                    f"column={index}; header={header[index]!r}"
                ),
            }
            for index, semantic in semantic_columns.items()
        ]
        event_rows: list[dict[str, Any]] = []
        for candidate_table_index, rows in enumerate(parser.tables):
            for row_index, row in enumerate(rows):
                if candidate_table_index == table_index and row_index == header_row_index:
                    continue
                cells = [_html_cell(item) for item in row]
                if len(cells) < len(header):
                    continue
                parsed_dates = {
                    semantic: _html_date(cells[index])
                    for index, semantic in semantic_columns.items()
                    if index < len(cells)
                    and semantic in {"dividend_record_date", "dividend_payment_date"}
                }
                if not any(value is not None for value in parsed_dates.values()):
                    continue
                event_row: dict[str, Any] = {
                    "row_locator": (
                        f"html_table={candidate_table_index}; "
                        f"header_table={table_index}; header_row={header_row_index}; row={row_index}"
                    ),
                }
                for index, semantic in semantic_columns.items():
                    if index >= len(cells):
                        continue
                    value = parsed_dates.get(semantic)
                    event_row[semantic] = value if value is not None else cells[index]
                    event_row[f"raw_{semantic}"] = cells[index]
                event_rows.append(event_row)
        return {
            "format": "html_event_table",
            "parse_status": "PASS",
            "event_type": "dividend",
            "event_field_observations": event_field_observations,
            "event_rows": event_rows,
            "event_observation_status": (
                "OBSERVED_EVENT_ROWS" if event_rows else "NO_EVENT_OBSERVED_IN_INTERFACE"
            ),
            "official_no_event_status": "UNKNOWN",
            "pagination": pagination,
        }

    publication_rows: list[dict[str, Any]] = []
    link_pattern = re.compile(
        r"(?is)<a\b(?P<attrs>[^>]*)\bhref\s*=\s*['\"](?P<href>[^'\"]+)['\"]"
        r"\s*>(?P<body>.*?)</a>"
    )
    for match in link_pattern.finditer(text):
        attrs = match.group("attrs")
        if not re.search(r"\btarget\s*=\s*['\"]_blank['\"]", attrs, re.IGNORECASE):
            continue
        title = _html_cell(_visible_html_text(match.group("body")))
        if not title:
            continue
        tail = text[match.end(): min(len(text), match.end() + 1400)]
        date_match = re.search(
            r"(?is)<div\b[^>]*\bclass\s*=\s*['\"][^'\"]*\bitem\b[^'\"]*['\"][^>]*>\s*"
            r"(\d{4}[-/.]\d{1,2}[-/.]\d{1,2})\s*</div>",
            tail,
        )
        publication_rows.append({
            "title": title,
            "published_date": _html_date(date_match.group(1)) if date_match else "UNKNOWN",
            "href": html.unescape(match.group("href")).strip(),
            "row_locator": f"decoded_html_offset={match.start()}; publication_link",
        })
    if not publication_rows:
        return None
    return {
        "format": "html_publication_list",
        "parse_status": "PASS",
        "publication_rows": publication_rows,
        "observed_publication_count": len(publication_rows),
        "publication_observation_status": "OBSERVED_PUBLICATIONS",
        "pagination": pagination,
    }


def parse_catalog_download(raw: bytes, observation: dict[str, Any]) -> dict[str, Any] | None:
    """Retain a successful catalog body for conservative local binding checks."""
    if observation.get("scope") != CATALOG_SCOPE:
        return None
    decoded = decode_body_bytes(raw)
    text = _decoded_body_text(decoded)
    if not text.strip():
        return None
    return {
        "format": "html_catalog",
        "parse_status": "PASS",
        "raw_catalog_text": text,
        "decoded_body_sha256": hashlib.sha256(decoded).hexdigest(),
        "field_observations": [],
    }


def _read_quoted_value(text: str, quote_index: int) -> str | None:
    quote = text[quote_index]
    chars: list[str] = []
    index = quote_index + 1
    while index < len(text):
        char = text[index]
        if char == "\\":
            if index + 1 >= len(text):
                return None
            chars.extend((char, text[index + 1]))
            index += 2
            continue
        if char == quote:
            raw = "".join(chars)
            try:
                return str(ast.literal_eval(quote + raw + quote))
            except (SyntaxError, ValueError):
                return html.unescape(raw)
        chars.append(char)
        index += 1
    return None


def _extract_catalog_string(fragment: str, keys: tuple[str, ...]) -> str | None:
    key_pattern = "|".join(re.escape(key) for key in keys)
    pattern = re.compile(
        rf"(?<![\w$])(?:['\"]?(?:{key_pattern})['\"]?)\s*:\s*(['\"])",
        re.IGNORECASE,
    )
    match = pattern.search(fragment)
    if not match:
        return None
    return _read_quoted_value(fragment, match.end() - 1)


def _visible_html_text(fragment: str) -> str:
    without_scripts = re.sub(
        r"(?is)<(?:script|style)\b.*?</(?:script|style)>", " ", fragment
    )
    without_tags = re.sub(r"(?is)<[^>]+>", " ", without_scripts)
    return re.sub(r"\s+", " ", html.unescape(without_tags)).strip()


def _html_name_candidates(fragment: str) -> list[str]:
    candidates: list[str] = []
    attr_pattern = re.compile(
        r"(?is)\b(?:data-name|data-fund-name|data-fundname|title)\s*=\s*(['\"])(.*?)\1"
    )
    candidates.extend(match.group(2).strip() for match in attr_pattern.finditer(fragment))
    element_pattern = re.compile(
        r"(?is)<(?:td|th|a|span|div|li)\b[^>]*>(.*?)</(?:td|th|a|span|div|li)>"
    )
    candidates.extend(
        _visible_html_text(match.group(0)) for match in element_pattern.finditer(fragment)
    )
    visible = _visible_html_text(fragment)
    if visible:
        candidates.append(visible)
    return list(dict.fromkeys(item for item in candidates if item))


def _balanced_fragment(text: str, start: int, opening: str = "{", closing: str = "}") -> str | None:
    if start < 0 or start >= len(text) or text[start] != opening:
        return None
    depth = 0
    quote: str | None = None
    index = start
    while index < len(text):
        char = text[index]
        if quote is not None:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
            index += 1
            continue
        if char in ("'", '"'):
            quote = char
        elif char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
        index += 1
    return None


def _json_value_for_keys(value: dict[str, Any], keys: tuple[str, ...]) -> Any | None:
    wanted = {key.casefold() for key in keys}
    for key, child in value.items():
        if str(key).casefold() in wanted:
            return child
    return None


def _iter_json_objects(
    value: Any,
    path: str = "$",
    key_hint: str | None = None,
) -> list[tuple[dict[str, Any], str, str | None]]:
    found: list[tuple[dict[str, Any], str, str | None]] = []
    if isinstance(value, dict):
        found.append((value, path, key_hint))
        for key, child in value.items():
            child_path = f"{path}[{str(key)!r}]"
            child_hint = str(key) if re.fullmatch(r"\d{6}", str(key)) else None
            found.extend(_iter_json_objects(child, child_path, child_hint))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(_iter_json_objects(child, f"{path}[{index}]"))
    return found


def _class_label_from_value(value: object) -> str | None:
    text = re.sub(r"\s+", "", str(value or ""))
    match = re.fullmatch(
        r"(?:人民币|美元(?:现汇|现钞)?)?([ABC]\d?)(?:类)?(?:人民币|美元(?:现汇|现钞)?)?(?:份额)?",
        text,
        re.IGNORECASE,
    )
    return match.group(1).upper() if match else None


def _catalog_class_observations(
    name: str,
    code: str,
    expected: str,
    class_values: list[object] | None = None,
    context: str = "",
) -> list[dict[str, Any]]:
    observations: list[dict[str, Any]] = []
    normalized_name = name.replace("（", "(").replace("）", ")")
    for source in (f"[{code}]{normalized_name}", context):
        if source:
            observations.extend(share_class_observations(source, code, expected))
    for value in class_values or []:
        label = _class_label_from_value(value)
        if label:
            observations.append({"label": label, "marker": str(value), "offset": 0})
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in observations:
        key = (str(item["label"]), str(item["marker"]))
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _catalog_binding_from_parts(
    *,
    payload_record: dict[str, Any],
    target: dict[str, Any],
    code: str,
    name: str,
    locator: str,
    binding_type: str,
    class_values: list[object] | None = None,
    class_context: str = "",
    manager_value: object | None = None,
) -> dict[str, Any] | None:
    expected_name = str(target.get("catalog_name") or "")
    expected_class = share_class_label(
        str(target.get("share_class_expected_from_catalog") or "UNKNOWN")
    )
    expected_manager = str(target.get("manager_legal_name_expected") or "UNKNOWN")
    observed_name = html.unescape(str(name or "")).strip()
    if code != str(target["fund_code"]) or not observed_name or not name_observed(observed_name, expected_name):
        return None
    class_observations = _catalog_class_observations(
        observed_name,
        code,
        expected_class,
        class_values,
        class_context,
    )
    labels = list(dict.fromkeys(
        str(item["label"])
        for item in class_observations
        if share_class_label(str(item["label"])) != "UNKNOWN"
    ))
    if expected_class != "UNKNOWN" and set(labels) != {expected_class}:
        return None
    if expected_class == "UNKNOWN" and len(labels) != 1:
        return None
    manager_text = str(manager_value or "").strip()
    manager_observed = bool(
        expected_manager != "UNKNOWN"
        and manager_text
        and compact(expected_manager) in compact(manager_text)
    )
    return {
        "binding_type": binding_type,
        "fund_code": code,
        "name": observed_name,
        "share_class": expected_class if expected_class != "UNKNOWN" else labels[0],
        "share_class_observed": "|".join(labels),
        "share_class_observed_labels": [str(item["marker"]) for item in class_observations],
        "share_class_evidence_locator": (
            locator + "; observed_class=" + ",".join(labels)
        ),
        "manager": manager_text if manager_observed else "UNKNOWN",
        "manager_observed_in_binding": manager_observed,
        "locator": locator,
        "route_id": payload_record.get("route_id", "UNKNOWN"),
        "final_url": payload_record.get("final_url", "UNKNOWN"),
        "raw_body_path": payload_record.get("raw_body_path", "UNKNOWN"),
        "raw_body_sha256": payload_record.get("raw_body_sha256", "UNKNOWN"),
    }


def _json_catalog_binding_observations(
    payload_record: dict[str, Any],
    target: dict[str, Any],
) -> list[dict[str, Any]]:
    payload = _json_payload(payload_record)
    if payload is None:
        return []
    results: list[dict[str, Any]] = []
    for value, path, key_hint in _iter_json_objects(payload):
        raw_code = _json_value_for_keys(value, CATALOG_CODE_KEYS)
        code = str(raw_code) if raw_code is not None else key_hint
        if code != str(target["fund_code"]):
            continue
        raw_name = _json_value_for_keys(value, CATALOG_NAME_KEYS)
        if not isinstance(raw_name, (str, int, float)):
            continue
        raw_class = _json_value_for_keys(value, CATALOG_CLASS_KEYS)
        raw_manager = _json_value_for_keys(value, CATALOG_MANAGER_KEYS)
        locator = f"json_path={path}; code={code!r}; observed_name={str(raw_name)!r}"
        binding = _catalog_binding_from_parts(
            payload_record=payload_record,
            target=target,
            code=code,
            name=str(raw_name),
            locator=locator,
            binding_type="official_catalog_local_json_object",
            class_values=[raw_class] if raw_class is not None else [],
            context=json.dumps(value, ensure_ascii=False, sort_keys=True),
            manager_value=raw_manager,
        )
        if binding is not None:
            results.append(binding)
    return results


def _enclosing_object_fragment(text: str, anchor: int) -> tuple[int, str] | None:
    window_start = max(0, anchor - 5000)
    starts = [match.start() for match in re.finditer(r"\{", text[window_start:anchor + 1])]
    for relative_start in reversed(starts):
        start = window_start + relative_start
        fragment = _balanced_fragment(text, start)
        if fragment is not None and start + len(fragment) > anchor:
            return start, fragment
    return None


def _catalog_text_fragments(text: str, code: str) -> list[tuple[str, int, str]]:
    fragments: list[tuple[str, int, str]] = []
    seen: set[tuple[str, int, int]] = set()

    def add(kind: str, start: int, fragment: str) -> None:
        key = (kind, start, len(fragment))
        if fragment and key not in seen:
            seen.add(key)
            fragments.append((kind, start, fragment))

    for pattern in (
        r"(?is)<tr\b[^>]*>.*?</tr>",
        r"(?is)<li\b[^>]*>.*?</li>",
    ):
        for match in re.finditer(pattern, text):
            if code_present(match.group(0), code):
                add("html_row", match.start(), match.group(0))

    key_pattern = re.compile(rf"(?<!\d)(?:['\"]){re.escape(code)}(?:['\"])\s*:\s*\{{")
    for match in key_pattern.finditer(text):
        start = text.find("{", match.start(), match.end())
        fragment = _balanced_fragment(text, start)
        if fragment is not None:
            add("js_code_keyed_object", match.start(), fragment)

    code_field_pattern = re.compile(
        rf"(?<![\w$])(?:['\"]?(?:{'|'.join(re.escape(key) for key in CATALOG_CODE_KEYS)})['\"]?)"
        rf"\s*:\s*['\"]{re.escape(code)}['\"]",
        re.IGNORECASE,
    )
    for match in code_field_pattern.finditer(text):
        enclosing = _enclosing_object_fragment(text, match.start())
        if enclosing is not None:
            add("json_or_js_object", enclosing[0], enclosing[1])
    return fragments


def _text_catalog_binding_observations(
    payload_record: dict[str, Any],
    target: dict[str, Any],
) -> list[dict[str, Any]]:
    text = payload_record.get("raw_catalog_text")
    if not isinstance(text, str):
        return []
    code = str(target["fund_code"])
    results: list[dict[str, Any]] = []
    for kind, offset, fragment in _catalog_text_fragments(text, code):
        raw_name = _extract_catalog_string(fragment, CATALOG_NAME_KEYS)
        if raw_name is None and kind == "html_row":
            expected_name = str(target.get("catalog_name") or "")
            raw_name = next(
                (
                    candidate
                    for candidate in _html_name_candidates(fragment)
                    if name_observed(candidate, expected_name)
                ),
                None,
            )
        if raw_name is None:
            continue
        raw_class = _extract_catalog_string(fragment, CATALOG_CLASS_KEYS)
        raw_manager = _extract_catalog_string(fragment, CATALOG_MANAGER_KEYS)
        if raw_manager is None and kind == "html_row":
            visible = _visible_html_text(fragment)
            expected_manager = str(target.get("manager_legal_name_expected") or "UNKNOWN")
            if expected_manager != "UNKNOWN" and compact(expected_manager) in compact(visible):
                raw_manager = expected_manager
        locator = (
            f"catalog_{kind}; decoded_body_text_offset={offset}; code={code!r}; "
            f"observed_name={raw_name!r}"
        )
        binding = _catalog_binding_from_parts(
            payload_record=payload_record,
            target=target,
            code=code,
            name=raw_name,
            locator=locator,
            binding_type=(
                "official_catalog_html_row" if kind == "html_row"
                else "official_catalog_local_object"
            ),
            class_values=[raw_class] if raw_class is not None else [],
            class_context=fragment,
            manager_value=raw_manager,
        )
        if binding is not None:
            results.append(binding)
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in results:
        key = (str(item["route_id"]), str(item["locator"]), str(item["name"]))
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _json_payload(payload_record: dict[str, Any]) -> Any | None:
    text = payload_record.get("raw_json_text")
    if not isinstance(text, str):
        return None
    try:
        return json.loads(text.lstrip("\ufeff"))
    except (TypeError, ValueError):
        return None


def _share_class_from_observed_name(name: str, code: str, expected: str) -> list[dict[str, Any]]:
    """Extract class markers from the official mapped name itself.

    The code/name mapping is the binding evidence. The catalog expectation is
    used only to prefer an exact observed class, never to manufacture one.
    """
    normalized = name.replace("（", "(").replace("）", ")")
    return share_class_observations(f"[{code}]{normalized}", code, expected)


def target_binding_observations(
    payload_record: dict[str, Any],
    target: dict[str, Any],
) -> list[dict[str, Any]]:
    """Find an explicit code -> official name/class mapping in JSON.

    This intentionally supports the known official search-catalog shape only.
    A URL query, a bare code key, or a manager-wide page is not promoted to a
    target binding. The manager field is left UNKNOWN unless the same mapped
    object contains it, so a separate manager footer cannot close identity.
    """
    if payload_record.get("parse_status") != "PASS":
        return []
    if payload_record.get("format") == "html_catalog":
        return _text_catalog_binding_observations(payload_record, target)
    payload = _json_payload(payload_record)
    if not isinstance(payload, dict):
        return []
    mapping = payload.get("searchFundKeyDataStr")
    if not isinstance(mapping, dict):
        return []

    code = str(target["fund_code"])
    expected_name = str(target.get("catalog_name") or "")
    expected_class = share_class_label(
        str(target.get("share_class_expected_from_catalog") or "UNKNOWN")
    )
    results: list[dict[str, Any]] = []
    for raw_key, raw_value in mapping.items():
        if str(raw_value) != code:
            continue
        key = str(raw_key)
        match = re.fullmatch(rf"\[{re.escape(code)}\](.+)", key)
        if not match:
            continue
        observed_name = match.group(1).strip()
        if not observed_name or not name_observed(observed_name, expected_name):
            continue
        class_observations = _share_class_from_observed_name(
            observed_name, code, expected_class
        )
        labels = list(dict.fromkeys(
            item["label"]
            for item in class_observations
            if share_class_label(str(item["label"])) != "UNKNOWN"
        ))
        if not labels:
            continue
        if expected_class != "UNKNOWN" and set(labels) != {expected_class}:
            continue
        locator = (
            "json_path=$['searchFundKeyDataStr']["
            f"{key!r}]; mapped_value={str(raw_value)!r}; observed_name={observed_name!r}"
        )
        results.append({
            "binding_type": "official_search_code_name_map",
            "fund_code": code,
            "name": observed_name,
            "share_class": expected_class if expected_class != "UNKNOWN" else labels[0],
            "share_class_observed": "|".join(labels),
            "share_class_observed_labels": [item["marker"] for item in class_observations],
            "share_class_evidence_locator": locator,
            "manager": "UNKNOWN",
            "manager_observed_in_binding": False,
            "locator": locator,
            "route_id": payload_record.get("route_id", "UNKNOWN"),
            "final_url": payload_record.get("final_url", "UNKNOWN"),
            "raw_body_path": payload_record.get("raw_body_path", "UNKNOWN"),
            "raw_body_sha256": payload_record.get("raw_body_sha256", "UNKNOWN"),
        })
    if results or payload_record.get("scope") != CATALOG_SCOPE:
        return results
    return _json_catalog_binding_observations(payload_record, target)


def _date_value(value: Any, *, allow_excel_serial: bool = False, date1904: bool = False) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    text = str(value).strip()
    for fmt in ("%Y%m%d", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    if allow_excel_serial:
        try:
            serial = float(text)
        except (TypeError, ValueError):
            return None
        if serial.is_integer() and 1 <= serial <= 100000:
            epoch = date(1904, 1, 1) if date1904 else date(1899, 12, 30)
            candidate = epoch + timedelta(days=int(serial))
            if 1900 <= candidate.year <= 2100:
                return candidate.isoformat()
    return None


def parse_xls_download(raw: bytes) -> dict[str, Any] | None:
    """Inspect an official BIFF/XLS download without rewriting its bytes."""
    if not raw.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return None
    record: dict[str, Any] = {
        "format": "xls",
        "parse_status": "UNKNOWN",
        "field_observations": [],
        "sheets": [],
        "nav_rows": [],
    }
    try:
        import xlrd
    except ImportError as exc:
        record.update({
            "parse_status": "PARSER_UNAVAILABLE",
            "parse_error": f"{type(exc).__name__}: xlrd is not installed",
        })
        return record
    try:
        workbook = xlrd.open_workbook(file_contents=raw, on_demand=True)
    except Exception as exc:  # parser errors are evidence gaps, not identity failures
        record.update({
            "parse_status": "XLS_PARSE_ERROR",
            "parse_error": f"{type(exc).__name__}: {exc}",
        })
        return record

    all_fields: list[dict[str, str]] = []
    sheets: list[dict[str, Any]] = []
    for sheet in workbook.sheets():
        header_row_index: int | None = None
        headers: list[str] = []
        for row_index in range(min(sheet.nrows, 20)):
            candidate = [str(value).strip() for value in sheet.row_values(row_index)]
            if any(field_semantic_for_label(value) or is_date_label(value) for value in candidate):
                header_row_index = row_index
                headers = candidate
                break
        sheet_record: dict[str, Any] = {
            "name": sheet.name,
            "rows": sheet.nrows,
            "columns": sheet.ncols,
            "header_row": header_row_index,
            "headers": headers,
            "field_observations": [],
            "nav_rows": [],
        }
        if header_row_index is None:
            sheets.append(sheet_record)
            continue

        date_column: int | None = None
        unit_column: int | None = None
        acc_column: int | None = None
        for column_index, label in enumerate(headers):
            semantic = field_semantic_for_label(label)
            if semantic:
                item = {
                    "semantic": semantic,
                    "raw_label": label,
                    "locator": f"sheet={sheet.name!r}; row={header_row_index}; column={column_index}; header={label!r}",
                }
                sheet_record["field_observations"].append(item)
                all_fields.append(item)
                if semantic == "unit_nav" and unit_column is None:
                    unit_column = column_index
                elif semantic == "acc_nav" and acc_column is None:
                    acc_column = column_index
            if is_date_label(label) and date_column is None:
                date_column = column_index

        dates: list[str] = []
        data_row_count = 0
        for row_index in range(header_row_index + 1, sheet.nrows):
            values = sheet.row_values(row_index)
            if any(str(value).strip() for value in values):
                data_row_count += 1
            if date_column is not None and date_column < len(values):
                parsed = _date_value(values[date_column], allow_excel_serial=True)
                if parsed:
                    dates.append(parsed)
                    nav_row: dict[str, Any] = {
                        "date": parsed,
                        "raw_date": str(values[date_column]).strip(),
                        "row_locator": f"sheet={sheet.name!r}; row={row_index}",
                    }
                    if unit_column is not None and unit_column < len(values):
                        nav_row["unit_nav"] = str(values[unit_column]).strip()
                    if acc_column is not None and acc_column < len(values):
                        nav_row["acc_nav"] = str(values[acc_column]).strip()
                    sheet_record["nav_rows"].append(nav_row)
        sheet_record.update({
            "data_row_count": data_row_count,
            "date_column": date_column,
            "date_rows": len(dates),
            "observed_start": min(dates) if dates else "UNKNOWN",
            "observed_end": max(dates) if dates else "UNKNOWN",
            "first_observed_date": dates[0] if dates else "UNKNOWN",
            "last_observed_date": dates[-1] if dates else "UNKNOWN",
            "duplicate_date_rows": len(dates) - len(set(dates)),
        })
        sheets.append(sheet_record)

    observed = [
        sheet for sheet in sheets
        if sheet.get("observed_start") not in (None, "UNKNOWN")
    ]
    record.update({
        "parse_status": "PASS",
        "sheets": sheets,
        "field_observations": all_fields,
        "nav_rows": [
            row
            for sheet in sheets
            for row in sheet.get("nav_rows", [])
        ],
        "observed_coverage": {
            "start": min(sheet["observed_start"] for sheet in observed) if observed else "UNKNOWN",
            "end": max(sheet["observed_end"] for sheet in observed) if observed else "UNKNOWN",
            "data_row_count": sum(int(sheet.get("data_row_count", 0)) for sheet in sheets),
            "date_rows": sum(int(sheet.get("date_rows", 0)) for sheet in sheets),
            "duplicate_date_rows": sum(int(sheet.get("duplicate_date_rows", 0)) for sheet in sheets),
            "completeness_status": "UNKNOWN",
        },
    })
    return record


_XLSX_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_XLSX_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_XLSX_PACKAGE_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _xlsx_tag(local_name: str) -> str:
    return f"{{{_XLSX_MAIN_NS}}}{local_name}"


def _xlsx_cell_column(reference: str | None) -> int | None:
    if not reference:
        return None
    match = re.match(r"([A-Za-z]+)", reference)
    if not match:
        return None
    column = 0
    for char in match.group(1).upper():
        column = column * 26 + ord(char) - ord("A") + 1
    return column - 1


def _xlsx_dimension_bounds(reference: str | None) -> tuple[int, int]:
    if not reference:
        return 0, 0
    match = re.fullmatch(
        r"([A-Za-z]+)(\d+)(?::([A-Za-z]+)(\d+))?", reference.strip()
    )
    if not match:
        return 0, 0
    end_column = _xlsx_cell_column(match.group(3) or match.group(1))
    end_row = int(match.group(4) or match.group(2))
    return end_row, (end_column + 1) if end_column is not None else 0


def _xlsx_text_nodes(element: ET.Element) -> str:
    return "".join(
        node.text or ""
        for node in element.iter(_xlsx_tag("t"))
    )


def _xlsx_shared_strings(root: ET.Element) -> list[str]:
    return [_xlsx_text_nodes(item) for item in root.findall(_xlsx_tag("si"))]


def _xlsx_cell_value(cell: ET.Element, shared_strings: list[str]) -> str:
    value_node = cell.find(_xlsx_tag("v"))
    raw_value = value_node.text if value_node is not None and value_node.text is not None else ""
    cell_type = cell.get("t", "")
    if cell_type == "s":
        try:
            return shared_strings[int(raw_value)]
        except (IndexError, ValueError):
            return raw_value
    if cell_type == "inlineStr":
        inline = cell.find(_xlsx_tag("is"))
        return _xlsx_text_nodes(inline) if inline is not None else ""
    if cell_type == "b":
        return "TRUE" if raw_value == "1" else "FALSE"
    return raw_value


def _xlsx_sheet_rows(
    root: ET.Element,
    shared_strings: list[str],
) -> tuple[list[dict[str, Any]], int, int, str]:
    dimension = root.find(_xlsx_tag("dimension"))
    dimension_ref = dimension.get("ref", "") if dimension is not None else ""
    dimension_rows, dimension_columns = _xlsx_dimension_bounds(dimension_ref)
    rows: list[dict[str, Any]] = []
    max_row = dimension_rows
    max_column = dimension_columns
    for ordinal, row in enumerate(root.findall(f".//{_xlsx_tag('row')}"), start=1):
        try:
            row_number = int(row.get("r") or ordinal)
        except ValueError:
            row_number = ordinal
        cells: dict[int, str] = {}
        next_column = 0
        for cell in row.findall(_xlsx_tag("c")):
            column = _xlsx_cell_column(cell.get("r"))
            if column is None:
                column = next_column
            cells[column] = _xlsx_cell_value(cell, shared_strings)
            next_column = column + 1
        if cells:
            max_column = max(max_column, max(cells) + 1)
        max_row = max(max_row, row_number)
        rows.append({
            "row_number": row_number,
            "values": [cells.get(index, "") for index in range(max(cells) + 1)] if cells else [],
        })
    return rows, max_row, max_column, dimension_ref


def _xlsx_sheet_path(rel_target: str) -> str:
    target = rel_target.replace("\\", "/")
    if target.startswith("/"):
        return target.lstrip("/")
    return posixpath.normpath(posixpath.join("xl", target))


def _xlsx_audit_sheet(
    sheet_root: ET.Element,
    sheet_name: str,
    shared_strings: list[str],
    date1904: bool,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    rows, row_count, column_count, dimension_ref = _xlsx_sheet_rows(
        sheet_root, shared_strings
    )
    header_row_index: int | None = None
    headers: list[str] = []
    for row in rows[:20]:
        candidate = [str(value).strip() for value in row["values"]]
        if any(field_semantic_for_label(value) or is_date_label(value) for value in candidate):
            header_row_index = int(row["row_number"]) - 1
            headers = candidate
            break

    sheet_record: dict[str, Any] = {
        "name": sheet_name,
        "rows": row_count,
        "columns": column_count,
        "dimension": dimension_ref or "UNKNOWN",
        "header_row": header_row_index,
        "headers": headers,
        "field_observations": [],
        "nav_rows": [],
    }
    if header_row_index is None:
        return sheet_record, []

    date_column: int | None = None
    unit_column: int | None = None
    acc_column: int | None = None
    all_fields: list[dict[str, str]] = []
    for column_index, label in enumerate(headers):
        semantic = field_semantic_for_label(label)
        if semantic:
            item = {
                "semantic": semantic,
                "raw_label": label,
                "locator": (
                    f"sheet={sheet_name!r}; row={header_row_index}; "
                    f"column={column_index}; header={label!r}"
                ),
            }
            sheet_record["field_observations"].append(item)
            all_fields.append(item)
            if semantic == "unit_nav" and unit_column is None:
                unit_column = column_index
            elif semantic == "acc_nav" and acc_column is None:
                acc_column = column_index
        if is_date_label(label) and date_column is None:
            date_column = column_index

    dates: list[str] = []
    data_row_count = 0
    header_row_number = header_row_index + 1
    for row in rows:
        if int(row["row_number"]) <= header_row_number:
            continue
        values = row["values"]
        if any(str(value).strip() for value in values):
            data_row_count += 1
        if date_column is not None and date_column < len(values):
            parsed = _date_value(
                values[date_column],
                allow_excel_serial=True,
                date1904=date1904,
            )
            if parsed:
                dates.append(parsed)
                nav_row: dict[str, Any] = {
                    "date": parsed,
                    "raw_date": str(values[date_column]).strip(),
                    "row_locator": (
                        f"sheet={sheet_name!r}; row={row['row_number']}"
                    ),
                }
                if unit_column is not None and unit_column < len(values):
                    nav_row["unit_nav"] = str(values[unit_column]).strip()
                if acc_column is not None and acc_column < len(values):
                    nav_row["acc_nav"] = str(values[acc_column]).strip()
                sheet_record["nav_rows"].append(nav_row)
    sheet_record.update({
        "data_row_count": data_row_count,
        "date_column": date_column,
        "date_rows": len(dates),
        "observed_start": min(dates) if dates else "UNKNOWN",
        "observed_end": max(dates) if dates else "UNKNOWN",
        "first_observed_date": dates[0] if dates else "UNKNOWN",
        "last_observed_date": dates[-1] if dates else "UNKNOWN",
        "duplicate_date_rows": len(dates) - len(set(dates)),
    })
    return sheet_record, all_fields


def parse_xlsx_download(raw: bytes) -> dict[str, Any] | None:
    """Inspect an official OOXML/XLSX download without rewriting its bytes."""
    if raw[:2] != b"PK":
        return None
    record: dict[str, Any] = {
        "format": "xlsx",
        "parse_status": "UNKNOWN",
        "field_observations": [],
        "sheets": [],
        "nav_rows": [],
    }
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = set(archive.namelist())
            if "xl/workbook.xml" not in names:
                raise ValueError("OOXML workbook.xml is missing")
            workbook_root = ET.fromstring(archive.read("xl/workbook.xml"))
            workbook_pr = workbook_root.find(_xlsx_tag("workbookPr"))
            date1904 = bool(
                workbook_pr is not None
                and workbook_pr.get("date1904", "false").lower() in {"1", "true"}
            )
            shared_strings = []
            if "xl/sharedStrings.xml" in names:
                shared_strings = _xlsx_shared_strings(
                    ET.fromstring(archive.read("xl/sharedStrings.xml"))
                )

            relationships: dict[str, str] = {}
            rels_name = "xl/_rels/workbook.xml.rels"
            if rels_name in names:
                rels_root = ET.fromstring(archive.read(rels_name))
                for relation in rels_root.findall(
                    f"{{{_XLSX_PACKAGE_REL_NS}}}Relationship"
                ):
                    relation_id = relation.get("Id")
                    target = relation.get("Target")
                    if relation_id and target:
                        relationships[relation_id] = _xlsx_sheet_path(target)

            sheets: list[dict[str, Any]] = []
            all_fields: list[dict[str, str]] = []
            sheet_nodes = workbook_root.findall(_xlsx_tag("sheets") + "/" + _xlsx_tag("sheet"))
            for index, sheet in enumerate(sheet_nodes, start=1):
                relation_id = sheet.get(f"{{{_XLSX_REL_NS}}}id")
                sheet_path = relationships.get(
                    relation_id or "", f"xl/worksheets/sheet{index}.xml"
                )
                if sheet_path not in names:
                    raise ValueError(f"worksheet body is missing: {sheet_path}")
                sheet_record, fields = _xlsx_audit_sheet(
                    ET.fromstring(archive.read(sheet_path)),
                    sheet.get("name", f"sheet{index}"),
                    shared_strings,
                    date1904,
                )
                sheets.append(sheet_record)
                all_fields.extend(fields)
                record["nav_rows"].extend(sheet_record.get("nav_rows", []))

            observed = [
                sheet for sheet in sheets
                if sheet.get("observed_start") not in (None, "UNKNOWN")
            ]
            record.update({
                "parse_status": "PASS",
                "workbook_date1904": date1904,
                "sheets": sheets,
                "field_observations": all_fields,
                "observed_coverage": {
                    "start": min(sheet["observed_start"] for sheet in observed) if observed else "UNKNOWN",
                    "end": max(sheet["observed_end"] for sheet in observed) if observed else "UNKNOWN",
                    "data_row_count": sum(int(sheet.get("data_row_count", 0)) for sheet in sheets),
                    "date_rows": sum(int(sheet.get("date_rows", 0)) for sheet in sheets),
                    "duplicate_date_rows": sum(int(sheet.get("duplicate_date_rows", 0)) for sheet in sheets),
                    "completeness_status": "UNKNOWN",
                },
            })
    except (OSError, KeyError, ValueError, ET.ParseError, zipfile.BadZipFile) as exc:
        record.update({
            "parse_status": "XLSX_PARSE_ERROR",
            "parse_error": f"{type(exc).__name__}: {exc}",
        })
    return record


def inspect_structured_observation(root: Path, observation: dict[str, Any]) -> dict[str, Any] | None:
    if not observation.get("body_path"):
        return None
    raw = load_raw_body(root, observation)
    payload = parse_efunds_history_script(raw, observation)
    if payload is None:
        payload = parse_json_download(raw, observation)
    if payload is None:
        payload = parse_xls_download(decode_body_bytes(raw))
    if payload is None:
        payload = parse_xlsx_download(decode_body_bytes(raw))
    if payload is None:
        payload = parse_html_nav_table(raw, observation)
    if payload is None:
        payload = parse_html_event_or_publication(raw, observation)
    if payload is None and observation.get("scope") == CATALOG_SCOPE:
        payload = parse_catalog_download(raw, observation)
    if payload is None:
        return None
    return {
        "route_id": observation.get("route_id"),
        "fund_code": observation.get("fund_code"),
        "scope": observation.get("scope"),
        "request_url": observation.get("request_url", "UNKNOWN"),
        "final_url": observation.get("final_url", observation.get("request_url", "UNKNOWN")),
        "final_host": observation.get("final_host", "UNKNOWN"),
        "http_status": observation.get("http_status", "UNKNOWN"),
        "retrieved_at": observation.get("retrieved_at", "UNKNOWN"),
        "content_type": observation.get("content_type", "UNKNOWN"),
        "content_encoding": observation.get("content_encoding", ""),
        "raw_body_path": observation.get("body_path", "UNKNOWN"),
        "raw_body_sha256": observation.get("body_sha256", "UNKNOWN"),
        **payload,
    }


def payload_record_for_output(payload: dict[str, Any]) -> dict[str, Any]:
    """Avoid duplicating large HTML catalog bodies in the derived index."""
    output = dict(payload)
    if "raw_catalog_text" in output:
        del output["raw_catalog_text"]
        output["catalog_text_retained_in_raw_body"] = True
    return output


def first_observation(
    observations: list[dict[str, Any]],
    target: dict[str, Any],
    route_lookup: dict[str, dict[str, Any]],
    root: Path,
) -> tuple[dict[str, Any] | None, str]:
    direct = [
        item for item in observations
        if item.get("fund_code") == target["fund_code"]
        and item.get("scope") == "fund_detail_candidate"
        and item.get("status") == "PASS"
    ]
    if direct:
        def score(item: dict[str, Any]) -> tuple[int, int, str]:
            body_path = item.get("body_path")
            if not body_path:
                return (0, 0, str(item.get("route_id") or ""))
            try:
                text = load_body(root, item)
            except (OSError, KeyError, UnicodeError):
                return (0, 0, str(item.get("route_id") or ""))
            code = str(target.get("fund_code") or "")
            manager = str(target.get("manager_legal_name_expected") or "")
            expected_class = share_class_label(
                str(target.get("share_class_expected_from_catalog") or "UNKNOWN")
            )
            observed_classes = {
                str(found.get("label") or "")
                for found in share_class_observations(text, code, expected_class)
            }
            markers = sum((
                code_present(text, code),
                name_observed(text, str(target.get("catalog_name") or "")),
                bool(manager) and compact(manager) in compact(text),
                expected_class != "UNKNOWN" and expected_class in observed_classes,
            ))
            inception = extract_official_inception_date(raw=load_raw_body(root, item), observation=item)
            return (markers, int(inception is not None), str(item.get("route_id") or ""))

        return max(direct, key=score), "fund_detail_candidate"
    homepage = route_lookup.get(f"{target['manager_key']}-homepage")
    if homepage and homepage.get("status") == "PASS":
        return homepage, "manager_discovery_only"
    return None, "no_observation"


def manager_evidence_observation(
    root: Path,
    route_lookup: dict[str, dict[str, Any]],
    target: dict[str, Any],
) -> dict[str, Any] | None:
    """Return separate official manager evidence when its legal name is visible."""
    homepage = route_lookup.get(f"{target['manager_key']}-homepage")
    if not homepage or homepage.get("status") != "PASS" or not homepage.get("body_path"):
        return None
    text = load_body(root, homepage)
    manager = str(target.get("manager_legal_name_expected") or "")
    if not manager or compact(manager) not in compact(text):
        return None
    return {
        "route_id": homepage.get("route_id", "UNKNOWN"),
        "final_url": homepage.get("final_url", homepage.get("request_url", "UNKNOWN")),
        "body_sha256": homepage.get("body_sha256", "UNKNOWN"),
        "locator": marker_locator(text, manager),
        "manager": manager,
    }


def sha256_path(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--overwrite", action="store_true", help="replace only previously generated files in the output directory")
    args = parser.parse_args()
    output_dir = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    records_path = output_dir / "official_records.json"
    as_of_path = output_dir / "as_of_records.json"
    gap_path = output_dir / "evidence_gap_log.md"
    payload_path = output_dir / "official_payload_records.json"
    for path in (records_path, as_of_path, gap_path, payload_path):
        if path.exists() and not args.overwrite:
            raise SystemExit(f"refusing to overwrite existing evidence artifact: {path}")

    input_root = args.manifest.parent
    root = input_root  # frozen body reads below remain bound to the input round
    # Hashes belong to the output round, not to the input manifest's round.
    # This matters when a frozen round is re-assembled into a new temp root.
    output_root = output_dir.parent
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    index = json.loads(args.index.read_text(encoding="utf-8"))
    observations = index.get("observations", [])
    route_lookup = {item["route_id"]: item for item in observations}
    discovery_payloads: list[dict[str, Any]] = []
    catalog_payloads: list[dict[str, Any]] = []
    for candidate in observations:
        if candidate.get("status") != "PASS":
            continue
        is_json_discovery = (
            candidate.get("scope") in JSON_DISCOVERY_SCOPES
            and "json" in str(candidate.get("content_type") or "").lower()
        )
        is_catalog = candidate.get("scope") == CATALOG_SCOPE
        if not (is_json_discovery or is_catalog):
            continue
        payload = inspect_structured_observation(root, candidate)
        if payload is not None:
            (catalog_payloads if is_catalog else discovery_payloads).append(payload)

    target_bindings_by_code: dict[str, list[dict[str, Any]]] = {
        str(target["fund_code"]): [] for target in manifest["targets"]
    }
    for payload in [*discovery_payloads, *catalog_payloads]:
        for target in manifest["targets"]:
            target_bindings_by_code[str(target["fund_code"])].extend(
                target_binding_observations(payload, target)
            )
    structured_by_code = {
        str(target_code): [
            item for item in observations
            if str(item.get("fund_code") or "") == str(target_code)
            and item.get("scope") in STRUCTURED_SCOPES
            and item.get("status") == "PASS"
        ]
        for target_code in (item["fund_code"] for item in manifest["targets"])
    }

    records: list[dict[str, Any]] = []
    as_of_records: list[dict[str, Any]] = []
    payload_records: list[dict[str, Any]] = [*discovery_payloads, *catalog_payloads]
    gap_lines = [
        "# Evidence Gap Log",
        "",
        f"Manifest: `{args.manifest}`",
        f"Observation index: `{args.index}`",
        "",
        "This round records observations only; no source approval or Gate change is implied.",
        "",
    ]

    for target in manifest["targets"]:
        observation, evidence_scope = first_observation(
            observations, target, route_lookup, root
        )
        target_payloads: list[dict[str, Any]] = []
        for candidate in structured_by_code.get(target["fund_code"], []):
            payload = inspect_structured_observation(root, candidate)
            if payload is not None:
                target_payloads.append(payload)
                payload_records.append(payload)
        base = {
            "fund_code": target["fund_code"],
            "source_type": "official_manager",
            "name": "UNKNOWN",
            "share_class": "UNKNOWN",
            "share_class_expected_from_catalog": target.get("share_class_expected_from_catalog", "UNKNOWN"),
            "share_class_observed": "UNKNOWN",
            "share_class_observed_labels": [],
            "share_class_evidence_locator": "UNKNOWN",
            "manager": "UNKNOWN",
            "official_url": "UNKNOWN",
            "official_nav_fields": {
                "raw_labels": [],
                "unit_nav": "UNKNOWN",
                "acc_nav": "UNKNOWN",
                "adjusted_nav": "UNKNOWN",
            },
            "first_visible_datetime": "UNKNOWN",
            "revision_policy": "UNKNOWN",
            "inception_date": "UNKNOWN",
            "inception_evidence_locator": "UNKNOWN",
            "coverage": {
                "start": "UNKNOWN",
                "end": "UNKNOWN",
                "calendar": "UNKNOWN",
                "events": "UNKNOWN",
                "evidence_locator": "UNKNOWN",
            },
            "license_status": "UNKNOWN",
            "license_evidence_locator": "UNKNOWN",
            "evidence_locator": "UNKNOWN",
            "retrieved_at": "UNKNOWN",
            "artifact_sha256": "UNKNOWN",
            "evidence_scope": evidence_scope,
            "official_payload_observation_ids": [item["route_id"] for item in target_payloads],
            "official_payload_refs": [
                {
                    "route_id": item["route_id"],
                    "format": item.get("format", "UNKNOWN"),
                    "parse_status": item.get("parse_status", "UNKNOWN"),
                    "final_url": item.get("final_url", "UNKNOWN"),
                    "raw_body_path": item.get("raw_body_path", "UNKNOWN"),
                    "raw_body_sha256": item.get("raw_body_sha256", "UNKNOWN"),
                }
                for item in target_payloads
            ],
            "identity_observation_ids": [],
            "identity_artifact_sha256": [],
            "identity_evidence_locator": "UNKNOWN",
            "identity_components": {
                "code": "UNKNOWN",
                "name": "UNKNOWN",
                "share_class": "UNKNOWN",
                "manager": "UNKNOWN",
                "target_binding": "UNKNOWN",
            },
            "manager_observation_ids": [],
            "manager_evidence_locator": "UNKNOWN",
            "field_semantics_observation_ids": [],
            "field_semantics_artifact_sha256": [],
            "observed_coverage": {
                "start": "UNKNOWN",
                "end": "UNKNOWN",
                "data_row_count": 0,
                "date_rows": 0,
                "duplicate_date_rows": 0,
                "completeness_status": "UNKNOWN",
            },
            "claim_status": {claim: "UNKNOWN" for claim in CLAIMS},
            "claim_gap_assessment": {},
            "source_observation_ids": [],
            "notes": [],
        }
        identity_field_observations: list[dict[str, str]] = []
        target_bindings = target_bindings_by_code.get(str(target["fund_code"]), [])
        if target_bindings:
            binding = target_bindings[0]
            binding_ids = list(dict.fromkeys(
                item["route_id"] for item in target_bindings
                if item.get("route_id") not in (None, "UNKNOWN")
            ))
            binding_hashes = list(dict.fromkeys(
                item["raw_body_sha256"] for item in target_bindings
                if item.get("raw_body_sha256") not in (None, "UNKNOWN")
            ))
            base.update({
                "name": binding["name"],
                "share_class": binding["share_class"],
                "share_class_observed": binding["share_class_observed"],
                "share_class_observed_labels": binding["share_class_observed_labels"],
                "share_class_evidence_locator": binding["share_class_evidence_locator"],
                "manager": binding.get("manager", "UNKNOWN"),
                "official_url": binding["final_url"],
                "artifact_sha256": binding["raw_body_sha256"],
                "identity_observation_ids": binding_ids,
                "identity_artifact_sha256": binding_hashes,
                "identity_evidence_locator": binding["locator"],
                "identity_components": {
                    "code": "PASS",
                    "name": "PASS",
                    "share_class": "PASS",
                    "manager": "PASS" if binding.get("manager_observed_in_binding") else "UNKNOWN",
                    "target_binding": "PARTIAL" if not binding.get("manager_observed_in_binding") else "PASS",
                },
            })
            if binding.get("manager_observed_in_binding"):
                base["claim_status"]["identity"] = "PASS"
            base["source_observation_ids"].extend(binding_ids)
            binding_kind = str(binding.get("binding_type") or "official mapping")
            base["notes"].append(
                f"{binding_kind} observed for code/name/share class"
            )

        manager_evidence = manager_evidence_observation(root, route_lookup, target)
        if manager_evidence:
            base["manager_observation_ids"] = [manager_evidence["route_id"]]
            base["manager_evidence_locator"] = manager_evidence["locator"]
            base["source_observation_ids"].append(manager_evidence["route_id"])
            base["source_observation_ids"] = list(dict.fromkeys(base["source_observation_ids"]))
            if target_bindings and base["identity_components"]["target_binding"] != "PASS":
                base["notes"].append(
                    "manager legal name is observed on the official manager page, but not in the same target mapping object; strict identity remains UNKNOWN"
                )
        elif target_bindings and base["identity_components"]["target_binding"] != "PASS":
            base["notes"].append(
                "target mapping does not contain the official manager name; strict identity remains UNKNOWN"
            )

        if observation is None:
            base["notes"].append("no successful official observation for this manager or fund")
        else:
            text = load_body(root, observation)
            code = target["fund_code"]
            expected_name = target["catalog_name"]
            expected_manager = target["manager_legal_name_expected"]
            expected_share_class = share_class_label(
                str(target.get("share_class_expected_from_catalog") or "UNKNOWN")
            )
            code_ok = code_present(text, code)
            name_ok = name_observed(text, expected_name)
            manager_ok = compact(expected_manager) in compact(text)
            share_observations = share_class_observations(text, code, expected_share_class)
            share_labels = list(dict.fromkeys(
                item["label"]
                for item in share_observations
                if share_class_label(str(item["label"])) != "UNKNOWN"
            ))
            share_class_ok = bool(share_labels) and (
                set(share_labels) == {expected_share_class}
                if expected_share_class != "UNKNOWN"
                else len(share_labels) == 1
            )
            labels = [marker for marker in FIELD_MARKERS if marker in text]
            is_fund_detail = evidence_scope == "fund_detail_candidate"
            base.update({
                "retrieved_at": observation.get("retrieved_at", "UNKNOWN"),
                "source_observation_ids": list(dict.fromkeys(
                    base["source_observation_ids"] + [observation.get("route_id")]
                )),
                "observed_markers": labels,
            })
            if observation.get("scope") == "fund_detail_candidate" and observation.get("body_path"):
                inception = extract_official_inception_date(
                    load_raw_body(root, observation), observation
                )
                if inception is not None:
                    base.update(inception)
            if not target_bindings:
                base.update({
                    "official_url": observation.get("final_url", observation.get("request_url", "UNKNOWN")),
                    "artifact_sha256": observation.get("body_sha256", "UNKNOWN"),
                    "share_class_observed": "|".join(share_labels) if share_labels else "UNKNOWN",
                    "share_class_observed_labels": [item["marker"] for item in share_observations],
                    "share_class_evidence_locator": "; ".join(
                        f"decoded_body_text_offset={item['offset']}; marker={item['marker']!r}"
                        for item in share_observations
                    ) or "UNKNOWN",
                })
            if is_fund_detail and code_ok and name_ok and manager_ok and share_class_ok:
                base["name"] = expected_name
                base["share_class"] = expected_share_class if expected_share_class != "UNKNOWN" else share_labels[0]
                base["manager"] = expected_manager
                base["claim_status"]["identity"] = "PASS"
                base["identity_components"] = {
                    "code": "PASS",
                    "name": "PASS",
                    "share_class": "PASS",
                    "manager": "PASS",
                    "target_binding": "PASS",
                }
                base["identity_observation_ids"] = list(dict.fromkeys(
                    base["identity_observation_ids"] + [observation.get("route_id")]
                ))
                if observation.get("body_sha256") not in (None, "UNKNOWN"):
                    base["identity_artifact_sha256"] = list(dict.fromkeys(
                        base["identity_artifact_sha256"] + [observation["body_sha256"]]
                    ))
                base["identity_evidence_locator"] = "; ".join(
                    item for item in (
                        marker_locator(text, code),
                        marker_locator(text, expected_manager),
                        "; ".join(
                            f"decoded_body_text_offset={item['offset']}; marker={item['marker']!r}"
                            for item in share_observations
                        ),
                    ) if item and item != "UNKNOWN"
                ) or "UNKNOWN"
            elif target_bindings:
                if target_bindings[0].get("manager_observed_in_binding"):
                    base["manager"] = expected_manager
                    base["claim_status"]["identity"] = "PASS"
                    base["identity_components"]["manager"] = "PASS"
                    base["identity_components"]["target_binding"] = "PASS"
            else:
                missing = [
                    label for label, ok in (
                        ("code", code_ok),
                        ("name", name_ok),
                        ("share_class", share_class_ok),
                        ("manager", manager_ok),
                    ) if not ok
                ]
                base["notes"].append(
                    ("manager discovery only" if not is_fund_detail else "identity markers incomplete")
                    + ": missing " + ", ".join(missing or ["fund-detail scope"])
                )
                if expected_share_class != "UNKNOWN" and share_labels and expected_share_class not in share_labels:
                    base["notes"].append(
                        f"official share class mismatch: expected {expected_share_class}, observed {share_labels}"
                    )
                elif expected_share_class != "UNKNOWN" and len(set(share_labels)) > 1:
                    base["notes"].append(
                        f"official share class markers are ambiguous: expected {expected_share_class}, observed {share_labels}"
                    )

            for label in labels:
                semantic = field_semantic_for_label(label)
                if semantic:
                    identity_field_observations.append({
                        "semantic": semantic,
                        "raw_label": label,
                        "locator": marker_locator(text, label),
                        "route_id": str(observation.get("route_id")),
                    })

        payload_field_observations = [
            {
                **item,
                "route_id": payload["route_id"],
            }
            for payload in target_payloads
            for item in payload.get("field_observations", [])
        ]
        field_observations = identity_field_observations + payload_field_observations
        field_labels = list(dict.fromkeys(item["raw_label"] for item in field_observations))
        field_locators = list(dict.fromkeys(item["locator"] for item in field_observations))
        unit_field_observations = [
            item for item in field_observations if item["semantic"] == "unit_nav"
        ]
        for item in field_observations:
            base["official_nav_fields"][item["semantic"]] = item["semantic"]
        base["official_nav_fields"]["raw_labels"] = field_labels
        base["field_semantics_observation_ids"] = list(dict.fromkeys(
            item["route_id"] for item in field_observations
        ))
        base["field_semantics_artifact_sha256"] = list(dict.fromkeys(
            payload["raw_body_sha256"]
            for payload in target_payloads
            if payload.get("raw_body_sha256") not in (None, "UNKNOWN")
        ))
        if unit_field_observations:
            base["claim_status"]["field_semantics"] = "PASS"
            base["evidence_locator"] = "; ".join(field_locators)
        else:
            base["notes"].append(
                "strict unit NAV field semantics not established by an explicit official field label"
            )

        observed_coverages = [
            payload.get("observed_coverage", {})
            for payload in target_payloads
            if payload.get("observed_coverage")
        ]
        known_starts = [item["start"] for item in observed_coverages if item.get("start") not in (None, "UNKNOWN")]
        known_ends = [item["end"] for item in observed_coverages if item.get("end") not in (None, "UNKNOWN")]
        if known_starts or known_ends:
            base["observed_coverage"] = {
                "start": min(known_starts) if known_starts else "UNKNOWN",
                "end": max(known_ends) if known_ends else "UNKNOWN",
                "data_row_count": sum(int(item.get("data_row_count", 0)) for item in observed_coverages),
                "date_rows": sum(int(item.get("date_rows", 0)) for item in observed_coverages),
                "duplicate_date_rows": sum(int(item.get("duplicate_date_rows", 0)) for item in observed_coverages),
                "completeness_status": "UNKNOWN",
            }
            base["notes"].append(
                "observed download interval is recorded, but pagination/completeness/event coverage is not established"
            )
        for payload in target_payloads:
            if payload.get("parse_status") != "PASS":
                base["notes"].append(
                    f"structured payload {payload['route_id']} was not parsed: {payload.get('parse_status', 'UNKNOWN')}"
                )
        base["notes"].append("first-visible/publication, revision, coverage, event, and license evidence not captured in this round")
        base["claim_gap_assessment"] = claim_gap_assessment(
            claim_status=base["claim_status"],
            record=base,
            target=target,
            observations=observations,
            manifest=manifest,
        )

        records.append(base)
        checks = []
        as_of_records.append({
            "fund_code": target["fund_code"],
            "status": "UNKNOWN",
            "checks": checks,
            "first_visible_datetime": "UNKNOWN",
            "revision_policy": "UNKNOWN",
            "source_observation_ids": base["source_observation_ids"] + base["official_payload_observation_ids"],
            "notes": "Fetch time is not publication time; no official as-of evidence was captured.",
        })
        unknowns = [claim for claim, status in base["claim_status"].items() if status != "PASS"]
        gap_lines.append(f"## {target['fund_code']} — {target['catalog_name']}")
        gap_lines.append("")
        gap_lines.append(f"- Observation: `{base['source_observation_ids'] or 'none'}`; URL: `{base['official_url']}`")
        gap_lines.append(f"- Structured payloads: `{json.dumps(base['official_payload_refs'], ensure_ascii=False, sort_keys=True)}`")
        gap_lines.append(f"- Identity components: `{json.dumps(base['identity_components'], ensure_ascii=False, sort_keys=True)}`; locator: `{base['identity_evidence_locator']}`")
        gap_lines.append(f"- Observed coverage only: `{json.dumps(base['observed_coverage'], ensure_ascii=False, sort_keys=True)}`")
        gap_lines.append(f"- Claim statuses: `{json.dumps(base['claim_status'], ensure_ascii=False, sort_keys=True)}`")
        gap_lines.append(f"- Claim-first route assessment: `{json.dumps(base['claim_gap_assessment'], ensure_ascii=False, sort_keys=True)}`")
        gap_lines.append(f"- UNKNOWN claims: {', '.join(unknowns) if unknowns else 'none'}")
        for note in base["notes"]:
            gap_lines.append(f"- Gap: {note}")
        gap_lines.append("")

    records_doc = {
        "schema_version": 3,
        "artifact_type": "OFFICIAL_EVIDENCE_RECORDS",
        "manifest_sha256": hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
        "observation_index_sha256": hashlib.sha256(args.index.read_bytes()).hexdigest(),
        "research_only": True,
        "source_approval": False,
        "adjusted_nav_source_approved": False,
        "gate_unlock": False,
        "backtest_credibility": "blocked",
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
        "official_payload_records": "evidence/official_payload_records.json",
        "records": records,
    }
    as_of_doc = {
        "schema_version": 1,
        "artifact_type": "OFFICIAL_AS_OF_RECORDS",
        "manifest_sha256": hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
        "research_only": True,
        "source_approval": False,
        "gate_unlock": False,
        "records": as_of_records,
    }
    payload_doc = {
        "schema_version": 1,
        "artifact_type": "OFFICIAL_PAYLOAD_RECORDS",
        "manifest_sha256": hashlib.sha256(args.manifest.read_bytes()).hexdigest(),
        "observation_index_sha256": hashlib.sha256(args.index.read_bytes()).hexdigest(),
        "research_only": True,
        "source_approval": False,
        "adjusted_nav_source_approved": False,
        "gate_unlock": False,
        "backtest_credibility": "blocked",
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
        "records": [payload_record_for_output(item) for item in payload_records],
    }
    records_path.write_text(json.dumps(records_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    as_of_path.write_text(json.dumps(as_of_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    payload_path.write_text(json.dumps(payload_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    gap_path.write_text("\n".join(gap_lines) + "\n", encoding="utf-8")

    root_hashes = output_root / "sha256.txt"
    managed_paths = {
        "evidence/official_records.json",
        "evidence/as_of_records.json",
        "evidence/official_payload_records.json",
        "evidence/evidence_gap_log.md",
        "observations/index.json",
    }
    prior_lines = []
    if root_hashes.exists():
        prior_lines = [
            line for line in root_hashes.read_text(encoding="utf-8").splitlines()
            if not any(line.rstrip().endswith(path) for path in managed_paths)
        ]
    extra = [
        f"{sha256_path(records_path)}  evidence/official_records.json",
        f"{sha256_path(as_of_path)}  evidence/as_of_records.json",
        f"{sha256_path(payload_path)}  evidence/official_payload_records.json",
        f"{sha256_path(gap_path)}  evidence/evidence_gap_log.md",
    ]
    output_index = output_root / "observations" / "index.json"
    if output_index.is_file():
        extra.append(f"{sha256_path(output_index)}  observations/index.json")
    root_hashes.write_text("\n".join(prior_lines + extra) + "\n", encoding="utf-8")
    print(json.dumps({
        "target_count": len(records),
        "identity_pass": sum(item["claim_status"]["identity"] == "PASS" for item in records),
        "field_semantics_pass": sum(item["claim_status"]["field_semantics"] == "PASS" for item in records),
        "structured_payload_count": len(payload_records),
        "unknown_claims": sum(sum(status != "PASS" for status in item["claim_status"].values()) for item in records),
        "output_dir": str(output_dir),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
