"""公共指标计算：NAV加载、日收益率、Sharpe/回撤/胜率。

所有模块（benchmark/engine/walkforward）共用此模块，消除重复代码。
"""

from __future__ import annotations

import logging
import csv
import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Mapping, Sequence, TypedDict

import numpy as np
import pandas as pd

from core.config import DATA_DIR
from core.interface_observations import (
    INTERFACE_EXPLICIT_OBSERVED,
    INTERFACE_NOT_OBSERVED,
    INTERFACE_OBSERVATION_STATUSES,
    UNKNOWN as INTERFACE_UNKNOWN,
    audit_interface_observations,
    extract_observation_records,
    normalize_nav_field,
    parse_observation_date,
    valid_sha256,
)

log = logging.getLogger(__name__)

NAV_DIR = DATA_DIR / "historical" / "nav"

NAV_CANDIDATE_COLUMNS = ("adjusted_nav", "acc_nav", "unit_nav", "nav")
RETURN_NAV_PRIORITY = ("adjusted_nav", "acc_nav", "unit_nav", "nav")
EXECUTION_NAV_PRIORITY = ("unit_nav", "nav")
MAX_NAV_GAP_DAYS = 45
NAV_SOURCE_METADATA_FIELDS = (
    "source_id",
    "source_family",
    "source_version",
    "currency",
    "timezone",
    "date_semantics",
    "sha256",
)
RETURN_BASIS_ADJUSTED_RESEARCH = "adjusted_nav_research_candidate"
RETURN_BASIS_ACC_RESEARCH = "acc_nav_research_only"
RETURN_BASIS_UNIT_RESEARCH = "unit_nav_unadjusted_research_only"
RETURN_BASIS_NONE_RESEARCH = "no_usable_nav_research_only"
DEFAULT_RETURN_BASIS = RETURN_BASIS_UNIT_RESEARCH
RETURN_NAV_USAGES = frozenset({"return_metric", "drawdown", "momentum", "ic"})
NAV_USAGES = RETURN_NAV_USAGES | {"execution_price"}
NavUsage = Literal["execution_price", "return_metric", "drawdown", "momentum", "ic"]


def _metadata_value(metadata: Mapping[str, object], key: str) -> str:
    value = metadata.get(key)
    if value is None or (isinstance(value, str) and value == ""):
        return ""
    try:
        if bool(pd.isna(value)):
            return ""
    except (TypeError, ValueError):
        pass
    text = str(value).strip()
    if text.upper() in {"NA", "N/A", "NONE", "NULL", "UNKNOWN"}:
        return ""
    return text


def _normalize_return_basis(label: str | None) -> str:
    """Normalize public basis aliases to the explicit research labels."""
    normalized = str(label or "").strip()
    return {
        "adjusted_nav": RETURN_BASIS_ADJUSTED_RESEARCH,
        "acc_nav": RETURN_BASIS_ACC_RESEARCH,
        "unit_nav": RETURN_BASIS_UNIT_RESEARCH,
        "unit_nav_unadjusted": RETURN_BASIS_UNIT_RESEARCH,
        "nav": RETURN_BASIS_UNIT_RESEARCH,
    }.get(normalized, normalized)


def _adjusted_nav_semantics_proven(metadata: Mapping[str, object]) -> bool:
    """Return True only for an explicitly documented adjusted-NAV field."""
    if metadata.get("adjusted_nav_semantics_proven") is True:
        return True
    proof = metadata.get("adjusted_nav_proof")
    if isinstance(proof, Mapping):
        return proof.get("explicit") is True or str(proof.get("status", "")).lower() == "proven"
    return False


def _manifest_path() -> Path:
    return Path(__file__).resolve().parent.parent / "docs" / "nav_historical_manifest.csv"


def load_nav_source_metadata(code: str, path: Path | None = None) -> dict[str, object]:
    """Read frozen source metadata for one NAV file without inventing defaults.

    The current pilot manifest intentionally lacks several fields, so this
    function returns an incomplete mapping and callers must fail closed rather
    than treating the filename as a source/version declaration.
    """
    nav_path = path or (NAV_DIR / f"{code}.csv")
    metadata_paths = (
        nav_path.with_suffix(".metadata.json"),
        Path(f"{nav_path}.metadata.json"),
    )
    for metadata_path in metadata_paths:
        if not metadata_path.exists():
            continue
        try:
            import json

            payload = json.loads(metadata_path.read_text(encoding="utf-8"))
            if isinstance(payload, Mapping):
                result = dict(payload)
                if nav_path.exists() and result.get("sha256"):
                    digest = hashlib.sha256(nav_path.read_bytes()).hexdigest()
                    result["sha256_verified"] = digest == str(result["sha256"]).strip().lower()
                return result
        except (OSError, ValueError):
            continue

    manifest_path = _manifest_path()
    if not manifest_path.exists():
        return {}
    try:
        with manifest_path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = csv.DictReader(handle)
            rel_path = nav_path.resolve().relative_to(manifest_path.parent.parent).as_posix()
            for row in rows:
                if str(row.get("code") or "") == str(code) or str(row.get("path") or "") == rel_path:
                    result: dict[str, object] = {
                        key: row[key].strip()
                        for key in NAV_SOURCE_METADATA_FIELDS
                        if row.get(key) not in (None, "")
                    }
                    result["manifest_path"] = str(manifest_path)
                    result["manifest_code"] = str(row.get("code") or code)
                    result["manifest_sha256"] = str(row.get("sha256") or "")
                    if nav_path.exists() and row.get("sha256"):
                        digest = hashlib.sha256(nav_path.read_bytes()).hexdigest()
                        result["sha256_verified"] = digest == str(row["sha256"]).strip().lower()
                    return result
    except (OSError, ValueError):
        return {}
    return {}
NAV_PURPOSES = frozenset(
    {
        "execution_price",
        "return_metric",
        "factor_research",
        "signal_research",
        "benchmark_return",
    }
)
NAV_MODES = frozenset({"research_only", "credible_production"})
RESEARCH_INPUT_LANES = frozenset(
    {"strict_research", "interface_observed_research_only"}
)
DEFAULT_RESEARCH_INPUT_LANE = "strict_research"
MIN_INTERFACE_OBSERVATIONS = 252


# ── 数据结构 ─────────────────────────────────────────────────────────────────


class MetricsResult(TypedDict):
    """标准化指标结果。"""
    name: str
    total_return: float
    annualized_return: float
    sharpe: float
    max_drawdown: float
    volatility: float
    win_rate: float
    trading_days: int


@dataclass(frozen=True)
class NavSelection:
    """Selected NAV series and its basis metadata."""

    series: pd.Series
    selected_column: str
    nav_type: str
    return_basis: str
    dividend_adjusted: bool
    usage: str
    context: str = ""
    flags: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()

    def to_metadata(self) -> dict[str, object]:
        return {
            "selected_column": self.selected_column,
            "nav_type": self.nav_type,
            "return_basis": self.return_basis,
            "dividend_adjusted": self.dividend_adjusted,
            "usage": self.usage,
            "context": self.context,
            "flags": list(self.flags),
            "warnings": list(self.warnings),
            "assumptions": list(self.assumptions),
        }


class NavBasisError(ValueError):
    """Raised when a NAV basis cannot be resolved without guessing."""


@dataclass(frozen=True)
class NavResolution(NavSelection):
    """Strict NAV resolution with a complete, serializable contract record.

    ``NavSelection`` remains the compatibility representation used by older
    callers.  New callers should consume ``metadata`` and keep the returned
    series separate for execution and return calculations.
    """

    metadata: dict[str, object] = field(default_factory=dict)

    @property
    def nav_basis_used(self) -> str:
        return str(self.metadata.get("nav_basis_used") or "")

    @property
    def purpose(self) -> str:
        return str(self.metadata.get("purpose") or self.usage)

    @property
    def mode(self) -> str:
        return str(self.metadata.get("mode") or "")

    def to_metadata(self) -> dict[str, object]:
        return dict(self.metadata)


# ── NAV 加载 ─────────────────────────────────────────────────────────────────


def _column_complete_positive(df: pd.DataFrame, column: str) -> bool:
    if column not in df.columns or df.empty:
        return False
    values = pd.to_numeric(df[column], errors="coerce")
    arr = values.to_numpy(dtype=float)
    return bool(len(arr) and np.isfinite(arr).all() and (arr > 0).all())


