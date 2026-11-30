#!/usr/bin/env python3
"""Select bounded, target-bound GET candidates from an official discovery file.

The selector is deliberately conservative: it accepts only candidates found
in a frozen manager-homepage observation, whose URL contains exactly one
target code, resolves to HTTPS on that manager's allowlist, and does not look
like a trade/login route.  It emits the exact extra-route list expected by
``build_round_manifest.py``; it never fetches a candidate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit


CODE_RE = re.compile(r"(?<!\d)(\d{6})(?!\d)")
REJECT_MARKERS = (
    "/trade",
    "trade.",
    "/buy",
    "buy.",
    "purchase",
    "/login",
    "login.",
    "/account",
    "account.",
    "password",
    "/register",
    "chat",
    "etfproduct",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--candidates", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-per-target", type=int, default=3)
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def target_context(manifest: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    targets = {
        str(item["fund_code"]).zfill(6): item
        for item in manifest.get("targets", [])
        if isinstance(item, dict) and item.get("fund_code")
    }
    homepage_routes = {
        str(item["route_id"]): item
        for item in manifest.get("routes", [])
        if isinstance(item, dict)
        and item.get("scope") == "manager_discovery"
        and item.get("route_id")
    }
    return targets, homepage_routes


def resolved_candidate(candidate: str, homepage: dict[str, Any]) -> str | None:
    raw = candidate.strip()
    if not raw or raw.startswith(("javascript:", "data:", "#")):
        return None
    if not (raw.startswith("/") or raw.startswith(("https://", "http://", "//"))):
        return None
    resolved = urljoin(str(homepage["url"]), raw)
    parts = urlsplit(resolved)
    if parts.scheme.lower() != "https" or not parts.hostname:
        return None
    return resolved


def is_trade_or_auth_route(url: str) -> bool:
    lowered = url.lower()
    return any(marker in lowered for marker in REJECT_MARKERS)


def expand_pagination_routes(
    manifest: dict[str, Any],
    observation: dict[str, Any],
    *,
    max_pages: int = 1000,
) -> list[dict[str, Any]]:
    """Freeze exactly ``1..N`` routes from one explicit HTML page count.

    This helper never discovers links or probes a site.  It requires the
    source observation's declared page total and an existing page query
    parameter, so a caller can pass the returned list directly to the next
    immutable manifest round.
    """

    if max_pages < 1:
        raise ValueError("max_pages must be positive")
    route_id = str(observation.get("route_id") or "")
    source_route = next(
        (
            item for item in manifest.get("routes", [])
            if isinstance(item, dict) and str(item.get("route_id")) == route_id
        ),
        None,
    )
    if source_route is None:
        raise ValueError(f"pagination source route is not frozen: {route_id}")
    code = str(observation.get("fund_code") or "").zfill(6)
    target_codes = {
        str(item.get("fund_code") or "").zfill(6)
        for item in manifest.get("targets", [])
        if isinstance(item, dict) and item.get("fund_code")
    }
    if not code or code not in target_codes:
        raise ValueError(f"pagination target is outside the frozen list: {code or 'UNKNOWN'}")
    if str(observation.get("status") or "").upper() != "PASS":
        raise ValueError("pagination source observation is not a successful response")

    pagination = observation.get("pagination")
    if not isinstance(pagination, dict):
        pagination = {}
    raw_total = pagination.get("total_pages", observation.get("page_count"))
    if not str(raw_total or "").isdigit() or int(raw_total) < 1:
        raise ValueError("pagination total_pages must be explicit and positive")
    total_pages = int(raw_total)
    if total_pages > max_pages:
        raise ValueError(f"pagination total_pages exceeds bounded maximum: {total_pages}")
    source_hash = str(
        observation.get("body_sha256")
        or observation.get("raw_body_sha256")
        or ""
    ).strip().lower()
    if not source_hash:
        raise ValueError("pagination source body hash is missing")

    source_url = str(observation.get("final_url") or observation.get("request_url") or "")
    parts = urlsplit(source_url)
    if parts.scheme.lower() != "https" or not parts.hostname:
        raise ValueError("pagination source URL must be HTTPS")
    allowed_hosts = {str(value).lower() for value in source_route.get("allowed_hosts", [])}
    if parts.hostname.lower() not in allowed_hosts:
        raise ValueError("pagination source final host is not allowlisted")
    query = parse_qsl(parts.query, keep_blank_values=True)
    page_key: str | None = None
    for key, _value in query:
        if key.lower() in {"page", "pageno", "pageindex", "page_number"}:
            page_key = key
            break
    if page_key is None:
        raise ValueError("pagination source URL has no declared page query parameter")

    page_locator = str(
        pagination.get("page_locator")
        or observation.get("page_locator")
        or "UNKNOWN"
    )
    total_locator = str(pagination.get("total_pages_locator") or "UNKNOWN")
    routes: list[dict[str, Any]] = []
    for page in range(1, total_pages + 1):
        page_query = [
            (key, str(page) if key == page_key else value)
            for key, value in query
        ]
        page_url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(page_query), parts.fragment))
        routes.append({
            "route_id": f"{route_id}-page-{page}",
            "scope": "historical_nav_candidate",
            "manager_key": source_route.get("manager_key", "UNKNOWN"),
            "fund_code": code,
            "url": page_url,
            "allowed_hosts": sorted(allowed_hosts),
            "method": "GET",
            "network_eligible": True,
            "fetch_policy": "GET_NO_SESSION",
            "page_number": page,
            "page_total": total_pages,
            "page_locator": page_locator,
            "page_total_locator": total_locator,
            "source_route_id": route_id,
            "source_body_sha256": source_hash,
            "route_basis": "explicit HTML pagination total; finite pages 1..N only",
        })
    return routes


# Descriptive alias for callers that prefer the policy name.
build_fixed_pagination_routes = expand_pagination_routes


def select_routes(manifest: dict[str, Any], discovery: dict[str, Any], max_per_target: int) -> tuple[list[dict[str, Any]], dict[str, int]]:
    if max_per_target < 1:
        raise ValueError("--max-per-target must be positive")
    targets, homepage_routes = target_context(manifest)
    frozen_urls = {
        str(item.get("url"))
        for item in manifest.get("routes", [])
        if isinstance(item, dict) and item.get("url")
    }
    selected_by_target: dict[str, list[dict[str, Any]]] = {code: [] for code in targets}
    seen: set[tuple[str, str]] = set()
    rejected: dict[str, int] = {}

    for item in discovery.get("candidates", []):
        if not isinstance(item, dict):
            rejected["invalid_candidate"] = rejected.get("invalid_candidate", 0) + 1
            continue
        manager_key = str(item.get("manager_key", ""))
        source_route_id = str(item.get("source_route_id", ""))
        homepage = homepage_routes.get(source_route_id)
        if homepage is None or str(homepage.get("manager_key")) != manager_key:
            rejected["source_not_manager_homepage"] = rejected.get("source_not_manager_homepage", 0) + 1
            continue
        raw_candidate = str(item.get("candidate", ""))
        url = resolved_candidate(raw_candidate, homepage)
        if url is None:
            rejected["not_https_url"] = rejected.get("not_https_url", 0) + 1
            continue
        if is_trade_or_auth_route(url):
            rejected["trade_or_auth_route"] = rejected.get("trade_or_auth_route", 0) + 1
            continue
        if url in frozen_urls:
            rejected["already_frozen_route"] = rejected.get("already_frozen_route", 0) + 1
            continue
        host = (urlsplit(url).hostname or "").lower()
        allowed_hosts = {str(value).lower() for value in homepage.get("allowed_hosts", [])}
        if host not in allowed_hosts:
            rejected["host_not_allowlisted"] = rejected.get("host_not_allowlisted", 0) + 1
            continue
        codes = sorted(set(CODE_RE.findall(url)))
        target_codes = [code for code in codes if code in targets and targets[code].get("manager_key") == manager_key]
        if len(target_codes) != 1 or len(codes) != 1:
            rejected["not_exactly_one_target_code"] = rejected.get("not_exactly_one_target_code", 0) + 1
            continue
        if not str(item.get("source_body_sha256", "")):
            rejected["missing_source_body_hash"] = rejected.get("missing_source_body_hash", 0) + 1
            continue
        code = target_codes[0]
        key = (code, url)
        if key in seen:
            continue
        seen.add(key)
        selected_by_target[code].append({
            "manager_key": manager_key,
            "fund_code": code,
            "scope": "fund_detail_candidate",
            "url": url,
            "allowed_hosts": sorted(allowed_hosts),
            "source_discovery_route_id": source_route_id,
            "source_discovery_body_sha256": str(item.get("source_body_sha256", "UNKNOWN")),
            "source_candidate": raw_candidate,
            "source_candidate_kind": str(item.get("candidate_kind", "UNKNOWN")),
            "selection_reason": "exactly one fixed-cohort target code in same-origin HTTPS homepage candidate",
        })

    ambiguous = {
        code: len(routes)
        for code, routes in selected_by_target.items()
        if len(routes) > max_per_target
    }
    if ambiguous:
        details = ", ".join(f"{code}={count}" for code, count in sorted(ambiguous.items()))
        raise ValueError(f"candidate count exceeds --max-per-target: {details}")

    output: list[dict[str, Any]] = []
    for code in sorted(selected_by_target):
        for route in sorted(selected_by_target[code], key=lambda item: item["url"]):
            suffix = hashlib.sha256(route["url"].encode("utf-8")).hexdigest()[:10]
            route["route_id"] = f"{route['manager_key']}-detail-{code}-candidate-{suffix}"
            output.append(route)
    return output, rejected


def main() -> int:
    args = parse_args()
    if args.output.exists():
        raise SystemExit(f"refusing to overwrite existing route file: {args.output}")
    manifest = load_json(args.manifest)
    discovery = load_json(args.candidates)
    routes, rejected = select_routes(manifest, discovery, args.max_per_target)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(routes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "selected_route_count": len(routes),
        "selected_target_codes": sorted({route["fund_code"] for route in routes}),
        "rejected_counts": rejected,
        "output": str(args.output),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
