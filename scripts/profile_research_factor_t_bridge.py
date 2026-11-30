"""Profile the research-only factor-to-T bridge without changing its contract.

This utility is intentionally separate from the bridge implementation.  It
profiles a deterministic, sorted subset by default so a bottleneck can be
located without starting another unbounded full-cohort run.  All artifacts are
written below ``D:\\tmp`` and are profiling evidence, never research results or
Gate evidence.
"""

from __future__ import annotations

import argparse
import cProfile
import io
import json
import pstats
import sys
import time
from pathlib import Path
from typing import Mapping, Sequence

import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts import research_factor_t_bridge as bridge


DEFAULT_OUT_DIR = Path("D:/tmp/research_factor_t_bridge/profile")
DEFAULT_MAX_FUNDS = 5
DEFAULT_MAX_DATES = 1_200
DEFAULT_TOP_FUNCTIONS = 30
DEFAULT_PROFILE_FOLD_ID = "oos_01"
DEFAULT_BENCHMARK_FUNDS = 5
DEFAULT_BENCHMARK_DATES = 1_200


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Profile the research-only NAV factor-to-T bridge"
    )
    parser.add_argument(
        "--max-funds",
        type=int,
        default=DEFAULT_MAX_FUNDS,
        help="profiling sample size; 0 uses every eligible fund (not an acceptance setting)",
    )
    parser.add_argument(
        "--top",
        type=int,
        default=DEFAULT_TOP_FUNCTIONS,
        help="number of cumulative cProfile rows to include in the report",
    )
    parser.add_argument(
        "--max-dates",
        type=int,
        default=DEFAULT_MAX_DATES,
        help="maximum profiling dates when --start is omitted; 0 uses the full date axis",
    )
    parser.add_argument(
        "--profile-full-run",
        action="store_true",
        help="profile every walk-forward fold; default profiles one OOS fold only",
    )
    parser.add_argument(
        "--benchmark",
        "--bounded-benchmark",
        dest="benchmark",
        action="store_true",
        help="run the fixed 5-fund, recent 1,200-date benchmark without cProfile",
    )
    parser.add_argument(
        "--fold-id",
        default=DEFAULT_PROFILE_FOLD_ID,
        help="single-fold mode fold to profile (default: oos_01)",
    )
    parser.add_argument(
        "--profile-code",
        default=None,
        help="single-fold mode fund code; default is the first sorted sample code",
    )
    parser.add_argument("--start", default=None, help="optional profiling start date")
    parser.add_argument("--end", default=None, help="optional profiling end date")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--manifest", type=Path, default=bridge.DEFAULT_MANIFEST_PATH)
    parser.add_argument("--nav-dir", type=Path, default=bridge.DEFAULT_NAV_DIR)
    parser.add_argument(
        "--cohort",
        type=Path,
        default=None,
        help="explicit READY_FOR_RESEARCH cohort used by the bounded diagnostic",
    )
    parser.add_argument(
        "--funds-universe",
        type=Path,
        default=bridge.DEFAULT_FUNDS_UNIVERSE_PATH,
    )
    args = parser.parse_args(argv)
    if args.max_funds < 0:
        parser.error("--max-funds must be zero or a positive integer")
    if args.top <= 0:
        parser.error("--top must be a positive integer")
    if args.max_dates < 0:
        parser.error("--max-dates must be zero or a positive integer")
    return args


def select_profile_codes(
    eligible_codes: Sequence[object],
    *,
    max_funds: int,
) -> tuple[list[str], bool]:
    """Return a deterministic sample and whether it is smaller than available."""

    codes = sorted({str(code) for code in eligible_codes})
    if max_funds == 0:
        return codes, False
    selected = codes[:max_funds]
    return selected, len(selected) < len(codes)


def select_profile_fold(
    folds: Sequence[bridge.WalkForwardFold],
    *,
    fold_id: str,
) -> bridge.WalkForwardFold:
    """Select one requested fold for the bounded profiling path."""

    requested = str(fold_id).strip()
    for fold in folds:
        if fold.fold_id == requested:
            return fold
    available = ", ".join(fold.fold_id for fold in folds) or "none"
    raise ValueError(f"profile fold {requested!r} is unavailable; available folds: {available}")


