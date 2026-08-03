#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""DEGRADED RESEARCH ONLY: fixed-parameter acc_nav monthly selection baseline.

Stdout-only research diagnostic. Not production, not Gate unlock, not
adjusted_nav, and not an authorization to optimize, mine factors, shadow,
or deploy.

Default contract:
  funds = 012922,021842
  017641 is opt-in control only
  start = 2025-01-01
  final decision month = 2026-05
  top_k = 1
  cost_bps = 20
  monthly rebalance
  fixed existing quality-score formula
  return_basis = acc_nav_research_only
  synthetic visibility lag = 2 business days
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.metrics import NavBasisError, resolve_nav_basis, validate_nav_dataframe
from scripts import check_backtest_eligibility as eligibility
from scripts._backtest_common import (
    compute_quality_score_raw,
    get_monthly_return,
)

DEFAULT_FUNDS: tuple[str, ...] = ("012922", "021842")
CONTROL_FUND = "017641"
ALLOWED_FUNDS: frozenset[str] = frozenset(DEFAULT_FUNDS)
ALLOWED_FUNDS_WITH_CONTROL: frozenset[str] = frozenset((*DEFAULT_FUNDS, CONTROL_FUND))
DEFAULT_START = "2025-01-01"
DEFAULT_FINAL_DECISION_MONTH = "2026-05"
DEFAULT_TOP_K = 1
DEFAULT_COST_BPS = 20.0
SYNTHETIC_VISIBILITY_LAG_BUSINESS_DAYS = 2
REQUIRED_RETURN_BASIS = "acc_nav_research_only"
REQUIRED_ELIGIBILITY_STATUS = "RESEARCH_BACKTEST_ELIGIBLE"
REQUIRED_GATE_STATUS = "BACKTEST_CREDIBILITY_BLOCKED"
QUALITY_SCORE_MIN_OBSERVATIONS = 120
QUALITY_SCORE_LOOKBACK_OBSERVATIONS = 504
TITLE = "DEGRADED RESEARCH ONLY — acc_nav_research_only monthly selection baseline"

DEFAULT_MANIFEST_PATH = _ROOT / "docs" / "nav_historical_manifest.csv"
DEFAULT_NAV_DIR = _ROOT / "data" / "historical" / "nav"

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_MISSING = object()


class ResearchBaselineError(RuntimeError):
    """Fail-closed contract violation for the degraded research baseline."""


def _truthy(value: object) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "y", "t"}


