"""Run a clustered event-study control for candidate policy signals.

For each publication date, active mapped industries are compared with the
same-day inactive industries.  Returns are abnormal returns relative to the
complete equal-weight industry benchmark.  Event dates are the sampling unit;
this avoids treating many funds or many rows from one date as independent.
The result is research-only and cannot register or promote a factor.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.local_research_store import LocalResearchStoreError  # noqa: E402
from core.policy_persistence import (  # noqa: E402
    DEFAULT_POLICY_DATASET_ID,
    POLICY_FACTOR_VIEW_TYPE,
    latest_view_path,
    latest_view_paths,
)
from scripts.research_policy_factor import (  # noqa: E402
    HORIZONS,
    _forward_window,
    _independent_dates,
    _load_industry_files,
    _return_stats,
)


DEFAULT_EVENTS = (
    ROOT
    / "tmp"
    / "policy_factor_research_20260831_full403_scope_v4_claimlevel_v2"
    / "policy_factor_panel.jsonl"
)
DEFAULT_STORE_ROOT = ROOT / "data" / "research" / "persistent_store"
DEFAULT_INDUSTRY_DIR = ROOT / "data" / "raw" / "market" / "industry_ths"
DEFAULT_OUTPUT_DIR = ROOT / "tmp" / "policy_event_study_20260831_full403_scope_v4"
DEFAULT_MIN_CONTROL = 20
DEFAULT_BOOTSTRAPS = 2000
DEFAULT_SEED = 20260831
VERSION = "policy-event-study-v2"


class PolicyEventStudyError(RuntimeError):
    """Raised when the event-study input contract is invalid."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _guard_output_lineage(
    output_dir: Path,
    *,
    events_path: Path,
    industry_paths: Mapping[str, Path],
    research_config: Mapping[str, Any],
) -> None:
    """Refuse to overwrite a result with different inputs or parameters."""

    manifest_path = output_dir / "manifest.json"
    if not manifest_path.is_file():
        return
    try:
        prior = json.loads(manifest_path.read_text(encoding="utf-8"))
        inputs = prior.get("inputs") or {}
        prior_hashes = {
            "events": str((inputs.get("events") or {}).get("sha256") or ""),
            "industry_files": {
                str(item.get("code")): str(item.get("sha256") or "")
                for item in inputs.get("industry_files") or []
                if isinstance(item, Mapping)
            },
        }
        prior_config = prior.get("research_config") or {}
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyEventStudyError(
            f"existing event-study manifest is unreadable: {manifest_path}"
        ) from exc
    current_hashes = {
        "events": _sha256(events_path),
        "industry_files": {
            code: _sha256(path) for code, path in sorted(industry_paths.items())
        },
    }
    if prior_hashes != current_hashes or prior_config != dict(research_config):
        raise PolicyEventStudyError(
            "event-study output has different input lineage or research config; "
            "choose a new output directory"
        )


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise PolicyEventStudyError(f"missing event input: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PolicyEventStudyError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise PolicyEventStudyError(f"JSONL row is not an object at {path}:{line_number}")
        rows.append(value)
    return rows


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _align_common_calendar(closes: Mapping[str, pd.Series]) -> dict[str, pd.Series]:
    """Keep only dates with a valid close in every industry series."""

    if not closes:
        raise PolicyEventStudyError("no industry closes supplied")
    for code, series in closes.items():
        if not isinstance(series, pd.Series) or series.index.has_duplicates:
            raise PolicyEventStudyError(f"invalid industry calendar: {code}")
    wide = pd.concat(closes, axis=1).sort_index().dropna(how="any")
    if len(wide) < 2:
        raise PolicyEventStudyError("cannot construct complete industry benchmark")
    return {
        str(code): series.reindex(wide.index).rename(str(code))
        for code, series in closes.items()
    }


def _benchmark(closes: Mapping[str, pd.Series]) -> pd.Series:
    # Different index families can legitimately publish different trading-day
    # calendars.  Build the equal-weight benchmark only on dates where every
    # input has a close; otherwise a single missing close leaves holes in the
    # cumulative curve and makes an otherwise valid event study fail.
    aligned = _align_common_calendar(closes)
    wide = pd.concat(aligned.values(), axis=1).sort_index()
    returns = wide.pct_change(fill_method=None).iloc[1:].mean(axis=1, skipna=False)
    if returns.empty or not np.isfinite(returns.to_numpy(dtype=float)).all():
        raise PolicyEventStudyError("cannot construct complete industry benchmark")
    curve = pd.Series(index=wide.index, dtype=float)
    curve.iloc[0] = 1.0
    curve.iloc[1:] = (1.0 + returns).cumprod().to_numpy()
    if curve.isna().any() or not np.isfinite(curve.to_numpy()).all():
        raise PolicyEventStudyError("cannot construct complete industry benchmark")
    return curve


def _backward_window(
    series: pd.Series,
    event_date: pd.Timestamp,
    horizon: int,
) -> tuple[pd.Timestamp, pd.Timestamp, float] | None:
    """Return the h-day window ending at the last close before the event."""

    if horizon < 1 or series.empty:
        return None
    end_position = int(series.index.searchsorted(event_date, side="left")) - 1
    start_position = end_position - horizon
    if start_position < 0 or end_position >= len(series):
        return None
    start = _finite(series.iloc[start_position])
    finish = _finite(series.iloc[end_position])
    if start is None or finish is None or start <= 0 or finish <= 0:
        return None
    return (
        pd.Timestamp(series.index[start_position]),
        pd.Timestamp(series.index[end_position]),
        finish / start - 1.0,
    )


def _date_summary(values: Sequence[float]) -> dict[str, Any]:
    stats = _return_stats(values)
    if stats["n"] < 2:
        stats["std"] = None
        stats["t_stat"] = None
    else:
        array = np.asarray(values, dtype=float)
        std = float(array.std(ddof=1))
        stats["std"] = round(std, 8)
        stats["t_stat"] = round(float(array.mean() / (std / np.sqrt(len(array)))) if std > 0 else 0.0, 8)
    return stats


def _bootstrap_ci(values: Sequence[float], *, n_bootstrap: int, seed: int) -> dict[str, Any]:
    array = np.asarray(values, dtype=float)
    if not len(array):
        return {
            "lower": None,
            "upper": None,
            "p_two_sided": None,
            "p_value_method": "event_date_rademacher_sign_flip",
        }
    if len(array) == 1:
        value = round(float(array[0]), 8)
        return {
            "lower": value,
            "upper": value,
            "p_two_sided": 1.0,
            "p_value_method": "event_date_rademacher_sign_flip",
        }
    rng = np.random.default_rng(seed)
    samples = rng.choice(array, size=(n_bootstrap, len(array)), replace=True).mean(axis=1)
    mean = float(array.mean())
    null_signs = rng.choice(np.array([-1.0, 1.0]), size=(n_bootstrap, len(array)))
    null_samples = (null_signs * array).mean(axis=1)
    p_value = float((np.abs(null_samples) >= abs(mean)).mean())
    return {
        "lower": round(float(np.quantile(samples, 0.025)), 8),
        "upper": round(float(np.quantile(samples, 0.975)), 8),
        "p_two_sided": round(p_value, 6),
        "p_value_method": "event_date_rademacher_sign_flip",
    }


def _split_dates(dates: Sequence[str]) -> dict[str, list[str]]:
    ordered = sorted(set(dates))
    if len(ordered) < 3:
        return {"train": ordered, "validation": [], "holdout": []}
    first = max(1, int(len(ordered) * 0.6))
    second = min(max(first + 1, int(len(ordered) * 0.8)), len(ordered) - 1)
    return {"train": ordered[:first], "validation": ordered[first:second], "holdout": ordered[second:]}


def build_event_study(
    event_rows: Sequence[Mapping[str, Any]],
    closes: Mapping[str, pd.Series],
    *,
    min_control: int = DEFAULT_MIN_CONTROL,
    n_bootstrap: int = DEFAULT_BOOTSTRAPS,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    """Build date-clustered active-vs-control event-study diagnostics."""

    if min_control < 1 or n_bootstrap < 100:
        raise PolicyEventStudyError("event-study thresholds are invalid")
    if not closes:
        raise PolicyEventStudyError("no industry closes supplied")
    closes = _align_common_calendar(closes)
    benchmark = _benchmark(closes)
    active_by_date: dict[str, dict[str, float]] = {}
    for row in event_rows:
        if row.get("research_only") is not True:
            raise PolicyEventStudyError("event row is not research_only")
        date_text = str(row.get("event_date") or "").strip()
        code = str(row.get("ths_code") or "").strip()
        value = _finite(row.get("factor_value"))
        if date_text and code in closes and value is not None and abs(value) > 1e-12:
            active_by_date.setdefault(date_text, {})[code] = value

    all_codes = set(closes)
    periods: dict[int, list[dict[str, Any]]] = {}
    summaries: dict[str, Any] = {}
    compatible_dates: dict[int, list[str]] = {}
    for horizon in HORIZONS:
        rows: list[dict[str, Any]] = []
        for date_text, active in sorted(active_by_date.items()):
            event_date = pd.Timestamp(date_text)
            active_returns: list[float] = []
            control_returns: list[float] = []
            signed_returns: list[float] = []
            pre_active_returns: list[float] = []
            pre_control_returns: list[float] = []
            pre_signed_returns: list[float] = []
            for code, factor_value in sorted(active.items()):
                window = _forward_window(closes[code], event_date, horizon)
                benchmark_window = _forward_window(benchmark, event_date, horizon)
                if window is None or benchmark_window is None:
                    continue
                excess = window[2] - benchmark_window[2]
                active_returns.append(float(excess))
                if abs(factor_value) > 1e-12:
                    signed_returns.append(float(np.sign(factor_value) * excess))
                pre_window = _backward_window(closes[code], event_date, horizon)
                pre_benchmark_window = _backward_window(benchmark, event_date, horizon)
                if pre_window is not None and pre_benchmark_window is not None:
                    pre_excess = pre_window[2] - pre_benchmark_window[2]
                    pre_active_returns.append(float(pre_excess))
                    pre_signed_returns.append(float(np.sign(factor_value) * pre_excess))
            for code in sorted(all_codes - set(active)):
                window = _forward_window(closes[code], event_date, horizon)
                benchmark_window = _forward_window(benchmark, event_date, horizon)
                if window is not None and benchmark_window is not None:
                    control_returns.append(float(window[2] - benchmark_window[2]))
                pre_window = _backward_window(closes[code], event_date, horizon)
                pre_benchmark_window = _backward_window(benchmark, event_date, horizon)
                if pre_window is not None and pre_benchmark_window is not None:
                    pre_control_returns.append(float(pre_window[2] - pre_benchmark_window[2]))
            if len(control_returns) < min_control or not active_returns:
                continue
            rows.append(
                {
                    "event_date": date_text,
                    "n_active": len(active_returns),
                    "n_control": len(control_returns),
                    "active_abnormal_return": float(np.mean(active_returns)),
                    "control_abnormal_return": float(np.mean(control_returns)),
                    "treatment_effect": float(np.mean(active_returns) - np.mean(control_returns)),
                    "signed_active_return": float(np.mean(signed_returns)) if signed_returns else None,
                    "pre_active_abnormal_return": float(np.mean(pre_active_returns)) if pre_active_returns else None,
                    "pre_control_abnormal_return": float(np.mean(pre_control_returns)) if pre_control_returns else None,
                    "pre_treatment_effect": (
                        float(np.mean(pre_active_returns) - np.mean(pre_control_returns))
                        if pre_active_returns and pre_control_returns
                        else None
                    ),
                    "pre_signed_active_return": float(np.mean(pre_signed_returns)) if pre_signed_returns else None,
                }
            )
        periods[horizon] = rows
        effects = [row["treatment_effect"] for row in rows]
        signed = [row["signed_active_return"] for row in rows if row["signed_active_return"] is not None]
        pre_active = [row["pre_active_abnormal_return"] for row in rows if row["pre_active_abnormal_return"] is not None]
        pre_control = [row["pre_control_abnormal_return"] for row in rows if row["pre_control_abnormal_return"] is not None]
        pre_effects = [row["pre_treatment_effect"] for row in rows if row["pre_treatment_effect"] is not None]
        pre_signed = [row["pre_signed_active_return"] for row in rows if row["pre_signed_active_return"] is not None]
        compatible_dates[horizon] = [row["event_date"] for row in rows]
        independent, independent_counts = _independent_dates(compatible_dates[horizon], benchmark, horizon)
        independent_set = set(independent)
        independent_effects = [row["treatment_effect"] for row in rows if row["event_date"] in independent_set]
        summaries[str(horizon)] = {
            "n_event_dates": len(rows),
            "n_independent_dates": len(independent),
            "independence": independent_counts,
            "active_abnormal_return": _date_summary([row["active_abnormal_return"] for row in rows]),
            "control_abnormal_return": _date_summary([row["control_abnormal_return"] for row in rows]),
            "treatment_effect": _date_summary(effects),
            "signed_active_return": _date_summary(signed),
            "pre_active_abnormal_return": _date_summary(pre_active),
            "pre_control_abnormal_return": _date_summary(pre_control),
            "pre_treatment_effect": _date_summary(pre_effects),
            "pre_signed_active_return": _date_summary(pre_signed),
            "pre_treatment_effect_bootstrap": _bootstrap_ci(
                pre_effects, n_bootstrap=n_bootstrap, seed=seed + 200 + horizon
            ),
            "treatment_effect_bootstrap": _bootstrap_ci(effects, n_bootstrap=n_bootstrap, seed=seed + horizon),
            "independent_treatment_effect": _date_summary(independent_effects),
            "independent_treatment_bootstrap": _bootstrap_ci(
                independent_effects, n_bootstrap=n_bootstrap, seed=seed + 100 + horizon
            ),
        }

    walk_forward: dict[str, Any] = {}
    for fold, fold_dates in _split_dates(compatible_dates.get(1, [] )).items():
        date_set = set(fold_dates)
        walk_forward[fold] = {
            "date_start": min(fold_dates) if fold_dates else None,
            "date_end": max(fold_dates) if fold_dates else None,
            "n_dates": len(fold_dates),
            "horizons": {
                str(horizon): _date_summary(
                    [row["treatment_effect"] for row in periods[horizon] if row["event_date"] in date_set]
                )
                for horizon in HORIZONS
            },
            "pre_horizons": {
                str(horizon): _date_summary(
                    [row["pre_treatment_effect"] for row in periods[horizon] if row["event_date"] in date_set and row["pre_treatment_effect"] is not None]
                )
                for horizon in HORIZONS
            },
        }
    return {
        "schema": VERSION,
        "method": "same-date inactive-industry control; date-clustered mean and bootstrap",
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "research_config": {
            "min_control": min_control,
            "n_bootstrap": n_bootstrap,
            "seed": seed,
        },
        "active_signal_date_count": len(active_by_date),
        "industry_code_count": len(closes),
        "results": {
            "horizons": summaries,
            "periods": {str(horizon): periods[horizon] for horizon in HORIZONS},
            "walk_forward_descriptive": walk_forward,
        },
        "formal_status": {
            "event_study_complete": True,
            "factor_ready": False,
            "factor_registration": False,
            "selection_eligible": False,
            "eligibility_blockers": [
                "post_hoc_signal_availability",
                "mapping_candidates_not_formally_approved",
                "return_source_not_approved",
                "backtest_credibility_gate_blocked",
            ],
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, default=None)
    parser.add_argument("--industry-dir", type=Path, default=DEFAULT_INDUSTRY_DIR)
    parser.add_argument("--store-root", type=Path, default=DEFAULT_STORE_ROOT)
    parser.add_argument("--dataset-id", default=DEFAULT_POLICY_DATASET_ID)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--min-control", type=int, default=DEFAULT_MIN_CONTROL)
    parser.add_argument("--bootstraps", type=int, default=DEFAULT_BOOTSTRAPS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args(argv)
    try:
        events_from_store = args.events is None
        if events_from_store:
            events_path = latest_view_path(
                args.store_root,
                view_type=POLICY_FACTOR_VIEW_TYPE,
                logical_name="policy.factor.panel",
                dataset_id=args.dataset_id,
            )
            if events_path is None:
                if args.offline:
                    raise PolicyEventStudyError("persistent factor panel is missing")
                events_path = DEFAULT_EVENTS
        else:
            if args.offline:
                raise PolicyEventStudyError("--offline cannot be combined with --events")
            events_path = args.events
        event_rows = _read_jsonl(events_path)
        industry_paths: dict[str, Path]
        if events_from_store:
            persisted = latest_view_paths(
                args.store_root,
                view_type="industry_input",
                logical_prefix="industry.close.",
                dataset_id=args.dataset_id,
                require_complete=args.offline,
                require_common_round=True,
            )
            if persisted:
                industry_paths = {
                    logical_name.rsplit(".", 1)[-1]: path
                    for logical_name, path in persisted.items()
                }
            elif args.offline:
                raise PolicyEventStudyError("persistent industry input set is missing")
            else:
                industry_paths = {
                    path.stem: path for path in sorted(args.industry_dir.glob("*.csv"))
                }
        else:
            # Load the complete local universe so same-date inactive industries
            # form a real control group rather than only the mapped subset.
            industry_paths = {
                path.stem: path for path in sorted(args.industry_dir.glob("*.csv"))
            }
        if not industry_paths:
            raise PolicyEventStudyError("no industry files supplied")
        codes = sorted(industry_paths)
        closes = _load_industry_files(
            [(code, industry_paths[code]) for code in codes],
            require_same_calendar=False,
        )
        summary = build_event_study(
            event_rows,
            closes,
            min_control=args.min_control,
            n_bootstrap=args.bootstraps,
            seed=args.seed,
        )
        _guard_output_lineage(
            args.output_dir,
            events_path=events_path,
            industry_paths=industry_paths,
            research_config=summary["research_config"],
        )
        args.output_dir.mkdir(parents=True, exist_ok=True)
        periods_path = args.output_dir / "event_study_periods.jsonl"
        summary_path = args.output_dir / "research_summary.json"
        manifest_path = args.output_dir / "manifest.json"
        periods_path.write_text(
            "".join(
                _canonical({"horizon": horizon, **row}) + "\n"
                for horizon in HORIZONS
                for row in summary["results"]["periods"][str(horizon)]
            ),
            encoding="utf-8",
        )
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        manifest = {
            "artifact_type": "policy_event_study_manifest",
            "artifact_version": VERSION,
            "research_only": True,
            "official_evidence": False,
            "production_allowed": False,
            "gate_unlock": False,
            "research_config": summary["research_config"],
            "inputs": {
                "events": {"path": str(events_path.resolve()), "sha256": _sha256(events_path)},
                "industry_files": [
                    {"code": code, "path": str(industry_paths[code].resolve()), "sha256": _sha256(industry_paths[code])}
                    for code in codes
                ],
            },
            "outputs": {
                "periods": {"path": str(periods_path.resolve()), "sha256": _sha256(periods_path)},
                "summary": {"path": str(summary_path.resolve()), "sha256": _sha256(summary_path)},
            },
            "summary": summary,
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, LocalResearchStoreError, PolicyEventStudyError, ValueError) as exc:
        print(f"policy event study blocked: {exc}")
        return 2
    print(
        "policy event study: "
        f"dates={summary['active_signal_date_count']}, industries={summary['industry_code_count']}, "
        "research_only=true, factor_ready=false"
    )
    return 0
if __name__ == "__main__":
    raise SystemExit(main())