def select_profile_code(
    codes: Sequence[str],
    *,
    profile_code: str | None,
) -> str:
    """Select one deterministic fund for the bounded profiling path."""

    available = sorted(str(code) for code in codes)
    if not available:
        raise ValueError("profile sample contains no fund codes")
    if profile_code is None or not str(profile_code).strip():
        return available[0]
    requested = str(profile_code).strip()
    if requested.isdigit():
        requested = requested.zfill(6)
    if requested not in available:
        raise ValueError(
            f"profile code {requested!r} is unavailable; available codes: {', '.join(available)}"
        )
    return requested


def _assert_tmp_output(path: Path) -> Path:
    resolved = path.resolve()
    tmp_root = Path("D:/tmp").resolve()
    try:
        resolved.relative_to(tmp_root)
    except ValueError as exc:
        raise ValueError(f"profile output must remain under {tmp_root}") from exc
    return resolved


def _load_profile_nav(
    codes: Sequence[str],
    *,
    nav_dir: Path,
) -> dict[str, object]:
    if nav_dir.resolve() == bridge.DEFAULT_NAV_DIR.resolve():
        return bridge._load_nav_inputs(codes, bridge.DEFAULT_RETURN_BASIS)
    return bridge._load_nav_inputs(
        codes,
        bridge.DEFAULT_RETURN_BASIS,
        nav_dir=nav_dir,
    )


def _timed(action):
    started = time.perf_counter()
    value = action()
    return value, time.perf_counter() - started


def _timed_stage(
    stage_seconds: dict[str, float],
    name: str,
    action,
):
    value, elapsed = _timed(action)
    stage_seconds[name] = elapsed
    return value


def effective_date_range(
    dates: Sequence[object],
    *,
    start: object | None,
    end: object | None,
    max_dates: int,
) -> tuple[str | None, str | None]:
    """Bound only the profiler's default window, never a formal backtest."""

    clean = sorted(pd.Timestamp(value).normalize() for value in dates)
    if not clean:
        raise ValueError("cannot select a profiling window from empty NAV dates")
    start_ts = pd.Timestamp(start).normalize() if start is not None else None
    end_ts = pd.Timestamp(end).normalize() if end is not None else clean[-1]
    if start_ts is not None:
        selected_start = start_ts
    else:
        available = [value for value in clean if value <= end_ts]
        if max_dates and len(available) > max_dates:
            selected_start = available[-max_dates]
        else:
            selected_start = available[0] if available else clean[0]
    return selected_start.strftime("%Y-%m-%d"), end_ts.strftime("%Y-%m-%d")


def _profile_text(profiler: cProfile.Profile, top: int) -> str:
    stream = io.StringIO()
    stats = pstats.Stats(profiler, stream=stream)
    stats.strip_dirs().sort_stats("cumulative").print_stats(top)
    return stream.getvalue()


def _benchmark_executor(*args, **kwargs):
    """Keep the bounded benchmark focused on factor research stages."""

    return []


def _run_bounded_benchmark(
    nav_data: Mapping[str, object],
    *,
    config: bridge.BridgeConfig,
    start: str,
    end: str,
    cohort: Mapping[str, object],
    metadata_by_code: Mapping[str, object],
) -> tuple[dict[str, object], float]:
    """Run every bounded fold without cProfile or production execution I/O."""

    started = time.perf_counter()
    result = bridge.run_research(
        nav_data,
        config=config,
        start=start,
        end=end,
        enforce_cohort=False,
        cohort=cohort,
        metadata_by_code=metadata_by_code,
        executor=_benchmark_executor,
    )
    return result, time.perf_counter() - started


def _boundary_flags() -> dict[str, object]:
    return {
        "research_only": True,
        "profile_only": True,
        "gate_unlock": False,
        "shadow_allowed": False,
        "optimization_allowed": False,
        "production_allowed": False,
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
    }