def _code6(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    digits = "".join(ch for ch in text if ch.isdigit())
    if not digits:
        return text.zfill(6) if len(text) <= 6 else text
    return digits.zfill(6)[-6:]


def _is_finite_number(value: object) -> bool:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return bool(math.isfinite(number))


def _require_exact_bool_false(summary: Mapping[str, object], key: str) -> None:
    value = summary.get(key, _MISSING)
    if value is _MISSING:
        raise ResearchBaselineError(f"eligibility missing required field: {key}")
    if value is not False:
        raise ResearchBaselineError(
            f"eligibility field {key} must be boolean False; got {value!r}"
        )


def _require_exact_bool_true(summary: Mapping[str, object], key: str) -> None:
    value = summary.get(key, _MISSING)
    if value is _MISSING:
        raise ResearchBaselineError(f"eligibility missing required field: {key}")
    if value is not True:
        raise ResearchBaselineError(
            f"eligibility field {key} must be boolean True; got {value!r}"
        )


def resolve_fund_universe(*, include_control: bool = False) -> list[str]:
    """Fixed pilot universe only: 012922/021842, optional 017641 via include_control."""
    selected = list(DEFAULT_FUNDS)
    if include_control:
        selected.append(CONTROL_FUND)
    allowed = ALLOWED_FUNDS_WITH_CONTROL if include_control else ALLOWED_FUNDS
    if set(selected) != allowed:
        raise ResearchBaselineError(
            f"resolved universe {selected} outside fixed contract {sorted(allowed)}"
        )
    return selected


def assert_allowed_fund_universe(codes: Sequence[str], *, include_control: bool) -> list[str]:
    """Reject any fund outside the fixed pilot (+ optional control)."""
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in codes:
        code = _code6(raw)
        if not code:
            raise ResearchBaselineError(f"empty fund code in universe: {raw!r}")
        if code in seen:
            continue
        seen.add(code)
        normalized.append(code)
    allowed = ALLOWED_FUNDS_WITH_CONTROL if include_control else ALLOWED_FUNDS
    extra = [code for code in normalized if code not in allowed]
    if extra:
        raise ResearchBaselineError(
            f"funds outside fixed research contract: {extra}; allowed={sorted(allowed)}"
        )
    expected = list(DEFAULT_FUNDS) + ([CONTROL_FUND] if include_control else [])
    if normalized != expected:
        raise ResearchBaselineError(
            f"fund universe must be exactly {expected}; got {normalized}"
        )
    return normalized


def decision_months(start: str, final_decision_month: str) -> list[str]:
    if start != DEFAULT_START:
        raise ResearchBaselineError(f"start is fixed at {DEFAULT_START}; got {start!r}")
    if final_decision_month != DEFAULT_FINAL_DECISION_MONTH:
        raise ResearchBaselineError(
            f"final_decision_month is fixed at {DEFAULT_FINAL_DECISION_MONTH}; "
            f"got {final_decision_month!r}"
        )
    start_ts = pd.Timestamp(start)
    final_ts = pd.Timestamp(f"{final_decision_month}-01")
    if pd.isna(start_ts) or pd.isna(final_ts):
        raise ResearchBaselineError("invalid start or final_decision_month")
    start_month = pd.Timestamp(year=start_ts.year, month=start_ts.month, day=1)
    months: list[str] = []
    cursor = start_month
    while cursor <= final_ts:
        months.append(cursor.strftime("%Y-%m"))
        cursor = cursor + pd.offsets.MonthBegin(1)
    if not months:
        raise ResearchBaselineError("no decision months in requested range")
    return months


def previous_month_end(decision_month: str) -> pd.Timestamp:
    first = pd.Timestamp(f"{decision_month}-01")
    if pd.isna(first):
        raise ResearchBaselineError(f"invalid decision_month: {decision_month}")
    return first - pd.offsets.Day(1)


def apply_synthetic_visibility_lag(
    as_of: pd.Timestamp | str,
    lag_business_days: int = SYNTHETIC_VISIBILITY_LAG_BUSINESS_DAYS,
) -> pd.Timestamp:
    """Conservative synthetic visibility lag: score only data lag BDays before as_of."""
    if lag_business_days != SYNTHETIC_VISIBILITY_LAG_BUSINESS_DAYS:
        raise ResearchBaselineError(
            "synthetic_visibility_lag_business_days is fixed at "
            f"{SYNTHETIC_VISIBILITY_LAG_BUSINESS_DAYS}"
        )
    ts = pd.Timestamp(as_of)
    if pd.isna(ts):
        raise ResearchBaselineError(f"invalid as_of for visibility lag: {as_of!r}")
    return (ts - pd.offsets.BDay(lag_business_days)).normalize()


def load_manifest_rows(manifest_path: Path) -> dict[str, dict[str, str]]:
    if not manifest_path.exists():
        raise ResearchBaselineError(f"manifest file not found: {manifest_path}")
    try:
        with manifest_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise ResearchBaselineError(f"manifest has no header: {manifest_path}")
            rows = [dict(row) for row in reader]
    except OSError as exc:
        raise ResearchBaselineError(f"failed to read manifest: {manifest_path}") from exc
    index: dict[str, dict[str, str]] = {}
    for row in rows:
        code = _code6(row.get("code") or row.get("path"))
        if not code:
            continue
        if code in index:
            raise ResearchBaselineError(f"duplicate manifest code: {code}")
        index[code] = {str(k): ("" if v is None else str(v)) for k, v in row.items()}
    return index


def validate_manifest_row(code: str, row: Mapping[str, str] | None) -> dict[str, str]:
    if row is None:
        raise ResearchBaselineError(f"manifest missing target fund {code}")
    has_acc = _truthy(row.get("has_acc_nav"))
    research_only = _truthy(row.get("research_only"))
    production_flag = str(row.get("production_allowed", "")).strip().lower()
    if production_flag not in {"false", "0"}:
        raise ResearchBaselineError(
            f"{code}: production_allowed must be false for research baseline; "
            f"got {row.get('production_allowed')!r}"
        )
    return_basis = str(row.get("return_basis") or "").strip()
    if not has_acc:
        raise ResearchBaselineError(f"{code}: has_acc_nav must be true")
    if not research_only:
        raise ResearchBaselineError(f"{code}: research_only must be true")
    if return_basis != REQUIRED_RETURN_BASIS:
        raise ResearchBaselineError(
            f"{code}: return_basis must be {REQUIRED_RETURN_BASIS}; got {return_basis!r}"
        )
    acc_complete = row.get("acc_nav_complete_positive")
    if acc_complete is not None and str(acc_complete).strip() != "" and not _truthy(acc_complete):
        raise ResearchBaselineError(f"{code}: acc_nav_complete_positive must be true")
    sha = str(row.get("sha256") or "").strip()
    if not sha or not _SHA256_RE.fullmatch(sha):
        raise ResearchBaselineError(
            f"{code}: manifest sha256 missing or illegal; got {sha!r}"
        )
    path_text = str(row.get("path") or "").strip()
    if not path_text:
        raise ResearchBaselineError(f"{code}: manifest path is required")
    return dict(row)

def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
    except OSError as exc:
        raise ResearchBaselineError(f"failed to hash NAV file: {path}") from exc
    return digest.hexdigest()


def resolve_manifest_nav_path(code: str, path_text: str) -> Path:
    """Resolve only the manifest-declared path; no basename fallback."""
    raw = Path(path_text)
    nav_path = raw if raw.is_absolute() else (_ROOT / path_text).resolve()
    if not nav_path.exists():
        raise ResearchBaselineError(
            f"{code}: manifest-declared NAV path does not exist: {nav_path}"
        )
    if not nav_path.is_file():
        raise ResearchBaselineError(
            f"{code}: manifest-declared NAV path is not a file: {nav_path}"
        )
    return nav_path


def load_acc_nav_research_series(
    code: str,
    *,
    nav_path: Path,
    expected_sha256: str,
    gate_snapshot: Mapping[str, object],
    source_id: str = "local_nav_historical_manifest",
    source_version: str = "acc_nav_research_only_pilot",
) -> pd.Series:
    """Load acc_nav only; unit-nav-only / missing acc_nav / sha mismatch fail closed."""
    actual_sha = file_sha256(nav_path)
    if actual_sha.lower() != str(expected_sha256).lower():
        raise ResearchBaselineError(
            f"{code}: NAV sha256 mismatch for {nav_path}; "
            f"manifest={expected_sha256} actual={actual_sha}"
        )
    try:
        raw = pd.read_csv(nav_path)
        df = validate_nav_dataframe(raw, context=f"research_acc_nav:{code}")
    except Exception as exc:  # noqa: BLE001 - surface as contract error
        raise ResearchBaselineError(f"{code}: invalid NAV dataframe: {exc}") from exc

    if "acc_nav" not in df.columns:
        raise ResearchBaselineError(
            f"{code}: unit-nav-only or missing acc_nav column; refuse unit_nav fallback"
        )

    try:
        resolution = resolve_nav_basis(
            df,
            purpose="return_metric",
            mode="research_only",
            source_metadata={
                "source_id": source_id,
                "source_version": source_version,
                "return_basis": REQUIRED_RETURN_BASIS,
                "production_allowed": False,
                "allow_fallback": False,
            },
            gate_snapshot=dict(gate_snapshot),
            code=code,
        )
    except NavBasisError as exc:
        raise ResearchBaselineError(f"{code}: NAV basis resolution failed: {exc}") from exc

    if resolution.selected_column != "acc_nav":
        raise ResearchBaselineError(
            f"{code}: expected selected_column=acc_nav; got {resolution.selected_column}"
        )
    if str(resolution.return_basis) != REQUIRED_RETURN_BASIS:
        raise ResearchBaselineError(
            f"{code}: expected return_basis={REQUIRED_RETURN_BASIS}; "
            f"got {resolution.return_basis}"
        )
    if resolution.metadata.get("production_allowed") is True:
        raise ResearchBaselineError(f"{code}: production_allowed must remain false")
    if resolution.metadata.get("research_only") is False:
        raise ResearchBaselineError(f"{code}: research_only must remain true")

    series = resolution.series.astype(float).sort_index()
    series = series[~series.index.duplicated(keep="last")]
    values = series.to_numpy(dtype=float)
    if values.size == 0 or not np.isfinite(values).all() or not (values > 0).all():
        raise ResearchBaselineError(
            f"{code}: acc_nav incomplete, non-positive, or non-finite"
        )
    series.attrs["return_basis"] = REQUIRED_RETURN_BASIS
    series.attrs["nav_basis_used"] = "acc_nav"
    series.attrs["research_only"] = True
    series.attrs["production_allowed"] = False
    series.attrs["selected_column"] = "acc_nav"
    series.attrs["code"] = code
    series.attrs["source_path"] = str(nav_path)
    series.attrs["sha256"] = actual_sha.lower()
    return series


def _derive_gate_unlock_from_summary(summary: Mapping[str, object]) -> bool:
    """Derive explicit gate_unlock from already-verified Gate/permission fields.

    Matches formal-gate semantics used elsewhere: unlock is only True when the
    credibility gate is not blocked AND every formal permission flag is exact
    True. A blocked research gate therefore yields False. This is used only to
    fill a missing field from the default checker output; existing values are
    never overwritten.
    """
    gate_status = summary.get("gate_status")
    if gate_status == REQUIRED_GATE_STATUS:
        return False
    return (
        summary.get("factor_mining_allowed") is True
        and summary.get("optimization_allowed") is True
        and summary.get("shadow_allowed") is True
        and summary.get("production_allowed") is True
    )


def _with_explicit_gate_unlock(summary: Mapping[str, object]) -> dict[str, object]:
    """Ensure checker output includes gate_unlock without overwriting callers."""
    prepared = dict(summary)
    if "gate_unlock" not in prepared:
        prepared["gate_unlock"] = _derive_gate_unlock_from_summary(prepared)
    return prepared


def require_research_eligibility(
    summary: Mapping[str, object] | None = None,
    *,
    summary_builder: Callable[[], Mapping[str, object]] | None = None,
) -> dict[str, object]:
    """Strict research eligibility; never overwrite Gate/permission fields."""
    if summary is None:
        # Default checker path: build then adapt missing gate_unlock only.
        builder = summary_builder or eligibility.build_eligibility_summary
        built = builder()
        if not isinstance(built, Mapping):
            raise ResearchBaselineError("eligibility summary must be a mapping")
        summary = _with_explicit_gate_unlock(built)
    elif not isinstance(summary, Mapping):
        raise ResearchBaselineError("eligibility summary must be a mapping")
    else:
        # Explicit caller input must already carry gate_unlock; do not invent it.
        summary = dict(summary)

    required_keys = (
        "status",
        "eligible_for_research_backtest",
        "eligible_for_production_backtest",
        "gate_status",
        "factor_mining_allowed",
        "optimization_allowed",
        "shadow_allowed",
        "production_allowed",
        "gate_unlock",
    )
    for key in required_keys:
        if key not in summary:
            raise ResearchBaselineError(f"eligibility missing required field: {key}")

    status = summary["status"]
    if status != REQUIRED_ELIGIBILITY_STATUS:
        raise ResearchBaselineError(
            f"status must be {REQUIRED_ELIGIBILITY_STATUS}; got {status!r}"
        )
    _require_exact_bool_true(summary, "eligible_for_research_backtest")
    _require_exact_bool_false(summary, "eligible_for_production_backtest")

    gate_status = summary["gate_status"]
    if gate_status != REQUIRED_GATE_STATUS:
        raise ResearchBaselineError(
            f"gate_status must be {REQUIRED_GATE_STATUS}; got {gate_status!r}"
        )

    for key in (
        "factor_mining_allowed",
        "optimization_allowed",
        "shadow_allowed",
        "production_allowed",
        "gate_unlock",
    ):
        _require_exact_bool_false(summary, key)

    return summary


def _score_observation_window(
    nav: pd.Series,
    score_cutoff: pd.Timestamp,
) -> pd.Series | None:
    """Prepare the exact fixed observation window used by the quality scorer."""
    visible = nav[nav.index <= score_cutoff]
    if len(visible) < QUALITY_SCORE_MIN_OBSERVATIONS:
        return None
    if len(visible) > QUALITY_SCORE_LOOKBACK_OBSERVATIONS:
        return visible.iloc[-QUALITY_SCORE_LOOKBACK_OBSERVATIONS:]
    return visible


def score_window_metadata_as_of(
    nav_cache: Mapping[str, pd.Series],
    codes: Sequence[str],
    score_cutoff: pd.Timestamp,
) -> dict[str, dict[str, object]]:
    """Describe actual score windows without affecting score or selection logic."""
    windows: dict[str, pd.Series] = {}
    for code in codes:
        nav = nav_cache.get(code)
        if nav is None:
            continue
        window = _score_observation_window(nav, score_cutoff)
        if window is not None and not window.empty:
            windows[code] = window

    return {
        "score_observation_counts": {
            code: int(len(window)) for code, window in windows.items()
        },
        "score_window_start_dates": {
            code: window.index[0].strftime("%Y-%m-%d")
            for code, window in windows.items()
        },
        "score_window_end_dates": {
            code: window.index[-1].strftime("%Y-%m-%d")
            for code, window in windows.items()
        },
        "score_window_truncated_at_504": {
            code: bool(
                len(nav_cache[code][nav_cache[code].index <= score_cutoff])
                > QUALITY_SCORE_LOOKBACK_OBSERVATIONS
            )
            for code in windows
        },
    }


def score_funds_as_of(
    nav_cache: Mapping[str, pd.Series],
    codes: Sequence[str],
    score_cutoff: pd.Timestamp,
) -> dict[str, float]:
    """Fixed quality-score formula; only data on/before score_cutoff is visible."""
    scores: dict[str, float] = {}
    for code in codes:
        nav = nav_cache.get(code)
        if nav is None:
            continue
        # Hard cutoff and fixed observation window: never pass post-cutoff data.
        score_window = _score_observation_window(nav, score_cutoff)
        if score_window is None:
            continue
        raw = compute_quality_score_raw(
            score_window,
            score_cutoff,
        )
        if raw is None or not _is_finite_number(raw):
            continue
        scores[code] = float(raw)
    return scores


def select_top_k(
    scores: Mapping[str, float],
    top_k: int,
) -> list[str]:
    if top_k != DEFAULT_TOP_K:
        raise ResearchBaselineError(f"top_k is fixed at {DEFAULT_TOP_K}; got {top_k}")
    ranked = sorted(
        ((code, score) for code, score in scores.items() if _is_finite_number(score)),
        key=lambda item: (-item[1], item[0]),
    )
    return [code for code, _ in ranked[:top_k]]


def monthly_return_proxy(nav: pd.Series, year: int, month: int) -> float | None:
    """Research monthly return proxy from acc_nav; not an executable fill price."""
    ret = get_monthly_return(
        nav,
        year,
        month,
        return_basis=REQUIRED_RETURN_BASIS,
    )
    if ret is None or not _is_finite_number(ret):
        return None
    return float(ret)


def equal_weight_return(returns: Mapping[str, float]) -> float | None:
    finite = [float(v) for v in returns.values() if _is_finite_number(v)]
    if not finite:
        return None
    value = float(np.mean(finite))
    if not math.isfinite(value):
        return None
    return value


def turnover_cost(
    previous: set[str],
    current: Sequence[str],
    *,
    top_k: int,
    cost_bps: float,
) -> tuple[float, int, int, int]:
    """Simple one-way turnover cost proxy on equal top_k sleeves."""
    if top_k != DEFAULT_TOP_K:
        raise ResearchBaselineError(f"top_k is fixed at {DEFAULT_TOP_K}; got {top_k}")
    if float(cost_bps) != float(DEFAULT_COST_BPS) or not math.isfinite(float(cost_bps)):
        raise ResearchBaselineError(
            f"cost_bps is fixed at {DEFAULT_COST_BPS}; got {cost_bps}"
        )
    current_set = set(current)
    buys = current_set - previous
    sells = previous - current_set
    n_trades = len(buys) + len(sells)
    sleeve = 1.0 / float(top_k)
    cost = n_trades * sleeve * (cost_bps / 10000.0)
    if not math.isfinite(cost):
        raise ResearchBaselineError("non-finite turnover cost")
    return float(cost), n_trades, len(buys), len(sells)


@dataclass(frozen=True)
class LoadedFundNav:
    code: str
    series: pd.Series
    manifest: dict[str, str]
    path: Path
    sha256: str


def load_scoped_acc_nav_universe(
    codes: Sequence[str],
    *,
    manifest_path: Path,
    gate_snapshot: Mapping[str, object],
    include_control: bool = False,
) -> dict[str, LoadedFundNav]:
    codes = assert_allowed_fund_universe(codes, include_control=include_control)
    manifest = load_manifest_rows(manifest_path)
    loaded: dict[str, LoadedFundNav] = {}
    for code in codes:
        row = validate_manifest_row(code, manifest.get(code))
        path_text = str(row.get("path") or "").strip()
        nav_path = resolve_manifest_nav_path(code, path_text)
        expected_sha = str(row.get("sha256") or "").strip()
        series = load_acc_nav_research_series(
            code,
            nav_path=nav_path,
            expected_sha256=expected_sha,
            gate_snapshot=gate_snapshot,
        )
        loaded[code] = LoadedFundNav(
            code=code,
            series=series,
            manifest=row,
            path=nav_path,
            sha256=str(series.attrs.get("sha256") or ""),
        )
    return loaded


def run_acc_nav_selection_baseline(
    *,
    include_control: bool = False,
    start: str = DEFAULT_START,
    final_decision_month: str = DEFAULT_FINAL_DECISION_MONTH,
    top_k: int = DEFAULT_TOP_K,
    cost_bps: float = DEFAULT_COST_BPS,
    synthetic_visibility_lag_business_days: int = SYNTHETIC_VISIBILITY_LAG_BUSINESS_DAYS,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    eligibility_summary: Mapping[str, object] | None = None,
    eligibility_builder: Callable[[], Mapping[str, object]] | None = None,
) -> dict[str, Any]:
    """Run the fixed-parameter degraded research baseline (in-memory only)."""
    if top_k != DEFAULT_TOP_K:
        raise ResearchBaselineError(f"top_k is fixed at {DEFAULT_TOP_K}; got {top_k}")
    if float(cost_bps) != float(DEFAULT_COST_BPS) or not math.isfinite(float(cost_bps)):
        raise ResearchBaselineError(
            f"cost_bps is fixed at {DEFAULT_COST_BPS}; got {cost_bps}"
        )
    if synthetic_visibility_lag_business_days != SYNTHETIC_VISIBILITY_LAG_BUSINESS_DAYS:
        raise ResearchBaselineError(
            "synthetic_visibility_lag_business_days is fixed at "
            f"{SYNTHETIC_VISIBILITY_LAG_BUSINESS_DAYS}"
        )
    if start != DEFAULT_START or final_decision_month != DEFAULT_FINAL_DECISION_MONTH:
        raise ResearchBaselineError(
            "date range is fixed at "
            f"{DEFAULT_START} .. {DEFAULT_FINAL_DECISION_MONTH}"
        )

    codes = resolve_fund_universe(include_control=include_control)
    summary = require_research_eligibility(
        eligibility_summary,
        summary_builder=eligibility_builder,
    )
    gate_snapshot = {
        "gate_status": summary["gate_status"],
        "gate_unlock": summary["gate_unlock"],
        "production_allowed": summary["production_allowed"],
        "source_approved": False,
        "adjusted_nav_source_approved": False,
    }
    loaded = load_scoped_acc_nav_universe(
        codes,
        manifest_path=manifest_path,
        gate_snapshot=gate_snapshot,
        include_control=include_control,
    )
    nav_cache = {code: item.series for code, item in loaded.items()}
    months = decision_months(start, final_decision_month)

    monthly_rows: list[dict[str, Any]] = []
    prev_selected: set[str] = set()
    empty_reasons: list[dict[str, Any]] = []
    strategy_returns: list[float] = []
    benchmark_returns: list[float] = []

    for month in months:
        year = int(month[:4])
        mon = int(month[5:7])
        decision_as_of = previous_month_end(month)
        score_cutoff = apply_synthetic_visibility_lag(
            decision_as_of,
            synthetic_visibility_lag_business_days,
        )
        if score_cutoff >= decision_as_of:
            raise ResearchBaselineError("score_cutoff must be before decision as_of")

        scores = score_funds_as_of(nav_cache, codes, score_cutoff)
        missing_score_codes = [
            code
            for code in codes
            if code not in scores or not _is_finite_number(scores[code])
        ]
        if missing_score_codes:
            empty_reasons.append(
                {
                    "month": month,
                    "reason": "missing_score_codes",
                    "missing_score_codes": missing_score_codes,
                }
            )
            prev_selected = set()
            continue

        score_window_metadata = score_window_metadata_as_of(
            nav_cache,
            codes,
            score_cutoff,
        )
        month_returns: dict[str, float] = {}
        missing_return_codes: list[str] = []
        for code in codes:
            ret = monthly_return_proxy(nav_cache[code], year, mon)
            if ret is None:
                missing_return_codes.append(code)
            else:
                month_returns[code] = ret
        if missing_return_codes:
            empty_reasons.append(
                {
                    "month": month,
                    "reason": "missing_month_return_codes",
                    "missing_month_return_codes": missing_return_codes,
                }
            )
            prev_selected = set()
            continue

        selected = select_top_k(scores, top_k)
        if not selected or any(code not in month_returns for code in selected):
            empty_reasons.append(
                {
                    "month": month,
                    "reason": "selection_incomplete_after_full_universe_check",
                }
            )
            prev_selected = set()
            continue

        sleeve_returns = {code: month_returns[code] for code in selected}
        gross = equal_weight_return(sleeve_returns)
        bench = equal_weight_return(month_returns)
        if gross is None or bench is None:
            empty_reasons.append(
                {"month": month, "reason": "non_finite_portfolio_or_benchmark"}
            )
            prev_selected = set()
            continue

        cost, n_trades, n_buys, n_sells = turnover_cost(
            prev_selected,
            selected,
            top_k=top_k,
            cost_bps=float(cost_bps),
        )
        net = gross - cost
        if not math.isfinite(net):
            empty_reasons.append({"month": month, "reason": "non_finite_net_return"})
            prev_selected = set()
            continue

        strategy_returns.append(net)
        benchmark_returns.append(bench)
        monthly_rows.append(
            {
                "decision_month": month,
                "return_month": month,
                "decision_as_of": decision_as_of.strftime("%Y-%m-%d"),
                "score_cutoff": score_cutoff.strftime("%Y-%m-%d"),
                "scoped_funds": list(codes),
                "selected_funds": list(selected),
                "scores": {code: scores[code] for code in codes},
                **score_window_metadata,
                "selected_month_returns": sleeve_returns,
                "universe_month_returns": dict(month_returns),
                "strategy_return_gross": gross,
                "strategy_return_net": net,
                "benchmark_equal_weight_return": bench,
                "turnover_trades": n_trades,
                "turnover_buys": n_buys,
                "turnover_sells": n_sells,
                "cost": cost,
                "cost_bps": float(cost_bps),
                "execution_proxy": "monthly_return_proxy_not_executable",
                "return_basis": REQUIRED_RETURN_BASIS,
            }
        )
        prev_selected = set(selected)

    def _compound(returns: Sequence[float]) -> float | None:
        if not returns:
            return None
        equity = 1.0
        for r in returns:
            if not math.isfinite(r):
                return None
            equity *= 1.0 + r
            if not math.isfinite(equity):
                return None
        return equity - 1.0

    basis_counts = {REQUIRED_RETURN_BASIS: len(codes)}
    limited_two_fund_pilot = len(codes) <= 2
    result: dict[str, Any] = {
        "title": TITLE,
        "diagnostic_class": "degraded_research_diagnostic",
        "research_only": True,
        "production_allowed": summary["production_allowed"],
        "gate_unlock": summary["gate_unlock"],
        "source_approval_status": "not_approved",
        "backtest_credibility": "blocked",
        "return_basis": REQUIRED_RETURN_BASIS,
        "synthetic_visibility_lag_business_days": SYNTHETIC_VISIBILITY_LAG_BUSINESS_DAYS,
        "real_first_visible_datetime_established": False,
        "factor_mining_allowed": summary["factor_mining_allowed"],
        "optimization_allowed": summary["optimization_allowed"],
        "shadow_allowed": summary["shadow_allowed"],
        "eligible_for_research_backtest": summary["eligible_for_research_backtest"],
        "eligible_for_production_backtest": summary["eligible_for_production_backtest"],
        "gate_status": summary["gate_status"],
        "eligibility_status": summary["status"],
        "funds": list(codes),
        "include_control": bool(include_control),
        "control_fund": CONTROL_FUND,
        "start": start,
        "final_decision_month": final_decision_month,
        "top_k": int(top_k),
        "cost_bps": float(cost_bps),
        "rebalance": "monthly",
        "score_formula": "scripts._backtest_common.compute_quality_score_raw",
        "score_window_comparability_status": "STRUCTURAL_COMPARABILITY_RISK",
        "score_window_comparability_established": False,
        "score_window_comparability_reason": (
            "unequal scoring history lengths and coverage intervals"
        ),
        "execution_model": "monthly_return_proxy_not_share_ledger",
        "acc_nav_not_execution_price": True,
        "limited_two_fund_pilot": limited_two_fund_pilot,
        "decision_month_count": len(months),
        "effective_month_count": len(monthly_rows),
        "empty_month_reasons": empty_reasons,
        "return_basis_counts": basis_counts,
        "monthly": monthly_rows,
        "strategy_compound_return_net": _compound(strategy_returns),
        "benchmark_compound_return": _compound(benchmark_returns),
        "warnings": [
            "DEGRADED RESEARCH ONLY",
            "acc_nav_is_not_adjusted_nav",
            "monthly_return_proxy_is_not_executable",
            "synthetic_visibility_lag_not_real_first_visible_datetime",
            "not_credible_alpha",
            "not_a_recommendation",
            "not_production",
            "gate_remains_blocked",
            "full_scoped_universe_required_each_month",
            "selection_frequency_score_margin_and_returns_not_stable_alpha",
            "score_window_risk_not_proof_of_alternative_ranking",
            "no_automatic_tuning_or_optimization_from_score_window_risk",
        ],
        "non_claims": [
            "no_valid_alpha_claim",
            "no_selection_skill_claim",
            "no_optimization",
            "no_factor_mining",
            "no_shadow",
            "no_production",
            "no_gate_unlock",
            "no_stable_alpha_claim_from_selection_frequency_score_margin_or_returns",
            "no_alternative_ranking_proven_by_score_window_risk",
            "no_automatic_tuning_or_optimization_from_score_window_risk",
        ],
    }
    if limited_two_fund_pilot:
        result["warnings"].append("limited_two_fund_pilot")
    return result


def format_table(result: Mapping[str, Any]) -> str:
    lines = [
        str(result.get("title") or TITLE),
        f"diagnostic_class={result.get('diagnostic_class')}",
        f"return_basis={result.get('return_basis')}",
        f"backtest_credibility={result.get('backtest_credibility')}",
        f"research_only={result.get('research_only')}",
        f"production_allowed={result.get('production_allowed')}",
        f"gate_unlock={result.get('gate_unlock')}",
        f"source_approval_status={result.get('source_approval_status')}",
        f"synthetic_visibility_lag_business_days="
        f"{result.get('synthetic_visibility_lag_business_days')}",
        f"real_first_visible_datetime_established="
        f"{result.get('real_first_visible_datetime_established')}",
        f"funds={','.join(result.get('funds') or [])}",
        f"decision_months={result.get('decision_month_count')} "
        f"effective_months={result.get('effective_month_count')}",
        f"limited_two_fund_pilot={result.get('limited_two_fund_pilot')}",
        "",
        "month selected gross net bench cost trades",
    ]
    for row in result.get("monthly") or []:
        selected = ",".join(row.get("selected_funds") or [])
        lines.append(
            f"{row.get('decision_month')} {selected} "
            f"{row.get('strategy_return_gross'):+.4f} "
            f"{row.get('strategy_return_net'):+.4f} "
            f"{row.get('benchmark_equal_weight_return'):+.4f} "
            f"{row.get('cost'):.6f} {row.get('turnover_trades')}"
        )
    if result.get("empty_month_reasons"):
        lines.append("")
        lines.append("empty_month_reasons:")
        for item in result["empty_month_reasons"]:
            extra = ""
            if item.get("missing_score_codes"):
                extra += f" missing_score={','.join(item['missing_score_codes'])}"
            if item.get("missing_month_return_codes"):
                extra += (
                    " missing_return="
                    + ",".join(item["missing_month_return_codes"])
                )
            lines.append(f"  {item.get('month')}: {item.get('reason')}{extra}")
    lines.append("")
    lines.append(
        "strategy_compound_return_net="
        f"{result.get('strategy_compound_return_net')}"
    )
    lines.append(
        f"benchmark_compound_return={result.get('benchmark_compound_return')}"
    )
    lines.append("warnings=" + ",".join(result.get("warnings") or []))
    lines.append("non_claims=" + ",".join(result.get("non_claims") or []))
    lines.append("NOTE: degraded research diagnostic only; not credible alpha/recommendation/production.")
    return "\n".join(lines)


def _personal_report_coverage(
    result: Mapping[str, Any],
    manifest_path: Path | None,
) -> tuple[str, list[str]]:
    """Return declared source coverage, with result-derived fallback."""
    funds = [str(code) for code in (result.get("funds") or [])]
    manifest: Mapping[str, Mapping[str, str]] = {}
    if manifest_path is not None:
        try:
            manifest = load_manifest_rows(manifest_path)
        except ResearchBaselineError:
            # The baseline has already validated this path before reporting.
            manifest = {}

    coverage_lines: list[str] = []
    for code in funds:
        row = manifest.get(code, {})
        start = str(row.get("start_date") or "").strip()
        end = str(row.get("end_date") or "").strip()
        if start and end:
            coverage_lines.append(f"  {code}：{start} 至 {end}（来源清单声明）")
            continue

        starts: list[str] = []
        ends: list[str] = []
        for monthly in result.get("monthly") or []:
            if not isinstance(monthly, Mapping):
                continue
            window_starts = monthly.get("score_window_start_dates") or {}
            window_ends = monthly.get("score_window_end_dates") or {}
            if code in window_starts:
                starts.append(str(window_starts[code]))
            if code in window_ends:
                ends.append(str(window_ends[code]))
        if starts and ends:
            coverage_lines.append(
                f"  {code}：{min(starts)} 至 {max(ends)}"
                "（从实际评分窗口可见范围推导）"
            )
        else:
            coverage_lines.append(f"  {code}：没有可报告的实际评分窗口覆盖期")

    if manifest:
        source_label = "数据覆盖期（来源清单声明）："
    else:
        source_label = "数据覆盖期（从实际评分窗口可见范围推导）："
    return source_label, coverage_lines


def _personal_report_missing_months(result: Mapping[str, Any]) -> str:
    """Render skipped decision months without exposing internal reason codes."""
    reason_labels = {
        "missing_score_codes": "评分数据不足或无有效分数",
        "missing_month_return_codes": "月度收益数据缺失",
        "selection_incomplete_after_full_universe_check": "固定基金池结果不完整",
        "non_finite_portfolio_or_benchmark": "组合或基准收益不是有限数值",
        "non_finite_net_return": "扣除费用后的收益不是有限数值",
    }
    details: list[str] = []
    for item in result.get("empty_month_reasons") or []:
        if not isinstance(item, Mapping):
            continue
        month = str(item.get("month") or "未知月份")
        reason = reason_labels.get(str(item.get("reason") or ""), "该月未形成有效结果")
        missing_score = ",".join(str(code) for code in item.get("missing_score_codes") or [])
        missing_return = ",".join(
            str(code) for code in item.get("missing_month_return_codes") or []
        )
        if missing_score:
            reason += f"（缺少分数：{missing_score}）"
        if missing_return:
            reason += f"（缺少月度收益：{missing_return}）"
        details.append(f"{month}：{reason}")
    return "；".join(details) if details else "无"


def _personal_report_window_lines(result: Mapping[str, Any]) -> list[str]:
    """Summarize actual score-window lengths and 504-point truncation."""
    funds = [str(code) for code in (result.get("funds") or [])]
    rows = [
        monthly
        for monthly in result.get("monthly") or []
        if isinstance(monthly, Mapping)
    ]
    lines: list[str] = []
    for code in funds:
        counts: list[int] = []
        truncated_count = 0
        for monthly in rows:
            observations = monthly.get("score_observation_counts") or {}
            if code not in observations:
                continue
            counts.append(int(observations[code]))
            truncated = monthly.get("score_window_truncated_at_504") or {}
            if bool(truncated.get(code)):
                truncated_count += 1
        if not counts:
            lines.append(f"  {code}：没有有效评分窗口")
            continue
        lines.append(
            f"  {code}：实际评分窗口 {min(counts)} 至 {max(counts)} 点；"
            f"达到 504 点上限 {truncated_count}/{len(counts)} 个有效月份"
        )

    example = next(
        (
            monthly
            for monthly in rows
            if str(monthly.get("decision_month") or "") == "2025-02"
        ),
        None,
    )
    if example is None:
        lines.append("  2025-02 示例：该月份没有有效结果，未展示窗口点数")
    else:
        observations = example.get("score_observation_counts") or {}
        truncated = example.get("score_window_truncated_at_504") or {}
        example_parts: list[str] = []
        for code in funds:
            if code not in observations:
                continue
            cap_text = "达到 504 点上限" if bool(truncated.get(code)) else "未达到 504 点上限"
            example_parts.append(f"{code}={int(observations[code])} 点（{cap_text}）")
        if example_parts:
            lines.append(f"  2025-02 示例：{'，'.join(example_parts)}")
        else:
            lines.append("  2025-02 示例：该月份没有可报告的窗口点数")
    return lines


def format_personal_report(
    result: Mapping[str, Any],
    *,
    manifest_path: Path | None = None,
) -> str:
    """Render a deterministic, novice-readable anti-misleading report."""
    coverage_label, coverage_lines = _personal_report_coverage(result, manifest_path)
    decision_count = result.get("decision_month_count")
    effective_count = result.get("effective_month_count")
    comparability_established = result.get("score_window_comparability_established")
    status = result.get("score_window_comparability_status")

    lines = [
        "个人使用防误导报告",
        "固定基线：acc_nav_research_only 月度选择诊断",
        "",
        "先看结论：",
        "本报告不能证明哪只基金更值得买。",
        "这是一份固定公式的研究诊断，不是可靠排名、稳定 alpha、未来收益预测或买卖依据。",
        f"数据口径：{result.get('return_basis')}；不是 adjusted_nav。",
        "adjusted_nav 是一种复权净值数据口径，不是会员本身；但目前找到的可验证获取路径可能需要申请或购买持牌终端权限。",
        "因为个人使用不准备开通这类权限，本报告没有使用 adjusted_nav，而是降级使用 acc_nav_research_only。",
        "当前仅有 acc_nav_research_only；因此本报告不能据此证明可靠排名、稳定 alpha 或未来收益。",
        f"研究决策期：{result.get('start')} 至 {result.get('final_decision_month')}，"
        f"共 {decision_count} 个月；有效结果 {effective_count} 个月。",
        f"缺失/跳过月份：{_personal_report_missing_months(result)}",
        coverage_label,
        *coverage_lines,
        "",
        "评分窗口与可比性：",
        f"当前状态：{status}。",
        "固定窗口规则：至少需要 120 个观测点，最多使用 504 个观测点。下面的点数是实际评分输入。",
        *_personal_report_window_lines(result),
        "504 点与 125 点首先表示两只基金实际用于评分的历史长度不同；窗口长度不同不自动等于中间月份存在数据缺失。",
        "不同窗口长度或覆盖期间会使综合分数不能直接比较基金优劣。",
        "不同窗口下的综合分数不能直接证明哪只基金更优秀。",
    ]
    if comparability_established is False:
        lines.append("现有证据不足以直接判断哪只基金更优")
    lines.extend(
        [
            "",
            "指标怎么理解：",
            "最大回撤：从历史高点到之后低点的最大跌幅，表示过程中可能经历的最深回落，不是最终收益。",
            "波动率：收益上下起伏的程度，数值越大表示路径更不平稳，不代表未来涨跌方向。",
            "综合分数：把固定公式中的收益、风险和一致性等数值按既定权重合成的机械结果；它不是单独的基金质量证明。",
            "历史较短时，可能还没有经历较大的回撤，最大回撤分母偏小，会让 Calmar 等指标显得更好；这不等于长期风险更低或未来表现更好。",
            "",
            "收益与执行边界：",
            "月度收益是 acc_nav_research_only 下的研究代理，不是按真实申购、赎回、到账时间和成交价格得到的可执行成交结果。",
            "本基线使用 2 个工作日的合成可见性滞后；真实首个可见时间尚未建立，acc_nav 也不是执行成交价。",
            "报告展示的是固定公式的机械输出；它没有改变评分函数、权重、120/504 参数、基金池或收益计算。",
            "",
            "明确边界：",
            "这不是投资建议。",
            "它不证明稳定 alpha，也不证明未来收益。",
            "本报告不授权自动买入、卖出、调仓或做 T；调用另一个脚本也不能继承或产生这种授权。",
            "它不授权自动交易、shadow、production 或 Gate unlock。",
        ]
    )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "DEGRADED RESEARCH ONLY fixed acc_nav selection baseline "
            "(stdout only; no results/data writes; fixed pilot contract)."
        )
    )
    parser.add_argument(
        "--include-control",
        action="store_true",
        help=f"Explicitly include out-of-universe control fund {CONTROL_FUND}",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST_PATH,
        help="Path to nav_historical_manifest.csv",
    )
    output_group = parser.add_mutually_exclusive_group()
    output_group.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON on stdout instead of a text table",
    )
    output_group.add_argument(
        "--personal-report",
        action="store_true",
        help="Emit a Chinese novice-readable personal-use diagnostic on stdout",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        result = run_acc_nav_selection_baseline(
            include_control=bool(args.include_control),
            manifest_path=Path(args.manifest),
        )
    except ResearchBaselineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.personal_report:
        print(format_personal_report(result, manifest_path=Path(args.manifest)))
    elif args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        print(format_table(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
