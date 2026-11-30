"""Research-only historical fund-pool membership.

The current fund classification route is intentionally left in
``core.factor_scope``.  This module is a separate, small store for the
historical contract:

``as_of -> visible official fund report -> effective stock industry mapping``

No value in this module uses a crawl time, file name, file modification time,
or the current date as a public-visibility date.  Records that cannot prove
the required chronology are retained for audit but resolve to
``unknown_scope``.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Any

from core.factor_scope import (
    FUND_IN_SCOPE,
    FUND_NOT_APPLICABLE,
    FUND_SCOPE_UNKNOWN,
    FactorFundScope,
    SCOPE_PARTIAL,
    SCOPE_RESOLVED,
    SCOPE_UNKNOWN,
)


HISTORICAL_AS_OF_START = date(2023, 1, 1)
HISTORICAL_AS_OF_END = date(2026, 8, 30)
HISTORICAL_REPORT_PERIODS = (
    "2022Q4",
    "2023Q1",
    "2023Q2",
    "2023Q3",
    "2023Q4",
    "2024Q1",
    "2024Q2",
    "2024Q3",
    "2024Q4",
    "2025Q1",
    "2025Q2",
    "2025Q3",
    "2025Q4",
    "2026Q1",
    "2026Q2",
)
HISTORICAL_MEMBERSHIP_SCHEMA_VERSION = "fund-pool-asof-v1"
HISTORICAL_MEMBERSHIP_BASIS = "official_fund_holdings_historical_industry_mapping_v1"
HISTORICAL_SCOPE_ROUTING_VERSION = "factor-fund-scope-historical-asof-v1"
HISTORICAL_INDUSTRY_MAPPING_VERSION = "industry-historical-mapping-v1"
PILOT_SELECTION_VERSION = "fund-pool-asof-pilot-v1"
PILOT_SIZE = 100
PILOT_POSITIVE_COUNT = 80
PILOT_UNKNOWN_COUNT = 10
PILOT_NO_POSITIVE_COUNT = 10

OFFICIAL_MANAGER_SOURCE = "manager_official"
OFFICIAL_REGULATOR_SOURCE = "regulator_official"
OFFICIAL_SOURCE_TIERS = frozenset({OFFICIAL_MANAGER_SOURCE, OFFICIAL_REGULATOR_SOURCE})

RESEARCH_FLAGS: dict[str, object] = {
    "research_only": True,
    "gate_unlock": False,
    "production_allowed": False,
}


class HistoricalPoolError(ValueError):
    """Base error for a historical research-pool contract violation."""


class HistoricalPoolConflictError(HistoricalPoolError):
    """Raised when the same immutable identity is given conflicting metadata."""


class PilotSelectionError(HistoricalPoolError):
    """Raised when the deterministic 100-fund pilot cannot be formed."""


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=lambda item: (
            item.isoformat() if isinstance(item, (date, datetime)) else str(item)
        ),
    )


def response_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _raw_hash(value: Any) -> str:
    if isinstance(value, bytes):
        return sha256_bytes(value)
    return response_hash(value)


def _first(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in row:
            return row[name]
    return None


def _parse_date(value: object) -> date | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text or text.lower() in {"nan", "nat", "none", "null"}:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None


def _parse_datetime(value: object) -> datetime | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    text = str(value).strip()
    if not text or text.lower() in {"nan", "nat", "none", "null"}:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


@dataclass(frozen=True)
class _ParsedAsOf:
    value: datetime
    day: date
    text: str
    date_only: bool


def _parse_as_of(value: object) -> _ParsedAsOf | None:
    parsed = _parse_datetime(value)
    if parsed is None:
        return None
    date_only = not isinstance(value, datetime) and not (
        isinstance(value, str) and ("T" in value or "t" in value)
    )
    if date_only:
        parsed = datetime.combine(parsed.date(), time.max)
    text = parsed.date().isoformat() if date_only else parsed.isoformat()
    return _ParsedAsOf(parsed, parsed.date(), text, date_only)


def _date_text(value: date | datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _datetime_text(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def normalize_fund_code(value: object) -> str:
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    if not text.isdigit() or not text or len(text) > 6:
        raise HistoricalPoolError(f"invalid fund code: {value!r}")
    return text.zfill(6)


def normalize_stock_code(value: object) -> str | None:
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    if not text or not text.isdigit() or len(text) > 6:
        return None
    return text.zfill(6)


def normalize_industry_code(value: object) -> str | None:
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    return text if re.fullmatch(r"881\d{3}", text) else None


def normalize_share_class(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip().upper()
    if not text or text in {"NONE", "NULL", "NAN", "UNKNOWN"}:
        return None
    if text.endswith("CLASS"):
        text = text[:-5]
    if text.endswith("类"):
        text = text[:-1]
    return text or None


def _source_tier(value: object) -> str:
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    if (
        text in {"manager", "official_manager", "manager_official", "fund_manager"}
        or "manager" in text
        or "管理人" in text
    ):
        return OFFICIAL_MANAGER_SOURCE
    if (
        text
        in {"csrc", "official", "official_regulator", "regulator", "regulator_official"}
        or "regulator" in text
        or "证监会" in text
        or "披露平台" in text
    ):
        return OFFICIAL_REGULATOR_SOURCE
    if "akshare" in text:
        return "akshare"
    return text or "unknown"


def _source_priority(value: str) -> int:
    return {OFFICIAL_MANAGER_SOURCE: 1, OFFICIAL_REGULATOR_SOURCE: 2}.get(value, 99)


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in {"1", "true", "yes", "y", "是"}


def _datetime_sort_key(value: datetime | None) -> tuple[int, str]:
    if value is None:
        return (0, "")
    if value.tzinfo is None:
        return (1, value.isoformat())
    return (2, value.astimezone(timezone.utc).replace(tzinfo=None).isoformat())


def _period_bounds(period: str) -> tuple[date, date] | None:
    match = re.fullmatch(r"(\d{4})Q([1-4])", period)
    if match is None:
        return None
    year, quarter = int(match.group(1)), int(match.group(2))
    start_month = quarter * 3 - 2
    start = date(year, start_month, 1)
    if quarter == 4:
        next_start = date(year + 1, 1, 1)
    else:
        next_start = date(year, start_month + 3, 1)
    return start, next_start.fromordinal(next_start.toordinal() - 1)


def _identity_key(fund_code: object, share_class: object) -> tuple[str, str | None]:
    return normalize_fund_code(fund_code), normalize_share_class(share_class)


def _chronology_errors(
    report_date: date | None,
    publication_datetime: datetime | None,
    available_datetime: datetime | None,
    as_of: _ParsedAsOf | None = None,
) -> list[str]:
    errors: list[str] = []
    if report_date is None:
        errors.append("report_date_missing")
    if publication_datetime is None:
        errors.append("publication_datetime_missing")
    if available_datetime is None:
        errors.append("available_datetime_missing")
    if publication_datetime is not None and available_datetime is not None:
        if (publication_datetime.tzinfo is None) != (available_datetime.tzinfo is None):
            errors.append("publication_available_timezone_mismatch")
        else:
            try:
                if available_datetime < publication_datetime:
                    errors.append("available_before_publication")
            except TypeError:
                errors.append("publication_available_order_invalid")
    if report_date is not None and publication_datetime is not None:
        report_boundary = datetime.combine(
            report_date, time.min, tzinfo=publication_datetime.tzinfo
        )
        try:
            if publication_datetime < report_boundary:
                errors.append("publication_before_report")
        except TypeError:
            errors.append("report_publication_order_invalid")
    if as_of is not None and available_datetime is not None:
        boundary = as_of.value
        if as_of.date_only and (boundary.tzinfo is None) != (
            available_datetime.tzinfo is None
        ):
            boundary = boundary.replace(tzinfo=available_datetime.tzinfo)
        try:
            if available_datetime > boundary:
                errors.append("available_after_as_of")
        except TypeError:
            errors.append("available_as_of_timezone_mismatch")
    return errors


@dataclass(frozen=True)
class HistoricalHolding:
    """One holding row from an official fund report."""

    stock_code: str | None
    stock_name: str = ""
    weight_pct: float | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "stock_code", normalize_stock_code(self.stock_code))
        weight = self.weight_pct
        if weight is not None:
            try:
                parsed = float(weight)
            except (TypeError, ValueError):
                parsed = None
            object.__setattr__(self, "weight_pct", parsed)
        object.__setattr__(self, "stock_name", str(self.stock_name or "").strip())

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> "HistoricalHolding":
        return cls(
            stock_code=_first(row, "stock_code", "security_code", "code", "股票代码"),
            stock_name=str(
                _first(row, "stock_name", "security_name", "name", "股票名称") or ""
            ),
            weight_pct=_first(
                row, "weight_pct", "weight", "holding_weight", "占净值比例"
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "stock_code": self.stock_code,
            "stock_name": self.stock_name,
            "weight_pct": self.weight_pct,
        }


@dataclass(frozen=True)
class HistoricalIndustryAllocation:
    industry_code: str | None
    weight_pct: float | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "industry_code", normalize_industry_code(self.industry_code)
        )
        weight = self.weight_pct
        if weight is not None:
            try:
                weight = float(weight)
            except (TypeError, ValueError):
                weight = None
        object.__setattr__(self, "weight_pct", weight)

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> "HistoricalIndustryAllocation":
        return cls(
            industry_code=_first(row, "industry_code", "ths_code", "code", "行业代码"),
            weight_pct=_first(row, "weight_pct", "weight", "占净值比例"),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"industry_code": self.industry_code, "weight_pct": self.weight_pct}


@dataclass(frozen=True)
class HistoricalDisclosure:
    """Official quarterly disclosure plus its raw evidence metadata."""

    fund_code: str
    share_class: str | None
    report_period: str
    report_date: date | None
    publication_datetime: datetime | None
    available_datetime: datetime | None
    official_url: str
    original_hash: str
    crawled_at: datetime | None
    source_tier: str
    holdings: tuple[HistoricalHolding, ...] = ()
    holdings_complete: bool = False
    top_n: bool = False
    industry_allocations: tuple[HistoricalIndustryAllocation, ...] = ()
    allocation_complete: bool = False
    round_id: str = ""
    document_id: str = ""
    raw_payload: Any = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "fund_code", normalize_fund_code(self.fund_code))
        object.__setattr__(self, "share_class", normalize_share_class(self.share_class))
        object.__setattr__(self, "report_period", str(self.report_period or "").strip())
        object.__setattr__(self, "report_date", _parse_date(self.report_date))
        object.__setattr__(
            self, "publication_datetime", _parse_datetime(self.publication_datetime)
        )
        object.__setattr__(
            self, "available_datetime", _parse_datetime(self.available_datetime)
        )
        object.__setattr__(self, "crawled_at", _parse_datetime(self.crawled_at))
        object.__setattr__(self, "official_url", str(self.official_url or "").strip())
        object.__setattr__(self, "original_hash", str(self.original_hash or "").strip())
        object.__setattr__(self, "source_tier", _source_tier(self.source_tier))
        object.__setattr__(
            self,
            "holdings",
            tuple(
                item
                if isinstance(item, HistoricalHolding)
                else HistoricalHolding.from_mapping(item)
                for item in (self.holdings or ())
                if isinstance(item, (HistoricalHolding, Mapping))
            ),
        )
        object.__setattr__(
            self,
            "industry_allocations",
            tuple(
                item
                if isinstance(item, HistoricalIndustryAllocation)
                else HistoricalIndustryAllocation.from_mapping(item)
                for item in (self.industry_allocations or ())
                if isinstance(item, (HistoricalIndustryAllocation, Mapping))
            ),
        )
        object.__setattr__(self, "holdings_complete", bool(self.holdings_complete))
        object.__setattr__(self, "top_n", bool(self.top_n))
        object.__setattr__(self, "allocation_complete", bool(self.allocation_complete))

    @classmethod
    def from_mapping(
        cls, row: Mapping[str, Any], *, round_id: str | None = None
    ) -> "HistoricalDisclosure":
        raw_payload = _first(row, "raw_payload", "raw_content", "payload")
        if raw_payload is None:
            raw_payload = dict(row)
        original_hash = str(
            _first(row, "original_hash", "raw_hash", "content_hash", "source_hash")
            or ""
        ).strip()
        if not original_hash:
            original_hash = _raw_hash(raw_payload)
        holdings = _first(row, "holdings", "positions", "top_holdings") or ()
        allocations = _first(row, "industry_allocations", "industry_allocation") or ()
        source_value = _first(row, "source_tier", "source_lane", "source", "publisher")
        return cls(
            fund_code=_first(row, "fund_code", "code"),
            share_class=_first(row, "share_class", "share", "share_classification"),
            report_period=_first(row, "report_period", "period", "quarter"),
            report_date=_first(row, "report_date", "report_end_date"),
            publication_datetime=_first(
                row,
                "publication_datetime",
                "published_at",
                "publication_time",
                "publication_date",
            ),
            available_datetime=_first(
                row,
                "available_datetime",
                "available_at",
                "public_visible_at",
                "visible_at",
            ),
            official_url=_first(row, "official_url", "source_url", "url") or "",
            original_hash=original_hash,
            crawled_at=_first(row, "crawled_at", "crawl_time", "retrieved_at"),
            source_tier=source_value or "unknown",
            holdings=holdings,
            holdings_complete=_as_bool(
                _first(row, "holdings_complete", "full_holdings", "complete")
            ),
            top_n=_as_bool(_first(row, "top_n", "is_top_n", "top_n_only")),
            industry_allocations=allocations,
            allocation_complete=_as_bool(
                _first(row, "allocation_complete", "full_industry_allocation")
            ),
            round_id=str(
                round_id or _first(row, "round_id", "evidence_round") or ""
            ).strip(),
            document_id=str(_first(row, "document_id", "doc_id", "id") or "").strip(),
            raw_payload=raw_payload,
        )

    @property
    def identity(self) -> tuple[str, str | None]:
        return self.fund_code, self.share_class

    @property
    def validation_errors(self) -> tuple[str, ...]:
        errors: list[str] = []
        if self.report_period not in HISTORICAL_REPORT_PERIODS:
            errors.append("report_period_out_of_scope")
        bounds = _period_bounds(self.report_period)
        if self.report_date is None:
            errors.append("report_date_missing")
        elif bounds is not None and not (bounds[0] <= self.report_date <= bounds[1]):
            errors.append("report_date_not_in_report_period")
        errors.extend(
            _chronology_errors(
                self.report_date,
                self.publication_datetime,
                self.available_datetime,
            )
        )
        if self.crawled_at is None:
            errors.append("crawled_at_missing")
        if not self.official_url.lower().startswith(("http://", "https://")):
            errors.append("official_url_missing_or_invalid")
        if not self.original_hash:
            errors.append("original_hash_missing")
        if self.source_tier not in OFFICIAL_SOURCE_TIERS:
            errors.append("non_official_source")
        if self.top_n and self.holdings_complete:
            errors.append("top_n_cannot_be_complete")
        if self.allocation_complete and not self.industry_allocations:
            errors.append("complete_allocation_without_rows")
        return tuple(sorted(set(errors)))

    def visibility_errors(self, as_of: _ParsedAsOf | None) -> tuple[str, ...]:
        errors = list(self.validation_errors)
        if as_of is None:
            errors.append("as_of_invalid")
        else:
            errors.extend(
                _chronology_errors(
                    self.report_date,
                    self.publication_datetime,
                    self.available_datetime,
                    as_of,
                )
            )
        return tuple(sorted(set(errors)))

    def to_dict(self, *, include_raw: bool = True) -> dict[str, Any]:
        result: dict[str, Any] = {
            "fund_code": self.fund_code,
            "share_class": self.share_class,
            "report_period": self.report_period,
            "report_date": _date_text(self.report_date),
            "publication_datetime": _datetime_text(self.publication_datetime),
            "available_datetime": _datetime_text(self.available_datetime),
            "official_url": self.official_url,
            "original_hash": self.original_hash,
            "crawled_at": _datetime_text(self.crawled_at),
            "source_tier": self.source_tier,
            "holdings": [item.to_dict() for item in self.holdings],
            "holdings_complete": self.holdings_complete,
            "top_n": self.top_n,
            "industry_allocations": [
                item.to_dict() for item in self.industry_allocations
            ],
            "allocation_complete": self.allocation_complete,
            "round_id": self.round_id,
            "document_id": self.document_id,
            "validation_errors": list(self.validation_errors),
            **RESEARCH_FLAGS,
        }
        if include_raw:
            result["raw_payload"] = self.raw_payload
        return result


@dataclass(frozen=True)
class FundLifecycle:
    """Validity interval for one fund/share-class identity."""

    fund_code: str
    share_class: str | None
    effective_from: date | None
    effective_to: date | None = None
    status: str = "active"
    source_url: str = ""
    original_hash: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "fund_code", normalize_fund_code(self.fund_code))
        object.__setattr__(self, "share_class", normalize_share_class(self.share_class))
        object.__setattr__(self, "effective_from", _parse_date(self.effective_from))
        object.__setattr__(self, "effective_to", _parse_date(self.effective_to))
        object.__setattr__(self, "status", str(self.status or "active").strip().lower())
        object.__setattr__(self, "source_url", str(self.source_url or "").strip())
        object.__setattr__(self, "original_hash", str(self.original_hash or "").strip())

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> "FundLifecycle":
        raw = dict(row)
        return cls(
            fund_code=_first(raw, "fund_code", "code"),
            share_class=_first(raw, "share_class", "share"),
            effective_from=_first(
                raw, "effective_from", "valid_from", "成立日期", "start_date"
            ),
            effective_to=_first(
                raw, "effective_to", "valid_to", "清盘日期", "end_date"
            ),
            status=str(_first(raw, "status", "lifecycle_status") or "active"),
            source_url=str(_first(raw, "source_url", "official_url", "url") or ""),
            original_hash=str(
                _first(raw, "original_hash", "source_hash", "content_hash")
                or _raw_hash(raw)
            ),
        )

    @property
    def identity(self) -> tuple[str, str | None]:
        return self.fund_code, self.share_class

    @property
    def validation_errors(self) -> tuple[str, ...]:
        errors: list[str] = []
        if self.effective_from is None:
            errors.append("effective_from_missing")
        if (
            self.effective_to is not None
            and self.effective_from is not None
            and self.effective_to <= self.effective_from
        ):
            errors.append("effective_to_not_after_effective_from")
        if self.status not in {
            "active",
            "open",
            "liquidated",
            "merged",
            "converted",
            "inactive",
        }:
            errors.append("lifecycle_status_invalid")
        return tuple(sorted(set(errors)))

    def active_on(self, as_of: date) -> bool:
        if (
            self.validation_errors
            or self.status not in {"active", "open"}
            or self.effective_from is None
        ):
            return False
        return self.effective_from <= as_of and (
            self.effective_to is None or as_of < self.effective_to
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "fund_code": self.fund_code,
            "share_class": self.share_class,
            "effective_from": _date_text(self.effective_from),
            "effective_to": _date_text(self.effective_to),
            "status": self.status,
            "source_url": self.source_url,
            "original_hash": self.original_hash,
            "validation_errors": list(self.validation_errors),
            **RESEARCH_FLAGS,
        }


@dataclass(frozen=True)
class HistoricalIndustryMapping:
    """A stock-to-industry mapping valid on a half-open date interval."""

    stock_code: str | None
    industry_code: str | None
    mapping_effective_from: date | None
    mapping_effective_to: date | None = None
    mapping_version: str = HISTORICAL_INDUSTRY_MAPPING_VERSION
    source: str = ""
    source_url: str = ""
    original_hash: str = ""
    mapping_status: str = "confirmed"
    is_historical_verified: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "stock_code", normalize_stock_code(self.stock_code))
        object.__setattr__(
            self, "industry_code", normalize_industry_code(self.industry_code)
        )
        object.__setattr__(
            self, "mapping_effective_from", _parse_date(self.mapping_effective_from)
        )
        object.__setattr__(
            self, "mapping_effective_to", _parse_date(self.mapping_effective_to)
        )
        object.__setattr__(
            self, "mapping_version", str(self.mapping_version or "").strip()
        )
        object.__setattr__(self, "source", str(self.source or "").strip())
        object.__setattr__(self, "source_url", str(self.source_url or "").strip())
        object.__setattr__(self, "original_hash", str(self.original_hash or "").strip())
        status = str(self.mapping_status or "confirmed").strip().lower()
        object.__setattr__(self, "mapping_status", status)
        object.__setattr__(
            self,
            "is_historical_verified",
            bool(self.is_historical_verified)
            and status not in {"candidate", "unknown"},
        )

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> "HistoricalIndustryMapping":
        raw = dict(row)
        status = str(_first(raw, "mapping_status", "status") or "confirmed")
        verified = _first(
            raw, "is_historical_verified", "verified", "historical_verified"
        )
        if verified is None:
            source_text = (
                str(_first(raw, "source", "source_tier", "publisher") or "")
                .strip()
                .lower()
            )
            source_is_candidate = source_text in {
                "",
                "ths",
                "ths_static",
                "current_static",
                "akshare",
                "candidate",
            }
            verified = (
                status.lower() not in {"candidate", "unknown"}
                and not _as_bool(raw.get("is_candidate"))
                and not source_is_candidate
            )
        return cls(
            stock_code=_first(raw, "stock_code", "security_code", "code"),
            industry_code=_first(raw, "industry_code", "ths_code", "行业代码"),
            mapping_effective_from=_first(
                raw, "mapping_effective_from", "effective_from", "valid_from"
            ),
            mapping_effective_to=_first(
                raw, "mapping_effective_to", "effective_to", "valid_to"
            ),
            mapping_version=str(_first(raw, "mapping_version", "version") or ""),
            source=str(_first(raw, "source", "source_tier", "publisher") or ""),
            source_url=str(_first(raw, "source_url", "official_url", "url") or ""),
            original_hash=str(
                _first(raw, "original_hash", "source_hash", "content_hash")
                or _raw_hash(raw)
            ),
            mapping_status=status,
            is_historical_verified=_as_bool(verified),
        )

    @property
    def validation_errors(self) -> tuple[str, ...]:
        errors: list[str] = []
        if self.stock_code is None:
            errors.append("stock_code_invalid")
        if self.industry_code is None:
            errors.append("industry_code_invalid")
        if self.mapping_effective_from is None:
            errors.append("mapping_effective_from_missing")
        if (
            self.mapping_effective_to is not None
            and self.mapping_effective_from is not None
            and self.mapping_effective_to <= self.mapping_effective_from
        ):
            errors.append("mapping_effective_to_not_after_from")
        if not self.mapping_version:
            errors.append("mapping_version_missing")
        if not self.original_hash:
            errors.append("mapping_original_hash_missing")
        if not self.source_url.lower().startswith(("http://", "https://")):
            errors.append("mapping_source_url_missing_or_invalid")
        if _source_tier(self.source) not in OFFICIAL_SOURCE_TIERS:
            errors.append("mapping_source_not_official")
        if not self.is_historical_verified:
            errors.append("mapping_not_historically_verified")
        return tuple(sorted(set(errors)))

    def valid_on(self, report_date: date) -> bool:
        if self.validation_errors or self.mapping_effective_from is None:
            return False
        return self.mapping_effective_from <= report_date and (
            self.mapping_effective_to is None or report_date < self.mapping_effective_to
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "stock_code": self.stock_code,
            "industry_code": self.industry_code,
            "mapping_effective_from": _date_text(self.mapping_effective_from),
            "mapping_effective_to": _date_text(self.mapping_effective_to),
            "mapping_version": self.mapping_version,
            "source": self.source,
            "source_url": self.source_url,
            "original_hash": self.original_hash,
            "mapping_status": self.mapping_status,
            "is_historical_verified": self.is_historical_verified,
            "validation_errors": list(self.validation_errors),
            **RESEARCH_FLAGS,
        }


@dataclass(frozen=True)
class HistoricalMembershipResolution:
    fund_code: str
    share_class: str | None
    industry_code: str
    membership_status: str
    as_of_status: str
    as_of: str | None = None
    report_period: str | None = None
    report_date: str | None = None
    publication_datetime: str | None = None
    available_datetime: str | None = None
    official_url: str | None = None
    source_tier: str | None = None
    original_hash: str | None = None
    source_hashes: tuple[str, ...] = ()
    industry_mapping_version: str | None = None
    evidence_type: str | None = None
    evidence_complete: bool = False
    evidence_scope: str | None = None
    exclusion_basis: str | None = None
    reason_codes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "fund_code": self.fund_code,
            "share_class": self.share_class,
            "industry_code": self.industry_code,
            "membership_status": self.membership_status,
            "as_of_status": self.as_of_status,
            "as_of": self.as_of,
            "report_period": self.report_period,
            "report_date": self.report_date,
            "publication_datetime": self.publication_datetime,
            "available_datetime": self.available_datetime,
            "official_url": self.official_url,
            "source_tier": self.source_tier,
            "original_hash": self.original_hash,
            "source_hashes": list(self.source_hashes),
            "industry_mapping_version": self.industry_mapping_version,
            "evidence_type": self.evidence_type,
            "evidence_complete": self.evidence_complete,
            "evidence_scope": self.evidence_scope,
            "exclusion_basis": self.exclusion_basis,
            "reason_codes": list(self.reason_codes),
            **RESEARCH_FLAGS,
        }


class HistoricalMembershipStore:
    """In-memory immutable-input store used by the historical research lane.

    The store deliberately separates three inputs: fund lifecycle/ledger,
    official fund reports, and historical stock mappings.  It has no fallback
    to the current static THS dictionary or to AKShare responses.
    """

    def __init__(
        self,
        *,
        disclosures: Iterable[HistoricalDisclosure | Mapping[str, Any]] = (),
        reports: Iterable[HistoricalDisclosure | Mapping[str, Any]] | None = None,
        mappings: Iterable[HistoricalIndustryMapping | Mapping[str, Any]] = (),
        industry_mappings: Iterable[HistoricalIndustryMapping | Mapping[str, Any]]
        | None = None,
        lifecycles: Iterable[FundLifecycle | Mapping[str, Any]] = (),
        fund_lifecycles: Iterable[FundLifecycle | Mapping[str, Any]] | None = None,
        fund_universe: Iterable[object] | Mapping[object, object] | None = None,
        evidence_rounds: Iterable[Mapping[str, Any]] = (),
        mapping_version: str = HISTORICAL_INDUSTRY_MAPPING_VERSION,
    ) -> None:
        self.mapping_version = str(
            mapping_version or HISTORICAL_INDUSTRY_MAPPING_VERSION
        ).strip()
        self._known_identities: set[tuple[str, str | None]] = set()
        self._metadata: dict[tuple[str, str | None], dict[str, str]] = {}
        self._ledger_keys: tuple[tuple[str, str | None], ...] | None = None
        self._lifecycles: dict[tuple[str, str | None], list[FundLifecycle]] = (
            defaultdict(list)
        )
        self._disclosures: list[HistoricalDisclosure] = []
        self._mappings: list[HistoricalIndustryMapping] = []
        self._rounds: list[dict[str, Any]] = []
        for item in fund_lifecycles if fund_lifecycles is not None else lifecycles:
            self.add_lifecycle(item)
        for item in industry_mappings if industry_mappings is not None else mappings:
            self.add_mapping(item)
        for item in reports if reports is not None else disclosures:
            self.add_disclosure(item)
        for item in evidence_rounds:
            self.add_evidence_round(item)
        if fund_universe is not None:
            self.set_ledger(fund_universe)

    @classmethod
    def from_records(
        cls,
        *,
        disclosures: Iterable[HistoricalDisclosure | Mapping[str, Any]] = (),
        mappings: Iterable[HistoricalIndustryMapping | Mapping[str, Any]] = (),
        lifecycles: Iterable[FundLifecycle | Mapping[str, Any]] = (),
        evidence_rounds: Iterable[Mapping[str, Any]] = (),
        mapping_version: str = HISTORICAL_INDUSTRY_MAPPING_VERSION,
    ) -> "HistoricalMembershipStore":
        return cls(
            disclosures=disclosures,
            mappings=mappings,
            lifecycles=lifecycles,
            evidence_rounds=evidence_rounds,
            mapping_version=mapping_version,
        )

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "HistoricalMembershipStore":
        return cls.from_records(
            disclosures=value.get(
                "disclosures", value.get("reports", value.get("evidence", ()))
            )
            or (),
            mappings=value.get("mappings", value.get("industry_mappings", ())) or (),
            lifecycles=value.get("lifecycles", value.get("fund_lifecycles", ())) or (),
            evidence_rounds=value.get("evidence_rounds", value.get("rounds", ())) or (),
            fund_universe=value.get(
                "fund_universe", value.get("ledger", value.get("funds"))
            ),
            mapping_version=str(
                value.get("mapping_version") or HISTORICAL_INDUSTRY_MAPPING_VERSION
            ),
        )

    @property
    def disclosures(self) -> tuple[HistoricalDisclosure, ...]:
        return tuple(self._disclosures)

    @property
    def mappings(self) -> tuple[HistoricalIndustryMapping, ...]:
        return tuple(self._mappings)

    @property
    def lifecycles(self) -> tuple[FundLifecycle, ...]:
        return tuple(item for values in self._lifecycles.values() for item in values)

    @property
    def evidence_rounds(self) -> tuple[dict[str, Any], ...]:
        return tuple(dict(item) for item in self._rounds)

    @property
    def identities(self) -> tuple[tuple[str, str | None], ...]:
        return tuple(
            sorted(self._known_identities, key=lambda item: (item[0], item[1] or ""))
        )

    def register_fund(
        self,
        fund_code: object,
        share_class: object = None,
        *,
        effective_from: object = HISTORICAL_AS_OF_START,
        effective_to: object = None,
        status: str = "active",
        name: str = "",
        fund_type: str = "",
        source_url: str = "",
        original_hash: str = "",
    ) -> FundLifecycle:
        key = _identity_key(fund_code, share_class)
        metadata = self._metadata.setdefault(key, {})
        for field_name, value in (("name", name), ("fund_type", fund_type)):
            text = str(value or "").strip()
            if text and metadata.get(field_name) and metadata[field_name] != text:
                raise HistoricalPoolConflictError(
                    f"fund identity conflict: {key}/{field_name}"
                )
            if text:
                metadata[field_name] = text
        self._known_identities.add(key)
        lifecycle = FundLifecycle(
            key[0],
            key[1],
            _parse_date(effective_from),
            _parse_date(effective_to),
            status,
            source_url,
            original_hash
            or response_hash(
                {
                    "fund_code": key[0],
                    "share_class": key[1],
                    "effective_from": str(effective_from),
                    "effective_to": str(effective_to),
                    "status": status,
                }
            ),
        )
        if lifecycle.validation_errors:
            raise HistoricalPoolError(
                f"invalid lifecycle for {key}: {', '.join(lifecycle.validation_errors)}"
            )
        prior_same = next(
            (
                item
                for item in self._lifecycles[key]
                if item.effective_from == lifecycle.effective_from
                and item.effective_to == lifecycle.effective_to
                and item.status == lifecycle.status
            ),
            None,
        )
        if prior_same is not None:
            if prior_same.original_hash != lifecycle.original_hash:
                raise HistoricalPoolConflictError(f"lifecycle content conflict: {key}")
            return prior_same
        for prior in self._lifecycles[key]:
            prior_end = prior.effective_to or date.max
            current_end = lifecycle.effective_to or date.max
            if (
                lifecycle.effective_from is not None
                and prior.effective_from is not None
            ):
                if (
                    lifecycle.effective_from < prior_end
                    and prior.effective_from < current_end
                ):
                    raise HistoricalPoolConflictError(
                        f"overlapping lifecycle intervals: {key}"
                    )
        self._lifecycles[key].append(lifecycle)
        self._lifecycles[key].sort(
            key=lambda item: (
                item.effective_from or date.min,
                item.effective_to or date.max,
            )
        )
        return lifecycle

    def add_lifecycle(self, item: FundLifecycle | Mapping[str, Any]) -> FundLifecycle:
        return self.register_fund(
            item.fund_code
            if isinstance(item, FundLifecycle)
            else _first(item, "fund_code", "code"),
            item.share_class
            if isinstance(item, FundLifecycle)
            else _first(item, "share_class", "share"),
            effective_from=item.effective_from
            if isinstance(item, FundLifecycle)
            else _first(item, "effective_from", "valid_from", "start_date"),
            effective_to=item.effective_to
            if isinstance(item, FundLifecycle)
            else _first(item, "effective_to", "valid_to", "end_date"),
            status=item.status
            if isinstance(item, FundLifecycle)
            else str(_first(item, "status", "lifecycle_status") or "active"),
            source_url=item.source_url
            if isinstance(item, FundLifecycle)
            else str(_first(item, "source_url", "official_url", "url") or ""),
            original_hash=item.original_hash
            if isinstance(item, FundLifecycle)
            else str(
                _first(item, "original_hash", "source_hash", "content_hash") or ""
            ),
        )

    def add_disclosure(
        self, item: HistoricalDisclosure | Mapping[str, Any]
    ) -> HistoricalDisclosure:
        disclosure = (
            item
            if isinstance(item, HistoricalDisclosure)
            else HistoricalDisclosure.from_mapping(item)
        )
        self._known_identities.add(disclosure.identity)
        for prior in self._disclosures:
            if (
                prior.identity == disclosure.identity
                and prior.original_hash == disclosure.original_hash
            ):
                return prior
        self._disclosures.append(disclosure)
        self._disclosures.sort(
            key=lambda row: (
                row.fund_code,
                row.share_class or "",
                row.report_date or date.min,
                _datetime_sort_key(row.available_datetime),
                row.original_hash,
            )
        )
        return disclosure

    def add_mapping(
        self, item: HistoricalIndustryMapping | Mapping[str, Any]
    ) -> HistoricalIndustryMapping:
        mapping = (
            item
            if isinstance(item, HistoricalIndustryMapping)
            else HistoricalIndustryMapping.from_mapping(item)
        )
        for prior in self._mappings:
            if prior.to_dict() == mapping.to_dict():
                return prior
        self._mappings.append(mapping)
        self._mappings.sort(
            key=lambda row: (
                row.stock_code or "",
                row.mapping_effective_from or date.min,
                row.industry_code or "",
                row.original_hash,
            )
        )
        return mapping

    def add_evidence_round(self, item: Mapping[str, Any]) -> dict[str, Any]:
        value = dict(item)
        round_id = str(value.get("round_id") or value.get("id") or "").strip()
        captured_at = str(
            value.get("captured_at") or value.get("crawl_time") or ""
        ).strip()
        records = value.get("records", value.get("evidence", ())) or ()
        normalized = {
            "round_id": round_id,
            "captured_at": captured_at,
            "source": str(value.get("source") or "").strip(),
            "input_hash": str(value.get("input_hash") or response_hash(records)),
            "records": list(records),
            **RESEARCH_FLAGS,
        }
        key = (normalized["round_id"], normalized["input_hash"])
        for prior in self._rounds:
            if (
                normalized["round_id"]
                and prior.get("round_id") == normalized["round_id"]
                and prior.get("input_hash") != normalized["input_hash"]
            ):
                raise HistoricalPoolConflictError(
                    f"evidence round conflict: {normalized['round_id']}"
                )
        if not any(
            (item.get("round_id"), item.get("input_hash")) == key
            for item in self._rounds
        ):
            self._rounds.append(normalized)
            self._rounds.sort(
                key=lambda row: (str(row["round_id"]), str(row["input_hash"]))
            )
        return normalized

    def set_ledger(
        self, entries: Iterable[object]
    ) -> tuple[tuple[str, str | None], ...]:
        keys: list[tuple[str, str | None]] = []
        if isinstance(entries, Mapping):

            def _mapping_entries() -> Iterable[Mapping[str, Any]]:
                for code, value in entries.items():
                    if isinstance(value, Mapping):
                        yield dict(value, fund_code=code)
                        continue
                    text = str(value or "").strip()
                    share = (
                        text.upper()
                        if text.upper() in {"A", "B", "C", "E", "H"}
                        else None
                    )
                    yield {
                        "fund_code": code,
                        "share_class": share,
                        "fund_name": "" if share else text,
                    }

            iterable = _mapping_entries()
        else:
            iterable = entries
        for item in iterable:
            if isinstance(item, Mapping):
                code = _first(item, "fund_code", "code")
                share = _first(item, "share_class", "share")
                key = _identity_key(code, share)
                effective_from = _first(item, "effective_from", "valid_from")
                effective_to = _first(item, "effective_to", "valid_to")
                name = str(item.get("fund_name") or item.get("name") or "")
                fund_type = str(item.get("fund_type") or "")
                if (
                    key in self._lifecycles
                    and effective_from is None
                    and effective_to is None
                ):
                    metadata = self._metadata.setdefault(key, {})
                    for field_name, value in (("name", name), ("fund_type", fund_type)):
                        if (
                            value
                            and metadata.get(field_name)
                            and metadata[field_name] != value
                        ):
                            raise HistoricalPoolConflictError(
                                f"fund identity conflict: {key}/{field_name}"
                            )
                        if value:
                            metadata[field_name] = value
                    self._known_identities.add(key)
                else:
                    self.register_fund(
                        key[0],
                        key[1],
                        effective_from=effective_from or HISTORICAL_AS_OF_START,
                        effective_to=effective_to,
                        status=str(item.get("status") or "active"),
                        name=name,
                        fund_type=fund_type,
                    )
            elif isinstance(item, (tuple, list)) and len(item) >= 1:
                key = _identity_key(item[0], item[1] if len(item) > 1 else None)
                self._known_identities.add(key)
            elif hasattr(item, "code") or hasattr(item, "fund_code"):
                code = getattr(item, "code", getattr(item, "fund_code", None))
                share = getattr(item, "share_class", None)
                key = _identity_key(code, share)
                self._known_identities.add(key)
                metadata = self._metadata.setdefault(key, {})
                for field_name, value in (
                    ("name", getattr(item, "name", getattr(item, "fund_name", ""))),
                    ("fund_type", getattr(item, "fund_type", "")),
                ):
                    text = str(value or "").strip()
                    if text:
                        metadata.setdefault(field_name, text)
            else:
                key = _identity_key(item, None)
                self._known_identities.add(key)
            keys.append(key)
        self._ledger_keys = tuple(
            sorted(set(keys), key=lambda item: (item[0], item[1] or ""))
        )
        return self._ledger_keys

    def fund_metadata(self, key: tuple[str, str | None]) -> dict[str, str]:
        return dict(self._metadata.get(key, {}))

    def universe_at(self, as_of: object) -> tuple[tuple[str, str | None], ...]:
        parsed = _parse_as_of(as_of)
        if parsed is None or not (
            HISTORICAL_AS_OF_START <= parsed.day <= HISTORICAL_AS_OF_END
        ):
            return ()
        keys = (
            self._ledger_keys
            if self._ledger_keys is not None
            else tuple(self._known_identities)
        )
        result: list[tuple[str, str | None]] = []
        for key in keys:
            intervals = self._lifecycles.get(key, [])
            if not intervals:
                result.append(key)
                continue
            active = [item for item in intervals if item.active_on(parsed.day)]
            if len(active) == 1:
                result.append(key)
            # No active interval or an overlap is fail-closed and omitted from
            # the day ledger.  The store validator exposes the conflict.
        return tuple(sorted(result, key=lambda item: (item[0], item[1] or "")))

    def industry_codes(self) -> tuple[str, ...]:
        values = {
            item.industry_code
            for item in self._mappings
            if item.industry_code is not None
        }
        for disclosure in self._disclosures:
            values.update(
                item.industry_code
                for item in disclosure.industry_allocations
                if item.industry_code is not None
            )
        return tuple(sorted(values))

    def store_validation_errors(self) -> tuple[str, ...]:
        errors: list[str] = []
        for key, intervals in self._lifecycles.items():
            for item in intervals:
                errors.extend(f"{key}: {error}" for error in item.validation_errors)
            for left, right in zip(intervals, intervals[1:]):
                left_end = left.effective_to or date.max
                if right.effective_from is not None and right.effective_from < left_end:
                    errors.append(f"{key}: overlapping_lifecycle_intervals")
        for index, item in enumerate(self._disclosures):
            errors.extend(
                f"disclosure[{index}]: {error}" for error in item.validation_errors
            )
        for index, item in enumerate(self._mappings):
            errors.extend(
                f"mapping[{index}]: {error}" for error in item.validation_errors
            )
        return tuple(sorted(set(errors)))

    def raw_evidence_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        round_by_id = {str(item.get("round_id")): item for item in self._rounds}
        for disclosure in self._disclosures:
            row = disclosure.to_dict(include_raw=True)
            row["industry_mapping_version"] = self.mapping_version
            round_info = round_by_id.get(disclosure.round_id)
            if round_info is not None:
                row["round_captured_at"] = round_info.get("captured_at")
                row["round_input_hash"] = round_info.get("input_hash")
            rows.append(row)
        return rows

    def _visible_report(
        self,
        key: tuple[str, str | None],
        as_of: _ParsedAsOf | None,
    ) -> tuple[HistoricalDisclosure | None, tuple[str, ...]]:
        if as_of is None:
            return None, ("as_of_invalid",)
        candidates = [item for item in self._disclosures if item.identity == key]
        if not candidates:
            return None, ("no_report",)
        visible = [item for item in candidates if not item.visibility_errors(as_of)]
        if not visible:
            if any(
                item.report_date is not None and item.report_date > as_of.day
                for item in candidates
            ):
                return None, ("no_visible_report", "future_report_not_visible")
            return None, ("no_valid_visible_report",)
        latest_report_date = max(
            item.report_date for item in visible if item.report_date is not None
        )
        latest = [item for item in visible if item.report_date == latest_report_date]
        ranked = sorted(
            latest,
            key=lambda item: (
                _source_priority(item.source_tier),
                _datetime_sort_key(item.available_datetime),
                _datetime_sort_key(item.publication_datetime),
                item.original_hash,
            ),
        )
        winner = ranked[0]
        tied = [
            item
            for item in ranked
            if _source_priority(item.source_tier)
            == _source_priority(winner.source_tier)
            and item.available_datetime == winner.available_datetime
            and item.publication_datetime == winner.publication_datetime
        ]
        if len({item.original_hash for item in tied}) > 1:
            return None, ("duplicate_report_conflict",)
        return winner, ()

    def _mapping_for(
        self,
        stock_code: str | None,
        report_date: date,
    ) -> tuple[HistoricalIndustryMapping | None, tuple[str, ...]]:
        if stock_code is None:
            return None, ("stock_code_missing",)
        candidates = [
            item
            for item in self._mappings
            if item.stock_code == stock_code and item.valid_on(report_date)
        ]
        if not candidates:
            return None, ("industry_mapping_unknown",)
        industries = {item.industry_code for item in candidates}
        if len(industries) != 1:
            return None, ("industry_mapping_conflict",)
        return sorted(
            candidates, key=lambda item: (item.mapping_version, item.original_hash)
        )[0], ()

    @staticmethod
    def _number_is_positive(value: float | None) -> bool:
        return (
            value is not None
            and value == value
            and abs(value) != float("inf")
            and value > 0
        )

    def _evaluate_report(
        self,
        report: HistoricalDisclosure,
        requested: tuple[str, ...],
    ) -> dict[str, dict[str, Any]]:
        positive: set[str] = set()
        direct_complete_exclusion: set[str] = set()
        holding_complete_exclusion: set[str] = set()
        unknown: set[str] = set()
        reasons: set[str] = set()
        mapping_hashes: set[str] = set()
        mapping_versions: set[str] = set()

        allocation_invalid = False
        for row in report.industry_allocations:
            if (
                row.industry_code is None
                or row.weight_pct is None
                or row.weight_pct < 0
            ):
                allocation_invalid = True
                continue
            if row.industry_code in requested and self._number_is_positive(
                row.weight_pct
            ):
                positive.add(row.industry_code)
        if report.industry_allocations or report.allocation_complete:
            for code in requested:
                if code in positive:
                    continue
                if report.allocation_complete and not allocation_invalid:
                    direct_complete_exclusion.add(code)
                else:
                    unknown.add(code)
                    reasons.add("industry_allocation_incomplete")

        holding_invalid = False
        unknown_holding_mapping = False
        for holding in report.holdings:
            weight = holding.weight_pct
            if (
                weight is None
                or weight != weight
                or abs(weight) == float("inf")
                or weight < 0
            ):
                holding_invalid = True
                continue
            if weight == 0:
                continue
            mapping, mapping_reasons = self._mapping_for(
                holding.stock_code, report.report_date
            )  # type: ignore[arg-type]
            if mapping is None:
                unknown_holding_mapping = True
                reasons.update(mapping_reasons)
                continue
            mapping_hashes.add(mapping.original_hash)
            mapping_versions.add(mapping.mapping_version)
            if mapping.industry_code in requested and self._number_is_positive(weight):
                positive.add(mapping.industry_code)
        full_holdings = report.holdings_complete and not report.top_n
        if report.holdings or full_holdings or report.top_n:
            for code in requested:
                if code in positive:
                    continue
                if (
                    full_holdings
                    and not holding_invalid
                    and not unknown_holding_mapping
                ):
                    holding_complete_exclusion.add(code)
                else:
                    unknown.add(code)
                    if report.top_n:
                        reasons.add("top_n_cannot_prove_absence")
                    if holding_invalid:
                        reasons.add("holding_weight_unknown")
                    if unknown_holding_mapping:
                        reasons.add("industry_mapping_unknown")

        result: dict[str, dict[str, Any]] = {}
        for code in requested:
            if code in positive:
                status = FUND_IN_SCOPE
                exclusion_basis = None
            elif code in direct_complete_exclusion:
                status = FUND_NOT_APPLICABLE
                exclusion_basis = "complete_industry_allocation"
            elif code in holding_complete_exclusion and code not in unknown:
                status = FUND_NOT_APPLICABLE
                exclusion_basis = "complete_holdings_with_effective_mapping"
            else:
                status = FUND_SCOPE_UNKNOWN
                exclusion_basis = None
            result[code] = {
                "membership_status": status,
                "reasons": tuple(sorted(reasons))
                if status == FUND_SCOPE_UNKNOWN
                else (),
                "evidence_complete": bool(
                    (report.allocation_complete and not allocation_invalid)
                    or (
                        full_holdings
                        and not holding_invalid
                        and not unknown_holding_mapping
                    )
                ),
                "evidence_scope": (
                    "complete_industry_allocation"
                    if report.allocation_complete and not allocation_invalid
                    else "full_holdings"
                    if full_holdings
                    else "top_n"
                    if report.top_n
                    else "partial"
                ),
                "exclusion_basis": exclusion_basis,
                "mapping_hashes": tuple(sorted(mapping_hashes)),
                "mapping_versions": tuple(sorted(mapping_versions)),
            }
        return result

    def resolve_fund_membership(
        self,
        fund_code: object,
        share_class: object,
        industry_code: object,
        as_of: object,
    ) -> HistoricalMembershipResolution:
        code = normalize_fund_code(fund_code)
        share = normalize_share_class(share_class)
        industry = normalize_industry_code(industry_code)
        as_of_parsed = _parse_as_of(as_of)
        as_of_text = as_of_parsed.text if as_of_parsed is not None else None
        if industry is None:
            return HistoricalMembershipResolution(
                code,
                share,
                str(industry_code),
                FUND_SCOPE_UNKNOWN,
                "invalid_industry_code",
                as_of=as_of_text,
                industry_mapping_version=self.mapping_version,
                reason_codes=("invalid_industry_code",),
            )
        if as_of_parsed is None:
            return HistoricalMembershipResolution(
                code,
                share,
                industry,
                FUND_SCOPE_UNKNOWN,
                "invalid_as_of",
                industry_mapping_version=self.mapping_version,
                reason_codes=("as_of_invalid",),
            )
        if not (HISTORICAL_AS_OF_START <= as_of_parsed.day <= HISTORICAL_AS_OF_END):
            return HistoricalMembershipResolution(
                code,
                share,
                industry,
                FUND_SCOPE_UNKNOWN,
                "as_of_out_of_range",
                as_of=as_of_text,
                industry_mapping_version=self.mapping_version,
                reason_codes=("as_of_out_of_range",),
            )
        key = (code, share)
        if key not in self.universe_at(as_of_parsed.day):
            return HistoricalMembershipResolution(
                code,
                share,
                industry,
                FUND_NOT_APPLICABLE,
                "outside_universe",
                as_of=as_of_text,
                industry_mapping_version=self.mapping_version,
                reason_codes=("fund_not_in_as_of_ledger",),
            )
        report, report_reasons = self._visible_report(key, as_of_parsed)
        if report is None:
            return HistoricalMembershipResolution(
                code,
                share,
                industry,
                FUND_SCOPE_UNKNOWN,
                report_reasons[0] if report_reasons else "no_visible_report",
                as_of=as_of_text,
                industry_mapping_version=self.mapping_version,
                reason_codes=report_reasons,
            )
        evaluated = self._evaluate_report(report, (industry,))[industry]
        reasons = tuple(sorted(set(report_reasons).union(evaluated["reasons"])))
        mapping_versions = evaluated["mapping_versions"]
        mapping_version = (
            mapping_versions[0]
            if len(mapping_versions) == 1
            else self.mapping_version
            if not mapping_versions
            else "mixed"
        )
        hashes = tuple(
            sorted({report.original_hash, *evaluated["mapping_hashes"]} - {""})
        )
        if evaluated["membership_status"] == FUND_SCOPE_UNKNOWN:
            if "top_n_cannot_prove_absence" in reasons:
                as_of_status = "top_n_incomplete"
            elif (
                "industry_mapping_unknown" in reasons
                or "industry_mapping_conflict" in reasons
            ):
                as_of_status = "industry_mapping_unknown"
            else:
                as_of_status = "report_incomplete"
        else:
            as_of_status = "report_visible"
        return HistoricalMembershipResolution(
            code,
            share,
            industry,
            evaluated["membership_status"],
            as_of_status,
            as_of=as_of_text,
            report_period=report.report_period,
            report_date=_date_text(report.report_date),
            publication_datetime=_datetime_text(report.publication_datetime),
            available_datetime=_datetime_text(report.available_datetime),
            official_url=report.official_url,
            source_tier=report.source_tier,
            original_hash=report.original_hash,
            source_hashes=hashes,
            industry_mapping_version=mapping_version,
            evidence_type=(
                "industry_allocation"
                if report.industry_allocations
                else "holdings_top_n"
                if report.top_n
                else "holdings_full"
                if report.holdings_complete
                else "holdings"
            ),
            evidence_complete=evaluated["evidence_complete"],
            evidence_scope=evaluated["evidence_scope"],
            exclusion_basis=evaluated["exclusion_basis"],
            reason_codes=reasons,
        )

    def resolve_scope(
        self, industry_codes: Sequence[object], as_of: object
    ) -> FactorFundScope:
        requested: list[str] = []
        reasons: set[str] = set()
        for raw in industry_codes:
            code = normalize_industry_code(raw)
            if code is None:
                reasons.add("invalid_industry_code")
            elif code not in requested:
                requested.append(code)
        requested_tuple = tuple(sorted(requested))
        parsed = _parse_as_of(as_of)
        as_of_text = parsed.text if parsed is not None else None
        if not requested_tuple:
            reasons.add("industry_target_missing")
        if parsed is None:
            reasons.add("as_of_invalid")
        elif not (HISTORICAL_AS_OF_START <= parsed.day <= HISTORICAL_AS_OF_END):
            reasons.add("as_of_out_of_range")
        if reasons.intersection({"as_of_invalid", "as_of_out_of_range"}):
            return FactorFundScope(
                target_kind="industry",
                target_ids=requested_tuple,
                target_names=(),
                industry_codes=requested_tuple,
                fund_codes=(),
                status=SCOPE_UNKNOWN,
                reason_codes=tuple(sorted(reasons)),
                routing_version=HISTORICAL_SCOPE_ROUTING_VERSION,
                membership_basis=HISTORICAL_MEMBERSHIP_BASIS,
                as_of_status="invalid_as_of"
                if parsed is None
                else "as_of_out_of_range",
                as_of=as_of_text,
            )

        identities = self.universe_at(parsed.day) if parsed is not None else ()
        details: list[dict[str, Any]] = []
        in_scope: list[str] = []
        unknown: list[str] = []
        all_metadata: list[HistoricalMembershipResolution] = []
        for identity in identities:
            per_fund = [
                self.resolve_fund_membership(identity[0], identity[1], code, parsed.day)
                for code in requested_tuple
            ]
            all_metadata.extend(per_fund)
            details.extend(item.to_dict() for item in per_fund)
            statuses = {item.membership_status for item in per_fund}
            if FUND_IN_SCOPE in statuses:
                in_scope.append(identity[0])
            elif statuses == {FUND_NOT_APPLICABLE}:
                pass
            else:
                unknown.append(identity[0])
            for item in per_fund:
                reasons.update(item.reason_codes)

        in_scope_tuple = tuple(sorted(set(in_scope)))
        unknown_tuple = tuple(sorted(set(unknown) - set(in_scope_tuple)))
        identity_labels: list[tuple[str, str | None, str]] = []
        for identity in identities:
            per_fund = [
                item
                for item in all_metadata
                if item.fund_code == identity[0] and item.share_class == identity[1]
            ]
            labels = {item.membership_status for item in per_fund}
            if FUND_IN_SCOPE in labels:
                label = FUND_IN_SCOPE
            elif labels and labels == {FUND_NOT_APPLICABLE}:
                label = FUND_NOT_APPLICABLE
            else:
                label = FUND_SCOPE_UNKNOWN
            identity_labels.append((identity[0], identity[1], label))
        if not identities:
            status = SCOPE_UNKNOWN
            reasons.add("ledger_universe_missing")
        elif unknown_tuple and (in_scope_tuple or len(unknown_tuple) < len(identities)):
            status = SCOPE_PARTIAL
        elif unknown_tuple:
            status = SCOPE_UNKNOWN
        elif reasons:
            status = SCOPE_PARTIAL if in_scope_tuple else SCOPE_UNKNOWN
        else:
            status = SCOPE_RESOLVED
        visible_metadata = [item for item in all_metadata if item.report_date]
        report_dates = {item.report_date for item in visible_metadata}
        publication_dates = {item.publication_datetime for item in visible_metadata}
        available_dates = {item.available_datetime for item in visible_metadata}
        source_hashes = tuple(
            sorted(
                {
                    value
                    for item in all_metadata
                    for value in item.source_hashes
                    if value
                }
            )
        )
        versions = {
            item.industry_mapping_version
            for item in all_metadata
            if item.industry_mapping_version
        }
        as_of_statuses = {item.as_of_status for item in all_metadata}
        if not identities:
            as_of_status = "ledger_universe_missing"
        elif unknown_tuple:
            as_of_status = "partial"
        elif as_of_statuses:
            as_of_status = "resolved"
        else:
            as_of_status = "no_membership_records"
        return FactorFundScope(
            target_kind="industry",
            target_ids=requested_tuple,
            target_names=(),
            industry_codes=requested_tuple,
            fund_codes=in_scope_tuple,
            status=status,
            reason_codes=tuple(sorted(reasons)),
            routing_version=HISTORICAL_SCOPE_ROUTING_VERSION,
            membership_basis=HISTORICAL_MEMBERSHIP_BASIS,
            unknown_fund_codes=unknown_tuple,
            as_of_status=as_of_status,
            as_of=as_of_text,
            report_date=next(iter(report_dates)) if len(report_dates) == 1 else None,
            publication_datetime=next(iter(publication_dates))
            if len(publication_dates) == 1
            else None,
            available_datetime=next(iter(available_dates))
            if len(available_dates) == 1
            else None,
            source_hashes=source_hashes,
            industry_mapping_version=next(iter(versions))
            if len(versions) == 1
            else "mixed"
            if versions
            else None,
            as_of_details=tuple(details),
            fund_identity_labels=tuple(identity_labels),
        )


HistoricalFundPoolStore = HistoricalMembershipStore


def _coerce_store(value: object) -> HistoricalMembershipStore:
    if isinstance(value, HistoricalMembershipStore):
        return value
    if isinstance(value, Mapping):
        return HistoricalMembershipStore.from_mapping(value)
    if hasattr(value, "resolve_scope"):
        return value  # type: ignore[return-value]
    raise HistoricalPoolError(
        "membership_store must be a HistoricalMembershipStore or mapping"
    )


def resolve_historical_industry_scope(
    industry_codes: Sequence[object],
    as_of: object,
    *,
    membership_store: object,
) -> FactorFundScope:
    """Return the historical ``in_scope/not_applicable/unknown_scope`` route."""

    store = _coerce_store(membership_store)
    return store.resolve_scope(industry_codes, as_of)


def _as_of_dates(values: Sequence[object]) -> tuple[_ParsedAsOf, ...]:
    parsed: dict[str, _ParsedAsOf] = {}
    for value in values:
        item = _parse_as_of(value)
        if item is None:
            raise HistoricalPoolError(f"invalid as_of date: {value!r}")
        if not (HISTORICAL_AS_OF_START <= item.day <= HISTORICAL_AS_OF_END):
            raise HistoricalPoolError(
                f"as_of outside fixed range: {item.day.isoformat()}"
            )
        parsed[item.day.isoformat()] = item
    if not parsed:
        raise HistoricalPoolError("at least one as_of date is required")
    return tuple(parsed[key] for key in sorted(parsed))


def build_asof_artifacts(
    membership_store: object,
    as_of_dates: Sequence[object],
    *,
    industry_codes: Sequence[object] = (),
    ledger_universe: Iterable[object] | Mapping[object, object] | None = None,
    pilot_selection: Mapping[str, Any] | Sequence[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the independent raw-evidence, membership, and coverage payloads."""

    store = _coerce_store(membership_store)
    if ledger_universe is not None:
        store.set_ledger(ledger_universe)
    dates = _as_of_dates(as_of_dates)
    codes: list[str] = []
    for raw in industry_codes or store.industry_codes():
        normalized = normalize_industry_code(raw)
        if normalized is None:
            raise HistoricalPoolError(
                f"invalid industry code in artifact target: {raw!r}"
            )
        if normalized not in codes:
            codes.append(normalized)
    if not codes:
        raise HistoricalPoolError("at least one industry code is required")
    codes_tuple = tuple(sorted(codes))

    membership_rows: list[dict[str, Any]] = []
    coverage_rows: list[dict[str, Any]] = []
    for parsed in dates:
        identities = store.universe_at(parsed.day)
        for code in codes_tuple:
            counts: Counter[str] = Counter()
            for identity in identities:
                result = store.resolve_fund_membership(
                    identity[0], identity[1], code, parsed.day
                )
                counts[result.membership_status] += 1
                metadata = store.fund_metadata(identity)
                membership_rows.append(
                    {
                        "as_of": parsed.day.isoformat(),
                        "fund_code": identity[0],
                        "share_class": identity[1],
                        "fund_name": metadata.get("name", ""),
                        "fund_type": metadata.get("fund_type", ""),
                        "industry_code": code,
                        "membership_status": result.membership_status,
                        "as_of_status": result.as_of_status,
                        "report_period": result.report_period,
                        "report_date": result.report_date,
                        "publication_datetime": result.publication_datetime,
                        "available_datetime": result.available_datetime,
                        "official_url": result.official_url,
                        "source_tier": result.source_tier,
                        "original_hash": result.original_hash,
                        "source_hash": result.source_hashes[0]
                        if result.source_hashes
                        else None,
                        "source_hashes_json": canonical_json(
                            list(result.source_hashes)
                        ),
                        "industry_mapping_version": result.industry_mapping_version,
                        "evidence_type": result.evidence_type,
                        "evidence_complete": result.evidence_complete,
                        "evidence_scope": result.evidence_scope,
                        "exclusion_basis": result.exclusion_basis,
                        "reason_codes_json": canonical_json(list(result.reason_codes)),
                        **RESEARCH_FLAGS,
                    }
                )
            universe_count = len(identities)
            accounted = (
                counts[FUND_IN_SCOPE]
                + counts[FUND_NOT_APPLICABLE]
                + counts[FUND_SCOPE_UNKNOWN]
            )
            coverage_rows.append(
                {
                    "as_of": parsed.day.isoformat(),
                    "industry_code": code,
                    "ledger_universe_count": universe_count,
                    "in_scope_count": counts[FUND_IN_SCOPE],
                    "not_applicable_count": counts[FUND_NOT_APPLICABLE],
                    "unknown_count": counts[FUND_SCOPE_UNKNOWN],
                    "accounted_count": accounted,
                    "accounting_complete": accounted == universe_count,
                    "known_count": counts[FUND_IN_SCOPE] + counts[FUND_NOT_APPLICABLE],
                    "known_coverage_rate": round(
                        (counts[FUND_IN_SCOPE] + counts[FUND_NOT_APPLICABLE])
                        / universe_count,
                        6,
                    )
                    if universe_count
                    else 0.0,
                    "unknown_rate": round(
                        counts[FUND_SCOPE_UNKNOWN] / universe_count, 6
                    )
                    if universe_count
                    else 0.0,
                    "membership_basis": HISTORICAL_MEMBERSHIP_BASIS,
                    **RESEARCH_FLAGS,
                }
            )

    bundle: dict[str, Any] = {
        "evidence_rounds": store.raw_evidence_rows(),
        "membership_rows": membership_rows,
        "coverage_rows": coverage_rows,
        "manifest": {
            "schema_version": HISTORICAL_MEMBERSHIP_SCHEMA_VERSION,
            "membership_basis": HISTORICAL_MEMBERSHIP_BASIS,
            "routing_version": HISTORICAL_SCOPE_ROUTING_VERSION,
            "industry_mapping_version": store.mapping_version,
            "as_of_start": HISTORICAL_AS_OF_START.isoformat(),
            "as_of_end": HISTORICAL_AS_OF_END.isoformat(),
            "as_of_dates": [item.day.isoformat() for item in dates],
            "report_periods": list(HISTORICAL_REPORT_PERIODS),
            "ledger": {
                "identity_count": len(store.identities),
                "universe_count_by_as_of": {
                    item.day.isoformat(): len(store.universe_at(item.day))
                    for item in dates
                },
                "identity_hash": response_hash(
                    [
                        {"fund_code": code, "share_class": share}
                        for code, share in store.identities
                    ]
                ),
            },
            "inputs": {
                "disclosure_count": len(store.disclosures),
                "disclosure_hash": response_hash(store.raw_evidence_rows()),
                "mapping_count": len(store.mappings),
                "mapping_hash": response_hash(
                    [item.to_dict() for item in store.mappings]
                ),
                "lifecycle_count": len(store.lifecycles),
                "lifecycle_hash": response_hash(
                    [item.to_dict() for item in store.lifecycles]
                ),
                "evidence_round_count": len(store.evidence_rounds),
                "store_validation_error_count": len(store.store_validation_errors()),
            },
            "pilot_selection": (
                dict(pilot_selection)
                if isinstance(pilot_selection, Mapping)
                else {"rows": list(pilot_selection)}
                if pilot_selection is not None
                else None
            ),
            "coverage": {
                "membership_row_count": len(membership_rows),
                "coverage_row_count": len(coverage_rows),
                "industry_code_count": len(codes_tuple),
                "all_rows_research_only": True,
            },
            "historical_membership_proven": False,
            **RESEARCH_FLAGS,
        },
    }
    errors = validate_asof_artifacts(bundle)
    bundle["manifest"]["checks"] = {
        "partition_complete": not any(
            error.startswith("coverage partition") for error in errors
        ),
        "no_future_disclosure_selected": not any("future" in error for error in errors),
        "chronology_valid": not any(
            "chronology" in error or "future" in error for error in errors
        ),
        "top_n_fail_closed": not any("top_n" in error for error in errors),
        "mapping_effective_intervals_valid": not any(
            "mapping" in error for error in errors
        ),
        "fund_code_share_class_consistent": not any(
            "identity" in error for error in errors
        ),
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }
    if errors:
        raise HistoricalPoolError("invalid as-of artifacts: " + "; ".join(errors[:10]))
    return bundle