def classify_nav_basis(
    df: pd.DataFrame,
    context: str = "nav_basis",
    *,
    return_basis: str | None = None,
) -> dict[str, object]:
    """Classify available NAV return basis without promoting it to production.

    This coverage helper is intentionally metadata-only. It mirrors the return
    priority used by ``select_nav_series`` while making the research boundary
    explicit for manifests and research inventories.
    """
    if not isinstance(df, pd.DataFrame):
        raise TypeError(f"NAV basis classification failed ({context}): expected DataFrame")

    columns = set(map(str, df.columns))
    has_unit_nav = "unit_nav" in columns
    has_acc_nav = "acc_nav" in columns
    has_adjusted_nav = "adjusted_nav" in columns
    acc_complete = _column_complete_positive(df, "acc_nav")
    adjusted_complete = _column_complete_positive(df, "adjusted_nav")
    unit_complete = _column_complete_positive(df, "unit_nav")
    legacy_nav_complete = _column_complete_positive(df, "nav")

    explicit_basis = _normalize_return_basis(return_basis)
    if explicit_basis:
        try:
            requested_kind = _basis_kind(explicit_basis)
        except NavBasisError:
            requested_kind = ""
        explicit_columns = {
            "adjusted": "adjusted_nav",
            "acc": "acc_nav",
            "unit": "unit_nav" if unit_complete else "nav",
        }
        selected = explicit_columns.get(requested_kind, "")
        selected_complete = bool(
            selected and _column_complete_positive(df, selected)
        )
        if selected_complete:
            nav_basis_used = selected
            return_basis_value = explicit_basis
            degraded = requested_kind != "adjusted"
            degraded_reason = (
                "explicit_unit_nav_research_basis"
                if requested_kind == "unit"
                else ""
            )
        else:
            nav_basis_used = ""
            return_basis_value = RETURN_BASIS_NONE_RESEARCH
            degraded = True
            degraded_reason = f"requested_{explicit_basis}_unavailable"
    elif adjusted_complete:
        nav_basis_used = "adjusted_nav"
        return_basis_value = RETURN_BASIS_ADJUSTED_RESEARCH
        degraded = False
        degraded_reason = ""
    elif acc_complete:
        nav_basis_used = "acc_nav"
        return_basis_value = RETURN_BASIS_ACC_RESEARCH
        degraded = True
        degraded_reason = "missing_adjusted_nav"
    elif unit_complete:
        nav_basis_used = "unit_nav"
        return_basis_value = RETURN_BASIS_UNIT_RESEARCH
        degraded = True
        degraded_reason = "missing_adjusted_and_acc_nav"
    elif legacy_nav_complete:
        nav_basis_used = "nav"
        return_basis_value = RETURN_BASIS_UNIT_RESEARCH
        degraded = True
        degraded_reason = "legacy_nav_column_unit_nav_unadjusted"
    else:
        nav_basis_used = ""
        return_basis_value = RETURN_BASIS_NONE_RESEARCH
        degraded = True
        degraded_reason = "no_complete_positive_nav_basis"

    return {
        "has_unit_nav": has_unit_nav,
        "has_acc_nav": has_acc_nav,
        "has_adjusted_nav": has_adjusted_nav,
        "acc_nav_complete_positive": acc_complete,
        "adjusted_nav_complete_positive": adjusted_complete,
        "nav_basis_used": nav_basis_used,
        "return_basis_candidate": return_basis_value,
        "return_basis": return_basis_value,
        "research_only": True,
        "production_allowed": False,
        "degraded": degraded,
        "degraded_reason": degraded_reason,
    }


def _context_prefix(context: str | None) -> str:
    return f" ({context})" if context else ""


def _sample_index(values: pd.Index, limit: int = 5) -> list[object]:
    return list(values[:limit])


def validate_nav_dataframe(df: pd.DataFrame, context: str = "nav_dataframe") -> pd.DataFrame:
    """Validate and normalize a NAV frame without fabricating NAV columns.

    Required invariants:
    - non-empty frame with a parseable, non-null ``date`` column
    - unique dates
    - at least one NAV candidate column
    - every present NAV candidate column is numeric and strictly positive

    Returns a copy sorted by ascending date.
    """
    label = _context_prefix(context)
    if not isinstance(df, pd.DataFrame):
        raise TypeError(f"NAV frame validation failed{label}: expected DataFrame, got {type(df).__name__}")
    if df.empty:
        raise ValueError(f"NAV frame validation failed{label}: empty data")
    if "date" not in df.columns:
        raise ValueError(f"NAV frame validation failed{label}: missing required column 'date'")

    out = df.copy()
    raw_date = out["date"]
    parsed_date = pd.to_datetime(raw_date, errors="coerce")
    bad_date = parsed_date.isna()
    if bad_date.any():
        rows = _sample_index(out.index[bad_date])
        raise ValueError(
            f"NAV frame validation failed{label}: date contains empty or unparseable values "
            f"at rows {rows}"
        )
    out["date"] = parsed_date.dt.normalize()

    if not out["date"].is_monotonic_increasing:
        raise ValueError(
            f"NAV frame validation failed{label}: dates must be strictly increasing"
        )

    duplicate_dates = out["date"].duplicated(keep=False)
    if duplicate_dates.any():
        dates = [d.strftime("%Y-%m-%d") for d in out.loc[duplicate_dates, "date"].drop_duplicates().head(5)]
        rows = _sample_index(out.index[duplicate_dates])
        raise ValueError(
            f"NAV frame validation failed{label}: duplicate date values {dates} at rows {rows}"
        )

    candidate_columns = [c for c in NAV_CANDIDATE_COLUMNS if c in out.columns]
    if not candidate_columns:
        expected = ", ".join(NAV_CANDIDATE_COLUMNS)
        raise ValueError(
            f"NAV frame validation failed{label}: missing NAV candidate column; expected one of {expected}"
        )

    for col in candidate_columns:
        values = pd.to_numeric(out[col], errors="coerce")
        arr = values.to_numpy(dtype=float)
        bad_value = pd.Series((~np.isfinite(arr)) | (arr <= 0), index=out.index)
        if bad_value.any():
            rows = _sample_index(out.index[bad_value])
            examples = out.loc[bad_value, ["date", col]].head(5).to_dict("records")
            raise ValueError(
                f"NAV frame validation failed{label}: column '{col}' must be numeric and > 0; "
                f"bad rows {rows}, examples {examples}"
            )
        out[col] = values.astype(float)

    attrs = dict(df.attrs)
    out = out.sort_values("date").reset_index(drop=True)
    out.attrs.update(attrs)
    return out


def _metadata_text(metadata: Mapping[str, object], *keys: str) -> str:
    for key in keys:
        value = _metadata_value(metadata, key)
        if value:
            return value
    return ""


def _basis_kind(label: str) -> str:
    normalized = str(label or "").strip().lower()
    if normalized in {
        "adjusted_nav",
        "adjusted_nav_research_candidate",
    }:
        return "adjusted"
    if normalized in {"acc_nav", "acc_nav_research_only"}:
        return "acc"
    if normalized in {
        "nav",
        "unit_nav",
        "unit_nav_unadjusted",
        "unit_nav_unadjusted_research_only",
        "execution_price_unit_nav",
    }:
        return "unit"
    raise NavBasisError(f"unknown explicit NAV basis '{label}'")


def _required_date_index(required_dates: object) -> pd.DatetimeIndex | None:
    if required_dates is None:
        return None
    if isinstance(required_dates, (str, pd.Timestamp)):
        values = [required_dates]
    else:
        try:
            values = list(required_dates)  # type: ignore[arg-type]
        except TypeError as exc:
            raise NavBasisError("required_dates must be an iterable of dates") from exc
    parsed = pd.to_datetime(values, errors="coerce")
    if parsed.isna().any():
        raise NavBasisError("required_dates contains an empty or unparseable date")
    normalized = pd.DatetimeIndex(parsed).normalize()
    if normalized.has_duplicates:
        raise NavBasisError("required_dates contains duplicate dates")
    return normalized


def _gate_snapshot_values(gate_snapshot: Mapping[str, object]) -> tuple[str, bool]:
    status = _metadata_text(gate_snapshot, "gate_status", "status", "credibility_status")
    if not status or "gate_unlock" not in gate_snapshot:
        raise NavBasisError("gate_snapshot must include gate_status/status and gate_unlock")
    return status, bool(gate_snapshot.get("gate_unlock"))


def _is_blocked_gate(status: str) -> bool:
    normalized = status.strip().lower()
    return normalized == "blocked" or "blocked" in normalized


