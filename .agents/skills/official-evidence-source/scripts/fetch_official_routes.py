#!/usr/bin/env python3
"""Fetch only the exact, allowlisted routes in a frozen manifest."""

from __future__ import annotations

import argparse
import hashlib
import json
import socket
import ssl
import time
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


USER_AGENT = "official-evidence-source/1.0 (read-only; no-cookie)"
MAX_BODY_BYTES = 16 * 1024 * 1024
DYNAMIC_ENDPOINT_SCOPE = "official_dynamic_endpoint_definition"
TRUTHY_MARKERS = {"1", "true", "yes", "on"}


class RedirectOutsideAllowlist(RuntimeError):
    pass


class SafeRedirectHandler(HTTPRedirectHandler):
    def __init__(self, allowed_hosts: set[str]) -> None:
        super().__init__()
        self.allowed_hosts = allowed_hosts
        self.chain: list[str] = []

    def redirect_request(self, req: Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Request | None:
        host = (urlsplit(newurl).hostname or "").lower()
        if host not in self.allowed_hosts:
            raise RedirectOutsideAllowlist(f"redirect host not allowlisted: {host or '<empty>'}")
        self.chain.append(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def sha256_bytes(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def canonical_route(route: dict[str, Any]) -> str:
    normalized = dict(route)
    scope = str(normalized.get("scope") or "")
    if scope != DYNAMIC_ENDPOINT_SCOPE:
        # GET-only policy fields were added after the first frozen rounds.
        # Their default values do not change route identity, so old frozen
        # bodies remain reusable without weakening URL/scope/host matching.
        if str(normalized.get("method") or "GET").upper() == "GET":
            normalized.pop("method", None)
        if normalized.get("network_eligible") is True:
            normalized.pop("network_eligible", None)
        if str(normalized.get("fetch_policy") or "").lower() == "get_no_session":
            normalized.pop("fetch_policy", None)
    if isinstance(normalized.get("allowed_hosts"), list):
        normalized["allowed_hosts"] = sorted({str(item).lower() for item in normalized["allowed_hosts"]})
    return json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _is_truthy(value: Any) -> bool:
    return value is True or str(value).strip().lower() in TRUTHY_MARKERS


def route_block_reason(route: dict[str, Any]) -> tuple[str, str] | None:
    """Return a no-network stop for interactive or non-GET route metadata."""
    url = str(route.get("url") or "")
    parts = urlsplit(url)
    if parts.scheme.lower() != "https" or not parts.hostname:
        return "ROUTE_NOT_ALLOWLISTED", "network routes must use an HTTPS URL"
    if any(
        _is_truthy(route.get(key))
        for key in ("cookies_sent", "credentials_sent", "requires_login", "requires_form", "auth_required")
    ):
        return "CREDENTIAL_REQUIRED", "route declares login, credentials, cookies, or form interaction"
    scope = str(route.get("scope") or "")
    method = str(route.get("method") or ("UNKNOWN" if scope == DYNAMIC_ENDPOINT_SCOPE else "GET")).upper()
    if scope == DYNAMIC_ENDPOINT_SCOPE or method != "GET":
        return "DYNAMIC_ENDPOINT_NOT_CALLED", f"declared method is {method}; no interactive request is permitted"
    if route.get("network_eligible") is False or str(route.get("fetch_policy") or "").lower() == "record_only":
        return "DYNAMIC_ENDPOINT_NOT_CALLED", "route is marked record-only; no network request is permitted"
    return None


def blocked_observation(route: dict[str, Any], status: str, reason: str) -> dict[str, Any]:
    url = str(route.get("url") or "")
    scope = str(route.get("scope") or "")
    method = str(route.get("method") or ("UNKNOWN" if scope == DYNAMIC_ENDPOINT_SCOPE else "GET")).upper()
    return {
        "route_id": route.get("route_id"),
        "scope": route.get("scope", ""),
        "manager_key": route.get("manager_key"),
        "fund_code": route.get("fund_code"),
        "request_url": url,
        "retrieved_at": utc_now(),
        "initial_host": (urlsplit(url).hostname or "").lower(),
        "allowed_hosts": sorted({str(host).lower() for host in route.get("allowed_hosts", [])}),
        "method": method,
        "cookies_sent": False,
        "credentials_sent": False,
        "response_cookie_headers_retained": False,
        "status": status,
        "error": reason,
        "network_attempted": False,
        "fetch_policy": route.get("fetch_policy", "record_only"),
    }


def load_reuse_candidates(prior_root: Path) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    prior_root = prior_root.resolve()
    manifest_path = prior_root / "source_round_manifest.json"
    index_path = prior_root / "observations" / "index.json"
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    index = json.loads(index_path.read_text(encoding="utf-8"))
    manifest_sha256 = sha256_bytes(manifest_bytes)
    if index.get("manifest_sha256") != manifest_sha256:
        raise SystemExit(f"reuse source manifest hash mismatch: {index_path}")

    observations_by_route_id: dict[str, dict[str, Any]] = {}
    for observation in index.get("observations", []):
        route_id = observation.get("route_id")
        if not route_id or route_id in observations_by_route_id:
            raise SystemExit(f"reuse source has duplicate or missing route observation: {index_path}")
        observations_by_route_id[str(route_id)] = observation

    candidates: dict[str, dict[str, Any]] = {}
    for route in manifest.get("routes", []):
        route_id = route.get("route_id")
        observation = observations_by_route_id.get(str(route_id))
        if route_id and observation is not None and observation.get("route_id") == route_id:
            candidates[canonical_route(route)] = {
                "observation": observation,
                "manifest_sha256": manifest_sha256,
                "source_round_root": str(prior_root),
            }
    return candidates, {"manifest_sha256": manifest_sha256, "source_round_root": str(prior_root)}


def reusable_observation(
    route: dict[str, Any],
    candidate: dict[str, Any],
) -> tuple[dict[str, Any], bytes | None] | None:
    source = candidate["observation"]
    body: bytes | None = None
    if source.get("status") == "PASS":
        source_body_path = source.get("body_path")
        expected_sha256 = source.get("body_sha256")
        expected_body_bytes = source.get("body_bytes")
        if not isinstance(source_body_path, str) or not source_body_path:
            return None
        if not isinstance(expected_sha256, str) or not isinstance(expected_body_bytes, int):
            return None
        source_path_value = Path(source_body_path)
        if source_path_value.is_absolute():
            return None
        source_path = Path(candidate["source_round_root"]) / source_path_value
        source_root = Path(candidate["source_round_root"]).resolve()
        try:
            source_path = source_path.resolve()
            source_path.relative_to(source_root)
        except ValueError:
            return None
        if not source_path.is_file():
            return None
        try:
            body = source_path.read_bytes()
        except OSError:
            return None
        if len(body) != expected_body_bytes or sha256_bytes(body) != expected_sha256:
            return None

    result = dict(source)
    result["reuse_provenance"] = {
        "source_round_root": candidate["source_round_root"],
        "source_manifest_sha256": candidate["manifest_sha256"],
        "source_route_id": source.get("route_id"),
        "source_body_path": source.get("body_path"),
        "source_body_sha256": source.get("body_sha256"),
        "route_definition_sha256": sha256_bytes(canonical_route(route).encode("utf-8")),
    }
    return result, body


def fetch(route: dict[str, Any], timeout: float, retries: int) -> dict[str, Any]:
    blocked = route_block_reason(route)
    if blocked is not None:
        return blocked_observation(route, *blocked)

    url = route["url"]
    allowed_hosts = {str(host).lower() for host in route["allowed_hosts"]}
    initial_host = (urlsplit(url).hostname or "").lower()
    base: dict[str, Any] = {
        "route_id": route["route_id"],
        "scope": route.get("scope", ""),
        "manager_key": route.get("manager_key"),
        "fund_code": route.get("fund_code"),
        "request_url": url,
        "retrieved_at": utc_now(),
        "initial_host": initial_host,
        "allowed_hosts": sorted(allowed_hosts),
        "method": "GET",
        "cookies_sent": False,
        "credentials_sent": False,
        "response_cookie_headers_retained": False,
        "status": "UNKNOWN",
        "redirect_chain": [],
        "network_attempted": False,
    }
    if initial_host not in allowed_hosts:
        base.update({"status": "ROUTE_HOST_NOT_ALLOWLISTED", "error": "initial host outside route allowlist"})
        return base

    last_error = ""
    last_failure_kind = ""
    for attempt in range(retries + 1):
        handler = SafeRedirectHandler(allowed_hosts)
        opener = build_opener(handler)
        request = Request(url, method="GET", headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/json,text/plain;q=0.8,*/*;q=0.5",
            "Accept-Encoding": "identity",
        })
        try:
            base["network_attempted"] = True
            with opener.open(request, timeout=timeout) as response:
                body = response.read(MAX_BODY_BYTES + 1)
                truncated = len(body) > MAX_BODY_BYTES
                if truncated:
                    body = body[:MAX_BODY_BYTES]
                final_url = response.geturl()
                final_host = (urlsplit(final_url).hostname or "").lower()
                base.update({
                    "attempt": attempt + 1,
                    "final_url": final_url,
                    "final_host": final_host,
                    "http_status": int(response.status),
                    "content_type": response.headers.get_content_type(),
                    "content_encoding": response.headers.get("Content-Encoding", ""),
                    "content_length_header": response.headers.get("Content-Length"),
                    "body_bytes": len(body),
                    "body_truncated": truncated,
                    "redirect_chain": handler.chain,
                })
                if final_host not in allowed_hosts:
                    base.update({"status": "FINAL_HOST_NOT_ALLOWLISTED", "error": "final host outside route allowlist"})
                    return base
                if truncated:
                    base.update({"status": "BODY_TOO_LARGE_FOR_FREEZE", "error": "body exceeds configured freeze limit"})
                    return base
                base["status"] = "PASS" if 200 <= int(response.status) < 300 else "HTTP_ERROR"
                return base, body
        except HTTPError as exc:
            final_url = exc.geturl()
            base.update({
                "attempt": attempt + 1,
                "http_status": int(exc.code),
                "final_url": final_url,
                "final_host": (urlsplit(final_url).hostname or "").lower(),
            })
            last_error = f"HTTPError:{exc.code}"
            last_failure_kind = "HTTP_ERROR"
        except (RedirectOutsideAllowlist, URLError, TimeoutError, socket.timeout, ssl.SSLError, HTTPException, OSError) as exc:
            base["attempt"] = attempt + 1
            last_error = f"{type(exc).__name__}:{exc}"
            last_failure_kind = "TRANSPORT_ERROR"
        # An HTTP response is already a deterministic application result for
        # this round. Retry only transport failures; do not spend the budget
        # repeating a route that returned an HTTP error.
        if attempt < retries and last_failure_kind == "TRANSPORT_ERROR":
            time.sleep(0.5)
        elif last_failure_kind == "HTTP_ERROR":
            break

    base.update({
        "status": last_failure_kind or "TRANSPORT_ERROR",
        "error": last_error,
    })
    return base


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument(
        "--reuse-from",
        type=Path,
        help="reuse matching, revalidated observations from a prior frozen round root",
    )
    args = parser.parse_args()
    manifest_bytes = args.manifest.read_bytes()
    manifest = json.loads(manifest_bytes)
    root = args.manifest.parent
    observation_dir = root / "observations"
    body_dir = observation_dir / "bodies"
    body_dir.mkdir(parents=True, exist_ok=True)
    reuse_candidates: dict[str, dict[str, Any]] = {}
    reuse_meta: dict[str, str] | None = None
    if args.reuse_from is not None:
        reuse_candidates, reuse_meta = load_reuse_candidates(args.reuse_from)

    results: list[dict[str, Any]] = []
    body_hashes: list[tuple[str, str]] = []
    reused_route_count = 0
    network_route_count = 0
    reused_failure_count = 0
    policy_blocked_route_count = 0
    for route in manifest["routes"]:
        reused = False
        body: bytes | None = None
        candidate = reuse_candidates.get(canonical_route(route))
        if candidate is not None:
            reused_result = reusable_observation(route, candidate)
            if reused_result is not None:
                result, body = reused_result
                reused = True
                reused_route_count += 1
                if result.get("status") != "PASS":
                    reused_failure_count += 1
        if not reused:
            blocked = route_block_reason(route)
            if blocked is not None:
                result = blocked_observation(route, *blocked)
                policy_blocked_route_count += 1
            else:
                result = fetch(
                    route,
                    float(manifest["network_budget"]["timeout_seconds"]),
                    int(manifest["network_budget"]["retries"]),
                )
                network_route_count += 1
        if isinstance(result, tuple):
            result, body = result
        if body is not None and result.get("status") == "PASS":
            body_hash = sha256_bytes(body)
            file_name = f"{result['route_id']}-{body_hash[:16]}.body"
            body_path = body_dir / file_name
            body_path.write_bytes(body)
            result["body_sha256"] = body_hash
            result["body_path"] = str(body_path.relative_to(root))
            body_hashes.append((body_hash, str(body_path.relative_to(root))))
        results.append(result)

    index = {
        "schema_version": 1,
        "artifact_type": "OFFICIAL_EVIDENCE_ROUTE_OBSERVATION_INDEX",
        "manifest_path": str(args.manifest),
        "manifest_sha256": sha256_bytes(manifest_bytes),
        "retrieved_at": utc_now(),
        "request_policy": {
            "method": "GET",
            "cookies_sent": False,
            "credentials_sent": False,
            "browser_mode": manifest.get("transport_policy", {}).get("mode", "NO_BROWSER_GET_ONLY"),
            "dynamic_endpoints_network_called": False,
            "parallelism": 1,
            "reuse_from": reuse_meta["source_round_root"] if reuse_meta else None,
        },
        "observations": results,
        "summary": {
            "route_count": len(results),
            "pass_count": sum(item.get("status") == "PASS" for item in results),
            "unknown_or_blocked_count": sum(item.get("status") != "PASS" for item in results),
            "target_scoped_pass_count": sum(
                1 for item in results if item.get("status") == "PASS" and item.get("fund_code")
            ),
            "reused_route_count": reused_route_count,
            "network_route_count": network_route_count,
            "reused_failure_count": reused_failure_count,
            "policy_blocked_route_count": policy_blocked_route_count,
        },
    }
    index_path = observation_dir / "index.json"
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [f"{sha256_bytes(manifest_bytes)}  ../source_round_manifest.json"]
    lines.extend(f"{digest}  {path}" for digest, path in body_hashes)
    (observation_dir / "sha256.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(index["summary"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
