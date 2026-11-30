"""Run a degraded, research-only fund event study for the policy factor.

The fund pool is a current static routing proxy and the NAV input deliberately
uses the common ``nav`` column without falling back between bases.  Results are
therefore an association diagnostic, not a total-return backtest or a source
approval.  No missing dates are filled and no fund is added outside the
policy-applicability universe.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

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
    _canonical,
    _forward_positions,
    _forward_window,
    _ic_summary,
    _return_stats,
    _spearman,
)


DEFAULT_STORE_ROOT = ROOT / "data" / "research" / "persistent_store"
DEFAULT_FACTOR_PANEL_FALLBACK = (
    ROOT / "tmp" / "policy_fund_factor_research_20260830_r01" / "fund_daily_factor_panel.jsonl"
)
DEFAULT_NAV_DIR = ROOT / "data" / "historical" / "nav"
DEFAULT_OUTPUT_DIR = ROOT / "tmp" / "policy_fund_return_research_20260830_r01"
FACTOR_NAME = "policy.event_signed_strength"
VERSION = "policy-fund-returns-v1"
NAV_COLUMN = "nav"
RETURN_BASIS = "legacy_nav_unverified_research_only"
HORIZONS = (1, 5, 20)


class PolicyFundReturnError(RuntimeError):
    """Raised when the degraded fund-return research input is unsafe."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise PolicyFundReturnError(f"missing fund factor panel: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PolicyFundReturnError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise PolicyFundReturnError(f"JSONL row is not an object at {path}:{line_number}")
        rows.append(value)
    return rows


def _write_json(path: Path, value: Mapping[str, Any]) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.write_text(
        "".join(_canonical(dict(row)) + "\n" for row in rows),
        encoding="utf-8",
        newline="\n",
    )


def _safe_output_dir(path: Path) -> bool:
    try:
        path.resolve().relative_to((ROOT / "tmp").resolve())
    except ValueError:
        return False
    return path.name.startswith("policy_fund_return_research_")


