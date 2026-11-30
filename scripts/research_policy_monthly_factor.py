"""Run a persisted, monthly policy-factor research comparison offline.

Policy announcements are slow-moving relative to daily industry prices.  This
lane aggregates the candidate signal to month end and measures returns from
the signal month-end close through subsequent month-end closes, so events
published during a month cannot leak into that month's return.  It is a
comparison-only research artifact: it never fetches, registers a factor, or
changes a Gate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.policy_persistence import (  # noqa: E402
    DEFAULT_POLICY_DATASET_ID,
    POLICY_FACTOR_VIEW_TYPE,
    POLICY_PANEL_VIEW_TYPE,
    latest_view_path,
)
from scripts.research_policy_factor import (  # noqa: E402
    _ic_summary,
    _spearman,
    _split_dates,
)
from scripts.research_policy_sw_comparison import (  # noqa: E402
    DEFAULT_INDUSTRY_STORE_ROOT,
    DEFAULT_INDUSTRY_DATASET_ID,
    SW_CODE_NAMES,
    build_coarse_factor_rows,
    load_close_panel,
)


DEFAULT_FACTOR_STORE_ROOT = ROOT / "data" / "research" / "persistent_store"
DEFAULT_OUTPUT_DIR = Path(r"D:\tmp\policy_monthly_factor_20260831_r01")
DEFAULT_LOOKBACK_MONTHS = 12
DEFAULT_MIN_ACTIVE = 5
DEFAULT_MIN_PERIODS = 12
HORIZONS = (1, 3, 6)
VERSION = "policy-monthly-factor-v1"


class PolicyMonthlyFactorError(RuntimeError):
    """Raised when a monthly comparison input violates its contract."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise PolicyMonthlyFactorError(f"missing JSONL input: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PolicyMonthlyFactorError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise PolicyMonthlyFactorError(f"JSONL row is not an object at {path}:{line_number}")
        rows.append(value)
    return rows


def _month_end(value: object) -> pd.Timestamp | None:
    text = str(value or "").strip()[:10]
    if not text:
        return None
    parsed = pd.to_datetime(text, errors="coerce")
    if pd.isna(parsed):
        return None
    return pd.Timestamp(parsed).to_period("M").to_timestamp("M").normalize()


def _monthly_closes(closes: Mapping[str, pd.Series]) -> pd.DataFrame:
    if set(closes) != set(SW_CODE_NAMES):
        missing = sorted(set(SW_CODE_NAMES) - set(closes))
        extra = sorted(set(closes) - set(SW_CODE_NAMES))
        raise PolicyMonthlyFactorError(
            f"monthly close universe mismatch; missing={missing}, extra={extra}"
        )
    wide = pd.concat(
        [closes[code].rename(code) for code in sorted(closes)], axis=1
    ).sort_index().dropna(how="any")
    if wide.empty:
        raise PolicyMonthlyFactorError("common daily close calendar is empty")
    monthly = wide.resample("ME").last().dropna(how="any")
    if len(monthly) < max(HORIZONS) + 1:
        raise PolicyMonthlyFactorError("monthly close history is too short")
    if (monthly <= 0).any().any() or not np.isfinite(monthly.to_numpy(dtype=float)).all():
        raise PolicyMonthlyFactorError("monthly close history contains invalid values")
    return monthly


