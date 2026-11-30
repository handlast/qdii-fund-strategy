"""Build a local, research-only demo from the completed policy probe.

The demo intentionally stops short of factor admission or attribution.  It
aggregates validated probe claims into a daily policy-strength preview and
compares publication-date events with already-present fund NAVs.  Its primary
summary is chronology-safe: it uses a strictly post-event NAV, prior-event
intensity thresholds, non-overlapping event windows, and funds existing before
the first event.  The fund groups are still proxies: the agriculture pool and
the holdings CSV do not provide historical as-of exposure dates.

No network access, model calls, factor registration, Gate changes, or
production artifacts are performed.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.factor_scope import (  # noqa: E402
    resolve_policy_matches,
    resolve_policy_scope,
)

PROBE_DIR = ROOT / "data" / "raw" / "policy" / "official" / "research_probe"
DEFAULT_PROBE = PROBE_DIR / "official_policy_gpt56_luna.v8.jsonl"
DEFAULT_DERIVED = PROBE_DIR / "official_policy_gpt56_luna.v8.derived_features.demo.jsonl"
DEFAULT_NORMALIZED = PROBE_DIR / "official_policy_gpt56_luna.v8.target_normalization.demo.jsonl"
DEFAULT_NAV_DIR = ROOT / "data" / "historical" / "nav"
DEFAULT_HOLDINGS = ROOT / "data" / "reports" / "fund_holdings.csv"
DEFAULT_FUND_POOL = ROOT / "data" / "research" / "industry_fund_pool.json"
DEFAULT_OUT = PROBE_DIR / "official_policy_gpt56_luna.v8.relation_demo"

HORIZONS = (1, 5, 20)
MAX_HORIZON = max(HORIZONS)
MIN_INTENSITY_HISTORY = 20
MIN_GROUP_SIZE = 5
AGRICULTURE_TARGET = "农林牧渔"
DIRECTION_SIGN = {
    "positive": 1.0,
    "negative": -1.0,
    "neutral": 0.0,
    "mixed": 0.0,
    "unknown": 0.0,
}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = json.loads(line)
        if not isinstance(value, dict):
            raise ValueError(f"{path}:{line_number} must contain an object")
        rows.append(value)
    return rows


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def display_path(path: Path) -> str:
    """Prefer a repository-relative path while allowing relative tmp output."""

    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def parse_timestamp(value: Any) -> pd.Timestamp | None:
    """Parse one timestamp without silently accepting an invalid value."""

    if value in (None, ""):
        return None
    parsed = pd.to_datetime(value, errors="coerce", utc=True)
    if pd.isna(parsed):
        return None
    return pd.Timestamp(parsed)


def parse_date(value: Any) -> pd.Timestamp | None:
    """Parse one date and discard a possible time component."""

    parsed = parse_timestamp(value)
    return None if parsed is None else parsed.tz_convert(None).normalize()


def eligible_probe_record(record: Mapping[str, Any]) -> bool:
    """Keep only completed records whose validation did not fail.

    Missing validation fields are accepted for small synthetic fixtures. Real
    probe records carry the fields and therefore fail closed on explicit
    validation errors or evidence mismatches.
    """

    if record.get("status") != "completed":
        return False
    if record.get("validation_ok") is False:
        return False
    try:
        if int(record.get("evidence_mismatch_count", 0) or 0) > 0:
            return False
    except (TypeError, ValueError):
        return False
    return True


def index_claim_rows(rows: Sequence[Mapping[str, Any]], label: str) -> dict[str, Mapping[str, Any]]:
    """Index derived artifacts and reject duplicate claim IDs."""

    indexed: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        claim_id = row.get("claim_id")
        if not claim_id:
            continue
        key = str(claim_id)
        if key in indexed:
            raise ValueError(f"duplicate {label} claim_id: {key}")
        indexed[key] = row
    return indexed


def claim_score(claim: Mapping[str, Any]) -> float:
    strength = finite_number(claim.get("strength_score")) or 0.0
    return strength * DIRECTION_SIGN.get(str(claim.get("direction")), 0.0)


def build_daily_rows(
    probe_rows: Sequence[Mapping[str, Any]],
    derived_rows: Sequence[Mapping[str, Any]],
    normalized_rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Aggregate completed observed claims without making new semantic calls."""

    derived_by_claim = index_claim_rows(derived_rows, "derived")
    normalized_by_claim = index_claim_rows(normalized_rows, "normalized")
    by_date: dict[str, dict[str, Any]] = {}
    for record in probe_rows:
        if not eligible_probe_record(record):
            continue
        published_date = parse_date(record.get("published_at"))
        if published_date is None:
            continue
        published_at = published_date.strftime("%Y-%m-%d")
        row = by_date.setdefault(
            published_at,
            {
                "date": published_at,
                "document_count": 0,
                "claim_count": 0,
                "positive_claims": 0,
                "negative_claims": 0,
                "net_strength": 0.0,
                "gross_strength": 0.0,
                "policy_delta_net": 0,
                "policy_delta_known_claims": 0,
                "normalized_claims": 0,
                "matched_industry_claims": 0,
                "target_claim_count": 0,
                "policy_target_ids": set(),
                "policy_target_names": set(),
                "industry_scores": defaultdict(float),
                "document_mean_score_sum": 0.0,
                "documents_with_observed_claims": 0,
                "target_mean_score_sum": 0.0,
                "target_documents_with_observed_claims": 0,
                "signal_available_at": None,
                "signal_availability_known": True,
            },
        )
        row["document_count"] += 1
        available_at = parse_timestamp(
            record.get("available_at")
            or (record.get("document_timestamps") or {}).get("available_at")
        )
        if available_at is None:
            row["signal_availability_known"] = False
        elif row["signal_available_at"] is None or available_at > row["signal_available_at"]:
            row["signal_available_at"] = available_at

        document_net = 0.0
        document_target = 0.0
        document_claim_count = 0
        document_target_count = 0
        for claim in record.get("claims") or []:
            if not isinstance(claim, Mapping) or claim.get("status") != "observed":
                continue
            row["claim_count"] += 1
            document_claim_count += 1
            score = claim_score(claim)
            document_net += score
            row["net_strength"] += score
            row["gross_strength"] += abs(score)
            if score > 0:
                row["positive_claims"] += 1
            elif score < 0:
                row["negative_claims"] += 1

            claim_id = str(claim.get("claim_id") or "")
            derived = derived_by_claim.get(claim_id, {})
            delta = derived.get("policy_delta")
            if delta in (-1, 0, 1):
                row["policy_delta_net"] += int(delta)
                row["policy_delta_known_claims"] += 1

            normalized = normalized_by_claim.get(claim_id, {})
            matches = normalized.get("matched_subsets") or []
            industries: set[str] = set()
            for match in matches:
                if not isinstance(match, Mapping):
                    continue
                subset_id = match.get("subset_id")
                if isinstance(subset_id, str) and subset_id.strip():
                    row["policy_target_ids"].add(subset_id.strip())
                subset_name = match.get("name")
                if isinstance(subset_name, str) and subset_name.strip():
                    row["policy_target_names"].add(subset_name.strip())
                industries_for_claim: set[str] = set()
                for industry in match.get("sw_industry") or []:
                    if isinstance(industry, str) and industry.strip():
                        industries_for_claim.add(industry.strip())
                industries.update(industries_for_claim)
            if industries:
                row["normalized_claims"] += 1
                row["matched_industry_claims"] += 1
                weight = score / len(industries)
                for industry in industries:
                    row["industry_scores"][industry] += weight
                if AGRICULTURE_TARGET in industries:
                    document_target += weight
                    document_target_count += 1

        if document_claim_count:
            row["document_mean_score_sum"] += document_net / document_claim_count
            row["documents_with_observed_claims"] += 1
        if document_target_count:
            row["target_claim_count"] += document_target_count
            row["target_mean_score_sum"] += document_target / document_target_count
            row["target_documents_with_observed_claims"] += 1

    output: list[dict[str, Any]] = []
    for date_text in sorted(by_date):
        row = by_date[date_text]
        scores = {
            key: round(float(value), 6)
            for key, value in sorted(row["industry_scores"].items())
        }
        output.append(
            {
                "date": row["date"],
                "document_count": int(row["document_count"]),
                "claim_count": int(row["claim_count"]),
                "positive_claims": int(row["positive_claims"]),
                "negative_claims": int(row["negative_claims"]),
                "net_strength": round(float(row["net_strength"]), 6),
                "gross_strength": round(float(row["gross_strength"]), 6),
                "policy_delta_net": int(row["policy_delta_net"]),
                "policy_delta_known_claims": int(row["policy_delta_known_claims"]),
                "normalized_claims": int(row["normalized_claims"]),
                "matched_industry_claims": int(row["matched_industry_claims"]),
                "target_claim_count": int(row["target_claim_count"]),
                "intensity_score": (
                    round(
                        float(row["document_mean_score_sum"])
                        / int(row["documents_with_observed_claims"]),
                        6,
                    )
                    if row["documents_with_observed_claims"]
                    else None
                ),
                "target_intensity_score": (
                    round(
                        float(row["target_mean_score_sum"])
                        / int(row["target_documents_with_observed_claims"]),
                        6,
                    )
                    if row["target_documents_with_observed_claims"]
                    else None
                ),
                "signal_available_at": (
                    row["signal_available_at"].isoformat()
                    if row["signal_available_at"] is not None
                    else None
                ),
                "signal_availability_known": bool(row["signal_availability_known"]),
                "policy_target_ids": sorted(row["policy_target_ids"]),
                "policy_target_names": sorted(row["policy_target_names"]),
                "industry_scores": scores,
            }
        )
    return output


