#!/usr/bin/env python3
"""Fetch the bounded official AKShare documentation snapshot.

The Sphinx search index is the only document-list authority.  Each listed
document is fetched once as an unauthenticated HTTPS GET from the site's
published ``_sources`` tree and stored below this skill's references folder.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen


BASE_URL = "https://akshare.akfamily.xyz"
BASE_HOST = "akshare.akfamily.xyz"
USER_AGENT = "codex-project-akshare-snapshot/1.0"
MAX_DOCUMENT_BYTES = 25 * 1024 * 1024
API_LABEL_RE = re.compile(
    r"^\s*(?:接口|API|Interface)\s*[:：]\s*`?"
    r"([A-Za-z_][A-Za-z0-9_]*)`?\s*$",
    re.MULTILINE | re.IGNORECASE,
)
API_CALL_RE = re.compile(r"\bak\.([A-Za-z_][A-Za-z0-9_]*)\s*\(")


class SnapshotError(RuntimeError):
    """A fail-closed snapshot or scope error."""


def _skill_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _project_root() -> Path:
    # .../.agents/skills/akshare/scripts/fetch_docs.py -> project root
    return Path(__file__).resolve().parents[4]


def _resolved(path: Path) -> Path:
    return path.resolve(strict=False)


def _is_within(path: Path, root: Path) -> bool:
    try:
        _resolved(path).relative_to(_resolved(root))
    except ValueError:
        return False
    return True


def assert_project_scope(cwd: Path | None = None) -> None:
    """Require execution from this repository or one of its descendants."""

    current = _resolved(cwd or Path.cwd())
    root = _resolved(_project_root())
    if not _is_within(current, root):
        raise SnapshotError(
            "SCOPE_MISMATCH: run akshare only from "
            f"{root} or one of its descendants; current directory is {current}"
        )


def _assert_skill_output(path: Path) -> None:
    if not _is_within(path, _skill_root()):
        raise SnapshotError(
            "OUTPUT_SCOPE_MISMATCH: output must remain inside "
            f"{_skill_root()}"
        )


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def parse_search_index(raw: bytes) -> dict[str, Any]:
    """Parse Sphinx's ``Search.setIndex({...})`` payload."""

    text = raw.decode("utf-8-sig")
    if text.lstrip().startswith("{"):
        payload = text.strip()
    else:
        marker = "Search.setIndex("
        start = text.find(marker)
        if start < 0:
            raise SnapshotError("search index is not a Sphinx Search.setIndex payload")
        payload_start = start + len(marker)
        payload_end = text.rfind(")")
        if payload_end <= payload_start:
            raise SnapshotError("search index payload is truncated")
        payload = text[payload_start:payload_end]
    try:
        index = json.loads(payload)
    except json.JSONDecodeError as exc:
        raise SnapshotError(f"search index JSON is invalid: {exc}") from exc
    if not isinstance(index, dict) or not isinstance(index.get("docnames"), list):
        raise SnapshotError("search index does not contain a docnames list")
    return index


def _safe_docname(docname: object) -> str:
    value = str(docname).strip().replace("\\", "/")
    if not value or value.startswith("/") or "//" in value:
        raise SnapshotError(f"illegal document name in search index: {value!r}")
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise SnapshotError(f"illegal document name in search index: {value!r}")
    return value


def _safe_base_url(value: str) -> str:
    parsed = urlparse(value.rstrip("/"))
    if parsed.scheme != "https" or parsed.hostname != BASE_HOST:
        raise SnapshotError(
            f"base URL must be HTTPS on {BASE_HOST}; got {value!r}"
        )
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise SnapshotError("base URL must not contain credentials, query, or fragment")
    return value.rstrip("/")