def resolve_nav_basis(
    df: pd.DataFrame,
    purpose: str,
    mode: str,
    source_metadata: Mapping[str, object] | None,
    gate_snapshot: Mapping[str, object] | None,
    required_dates: Sequence[object] | pd.Index | None = None,
    code: str | None = None,
) -> NavResolution:
    """Resolve one NAV basis under an explicit purpose/mode contract.

    The resolver never infers a return basis from a column merely because the
    column exists.  Return-style callers must declare one of the research-only
    labels or an approved production adjusted basis.  Missing metadata,
    incomplete coverage, invalid values, and mixed-basis inputs fail closed.
    """
    if purpose not in NAV_PURPOSES:
        raise NavBasisError(
            f"unknown NAV purpose '{purpose}'; expected one of {sorted(NAV_PURPOSES)}"
        )
    if mode not in NAV_MODES:
        raise NavBasisError(
            f"unknown NAV mode '{mode}'; expected one of {sorted(NAV_MODES)}"
        )
    if not isinstance(source_metadata, Mapping):
        raise NavBasisError("source_metadata is required; NAV source identity cannot be guessed")
    if not isinstance(gate_snapshot, Mapping):
        raise NavBasisError("gate_snapshot is required; Gate state cannot be guessed")

    source_id = _metadata_text(source_metadata, "source_id", "source_identity", "provider")
    source_version = _metadata_text(
        source_metadata,
        "source_version",
        "source_version_or_publication_date",
        "version",
    )
    if mode == "credible_production" and (not source_id or not source_version):
        raise NavBasisError("source_metadata must include source_id and source_version")
    gate_status, gate_unlock = _gate_snapshot_values(gate_snapshot)
    required_index = _required_date_index(required_dates)

    clean = validate_nav_dataframe(df, context=f"resolve_nav_basis:{code or purpose}")
    declared_label = _metadata_text(
        source_metadata,
        "return_basis",
        "selected_basis",
        "nav_basis_used",
        "nav_basis",
        "basis",
    )
    declared_label = {
        "nav": RETURN_BASIS_UNIT_RESEARCH,
        "unit_nav": RETURN_BASIS_UNIT_RESEARCH,
        "unit_nav_unadjusted": RETURN_BASIS_UNIT_RESEARCH,
    }.get(declared_label, declared_label)
    declared_kind: str | None = None
    if declared_label:
        declared_kind = _basis_kind(declared_label)

    if purpose == "execution_price":
        if declared_kind and declared_kind != "unit":
            raise NavBasisError(
                f"execution_price cannot use {declared_label}; only unit_nav or legacy nav is allowed"
            )
        basis_kind = "unit"
    else:
        if not declared_label:
            raise NavBasisError(
                f"{purpose} requires an explicit research/production NAV basis declaration"
            )
        if mode == "research_only" and declared_label not in {
            "adjusted_nav_research_candidate",
            "acc_nav_research_only",
            "unit_nav_unadjusted_research_only",
        }:
            raise NavBasisError(
                f"research_only requires an explicit research basis label; got {declared_label}"
            )
        basis_kind = declared_kind or _basis_kind(declared_label)

    def _candidate_column(kind: str) -> str | None:
        if kind == "adjusted":
            return "adjusted_nav" if "adjusted_nav" in clean.columns else None
        if kind == "acc":
            return "acc_nav" if "acc_nav" in clean.columns else None
        if "unit_nav" in clean.columns:
            return "unit_nav"
        return "nav" if "nav" in clean.columns else None

    selected_column = _candidate_column(basis_kind)
    fallback_from: str | None = None
    fallback_reason: str | None = None
    if selected_column is None:
        allow_fallback = bool(source_metadata.get("allow_fallback", False))
        fallback_label = _metadata_text(source_metadata, "fallback_basis")
        fallback_reason = _metadata_text(source_metadata, "fallback_reason")
        if not allow_fallback or not fallback_label or not fallback_reason:
            raise NavBasisError(
                f"declared NAV basis {declared_label or basis_kind} is unavailable; "
                "implicit fallback is forbidden"
            )
        if mode != "research_only":
            raise NavBasisError("credible_production cannot use a degraded NAV fallback")
        fallback_kind = _basis_kind(fallback_label)
        if fallback_kind == "adjusted":
            raise NavBasisError("research fallback cannot promote an adjusted NAV candidate")
        selected_column = _candidate_column(fallback_kind)
        if selected_column is None:
            raise NavBasisError(f"explicit fallback basis {fallback_label} is unavailable")
        fallback_from = declared_label
        basis_kind = fallback_kind
        declared_label = fallback_label

    if required_index is not None:
        missing = required_index.difference(pd.DatetimeIndex(clean["date"]))
        if len(missing):
            sample = [d.strftime("%Y-%m-%d") for d in missing[:5]]
            raise NavBasisError(
                f"NAV coverage is incomplete for {code or '<unknown>'}; missing required dates {sample}"
            )

    series = clean.set_index("date")[selected_column].rename(selected_column)
    if series.index.has_duplicates or not series.index.is_monotonic_increasing:
        raise NavBasisError("resolved NAV series must have unique, strictly increasing dates")
    values = series.to_numpy(dtype=float)
    if not np.isfinite(values).all() or not (values > 0).all():
        raise NavBasisError("resolved NAV series contains non-finite or non-positive values")

    source_approved = bool(
        source_metadata.get(
            "source_approved",
            source_metadata.get(
                "approved",
                gate_snapshot.get("source_approved", gate_snapshot.get("adjusted_nav_source_approved", False)),
            ),
        )
    )
    requested_production_allowed = bool(
        source_metadata.get(
            "production_allowed",
            gate_snapshot.get("production_allowed", False),
        )
    )

    if mode == "credible_production":
        if purpose == "execution_price":
            raise NavBasisError("execution_price is not a credible return basis")
        if basis_kind != "adjusted":
            raise NavBasisError("credible_production requires adjusted_nav")
        if declared_label != "adjusted_nav":
            raise NavBasisError(
                "credible_production requires the explicit adjusted_nav basis label"
            )
        if not source_approved:
            raise NavBasisError("credible_production requires source_approved=true")
        if not requested_production_allowed:
            raise NavBasisError("credible_production requires production_allowed=true")
        if not gate_unlock or _is_blocked_gate(gate_status):
            raise NavBasisError(
                f"credible_production rejected by Gate: status={gate_status}, gate_unlock={gate_unlock}"
            )
        return_basis = "adjusted_nav"
        research_only = False
        production_allowed = True
        degraded = False
        degraded_reason = ""
    elif purpose == "execution_price":
        return_basis = "execution_price_unit_nav"
        research_only = True
        production_allowed = False
        degraded = False
        degraded_reason = ""
    elif basis_kind == "adjusted":
        return_basis = "adjusted_nav_research_candidate"
        research_only = True
        production_allowed = False
        degraded = False
        degraded_reason = ""
    elif basis_kind == "acc":
        return_basis = "acc_nav_research_only"
        research_only = True
        production_allowed = False
        degraded = True
        degraded_reason = "acc_nav_research_only_not_adjusted_nav"
    else:
        return_basis = "unit_nav_unadjusted_research_only"
        research_only = True
        production_allowed = False
        degraded = True
        degraded_reason = (
            "legacy_nav_column_unit_nav_unadjusted"
            if selected_column == "nav"
            else "unit_nav_unadjusted_research_only"
        )

    nav_basis_used = "unit_nav" if selected_column == "nav" else selected_column
    coverage_start = series.index[0].strftime("%Y-%m-%d")
    coverage_end = series.index[-1].strftime("%Y-%m-%d")
    gaps = pd.DatetimeIndex(series.index).to_series().diff().dt.days.dropna()
    max_gap_days = int(gaps.max()) if not gaps.empty else 0
    missing_source_metadata = [
        key for key in NAV_SOURCE_METADATA_FIELDS
        if not _metadata_value(source_metadata, key)
    ]
    declared_sha256 = _metadata_value(source_metadata, "sha256")
    if declared_sha256 and (
        len(declared_sha256) != 64
        or any(char not in "0123456789abcdefABCDEF" for char in declared_sha256)
    ):
        raise NavBasisError("source metadata sha256 is invalid")
    if source_metadata.get("sha256_verified") is False:
        raise NavBasisError("NAV source sha256 does not match the source file")
    metadata: dict[str, object] = {
        "selected_column": selected_column,
        "nav_basis_used": nav_basis_used,
        "return_basis": return_basis,
        "purpose": purpose,
        "mode": mode,
        "source_approved": source_approved,
        "research_only": research_only,
        "production_allowed": production_allowed,
        "gate_status": gate_status,
        "gate_unlock": gate_unlock,
        "degraded": degraded,
        "degraded_reason": degraded_reason,
        "fallback_from": fallback_from,
        "fallback_reason": fallback_reason,
        "coverage_start": coverage_start,
        "coverage_end": coverage_end,
        "row_count": int(len(series)),
        "source_id": source_id,
        "source_version": source_version,
        "source_metadata_complete": not missing_source_metadata,
        "missing_source_metadata": missing_source_metadata,
        "source_family": _metadata_text(source_metadata, "source_family"),
        "currency": _metadata_text(source_metadata, "currency"),
        "timezone": _metadata_text(source_metadata, "timezone"),
        "date_semantics": _metadata_text(source_metadata, "date_semantics"),
        "sha256": _metadata_text(source_metadata, "sha256"),
        "max_gap_days": max_gap_days,
        "code": code,
    }
    if required_index is not None:
        metadata["required_dates_start"] = required_index[0].strftime("%Y-%m-%d") if len(required_index) else None
        metadata["required_dates_end"] = required_index[-1].strftime("%Y-%m-%d") if len(required_index) else None

    flags: list[str] = []
    warnings: list[str] = []
    assumptions: list[str] = []
    if purpose == "execution_price":
        flags.append("execution_price")
        assumptions.append("execution_uses_unit_nav")
    elif basis_kind == "acc":
        assumptions.append("acc_nav_is_research_only_not_adjusted_nav")
    elif basis_kind == "adjusted" and mode == "research_only":
        flags.append("adjusted_nav_research_candidate")
    else:
        flags.append("unit_nav_unadjusted")
        warnings.append("return_metric_uses_unit_nav_unadjusted_research_only")
    if selected_column == "nav":
        flags.append("legacy_nav_column")
        assumptions.append("nav_column_is_unit_nav")
    if fallback_from:
        flags.append("explicit_fallback")
    if purpose != "execution_price" and basis_kind == "unit":
        assumptions.append("returns_may_be_distorted_by_dividends")

    series.attrs["nav_resolution"] = dict(metadata)
    # Preserve the source contract next to the resolved values so aggregate
    # validators do not need to reconstruct provenance from a filename.
    series.attrs["source_metadata"] = dict(source_metadata)
    series.attrs["gate_snapshot"] = dict(gate_snapshot)
    series.attrs["return_basis"] = return_basis
    series.attrs["dividend_adjusted"] = basis_kind in {"adjusted", "acc"}
    return NavResolution(
        series=series,
        selected_column=selected_column,
        nav_type="unit_nav" if selected_column == "nav" else selected_column,
        return_basis=return_basis,
        dividend_adjusted=basis_kind in {"adjusted", "acc"},
        usage=purpose,
        context=f"resolve_nav_basis:{code or purpose}",
        flags=tuple(flags),
        warnings=tuple(warnings),
        assumptions=tuple(assumptions),
        metadata=metadata,
    )