def write_profile_report(report: Mapping[str, object], out_dir: Path) -> Path:
    output_dir = _assert_tmp_output(out_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "profile_summary.json"
    path.write_text(
        json.dumps(dict(report), ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return path


def _profile_single_fold(
    nav_data: Mapping[str, object],
    *,
    fold: bridge.WalkForwardFold,
    code: str,
    config: bridge.BridgeConfig,
) -> tuple[dict[str, object], cProfile.Profile]:
    """Profile one fold's expensive stages and one representative execution.

    This intentionally does not call ``run_research``.  The full bridge
    multiplies the same work by folds, cost scenarios, funds, and strategies;
    one representative path is enough to identify the first bottleneck.
    """

    stage_seconds: dict[str, float] = {}
    profiler = cProfile.Profile()
    started = time.perf_counter()
    execution_results: list[object] = []
    observations = pd.DataFrame()
    model = None

    profiler.enable()
    try:
        observations = _timed_stage(
            stage_seconds,
            "build_training_observations",
            lambda: bridge.build_training_observations(
                nav_data,
                fold.train_dates,
                fold.train_end_exclusive,
                forward_days=config.forward_days,
            ),
        )
        model = _timed_stage(
            stage_seconds,
            "fit_factor_model",
            lambda: bridge.fit_factor_model(
                observations,
                train_start=fold.train_start,
                train_end_exclusive=fold.train_end_exclusive,
                top_k_factors=config.top_k_factors,
                min_ic_dates=config.min_ic_dates,
                min_cross_section=config.min_cross_section,
            ),
        )
        if model is not None:
            factor_scores = _timed_stage(
                stage_seconds,
                "build_factor_t_scores",
                lambda: bridge.build_factor_t_scores(
                    nav_data,
                    fold.test_dates,
                    model,
                ),
            )
            _timed_stage(
                stage_seconds,
                "build_momentum_t_scores",
                lambda: bridge.build_momentum_t_scores(
                    nav_data,
                    fold.train_dates,
                    fold.test_dates,
                ),
            )
            execution_results = _timed_stage(
                stage_seconds,
                "run_t_single_fund_factor_base_cost",
                lambda: bridge._run_t(
                    code,
                    fold,
                    factor_scores,
                    initial_cash=config.initial_cash,
                    base_buy_amount=config.base_buy_amount,
                    t_buy_score=config.t_buy_score,
                    t_sell_score=config.t_sell_score,
                    cost_bps=config.cost_bps,
                    return_basis=config.return_basis,
                    executor=bridge.run_t_trading,
                    nav_data=nav_data,
                ),
            )
    finally:
        profiler.disable()

    fold_seconds = time.perf_counter() - started
    trade_count = sum(
        len(getattr(day, "trades", ()))
        for day in execution_results
    )
    details: dict[str, object] = {
        "fold_id": fold.fold_id,
        "fold_holdout": fold.holdout,
        "profiled_code": code,
        "strategy": "factor_t",
        "cost_scenario": "base",
        "cost_bps": float(config.cost_bps),
        "model_status": "OK" if model is not None else "NO_VALID_FACTORS",
        "training_observation_count": len(observations),
        "selected_factors": sorted(model.weights) if model is not None else [],
        "execution_day_count": len(execution_results),
        "execution_trade_count": trade_count,
        "stage_seconds": {
            name: round(elapsed, 6) for name, elapsed in stage_seconds.items()
        },
        "fold_seconds": round(fold_seconds, 6),
    }
    return details, profiler


def run_profile(args: argparse.Namespace) -> dict[str, object]:
    diagnostic, diagnostic_seconds = _timed(
        lambda: bridge.collect_cohort_diagnostic(
            manifest_path=args.manifest,
            nav_dir=args.nav_dir,
            funds_universe_path=args.funds_universe,
            cohort_path=args.cohort,
            required_size=bridge.MIN_COHORT_SIZE,
            minimum_history_years=bridge.BridgeConfig().minimum_history_years,
            minimum_observations=bridge.MIN_COHORT_OBSERVATIONS,
            research_only=True,
        )
    )
    if diagnostic.get("status") != "READY_FOR_RESEARCH":
        raise RuntimeError(
            f"research cohort is not ready for profiling: {diagnostic.get('status')}"
        )

    benchmark_mode = bool(args.benchmark)
    max_funds = DEFAULT_BENCHMARK_FUNDS if benchmark_mode else args.max_funds
    codes, sampled = select_profile_codes(
        diagnostic.get("eligible_codes", []),
        max_funds=max_funds,
    )
    if not codes:
        raise RuntimeError("research cohort contains no eligible fund codes")
    if benchmark_mode and len(codes) != DEFAULT_BENCHMARK_FUNDS:
        raise RuntimeError(
            f"bounded benchmark requires {DEFAULT_BENCHMARK_FUNDS} eligible funds; "
            f"loaded {len(codes)}"
        )

    nav_data, load_seconds = _timed(
        lambda: _load_profile_nav(codes, nav_dir=args.nav_dir)
    )
    if len(nav_data) != len(codes):
        raise RuntimeError(
            f"profile NAV load incomplete: requested={len(codes)} loaded={len(nav_data)}"
        )

    normalized, normalize_seconds = _timed(
        lambda: bridge.normalize_nav_data(nav_data)
    )
    dates = sorted({date for nav in normalized.values() for date in nav.index})
    effective_start, effective_end = effective_date_range(
        dates,
        start=None if benchmark_mode else args.start,
        end=None if benchmark_mode else args.end,
        max_dates=DEFAULT_BENCHMARK_DATES if benchmark_mode else args.max_dates,
    )
    window_dates = [
        date
        for date in dates
        if pd.Timestamp(effective_start) <= date <= pd.Timestamp(effective_end)
    ]
    config = bridge.BridgeConfig()
    folds, fold_plan_seconds = _timed(
        lambda: bridge.build_walk_forward_folds(window_dates, config)
    )
    metadata_by_code = diagnostic.get("source_metadata_by_code")
    if not isinstance(metadata_by_code, Mapping):
        metadata_by_code = {}

    if benchmark_mode:
        result, wall_seconds = _run_bounded_benchmark(
            nav_data,
            config=config,
            start=effective_start,
            end=effective_end,
            cohort=diagnostic,
            metadata_by_code=metadata_by_code,
        )
        output_dir = _assert_tmp_output(args.out_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        report: dict[str, object] = {
            "tool": "profile_research_factor_t_bridge",
            "status": "BENCHMARK_COMPLETED",
            "run_status": result.get("status"),
            "profile_mode": "bounded_benchmark",
            "profile_scope": {
                "fold_id": "all_bounded_folds",
                "code": None,
                "strategy": "factor_pipeline_only",
                "cost_scenario": None,
            },
            "profile_sample": {
                "available_eligible_count": diagnostic.get("eligible_count"),
                "profiled_fund_count": len(codes),
                "profiled_codes": codes,
                "sampled_subset": sampled,
                "acceptance_run": False,
                "fixed_fund_count": DEFAULT_BENCHMARK_FUNDS,
                "fixed_max_dates": DEFAULT_BENCHMARK_DATES,
            },
            "diagnostic_seconds": round(diagnostic_seconds, 6),
            "load_seconds": round(load_seconds, 6),
            "normalize_seconds": round(normalize_seconds, 6),
            "fold_plan_seconds": round(fold_plan_seconds, 6),
            "manifest_seconds": None,
            "run_seconds": round(wall_seconds, 6),
            "wall_time_seconds": round(wall_seconds, 6),
            "stage_seconds": {"run_research": round(wall_seconds, 6)},
            "slowest_stage": "run_research",
            "single_fold_details": {},
            "date_count": len(dates),
            "profiling_date_count": len(window_dates),
            "date_range": {"start": effective_start, "end": effective_end},
            "oos_windows": sum(not fold.holdout for fold in folds),
            "holdout_windows": sum(fold.holdout for fold in folds),
            "comparison_rows": len(result.get("comparisons", [])),
            "result_hash": bridge.build_result_hash(result),
            "profile_path": None,
            "top_cumulative": "",
            "next_step": "compare wall_time_seconds and result_hash with the unchanged-input baseline",
        }
        report.update(_boundary_flags())
        write_profile_report(report, args.out_dir)
        return report

    _, manifest_seconds = _timed(
        lambda: bridge.build_manifest(
            nav_data,
            config=config,
            start=effective_start,
            end=effective_end,
            cohort=diagnostic,
            metadata_by_code=metadata_by_code,
        )
    )

    if args.profile_full_run:
        profile_mode = "full_run"
        profiler = cProfile.Profile()
        started = time.perf_counter()
        profiler.enable()
        try:
            result = bridge.run_research(
                nav_data,
                config=config,
                start=effective_start,
                end=effective_end,
                # A bounded profiler sample is not a cohort acceptance run.
                enforce_cohort=False,
                cohort=diagnostic,
                metadata_by_code=metadata_by_code,
            )
        finally:
            profiler.disable()
        run_seconds = time.perf_counter() - started
        stage_seconds = {"run_research": round(run_seconds, 6)}
        single_fold_details: dict[str, object] = {}
        profiled_fold_id = None
        profiled_code = None
    else:
        profile_mode = "single_fold"
        profiled_fold = select_profile_fold(folds, fold_id=args.fold_id)
        profiled_code = select_profile_code(
            codes,
            profile_code=args.profile_code,
        )
        single_fold_details, profiler = _profile_single_fold(
            nav_data,
            fold=profiled_fold,
            code=profiled_code,
            config=config,
        )
        run_seconds = float(single_fold_details["fold_seconds"])
        stage_seconds = dict(single_fold_details["stage_seconds"])
        result = {
            "status": "SINGLE_FOLD_PROFILE_COMPLETED",
            "comparisons": [],
        }
        profiled_fold_id = profiled_fold.fold_id

    output_dir = _assert_tmp_output(args.out_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    profile_path = output_dir / "bridge.prof"
    profiler.dump_stats(str(profile_path))
    top_text = _profile_text(profiler, args.top)
    slowest_stage = (
        max(stage_seconds, key=stage_seconds.get) if stage_seconds else None
    )

    report: dict[str, object] = {
        "tool": "profile_research_factor_t_bridge",
        "status": "PROFILE_COMPLETED",
        "run_status": result.get("status"),
        "profile_mode": profile_mode,
        "profile_scope": {
            "fold_id": profiled_fold_id,
            "code": profiled_code,
            "strategy": single_fold_details.get("strategy") if single_fold_details else None,
            "cost_scenario": (
                single_fold_details.get("cost_scenario") if single_fold_details else None
            ),
        },
        "profile_sample": {
            "available_eligible_count": diagnostic.get("eligible_count"),
            "profiled_fund_count": len(codes),
            "profiled_codes": codes,
            "sampled_subset": sampled,
            "acceptance_run": False,
        },
        "diagnostic_seconds": round(diagnostic_seconds, 6),
        "load_seconds": round(load_seconds, 6),
        "normalize_seconds": round(normalize_seconds, 6),
        "fold_plan_seconds": round(fold_plan_seconds, 6),
        "manifest_seconds": round(manifest_seconds, 6),
        "run_seconds": round(run_seconds, 6),
        "stage_seconds": stage_seconds,
        "slowest_stage": slowest_stage,
        "single_fold_details": single_fold_details,
        "date_count": len(dates),
        "profiling_date_count": len(window_dates),
        "date_range": {"start": effective_start, "end": effective_end},
        "oos_windows": sum(not fold.holdout for fold in folds),
        "holdout_windows": sum(fold.holdout for fold in folds),
        "comparison_rows": len(result.get("comparisons", [])),
        "profile_path": str(profile_path),
        "top_cumulative": top_text,
        "next_step": (
            "inspect stage_seconds and top_cumulative before changing strategy code"
            if profile_mode == "single_fold"
            else "inspect top_cumulative and bridge.prof before changing strategy code"
        ),
    }
    report.update(_boundary_flags())
    write_profile_report(report, args.out_dir)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        report = run_profile(args)
    except (OSError, RuntimeError, ValueError) as exc:
        print(json.dumps({**_boundary_flags(), "status": "PROFILE_FAILED", "error": str(exc)}))
        return 2
    print(
        json.dumps(
            {
                **_boundary_flags(),
                "status": report["status"],
                "run_status": report["run_status"],
                "profile_mode": report["profile_mode"],
                "profile_scope": report["profile_scope"],
                "profiled_fund_count": report["profile_sample"]["profiled_fund_count"],
                "run_seconds": report["run_seconds"],
                "slowest_stage": report["slowest_stage"],
                "profile_path": report["profile_path"],
                "summary_path": str(_assert_tmp_output(args.out_dir) / "profile_summary.json"),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
