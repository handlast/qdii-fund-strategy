"""Bounded historical harvesting for Agriculture Ministry policy indexes."""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urljoin, urlsplit, urlunsplit

from core.official_policy_sources import (
    OFFICIAL_POLICY_CANDIDATE_MANIFEST,
    OFFICIAL_POLICY_FAILURE_MANIFEST,
    OFFICIAL_POLICY_RAW_DIR,
    OfficialDownloadError,
    OfficialPolicySnapshot,
    OfficialSourceError,
    SnapshotResult,
    download_official_snapshot,
    validate_official_url,
)


SCHEMA_VERSION = 1
MOA_POLICY_INDEXES = {
    "files": (
        "https://www.moa.gov.cn/govpublic/37/40/index.htm?id=40",
        "农业农村部文件",
    ),
    "office": (
        "https://www.moa.gov.cn/govpublic/37/41/index.htm?id=41",
        "农业农村部办公厅文件",
    ),
}
DOCUMENT_DATE_PATTERN = re.compile(
    r"/(20[0-9]{2})([0-9]{2})/t(20[0-9]{2})([0-9]{2})([0-9]{2})[_-]"
)
DOCUMENT_EXTENSIONS = {".htm", ".html"}
ATTACHMENT_EXTENSIONS = {
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".zip",
    ".txt",
    ".rtf",
}


class BatchHarvestError(RuntimeError):
    """Raised when a batch configuration or persisted manifest is invalid."""


@dataclass(frozen=True)
class PolicyIndexLink:
    source_id: str
    index_url: str
    document_url: str
    title: str
    published_at: str


@dataclass(frozen=True)
class BatchSummary:
    index_pages: int = 0
    candidates: int = 0
    documents_created: int = 0
    documents_existing: int = 0
    attachments_created: int = 0
    attachments_existing: int = 0
    failures: int = 0
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "index_pages": self.index_pages,
            "candidates": self.candidates,
            "documents_created": self.documents_created,
            "documents_existing": self.documents_existing,
            "attachments_created": self.attachments_created,
            "attachments_existing": self.attachments_existing,
            "failures": self.failures,
            "truncated": self.truncated,
        }


class _AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._current: dict[str, Any] | None = None
        self.links: list[tuple[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            attributes = dict(attrs)
            self._current = {"href": attributes.get("href") or "", "text": []}

    def handle_data(self, data: str) -> None:
        if self._current is not None:
            self._current["text"].append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._current is not None:
            text = " ".join("".join(self._current["text"]).split())
            self.links.append((str(self._current["href"]), text))
            self._current = None


def _parse_links(html: str) -> Iterable[tuple[str, str]]:
    parser = _AnchorParser()
    parser.feed(html)
    return parser.links


def _document_date(url: str) -> date | None:
    match = DOCUMENT_DATE_PATTERN.search(urlsplit(url).path)
    if match is None:
        return None
    return date(
        int(match.group(3)),
        int(match.group(4)),
        int(match.group(5)),
    )


def _page_url(index_url: str, page_number: int) -> str:
    if page_number < 1:
        raise ValueError("page_number must be positive")
    parsed = urlsplit(index_url)
    path = parsed.path
    if not path.endswith("/index.htm"):
        raise ValueError("MOA index URL must end with /index.htm")
    if page_number > 1:
        path = f"{path[:-len('index.htm')]}index_{page_number - 1}.htm"
    return urlunsplit((parsed.scheme, parsed.netloc, path, parsed.query, ""))


def extract_moa_document_links(html: str, index_url: str) -> list[PolicyIndexLink]:
    """Extract dated same-host detail pages from one official MOA index."""

    validate_official_url(index_url, source_id="moa_policy")
    result: list[PolicyIndexLink] = []
    seen: set[str] = set()
    for href, title in _parse_links(html):
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        document_url = urljoin(index_url, href)
        try:
            validate_official_url(document_url, source_id="moa_policy")
        except OfficialSourceError:
            continue
        path = urlsplit(document_url).path.lower()
        published = _document_date(document_url)
        if published is None or Path(path).suffix not in DOCUMENT_EXTENSIONS:
            continue
        if document_url in seen:
            continue
        seen.add(document_url)
        result.append(
            PolicyIndexLink(
                source_id="moa_policy",
                index_url=index_url,
                document_url=document_url,
                title=title,
                published_at=published.isoformat(),
            )
        )
    return result


def extract_attachment_urls(html: str, document_url: str) -> list[str]:
    """Extract same-host document attachments from one detail page."""

    validate_official_url(document_url, source_id="moa_policy")
    result: list[str] = []
    seen: set[str] = set()
    for href, _ in _parse_links(html):
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        attachment_url = urljoin(document_url, href)
        try:
            validate_official_url(attachment_url, source_id="moa_policy")
        except OfficialSourceError:
            continue
        parsed = urlsplit(attachment_url)
        resource = f"{parsed.path}?{parsed.query}".lower()
        if not any(resource.endswith(ext) or f"{ext}?" in resource for ext in ATTACHMENT_EXTENSIONS):
            continue
        if attachment_url not in seen:
            seen.add(attachment_url)
            result.append(attachment_url)
    return result


def _raw_text(output_dir: Path, snapshot: OfficialPolicySnapshot) -> str:
    path = output_dir / snapshot.raw_path
    return path.read_text(encoding="utf-8", errors="replace")


def _append_unique(path: Path, key: str, record: dict[str, Any]) -> bool:
    existing: set[str] = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                value = json.loads(line)
            except json.JSONDecodeError as exc:
                raise BatchHarvestError(f"invalid JSONL: {path}") from exc
            if isinstance(value, dict) and key in value:
                existing.add(str(value[key]))
    if str(record[key]) in existing:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True))
        handle.write("\n")
    return True