def _row_chronology_errors(row: Mapping[str, Any]) -> tuple[str, ...]:
    as_of = _parse_as_of(row.get("as_of"))
    return tuple(
        sorted(
            set(
                _chronology_errors(
                    _parse_date(row.get("report_date")),
                    _parse_datetime(row.get("publication_datetime")),
                    _parse_datetime(row.get("available_datetime")),
                    as_of,
                )
            )
        )
    )


def validate_asof_artifacts(bundle: Mapping[str, Any]) -> list[str]:
    """Return structural errors; unknown evidence is a valid fail-closed row."""

    errors: list[str] = []
    membership_rows = list(bundle.get("membership_rows", ()))
    coverage_rows = list(bundle.get("coverage_rows", ()))
    coverage_by_key: dict[tuple[str, str], Mapping[str, Any]] = {}
    for row in coverage_rows:
        key = (str(row.get("as_of") or ""), str(row.get("industry_code") or ""))
        if key in coverage_by_key:
            errors.append(f"duplicate coverage row: {key}")
        coverage_by_key[key] = row
        try:
            parsed = _parse_as_of(row.get("as_of"))
            if parsed is None or not (
                HISTORICAL_AS_OF_START <= parsed.day <= HISTORICAL_AS_OF_END
            ):
                errors.append(f"coverage as_of out of range: {key}")
        except Exception:
            errors.append(f"coverage as_of invalid: {key}")
        counts = tuple(
            int(row.get(name) or 0)
            for name in ("in_scope_count", "not_applicable_count", "unknown_count")
        )
        if sum(counts) != int(row.get("ledger_universe_count") or 0):
            errors.append(f"coverage partition incomplete: {key}")

    seen_memberships: set[tuple[str, str, str, str | None]] = set()
    members_by_key: Counter[tuple[str, str]] = Counter()
    for row in membership_rows:
        as_of = str(row.get("as_of") or "")
        industry = str(row.get("industry_code") or "")
        fund = str(row.get("fund_code") or "")
        share = normalize_share_class(row.get("share_class"))
        key = (as_of, industry, fund, share)
        if key in seen_memberships:
            errors.append(f"duplicate membership row: {key}")
        seen_memberships.add(key)
        members_by_key[(as_of, industry)] += 1
        if row.get("membership_status") not in {
            FUND_IN_SCOPE,
            FUND_NOT_APPLICABLE,
            FUND_SCOPE_UNKNOWN,
        }:
            errors.append(f"invalid membership status: {key}")
        if row.get("membership_status") == FUND_NOT_APPLICABLE:
            if row.get("evidence_scope") == "top_n" or not row.get("exclusion_basis"):
                errors.append(f"not_applicable without complete exclusion: {key}")
        if any(
            row.get(field)
            for field in ("report_date", "publication_datetime", "available_datetime")
        ):
            chronology = _row_chronology_errors(row)
            if chronology:
                errors.extend(
                    f"membership chronology {key}: {item}" for item in chronology
                )
        if row.get("membership_status") in {FUND_IN_SCOPE, FUND_NOT_APPLICABLE}:
            if not row.get("official_url") or not row.get("source_hashes_json"):
                errors.append(f"resolved membership missing official evidence: {key}")
            if _source_tier(row.get("source_tier")) not in OFFICIAL_SOURCE_TIERS:
                errors.append(f"resolved membership source is not official: {key}")
        if not row.get("industry_mapping_version"):
            errors.append(f"membership mapping version missing: {key}")
        if (
            row.get("research_only") is not True
            or row.get("gate_unlock") is not False
            or row.get("production_allowed") is not False
        ):
            errors.append(f"membership research flags invalid: {key}")
    for key, row in coverage_by_key.items():
        if members_by_key[key] != int(row.get("ledger_universe_count") or 0):
            errors.append(f"coverage membership partition incomplete: {key}")
    return sorted(set(errors))