def _finite(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _load_factor_rows(path: Path) -> tuple[list[dict[str, Any]], list[str]]:
    rows = _read_jsonl(path)
    indexed: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        if row.get("research_only") is not True:
            raise PolicyFundReturnError("fund factor row is not research_only")
        if row.get("candidate_status") != "candidate_only":
            raise PolicyFundReturnError("fund factor row is not candidate_only")
        event_date = str(row.get("event_date") or "").strip()
        fund_code = str(row.get("fund_code") or "").strip()
        value = _finite(row.get("factor_value"))
        if not event_date or not fund_code or value is None:
            raise PolicyFundReturnError("fund factor row has invalid date/code/value")
        key = (event_date, fund_code)
        if key in indexed:
            raise PolicyFundReturnError(f"duplicate fund factor row: {key}")
        indexed[key] = dict(row)
    return [indexed[key] for key in sorted(indexed)], sorted({key[1] for key in indexed})


def load_nav_series(
    nav_dir: Path,
    fund_codes: Sequence[str],
    *,
    nav_paths: Mapping[str, Path] | None = None,
) -> tuple[dict[str, pd.Series], dict[str, dict[str, Any]]]:
    """Load only one common ``nav`` column; never fall back to another basis."""

    loaded: dict[str, pd.Series] = {}
    audit: dict[str, dict[str, Any]] = {}
    for code in sorted(set(fund_codes)):
        path = (nav_paths or {}).get(code) or (nav_dir / f"{code}.csv")
        if not path.is_file():
            raise PolicyFundReturnError(f"missing NAV file: {path}")
        try:
            frame = pd.read_csv(path)
        except (OSError, pd.errors.ParserError, ValueError) as exc:
            raise PolicyFundReturnError(f"cannot read NAV file: {path}") from exc
        if "date" not in frame.columns or NAV_COLUMN not in frame.columns:
            raise PolicyFundReturnError(f"NAV file lacks date/{NAV_COLUMN}: {path}")
        dates = pd.to_datetime(frame["date"], errors="coerce").dt.normalize()
        values = pd.to_numeric(frame[NAV_COLUMN], errors="coerce")
        if dates.isna().any() or values.isna().any() or (values <= 0).any():
            raise PolicyFundReturnError(f"invalid date/nav values: {path}")
        if dates.duplicated().any():
            raise PolicyFundReturnError(f"duplicate NAV dates: {path}")
        frame = pd.DataFrame({"date": dates, NAV_COLUMN: values}).sort_values("date")
        index = pd.DatetimeIndex(frame["date"])
        series = pd.Series(frame[NAV_COLUMN].to_numpy(dtype=float), index=index, name=code)
        loaded[code] = series
        audit[code] = {
            "path": str(path.resolve()),
            "sha256": _sha256(path),
            "rows": len(series),
            "date_start": index.min().strftime("%Y-%m-%d"),
            "date_end": index.max().strftime("%Y-%m-%d"),
            "columns": list(frame.columns),
            "nav_column": NAV_COLUMN,
            "unit_nav_present": "unit_nav" in pd.read_csv(path, nrows=0).columns,
            "acc_nav_present": "acc_nav" in pd.read_csv(path, nrows=0).columns,
            "return_basis": RETURN_BASIS,
        }
    return loaded, audit


def _build_benchmark(nav: Mapping[str, pd.Series]) -> tuple[pd.Series, pd.Series]:
    returns = pd.concat(
        {code: series.pct_change(fill_method=None) for code, series in sorted(nav.items())},
        axis=1,
    ).sort_index()
    member_count = returns.notna().sum(axis=1)
    # A five-member floor prevents one newly available fund from becoming the
    # benchmark for an otherwise missing cross-section.
    benchmark_returns = returns.mean(axis=1, skipna=True).where(member_count >= 5).dropna()
    if benchmark_returns.empty:
        raise PolicyFundReturnError("no benchmark return dates with at least five funds")
    curve = pd.Series(index=benchmark_returns.index, dtype=float)
    curve.iloc[0] = 1.0
    if len(curve) > 1:
        curve.iloc[1:] = (1.0 + benchmark_returns.iloc[1:]).cumprod().to_numpy()
    return curve, member_count


def _return_between(
    curve: pd.Series,
    entry_date: pd.Timestamp,
    exit_date: pd.Timestamp,
) -> float | None:
    try:
        entry_position = curve.index.get_loc(entry_date)
        exit_position = curve.index.get_loc(exit_date)
    except KeyError:
        return None
    start = _finite(curve.iloc[entry_position])
    finish = _finite(curve.iloc[exit_position])
    if start is None or finish is None or start <= 0 or finish <= 0:
        return None
    return finish / start - 1.0


def _build_observations(
    factor_rows: Sequence[Mapping[str, Any]],
    nav: Mapping[str, pd.Series],
    benchmark: pd.Series,
) -> dict[int, list[dict[str, Any]]]:
    output: dict[int, list[dict[str, Any]]] = {horizon: [] for horizon in HORIZONS}
    for row in factor_rows:
        event_date = pd.Timestamp(str(row["event_date"]))
        code = str(row["fund_code"])
        value = float(row["factor_value"])
        for horizon in HORIZONS:
            asset = _forward_window(nav[code], event_date, horizon)
            if asset is None:
                continue
            entry, exit_date, forward = asset
            benchmark_return = _return_between(benchmark, entry, exit_date)
            if benchmark_return is None:
                continue
            output[horizon].append(
                {
                    "factor_name": FACTOR_NAME,
                    "event_date": event_date.strftime("%Y-%m-%d"),
                    "fund_code": code,
                    "factor_value": round(value, 8),
                    "entry_date": entry.strftime("%Y-%m-%d"),
                    "exit_date": exit_date.strftime("%Y-%m-%d"),
                    "forward_return": round(forward, 8),
                    "benchmark_return": round(benchmark_return, 8),
                    "excess_return": round(forward - benchmark_return, 8),
                    "horizon": horizon,
                    "return_basis": RETURN_BASIS,
                    "signal_availability_status": row.get(
                        "signal_availability_status", "retrospective_retrieval_only"
                    ),
                    "research_only": True,
                }
            )
    return output


def _cross_section_results(
    factor_rows: Sequence[Mapping[str, Any]],
    nav: Mapping[str, pd.Series],
    benchmark: pd.Series,
    *,
    min_cross_section: int,
    min_periods: int,
) -> tuple[dict[int, dict[str, Any]], dict[int, list[dict[str, Any]]]]:
    factors = {
        (str(row["event_date"]), str(row["fund_code"])): float(row["factor_value"])
        for row in factor_rows
    }
    dates = sorted({str(row["event_date"]) for row in factor_rows})
    summaries: dict[int, dict[str, Any]] = {}
    periods_by_horizon: dict[int, list[dict[str, Any]]] = {}
    for horizon in HORIZONS:
        periods: list[dict[str, Any]] = []
        invalid: Counter[str] = Counter()
        for date_text in dates:
            event_date = pd.Timestamp(date_text)
            values: list[float] = []
            excess: list[float] = []
            for code, series in sorted(nav.items()):
                asset = _forward_window(series, event_date, horizon)
                if asset is None:
                    continue
                benchmark_return = _return_between(benchmark, asset[0], asset[1])
                if benchmark_return is None:
                    continue
                values.append(factors.get((date_text, code), 0.0))
                excess.append(asset[2] - benchmark_return)
            active_count = sum(abs(value) > 1e-12 for value in values)
            if len(values) < min_cross_section:
                invalid["insufficient_cross_section"] += 1
                periods.append(
                    {
                        "event_date": date_text,
                        "n_cross_section": len(values),
                        "n_active": active_count,
                        "ic": None,
                        "invalid_reason": "insufficient_cross_section",
                    }
                )
                continue
            ic = _spearman(values, excess, min_obs=min_cross_section)
            if ic is None:
                invalid["constant_or_invalid_ic"] += 1
                periods.append(
                    {
                        "event_date": date_text,
                        "n_cross_section": len(values),
                        "n_active": active_count,
                        "ic": None,
                        "invalid_reason": "constant_or_invalid_ic",
                    }
                )
                continue
            periods.append(
                {
                    "event_date": date_text,
                    "n_cross_section": len(values),
                    "n_active": active_count,
                    "ic": round(ic, 8),
                    "invalid_reason": None,
                }
            )
        periods_by_horizon[horizon] = periods
        result = _ic_summary(periods, min_periods, total_periods=len(dates))
        result["n_signal_dates"] = len(dates)
        result["invalid_reason_counts"] = dict(sorted(invalid.items()))
        summaries[horizon] = result
    return summaries, periods_by_horizon


def _independent_dates(
    signal_dates: Sequence[str],
    benchmark: pd.Series,
    horizon: int,
) -> tuple[list[str], dict[str, int]]:
    kept: list[str] = []
    unavailable = 0
    overlap = 0
    last_exit = -1
    for text in sorted(set(signal_dates)):
        event_date = pd.Timestamp(text)
        positions = _forward_positions(benchmark, event_date, horizon)
        if positions is None:
            unavailable += 1
            continue
        entry, exit_position = positions
        if entry <= last_exit:
            overlap += 1
            continue
        kept.append(text)
        last_exit = exit_position
    return kept, {
        "candidate_signal_dates": len(set(signal_dates)),
        "independent_signal_dates": len(kept),
        "unavailable_dates": unavailable,
        "overlap_excluded_dates": overlap,
    }


def _pooled_results(
    observations: Mapping[int, Sequence[Mapping[str, Any]]],
    allowed_dates: Mapping[int, set[str]] | None = None,
) -> dict[int, dict[str, Any]]:
    result: dict[int, dict[str, Any]] = {}
    for horizon in HORIZONS:
        date_filter = None if allowed_dates is None else allowed_dates.get(horizon, set())
        rows = [
            row
            for row in observations[horizon]
            if date_filter is None or str(row["event_date"]) in date_filter
        ]
        factor = [float(row["factor_value"]) for row in rows]
        raw = [float(row["forward_return"]) for row in rows]
        excess = [float(row["excess_return"]) for row in rows]
        result[horizon] = {
            "n_observations": len(rows),
            "raw_return": _return_stats(raw),
            "excess_return": _return_stats(excess),
            "pooled_spearman_raw": _spearman(factor, raw, min_obs=5),
            "pooled_spearman_excess": _spearman(factor, excess, min_obs=5),
        }
    return result


def _direction_conflict_horizons(
    pooled: Mapping[int, Mapping[str, Any]],
    cross_section: Mapping[int, Mapping[str, Any]],
) -> list[str]:
    """Find horizons whose pooled and date-equal-weighted IC signs disagree."""

    conflicts: list[str] = []
    for horizon in HORIZONS:
        pooled_value = _finite(pooled.get(horizon, {}).get("pooled_spearman_excess"))
        cross_value = _finite(cross_section.get(horizon, {}).get("mean_ic"))
        if pooled_value is not None and cross_value is not None and pooled_value * cross_value < 0:
            conflicts.append(str(horizon))
    return conflicts


def _default_output_dir(
    base: Path,
    input_hashes: Mapping[str, Any],
    research_config: Mapping[str, Any] | None = None,
) -> Path:
    manifest_path = base / "manifest.json"
    if not manifest_path.is_file():
        return base
    try:
        prior = json.loads(manifest_path.read_text(encoding="utf-8"))
        inputs = prior.get("inputs") or {}
        prior_hashes = {
            "factor_panel": str((inputs.get("factor_panel") or {}).get("sha256") or ""),
            "nav_files": {
                str(item.get("code")): str(item.get("sha256") or "")
                for item in inputs.get("nav_files") or []
                if isinstance(item, Mapping)
            },
        }
        prior_config = prior.get("research_config") or {}
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyFundReturnError(f"existing fund return manifest is unreadable: {manifest_path}") from exc
    if prior_hashes == dict(input_hashes) and prior_config == dict(research_config or {}):
        return base
    fingerprint = hashlib.sha256(
        _canonical(
            {
                "input_hashes": dict(input_hashes),
                "research_config": dict(research_config or {}),
            }
        ).encode("utf-8")
    ).hexdigest()[:16]
    return base.with_name(f"{base.name}_{fingerprint}")


def _resolve_persisted_nav_paths(
    store_root: Path,
    *,
    dataset_id: str,
    fund_codes: Sequence[str],
    use_persisted: bool,
    offline: bool,
) -> dict[str, Path]:
    """Resolve NAV views only when the factor panel came from that dataset."""

    if not use_persisted:
        return {}
    persisted = latest_view_paths(
        store_root,
        view_type="fund_nav_input",
        logical_prefix="fund.nav.",
        logical_names=[f"fund.nav.{code}" for code in fund_codes],
        dataset_id=dataset_id,
        require_complete=offline,
        require_common_round=True,
    )
    if not persisted:
        if offline:
            raise PolicyFundReturnError("persistent fund NAV input set is missing")
        return {}
    nav_paths = {
        logical_name.rsplit(".", 1)[-1]: path
        for logical_name, path in persisted.items()
        if logical_name.rsplit(".", 1)[-1] in set(fund_codes)
    }
    if set(nav_paths) != set(fund_codes):
        raise PolicyFundReturnError(
            "persisted fund NAV input set is incomplete for the factor universe"
        )
    return nav_paths


def run_research(
    factor_panel_path: Path,
    nav_dir: Path,
    output_dir: Path,
    *,
    nav_paths: Mapping[str, Path] | None = None,
    min_cross_section: int = 8,
    min_periods: int = 12,
) -> dict[str, Any]:
    if not _safe_output_dir(output_dir):
        raise PolicyFundReturnError(
            f"output must be a policy_fund_return_research_* directory under tmp: {output_dir}"
        )
    factor_rows, fund_codes = _load_factor_rows(factor_panel_path)
    nav, nav_audit = load_nav_series(nav_dir, fund_codes, nav_paths=nav_paths)
    benchmark, benchmark_members = _build_benchmark(nav)
    input_hashes = {
        "factor_panel": _sha256(factor_panel_path),
        "nav_files": {code: nav_audit[code]["sha256"] for code in sorted(nav_audit)},
    }
    research_config = {
        "min_cross_section": int(min_cross_section),
        "min_periods": int(min_periods),
    }
    existing_manifest = output_dir / "manifest.json"
    if existing_manifest.is_file():
        try:
            prior = json.loads(existing_manifest.read_text(encoding="utf-8"))
            inputs = prior.get("inputs") or {}
            prior_hashes = {
                "factor_panel": str((inputs.get("factor_panel") or {}).get("sha256") or ""),
                "nav_files": {
                    str(item.get("code")): str(item.get("sha256") or "")
                    for item in inputs.get("nav_files") or []
                    if isinstance(item, Mapping)
                },
            }
        except (OSError, json.JSONDecodeError) as exc:
            raise PolicyFundReturnError(
                f"existing fund return manifest is unreadable: {existing_manifest}"
            ) from exc
        prior_config = prior.get("research_config") or {}
        if prior_hashes != input_hashes or prior_config != research_config:
            raise PolicyFundReturnError(
                "output directory contains a different input lineage or research config; "
                "choose a new output directory"
            )

    observations = _build_observations(factor_rows, nav, benchmark)
    cross_section, periods = _cross_section_results(
        factor_rows,
        nav,
        benchmark,
        min_cross_section=min_cross_section,
        min_periods=min_periods,
    )
    pooled_results = _pooled_results(observations)
    direction_conflicts = _direction_conflict_horizons(pooled_results, cross_section)
    signal_dates = sorted({str(row["event_date"]) for row in factor_rows})
    compatible_dates = [
        text
        for text in signal_dates
        if _forward_window(benchmark, pd.Timestamp(text), max(HORIZONS)) is not None
    ]
    independent: dict[str, Any] = {}
    independent_dates: dict[int, list[str]] = {}
    for horizon in HORIZONS:
        kept, counts = _independent_dates(compatible_dates, benchmark, horizon)
        independent_dates[horizon] = kept
        valid_periods = [
            row for row in periods[horizon] if row["event_date"] in set(kept)
        ]
        independent[str(horizon)] = {
            **counts,
            "ic": _ic_summary(valid_periods, min_periods, total_periods=len(kept)),
        }
    blockers = [
        "legacy_nav_semantics_unproven",
        "historical_fund_membership_not_proven",
        "historical_signal_availability_not_proven",
        "mapping_candidates_not_formally_approved",
        "fund_return_source_not_approved",
        "backtest_credibility_gate_blocked",
    ]
    if any(not result["ic"]["valid"] for result in independent.values()):
        blockers.append("insufficient_independent_event_windows")
    if any(result["sparse_signal"] for result in cross_section.values()):
        blockers.append("sparse_cross_section_signal")
    if direction_conflicts:
        blockers.append("pooled_vs_cross_section_direction_conflict")
    summary: dict[str, Any] = {
        "schema": "policy-fund-return-research-v1",
        "factor_name": FACTOR_NAME,
        "factor_version": VERSION,
        "research_mode": "post_hoc_fund_event_association",
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "inputs": {
            "factor_panel": str(factor_panel_path.resolve()),
            "nav_dir": str(nav_dir.resolve()) if nav_paths is None else None,
            "nav_source": "persistent_store" if nav_paths is not None else "local_directory",
            "nav_view_count": len(nav_paths) if nav_paths is not None else None,
            "nav_column": NAV_COLUMN,
            "return_basis": RETURN_BASIS,
        },
        "research_config": research_config,
        "association_diagnostics": {
            "pooled_vs_cross_section_direction_conflict_horizons": direction_conflicts,
            "pooled_rows_are_not_date_equal_weighted": True,
        },
        "construction_contract": {
            "factor": "persisted fund daily candidate value",
            "entry_rule": "first fund NAV strictly after published event date",
            "benchmark": "equal-weight available current-pool fund nav returns with at least five members",
            "excess_return": "fund forward return minus same entry/exit dynamic benchmark return",
            "ic": "per-event-date cross-sectional Spearman IC on excess returns",
            "no_fill": True,
            "no_legacy_nav_fallback": True,
        },
        "nav_data": {
            "loaded": True,
            "fund_count": len(nav),
            "date_start": min(item["date_start"] for item in nav_audit.values()),
            "date_end": max(item["date_end"] for item in nav_audit.values()),
            "return_basis": RETURN_BASIS,
            "source_approval_status": "not_approved",
            "sidecar_hash_verification": False,
            "per_fund": nav_audit,
            "benchmark_member_min": int(benchmark_members.loc[benchmark.index].min()),
            "benchmark_member_max": int(benchmark_members.loc[benchmark.index].max()),
        },
        "signal_availability": {
            "status_counts": dict(
                sorted(Counter(str(row.get("signal_availability_status", "missing")) for row in factor_rows).items())
            ),
            "historical_signal_availability_proven": False,
        },
        "results": {
            "pooled_event_association": pooled_results,
            "independent_event_association": _pooled_results(observations, independent_dates),
            "cross_section_ic": {str(key): value for key, value in cross_section.items()},
            "independence_audit": independent,
            "cross_section_ic_periods": {
                str(key): value for key, value in periods.items()
            },
            "return_compatible_signal_dates": compatible_dates,
        },
        "formal_status": {
            "candidate_fund_return_computation_complete": True,
            "fund_return_data_loaded": True,
            "formal_fund_validation_run": False,
            "factor_ready": False,
            "factor_registration": False,
            "selection_eligible": False,
            "eligibility_blockers": blockers,
        },
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    observation_path = output_dir / "fund_event_observations.jsonl"
    period_path = output_dir / "fund_cross_section_ic_periods.jsonl"
    summary_path = output_dir / "research_summary.json"
    manifest_path = output_dir / "manifest.json"
    _write_jsonl(observation_path, [row for h in HORIZONS for row in observations[h]])
    _write_jsonl(
        period_path,
        [{"horizon": h, **row} for h in HORIZONS for row in periods[h]],
    )
    _write_json(summary_path, summary)
    manifest = {
        "artifact_type": "policy_fund_return_research_manifest",
        "artifact_version": "r01",
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "factor_registration": False,
        "research_config": research_config,
        "inputs": {
            "factor_panel": {
                "path": str(factor_panel_path.resolve()),
                "bytes": factor_panel_path.stat().st_size,
                "sha256": input_hashes["factor_panel"],
            },
            "nav_files": [
                {
                    "code": code,
                    "path": nav_audit[code]["path"],
                    "bytes": Path(nav_audit[code]["path"]).stat().st_size,
                    "sha256": nav_audit[code]["sha256"],
                }
                for code in sorted(nav_audit)
            ],
        },
        "outputs": {
            name: {
                "path": str(path.resolve()),
                "bytes": path.stat().st_size,
                "sha256": _sha256(path),
            }
            for name, path in {
                "observations": observation_path,
                "periods": period_path,
                "summary": summary_path,
            }.items()
        },
        "summary": summary,
    }
    _write_json(manifest_path, manifest)
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store-root", type=Path, default=DEFAULT_STORE_ROOT)
    parser.add_argument("--factor-panel", type=Path, default=None)
    parser.add_argument("--nav-dir", type=Path, default=DEFAULT_NAV_DIR)
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--dataset-id", default=DEFAULT_POLICY_DATASET_ID)
    parser.add_argument(
        "--offline",
        action="store_true",
        help="require the factor panel and complete NAV input set from the persistent store",
    )
    parser.add_argument("--min-cross-section", type=int, default=8)
    parser.add_argument("--min-periods", type=int, default=12)
    args = parser.parse_args(argv)
    try:
        if args.offline and args.factor_panel is not None:
            raise PolicyFundReturnError(
                "--offline cannot be combined with --factor-panel"
            )
        factor_panel = args.factor_panel
        factor_panel_from_store = factor_panel is None
        if factor_panel is None:
            factor_panel = latest_view_path(
                args.store_root,
                view_type=POLICY_FACTOR_VIEW_TYPE,
                logical_name="policy.fund_applicability.panel",
                dataset_id=args.dataset_id,
            )
            if factor_panel is None:
                if args.offline:
                    raise PolicyFundReturnError(
                        "persistent fund factor panel is missing"
                    )
                factor_panel = DEFAULT_FACTOR_PANEL_FALLBACK
        factor_rows = _read_jsonl(factor_panel)
        fund_codes = sorted({str(row["fund_code"]) for row in factor_rows})
        nav_paths = _resolve_persisted_nav_paths(
            args.store_root,
            dataset_id=args.dataset_id,
            fund_codes=fund_codes,
            use_persisted=factor_panel_from_store,
            offline=args.offline,
        ) or None
        nav_hashes = {
            code: _sha256(path)
            for code, path in sorted((nav_paths or {}).items())
        }
        if nav_paths is None:
            nav_hashes = {
                code: _sha256(args.nav_dir / f"{code}.csv")
                for code in fund_codes
            }
        research_config = {
            "min_cross_section": int(args.min_cross_section),
            "min_periods": int(args.min_periods),
        }
        output_dir = args.output_dir or _default_output_dir(
            DEFAULT_OUTPUT_DIR,
            {
                "factor_panel": _sha256(factor_panel),
                "nav_files": nav_hashes,
            },
            research_config,
        )
        manifest = run_research(
            factor_panel,
            args.nav_dir,
            output_dir,
            nav_paths=nav_paths,
            min_cross_section=args.min_cross_section,
            min_periods=args.min_periods,
        )
    except (OSError, LocalResearchStoreError, PolicyFundReturnError) as exc:
        print(f"policy fund return research blocked: {exc}")
        return 2
    summary = manifest["summary"]
    print(
        "policy fund return research v1: "
        f"observations={sum(summary['results']['pooled_event_association'][h]['n_observations'] for h in HORIZONS)}, "
        f"funds={summary['nav_data']['fund_count']}, output={output_dir}, "
        "return_basis=legacy_nav_unverified_research_only, factor_ready=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