def build_target_daily_rows(
    probe_rows: Sequence[Mapping[str, Any]],
    normalized_rows: Sequence[Mapping[str, Any]],
    industry_pools: Mapping[object, object],
) -> list[dict[str, Any]]:
    """Build one policy-factor series per explicitly matched target.

    Claims matching multiple targets split their signed score equally across
    those targets.  Unmatched targets remain in the audit as ``unknown`` and
    never receive a broad-market or all-fund fallback.
    """

    normalized_by_claim = index_claim_rows(normalized_rows, "normalized")
    by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for record in probe_rows:
        if not eligible_probe_record(record):
            continue
        published_date = parse_date(record.get("published_at"))
        if published_date is None:
            continue
        available_at = parse_timestamp(
            record.get("available_at")
            or (record.get("document_timestamps") or {}).get("available_at")
        )
        record_id = str(record.get("record_id") or "")
        for claim in record.get("claims") or []:
            if not isinstance(claim, Mapping) or claim.get("status") != "observed":
                continue
            normalized = normalized_by_claim.get(str(claim.get("claim_id") or ""), {})
            matches = normalized.get("matched_subsets") or []
            target_scopes = []
            for match in matches:
                if not isinstance(match, Mapping):
                    continue
                scope = resolve_policy_matches([match], industry_pools)
                target_id = str(match.get("subset_id") or "").strip()
                target_name = str(match.get("name") or "").strip()
                target_key = target_id or target_name
                if not target_key:
                    continue
                target_scopes.append((target_key, target_id, target_name, scope))

            if not target_scopes:
                continue
            score = claim_score(claim) / len(target_scopes)
            for target_key, target_id, target_name, scope in target_scopes:
                key = (published_date.strftime("%Y-%m-%d"), target_key)
                row = by_key.setdefault(
                    key,
                    {
                        "date": key[0],
                        "target_key": target_key,
                        "target_id": target_id or None,
                        "target_name": target_name or None,
                        "net_strength": 0.0,
                        "gross_strength": 0.0,
                        "claim_count": 0,
                        "document_ids": set(),
                        "signal_available_at": None,
                        "signal_availability_known": True,
                        "target_scope": scope.to_dict(),
                    },
                )
                row["net_strength"] += score
                row["gross_strength"] += abs(score)
                row["claim_count"] += 1
                if record_id:
                    row["document_ids"].add(record_id)
                if available_at is None:
                    row["signal_availability_known"] = False
                elif row["signal_available_at"] is None or available_at > row["signal_available_at"]:
                    row["signal_available_at"] = available_at

    output: list[dict[str, Any]] = []
    for key in sorted(by_key):
        row = by_key[key]
        scope = row["target_scope"]
        output.append(
            {
                "date": row["date"],
                "target_key": row["target_key"],
                "target_id": row["target_id"],
                "target_name": row["target_name"],
                "net_strength": round(float(row["net_strength"]), 6),
                "gross_strength": round(float(row["gross_strength"]), 6),
                "claim_count": int(row["claim_count"]),
                "document_count": len(row["document_ids"]),
                "signal_available_at": (
                    row["signal_available_at"].isoformat()
                    if row["signal_available_at"] is not None
                    else None
                ),
                "signal_availability_known": bool(row["signal_availability_known"]),
                "target_scope": scope,
            }
        )
    return output