def _request_bytes(url: str, timeout: float) -> tuple[int, bytes]:
    request = Request(
        url,
        headers={
            "Accept": "text/plain, application/javascript, application/json;q=0.9, */*;q=0.1",
            "User-Agent": USER_AGENT,
        },
        method="GET",
    )
    with urlopen(request, timeout=timeout) as response:
        status = int(getattr(response, "status", 200))
        body = response.read(MAX_DOCUMENT_BYTES + 1)
    if len(body) > MAX_DOCUMENT_BYTES:
        raise SnapshotError(f"response exceeds {MAX_DOCUMENT_BYTES} bytes: {url}")
    return status, body


def _fetch_with_retries(
    url: str,
    *,
    timeout: float,
    retries: int,
    retry_delay: float,
) -> tuple[int, bytes]:
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            return _request_bytes(url, timeout)
        except HTTPError as exc:
            # A missing source is handled by the caller's fixed suffix list.
            if exc.code == 404:
                raise
            last_error = exc
            retryable = exc.code == 429 or 500 <= exc.code <= 599
        except (TimeoutError, URLError, OSError, SnapshotError) as exc:
            last_error = exc
            retryable = True
        if not retryable or attempt >= retries:
            break
        time.sleep(retry_delay)
    raise SnapshotError(f"GET failed after {retries + 1} attempt(s): {url}: {last_error}")


def _fetch_document(
    base_url: str,
    docname: str,
    *,
    suffixes: tuple[str, ...],
    timeout: float,
    retries: int,
    retry_delay: float,
) -> tuple[str, str, int, bytes]:
    encoded = quote(docname, safe="/")
    not_found: list[str] = []
    for suffix in suffixes:
        if not suffix.startswith(".") or "/" in suffix:
            raise SnapshotError(f"illegal source suffix: {suffix!r}")
        url = f"{base_url}/_sources/{encoded}{suffix}"
        try:
            status, body = _fetch_with_retries(
                url,
                timeout=timeout,
                retries=retries,
                retry_delay=retry_delay,
            )
        except HTTPError as exc:
            if exc.code == 404:
                not_found.append(suffix)
                continue
            raise
        if status != 200:
            raise SnapshotError(f"unexpected HTTP status {status}: {url}")
        return suffix, url, status, body
    raise SnapshotError(
        f"source not found for {docname}; tried {', '.join(not_found) or suffixes}"
    )


def extract_api_names(text: str) -> list[str]:
    """Extract documented interface names without treating them as evidence."""

    names = set(API_LABEL_RE.findall(text))
    names.update(API_CALL_RE.findall(text))
    return sorted(name for name in names if name not in {"DataFrame", "Series"})


def _title_for(index: dict[str, Any], position: int, docname: str) -> str:
    titles = index.get("titles")
    if isinstance(titles, list) and position < len(titles) and titles[position]:
        return str(titles[position])
    return docname.rsplit("/", 1)[-1]


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(_canonical_json(value) + b"\n")


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--search-index", type=Path)
    parser.add_argument(
        "--output-root",
        type=Path,
        default=_skill_root() / "references",
        help="Must stay inside this skill; defaults to its references folder.",
    )
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--retry-delay", type=float, default=1.0)
    parser.add_argument("--delay", type=float, default=0.1)
    parser.add_argument(
        "--source-suffixes",
        default=".md.txt,.rst.txt",
        help="Fixed ordered suffix candidates used below _sources.",
    )
    return parser.parse_args(argv)