def ensure_homogeneous_nav_basis(
    resolutions: Mapping[str, NavResolution] | Sequence[NavResolution],
    context: str = "nav_aggregation",
) -> dict[str, str]:
    """Reject a mixed-basis aggregate and return the per-code basis map."""
    if isinstance(resolutions, Mapping):
        items = list(resolutions.items())
    else:
        items = [(str(index), resolution) for index, resolution in enumerate(resolutions)]
    basis_map = {
        str(code): str(resolution.metadata.get("return_basis") or resolution.return_basis)
        for code, resolution in items
    }
    distinct = {basis for basis in basis_map.values() if basis}
    if len(distinct) > 1:
        raise NavBasisError(
            f"{context} cannot combine mixed NAV bases: {sorted(distinct)}; split strata first"
        )
    return basis_map


def _series_contract_metadata(
    code: str,
    series: pd.Series,
    *,
    max_gap_days: int,
    required_start: pd.Timestamp | None,
    required_end: pd.Timestamp | None,
    require_source_metadata: bool = True,
) -> dict[str, object]:
    if not isinstance(series, pd.Series):
        raise NavBasisError(f"{code}: NAV aggregate input must be a Series")
    if series.empty:
        raise NavBasisError(f"{code}: NAV series is empty")

    parsed_index = pd.to_datetime(series.index, errors="coerce")
    if parsed_index.isna().any():
        raise NavBasisError(f"{code}: NAV dates contain unparseable values")
    normalized_index = pd.DatetimeIndex(parsed_index).normalize()
    if normalized_index.has_duplicates or not normalized_index.is_monotonic_increasing:
        raise NavBasisError(f"{code}: NAV dates must be unique and strictly increasing")
    values = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
    if not np.isfinite(values).all() or not (values > 0).all():
        raise NavBasisError(f"{code}: NAV values must be finite and > 0")

    diffs = normalized_index.to_series().diff().dt.days.dropna()
    max_gap = int(diffs.max()) if not diffs.empty else 0
    if max_gap > max_gap_days:
        raise NavBasisError(
            f"{code}: NAV maximum date gap {max_gap} days exceeds {max_gap_days} days"
        )

    coverage_start = normalized_index[0]
    coverage_end = normalized_index[-1]
    if required_start is not None:
        if coverage_start > required_start:
            raise NavBasisError(
                f"{code}: NAV coverage starts {coverage_start.date()}, after required "
                f"start {required_start.date()}"
            )
        prior = normalized_index[normalized_index <= required_start]
        if len(prior) == 0 or (required_start - prior[-1]).days > max_gap_days:
            raise NavBasisError(
                f"{code}: no valid NAV within {max_gap_days} days before {required_start.date()}"
            )
    if required_end is not None:
        if coverage_end < required_end:
            raise NavBasisError(
                f"{code}: NAV coverage ends {coverage_end.date()}, before required "
                f"end {required_end.date()}"
            )
        ending = normalized_index[normalized_index <= required_end]
        if len(ending) == 0 or (required_end - ending[-1]).days > max_gap_days:
            raise NavBasisError(
                f"{code}: no valid NAV within {max_gap_days} days before {required_end.date()}"
            )

    attrs = series.attrs if isinstance(series.attrs, dict) else {}
    resolution = attrs.get("nav_resolution")
    resolution_metadata = dict(resolution) if isinstance(resolution, Mapping) else {}
    source_metadata = attrs.get("source_metadata")
    source_metadata = dict(source_metadata) if isinstance(source_metadata, Mapping) else {}
    # A resolved series carries the frozen source fields in its resolution
    # metadata.  Prefer an explicitly attached source mapping when present,
    # but do not invent any missing values.
    contract_metadata = {**resolution_metadata, **source_metadata}
    basis = str(
        resolution_metadata.get("return_basis")
        or attrs.get("return_basis")
        or ""
    ).strip()
    basis = {
        "adjusted_nav": RETURN_BASIS_ADJUSTED_RESEARCH,
        "acc_nav": RETURN_BASIS_ACC_RESEARCH,
        "unit_nav": RETURN_BASIS_UNIT_RESEARCH,
        "unit_nav_unadjusted": RETURN_BASIS_UNIT_RESEARCH,
        "nav": RETURN_BASIS_UNIT_RESEARCH,
    }.get(basis, basis)
    if not basis:
        raise NavBasisError(f"{code}: NAV return basis metadata is required for aggregation")

    required_metadata = {
        key: _metadata_value(contract_metadata, key)
        for key in NAV_SOURCE_METADATA_FIELDS
    }
    missing_metadata = [key for key, value in required_metadata.items() if not value]
    if missing_metadata and require_source_metadata:
        raise NavBasisError(
            f"{code}: NAV source metadata missing {', '.join(missing_metadata)}"
        )
    digest = required_metadata["sha256"].lower()
    if digest and (
        len(digest) != 64
        or any(char not in "0123456789abcdef" for char in digest)
    ):
        raise NavBasisError(f"{code}: source metadata sha256 is invalid")
    if contract_metadata.get("sha256_verified") is False:
        raise NavBasisError(f"{code}: NAV source sha256 does not match the manifest")
    if _basis_kind(basis) == "adjusted" and not _adjusted_nav_semantics_proven(contract_metadata):
        raise NavBasisError(
            f"{code}: adjusted_nav requires explicit source field semantics proof"
        )

    declared_start = _metadata_value(contract_metadata, "coverage_start")
    declared_end = _metadata_value(contract_metadata, "coverage_end")
    if declared_start and pd.Timestamp(declared_start).normalize() != coverage_start:
        raise NavBasisError(f"{code}: declared coverage_start does not match NAV data")
    if declared_end and pd.Timestamp(declared_end).normalize() != coverage_end:
        raise NavBasisError(f"{code}: declared coverage_end does not match NAV data")

    return {
        "code": str(code),
        "return_basis": basis,
        **required_metadata,
        "coverage_start": coverage_start.strftime("%Y-%m-%d"),
        "coverage_end": coverage_end.strftime("%Y-%m-%d"),
        "max_gap_days": max_gap,
        "adjusted_nav_semantics_proven": _adjusted_nav_semantics_proven(contract_metadata),
        "source_metadata_complete": not missing_metadata,
        "missing_source_metadata": missing_metadata,
    }


def validate_nav_aggregation_contract(
    nav_data: Mapping[str, pd.Series | NavResolution],
    *,
    context: str = "nav_aggregation",
    required_start: object | None = None,
    required_end: object | None = None,
    max_gap_days: int = MAX_NAV_GAP_DAYS,
) -> dict[str, object]:
    """Validate the complete NAV contract before any cross-fund aggregation.

    Basis, source family/version, currency, timezone/date semantics, checksum,
    coverage and stale gaps are all compared or checked here.  This function is
    deliberately strict: missing metadata is an exclusion, never an inferred
    default or a forward-filled value.
    """
    if max_gap_days < 0:
        raise ValueError("max_gap_days must be non-negative")
    start = pd.Timestamp(required_start).normalize() if required_start is not None else None
    end = pd.Timestamp(required_end).normalize() if required_end is not None else None
    if start is not None and end is not None and start > end:
        raise ValueError("required_start must not be after required_end")

    diagnostics: dict[str, dict[str, object]] = {}
    for code in sorted(nav_data, key=str):
        value = nav_data[code]
        series = value.series if isinstance(value, NavResolution) else value
        diagnostics[str(code)] = _series_contract_metadata(
            str(code),
            series,
            max_gap_days=max_gap_days,
            required_start=start,
            required_end=end,
            require_source_metadata=True,
        )

    if not diagnostics:
        return {
            "context": context,
            "valid_code_count": 0,
            "basis_by_code": {},
            "diagnostics_by_code": {},
        }

    comparable_fields = (
        "return_basis",
        "source_family",
        "source_version",
        "currency",
        "timezone",
        "date_semantics",
        "coverage_start",
        "coverage_end",
    )
    for field_name in comparable_fields:
        values = {str(row[field_name]) for row in diagnostics.values()}
        if len(values) > 1:
            raise NavBasisError(
                f"{context} cannot combine mixed {field_name}: {sorted(values)}"
            )

    distinct_basis = {str(row["return_basis"]) for row in diagnostics.values()}
    if "execution_price_unit_nav" in distinct_basis:
        raise NavBasisError(
            f"{context} cannot use execution-price NAV as a return aggregate"
        )

    return {
        "context": context,
        "valid_code_count": len(diagnostics),
        "basis_by_code": {
            code: str(row["return_basis"]) for code, row in diagnostics.items()
        },
        "source_ids": sorted({str(row["source_id"]) for row in diagnostics.values()}),
        "source_family": next(iter(diagnostics.values()))["source_family"],
        "source_version": next(iter(diagnostics.values()))["source_version"],
        "currency": next(iter(diagnostics.values()))["currency"],
        "timezone": next(iter(diagnostics.values()))["timezone"],
        "date_semantics": next(iter(diagnostics.values()))["date_semantics"],
        "diagnostics_by_code": diagnostics,
        "max_gap_days": max(
            int(row["max_gap_days"]) for row in diagnostics.values()
        ),
    }


