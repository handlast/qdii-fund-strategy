"""Harvest a bounded five-year candidate set from China's government portal.

The government portal exposes a rolling ``ZUIXINZHENGCE.json`` discovery
feed.  This script treats that feed as discovery input only, filters it by
the requested publication-date window, downloads each same-host detail page
through the existing official snapshot boundary, and appends research-only
candidate records.  It does not create policy claims, factors, signals, or
production data.

The default output is deliberately under ``tmp/``.  Pass an explicit output
directory when a caller has separately authorized another research artifact.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import urlsplit

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.official_policy_sources import (  # noqa: E402
    OFFICIAL_POLICY_CANDIDATE_MANIFEST,
    OFFICIAL_POLICY_FAILURE_MANIFEST,
    OfficialDownloadError,
    SnapshotResult,
    download_official_snapshot,
    validate_official_url,
)


SOURCE_ID = "gov_cn_policy"
DISCOVERY_URL = "https://www.gov.cn/zhengce/zuixin/ZUIXINZHENGCE.json"
USER_AGENT = "financial-policy-research/1.0"
DISCOVERY_MAX_BYTES = 10 * 1024 * 1024
DEFAULT_OUTPUT_DIR = _ROOT / "tmp" / "policy_5y_backfill_20260827_r01" / "gov"


class GovDiscoveryError(RuntimeError):
    """Raised when the government discovery feed is unavailable or malformed."""


@dataclass(frozen=True)
class GovPolicyLead:
    """One discovery-feed item eligible for bounded official download."""

    title: str
    document_url: str
    discovered_at: str


@dataclass(frozen=True)
class HarvestSummary:
    discovery_count: int
    window_candidates: int
    candidates_written: int = 0
    documents_created: int = 0
    documents_existing: int = 0
    failures: int = 0
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "source_id": SOURCE_ID,
            "discovery_url": DISCOVERY_URL,
            "discovery_count": self.discovery_count,
            "window_candidates": self.window_candidates,
            "candidates_written": self.candidates_written,
            "documents_created": self.documents_created,
            "documents_existing": self.documents_existing,
            "failures": self.failures,
            "truncated": self.truncated,
            "research_only": True,
            "official_evidence": False,
        }


def _normalise_date(value: Any) -> date | None:
    if value is None:
        return None
    raw = str(value).strip()
    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _read_bounded(response: Any, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = response.read(min(64 * 1024, max_bytes - total + 1))
        if not chunk:
            return b"".join(chunks)
        total += len(chunk)
        if total > max_bytes:
            raise GovDiscoveryError(f"discovery response exceeds {max_bytes} bytes")
        chunks.append(chunk)


def fetch_discovery_payload(
    *,
    url: str = DISCOVERY_URL,
    timeout: float = 30.0,
    max_bytes: int = DISCOVERY_MAX_BYTES,
) -> tuple[bytes, str]:
    """Fetch the allow-listed discovery feed and return bytes plus final URL."""

    validate_official_url(url, source_id=SOURCE_ID)
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": USER_AGENT},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = _read_bounded(response, max_bytes)
            final_url = str(response.geturl()) if hasattr(response, "geturl") else url
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise GovDiscoveryError(f"discovery download failed: {exc}") from exc
    validate_official_url(final_url, source_id=SOURCE_ID)
    return payload, final_url


def parse_discovery_items(payload: bytes | str) -> list[dict[str, str]]:
    """Parse and minimally validate the rolling government discovery feed."""

    try:
        parsed = json.loads(payload.decode("utf-8") if isinstance(payload, bytes) else payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GovDiscoveryError("discovery feed is not valid UTF-8 JSON") from exc
    if not isinstance(parsed, list):
        raise GovDiscoveryError("discovery feed must be a JSON array")

    items: list[dict[str, str]] = []
    for raw in parsed:
        if not isinstance(raw, Mapping):
            continue
        title = _text(raw.get("TITLE"))
        url = _text(raw.get("URL"))
        published = _normalise_date(raw.get("DOCRELPUBTIME"))
        if not title or not url or published is None:
            continue
        items.append({"title": title, "url": url, "published_at": published.isoformat()})
    return items


def select_window_candidates(
    items: Iterable[Mapping[str, str]],
    start: date,
    end: date,
) -> list[GovPolicyLead]:
    """Select unique, same-host detail URLs in the inclusive date window."""

    if end < start:
        raise ValueError("end must not be before start")
    seen: set[str] = set()
    result: list[GovPolicyLead] = []
    for item in items:
        published = _normalise_date(item.get("published_at"))
        url = _text(item.get("url"))
        title = _text(item.get("title"))
        if published is None or not title or not url or not start <= published <= end:
            continue
        validate_official_url(url, source_id=SOURCE_ID)
        path = urlsplit(url).path.lower()
        if not path.endswith((".htm", ".html")) or url in seen:
            continue
        seen.add(url)
        result.append(GovPolicyLead(title=title, document_url=url, discovered_at=published.isoformat()))
    return result


def _append_unique(path: Path, key: str, record: Mapping[str, Any]) -> bool:
    existing: set[str] = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            value = json.loads(line)
            if isinstance(value, Mapping) and key in value:
                existing.add(str(value[key]))
    if str(record[key]) in existing:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(dict(record), ensure_ascii=False, sort_keys=True))
        handle.write("\n")
    return True


def _failure_record(stage: str, url: str, error: BaseException) -> dict[str, Any]:
    message = str(error)
    failure_id = hashlib.sha256(
        f"{SOURCE_ID}\x1f{stage}\x1f{url}\x1f{message}".encode("utf-8")
    ).hexdigest()
    return {
        "schema_version": 1,
        "failure_id": failure_id,
        "source_id": SOURCE_ID,
        "stage": stage,
        "url": url,
        "error": message,
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "research_only": True,
    }


def _discovery_snapshot(output_dir: Path, payload: bytes, final_url: str) -> dict[str, Any]:
    content_hash = hashlib.sha256(payload).hexdigest()
    relative = Path("discovery") / f"{content_hash}.json"
    raw_path = output_dir / relative
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    if not raw_path.exists():
        raw_path.write_bytes(payload)
    record = {
        "schema_version": 1,
        "source_id": SOURCE_ID,
        "requested_url": DISCOVERY_URL,
        "final_url": final_url,
        "content_hash": content_hash,
        "byte_count": len(payload),
        "raw_path": str(relative).replace("\\", "/"),
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "research_only": True,
        "official_evidence": False,
    }
    _append_unique(output_dir / "gov_cn_policy_discovery.v1.jsonl", "content_hash", record)
    return record


def harvest(
    start: date,
    end: date,
    *,
    output_dir: Path | str = DEFAULT_OUTPUT_DIR,
    max_documents: int = 1000,
    delay_seconds: float = 0.1,
    timeout: float = 30.0,
    retries: int = 2,
    sleep: Any = time.sleep,
    downloader: Any = download_official_snapshot,
    discovery_fetcher: Any = fetch_discovery_payload,
) -> HarvestSummary:
    """Run one bounded government-policy harvest round."""

    if max_documents <= 0:
        raise ValueError("max_documents must be positive")
    if delay_seconds < 0 or retries < 0:
        raise ValueError("delay_seconds and retries must not be negative")
    output_path = Path(output_dir)
    payload, final_url = discovery_fetcher(timeout=timeout)
    discovery_record = _discovery_snapshot(output_path, payload, final_url)
    items = parse_discovery_items(payload)
    leads = select_window_candidates(items, start, end)
    summary = HarvestSummary(discovery_count=len(items), window_candidates=len(leads))
    candidate_path = output_path / OFFICIAL_POLICY_CANDIDATE_MANIFEST.name
    failure_path = output_path / OFFICIAL_POLICY_FAILURE_MANIFEST.name

    for index, lead in enumerate(leads[:max_documents], 1):
        if index > 1 and delay_seconds:
            sleep(delay_seconds)
        try:
            result: SnapshotResult = downloader(
                lead.document_url,
                source_id=SOURCE_ID,
                output_dir=output_path,
                timeout=timeout,
                retries=retries,
            )
            snapshot = result.snapshot
            candidate = {
                "schema_version": 1,
                "candidate_id": snapshot.snapshot_id,
                "source_id": SOURCE_ID,
                "issuer": "中国政府网",
                "index_url": DISCOVERY_URL,
                "document_url": lead.document_url,
                "title": lead.title,
                "published_at": lead.discovered_at,
                "discovery_published_at": lead.discovered_at,
                "document_snapshot_id": snapshot.snapshot_id,
                "attachment_snapshot_ids": [],
                "discovery_snapshot_hash": discovery_record["content_hash"],
                "research_only": True,
                "official_evidence": False,
            }
            written = _append_unique(candidate_path, "candidate_id", candidate)
            summary = HarvestSummary(
                discovery_count=summary.discovery_count,
                window_candidates=summary.window_candidates,
                candidates_written=summary.candidates_written + int(written),
                documents_created=summary.documents_created + int(result.created),
                documents_existing=summary.documents_existing + int(not result.created),
                failures=summary.failures,
                truncated=summary.truncated,
            )
        except Exception as exc:  # one failed page must not hide the rest of the round
            _append_unique(failure_path, "failure_id", _failure_record("document", lead.document_url, exc))
            summary = HarvestSummary(
                discovery_count=summary.discovery_count,
                window_candidates=summary.window_candidates,
                candidates_written=summary.candidates_written,
                documents_created=summary.documents_created,
                documents_existing=summary.documents_existing,
                failures=summary.failures + 1,
                truncated=summary.truncated,
            )
        if index % 25 == 0:
            print(f"  [{index}/{min(len(leads), max_documents)}] {lead.discovered_at} ...")

    if len(leads) > max_documents:
        summary = HarvestSummary(
            discovery_count=summary.discovery_count,
            window_candidates=summary.window_candidates,
            candidates_written=summary.candidates_written,
            documents_created=summary.documents_created,
            documents_existing=summary.documents_existing,
            failures=summary.failures,
            truncated=True,
        )
    return summary


def _date_arg(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must be YYYY-MM-DD") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=_date_arg, required=True)
    parser.add_argument("--end", type=_date_arg, required=True)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--max-documents", type=int, default=1000)
    parser.add_argument("--delay-seconds", type=float, default=0.1)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--retries", type=int, default=2)
    args = parser.parse_args(argv)
    summary = harvest(
        args.start,
        args.end,
        output_dir=args.output_dir,
        max_documents=args.max_documents,
        delay_seconds=args.delay_seconds,
        timeout=args.timeout,
        retries=args.retries,
    )
    print(json.dumps(summary.to_dict(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