def build_monthly_signal_panel(
    coarse_rows: Sequence[Mapping[str, Any]],
    monthly_index: pd.DatetimeIndex,
    *,
    lookback_months: int = DEFAULT_LOOKBACK_MONTHS,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Aggregate event impulses into a trailing month-end signal panel."""

    if lookback_months < 1:
        raise PolicyMonthlyFactorError("lookback_months must be positive")
    if (
        monthly_index.empty
        or not monthly_index.is_monotonic_increasing
        or monthly_index.has_duplicates
    ):
        raise PolicyMonthlyFactorError("monthly index must be non-empty and sorted")
    index = pd.DatetimeIndex(monthly_index).normalize()
    values = pd.DataFrame(0.0, index=index, columns=sorted(SW_CODE_NAMES))
    event_ids: defaultdict[tuple[pd.Timestamp, str], set[str]] = defaultdict(set)
    event_dates: defaultdict[tuple[pd.Timestamp, str], set[str]] = defaultdict(set)
    skipped = {"invalid_event_date": 0, "unknown_sw_code": 0, "invalid_factor": 0}
    for row in coarse_rows:
        month = _month_end(row.get("event_date"))
        code = str(row.get("ths_code") or "").strip()
        if month is None:
            skipped["invalid_event_date"] += 1
            continue
        if code not in SW_CODE_NAMES:
            skipped["unknown_sw_code"] += 1
            continue
        try:
            value = float(row.get("factor_value"))
        except (TypeError, ValueError):
            skipped["invalid_factor"] += 1
            continue
        if not math.isfinite(value) or month not in values.index:
            skipped["invalid_factor"] += 1
            continue
        values.loc[month, code] += value
        key = (month, code)
        event_ids[key].update(
            str(item).strip() for item in row.get("event_ids") or [] if str(item).strip()
        )
        event_dates[key].add(str(row.get("event_date") or "")[:10])

    rolling = values.rolling(lookback_months, min_periods=1).sum()
    output: list[dict[str, Any]] = []
    for position, signal_month in enumerate(index):
        start = max(0, position - lookback_months + 1)
        for code in sorted(SW_CODE_NAMES):
            value = float(rolling.iloc[position][code])
            if abs(value) <= 1e-12:
                continue
            ids: set[str] = set()
            dates: set[str] = set()
            for source_month in index[start : position + 1]:
                ids.update(event_ids[(source_month, code)])
                dates.update(event_dates[(source_month, code)])
            output.append(
                {
                    "schema_version": 1,
                    "signal_month": signal_month.strftime("%Y-%m"),
                    "signal_date": signal_month.strftime("%Y-%m-%d"),
                    "ths_code": code,
                    "factor_value": round(value, 8),
                    "source_event_dates": sorted(dates),
                    "event_ids": sorted(ids),
                    "lookback_months": int(lookback_months),
                    "signal_timing": "month_end_after_all_events_in_month",
                    "research_only": True,
                }
            )
    summary = {
        "input_coarse_row_count": len(coarse_rows),
        "signal_row_count": len(output),
        "signal_month_count": len({row["signal_month"] for row in output}),
        "active_code_count": len({row["ths_code"] for row in output}),
        "lookback_months": int(lookback_months),
        "skipped_rows": skipped,
    }
    return output, summary


def _benchmark_returns(monthly: pd.DataFrame) -> pd.Series:
    returns = monthly.pct_change(fill_method=None).mean(axis=1, skipna=False)
    if returns.iloc[1:].isna().any() or not np.isfinite(
        returns.iloc[1:].to_numpy(dtype=float)
    ).all():
        raise PolicyMonthlyFactorError("cannot construct complete monthly benchmark")
    return returns


def _forward_month_return(
    monthly: pd.DataFrame,
    benchmark_returns: pd.Series,
    position: int,
    horizon: int,
    codes: Sequence[str],
) -> tuple[np.ndarray, float, str, str] | None:
    exit_position = position + horizon
    if position < 0 or exit_position >= len(monthly):
        return None
    asset = (
        monthly.iloc[exit_position][list(codes)].to_numpy(dtype=float)
        / monthly.iloc[position][list(codes)].to_numpy(dtype=float)
        - 1.0
    )
    benchmark = float(
        (1.0 + benchmark_returns.iloc[position + 1 : exit_position + 1]).prod() - 1.0
    )
    if not np.isfinite(asset).all() or not math.isfinite(benchmark):
        return None
    return (
        asset - benchmark,
        benchmark,
        monthly.index[position].strftime("%Y-%m-%d"),
        monthly.index[exit_position].strftime("%Y-%m-%d"),
    )


def _independent_months(
    signal_dates: Sequence[str],
    monthly: pd.DataFrame,
    horizon: int,
) -> tuple[list[str], dict[str, int]]:
    positions: dict[str, int] = {}
    for date in signal_dates:
        try:
            positions[date] = int(monthly.index.get_loc(pd.Timestamp(date)))
        except KeyError:
            continue
    kept: list[str] = []
    unavailable = 0
    overlap = 0
    last_exit = -1
    for date in sorted(set(signal_dates)):
        position = positions.get(date)
        if position is None or position + horizon >= len(monthly):
            unavailable += 1
            continue
        if position <= last_exit:
            overlap += 1
            continue
        kept.append(date)
        last_exit = position + horizon
    return kept, {
        "candidate_signal_dates": len(set(signal_dates)),
        "independent_signal_dates": len(kept),
        "unavailable_dates": unavailable,
        "overlap_excluded_dates": overlap,
    }


def build_monthly_ic_results(
    signal_rows: Sequence[Mapping[str, Any]],
    monthly: pd.DataFrame,
    *,
    min_active: int = DEFAULT_MIN_ACTIVE,
    min_periods: int = DEFAULT_MIN_PERIODS,
    horizons: Sequence[int] = HORIZONS,
) -> dict[str, Any]:
    """Calculate month-end-to-future-month cross-sectional IC diagnostics."""

    if min_active < 3 or min_periods < 1:
        raise PolicyMonthlyFactorError("monthly IC thresholds are invalid")
    codes = sorted(SW_CODE_NAMES)
    benchmark_returns = _benchmark_returns(monthly)
    signal_map = {
        (str(row.get("signal_date") or ""), str(row.get("ths_code") or "")): float(
            row.get("factor_value")
        )
        for row in signal_rows
    }
    signal_dates = sorted({date for date, _ in signal_map if date})
    results: dict[str, Any] = {}
    for horizon in horizons:
        if horizon < 1:
            raise PolicyMonthlyFactorError("monthly horizon must be positive")
        periods: list[dict[str, Any]] = []
        for date_text in signal_dates:
            try:
                position = int(monthly.index.get_loc(pd.Timestamp(date_text)))
            except KeyError:
                periods.append(
                    {
                        "signal_date": date_text,
                        "n_cross_section": 0,
                        "n_active": 0,
                        "ic": None,
                        "invalid_reason": "signal_date_not_in_monthly_calendar",
                    }
                )
                continue
            window = _forward_month_return(monthly, benchmark_returns, position, horizon, codes)
            values = np.asarray(
                [signal_map.get((date_text, code), 0.0) for code in codes], dtype=float
            )
            active = int(np.sum(np.abs(values) > 1e-12))
            base = {
                "signal_date": date_text,
                "n_cross_section": len(codes),
                "n_active": active,
            }
            if window is None:
                periods.append({**base, "ic": None, "invalid_reason": "forward_window_unavailable"})
                continue
            excess, benchmark, entry_date, exit_date = window
            base.update(
                {
                    "entry_date": entry_date,
                    "exit_date": exit_date,
                    "benchmark_return": round(benchmark, 8),
                }
            )
            if active < min_active:
                periods.append(
                    {**base, "ic": None, "invalid_reason": "insufficient_active_cross_section"}
                )
                continue
            ic = _spearman(values, excess, min_obs=min_active)
            if ic is None:
                periods.append({**base, "ic": None, "invalid_reason": "constant_or_invalid_ic"})
            else:
                periods.append({**base, "ic": round(ic, 8), "invalid_reason": None})
        valid_rows = [row for row in periods if row.get("ic") is not None]
        independent_dates, independence = _independent_months(signal_dates, monthly, horizon)
        independent_set = set(independent_dates)
        independent_rows = [row for row in valid_rows if row["signal_date"] in independent_set]
        folds: dict[str, Any] = {}
        for fold, fold_dates in _split_dates(signal_dates).items():
            fold_set = set(fold_dates)
            folds[fold] = {
                "date_start": min(fold_dates) if fold_dates else None,
                "date_end": max(fold_dates) if fold_dates else None,
                "n_signal_dates": len(fold_dates),
                "ic": _ic_summary(
                    [row for row in valid_rows if row["signal_date"] in fold_set],
                    min_periods,
                    total_periods=len(fold_dates),
                ),
            }
        summary = _ic_summary(valid_rows, min_periods, total_periods=len(periods))
        summary.update(
            {
                "min_active": int(min_active),
                "n_signal_dates": len(signal_dates),
                "n_return_compatible_signal_dates": sum(
                    "entry_date" in row for row in periods
                ),
                "invalid_reason_counts": {
                    reason: sum(row.get("invalid_reason") == reason for row in periods)
                    for reason in sorted(
                        {str(row.get("invalid_reason")) for row in periods if row.get("invalid_reason")}
                    )
                },
            }
        )
        independent_summary = _ic_summary(
            independent_rows, min_periods, total_periods=len(independent_dates)
        )
        results[str(horizon)] = {
            "all": summary,
            "independence": independence,
            "independent": independent_summary,
            "folds": folds,
            "periods": periods,
        }
    return {
        "horizons": results,
        "signal_date_count": len(signal_dates),
        "monthly_date_start": monthly.index.min().strftime("%Y-%m-%d"),
        "monthly_date_end": monthly.index.max().strftime("%Y-%m-%d"),
    }


def _safe_output_dir(path: Path) -> bool:
    resolved = path.resolve()
    roots = ((ROOT / "tmp").resolve(), Path(r"D:\tmp").resolve())
    return any(resolved == root or root in resolved.parents for root in roots)


def _write_jsonl(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.write_text(
        "".join(_canonical(dict(row)) + "\n" for row in rows),
        encoding="utf-8",
        newline="\n",
    )


def run_monthly_research(
    *,
    industry_store_root: Path,
    industry_dataset_id: str,
    factor_store_root: Path,
    factor_dataset_id: str,
    output_dir: Path,
    lookback_months: int = DEFAULT_LOOKBACK_MONTHS,
    min_active: int = DEFAULT_MIN_ACTIVE,
    min_periods: int = DEFAULT_MIN_PERIODS,
) -> dict[str, Any]:
    if not _safe_output_dir(output_dir):
        raise PolicyMonthlyFactorError("output must be under D:\\tmp or the repository tmp directory")
    industry_panel = latest_view_path(
        industry_store_root,
        view_type="industry_comparison",
        logical_name="industry.close_panel",
        dataset_id=industry_dataset_id,
    )
    if industry_panel is None:
        raise PolicyMonthlyFactorError("persisted SW close panel is missing")
    event_path = latest_view_path(
        factor_store_root,
        view_type=POLICY_PANEL_VIEW_TYPE,
        logical_name="policy.event_panel.events",
        dataset_id=factor_dataset_id,
    )
    factor_path = latest_view_path(
        factor_store_root,
        view_type=POLICY_FACTOR_VIEW_TYPE,
        logical_name="policy.factor.panel",
        dataset_id=factor_dataset_id,
    )
    if event_path is None or factor_path is None:
        raise PolicyMonthlyFactorError("persisted policy event/factor view is missing")
    closes = load_close_panel(industry_panel)
    monthly = _monthly_closes(closes)
    events = _read_jsonl(event_path)
    factors = _read_jsonl(factor_path)
    coarse_rows, excluded = build_coarse_factor_rows(events, factors)
    signal_rows, signal_summary = build_monthly_signal_panel(
        coarse_rows, monthly.index, lookback_months=lookback_months
    )
    ic_results = build_monthly_ic_results(
        signal_rows,
        monthly,
        min_active=min_active,
        min_periods=min_periods,
    )
    summary = {
        "schema": VERSION,
        "research_only": True,
        "comparison_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "source": "persisted index_hist_sw first-level close panel",
        "research_config": {
            "lookback_months": int(lookback_months),
            "min_active": int(min_active),
            "min_periods": int(min_periods),
            "horizons_months": list(HORIZONS),
        },
        "inputs": {
            "event_rows": len(events),
            "factor_rows": len(factors),
            "coarse_rows": len(coarse_rows),
            "mapping_excluded": excluded,
            "industry_code_count": len(closes),
            "monthly_close_rows": len(monthly),
        },
        "signal_panel": signal_summary,
        "results": ic_results,
        "formal_status": {
            "monthly_research_complete": True,
            "formal_ic_oos_run": False,
            "factor_ready": False,
            "factor_registration": False,
            "selection_eligible": False,
            "eligibility_blockers": [
                "historical_signal_availability_not_proven",
                "mapping_candidates_not_formally_approved",
                "return_source_not_approved",
                "backtest_credibility_gate_blocked",
                "monthly_comparison_only",
            ],
        },
    }
    if any(
        not result["independent"]["valid"]
        for result in ic_results["horizons"].values()
    ):
        summary["formal_status"]["eligibility_blockers"].append(
            "insufficient_monthly_independent_windows"
        )
    if any(
        not fold["ic"]["valid"]
        for result in ic_results["horizons"].values()
        for fold in result["folds"].values()
    ):
        summary["formal_status"]["eligibility_blockers"].append(
            "insufficient_monthly_oos_periods"
        )
    inputs = {
        "industry_panel": {"path": str(industry_panel.resolve()), "sha256": _sha256(industry_panel)},
        "event_panel": {"path": str(event_path.resolve()), "sha256": _sha256(event_path)},
        "factor_panel": {"path": str(factor_path.resolve()), "sha256": _sha256(factor_path)},
        "industry_dataset_id": industry_dataset_id,
        "factor_dataset_id": factor_dataset_id,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "signal_panel": output_dir / "monthly_signal_panel.jsonl",
        "ic_periods": output_dir / "monthly_ic_periods.jsonl",
        "summary": output_dir / "research_summary.json",
        "manifest": output_dir / "manifest.json",
    }
    if not paths["manifest"].is_file() and any(output_dir.iterdir()):
        raise PolicyMonthlyFactorError(
            "output directory is non-empty without a manifest; choose a new directory"
        )
    if paths["manifest"].is_file():
        try:
            prior = json.loads(paths["manifest"].read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise PolicyMonthlyFactorError("monthly output manifest is unreadable") from exc
        if prior.get("inputs") != inputs or prior.get("research_config") != summary["research_config"]:
            raise PolicyMonthlyFactorError(
                "output directory contains a different input lineage or research config; choose a new directory"
            )
    _write_jsonl(paths["signal_panel"], signal_rows)
    _write_jsonl(
        paths["ic_periods"],
        [
            {"horizon_months": horizon, **row}
            for horizon, item in sorted(ic_results["horizons"].items())
            for row in item["periods"]
        ],
    )
    paths["summary"].write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    manifest = {
        "artifact_type": "policy_monthly_factor_manifest",
        "artifact_version": VERSION,
        "comparison_only": True,
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "research_config": summary["research_config"],
        "inputs": inputs,
        "outputs": {
            name: {"path": str(path.resolve()), "sha256": _sha256(path)}
            for name, path in paths.items()
            if name != "manifest"
        },
        "summary": summary,
    }
    paths["manifest"].write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--industry-store-root", type=Path, default=DEFAULT_INDUSTRY_STORE_ROOT)
    parser.add_argument("--industry-dataset-id", default=DEFAULT_INDUSTRY_DATASET_ID)
    parser.add_argument("--factor-store-root", type=Path, default=DEFAULT_FACTOR_STORE_ROOT)
    parser.add_argument("--factor-dataset-id", default=DEFAULT_POLICY_DATASET_ID)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--lookback-months", type=int, default=DEFAULT_LOOKBACK_MONTHS)
    parser.add_argument("--min-active", type=int, default=DEFAULT_MIN_ACTIVE)
    parser.add_argument("--min-periods", type=int, default=DEFAULT_MIN_PERIODS)
    args = parser.parse_args(argv)
    try:
        manifest = run_monthly_research(
            industry_store_root=args.industry_store_root,
            industry_dataset_id=args.industry_dataset_id,
            factor_store_root=args.factor_store_root,
            factor_dataset_id=args.factor_dataset_id,
            output_dir=args.output_dir,
            lookback_months=args.lookback_months,
            min_active=args.min_active,
            min_periods=args.min_periods,
        )
    except (OSError, ValueError, PolicyMonthlyFactorError) as exc:
        print(f"policy monthly factor blocked: {exc}")
        return 2
    print(
        "policy monthly factor: "
        f"signals={manifest['summary']['signal_panel']['signal_row_count']}, "
        f"network_calls={manifest['network_calls']}, comparison_only=true"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