def validate_research_nav_aggregation_contract(
    nav_data: Mapping[str, pd.Series | NavResolution],
    *,
    context: str = "research_nav_aggregation",
    required_start: object | None = None,
    required_end: object | None = None,
    max_gap_days: int = MAX_NAV_GAP_DAYS,
) -> dict[str, object]:
    """Validate a research aggregate without inventing source identity.

    Research fixtures and existing sidecars may not yet have every source
    field.  They may still be loaded, but basis homogeneity, finite positive
    values, requested coverage, and stale-gap limits remain mandatory.  The
    complete source contract above is still required for production-grade
    aggregation.
    """
    if max_gap_days < 0:
        raise ValueError("max_gap_days must be non-negative")
    start = pd.Timestamp(required_start).normalize() if required_start is not None else None
    end = pd.Timestamp(required_end).normalize() if required_end is not None else None
    if start is not None and end is not None and start > end:
        raise ValueError("required_start must not be after required_end")

    diagnostics: dict[str, dict[str, object]] = {}
    for code in sorted(nav_data, key=str):
        value = nav_data[code]
        series = value.series if isinstance(value, NavResolution) else value
        diagnostics[str(code)] = _series_contract_metadata(
            str(code),
            series,
            max_gap_days=max_gap_days,
            required_start=start,
            required_end=end,
            require_source_metadata=False,
        )

    if not diagnostics:
        return {
            "context": context,
            "status": "research_only",
            "valid_code_count": 0,
            "basis_by_code": {},
            "diagnostics_by_code": {},
        }

    basis_values = {str(row["return_basis"]) for row in diagnostics.values()}
    if len(basis_values) > 1:
        raise NavBasisError(
            f"{context} cannot combine mixed NAV bases: {sorted(basis_values)}"
        )
    # Compare only source fields that are actually present.  A missing field
    # remains blank and is reported, never filled from a filename or context.
    for field_name in (
        "source_family",
        "source_version",
        "currency",
        "timezone",
        "date_semantics",
    ):
        values = {
            str(row[field_name])
            for row in diagnostics.values()
            if str(row[field_name])
        }
        if len(values) > 1:
            raise NavBasisError(
                f"{context} cannot combine mixed {field_name}: {sorted(values)}"
            )

    return {
        "context": context,
        "status": "research_only",
        "valid_code_count": len(diagnostics),
        "basis_by_code": {
            code: str(row["return_basis"]) for code, row in diagnostics.items()
        },
        "source_metadata_complete": all(
            bool(row["source_metadata_complete"]) for row in diagnostics.values()
        ),
        "missing_source_metadata_by_code": {
            code: list(row["missing_source_metadata"])
            for code, row in diagnostics.items()
            if row["missing_source_metadata"]
        },
        "diagnostics_by_code": diagnostics,
        "max_gap_days": max(int(row["max_gap_days"]) for row in diagnostics.values()),
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
    }


def _interface_series_and_rows(
    code: str,
    value: pd.Series | pd.DataFrame | NavResolution,
    *,
    return_basis: str,
) -> tuple[pd.Series, list[dict[str, object]], dict[str, object]]:
    """Normalize one interface-lane input without selecting another NAV lane."""

    if isinstance(value, NavResolution):
        series = value.series.copy()
        attrs = dict(series.attrs if isinstance(series.attrs, dict) else {})
        selected_column = str(value.selected_column or "")
    elif isinstance(value, pd.Series):
        series = value.copy()
        attrs = dict(series.attrs if isinstance(series.attrs, dict) else {})
        selected_column = str(attrs.get("selected_column") or series.name or "")
    elif isinstance(value, pd.DataFrame):
        attrs = dict(value.attrs if isinstance(value.attrs, dict) else {})
        frame = value.copy()
        if "date" in frame.columns:
            dates = pd.to_datetime(frame["date"], errors="coerce")
        else:
            dates = pd.to_datetime(frame.index, errors="coerce")
        if dates.isna().any():
            raise NavBasisError(f"{code}: interface lane contains unparseable dates")
        normalized_dates = pd.DatetimeIndex(dates).normalize()
        if normalized_dates.has_duplicates or not normalized_dates.is_monotonic_increasing:
            raise NavBasisError(f"{code}: interface lane NAV dates must be unique and strictly increasing")
        basis_label = _normalize_return_basis(return_basis)
        kind = _basis_kind(basis_label)
        selected_column = {
            "adjusted": "adjusted_nav",
            "acc": "acc_nav",
            "unit": "unit_nav" if "unit_nav" in frame.columns else "nav",
        }[kind]
        if selected_column not in frame.columns:
            raise NavBasisError(
                f"{code}: interface lane missing selected NAV column {selected_column!r}"
            )
        series = pd.Series(
            pd.to_numeric(frame[selected_column], errors="coerce").to_numpy(dtype=float),
            index=normalized_dates,
            name=selected_column,
        )
    else:
        raise NavBasisError(f"{code}: interface lane input must be a Series or DataFrame")

    parsed_index = pd.to_datetime(series.index, errors="coerce")
    if parsed_index.isna().any():
        raise NavBasisError(f"{code}: interface lane contains unparseable dates")
    normalized_index = pd.DatetimeIndex(parsed_index).normalize()
    if normalized_index.has_duplicates or not normalized_index.is_monotonic_increasing:
        raise NavBasisError(f"{code}: interface lane NAV dates must be unique and strictly increasing")
    values = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
    if not np.isfinite(values).all() or not (values > 0).all():
        raise NavBasisError(f"{code}: interface lane NAV values must be finite and > 0")
    series = pd.Series(values, index=normalized_index, name=selected_column or series.name)
    series.attrs.update(attrs)
    series.attrs["code"] = code
    expected_field = normalize_nav_field(selected_column)
    if not expected_field:
        expected_field = normalize_nav_field(
            {
                RETURN_BASIS_ADJUSTED_RESEARCH: "adjusted_nav",
                RETURN_BASIS_ACC_RESEARCH: "acc_nav",
                RETURN_BASIS_UNIT_RESEARCH: "unit_nav",
            }.get(_normalize_return_basis(return_basis), "")
        )
    rows = [
        {"date": timestamp.strftime("%Y-%m-%d"), expected_field: float(number)}
        for timestamp, number in zip(series.index, series.to_numpy(dtype=float))
    ]
    return series, rows, {
        "selected_column": selected_column,
        "expected_field": expected_field,
    }


def _interface_metadata_for_code(
    code: str,
    series: pd.Series,
    metadata_by_code: Mapping[str, Mapping[str, object]] | None,
) -> dict[str, object]:
    attrs = series.attrs if isinstance(series.attrs, dict) else {}
    source_metadata = attrs.get("source_metadata")
    metadata = dict(source_metadata) if isinstance(source_metadata, Mapping) else {}
    supplied = metadata_by_code or {}
    for key in (code, str(int(code)) if code.isdigit() else code):
        external = supplied.get(key)
        if isinstance(external, Mapping):
            metadata.update(dict(external))
            break
    return metadata


def _interface_csv_hash_verified(code: str, series: pd.Series, metadata: Mapping[str, object]) -> bool:
    declared = str(
        metadata.get("sha256")
        or metadata.get("csv_sha256")
        or metadata.get("nav_sha256")
        or ""
    ).strip().lower()
    if not valid_sha256(declared):
        return False
    source_path_text = str(
        metadata.get("source_path")
        or metadata.get("path")
        or (series.attrs.get("source_path") if isinstance(series.attrs, dict) else "")
        or ""
    ).strip()
    if source_path_text:
        source_path = Path(source_path_text)
        if source_path.is_file():
            digest = hashlib.sha256(source_path.read_bytes()).hexdigest().lower()
            return digest == declared
    return metadata.get("sha256_verified") is True


