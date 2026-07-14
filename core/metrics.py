"""公共指标计算：NAV加载、日收益率、Sharpe/回撤/胜率。

所有模块（benchmark/engine/walkforward）共用此模块，消除重复代码。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Literal, Mapping, Sequence, TypedDict

import numpy as np
import pandas as pd

from core.config import DATA_DIR

log = logging.getLogger(__name__)

NAV_DIR = DATA_DIR / "historical" / "nav"

NAV_CANDIDATE_COLUMNS = ("adjusted_nav", "acc_nav", "unit_nav", "nav")
RETURN_NAV_PRIORITY = ("adjusted_nav", "acc_nav", "unit_nav", "nav")
EXECUTION_NAV_PRIORITY = ("unit_nav", "nav")
RETURN_BASIS_ADJUSTED_RESEARCH = "adjusted_nav_research_candidate"
RETURN_BASIS_ACC_RESEARCH = "acc_nav_research_only"
RETURN_BASIS_UNIT_RESEARCH = "unit_nav_unadjusted_research_only"
RETURN_BASIS_NONE_RESEARCH = "no_usable_nav_research_only"
RETURN_NAV_USAGES = frozenset({"return_metric", "drawdown", "momentum", "ic"})
NAV_USAGES = RETURN_NAV_USAGES | {"execution_price"}
NavUsage = Literal["execution_price", "return_metric", "drawdown", "momentum", "ic"]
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


def classify_nav_basis(df: pd.DataFrame, context: str = "nav_basis") -> dict[str, object]:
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

    if adjusted_complete:
        nav_basis_used = "adjusted_nav"
        return_basis = RETURN_BASIS_ADJUSTED_RESEARCH
        degraded = False
        degraded_reason = ""
    elif acc_complete:
        nav_basis_used = "acc_nav"
        return_basis = RETURN_BASIS_ACC_RESEARCH
        degraded = True
        degraded_reason = "missing_adjusted_nav"
    elif unit_complete:
        nav_basis_used = "unit_nav"
        return_basis = RETURN_BASIS_UNIT_RESEARCH
        degraded = True
        degraded_reason = "missing_adjusted_and_acc_nav"
    elif legacy_nav_complete:
        nav_basis_used = "nav"
        return_basis = RETURN_BASIS_UNIT_RESEARCH
        degraded = True
        degraded_reason = "legacy_nav_column_unit_nav_unadjusted"
    else:
        nav_basis_used = ""
        return_basis = RETURN_BASIS_NONE_RESEARCH
        degraded = True
        degraded_reason = "no_complete_positive_nav_basis"

    return {
        "has_unit_nav": has_unit_nav,
        "has_acc_nav": has_acc_nav,
        "has_adjusted_nav": has_adjusted_nav,
        "acc_nav_complete_positive": acc_complete,
        "adjusted_nav_complete_positive": adjusted_complete,
        "nav_basis_used": nav_basis_used,
        "return_basis_candidate": return_basis,
        "return_basis": return_basis,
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
        value = metadata.get(key)
        if value not in (None, ""):
            return str(value).strip()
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
    if not source_id or not source_version:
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
        "nav": "unit_nav_unadjusted_research_only",
        "unit_nav": "unit_nav_unadjusted_research_only",
        "unit_nav_unadjusted": "unit_nav_unadjusted_research_only",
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


def select_nav_series(
    df: pd.DataFrame,
    usage: NavUsage | str = "return_metric",
    context: str = "nav_selection",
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
    priority = EXECUTION_NAV_PRIORITY if usage_value == "execution_price" else RETURN_NAV_PRIORITY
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
    source_metadata.update(
        {
            "source_id": source_metadata.get("source_id") or f"compat:{context}",
            "source_version": source_metadata.get("source_version") or "compatibility_wrapper",
            "return_basis": declared_basis,
        }
    )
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
                "compatibility_selector_explicitly_selected_lower_priority_research_basis"
            )
            resolution.series.attrs["nav_resolution"] = resolution.to_metadata()
    resolution.series.attrs["return_basis"] = selection.return_basis
    resolution.series.attrs["dividend_adjusted"] = selection.dividend_adjusted
    return selection


def load_nav_series(code: str, usage: NavUsage | str = "return_metric") -> pd.Series | None:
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
        df = pd.read_csv(f)
    except Exception as e:
        log.warning("加载 %s 失败: %s", code, e)
        return None
    df = validate_nav_dataframe(df, context=f"load_nav_series:{f}")
    if len(df) < 60:
        return None
    return select_nav_series(df, usage=usage, context=f"load_nav_series:{f}").series


def load_nav_dataframe(code: str) -> pd.DataFrame | None:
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
        df = pd.read_csv(f)
    except Exception as e:
        log.warning("加载 %s 失败: %s", code, e)
        return None
    df = validate_nav_dataframe(df, context=f"load_nav_dataframe:{f}")
    df.attrs["code"] = str(code)
    df.attrs["source_metadata"] = {
        "source_id": f"local_historical_nav:{code}",
        "source_version": f.name,
    }
    df.attrs["gate_snapshot"] = {
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "gate_unlock": False,
    }
    if len(df) < 60:
        return None
    df.attrs["return_nav_selection"] = select_nav_series(
        df,
        usage="return_metric",
        context=f"load_nav_dataframe:{f}:return_metric",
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


def load_multi_nav(codes: list[str]) -> dict[str, pd.Series]:
    """批量加载NAV序列，跳过无效基金。

    Args:
        codes: 基金代码列表。

    Returns:
        {code: NAV Series}。
    """
    result: dict[str, pd.Series] = {}
    for code in codes:
        s = load_nav_series(code)
        if s is not None:
            result[code] = s
    return result


# ── 日收益率 ─────────────────────────────────────────────────────────────────


def compute_daily_returns(
    nav_series: pd.Series | pd.DataFrame | NavSelection,
    start: str,
    end: str,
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
            values = pd.to_numeric(series, errors="coerce")
            arr = values.to_numpy(dtype=float)
            bad_values = (~np.isfinite(arr)) | (arr <= 0)
            if bad_values.any():
                bad = _sample_index(series.index[bad_values])
                raise ValueError(
                    f"NAV series validation failed (compute_daily_returns): values must be > 0 at {bad}"
                )
            series = pd.Series(arr, index=pd.DatetimeIndex(parsed_index).normalize(), name=series.name)
            series.attrs.update(nav_series.attrs)
            series = series.sort_index()
    else:
        raise TypeError(f"compute_daily_returns expected Series, DataFrame, or NavSelection, got {type(nav_series).__name__}")

    start_dt = pd.Timestamp(start)
    end_dt = pd.Timestamp(end)
    mask = (series.index >= start_dt) & (series.index <= end_dt)
    navs = series[mask].values
    if len(navs) < 2:
        return np.array([])
    navs_prev = np.clip(navs[:-1], 1e-10, None)
    return navs[1:] / navs_prev - 1.0


def compute_portfolio_daily_returns(
    codes: list[str],
    nav_dict: dict[str, pd.Series],
    start: str,
    end: str,
    initial_cash: float = 100000.0,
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