def _failure_record(source_id: str, stage: str, url: str, error: BaseException) -> dict[str, Any]:
    message = str(error)
    failure_id = hashlib.sha256(
        f"{source_id}\x1f{stage}\x1f{url}\x1f{message}".encode("utf-8")
    ).hexdigest()
    return {
        "schema_version": SCHEMA_VERSION,
        "failure_id": failure_id,
        "source_id": source_id,
        "stage": stage,
        "url": url,
        "error": message,
        "observed_at": datetime.now(timezone.utc).isoformat(),
    }


def _page_url_candidates(index_url: str, max_pages: int) -> Iterable[str]:
    for page_number in range(1, max_pages + 1):
        yield _page_url(index_url, page_number)


def harvest_moa_policy(
    start: date,
    end: date,
    *,
    category: str = "all",
    output_dir: Path | str = OFFICIAL_POLICY_RAW_DIR,
    max_pages: int = 20,
    max_documents: int = 500,
    max_attachments: int = 1000,
    delay_seconds: float = 0.5,
    download_attachments: bool = True,
    downloader: Callable[..., SnapshotResult] = download_official_snapshot,
    sleep: Callable[[float], None] = time.sleep,
) -> BatchSummary:
    """Harvest a bounded MOA date range from official static index pages."""

    if end < start:
        raise ValueError("end must not be before start")
    if category not in {"all", *MOA_POLICY_INDEXES}:
        raise ValueError(f"unknown MOA category: {category}")
    if max_pages <= 0 or max_documents <= 0 or max_attachments < 0:
        raise ValueError("batch limits must be positive, except max_attachments may be zero")
    if delay_seconds < 0:
        raise ValueError("delay_seconds must not be negative")

    output_path = Path(output_dir)
    candidate_path = output_path / OFFICIAL_POLICY_CANDIDATE_MANIFEST.name
    failure_path = output_path / OFFICIAL_POLICY_FAILURE_MANIFEST.name
    categories = MOA_POLICY_INDEXES if category == "all" else {category: MOA_POLICY_INDEXES[category]}
    summary = BatchSummary()
    seen_documents: set[str] = set()
    request_count = 0
    attachment_count = 0

    def fetch(url: str) -> SnapshotResult:
        nonlocal request_count
        if request_count and delay_seconds:
            sleep(delay_seconds)
        request_count += 1
        return downloader(
            url,
            source_id="moa_policy",
            output_dir=output_path,
        )

    def failed(stage: str, url: str, error: BaseException) -> None:
        nonlocal summary
        _append_unique(failure_path, "failure_id", _failure_record("moa_policy", stage, url, error))
        summary = replace(summary, failures=summary.failures + 1)

    for _, (index_url, _) in categories.items():
        for page_url in _page_url_candidates(index_url, max_pages):
            try:
                index_result = fetch(page_url)
                index_html = _raw_text(output_path, index_result.snapshot)
            except (OfficialDownloadError, OSError, ValueError) as exc:
                failed("index", page_url, exc)
                break
            summary = replace(summary, index_pages=summary.index_pages + 1)
            links = extract_moa_document_links(index_html, page_url)
            if not links:
                break
            page_dates = [date.fromisoformat(link.published_at) for link in links]
            older_than_start = min(page_dates) < start
            for link in links:
                if link.document_url in seen_documents:
                    continue
                seen_documents.add(link.document_url)
                published = date.fromisoformat(link.published_at)
                if published < start or published > end:
                    continue
                if summary.candidates >= max_documents:
                    summary = replace(summary, truncated=True)
                    break
                summary = replace(summary, candidates=summary.candidates + 1)
                try:
                    detail_result = fetch(link.document_url)
                    detail_html = _raw_text(output_path, detail_result.snapshot)
                except (OfficialDownloadError, OSError, ValueError) as exc:
                    failed("document", link.document_url, exc)
                    continue
                document_created = 1 if detail_result.created else 0
                document_existing = 1 if detail_result.created is False else 0
                summary = replace(
                    summary,
                    documents_created=summary.documents_created + document_created,
                    documents_existing=summary.documents_existing + document_existing,
                )
                attachment_ids: list[str] = []
                if download_attachments:
                    for attachment_url in extract_attachment_urls(detail_html, link.document_url):
                        if attachment_count >= max_attachments:
                            summary = replace(summary, truncated=True)
                            break
                        attachment_count += 1
                        try:
                            attachment_result = fetch(attachment_url)
                        except (OfficialDownloadError, OSError, ValueError) as exc:
                            failed("attachment", attachment_url, exc)
                            continue
                        attachment_ids.append(attachment_result.snapshot.snapshot_id)
                        key = "attachments_created" if attachment_result.created else "attachments_existing"
                        summary = replace(summary, **{key: getattr(summary, key) + 1})
                _append_unique(
                    candidate_path,
                    "candidate_id",
                    {
                        "schema_version": SCHEMA_VERSION,
                        "candidate_id": detail_result.snapshot.snapshot_id,
                        "source_id": link.source_id,
                        "issuer": "农业农村部",
                        "index_url": link.index_url,
                        "document_url": link.document_url,
                        "title": link.title,
                        "published_at": link.published_at,
                        "document_snapshot_id": detail_result.snapshot.snapshot_id,
                        "attachment_snapshot_ids": attachment_ids,
                        "research_only": True,
                        "official_evidence": False,
                    },
                )
            if summary.truncated or older_than_start:
                break
    return summary