def validate_interface_observed_research_contract(
    nav_data: Mapping[str, pd.Series | pd.DataFrame | NavResolution],
    *,
    metadata_by_code: Mapping[str, Mapping[str, object]] | None = None,
    context: str = "interface_observed_research_only",
    return_basis: str = DEFAULT_RETURN_BASIS,
    minimum_observations: int = MIN_INTERFACE_OBSERVATIONS,
    min_observations: int | None = None,
    required_start: object | None = None,
    required_end: object | None = None,
) -> dict[str, object]:
    """Validate the isolated interface-observed research input lane.

    This validator intentionally does not call ``validate_nav_aggregation_contract``.
    It requires a verified CSV hash and row-level interface bindings, but it
    does not require official source identity, a license, or economic
    correctness.  ``adjusted_nav`` still needs its existing explicit semantic
    proof and can never be inferred from an interface field name alone.
    """

    minimum = int(min_observations if min_observations is not None else minimum_observations)
    if minimum <= 0:
        raise ValueError("minimum_observations must be positive")
    basis = _normalize_return_basis(return_basis)
    if basis not in {
        RETURN_BASIS_ADJUSTED_RESEARCH,
        RETURN_BASIS_ACC_RESEARCH,
        RETURN_BASIS_UNIT_RESEARCH,
    }:
        raise NavBasisError(f"{context}: unsupported interface NAV basis {return_basis!r}")

    diagnostics: dict[str, dict[str, object]] = {}
    for raw_code in sorted(nav_data, key=str):
        code = str(raw_code)
        series, rows, selected = _interface_series_and_rows(
            code,
            nav_data[raw_code],
            return_basis=basis,
        )
        metadata = _interface_metadata_for_code(code, series, metadata_by_code)
        if not _interface_csv_hash_verified(code, series, metadata):
            raise NavBasisError(f"{code}: interface lane requires a verified CSV sha256")
        proof = _adjusted_nav_semantics_proven(metadata)
        records = extract_observation_records(metadata)
        audit = audit_interface_observations(
            code,
            rows,
            records,
            expected_field=str(selected["expected_field"]),
            response_status=str(metadata.get("interface_observation_status") or INTERFACE_UNKNOWN),
            minimum_observations=minimum,
            adjusted_nav_semantics_proven=proof,
        )
        audit["csv_sha256"] = str(
            metadata.get("sha256")
            or metadata.get("csv_sha256")
            or metadata.get("nav_sha256")
            or ""
        ).strip().lower()
        audit["selected_column"] = selected["selected_column"]
        audit["return_basis"] = basis
        audit["source_credibility"] = "UNVERIFIED"
        diagnostics[code] = audit
        if not bool(audit.get("valid")):
            reasons = ", ".join(str(value) for value in audit.get("reasons") or [])
            raise NavBasisError(
                f"{code}: interface lane rejected: {reasons or 'observation binding failed'}"
            )

    result = {
        "context": context,
        "lane": "interface_observed_research_only",
        "status": "interface_observed_research_only",
        "valid_code_count": len(diagnostics),
        "basis_by_code": {code: str(row["return_basis"]) for code, row in diagnostics.items()},
        "diagnostics_by_code": diagnostics,
        "interface_provenance_by_code": {
            code: {
                "observation_status": row.get("status"),
                "observed_row_count": row.get("observed_row_count"),
                "unique_date_count": row.get("unique_date_count"),
                "date_start": row.get("date_start"),
                "date_end": row.get("date_end"),
                "response_sha256": row.get("response_sha256", []),
                "csv_sha256": row.get("csv_sha256"),
                "observations": row.get("observations", []),
            }
            for code, row in diagnostics.items()
        },
        "interface_observed_research_only": True,
        "source_credibility": "UNVERIFIED",
        "source_approval_status": "not_approved",
        "research_only": True,
        "gate_unlock": False,
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
    }
    if required_start is not None or required_end is not None:
        start = pd.Timestamp(required_start).normalize() if required_start is not None else None
        end = pd.Timestamp(required_end).normalize() if required_end is not None else None
        if start is not None and end is not None and start > end:
            raise ValueError("required_start must not be after required_end")
        for code, row in diagnostics.items():
            if start is not None and pd.Timestamp(str(row["date_start"])).normalize() > start:
                raise NavBasisError(f"{code}: interface observations start after required_start")
            if end is not None and pd.Timestamp(str(row["date_end"])).normalize() < end:
                raise NavBasisError(f"{code}: interface observations end before required_end")
    return result


# Explicit alias for callers that prefer the full lane name.
validate_interface_observed_research_only_contract = validate_interface_observed_research_contract


def validate_real_nav_source_contract(
    nav_data: Mapping[str, pd.Series | NavResolution],
    *,
    context: str = "real_nav_source_contract",
    required_start: object | None = None,
    required_end: object | None = None,
    max_gap_days: int = MAX_NAV_GAP_DAYS,
) -> dict[str, object]:
    """Validate the source contract required by real-data research routes.

    ``validate_research_nav_aggregation_contract`` intentionally accepts
    incomplete fixture metadata.  Real historical files use this stricter
    companion: every series must carry all source identity/field-semantic
    fields and a successful checksum verification.  The function never fills
    missing values from a filename, manifest path, or local context.
    """
    result = validate_nav_aggregation_contract(
        nav_data,
        context=context,
        required_start=required_start,
        required_end=required_end,
        max_gap_days=max_gap_days,
    )
    for code, value in nav_data.items():
        series = value.series if isinstance(value, NavResolution) else value
        attrs = series.attrs if isinstance(series.attrs, dict) else {}
        source_metadata = attrs.get("source_metadata")
        source_metadata = dict(source_metadata) if isinstance(source_metadata, Mapping) else {}
        resolution_metadata = attrs.get("nav_resolution")
        resolution_metadata = (
            dict(resolution_metadata)
            if isinstance(resolution_metadata, Mapping)
            else {}
        )
        merged = {**resolution_metadata, **source_metadata}
        missing = [
            field
            for field in NAV_SOURCE_METADATA_FIELDS
            if not _metadata_value(merged, field)
        ]
        if missing:
            raise NavBasisError(
                f"{code}: nav_contract_rejected: source metadata missing {', '.join(missing)}"
            )
        if merged.get("sha256_verified") is not True:
            raise NavBasisError(
                f"{code}: nav_contract_rejected: sha256 verification is missing or failed"
            )
        if str(merged.get("source_archive") or "").lower() in {
            "raw",
            "raw_archive",
            "data/raw",
        }:
            raise NavBasisError(
                f"{code}: nav_contract_rejected: raw archive is outside the research NAV boundary"
            )

    result.update(
        {
            "strict_source_contract": True,
            "research_only": True,
            "production_allowed": False,
            "gate_unlock": False,
        }
    )
    return result


def select_nav_series(
    df: pd.DataFrame,
    usage: NavUsage | str = "return_metric",
    context: str = "nav_selection",
    *,
    return_basis: str | None = None,
) -> NavSelection:
    """Select the correct NAV basis for a specific usage.

    ``execution_price`` always uses ``unit_nav``/legacy ``nav``.
    Return-style metrics use ``adjusted_nav`` first, then ``acc_nav``, then
    ``unit_nav``/legacy ``nav`` with ``unit_nav_unadjusted`` metadata.
    """
    usage_value = str(usage)
    if usage_value not in NAV_USAGES:
        allowed = ", ".join(sorted(NAV_USAGES))
        raise ValueError(f"Unknown NAV usage '{usage_value}' ({context}); expected one of {allowed}")

    clean = validate_nav_dataframe(df, context=context)
    explicit_basis = _normalize_return_basis(return_basis)
    if usage_value == "execution_price":
        if explicit_basis and _basis_kind(explicit_basis) != "unit":
            raise NavBasisError(
                f"execution_price cannot use return basis {return_basis!r} ({context})"
            )
        priority = EXECUTION_NAV_PRIORITY
    elif explicit_basis:
        if explicit_basis not in {
            RETURN_BASIS_ADJUSTED_RESEARCH,
            RETURN_BASIS_ACC_RESEARCH,
            RETURN_BASIS_UNIT_RESEARCH,
        }:
            raise NavBasisError(
                f"unsupported explicit research return basis {return_basis!r} ({context})"
            )
        priority = {
            RETURN_BASIS_ADJUSTED_RESEARCH: ("adjusted_nav",),
            RETURN_BASIS_ACC_RESEARCH: ("acc_nav",),
            RETURN_BASIS_UNIT_RESEARCH: ("unit_nav", "nav"),
        }[explicit_basis]
    else:
        priority = RETURN_NAV_PRIORITY
    selected_column = next((col for col in priority if col in clean.columns), None)
    if selected_column is None:
        available = [c for c in NAV_CANDIDATE_COLUMNS if c in clean.columns]
        raise ValueError(
            f"NAV selection failed ({context}): no usable NAV column for usage={usage_value}; "
            f"available={available}"
        )

    if usage_value == "execution_price":
        declared_basis = "unit_nav_unadjusted_research_only"
        purpose = "execution_price"
    elif explicit_basis:
        declared_basis = explicit_basis
        purpose = "return_metric"
    elif selected_column == "adjusted_nav":
        declared_basis = "adjusted_nav_research_candidate"
        purpose = "return_metric"
    elif selected_column == "acc_nav":
        declared_basis = "acc_nav_research_only"
        purpose = "return_metric"
    else:
        declared_basis = "unit_nav_unadjusted_research_only"
        purpose = "return_metric"

    attrs = df.attrs if isinstance(df.attrs, dict) else {}
    source_metadata = dict(attrs.get("source_metadata") or {})
    # Missing source fields are deliberately preserved as missing.  A local
    # context is not a source identity and must never be written as one.
    source_metadata["return_basis"] = declared_basis
    gate_snapshot = dict(attrs.get("gate_snapshot") or {})
    gate_snapshot.setdefault("gate_status", "BACKTEST_CREDIBILITY_BLOCKED")
    gate_snapshot.setdefault("gate_unlock", False)
    resolution = resolve_nav_basis(
        clean,
        purpose=purpose,
        mode="research_only",
        source_metadata=source_metadata,
        gate_snapshot=gate_snapshot,
        code=str(attrs.get("code") or "") or None,
    )

    legacy_return_basis = {
        "adjusted_nav_research_candidate": "adjusted_nav",
        "acc_nav_research_only": "acc_nav",
        "unit_nav_unadjusted_research_only": "unit_nav_unadjusted",
        "execution_price_unit_nav": "execution_price_unit_nav",
    }[resolution.return_basis]
    selection = NavSelection(
        series=resolution.series,
        selected_column=resolution.selected_column,
        nav_type=resolution.nav_type,
        return_basis=legacy_return_basis,
        dividend_adjusted=resolution.dividend_adjusted,
        usage=usage_value,
        context=context,
        flags=resolution.flags,
        warnings=resolution.warnings,
        assumptions=resolution.assumptions,
    )
    resolution.series.attrs["nav_selection"] = selection.to_metadata()
    resolution.series.attrs["nav_resolution"] = resolution.to_metadata()
    if usage_value != "execution_price":
        higher_columns = [col for col in RETURN_NAV_PRIORITY if col in clean.columns]
        if higher_columns and selected_column != higher_columns[0]:
            resolution.metadata["fallback_from"] = higher_columns[0]
            resolution.metadata["fallback_reason"] = (
                "explicit_lower_priority_research_basis"
            )
            resolution.series.attrs["nav_resolution"] = resolution.to_metadata()
    resolution.series.attrs["return_basis"] = selection.return_basis
    resolution.series.attrs["missing_source_metadata"] = list(
        resolution.metadata.get("missing_source_metadata") or []
    )
    resolution.series.attrs["dividend_adjusted"] = selection.dividend_adjusted
    return selection