def run(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    assert_project_scope()
    base_url = _safe_base_url(args.base_url)
    if args.timeout <= 0 or args.retries < 0 or args.retry_delay < 0 or args.delay < 0:
        raise SnapshotError("timeout must be positive and retry/delay budgets non-negative")
    output_root = _resolved(args.output_root)
    _assert_skill_output(output_root)
    docs_root = output_root / "docs"
    index_url = f"{base_url}/searchindex.js"
    captured_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    if args.search_index:
        index_path = _resolved(args.search_index)
        raw_index = index_path.read_bytes()
        index_input = str(index_path)
    else:
        _, raw_index = _fetch_with_retries(
            index_url,
            timeout=args.timeout,
            retries=args.retries,
            retry_delay=args.retry_delay,
        )
        index_input = index_url
    index = parse_search_index(raw_index)
    docnames = [_safe_docname(docname) for docname in index["docnames"]]
    if len(set(docnames)) != len(docnames):
        raise SnapshotError("search index contains duplicate document names")
    suffixes = tuple(
        suffix.strip() for suffix in str(args.source_suffixes).split(",") if suffix.strip()
    )
    if not suffixes:
        raise SnapshotError("at least one source suffix is required")

    rows: list[dict[str, Any]] = []
    api_index: dict[str, list[dict[str, str]]] = {}
    failures: list[dict[str, str]] = []
    for position, docname in enumerate(docnames):
        try:
            suffix, source_url, status, body = _fetch_document(
                base_url,
                docname,
                suffixes=suffixes,
                timeout=args.timeout,
                retries=args.retries,
                retry_delay=args.retry_delay,
            )
            relative_snapshot = Path("docs") / Path(*docname.split("/"))
            relative_snapshot = relative_snapshot.with_name(
                relative_snapshot.name + suffix
            )
            snapshot_path = output_root / relative_snapshot
            _assert_skill_output(snapshot_path)
            snapshot_path.parent.mkdir(parents=True, exist_ok=True)
            snapshot_path.write_bytes(body)
            text = body.decode("utf-8-sig", errors="replace")
            api_names = extract_api_names(text)
            row = {
                "docname": docname,
                "title": _title_for(index, position, docname),
                "source_url": source_url,
                "snapshot_path": relative_snapshot.as_posix(),
                "retrieved_at": captured_at,
                "http_status": status,
                "bytes": len(body),
                "sha256": sha256_bytes(body),
                "source_suffix": suffix,
                "api_names": api_names,
            }
            rows.append(row)
            for api_name in api_names:
                api_index.setdefault(api_name, []).append(
                    {
                        "docname": docname,
                        "title": row["title"],
                        "snapshot_path": relative_snapshot.as_posix(),
                    }
                )
        except Exception as exc:  # keep the manifest auditable on partial failure
            failures.append({"docname": docname, "error": str(exc)})
        if args.delay and position < len(docnames) - 1:
            time.sleep(args.delay)

    manifest = {
        "schema_version": 1,
        "source": "AKShare documentation",
        "site_url": base_url,
        "search_index_url": index_url,
        "search_index_input": index_input,
        "search_index_sha256": sha256_bytes(raw_index),
        "search_index_retrieved_at": captured_at,
        "docname_count": len(docnames),
        "success_count": len(rows),
        "failure_count": len(failures),
        "captured_at": captured_at,
        "source_suffixes": list(suffixes),
        "documents": sorted(rows, key=lambda row: row["docname"]),
        "failures": sorted(failures, key=lambda row: row["docname"]),
        "provenance_note": (
            "Offline documentation snapshot from the vendor's public Sphinx site; "
            "not official fund evidence and not a production data source."
        ),
    }
    _write_json(output_root / "manifest.json", manifest)
    _write_json(
        output_root / "api_index.json",
        {
            "schema_version": 1,
            "source_manifest": "manifest.json",
            "api_count": len(api_index),
            "apis": {name: api_index[name] for name in sorted(api_index)},
        },
    )
    _write_json(
        output_root / "topic_index.json",
        {
            "schema_version": 1,
            "source_manifest": "manifest.json",
            "topics": [
                {
                    "docname": row["docname"],
                    "title": row["title"],
                    "snapshot_path": row["snapshot_path"],
                    "api_count": len(row["api_names"]),
                }
                for row in sorted(rows, key=lambda item: item["docname"])
            ],
        },
    )
    print(
        json.dumps(
            {
                "docname_count": len(docnames),
                "success_count": len(rows),
                "failure_count": len(failures),
                "api_count": len(api_index),
                "manifest": str(output_root / "manifest.json"),
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0 if not failures else 1


def main() -> int:
    try:
        return run()
    except (OSError, SnapshotError, ValueError) as exc:
        print(f"akshare snapshot failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
