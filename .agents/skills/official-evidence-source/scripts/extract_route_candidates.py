#!/usr/bin/env python3
"""Extract review-only route candidates from frozen official page bodies.

This never fetches a candidate. A human or the next explicitly frozen round
must select exact URLs and hosts before any network action.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import html
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit


MARKERS = ("fund", "funds", "基金", "product", "产品", "qxjj", "jjxq", "api", "search", "query", "code")
ATTR_RE = re.compile(r"(?is)(?:href|src|action|url)\s*=\s*[\"']([^\"']+)")
PATH_RE = re.compile(r"(?i)(?:https?://|/)[^\"'<>\s\\]{1,240}")


def relevant(value: str) -> bool:
    value = html.unescape(value).strip()
    if not value or value.startswith(("javascript:", "data:", "#")):
        return False
    lowered = value.lower()
    return any(marker.lower() in lowered for marker in MARKERS)


def snippet(text: str, start: int, end: int) -> str:
    left = max(0, start - 100)
    right = min(len(text), end + 100)
    return " ".join(text[left:right].replace("\r", " ").replace("\n", " ").split())[:260]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit(f"refusing to overwrite existing candidate file: {args.output}")

    index = json.loads(args.index.read_text(encoding="utf-8"))
    seen_body: set[str] = set()
    candidates: dict[tuple[str, str], dict[str, Any]] = {}
    observations_used: list[str] = []
    for observation in index.get("observations", []):
        if observation.get("scope") != "manager_discovery" or observation.get("status") != "PASS":
            continue
        body_path = args.index.parent.parent / observation["body_path"]
        body_hash = str(observation.get("body_sha256", ""))
        if body_hash and body_hash in seen_body:
            continue
        seen_body.add(body_hash)
        observations_used.append(observation["route_id"])
        raw_body = body_path.read_bytes()
        encoding = "identity"
        if raw_body.startswith(b"\x1f\x8b"):
            raw_body = gzip.decompress(raw_body)
            encoding = "gzip"
        text = raw_body.decode("utf-8", errors="replace")
        for match in ATTR_RE.finditer(text):
            value = html.unescape(match.group(1)).strip()
            if not relevant(value):
                continue
            host = (urlsplit(value).hostname or "").lower()
            key = (observation["manager_key"], value)
            candidates.setdefault(key, {
                "manager_key": observation["manager_key"],
                "candidate": value,
                "candidate_kind": "attribute_url",
                "candidate_host": host,
                "source_route_id": observation["route_id"],
                "source_body_sha256": body_hash,
                "decoded_body_encoding": encoding,
                "source_snippet": snippet(text, match.start(), match.end()),
                "review_status": "UNREVIEWED",
            })
        for match in PATH_RE.finditer(text):
            value = html.unescape(match.group(0)).strip().rstrip(".,;)")
            if not relevant(value) or len(value) > 240:
                continue
            key = (observation["manager_key"], value)
            candidates.setdefault(key, {
                "manager_key": observation["manager_key"],
                "candidate": value,
                "candidate_kind": "body_path_or_url",
                "candidate_host": (urlsplit(value).hostname or "").lower(),
                "source_route_id": observation["route_id"],
                "source_body_sha256": body_hash,
                "decoded_body_encoding": encoding,
                "source_snippet": snippet(text, match.start(), match.end()),
                "review_status": "UNREVIEWED",
            })

    result = {
        "schema_version": 1,
        "artifact_type": "OFFICIAL_ROUTE_DISCOVERY_CANDIDATES",
        "source_index": str(args.index),
        "source_index_sha256": hashlib.sha256(args.index.read_bytes()).hexdigest(),
        "observations_used": sorted(set(observations_used)),
        "fetch_performed": False,
        "candidate_count": len(candidates),
        "candidates": sorted(candidates.values(), key=lambda item: (item["manager_key"], item["candidate"])),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"candidate_count": len(candidates), "output": str(args.output)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