@dataclass(frozen=True)
class PilotSelection:
    run_id: str
    rows: tuple[dict[str, Any], ...]
    current_roster_count: int
    current_roster_hash: str
    current_manifest_hash: str | None
    observed_industry_codes: tuple[str, ...]

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(str(row["fund_code"]) for row in self.rows)

    @property
    def fund_count(self) -> int:
        return len(self.rows)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": PILOT_SELECTION_VERSION,
            "run_id": self.run_id,
            "fund_count": self.fund_count,
            "current_roster_count": self.current_roster_count,
            "current_roster_hash": self.current_roster_hash,
            "current_manifest_hash": self.current_manifest_hash,
            "observed_industry_codes": list(self.observed_industry_codes),
            "rows": [dict(row) for row in self.rows],
            **RESEARCH_FLAGS,
        }

    def __getitem__(self, key: str) -> Any:
        return self.to_dict()[key]


def _read_only_db(path: Path) -> sqlite3.Connection:
    if not path.exists():
        raise PilotSelectionError(f"classification database not found: {path}")
    connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def select_pilot_funds(
    db_path: Path | str,
    run_id: str,
    *,
    positive_count: int = PILOT_POSITIVE_COUNT,
    unknown_count: int = PILOT_UNKNOWN_COUNT,
    no_positive_count: int = PILOT_NO_POSITIVE_COUNT,
    expected_roster_count: int | None = None,
) -> PilotSelection:
    """Deterministically select 80 positive, 10 unknown, and 10 no-positive funds."""

    path = Path(db_path)
    with _read_only_db(path) as connection:
        run = connection.execute(
            "SELECT * FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if run is None:
            raise PilotSelectionError(f"current classification run not found: {run_id}")
        roster_rows = connection.execute(
            "SELECT * FROM fund_roster WHERE run_id = ? ORDER BY fund_code", (run_id,)
        ).fetchall()
        roster = {str(row["fund_code"]): dict(row) for row in roster_rows}
        if expected_roster_count is not None and len(roster) != expected_roster_count:
            raise PilotSelectionError(
                f"current roster count {len(roster)} != expected {expected_roster_count}"
            )
        latest_rows = connection.execute(
            """
            SELECT fund_code, classification_id, status, evidence_type,
                   evidence_complete, report_date, source, response_hash
            FROM (
                SELECT fc.*, ROW_NUMBER() OVER (
                    PARTITION BY fund_code ORDER BY revision DESC, classification_id DESC
                ) AS rn
                FROM fund_classifications AS fc WHERE run_id = ?
            ) WHERE rn = 1
            """,
            (run_id,),
        ).fetchall()
        latest = {str(row["fund_code"]): dict(row) for row in latest_rows}
        if set(latest) != set(roster):
            raise PilotSelectionError("current roster/classification identity mismatch")
        exposures_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in connection.execute(
            "SELECT classification_id, industry_code, weight_pct FROM fund_industry_exposures WHERE run_id = ?",
            (run_id,),
        ):
            exposures_by_id[str(row["classification_id"])].append(dict(row))

        positive_by_fund: dict[str, dict[str, float]] = {}
        for fund_code, classification in latest.items():
            positive: dict[str, float] = {}
            for row in exposures_by_id.get(
                str(classification["classification_id"]), ()
            ):
                try:
                    weight = float(row["weight_pct"])
                except (TypeError, ValueError):
                    continue
                if weight > 0:
                    code = normalize_industry_code(row["industry_code"])
                    if code is not None:
                        positive[code] = max(positive.get(code, 0.0), weight)
            if positive:
                positive_by_fund[fund_code] = positive
        observed = tuple(
            sorted({code for values in positive_by_fund.values() for code in values})
        )
        if len(positive_by_fund) < positive_count:
            raise PilotSelectionError(
                "not enough funds with positive industry exposure"
            )

        selected_positive: list[str] = []
        uncovered = set(observed)
        candidates = set(positive_by_fund)
        while uncovered:
            scored = sorted(
                candidates - set(selected_positive),
                key=lambda code: (
                    -len(uncovered.intersection(positive_by_fund[code])),
                    -sum(positive_by_fund[code].get(item, 0.0) for item in uncovered),
                    code,
                ),
            )
            if not scored or not uncovered.intersection(positive_by_fund[scored[0]]):
                break
            chosen = scored[0]
            selected_positive.append(chosen)
            uncovered.difference_update(positive_by_fund[chosen])
        if uncovered:
            raise PilotSelectionError(
                "positive pilot cannot cover observed industries: "
                + ",".join(sorted(uncovered))
            )
        for code in sorted(candidates - set(selected_positive)):
            if len(selected_positive) >= positive_count:
                break
            selected_positive.append(code)
        if len(selected_positive) != positive_count:
            raise PilotSelectionError("not enough distinct positive funds for pilot")

        unknown_candidates = sorted(
            code
            for code, row in latest.items()
            if str(row["status"]) == "unknown" and code not in selected_positive
        )
        if len(unknown_candidates) < unknown_count:
            raise PilotSelectionError(
                "not enough current classification unknown funds for pilot"
            )
        selected_unknown = unknown_candidates[:unknown_count]

        no_positive_candidates = sorted(
            code
            for code, row in latest.items()
            if code not in selected_positive
            and code not in selected_unknown
            and str(row["status"]) not in {"unknown", "failed"}
            and code not in positive_by_fund
        )
        if len(no_positive_candidates) < no_positive_count:
            raise PilotSelectionError(
                "not enough classified funds without positive exposure for pilot"
            )
        selected_no_positive = no_positive_candidates[:no_positive_count]

        selected_rows: list[dict[str, Any]] = []
        groups = (
            (selected_positive, "positive_exposure"),
            (selected_unknown, "unknown_classification"),
            (selected_no_positive, "classified_without_confirmed_positive_exposure"),
        )
        for group_codes, category in groups:
            for code in group_codes:
                roster_row = roster[code]
                selected_rows.append(
                    {
                        "fund_code": code,
                        "share_class": roster_row.get("share_class"),
                        "fund_name": roster_row.get("fund_name", ""),
                        "fund_type": roster_row.get("fund_type", ""),
                        "selection_category": category,
                        "current_classification_status": latest[code]["status"],
                        "current_classification_evidence_type": latest[code][
                            "evidence_type"
                        ],
                        "current_response_hash": latest[code]["response_hash"],
                        "current_positive_industry_codes": list(
                            sorted(positive_by_fund.get(code, {}))
                        ),
                        "current_positive_industry_codes_json": canonical_json(
                            sorted(positive_by_fund.get(code, {}))
                        ),
                        **RESEARCH_FLAGS,
                    }
                )
        if len(selected_rows) != positive_count + unknown_count + no_positive_count:
            raise PilotSelectionError(
                "pilot selection is not exactly 100 distinct rows"
            )
        codes = [str(row["fund_code"]) for row in selected_rows]
        if len(codes) != len(set(codes)):
            raise PilotSelectionError("pilot selection contains duplicate fund codes")
        return PilotSelection(
            run_id=run_id,
            rows=tuple(selected_rows),
            current_roster_count=len(roster),
            current_roster_hash=response_hash(sorted(roster)),
            current_manifest_hash=str(run["manifest_hash"] or "") or None,
            observed_industry_codes=observed,
        )


def write_pilot_selection(
    output_dir: Path | str,
    selection: PilotSelection,
    *,
    force: bool = False,
) -> dict[str, Path]:
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    paths = {
        "selection": output / "fund_pool_pilot_selection.csv",
        "manifest": output / "fund_pool_pilot_manifest.json",
    }
    if not force:
        existing = [str(path) for path in paths.values() if path.exists()]
        if existing:
            raise PilotSelectionError(
                "output exists; pass --force: " + ", ".join(existing)
            )
    fields = list(selection.rows[0]) if selection.rows else ["fund_code"]
    with paths["selection"].open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(selection.rows)
    payload = selection.to_dict()
    payload["outputs"] = {
        "selection": {
            "path": str(paths["selection"]),
            "sha256": sha256_bytes(paths["selection"].read_bytes()),
            "rows": len(selection.rows),
        }
    }
    paths["manifest"].write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return paths


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(canonical_json(row) + "\n")


def _write_csv_rows(
    path: Path, rows: Sequence[Mapping[str, Any]], fields: Sequence[str]
) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=list(fields), extrasaction="ignore", lineterminator="\n"
        )
        writer.writeheader()
        writer.writerows(rows)


