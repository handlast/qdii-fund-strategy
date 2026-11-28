"""Bounded downloads from explicitly allow-listed official policy sources.

This module stores immutable raw snapshots only.  A downloaded page or
attachment is not promoted to ``PolicyDocument`` because publication and
effective dates still require document-level extraction or review.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urljoin, urlsplit

from core.config import DATA_DIR


SCHEMA_VERSION = 1
OFFICIAL_POLICY_RAW_DIR = DATA_DIR / "raw" / "policy" / "official"
OFFICIAL_POLICY_SNAPSHOT_MANIFEST = OFFICIAL_POLICY_RAW_DIR / "official_snapshots.v1.jsonl"
OFFICIAL_POLICY_CANDIDATE_MANIFEST = OFFICIAL_POLICY_RAW_DIR / "official_policy_candidates.v1.jsonl"
OFFICIAL_POLICY_FAILURE_MANIFEST = OFFICIAL_POLICY_RAW_DIR / "official_batch_failures.v1.jsonl"
DEFAULT_MAX_BYTES = 25 * 1024 * 1024
DEFAULT_TIMEOUT = 30.0
DEFAULT_RETRIES = 2
USER_AGENT = "financial-policy-research/1.0"


class OfficialSourceError(ValueError):
    """Raised when a URL is outside the approved official source boundary."""


class OfficialDownloadError(RuntimeError):
    """Raised when an approved source cannot be downloaded safely."""


@dataclass(frozen=True)
class OfficialPolicySource:
    source_id: str
    issuer: str
    landing_url: str
    allowed_hosts: tuple[str, ...]
    description: str


# Keep the first allow-list small and auditable.  New issuers must be added
# explicitly rather than accepted by a broad ``*.gov.cn`` rule.
OFFICIAL_POLICY_SOURCES: tuple[OfficialPolicySource, ...] = (
    OfficialPolicySource(
        source_id="gov_cn_policy",
        issuer="中国政府网",
        landing_url="https://www.gov.cn/zhengce/",
        allowed_hosts=("www.gov.cn",),
        description="国务院及中央政府公开政策入口",
    ),
    OfficialPolicySource(
        source_id="moa_policy",
        issuer="农业农村部",
        landing_url="https://www.moa.gov.cn/govpublic/",
        allowed_hosts=("www.moa.gov.cn",),
        description="农业农村部政务公开政策入口",
    ),
    OfficialPolicySource(
        source_id="miit_policy",
        issuer="工业和信息化部",
        landing_url="https://www.miit.gov.cn/zwgk/zcwj/",
        allowed_hosts=("www.miit.gov.cn",),
        description="工业和信息化部政策文件入口",
    ),
)
_SOURCE_BY_ID = {source.source_id: source for source in OFFICIAL_POLICY_SOURCES}


@dataclass(frozen=True)
class OfficialPolicySnapshot:
    """Metadata for one immutable response body from an approved source."""

    snapshot_id: str
    source_id: str
    issuer: str
    requested_url: str
    final_url: str
    content_hash: str
    byte_count: int
    media_type: str
    http_status: int | None
    retrieved_at: str
    raw_path: str
    research_only: bool = True
    official_evidence: bool = False
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "snapshot_id": self.snapshot_id,
            "source_id": self.source_id,
            "issuer": self.issuer,
            "requested_url": self.requested_url,
            "final_url": self.final_url,
            "content_hash": self.content_hash,
            "byte_count": self.byte_count,
            "media_type": self.media_type,
            "http_status": self.http_status,
            "retrieved_at": self.retrieved_at,
            "raw_path": self.raw_path,
            "research_only": self.research_only,
            "official_evidence": self.official_evidence,
        }

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "OfficialPolicySnapshot":
        required = (
            "snapshot_id",
            "source_id",
            "issuer",
            "requested_url",
            "final_url",
            "content_hash",
            "byte_count",
            "media_type",
            "http_status",
            "retrieved_at",
            "raw_path",
        )
        try:
            snapshot = cls(
                **{key: value[key] for key in required},
                research_only=value.get("research_only", True),
                official_evidence=value.get("official_evidence", False),
                schema_version=value.get("schema_version", SCHEMA_VERSION),
            )
        except (KeyError, TypeError) as exc:
            raise OfficialDownloadError(f"invalid snapshot manifest record: {exc}") from exc
        if snapshot.schema_version != SCHEMA_VERSION:
            raise OfficialDownloadError(
                f"snapshot schema_version must be {SCHEMA_VERSION}"
            )
        return snapshot


@dataclass(frozen=True)
class SnapshotResult:
    snapshot: OfficialPolicySnapshot
    created: bool
    idempotent: bool


def get_official_source(source_id: str) -> OfficialPolicySource:
    try:
        return _SOURCE_BY_ID[source_id]
    except KeyError as exc:
        raise OfficialSourceError(f"unknown official source: {source_id}") from exc


def validate_official_url(url: str, *, source_id: str) -> OfficialPolicySource:
    """Validate HTTPS, host allow-list, and URL shape before any request."""

    source = get_official_source(source_id)
    if not isinstance(url, str) or not url.strip():
        raise OfficialSourceError("url must be a non-empty string")
    try:
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").lower().rstrip(".")
        port = parsed.port
    except ValueError as exc:
        raise OfficialSourceError(f"invalid URL: {url!r}") from exc
    if parsed.scheme.lower() != "https":
        raise OfficialSourceError("official downloads require HTTPS")
    if parsed.username or parsed.password or port is not None:
        raise OfficialSourceError("URL credentials and explicit ports are not allowed")
    if parsed.fragment:
        raise OfficialSourceError("URL fragments are not download resources")
    if not hostname or hostname not in source.allowed_hosts:
        raise OfficialSourceError(
            f"URL host {hostname!r} is not allow-listed for {source_id}"
        )
    return source


def _content_type(headers: Any) -> str:
    value = headers.get("Content-Type", "") if hasattr(headers, "get") else ""
    return str(value).split(";", 1)[0].strip().lower() or "application/octet-stream"


def _content_length(headers: Any) -> int | None:
    value = headers.get("Content-Length") if hasattr(headers, "get") else None
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _read_bounded(response: Any, *, max_bytes: int) -> bytes:
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")
    declared = _content_length(getattr(response, "headers", {}))
    if declared is not None and declared > max_bytes:
        raise OfficialDownloadError(
            f"response exceeds max_bytes: {declared} > {max_bytes}"
        )
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = response.read(min(64 * 1024, max_bytes - total + 1))
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise OfficialDownloadError(
                f"response exceeds max_bytes: {total} > {max_bytes}"
            )
        chunks.append(chunk)
    return b"".join(chunks)


class _RedirectGuard(urllib.request.HTTPRedirectHandler):
    def __init__(self, source_id: str) -> None:
        self.source_id = source_id

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        target = urljoin(req.full_url, newurl)
        validate_official_url(target, source_id=self.source_id)
        return super().redirect_request(req, fp, code, msg, headers, target)


def _default_opener(source_id: str) -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_RedirectGuard(source_id))


def _retryable(error: BaseException) -> bool:
    if isinstance(error, urllib.error.HTTPError):
        return error.code in {408, 425, 429, 500, 502, 503, 504}
    return isinstance(error, (urllib.error.URLError, TimeoutError, OSError))


def _read_response(
    url: str,
    *,
    source_id: str,
    opener: Any,
    timeout: float,
    max_bytes: int,
) -> tuple[bytes, str, str, int | None]:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "text/html,application/pdf,application/msword,"
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document,*/*;q=0.5",
            "User-Agent": USER_AGENT,
        },
    )
    response = opener.open(request, timeout=timeout)
    try:
        payload = _read_bounded(response, max_bytes=max_bytes)
        final_url = str(response.geturl()) if hasattr(response, "geturl") else url
        media_type = _content_type(getattr(response, "headers", {}))
        status = getattr(response, "status", None)
        if status is None and hasattr(response, "getcode"):
            status = response.getcode()
        return payload, final_url, media_type, status
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()


def _extension(url: str, media_type: str) -> str:
    suffix = Path(urlsplit(url).path).suffix.lower()
    if suffix in {".pdf", ".doc", ".docx", ".html", ".htm", ".txt", ".xml"}:
        return suffix
    guessed = mimetypes.guess_extension(media_type) or ".bin"
    return guessed if guessed in {".pdf", ".doc", ".docx", ".html", ".txt", ".xml"} else ".bin"


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def _manifest_records(path: Path) -> dict[str, OfficialPolicySnapshot]:
    if not path.exists():
        return {}
    records: dict[str, OfficialPolicySnapshot] = {}
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError as exc:
            raise OfficialDownloadError(
                f"invalid official snapshot JSONL at {path}:{line_number}"
            ) from exc
        snapshot = OfficialPolicySnapshot.from_dict(raw)
        prior = records.get(snapshot.snapshot_id)
        if prior is not None and prior.to_dict() != snapshot.to_dict():
            raise OfficialDownloadError(
                f"snapshot_id conflict in manifest: {snapshot.snapshot_id}"
            )
        records[snapshot.snapshot_id] = snapshot
    return records


def _append_manifest(path: Path, snapshot: OfficialPolicySnapshot) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(snapshot.to_dict(), ensure_ascii=False, sort_keys=True))
        handle.write("\n")


def download_official_snapshot(
    url: str,
    *,
    source_id: str,
    output_dir: Path | str = OFFICIAL_POLICY_RAW_DIR,
    manifest_path: Path | str | None = None,
    opener: Any | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    retries: int = DEFAULT_RETRIES,
    max_bytes: int = DEFAULT_MAX_BYTES,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> SnapshotResult:
    """Download exactly one approved URL and append an immutable snapshot."""

    source = validate_official_url(url, source_id=source_id)
    if retries < 0:
        raise ValueError("retries must not be negative")
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    raw_root = Path(output_dir)
    default_manifest = (
        OFFICIAL_POLICY_SNAPSHOT_MANIFEST
        if raw_root == OFFICIAL_POLICY_RAW_DIR
        else raw_root / OFFICIAL_POLICY_SNAPSHOT_MANIFEST.name
    )
    manifest = Path(manifest_path) if manifest_path is not None else default_manifest
    request_opener = opener if opener is not None else _default_opener(source_id)
    last_error: BaseException | None = None
    for attempt in range(retries + 1):
        try:
            payload, final_url, media_type, status = _read_response(
                url,
                source_id=source_id,
                opener=request_opener,
                timeout=timeout,
                max_bytes=max_bytes,
            )
            break
        except Exception as exc:
            last_error = exc
            if not _retryable(exc) or attempt >= retries:
                if isinstance(exc, OfficialDownloadError):
                    raise
                raise OfficialDownloadError(f"official download failed: {exc}") from exc
            sleep(2**attempt)
    else:  # pragma: no cover - the loop either breaks or raises
        raise OfficialDownloadError(f"official download failed: {last_error}")

    content_hash = hashlib.sha256(payload).hexdigest()
    snapshot_id = hashlib.sha256(
        f"{source_id}\x1f{url}\x1f{content_hash}".encode("utf-8")
    ).hexdigest()
    raw_relative = f"{source_id}/{content_hash}{_extension(final_url, media_type)}"
    raw_path = raw_root / raw_relative
    records = _manifest_records(manifest)
    prior = records.get(snapshot_id)
    if prior is not None:
        return SnapshotResult(prior, created=False, idempotent=True)
    if not raw_path.exists():
        _atomic_write(raw_path, payload)
    snapshot = OfficialPolicySnapshot(
        snapshot_id=snapshot_id,
        source_id=source.source_id,
        issuer=source.issuer,
        requested_url=url,
        final_url=final_url,
        content_hash=content_hash,
        byte_count=len(payload),
        media_type=media_type,
        http_status=int(status) if status is not None else None,
        retrieved_at=now().astimezone(timezone.utc).isoformat(),
        raw_path=raw_relative,
    )
    _append_manifest(manifest, snapshot)
    return SnapshotResult(snapshot, created=True, idempotent=False)


def list_official_sources() -> tuple[OfficialPolicySource, ...]:
    return OFFICIAL_POLICY_SOURCES