def load_nav_series(
    code: str,
    usage: NavUsage | str = "return_metric",
    *,
    return_basis: str | None = None,
) -> pd.Series | None:
    """加载单只基金的NAV序列。

    默认用于收益、回撤、动量、IC等研究指标：优先选择 adjusted_nav，
    其次 acc_nav，最后 legacy nav/unit_nav，并在 Series.attrs 中标记
    ``unit_nav_unadjusted`` 降级。执行份额计算应显式传入
    ``usage="execution_price"``。

    Args:
        code: 6位基金代码。
        usage: NAV 用途，默认 ``return_metric``。

    Returns:
        DatetimeIndex NAV 序列，或 None。
    """
    f = NAV_DIR / f"{code}.csv"
    if not f.exists():
        return None
    try:
        from core.data_fetcher import load_nav_csv_with_metadata

        df = load_nav_csv_with_metadata(f)
    except Exception as e:
        log.warning("加载 %s 失败: %s", code, e)
        return None
    df = validate_nav_dataframe(df, context=f"load_nav_series:{f}")
    df.attrs["code"] = str(code)
    df.attrs["source_path"] = str(f)
    df.attrs["source_metadata"] = load_nav_source_metadata(str(code), f)
    if len(df) < 60:
        return None
    try:
        return select_nav_series(
            df,
            usage=usage,
            context=f"load_nav_series:{f}",
            return_basis=return_basis,
        ).series
    except (NavBasisError, ValueError) as exc:
        log.warning("NAV basis resolution failed for %s: %s", code, exc)
        return None


def load_nav_dataframe(
    code: str,
    *,
    return_basis: str | None = DEFAULT_RETURN_BASIS,
) -> pd.DataFrame | None:
    """加载基金NAV为DataFrame（含date/nav/daily_return_pct列）。

    Args:
        code: 6位基金代码。

    Returns:
        DataFrame，或 None。
    """
    f = NAV_DIR / f"{code}.csv"
    if not f.exists():
        return None
    try:
        from core.data_fetcher import load_nav_csv_with_metadata

        df = load_nav_csv_with_metadata(f)
    except Exception as e:
        log.warning("加载 %s 失败: %s", code, e)
        return None
    df = validate_nav_dataframe(df, context=f"load_nav_dataframe:{f}")
    df.attrs["code"] = str(code)
    df.attrs["source_path"] = str(f)
    source_metadata = dict(df.attrs.get("source_metadata") or {})
    if not source_metadata:
        source_metadata = load_nav_source_metadata(str(code), f)
    df.attrs["source_metadata"] = source_metadata
    gate_snapshot = dict(source_metadata.get("gate_snapshot") or {})
    gate_snapshot.update({
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "gate_unlock": False,
        "production_allowed": False,
    })
    df.attrs["gate_snapshot"] = gate_snapshot
    if len(df) < 60:
        return None
    df.attrs["return_nav_selection"] = select_nav_series(
        df,
        usage="return_metric",
        context=f"load_nav_dataframe:{f}:return_metric",
        return_basis=return_basis,
    ).to_metadata()
    try:
        df.attrs["execution_nav_selection"] = select_nav_series(
            df,
            usage="execution_price",
            context=f"load_nav_dataframe:{f}:execution_price",
        ).to_metadata()
    except ValueError as e:
        df.attrs["execution_nav_warning"] = str(e)
    return df


def load_multi_nav(
    codes: list[str],
    *,
    return_basis: str | None = None,
) -> dict[str, pd.Series]:
    """批量加载NAV序列，跳过无效基金。

    Args:
        codes: 基金代码列表。

    Returns:
        {code: NAV Series}。
    """
    result: dict[str, pd.Series] = {}
    for code in codes:
        s = load_nav_series(code, return_basis=return_basis)
        if s is not None:
            result[code] = s
    _ensure_homogeneous_series_basis(result)
    return result


def _ensure_homogeneous_series_basis(nav_dict: Mapping[str, pd.Series]) -> dict[str, str]:
    """Require explicit, homogeneous NAV metadata for series aggregates."""
    basis_by_code: dict[str, str] = {}
    for code, series in nav_dict.items():
        attrs = series.attrs if isinstance(series.attrs, dict) else {}
        resolution = attrs.get("nav_resolution")
        basis = resolution.get("return_basis") if isinstance(resolution, Mapping) else None
        basis = basis or attrs.get("return_basis")
        if not basis:
            raise NavBasisError(f"{code}: NAV return basis metadata is required for aggregation")
        basis_by_code[str(code)] = {
            "adjusted_nav": RETURN_BASIS_ADJUSTED_RESEARCH,
            "acc_nav": RETURN_BASIS_ACC_RESEARCH,
            "unit_nav_unadjusted": RETURN_BASIS_UNIT_RESEARCH,
        }.get(str(basis), str(basis))

    distinct = set(basis_by_code.values())
    if len(distinct) > 1:
        raise NavBasisError(
            f"portfolio return aggregation cannot combine mixed NAV bases: {sorted(distinct)}"
        )
    validate_nav_aggregation_contract(nav_dict, context="series_aggregation")
    return basis_by_code


# ── 日收益率 ─────────────────────────────────────────────────────────────────


def compute_daily_returns(
    nav_series: pd.Series | pd.DataFrame | NavSelection,
    start: str,
    end: str,
    *,
    return_basis: str | None = None,
) -> np.ndarray:
    """从NAV序列计算日收益率。

    Args:
        nav_series: NAV 序列（DatetimeIndex）、NAV DataFrame 或 NavSelection。
            传入 DataFrame 时使用 return_metric 口径选择规则。
        start: 开始日期。
        end: 结束日期。

    Returns:
        日收益率数组，无数据时返回空数组。
    """
    if isinstance(nav_series, NavSelection):
        series = nav_series.series
    elif isinstance(nav_series, pd.DataFrame):
        series = select_nav_series(
            nav_series,
            usage="return_metric",
            context="compute_daily_returns",
            return_basis=return_basis,
        ).series
    elif isinstance(nav_series, pd.Series):
        series = nav_series.copy()
        if not series.empty:
            parsed_index = pd.to_datetime(series.index, errors="coerce")
            if parsed_index.isna().any():
                bad = _sample_index(series.index[parsed_index.isna()])
                raise ValueError(f"NAV series validation failed (compute_daily_returns): bad date index {bad}")
            if parsed_index.duplicated().any():
                dupes = _sample_index(series.index[parsed_index.duplicated(keep=False)])
                raise ValueError(f"NAV series validation failed (compute_daily_returns): duplicate dates {dupes}")
            if not parsed_index.is_monotonic_increasing:
                raise ValueError("NAV series validation failed (compute_daily_returns): dates must be strictly increasing")
            values = pd.to_numeric(series, errors="coerce")
            arr = values.to_numpy(dtype=float)
            bad_values = (~np.isfinite(arr)) | (arr <= 0)
            if bad_values.any():
                bad = _sample_index(series.index[bad_values])
                raise ValueError(
                    f"NAV series validation failed (compute_daily_returns): values must be > 0 at {bad}"
                )
            normalized_index = pd.DatetimeIndex(parsed_index).normalize()
            if normalized_index.has_duplicates:
                raise ValueError("NAV series validation failed (compute_daily_returns): duplicate normalized dates")
            series = pd.Series(arr, index=normalized_index, name=series.name)
            series.attrs.update(nav_series.attrs)
            series = series.sort_index()
    else:
        raise TypeError(f"compute_daily_returns expected Series, DataFrame, or NavSelection, got {type(nav_series).__name__}")

    if len(series) > 1:
        index = pd.DatetimeIndex(pd.to_datetime(series.index, errors="coerce")).normalize()
        if index.isna().any() or index.has_duplicates or not index.is_monotonic_increasing:
            return np.array([])
        gaps = index.to_series().diff().dt.days.dropna()
        if not gaps.empty and int(gaps.max()) > MAX_NAV_GAP_DAYS:
            return np.array([])

    start_dt = pd.Timestamp(start)
    end_dt = pd.Timestamp(end)
    mask = (series.index >= start_dt) & (series.index <= end_dt)
    navs = series[mask].values
    if len(navs) < 2:
        return np.array([])
    navs_prev = np.clip(navs[:-1], 1e-10, None)
    return navs[1:] / navs_prev - 1.0