def write_asof_artifacts(
    output_dir: Path | str,
    bundle: Mapping[str, Any],
    *,
    force: bool = False,
) -> dict[str, Path]:
    """Write the four independent research-only historical artifacts."""

    errors = validate_asof_artifacts(bundle)
    if errors:
        raise HistoricalPoolError(
            "refusing invalid as-of artifacts: " + "; ".join(errors[:10])
        )
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    paths = {
        "evidence": output / "disclosure_evidence_rounds.jsonl",
        "membership": output / "fund_pool_membership_asof.csv",
        "coverage": output / "industry_pool_coverage_asof.csv",
        "manifest": output / "fund_pool_asof_manifest.json",
    }
    if not force:
        existing = [str(path) for path in paths.values() if path.exists()]
        if existing:
            raise HistoricalPoolError(
                "output exists; pass --force: " + ", ".join(existing)
            )

    _write_jsonl(paths["evidence"], bundle.get("evidence_rounds", ()))
    membership_fields = (
        "as_of",
        "fund_code",
        "share_class",
        "fund_name",
        "fund_type",
        "industry_code",
        "membership_status",
        "as_of_status",
        "report_period",
        "report_date",
        "publication_datetime",
        "available_datetime",
        "official_url",
        "source_tier",
        "original_hash",
        "source_hash",
        "source_hashes_json",
        "industry_mapping_version",
        "evidence_type",
        "evidence_complete",
        "evidence_scope",
        "exclusion_basis",
        "reason_codes_json",
        "research_only",
        "gate_unlock",
        "production_allowed",
    )
    coverage_fields = (
        "as_of",
        "industry_code",
        "ledger_universe_count",
        "in_scope_count",
        "not_applicable_count",
        "unknown_count",
        "accounted_count",
        "accounting_complete",
        "known_count",
        "known_coverage_rate",
        "unknown_rate",
        "membership_basis",
        "research_only",
        "gate_unlock",
        "production_allowed",
    )
    _write_csv_rows(
        paths["membership"], list(bundle.get("membership_rows", ())), membership_fields
    )
    _write_csv_rows(
        paths["coverage"], list(bundle.get("coverage_rows", ())), coverage_fields
    )
    manifest = dict(bundle.get("manifest") or {})
    manifest["outputs"] = {
        "evidence": {
            "path": str(paths["evidence"]),
            "sha256": sha256_bytes(paths["evidence"].read_bytes()),
            "rows": len(list(bundle.get("evidence_rounds", ()))),
        },
        "membership": {
            "path": str(paths["membership"]),
            "sha256": sha256_bytes(paths["membership"].read_bytes()),
            "rows": len(list(bundle.get("membership_rows", ()))),
        },
        "coverage": {
            "path": str(paths["coverage"]),
            "sha256": sha256_bytes(paths["coverage"].read_bytes()),
            "rows": len(list(bundle.get("coverage_rows", ()))),
        },
    }
    paths["manifest"].write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return paths


