"""Read-only policy-lead discovery adapters."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Iterable, Mapping


SCHEMA_VERSION = 1
CCTV_API_NAME = "news_cctv"
CCTV_SOURCE = "akshare.news_cctv"
CCTV_SOURCE_REF = "https://tv.cctv.com/lm/xwlb"


class PolicyDiscoveryError(RuntimeError):
    """Raised when a discovery source cannot be called or parsed."""


def _normalise_date(value: date | str | None) -> date:
    if value is None:
        return date.today()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()
    try:
        if len(raw) == 8 and raw.isdigit():
            return datetime.strptime(raw, "%Y%m%d").date()
        return date.fromisoformat(raw[:10])
    except ValueError as exc:
        raise ValueError("target_date must be YYYY-MM-DD or YYYYMMDD") from exc


def _text(value: Any) -> str:
    if value is None:
        return ""
    try:
        if value != value:
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def _rows(payload: Any) -> Iterable[Mapping[str, Any]]:
    if payload is None:
        return ()
    if hasattr(payload, "iterrows"):
        return (
            row.to_dict() if hasattr(row, "to_dict") else row
            for _, row in payload.iterrows()
        )
    if isinstance(payload, Mapping):
        return (payload,)
    return (row for row in payload if isinstance(row, Mapping))


def _lead_id(query_date: str, title: str, content: str) -> str:
    identity = "\x1f".join((CCTV_SOURCE, query_date, title, content))
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    return f"lead:{CCTV_SOURCE}:{digest}"


@dataclass(frozen=True)
class PolicyDiscoveryLead:
    """An unverified policy-related news lead from an aggregator."""

    lead_id: str
    query_date: str
    title: str
    content: str
    content_hash: str
    source: str = CCTV_SOURCE
    source_ref: str = CCTV_SOURCE_REF
    api_name: str = CCTV_API_NAME
    document_type: str = "news_transcript"
    document_status: str = "discovery_only"
    discovery_status: str = "unverified"
    research_only: bool = True
    official_evidence: bool = False
    requires_official_verification: bool = True
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "lead_id": self.lead_id,
            "query_date": self.query_date,
            "title": self.title,
            "content": self.content,
            "content_hash": self.content_hash,
            "source": self.source,
            "source_ref": self.source_ref,
            "api_name": self.api_name,
            "document_type": self.document_type,
            "document_status": self.document_status,
            "discovery_status": self.discovery_status,
            "research_only": self.research_only,
            "official_evidence": self.official_evidence,
            "requires_official_verification": self.requires_official_verification,
        }


def fetch_cctv_policy_leads(
    target_date: date | str | None = None,
    *,
    client: Any | None = None,
) -> list[PolicyDiscoveryLead]:
    """Fetch CCTV transcript leads without promoting them to policy evidence.

    The client is injectable for tests. The default lazily imports AKShare,
    so importing this module never makes a network call or requires AKShare.
    """

    query_date = _normalise_date(target_date)
    if client is None:
        try:
            import akshare as client  # type: ignore[no-redef]
        except ImportError as exc:
            raise PolicyDiscoveryError("AKShare is not installed") from exc

    fetcher = getattr(client, CCTV_API_NAME, None)
    if not callable(fetcher):
        raise PolicyDiscoveryError(f"AKShare interface is unavailable: {CCTV_API_NAME}")
    try:
        payload = fetcher(date=query_date.strftime("%Y%m%d"))
    except Exception as exc:
        raise PolicyDiscoveryError(f"AKShare {CCTV_API_NAME} failed: {exc}") from exc

    result: list[PolicyDiscoveryLead] = []
    seen: set[str] = set()
    query_date_text = query_date.isoformat()
    for row in _rows(payload):
        title = _text(row.get("title"))
        content = _text(row.get("content"))
        if not title and not content:
            continue
        lead_id = _lead_id(query_date_text, title, content)
        if lead_id in seen:
            continue
        seen.add(lead_id)
        combined = f"{title}\n{content}".encode("utf-8")
        result.append(
            PolicyDiscoveryLead(
                lead_id=lead_id,
                query_date=query_date_text,
                title=title,
                content=content,
                content_hash=hashlib.sha256(combined).hexdigest(),
            )
        )
    return result


discover_cctv_policy_leads = fetch_cctv_policy_leads