def compute_period_return(
    nav_series: pd.Series | pd.DataFrame | NavSelection,
    period_start: object,
    period_end: object,
    *,
    return_basis: str | None = None,
    max_gap_days: int = MAX_NAV_GAP_DAYS,
) -> float | None:
    """Compute return from the last NAV before ``period_start`` to period end.

    The first NAV inside a holding period is not used as the denominator.  This
    keeps monthly/forward returns aligned with the decision boundary and avoids
    silently dropping the NAV that was visible when the decision was made.
    """
    if max_gap_days < 0:
        raise ValueError("max_gap_days must be non-negative")
    if isinstance(nav_series, NavSelection):
        series = nav_series.series
    elif isinstance(nav_series, pd.DataFrame):
        series = select_nav_series(
            nav_series,
            usage="return_metric",
            context="compute_period_return",
            return_basis=return_basis,
        ).series
    elif isinstance(nav_series, pd.Series):
        series = nav_series.copy()
    else:
        raise TypeError(
            "compute_period_return expected Series, DataFrame, or NavSelection, "
            f"got {type(nav_series).__name__}"
        )

    # A resolved Series carries its basis next to the values.  Honor an
    # explicit caller basis and reject a contradictory declaration; an
    # undecorated fixture Series remains compatible with the research helper.
    expected_basis = _normalize_return_basis(return_basis)
    if expected_basis:
        attrs = series.attrs if isinstance(series.attrs, dict) else {}
        source_metadata = attrs.get("source_metadata")
        has_real_identity = isinstance(source_metadata, Mapping) and any(
            source_metadata.get(key)
            for key in ("source_id", "source_version", "sha256")
        )
        if has_real_identity:
            declared_basis = attrs.get("return_basis")
            if not declared_basis:
                resolution = attrs.get("nav_resolution")
                if isinstance(resolution, Mapping):
                    declared_basis = resolution.get("return_basis")
            normalized_declared = _normalize_return_basis(
                str(declared_basis) if declared_basis else None
            )
            if normalized_declared and normalized_declared != expected_basis:
                raise NavBasisError(
                    "period return NAV basis does not match explicit basis "
                    f"{expected_basis}: got {normalized_declared}"
                )

    try:
        start_dt = pd.Timestamp(period_start).normalize()
        end_dt = pd.Timestamp(period_end).normalize()
    except (TypeError, ValueError):
        return None
    if pd.isna(start_dt) or pd.isna(end_dt) or start_dt > end_dt:
        return None

    try:
        parsed_index = pd.DatetimeIndex(pd.to_datetime(series.index, errors="coerce"))
        if parsed_index.isna().any():
            return None
        index = parsed_index.normalize()
        if index.has_duplicates or not index.is_monotonic_increasing:
            return None
        values = pd.to_numeric(series, errors="coerce").to_numpy(dtype=float)
        if not np.isfinite(values).all() or not (values > 0).all():
            return None
    except (TypeError, ValueError):
        return None

    gaps = index.to_series().diff().dt.days.dropna()
    if not gaps.empty and int(gaps.max()) > max_gap_days:
        return None
    normalized = pd.Series(values, index=index)
    decision_date = start_dt - pd.Timedelta(days=1)
    prior = normalized[normalized.index <= decision_date]
    ending = normalized[normalized.index <= end_dt]
    if prior.empty or ending.empty:
        return None
    prior_date = prior.index[-1]
    ending_date = ending.index[-1]
    if prior_date >= ending_date:
        return None
    if (decision_date - prior_date).days > max_gap_days:
        return None
    if (end_dt - ending_date).days > max_gap_days:
        return None
    return float(ending.iloc[-1] / prior.iloc[-1] - 1.0)


def compute_portfolio_daily_returns(
    codes: list[str],
    nav_dict: dict[str, pd.Series],
    start: str,
    end: str,
    initial_cash: float = 100000.0,
    *,
    return_basis: str | None = None,
) -> np.ndarray:
    """等权组合日收益率。

    Args:
        codes: 基金代码列表。
        nav_dict: {code: NAV Series}。
        start: 开始日期。
        end: 结束日期。
        initial_cash: 初始资金（用于计算份额）。

    Returns:
        日收益率数组，无数据时返回空数组。
    """
    available = {code: nav_dict[code] for code in codes if code in nav_dict}
    expected_basis = _normalize_return_basis(return_basis)
    if expected_basis:
        observed_basis: dict[str, str] = {}
        for code, series in available.items():
            attrs = series.attrs if isinstance(series.attrs, dict) else {}
            resolution = attrs.get("nav_resolution")
            observed = (
                resolution.get("return_basis")
                if isinstance(resolution, Mapping)
                else attrs.get("return_basis")
            )
            observed_basis[str(code)] = _normalize_return_basis(str(observed or ""))
        mismatched = {
            code: basis for code, basis in observed_basis.items()
            if basis and basis != expected_basis
        }
        if mismatched:
            raise NavBasisError(
                "portfolio return basis does not match explicit basis "
                f"{expected_basis}: {mismatched}"
            )
    _ensure_homogeneous_series_basis(available)
    validate_nav_aggregation_contract(
        available,
        context="compute_portfolio_daily_returns",
        required_start=start,
        required_end=end,
    )
    start_dt = pd.Timestamp(start)
    end_dt = pd.Timestamp(end)
    aligned: dict[str, pd.Series] = {}
    for code in codes:
        s = nav_dict.get(code)
        if s is None:
            continue
        mask = (s.index >= start_dt) & (s.index <= end_dt)
        sub = s[mask]
        if len(sub) >= 20:
            aligned[code] = sub

    if not aligned:
        return np.array([])

    fund_codes = list(aligned.keys())
    per_fund = initial_cash / len(fund_codes)

    shares: dict[str, float] = {}
    for code in fund_codes:
        first_nav = float(aligned[code].iloc[0])
        shares[code] = per_fund / first_nav if first_nav > 0 else 0.0

    all_dates = sorted(set().union(*(s.index for s in aligned.values())))
    values: list[float] = []
    for dt in all_dates:
        total = 0.0
        for code in fund_codes:
            s = aligned[code]
            mask = s.index <= dt
            if mask.any():
                total += shares[code] * float(s[mask].iloc[-1])
        values.append(total)

    if len(values) < 2:
        return np.array([])
    return np.array([values[i] / values[i - 1] - 1.0 for i in range(1, len(values))])


# ── 指标计算 ─────────────────────────────────────────────────────────────────


def calc_metrics(
    daily_rets: np.ndarray,
    name: str,
    trading_days: int,
) -> MetricsResult:
    """从日收益率序列计算标准化指标。

    Args:
        daily_rets: 日收益率数组。
        name: 策略名称。
        trading_days: 交易天数。

    Returns:
        MetricsResult。
    """
    if len(daily_rets) == 0:
        return MetricsResult(
            name=name, total_return=0.0, annualized_return=0.0,
            sharpe=0.0, max_drawdown=0.0, volatility=0.0,
            win_rate=0.0, trading_days=0,
        )

    total_return = float(np.prod(1.0 + daily_rets) - 1.0)
    years = trading_days / 252.0
    ann_ret = float((1.0 + total_return) ** (1.0 / max(years, 0.01)) - 1.0)
    vol = float(np.std(daily_rets) * np.sqrt(252))
    sharpe = float(np.mean(daily_rets) / max(np.std(daily_rets), 1e-8) * np.sqrt(252))
    win_rate = float(np.mean(daily_rets > 0))

    cum = np.cumprod(1.0 + daily_rets)
    peak = np.maximum.accumulate(cum)
    safe_peak = np.clip(peak, 1e-10, None)
    dd = (cum - peak) / safe_peak
    max_dd = float(np.min(dd))

    return MetricsResult(
        name=name,
        total_return=total_return,
        annualized_return=ann_ret,
        sharpe=sharpe,
        max_drawdown=max_dd,
        volatility=vol,
        win_rate=win_rate,
        trading_days=trading_days,
    )


def calc_sharpe(daily_rets: np.ndarray) -> float:
    """简单年化Sharpe。"""
    if len(daily_rets) == 0:
        return 0.0
    return float(np.mean(daily_rets) / max(np.std(daily_rets), 1e-8) * np.sqrt(252))


def calc_newey_west_sharpe(daily_rets: np.ndarray, max_lag: int = 5) -> float:
    """Newey-West 调整的年化Sharpe（修正自相关偏差）。

    Args:
        daily_rets: 日收益率数组。
        max_lag: 最大滞后阶数。

    Returns:
        NW调整后的Sharpe。
    """
    n = len(daily_rets)
    if n < 10:
        return calc_sharpe(daily_rets)

    mean = np.mean(daily_rets)
    var_0 = np.var(daily_rets, ddof=1)

    # 自协方差修正
    autocov_sum = 0.0
    for lag in range(1, min(max_lag + 1, n // 2)):
        cov = np.cov(daily_rets[:-lag], daily_rets[lag:])[0, 1]
        weight = 1.0 - lag / (max_lag + 1)  # Bartlett 权重
        autocov_sum += 2.0 * weight * cov

    nw_var = var_0 + autocov_sum
    if nw_var <= 0:
        return 0.0
    return float(mean / np.sqrt(nw_var) * np.sqrt(252))


def calc_max_drawdown(values: list[float] | np.ndarray) -> float:
    """计算最大回撤。"""
    if len(values) == 0:
        return 0.0
    peak = values[0]
    max_dd = 0.0
    for v in values:
        peak = max(peak, v)
        if peak > 0:
            dd = (v - peak) / peak
            max_dd = min(max_dd, dd)
    return float(max_dd)