def load_fund_codes(
    holdings_path: Path,
    pool_path: Path,
    nav_dir: Path = DEFAULT_NAV_DIR,
) -> tuple[list[str], list[str]]:
    """Return agriculture-pool proxy codes and a separate broad control proxy."""

    holdings = pd.read_csv(holdings_path, dtype={"fund_code": str})
    holding_codes = {
        str(value).strip().zfill(6)
        for value in holdings["fund_code"].dropna().tolist()
    }
    pool = json.loads(pool_path.read_text(encoding="utf-8"))
    agriculture: set[str] = set()
    for industry_code in ("881101", "881102", "881103"):
        item = pool.get(industry_code, {}) if isinstance(pool, Mapping) else {}
        for value in item.get("funds", []) if isinstance(item, Mapping) else []:
            agriculture.add(str(value).strip().zfill(6))
    agriculture &= {path.stem for path in nav_dir.glob("*.csv")}
    control = holding_codes - agriculture
    return sorted(agriculture), sorted(control)


def load_nav_series(nav_dir: Path, codes: Iterable[str]) -> dict[str, pd.Series]:
    loaded: dict[str, pd.Series] = {}
    for code in codes:
        path = nav_dir / f"{code}.csv"
        if not path.exists():
            continue
        try:
            frame = pd.read_csv(path)
        except (OSError, pd.errors.ParserError, ValueError):
            continue
        value_column = (
            "acc_nav"
            if "acc_nav" in frame.columns
            else ("unit_nav" if "unit_nav" in frame.columns else "nav")
        )
        if "date" not in frame.columns or value_column not in frame.columns:
            continue
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.normalize()
        frame[value_column] = pd.to_numeric(frame[value_column], errors="coerce")
        if (
            frame["date"].isna().any()
            or frame[value_column].isna().any()
            or (frame[value_column] <= 0).any()
            or frame["date"].duplicated().any()
        ):
            continue
        frame = frame.sort_values("date")
        series = frame.set_index("date")[value_column]
        series.attrs["selected_column"] = value_column
        series.attrs["return_basis"] = (
            "acc_nav_research_only"
            if value_column == "acc_nav"
            else "unit_nav_unadjusted_research_only"
        )
        metadata: Mapping[str, Any] = {}
        metadata_path = nav_dir / f"{code}.metadata.json"
        if metadata_path.exists():
            try:
                loaded_metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                if isinstance(loaded_metadata, Mapping):
                    metadata = loaded_metadata
            except (OSError, json.JSONDecodeError):
                metadata = {}
        series.attrs["return_basis_proven"] = bool(
            value_column == "acc_nav"
            and metadata.get("return_basis") == "acc_nav_research_only"
            and metadata.get("acc_nav_research_only") is True
        )
        if len(series) >= 2:
            loaded[code] = series
    return loaded


def forward_return(series: pd.Series, event_date: pd.Timestamp, horizon: int) -> float | None:
    """Use only NAV observations strictly after the event date.

    The first usable NAV is the entry observation. ``horizon`` is the number
    of subsequent available observations, not a calendar-day promise.
    """

    if series.empty or series.index[0] > event_date:
        return None
    position = int(series.index.searchsorted(event_date, side="right"))
    if position < 0 or position + horizon >= len(series):
        return None
    start = finite_number(series.iloc[position])
    finish = finite_number(series.iloc[position + horizon])
    if start is None or finish is None or start <= 0 or finish <= 0:
        return None
    return finish / start - 1.0


def forward_return_from_entry(
    series: pd.Series,
    entry_date: pd.Timestamp,
    horizon: int,
) -> float | None:
    """Calculate a return from one exact, common entry observation."""

    if series.empty:
        return None
    position = series.index.get_indexer([pd.Timestamp(entry_date).normalize()])[0]
    if position < 0 or position + horizon >= len(series):
        return None
    start = finite_number(series.iloc[position])
    finish = finite_number(series.iloc[position + horizon])
    if start is None or finish is None or start <= 0 or finish <= 0:
        return None
    return finish / start - 1.0


