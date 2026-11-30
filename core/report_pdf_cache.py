"""Cache the first-page excerpt of a research-report PDF by report ID and URL."""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from pypdf import PdfReader


PDF_HOST = "pdf.dfcfw.com"
PDF_MAX_BYTES = 50 * 1024 * 1024
CACHE_VERSION = 4
EXCERPT_CHARS = 600

_INFO_CODE_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_BODY_MARKERS = (
    "投资要点",
    "核心观点",
    "报告摘要",
    "事件概述",
    "投资建议",
    "核心结论",
    "本报告导读",
    "行业观点",
    "事件描述",
    "事件点评",
    "本周观点",
    "周报观点",
    "⚫",
)
_PAGE_NUMBER_RE = re.compile(r"^\s*\d+\s*/\s*\d+\s*$")
_RISK_CUTOFF_MARKERS = (
    "风险提示",
    "投资风险",
    "免责声明",
    "风险因素",
    "重要声明",
    "法律声明",
    "特别声明",
)
_METADATA_RE = re.compile(
    r"(证券分析师|分析师|登记编码|证书编号|执业证书|联系电话|"
    r"请务必阅读|请仔细阅读|证券研究报告|行业周报|行业点评)"
)


class ReportPdfCacheError(RuntimeError):
    """Raised when a report PDF cannot be fetched or converted to an excerpt."""


def report_pdf_url(info_code: str) -> str:
    code = str(info_code).strip()
    if not code or not _INFO_CODE_RE.fullmatch(code):
        raise ValueError(f"invalid Eastmoney report infoCode: {info_code!r}")
    return f"https://pdf.dfcfw.com/pdf/H3_{code}_1.pdf"


def clean_first_page_text(text: str, max_chars: int = EXCERPT_CHARS) -> str:
    """Keep the first-page thesis and remove common headers/disclaimers."""

    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    normalized = (
        str(text)
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\u00a0", " ")
        .replace("\u3000", " ")
        .replace("\u200b", "")
        .replace("[T able_Summary]", "[Table_Summary]")
        .replace("[Table_Summary]", "")
    )
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in normalized.splitlines()]
    start = next(
        (
            index
            for index, line in enumerate(lines)
            if any(marker in line for marker in _BODY_MARKERS)
        ),
        None,
    )
    if start is None:
        metadata_indexes = [
            index for index, line in enumerate(lines) if _METADATA_RE.search(line)
        ]
        candidate_index = max(metadata_indexes, default=-1) + 1
        while candidate_index < len(lines):
            candidate = re.sub(r"\s+", "", lines[candidate_index])
            if len(candidate) >= 20 and not _PAGE_NUMBER_RE.fullmatch(
                lines[candidate_index]
            ):
                start = candidate_index
                break
            candidate_index += 1
    if start is None:
        raise ReportPdfCacheError("first page has no extractable body paragraph")
    kept: list[str] = []
    for line in lines[start:]:
        if any(marker in line for marker in _RISK_CUTOFF_MARKERS):
            break
        if not line or _PAGE_NUMBER_RE.fullmatch(line):
            continue
        kept.append(line.lstrip("◼▪■ "))
    body = re.sub(r"\s+", " ", " ".join(kept)).strip()
    if not body:
        raise ReportPdfCacheError("first page contains no extractable body text")
    return body[:max_chars]


def extract_first_page_excerpt(
    pdf_bytes: bytes,
    *,
    max_chars: int = EXCERPT_CHARS,
) -> str:
    if len(pdf_bytes) > PDF_MAX_BYTES:
        raise ReportPdfCacheError("report PDF exceeds the configured size limit")
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ReportPdfCacheError("download is not a PDF")
    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
        if not reader.pages:
            raise ReportPdfCacheError("report PDF has no pages")
        page_text = reader.pages[0].extract_text() or ""
    except ReportPdfCacheError:
        raise
    except Exception as exc:
        raise ReportPdfCacheError(f"cannot extract report PDF text: {exc}") from exc
    return clean_first_page_text(page_text, max_chars=max_chars)


def _curl_pdf(url: str, timeout_seconds: int) -> bytes:
    command = [
        "curl.exe",
        "-L",
        "--fail",
        "--silent",
        "--show-error",
        "--connect-timeout",
        "8",
        "--max-time",
        str(timeout_seconds),
        "--max-filesize",
        str(PDF_MAX_BYTES),
        "--output",
        "-",
        url,
    ]
    try:
        result = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_seconds + 5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReportPdfCacheError(f"report PDF download failed: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise ReportPdfCacheError(
            f"curl exited {result.returncode} for {url}: {detail or 'no stderr'}"
        )
    if not result.stdout:
        raise ReportPdfCacheError(f"empty report PDF response: {url}")
    return result.stdout


def _validate_pdf_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != PDF_HOST:
        raise ValueError(f"report PDF URL is outside the allowlisted host: {url}")
    return url


class ReportPdfTextCache:
    """Persist extracted text while optionally retaining download provenance."""

    def __init__(
        self,
        cache_dir: Path,
        *,
        fetcher: Callable[[str], bytes] | None = None,
        extractor: Callable[[bytes], str] = extract_first_page_excerpt,
        timeout_seconds: int = 30,
    ) -> None:
        self.cache_dir = Path(cache_dir)
        self._fetcher = fetcher or (lambda url: _curl_pdf(url, timeout_seconds))
        self._extractor = extractor

    def _path_for(self, report_id: str, source_url: str) -> Path:
        key = hashlib.sha256(f"{report_id}\0{source_url}".encode("utf-8")).hexdigest()
        return self.cache_dir / f"{key}.json"

    def get(
        self, report_id: str, source_url: str | None = None
    ) -> tuple[dict[str, Any], bool]:
        identity = str(report_id).strip()
        if not identity:
            raise ValueError("report_id is required")
        url = _validate_pdf_url(source_url or report_pdf_url(identity))
        path = self._path_for(identity, url)
        if path.is_file():
            try:
                cached = json.loads(path.read_text(encoding="utf-8"))
                if (
                    cached.get("cache_version") == CACHE_VERSION
                    and cached.get("report_id") == identity
                    and cached.get("source_url") == url
                    and str(cached.get("excerpt") or "").strip()
                ):
                    return cached, True
            except (OSError, json.JSONDecodeError, TypeError):
                pass

        pdf = self._fetcher(url)
        excerpt = self._extractor(pdf)
        if not excerpt.strip():
            raise ReportPdfCacheError(f"empty PDF excerpt for report {identity}")
        record = {
            "cache_version": CACHE_VERSION,
            "report_id": identity,
            "source_url": url,
            "fetched_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
            "excerpt_sha256": hashlib.sha256(excerpt.encode("utf-8")).hexdigest(),
            "excerpt_chars": len(excerpt),
            "excerpt": excerpt,
        }
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w",
            dir=self.cache_dir,
            encoding="utf-8",
            newline="\n",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            json.dump(record, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        try:
            os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)
        return record, False
