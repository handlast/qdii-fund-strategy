"""Versioned, approval-gated fund profiles used by routed scoring.

The historical universe and name keywords can suggest candidate profiles, but
they are deliberately not an approval source for scoring.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Iterable, Mapping

import pandas as pd

DOMESTIC_FUND = "domestic_fund"
QDII_FUND = "qdii_fund"
SUPPORTED_ROUTES = frozenset({DOMESTIC_FUND, QDII_FUND})
PROFILE_APPROVED = "approved"
PROFILE_CANDIDATE = "candidate"
PROFILE_REJECTED = "rejected"
PROFILE_STATUSES = frozenset({PROFILE_APPROVED, PROFILE_CANDIDATE, PROFILE_REJECTED})

PROFILE_TABLE = Path(__file__).resolve().parents[2] / "config" / "fund_profiles.csv"


class ProfileValidationError(ValueError):
    """Raised when a profile table violates the versioning contract."""


@dataclass(frozen=True)
class FundProfile:
    code: str
    route: str
    status: str
    source_id: str
    source_version: str
    effective_date: date
    expiry_date: date | None = None

    def active_on(self, as_of: object) -> bool:
        """Return whether this version covers ``as_of`` (expiry is exclusive)."""
        parsed = _parse_date(as_of)
        if parsed is None or parsed < self.effective_date:
            return False
        return self.expiry_date is None or parsed < self.expiry_date

    def to_row(self) -> dict[str, str]:
        return {
            "code": self.code,
            "route": self.route,
            "status": self.status,
            "source_id": self.source_id,
            "source_version": self.source_version,
            "effective_date": self.effective_date.isoformat(),
            "expiry_date": self.expiry_date.isoformat() if self.expiry_date else "",
        }


@dataclass(frozen=True)
class ProfileResolution:
    code: str
    status: str
    profile: FundProfile | None = None
    reason_codes: tuple[str, ...] = ()


def _parse_date(value: object) -> date | None:
    if isinstance(value, date) and not isinstance(value, pd.Timestamp):
        return value
    try:
        parsed = pd.Timestamp(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(parsed):
        return None
    return parsed.date()


def normalize_code(value: object) -> str:
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    if not text.isdigit():
        raise ProfileValidationError(f"invalid fund code: {value!r}")
    code = text.zfill(6)
    if len(code) != 6:
        raise ProfileValidationError(f"fund code must be six digits: {value!r}")
    return code


def _profile_from_mapping(row: Mapping[str, object]) -> FundProfile:
    code = normalize_code(row.get("code", ""))
    route = str(row.get("route", "")).strip()
    status = str(row.get("status", "")).strip()
    if route not in SUPPORTED_ROUTES:
        raise ProfileValidationError(f"{code}: unsupported route {route!r}")
    if status not in PROFILE_STATUSES:
        raise ProfileValidationError(f"{code}: unsupported profile status {status!r}")

    source_id = str(row.get("source_id", "")).strip()
    source_version = str(row.get("source_version", "")).strip()
    if not source_id or not source_version:
        raise ProfileValidationError(f"{code}: source_id and source_version are required")

    effective = _parse_date(row.get("effective_date", row.get("valid_from")))
    expiry_value = row.get("expiry_date", row.get("valid_to", row.get("expires_at")))
    expiry = _parse_date(expiry_value) if expiry_value not in (None, "") else None
    if effective is None:
        raise ProfileValidationError(f"{code}: effective_date is required and must be a date")
    if expiry is not None and expiry <= effective:
        raise ProfileValidationError(f"{code}: expiry_date must be after effective_date")

    return FundProfile(
        code=code,
        route=route,
        status=status,
        source_id=source_id,
        source_version=source_version,
        effective_date=effective,
        expiry_date=expiry,
    )


def validate_profiles(rows: Iterable[FundProfile | Mapping[str, object]]) -> tuple[FundProfile, ...]:
    """Validate and sort profile versions, rejecting overlapping versions."""
    profiles = tuple(
        row if isinstance(row, FundProfile) else _profile_from_mapping(row)
        for row in rows
    )
    ordered = sorted(profiles, key=lambda item: (item.code, item.effective_date, item.expiry_date or date.max))
    previous_by_code: dict[str, FundProfile] = {}
    for profile in ordered:
        previous = previous_by_code.get(profile.code)
        if previous is not None:
            previous_end = previous.expiry_date or date.max
            if profile.effective_date < previous_end:
                raise ProfileValidationError(
                    f"{profile.code}: overlapping profile versions/routes "
                    f"({previous.effective_date.isoformat()}..{previous.expiry_date or 'open'}, "
                    f"{profile.effective_date.isoformat()}..{profile.expiry_date or 'open'})"
                )
        previous_by_code[profile.code] = profile
    return tuple(ordered)


class FundProfileRegistry:
    """Read-only profile registry with date-aware resolution."""

    def __init__(self, profiles: Iterable[FundProfile | Mapping[str, object]] = ()) -> None:
        self.profiles = validate_profiles(profiles)
        by_code: dict[str, list[FundProfile]] = {}
        for profile in self.profiles:
            by_code.setdefault(profile.code, []).append(profile)
        self._by_code = {code: tuple(values) for code, values in by_code.items()}

    @classmethod
    def from_csv(cls, path: Path | str = PROFILE_TABLE) -> "FundProfileRegistry":
        csv_path = Path(path)
        if not csv_path.exists():
            return cls()
        with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
            return cls(csv.DictReader(handle))

    def resolve(self, code: object, as_of: object) -> ProfileResolution:
        try:
            normalized = normalize_code(code)
        except ProfileValidationError:
            return ProfileResolution(str(code), "unknown_profile", reason_codes=("invalid_fund_code",))
        versions = self._by_code.get(normalized, ())
        if not versions:
            return ProfileResolution(normalized, "unknown_profile", reason_codes=("profile_not_found",))

        active = tuple(profile for profile in versions if profile.active_on(as_of))
        if len(active) > 1:
            return ProfileResolution(normalized, "invalid_profile", reason_codes=("profile_conflict",))
        if not active:
            return ProfileResolution(normalized, "invalid_profile", reason_codes=("profile_expired_or_not_yet_effective",))
        profile = active[0]
        if profile.status != PROFILE_APPROVED:
            return ProfileResolution(
                normalized,
                "unknown_profile",
                profile=profile,
                reason_codes=(f"profile_status_{profile.status}",),
            )
        return ProfileResolution(normalized, "approved", profile=profile)

    def approved_route(self, code: object, as_of: object) -> str | None:
        resolution = self.resolve(code, as_of)
        return resolution.profile.route if resolution.status == "approved" and resolution.profile else None


def candidate_profiles_from_universe(
    universe: Mapping[object, object],
    *,
    effective_date: str = "1970-01-01",
    source_id: str = "funds_universe_name_keywords",
    source_version: str = "candidate-v1",
) -> tuple[FundProfile, ...]:
    """Generate *candidate* rows from legacy names; never returns approved rows."""
    qdii_terms = (
        "QDII", "全球", "海外", "香港", "港股", "恒生", "美国", "日本", "德国",
        "印度", "越南", "纳斯达克", "标普", "MSCI", "美元", "亚太", "原油",
    )
    rows: list[FundProfile] = []
    for raw_code, raw_name in universe.items():
        code = normalize_code(raw_code)
        name = str(raw_name)
        route = QDII_FUND if any(term in name.upper() or term in name for term in qdii_terms) else DOMESTIC_FUND
        rows.append(FundProfile(
            code=code,
            route=route,
            status=PROFILE_CANDIDATE,
            source_id=source_id,
            source_version=source_version,
            effective_date=_parse_date(effective_date) or date(1970, 1, 1),
        ))
    return validate_profiles(rows)


__all__ = [
    "DOMESTIC_FUND",
    "QDII_FUND",
    "SUPPORTED_ROUTES",
    "PROFILE_APPROVED",
    "PROFILE_CANDIDATE",
    "PROFILE_REJECTED",
    "PROFILE_TABLE",
    "FundProfile",
    "ProfileResolution",
    "ProfileValidationError",
    "FundProfileRegistry",
    "candidate_profiles_from_universe",
    "normalize_code",
    "validate_profiles",
]