def group_event_returns(
    event_date: pd.Timestamp,
    horizon: int,
    series_by_code: Mapping[str, pd.Series],
    *,
    entry_date: pd.Timestamp | None = None,
) -> tuple[float | None, int]:
    values = [
        (
            forward_return_from_entry(series, entry_date, horizon)
            if entry_date is not None
            else forward_return(series, event_date, horizon)
        )
        for series in series_by_code.values()
    ]
    values = [value for value in values if value is not None]
    if not values:
        return None, 0
    return float(sum(values) / len(values)), len(values)


def first_available_nav_date(
    event_date: pd.Timestamp,
    series_by_code: Mapping[str, pd.Series],
) -> pd.Timestamp | None:
    """Return the first strictly post-event date in the combined NAV calendar."""

    dates = sorted(
        {
            pd.Timestamp(date).normalize()
            for series in series_by_code.values()
            for date in series.index
        }
    )
    position = next((index for index, date in enumerate(dates) if date > event_date), None)
    return dates[position] if position is not None else None


def filter_nav_series_before(
    series_by_code: Mapping[str, pd.Series],
    cutoff: pd.Timestamp,
) -> dict[str, pd.Series]:
    """Freeze the proxy universe to funds already existing before the events."""

    cutoff = pd.Timestamp(cutoff).normalize()
    return {
        code: series
        for code, series in series_by_code.items()
        if not series.empty and pd.Timestamp(series.index.min()).normalize() < cutoff
    }


def all_series_use_total_return(
    *groups: Mapping[str, pd.Series],
) -> bool:
    """Require an explicit accumulated-NAV series for every group member."""

    series = [item for group in groups for item in group.values()]
    return bool(series) and all(
        item.attrs.get("return_basis") == "acc_nav_research_only"
        and item.attrs.get("return_basis_proven") is True
        for item in series
    )


def rolling_intensity_labels(
    events: list[dict[str, Any]],
    *,
    minimum_history: int,
    quantile: float = 0.75,
) -> None:
    """Label intensity using only scores from earlier event dates."""

    history: list[float] = []
    for event in events:
        score = finite_number(event.get("intensity_score"))
        event["intensity_history_count"] = len(history)
        signal_is_safe = bool(event.get("signal_available_before_entry", False))
        usable_score = signal_is_safe and score is not None and score != 0
        if not usable_score or len(history) < minimum_history:
            event["intensity_threshold"] = None
            event["high_intensity"] = None
        else:
            threshold = float(pd.Series(history, dtype=float).quantile(quantile))
            event["intensity_threshold"] = round(threshold, 8)
            event["high_intensity"] = bool(score >= threshold and score != 0)
        if usable_score:
            history.append(score)


def distribution(values: Sequence[float]) -> dict[str, Any]:
    if not values:
        return {"n": 0}
    series = pd.Series(values, dtype=float)
    return {
        "n": int(len(series)),
        "mean": round(float(series.mean()), 8),
        "median": round(float(series.median()), 8),
        "positive_pct": round(float((series > 0).mean()), 8),
    }


def spearman(x: Sequence[float], y: Sequence[float]) -> float | None:
    if len(x) < 3 or len(x) != len(y):
        return None
    value = pd.Series(x, dtype=float).rank().corr(pd.Series(y, dtype=float).rank())
    return round(float(value), 8) if pd.notna(value) else None


