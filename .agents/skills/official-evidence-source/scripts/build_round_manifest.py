#!/usr/bin/env python3
"""Create a fixed, project-local official-evidence round manifest.

This is deliberately a small scope freezer. It does not fetch a page or
decide whether a source is admissible.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


MANAGERS: tuple[tuple[str, dict[str, Any]], ...] = (
    ("华夏", {
        "key": "china-amc",
        "legal_name": "华夏基金管理有限公司",
        "homepage": "https://www.chinaamc.com/",
        "allowed_hosts": ["www.chinaamc.com"],
    }),
    ("国泰", {
        "key": "gtfund",
        "legal_name": "国泰基金管理有限公司",
        "homepage": "https://www.gtfund.com/",
        "allowed_hosts": ["www.gtfund.com"],
    }),
    ("广发", {
        "key": "gffunds",
        "legal_name": "广发基金管理有限公司",
        "homepage": "https://www.gffunds.com.cn/",
        "allowed_hosts": ["www.gffunds.com.cn"],
    }),
    ("鹏华", {
        "key": "phfund",
        "legal_name": "鹏华基金管理有限公司",
        "homepage": "https://www.phfund.com.cn/",
        "allowed_hosts": ["www.phfund.com.cn"],
    }),
    ("嘉实", {
        "key": "jsfund",
        "legal_name": "嘉实基金管理有限公司",
        "homepage": "https://www.jsfund.cn/",
        "allowed_hosts": ["www.jsfund.cn"],
    }),
    ("华安", {
        "key": "huaan",
        "legal_name": "华安基金管理有限公司",
        "homepage": "https://www.huaan.com.cn/",
        "allowed_hosts": ["www.huaan.com.cn"],
    }),
    ("大成", {
        "key": "dcfund",
        "legal_name": "大成基金管理有限公司",
        "homepage": "https://www.dcfund.com.cn/",
        "allowed_hosts": ["www.dcfund.com.cn"],
    }),
    ("南方", {
        "key": "nffund",
        "legal_name": "南方基金管理股份有限公司",
        "homepage": "https://www.nffund.com/",
        "allowed_hosts": ["www.nffund.com"],
    }),
    ("摩根", {
        "key": "jpmorgan-am",
        "legal_name": "摩根基金管理（中国）有限公司",
        "homepage": "https://am.jpmorgan.com/cn/zh/asset-management/",
        "allowed_hosts": ["am.jpmorgan.com"],
    }),
    ("易方达", {
        "key": "efunds",
        "legal_name": "易方达基金管理有限公司",
        "homepage": "https://www.efunds.com.cn/",
        "allowed_hosts": ["www.efunds.com.cn", "cdn.efunds.com.cn"],
        "detail_template": "https://www.efunds.com.cn/fund/{code}.shtml",
    }),
    ("汇添富", {
        "key": "99fund",
        "legal_name": "汇添富基金管理股份有限公司",
        "homepage": "https://www.99fund.com/",
        "allowed_hosts": ["www.99fund.com"],
    }),
    ("融通", {
        "key": "rtfund",
        "legal_name": "融通基金管理有限公司",
        "homepage": "https://www.rtfund.com/",
        "allowed_hosts": ["www.rtfund.com"],
    }),
    ("国富", {
        "key": "ftsfund",
        "legal_name": "国海富兰克林基金管理有限公司",
        "homepage": "https://www.ftsfund.com/",
        "allowed_hosts": ["www.ftsfund.com"],
        "detail_template": "https://www.ftsfund.com/qxjj/jjxq/{code}",
    }),
    ("宏利", {
        "key": "manulife",
        "legal_name": "宏利基金管理有限公司",
        "homepage": "https://www.manulifefund.com.cn/",
        "allowed_hosts": ["www.manulifefund.com.cn"],
    }),
    ("富国", {
        "key": "fullgoal",
        "legal_name": "富国基金管理有限公司",
        "homepage": "https://www.fullgoal.com.cn/",
        "allowed_hosts": ["www.fullgoal.com.cn"],
    }),
    ("银华", {
        "key": "yhfund",
        "legal_name": "银华基金管理股份有限公司",
        "homepage": "https://www.yhfund.com.cn/",
        "allowed_hosts": ["www.yhfund.com.cn"],
    }),
)

NO_BROWSER_POLICY = "NO_BROWSER_GET_ONLY"
DYNAMIC_ENDPOINT_SCOPE = "official_dynamic_endpoint_definition"
TRUTHY_MARKERS = {"1", "true", "yes", "on"}


def _is_truthy(value: Any) -> bool:
    return value is True or str(value).strip().lower() in TRUTHY_MARKERS


def prepare_route(route: dict[str, Any]) -> dict[str, Any]:
    """Normalize one frozen route without permitting an interactive fetch.

    Dynamic endpoint definitions are retained as record-only metadata. Every
    network-eligible route is an explicit HTTPS GET with no session material.
    """
    normalized = dict(route)
    scope = str(normalized.get("scope") or "")
    if not normalized.get("route_id") or not normalized.get("url"):
        raise ValueError(f"route requires route_id and url: {route!r}")

    url = str(normalized["url"])
    parts = urlsplit(url)
    if parts.scheme.lower() != "https" or not parts.hostname:
        raise ValueError(f"route must use an HTTPS URL: {url}")
    allowed_hosts = {str(item).lower() for item in normalized.get("allowed_hosts", [])}
    if parts.hostname.lower() not in allowed_hosts:
        raise ValueError(f"route host not in allowlist: {url}")
    normalized["allowed_hosts"] = sorted(allowed_hosts)
    if any(
        normalized.get(key) not in (None, "", [], {})
        for key in ("body", "form_data", "post_data", "cookies", "credentials")
    ):
        raise ValueError(f"request/session material is not allowed: {normalized.get('route_id')}")

    if scope == DYNAMIC_ENDPOINT_SCOPE:
        method = str(normalized.get("method") or "UNKNOWN").upper()
        normalized["method"] = method
        normalized["network_eligible"] = False
        normalized["fetch_policy"] = "record_only"
        return normalized

    method = str(normalized.get("method") or "GET").upper()
    if method != "GET":
        raise ValueError(
            f"only GET routes may be network eligible; use scope={DYNAMIC_ENDPOINT_SCOPE!r} "
            f"for record-only metadata: {normalized.get('route_id')}"
        )
    if any(
        _is_truthy(normalized.get(key))
        for key in ("cookies_sent", "credentials_sent", "requires_login", "requires_form", "auth_required")
    ):
        raise ValueError(f"session/form route is not allowed: {normalized.get('route_id')}")
    if normalized.get("network_eligible") is False or str(normalized.get("fetch_policy") or "").lower() == "record_only":
        raise ValueError(
            f"record-only route must use scope={DYNAMIC_ENDPOINT_SCOPE!r}: {normalized.get('route_id')}"
        )
    normalized["method"] = "GET"
    normalized["network_eligible"] = True
    normalized["fetch_policy"] = "GET_NO_SESSION"
    return normalized


def canonical_json(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def git_snapshot(repo: Path) -> dict[str, str]:
    def run(*args: str) -> str:
        try:
            return subprocess.check_output(["git", *args], cwd=repo, text=True, stderr=subprocess.STDOUT).strip()
        except (OSError, subprocess.CalledProcessError) as exc:
            return f"UNAVAILABLE:{exc}"

    return {
        "head": run("rev-parse", "HEAD"),
        "status_short_branch": run("status", "--short", "--branch"),
    }


def manager_for_name(name: str) -> dict[str, Any]:
    for prefix, manager in MANAGERS:
        if name.startswith(prefix):
            return {"prefix": prefix, **manager}
    raise ValueError(f"no fixed manager mapping for fund name: {name}")


def share_class_from_catalog(name: str) -> str:
    """Extract only an explicit A/B/C-style class from the frozen catalog name.

    Currency text alone is deliberately not treated as a share class. A
    catalog name without an explicit class stays UNKNOWN and must be closed
    by an official page in the evidence assembler.
    """
    text = name.upper().replace("（", "(").replace("）", ")")
    patterns = (
        r"([ABC]\d?)\s*\(\s*QDII(?:-[A-Z]+)?\s*\)",
        r"\)\s*([ABC]\d?)\s*(?=\(|$|人民币|美元)",
        r"(?:人民币|美元现汇|美元现钞)\s*([ABC]\d?)\b",
        r"\)\s*([ABC]\d?)\s*(?=人民币|美元现汇|美元现钞)",
    )
    matches: list[str] = []
    for pattern in patterns:
        matches.extend(match.group(1) for match in re.finditer(pattern, text))
    unique = list(dict.fromkeys(matches))
    return unique[0] if len(unique) == 1 else "UNKNOWN"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cohort", type=Path, required=True)
    parser.add_argument("--fund-names", type=Path, required=True)
    parser.add_argument("--round-root", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument(
        "--extra-route-file",
        type=Path,
        help="JSON array of exact routes selected from a prior frozen discovery observation",
    )
    parser.add_argument("--authorization-id", default="user_request_2026-08-04_official-evidence-round-1")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.round_root.exists():
        raise SystemExit(f"refusing to reuse existing round root: {args.round_root}")

    cohort = json.loads(args.cohort.read_text(encoding="utf-8"))
    names = json.loads(args.fund_names.read_text(encoding="utf-8"))
    codes = [str(code).zfill(6) for code in cohort.get("selected_codes", [])]
    if len(codes) != 50 or len(set(codes)) != 50:
        raise SystemExit(f"expected 50 unique selected_codes, got {len(codes)}")

    targets: list[dict[str, Any]] = []
    routes: list[dict[str, Any]] = []
    seen_homepages: set[str] = set()
    all_hosts: set[str] = set()
    for code in codes:
        expected_name = names.get(code)
        if not expected_name:
            raise SystemExit(f"fund name missing for {code}")
        manager = manager_for_name(expected_name)
        all_hosts.update(manager["allowed_hosts"])
        target = {
            "fund_code": code,
            "catalog_name": expected_name,
            "manager_key": manager["key"],
            "manager_prefix": manager["prefix"],
            "manager_legal_name_expected": manager["legal_name"],
            "share_class_expected_from_catalog": share_class_from_catalog(expected_name),
        }
        targets.append(target)
        if manager["homepage"] not in seen_homepages:
            routes.append({
                "route_id": f"{manager['key']}-homepage",
                "scope": "manager_discovery",
                "manager_key": manager["key"],
                "fund_code": None,
                "url": manager["homepage"],
                "allowed_hosts": manager["allowed_hosts"],
            })
            seen_homepages.add(manager["homepage"])
        template = manager.get("detail_template")
        if template:
            url = template.format(code=code)
            routes.append({
                "route_id": f"{manager['key']}-detail-{code}",
                "scope": "fund_detail_candidate",
                "manager_key": manager["key"],
                "fund_code": code,
                "url": url,
                "allowed_hosts": manager["allowed_hosts"],
            })

    if args.extra_route_file:
        extra_routes = json.loads(args.extra_route_file.read_text(encoding="utf-8"))
        if not isinstance(extra_routes, list):
            raise SystemExit("--extra-route-file must contain a JSON array")
        for route in extra_routes:
            if not isinstance(route, dict) or not route.get("route_id") or not route.get("url"):
                raise SystemExit(f"invalid extra route: {route!r}")
            route = dict(route)
            route.setdefault("scope", "fund_detail_candidate")
            route.setdefault("manager_key", "UNKNOWN")
            route.setdefault("fund_code", None)
            route.setdefault("allowed_hosts", [])
            if route["fund_code"] is not None and str(route["fund_code"]).zfill(6) not in codes:
                raise SystemExit(f"extra route targets code outside fixed cohort: {route['fund_code']}")
            try:
                route = prepare_route(route)
            except ValueError as exc:
                raise SystemExit(str(exc)) from exc
            routes.append(route)
            all_hosts.update(route["allowed_hosts"])

    try:
        routes = [prepare_route(route) for route in routes]
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    args.round_root.mkdir(parents=True)
    (args.round_root / "evidence").mkdir()
    (args.round_root / "observations").mkdir()
    (args.round_root / "scratch").mkdir()
    manifest = {
        "schema_version": 1,
        "artifact_type": "OFFICIAL_EVIDENCE_SOURCE_ROUND_MANIFEST",
        "round_id": args.round_root.name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "authorization": {
            "authorization_id": args.authorization_id,
            "scope": "read-only official identity, NAV field labels, historical as-of/publication, coverage, event, and license discovery for the fixed 50-code QDII list",
            "permitted_source_tiers": ["official_manager", "csrc_or_regulator", "directly_linked_legal_publisher"],
            "retention": "frozen public response bodies and metadata under this D:\\tmp round only",
            "prohibited": ["login", "cookies", "forms", "POST network calls", "WAF bypass", "Browser recovery", "Chrome fallback", "source approval", "Gate change", "production writes", "backtest"],
        },
        "transport_policy": {
            "mode": NO_BROWSER_POLICY,
            "network_methods": ["GET"],
            "session": "never",
            "dynamic_endpoint_action": "record_only_no_network",
            "local_comparison_data": "comparison_only_not_official_evidence",
        },
        "browser": {
            "status": "BROWSER_BLOCKED",
            "mode": NO_BROWSER_POLICY,
            "startup_attempts": 0,
            "recovery_attempts": 0,
            "blocker": "Browser is disabled for this workflow; no startup or recovery attempt is authorized",
        },
        "network_budget": {
            "method": "GET",
            "timeout_seconds": 20,
            "retries": 1,
            "retry_scope": "transient no-session GET transport only",
            "max_redirects": 2,
            "max_total_routes": len(routes),
            "parallelism": 1,
        },
        "target_count": len(targets),
        "targets": targets,
        "allowed_hosts": sorted(all_hosts),
        "routes": routes,
        "repository": git_snapshot(args.repo),
        "input_files": {
            "cohort": {"path": str(args.cohort), "sha256": sha256_bytes(args.cohort.read_bytes())},
            "fund_names": {"path": str(args.fund_names), "sha256": sha256_bytes(args.fund_names.read_bytes())},
        },
        "status": "MANIFEST_FROZEN_PENDING_FETCH",
    }
    route_ids = [route["route_id"] for route in routes]
    if len(route_ids) != len(set(route_ids)):
        raise SystemExit("route_id must be unique within an immutable round")
    manifest_bytes = canonical_json(manifest)
    manifest_path = args.round_root / "source_round_manifest.json"
    manifest_path.write_bytes(manifest_bytes)
    (args.round_root / "sha256.txt").write_text(
        f"{sha256_bytes(manifest_bytes)}  source_round_manifest.json\n", encoding="utf-8"
    )
    print(json.dumps({
        "round_root": str(args.round_root),
        "target_count": len(targets),
        "route_count": len(routes),
        "allowed_hosts": sorted(all_hosts),
        "manifest_sha256": sha256_bytes(manifest_bytes),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