__all__ = [
    "FundLifecycle",
    "HistoricalDisclosure",
    "HistoricalFundPoolStore",
    "HistoricalHolding",
    "HistoricalIndustryAllocation",
    "HistoricalIndustryMapping",
    "HistoricalMembershipResolution",
    "HistoricalMembershipStore",
    "HistoricalPoolConflictError",
    "HistoricalPoolError",
    "HISTORICAL_AS_OF_END",
    "HISTORICAL_AS_OF_START",
    "HISTORICAL_INDUSTRY_MAPPING_VERSION",
    "HISTORICAL_MEMBERSHIP_BASIS",
    "HISTORICAL_MEMBERSHIP_SCHEMA_VERSION",
    "HISTORICAL_REPORT_PERIODS",
    "HISTORICAL_SCOPE_ROUTING_VERSION",
    "OFFICIAL_MANAGER_SOURCE",
    "OFFICIAL_REGULATOR_SOURCE",
    "PilotSelection",
    "PilotSelectionError",
    "build_asof_artifacts",
    "canonical_json",
    "normalize_fund_code",
    "normalize_industry_code",
    "normalize_share_class",
    "normalize_stock_code",
    "response_hash",
    "resolve_historical_industry_scope",
    "select_pilot_funds",
    "sha256_bytes",
    "validate_asof_artifacts",
    "write_asof_artifacts",
    "write_pilot_selection",
]