def build_event_rows(
    daily_rows: Sequence[Mapping[str, Any]],
    agriculture_nav: Mapping[str, pd.Series],
    control_nav: Mapping[str, pd.Series],
    *,
    intensity_field: str = "intensity_score",
    minimum_intensity_history: int = MIN_INTENSITY_HISTORY,
    independence_gap: int = MAX_HORIZON,
    minimum_group_size: int = MIN_GROUP_SIZE,
    historical_universe_available: bool = False,
    probe_coverage_complete: bool = False,
    return_basis_is_total_return: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build event outcomes with chronology-safe eligibility labels.

    Outcome returns are retained for inspection, but summary statistics use
    only events whose signal was available before entry, whose intensity was
    labelled from prior events, and whose event window is non-overlapping.
    """

    calendar = sorted(
        {
            pd.Timestamp(date).normalize()
            for series in [*agriculture_nav.values(), *control_nav.values()]
            for date in series.index
        }
    )
    events: list[dict[str, Any]] = []
    for daily in sorted(daily_rows, key=lambda row: str(row.get("date", ""))):
        event_date = parse_date(daily.get("date"))
        if event_date is None:
            continue
        intensity = finite_number(daily.get(intensity_field))
        if intensity is None and intensity_field == "intensity_score":
            intensity = finite_number(daily.get("net_strength"))
        entry_date = first_available_nav_date(
            event_date,
            {**agriculture_nav, **control_nav},
        )
        event = {
            "date": event_date.strftime("%Y-%m-%d"),
            "net_strength": float(daily["net_strength"]),
            "gross_strength": float(daily["gross_strength"]),
            "document_count": int(daily["document_count"]),
            "claim_count": int(daily["claim_count"]),
            "intensity_score": intensity,
            "signal_available_at": daily.get("signal_available_at"),
            "signal_availability_known": bool(daily.get("signal_availability_known", False)),
            "entry_date": None if entry_date is None else entry_date.strftime("%Y-%m-%d"),
        }
        for horizon in HORIZONS:
            agri, agri_n = group_event_returns(
                event_date,
                horizon,
                agriculture_nav,
                entry_date=entry_date,
            )
            control, control_n = group_event_returns(
                event_date,
                horizon,
                control_nav,
                entry_date=entry_date,
            )
            event[f"agri_{horizon}d"] = None if agri is None else round(agri, 8)
            event[f"agri_n_{horizon}d"] = agri_n
            event[f"control_{horizon}d"] = None if control is None else round(control, 8)
            event[f"control_n_{horizon}d"] = control_n
            event[f"spread_{horizon}d"] = (
                None if agri is None or control is None else round(agri - control, 8)
            )
        events.append(event)

    last_independent_position: int | None = None
    calendar_index = pd.DatetimeIndex(calendar)
    for row in events:
        entry_date = parse_date(row.get("entry_date"))
        entry_position = None
        if entry_date is not None and not calendar_index.empty:
            entry_position = int(calendar_index.searchsorted(entry_date, side="left"))
        independent = (
            entry_position is not None
            and (
                last_independent_position is None
                or entry_position - last_independent_position >= independence_gap
            )
        )
        row["independent_event"] = bool(independent)
        if independent:
            last_independent_position = entry_position

        available_at = parse_timestamp(row.get("signal_available_at"))
        row["signal_available_before_entry"] = bool(
            row["signal_availability_known"]
            and available_at is not None
            and entry_date is not None
            and available_at.tz_convert(None).normalize() < entry_date
        )

    rolling_intensity_labels(
        events,
        minimum_history=minimum_intensity_history,
    )
    for row in events:
        row["analysis_eligible"] = bool(
            row["independent_event"]
            and row["signal_available_before_entry"]
            and row["high_intensity"] is not None
            and historical_universe_available
            and probe_coverage_complete
            and return_basis_is_total_return
        )

    summary: dict[str, Any] = {
        "event_count": len(events),
        "intensity_field": intensity_field,
        "intensity_threshold_method": "expanding_p75_of_prior_events_only",
        "minimum_intensity_history": minimum_intensity_history,
        "independence_gap_observations": independence_gap,
        "minimum_group_size": minimum_group_size,
        "historical_universe_available": historical_universe_available,
        "probe_coverage_complete": probe_coverage_complete,
        "return_basis_is_total_return": return_basis_is_total_return,
        "high_intensity_event_count": sum(row["high_intensity"] is True for row in events),
        "intensity_classification_available_event_count": sum(
            row["high_intensity"] is not None for row in events
        ),
        "signal_asof_safe_event_count": sum(
            bool(row["signal_available_before_entry"]) for row in events
        ),
        "independent_event_count": sum(bool(row["independent_event"]) for row in events),
        "analysis_eligible_event_count": sum(bool(row["analysis_eligible"]) for row in events),
        "excluded_event_reasons": {
            "signal_not_available_before_entry": sum(
                not row["signal_available_before_entry"] for row in events
            ),
            "historical_universe_not_asof_safe": (
                len(events) if not historical_universe_available else 0
            ),
            "probe_coverage_incomplete": len(events) if not probe_coverage_complete else 0,
            "return_basis_not_total_return": len(events) if not return_basis_is_total_return else 0,
            "overlapping_event_window": sum(
                not row["independent_event"] for row in events
            ),
            "missing_intensity_score": sum(
                row["signal_available_before_entry"]
                and (
                    finite_number(row.get("intensity_score")) is None
                    or finite_number(row.get("intensity_score")) == 0
                )
                for row in events
            ),
            "insufficient_prior_intensity_history": sum(
                row["signal_available_before_entry"]
                and finite_number(row.get("intensity_score")) not in (None, 0)
                and row["high_intensity"] is None
                for row in events
            ),
        },
        "horizons": {},
    }
    for horizon in HORIZONS:
        horizon_summary: dict[str, Any] = {}
        for group in ("agri", "control", "spread"):
            eligible_rows = [
                row
                for row in events
                if row["analysis_eligible"]
                and row[f"{group}_{horizon}d"] is not None
                and (
                    (
                        row[f"{group}_n_{horizon}d"] >= minimum_group_size
                    )
                    if group != "spread"
                    else (
                        row[f"agri_n_{horizon}d"] >= minimum_group_size
                        and row[f"control_n_{horizon}d"] >= minimum_group_size
                    )
                )
            ]
            all_values = [float(row[f"{group}_{horizon}d"]) for row in eligible_rows]
            high_values = [
                float(row[f"{group}_{horizon}d"])
                for row in eligible_rows
                if row["high_intensity"] and row[f"{group}_{horizon}d"] is not None
            ]
            other_values = [
                float(row[f"{group}_{horizon}d"])
                for row in eligible_rows
                if row["high_intensity"] is False and row[f"{group}_{horizon}d"] is not None
            ]
            horizon_summary[group] = {
                "all": distribution(all_values),
                "high_intensity": distribution(high_values),
                "other_events": distribution(other_values),
                "high_minus_other_mean": (
                    round(float(pd.Series(high_values).mean() - pd.Series(other_values).mean()), 8)
                    if high_values and other_values
                    else None
                ),
                "spearman_intensity_score": spearman(
                    [float(row["intensity_score"]) for row in eligible_rows],
                    all_values,
                ),
            }
        summary["horizons"][f"{horizon}d"] = horizon_summary
    return events, summary


def build_target_scoped_event_rows(
    daily_rows: Sequence[Mapping[str, Any]],
    target_nav: Mapping[str, pd.Series],
    *,
    minimum_group_size: int = MIN_GROUP_SIZE,
) -> list[dict[str, Any]]:
    """Calculate each policy event only on its resolved target fund scope."""

    events: list[dict[str, Any]] = []
    for daily in sorted(daily_rows, key=lambda row: str(row.get("date", ""))):
        event_date = parse_date(daily.get("date"))
        if event_date is None:
            continue
        scope = daily.get("target_scope")
        scope = scope if isinstance(scope, Mapping) else {}
        scope_codes = {
            str(code).zfill(6)
            for code in scope.get("fund_codes", [])
            if str(code).strip()
        }
        scoped_nav = {
            code: target_nav[code]
            for code in sorted(scope_codes)
            if code in target_nav
        }
        entry_date = first_available_nav_date(event_date, scoped_nav)
        event: dict[str, Any] = {
            "date": event_date.strftime("%Y-%m-%d"),
            "target_key": daily.get("target_key"),
            "target_id": daily.get("target_id"),
            "target_name": daily.get("target_name"),
            "net_strength": daily.get("net_strength"),
            "gross_strength": daily.get("gross_strength"),
            "claim_count": daily.get("claim_count"),
            "document_count": daily.get("document_count"),
            "scope_status": str(scope.get("status") or "unknown"),
            "scope_reason_codes": list(scope.get("reason_codes") or []),
            "target_industry_codes": list(scope.get("industry_codes") or []),
            "target_fund_codes": sorted(scoped_nav),
            "target_scope_fund_count": int(scope.get("fund_count") or 0),
            "target_nav_series_loaded": len(scoped_nav),
            "entry_date": None if entry_date is None else entry_date.strftime("%Y-%m-%d"),
            "signal_available_at": daily.get("signal_available_at"),
        }
        for horizon in HORIZONS:
            value, count = group_event_returns(
                event_date,
                horizon,
                scoped_nav,
                entry_date=entry_date,
            )
            event[f"target_{horizon}d"] = None if value is None else round(value, 8)
            event[f"target_n_{horizon}d"] = count
            event[f"target_meets_minimum_{horizon}d"] = bool(count >= minimum_group_size)
        events.append(event)
    return events


def write_csv(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("", encoding="utf-8", newline="")
        return
    fields = list(rows[0].keys())
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    key: json.dumps(value, ensure_ascii=False, sort_keys=True)
                    if isinstance(value, (dict, list))
                    else value
                    for key, value in row.items()
                }
            )


def nav_input_audit(nav_dir: Path, codes: Iterable[str]) -> dict[str, Any]:
    """Summarize NAV provenance without treating blocked data as approved."""

    codes = list(codes)
    metadata_status: Counter[str] = Counter()
    return_basis: Counter[str] = Counter()
    adjusted_proven = 0
    metadata_files = 0
    for code in codes:
        metadata_path = nav_dir / f"{code}.metadata.json"
        if not metadata_path.exists():
            metadata_status["missing"] += 1
            continue
        metadata_files += 1
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            metadata_status["invalid"] += 1
            continue
        metadata_status[str(metadata.get("source_approval_status") or "unknown")] += 1
        return_basis[str(metadata.get("return_basis") or "unknown")] += 1
        if metadata.get("adjusted_nav_semantics_proven") is True:
            adjusted_proven += 1
    return {
        "codes_checked": len(codes),
        "metadata_files": metadata_files,
        "source_approval_status": dict(sorted(metadata_status.items())),
        "return_basis": dict(sorted(return_basis.items())),
        "adjusted_nav_semantics_proven": adjusted_proven,
    }


def run_demo(
    *,
    probe_path: Path = DEFAULT_PROBE,
    derived_path: Path = DEFAULT_DERIVED,
    normalized_path: Path = DEFAULT_NORMALIZED,
    nav_dir: Path = DEFAULT_NAV_DIR,
    holdings_path: Path = DEFAULT_HOLDINGS,
    pool_path: Path = DEFAULT_FUND_POOL,
    output_prefix: Path = DEFAULT_OUT,
) -> dict[str, Any]:
    probe_rows = read_jsonl(probe_path)
    derived_rows = read_jsonl(derived_path)
    normalized_rows = read_jsonl(normalized_path)
    daily_rows = build_daily_rows(probe_rows, derived_rows, normalized_rows)
    success_rows = [row for row in probe_rows if row.get("status") == "completed"]
    quality_rows = [row for row in probe_rows if eligible_probe_record(row)]
    failed_rows = [row for row in probe_rows if row.get("status") == "failed"]

    pool_payload = json.loads(pool_path.read_text(encoding="utf-8"))
    target_daily_rows = build_target_daily_rows(
        probe_rows,
        normalized_rows,
        pool_payload,
    )
    for daily in daily_rows:
        daily["target_scope"] = resolve_policy_scope(
            target_ids=daily.get("policy_target_ids", []),
            target_names=daily.get("policy_target_names", []),
            industry_pools=pool_payload,
        ).to_dict()
    target_candidate_codes = sorted(
        {
            str(code).zfill(6)
            for daily in target_daily_rows
            for code in (daily.get("target_scope") or {}).get("fund_codes", [])
        }
    )
    target_candidate_nav = load_nav_series(nav_dir, target_candidate_codes)

    agriculture_candidate_codes, control_candidate_codes = load_fund_codes(
        holdings_path,
        pool_path,
        nav_dir,
    )
    agriculture_candidate_nav = load_nav_series(nav_dir, agriculture_candidate_codes)
    control_candidate_nav = load_nav_series(nav_dir, control_candidate_codes)
    event_start = parse_date(daily_rows[0]["date"]) if daily_rows else None
    if event_start is not None:
        agriculture_nav = filter_nav_series_before(agriculture_candidate_nav, event_start)
        control_nav = filter_nav_series_before(control_candidate_nav, event_start)
        target_nav = filter_nav_series_before(target_candidate_nav, event_start)
    else:
        agriculture_nav = agriculture_candidate_nav
        control_nav = control_candidate_nav
        target_nav = target_candidate_nav
    agriculture_codes = sorted(agriculture_nav)
    control_codes = sorted(control_nav)
    target_event_rows = build_target_scoped_event_rows(target_daily_rows, target_nav)
    # The current pool/holdings inputs have no versioned membership history.
    # Keep this closed until both groups can be reconstructed as of each event.
    historical_universe_available = False
    return_basis_is_total_return = all_series_use_total_return(
        agriculture_nav,
        control_nav,
    )
    event_rows, event_summary = build_event_rows(
        daily_rows,
        agriculture_nav,
        control_nav,
        intensity_field="intensity_score",
        historical_universe_available=historical_universe_available,
        probe_coverage_complete=not failed_rows,
        return_basis_is_total_return=return_basis_is_total_return,
    )

    observed_claims = [
        claim
        for row in quality_rows
        for claim in row.get("claims") or []
        if isinstance(claim, Mapping) and claim.get("status") == "observed"
    ]
    observed_claim_ids = {str(claim.get("claim_id")) for claim in observed_claims}
    normalized_used_rows = [
        row
        for row in normalized_rows
        if str(row.get("claim_id")) in observed_claim_ids
    ]
    holdings_columns = set(pd.read_csv(holdings_path, nrows=0).columns)
    holdings_asof_columns = sorted(
        holdings_columns.intersection(
            {"report_date", "publication_date", "available_date", "as_of"}
        )
    )
    industry_files = sorted((ROOT / "data" / "raw" / "market" / "industry_ths").glob("*.csv"))
    industry_start = None
    industry_end = None
    if industry_files:
        first = pd.read_csv(industry_files[0], usecols=["date"])
        dates = pd.to_datetime(first["date"], errors="coerce").dropna()
        if not dates.empty:
            industry_start = dates.min().strftime("%Y-%m-%d")
            industry_end = dates.max().strftime("%Y-%m-%d")

    output_prefix.parent.mkdir(parents=True, exist_ok=True)
    daily_path = Path(f"{output_prefix}.daily.csv")
    events_path = Path(f"{output_prefix}.events.csv")
    target_events_path = Path(f"{output_prefix}.target_scoped_events.csv")
    report_path = Path(f"{output_prefix}.json")
    write_csv(daily_path, daily_rows)
    write_csv(events_path, event_rows)
    write_csv(target_events_path, target_event_rows)

    scope_status_counts = Counter(
        str((row.get("target_scope") or {}).get("status") or "unknown")
        for row in target_daily_rows
    )

    report = {
        "schema": "official-policy-v8-relation-demo-v2",
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "factor_registered": False,
        "network_used": False,
        "model_calls": 0,
        "inputs": {
            "probe": {"path": str(probe_path.relative_to(ROOT)), "sha256": sha256(probe_path)},
            "derived": {"path": str(derived_path.relative_to(ROOT)), "sha256": sha256(derived_path)},
            "normalized": {"path": str(normalized_path.relative_to(ROOT)), "sha256": sha256(normalized_path)},
            "holdings": {"path": str(holdings_path.relative_to(ROOT)), "sha256": sha256(holdings_path)},
            "fund_pool": {"path": str(pool_path.relative_to(ROOT)), "sha256": sha256(pool_path)},
        },
        "probe_coverage": {
            "records_total": len(probe_rows),
            "records_completed": len(success_rows),
            "records_quality_eligible": len(quality_rows),
            "records_excluded_quality": len(success_rows) - len(quality_rows),
            "records_failed": len(failed_rows),
            "observed_claims": len(observed_claims),
            "date_start": min((row["date"] for row in daily_rows), default=None),
            "date_end": max((row["date"] for row in daily_rows), default=None),
            "failed_reason_counts": dict(
                Counter(str(row.get("failure_reason") or "unknown") for row in failed_rows)
            ),
        },
        "policy_preview": {
            "daily_event_count": len(daily_rows),
            "derived_records": len(derived_rows),
            "normalized_records": len(normalized_rows),
            "normalization_records_used": len(normalized_used_rows),
            "normalization_matched_claims": sum(
                bool(row.get("matched_subsets")) for row in normalized_used_rows
            ),
            "normalization_actor_claims": sum(
                bool(row.get("actor_claim")) for row in normalized_used_rows
            ),
            "primary_intensity_definition": "mean signed claim score per document, averaged across documents on the date",
            "target_intensity_definition": "exploratory target-matched score; not used for the primary event labels",
            "daily_csv": display_path(daily_path),
        },
        "policy_target_routing": {
            "routing_version": str(
                next(
                    (
                        (row.get("target_scope") or {}).get("routing_version")
                        for row in daily_rows
                        if (row.get("target_scope") or {}).get("routing_version")
                    ),
                    "factor-fund-scope-v1",
                )
            ),
            "primary_scope": "policy_target_to_related_industry_fund_pool",
            "scope_status_counts": dict(sorted(scope_status_counts.items())),
            "daily_union_scope_status_counts": dict(
                sorted(
                    Counter(
                        str((row.get("target_scope") or {}).get("status") or "unknown")
                        for row in daily_rows
                    ).items()
                )
            ),
            "target_daily_row_count": len(target_daily_rows),
            "target_candidate_fund_codes": target_candidate_codes,
            "target_candidate_fund_count": len(target_candidate_codes),
            "target_nav_series_loaded": len(target_candidate_nav),
            "target_nav_series_after_universe_filter": len(target_nav),
            "membership_basis": "industry_fund_pool_name_keyword_static_research_proxy",
            "unmapped_targets_are_not_broadcast": True,
            "target_scoped_events_csv": display_path(target_events_path),
            "target_scoped_event_count": len(target_event_rows),
        },
        "industry_return_alignment": {
            "policy_date_start": min((row["date"] for row in daily_rows), default=None),
            "policy_date_end": max((row["date"] for row in daily_rows), default=None),
            "industry_index_date_start": industry_start,
            "industry_index_date_end": industry_end,
            "overlap": bool(
                daily_rows
                and industry_start
                and max(row["date"] for row in daily_rows) >= industry_start
                and min(row["date"] for row in daily_rows) <= industry_end
            ),
            "status": "not_aligned_policy_2021_vs_industry_index_2023_plus",
        },
        "fund_nav_event_demo": {
            "agriculture_pool_proxy_codes": agriculture_codes,
            "agriculture_pool_candidate_codes": agriculture_candidate_codes,
            "agriculture_candidate_nav_series_loaded": len(agriculture_candidate_nav),
            "agriculture_nav_series_loaded": len(agriculture_nav),
            "control_holdings_proxy_codes": control_codes,
            "control_holdings_candidate_codes": control_candidate_codes,
            "control_candidate_nav_series_loaded": len(control_candidate_nav),
            "control_nav_series_loaded": len(control_nav),
            "event_alignment": "publication_date_to_strictly_next_available_nav_date",
            "return_basis": (
                "acc_nav_research_only"
                if return_basis_is_total_return
                else "not_common_total_return_basis"
            ),
            "return_basis_by_group": {
                "agriculture": sorted(
                    {str(series.attrs.get("return_basis")) for series in agriculture_nav.values()}
                ),
                "control": sorted(
                    {str(series.attrs.get("return_basis")) for series in control_nav.values()}
                ),
            },
            "return_basis_proven_by_group": {
                "agriculture": sum(
                    series.attrs.get("return_basis_proven") is True
                    for series in agriculture_nav.values()
                ),
                "control": sum(
                    series.attrs.get("return_basis_proven") is True
                    for series in control_nav.values()
                ),
            },
            "return_horizon_definition": (
                "h subsequent available NAV observations after the strict post-event entry observation"
            ),
            "universe_freeze_date": None if event_start is None else event_start.strftime("%Y-%m-%d"),
            "nav_input_audit": nav_input_audit(
                nav_dir,
                sorted(set(agriculture_candidate_codes + control_candidate_codes)),
            ),
            "universe_audit": {
                "agriculture_source": "industry_fund_pool.json",
                "control_source": "fund_holdings.csv",
                "candidate_universe_overlap": len(
                    set(agriculture_candidate_codes).intersection(control_candidate_codes)
                ),
                "historical_holdings_asof_columns": holdings_asof_columns,
                "historical_membership_available": historical_universe_available,
                "status": "proxy_only_current_source_snapshots",
            },
            "events_csv": display_path(events_path),
            "scope_note": "The agriculture/control fields above are legacy proxy controls; target_scoped_events.csv is the target-routed view.",
            **event_summary,
        },
        "limitations": [
            "The policy factor is a research preview built from partial probe coverage, not a five-year result.",
            "target normalization is keyword/dictionary matching and has only exploratory coverage.",
            "The primary intensity is a document-count-normalized signed claim score, not a validated industry factor.",
            "Target normalization has no point-in-time availability timestamp and is retained for description, not the primary signal.",
            "Target-scoped event rows use explicit policy target mappings and related static fund pools; unknown targets produce no fund return.",
            "Signal summaries require available_at before entry; post-hoc model extraction is excluded from the primary result.",
            "Events closer than the maximum horizon are retained in the CSV but excluded from summary statistics.",
            "Agriculture and control fund groups are current proxies; historical membership and holdings as-of dates are unavailable.",
            "The two proxy groups come from different source universes, so their spread is not an apples-to-apples portfolio comparison.",
            "NAV files do not share a proven accumulated-NAV total-return basis; dividends, distributions, and source approval are not proven.",
            "NAV publication availability and execution/settlement timing are not proven; the strict next date is a conservative label, not an executable fill.",
            "NAV event returns are exploratory outcomes and do not establish exposure, causality, alpha, or recommendations.",
            "Multiple horizons and intensity thresholds are descriptive comparisons without multiple-testing correction or an untouched holdout.",
            "Industry-index returns do not overlap the 2021 policy dates, so no policy-to-industry return test is reported.",
            "No Gate unlock, factor registration, shadow signal, backtest, or production action was performed.",
        ],
    }
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", type=Path, default=DEFAULT_PROBE)
    parser.add_argument("--derived", type=Path, default=DEFAULT_DERIVED)
    parser.add_argument("--normalized", type=Path, default=DEFAULT_NORMALIZED)
    parser.add_argument("--nav-dir", type=Path, default=DEFAULT_NAV_DIR)
    parser.add_argument("--holdings", type=Path, default=DEFAULT_HOLDINGS)
    parser.add_argument("--fund-pool", type=Path, default=DEFAULT_FUND_POOL)
    parser.add_argument("--output-prefix", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)
    report = run_demo(
        probe_path=args.probe,
        derived_path=args.derived,
        normalized_path=args.normalized,
        nav_dir=args.nav_dir,
        holdings_path=args.holdings,
        pool_path=args.fund_pool,
        output_prefix=args.output_prefix,
    )
    demo = report["fund_nav_event_demo"]
    print(
        "records={records_completed}/{records_total} claims={claims} events={events} "
        "eligible={eligible} agri_nav={agri} control_nav={control}".format(
            records_completed=report["probe_coverage"]["records_completed"],
            records_total=report["probe_coverage"]["records_total"],
            claims=report["probe_coverage"]["observed_claims"],
            events=demo["event_count"],
            eligible=demo["analysis_eligible_event_count"],
            agri=demo["agriculture_nav_series_loaded"],
            control=demo["control_nav_series_loaded"],
        )
    )
    print(f"wrote {args.output_prefix}.json")
    print(f"wrote {args.output_prefix}.daily.csv")
    print(f"wrote {args.output_prefix}.events.csv")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
