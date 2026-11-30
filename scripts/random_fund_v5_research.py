#!/usr/bin/env python3
"""Reproducible research-only v5/v5.1 replay on a random local fund sample.

The sample is drawn from the local catalog/NAV intersection.  Files with an
explicit ``unit_nav`` column, or a legacy ``nav`` column whose sidecar
explicitly declares the unit-NAV research basis, and at least 252 valid
observations are eligible.  Results are fund-level statistics; no synthetic
common calendar is created across funds with different histories.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.candidate_t_strategy import (  # noqa: E402
    CANDIDATE_V5_RULE,
    CANDIDATE_V5_STRATEGY_ID,
    CANDIDATE_V51_RULE,
    CANDIDATE_V51_STRATEGY_ID,
    generate_candidate_v5_signals,
    generate_candidate_v51_signals,
)
from core.pure_indicator import (  # noqa: E402
    buy_and_hold_portfolio,
    compute_pure_indicators,
    execute_next_real_nav,
    normalize_unit_nav,
    summarize_nav_quality,
    summarize_periods,
)


DEFAULT_NAV_DIR = ROOT / "data" / "historical" / "nav"
DEFAULT_UNIVERSE_FILE = ROOT / "data" / "historical" / "funds_universe.csv"
DEFAULT_SAMPLE_SIZE = 100
DEFAULT_SEED = 20260824
MIN_OBSERVATIONS = 252
PERFORMANCE_PERIODS: dict[str, tuple[str | None, str | None]] = {
    "full": (None, None),
    "validation": ("2016-01-01", "2020-12-31"),
    "holdout": ("2021-01-01", None),
}
COST_SCENARIOS: dict[str, tuple[float, float]] = {
    "zero_cost": (0.0, 0.0),
    "base_cost": (20.0, 50.0),
    "stress_cost": (40.0, 100.0),
}
LEGACY_UNIT_NAV_RETURN_BASIS = "unit_nav_unadjusted_research_only"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _codes_sha256(codes: list[str]) -> str:
    return hashlib.sha256(",".join(codes).encode("utf-8")).hexdigest()


def _write_json(path: Path, value: Any) -> str:
    payload = (
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


def _write_frame(frame: pd.DataFrame, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, encoding="utf-8-sig")
    return _sha256(path)


def _catalog_codes(universe_file: Path) -> set[str]:
    if not universe_file.is_file():
        raise FileNotFoundError(universe_file)
    catalog = pd.read_csv(universe_file, dtype={"code": str})
    if "code" not in catalog.columns:
        raise ValueError(f"{universe_file}: missing code column")
    return {
        str(code).zfill(6)
        for code in catalog["code"].dropna().astype(str)
        if str(code).strip()
    }


def load_local_unit_nav(path: Path) -> pd.DataFrame:
    """Load one declared unit-NAV lane without adjustment or filling.

    The local catalog contains both current ``unit_nav`` columns and older
    ``nav`` columns.  A legacy column is accepted only when its sidecar
    metadata explicitly declares it as the unit-NAV execution-price lane.
    """

    raw = pd.read_csv(path)
    nav_lane: str
    if "unit_nav" in raw.columns:
        nav_frame = raw[["date", "unit_nav"]]
        nav_lane = "explicit_unit_nav"
    elif "nav" in raw.columns:
        metadata_path = path.with_suffix(".metadata.json")
        if not metadata_path.is_file():
            raise ValueError(f"{path}: legacy nav requires metadata sidecar")
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"{path}: invalid metadata sidecar") from exc
        labels = {}
        for key in ("field_labels", "source_field_labels"):
            value = metadata.get(key)
            if isinstance(value, dict):
                labels.update(value)
        nav_label = str(labels.get("nav", "")).lower()
        if not (
            metadata.get("nav_basis_used") == "nav"
            and metadata.get("return_basis") == LEGACY_UNIT_NAV_RETURN_BASIS
            and metadata.get("research_only") is True
            and metadata.get("production_allowed") is False
            and "unit_nav" in nav_label
        ):
            raise ValueError(f"{path}: legacy nav is not explicitly declared as unit_nav")
        nav_frame = raw[["date", "nav"]].rename(columns={"nav": "unit_nav"})
        nav_lane = "legacy_nav_declared_unit_nav"
    else:
        raise ValueError(f"{path}: missing explicit unit_nav or declared legacy nav")

    # Catalog files may carry other NAV lanes and evidence-only columns beside
    # the selected lane. Select one declared lane before entering the pure
    # indicator contract; never infer or mix bases.
    frame = normalize_unit_nav(
        nav_frame,
        context=f"random_sample:{path.stem}",
    )
    if frame.empty:
        raise ValueError(f"{path}: empty unit NAV frame")
    frame.attrs.update(
        {
            "source_path": str(path),
            "source_sha256": _sha256(path),
            "code": path.stem,
            "research_only": True,
            "gate_unlock": False,
            "production_allowed": False,
            "nav_lane": nav_lane,
        }
    )
    return frame


def select_random_codes(
    *,
    nav_dir: Path,
    universe_file: Path,
    sample_size: int = DEFAULT_SAMPLE_SIZE,
    seed: int = DEFAULT_SEED,
    min_observations: int = MIN_OBSERVATIONS,
) -> tuple[list[str], dict[str, Any]]:
    """Select a deterministic random sample and return its eligibility audit."""

    if sample_size < 1:
        raise ValueError("sample_size must be positive")
    if min_observations < 1:
        raise ValueError("min_observations must be positive")
    catalog_codes = _catalog_codes(universe_file)
    candidates = sorted(
        path.stem
        for path in nav_dir.glob("*.csv")
        if path.stem in catalog_codes
    )
    eligible: list[str] = []
    eligible_lane_counts: Counter[str] = Counter()
    rejection_counts: Counter[str] = Counter()
    for code in candidates:
        try:
            frame = load_local_unit_nav(nav_dir / f"{code}.csv")
            quality = summarize_nav_quality(frame)
        except Exception as exc:
            reason = str(exc).split(":", 1)[0] or "invalid_input"
            rejection_counts[reason] += 1
            continue
        if len(frame) < min_observations:
            rejection_counts["too_few_observations"] += 1
            continue
        if quality.baseline_ready_start is None:
            rejection_counts["no_252_observation_warmup"] += 1
            continue
        eligible.append(code)
        eligible_lane_counts[str(frame.attrs.get("nav_lane", "unknown"))] += 1

    if len(eligible) < sample_size:
        raise ValueError(
            f"eligible local funds {len(eligible)} < requested sample {sample_size}"
        )
    selected = sorted(random.Random(seed).sample(eligible, sample_size))
    selection = {
        "schema": "random_fund_v5_selection/1",
        "seed": seed,
        "sample_size": sample_size,
        "min_observations": min_observations,
        "universe_file": str(universe_file),
        "nav_dir": str(nav_dir),
        "catalog_code_count": len(catalog_codes),
        "catalog_nav_intersection_count": len(candidates),
        "eligible_count": len(eligible),
        "eligible_codes_sha256": _codes_sha256(eligible),
        "eligible_lane_counts": dict(sorted(eligible_lane_counts.items())),
        "selected_codes": selected,
        "selected_codes_sha256": _codes_sha256(selected),
        "rejection_counts": dict(sorted(rejection_counts.items())),
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }
    return selected, selection


def _fund_summary(
    *,
    code: str,
    nav: pd.DataFrame,
    signals: pd.DataFrame,
    benchmark: pd.DataFrame,
    scenario_results: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    base = scenario_results["base_cost"]
    base_metrics = base["metrics"]
    benchmark_metrics = base["buy_and_hold"]["full"]["metrics"]
    latest = signals.iloc[-1]
    return {
        "code": code,
        "row_count": int(len(nav)),
        "coverage_start": nav["date"].iloc[0].strftime("%Y-%m-%d"),
        "coverage_end": nav["date"].iloc[-1].strftime("%Y-%m-%d"),
        "latest_signal_date": pd.Timestamp(latest["date"]).strftime("%Y-%m-%d"),
        "latest_action": str(latest["action"]),
        "latest_signal_score": int(latest["signal_score"]),
        "base_return": base_metrics["total_return"],
        "buy_and_hold_return": benchmark_metrics["total_return"],
        "base_excess_return": (
            base_metrics["total_return"] - benchmark_metrics["total_return"]
        ),
        "base_max_drawdown": base_metrics["max_drawdown"],
        "buy_and_hold_max_drawdown": benchmark_metrics["max_drawdown"],
        "base_trade_count": base_metrics["trade_count"],
        "base_sell_trade_count": base_metrics["sell_trade_count"],
        "base_win_rate": base_metrics["win_rate"],
        "validation_return": base["periods"]["validation"]["metrics"],
        "holdout_return": base["periods"]["holdout"]["metrics"],
        "source_sha256": nav.attrs.get("source_sha256"),
        "nav_lane": nav.attrs.get("nav_lane"),
    }


def _aggregate_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    frame = pd.DataFrame(rows)
    returns = pd.to_numeric(frame["base_return"], errors="coerce")
    benchmark = pd.to_numeric(frame["buy_and_hold_return"], errors="coerce")
    excess = pd.to_numeric(frame["base_excess_return"], errors="coerce")
    drawdown = pd.to_numeric(frame["base_max_drawdown"], errors="coerce")
    benchmark_drawdown = pd.to_numeric(
        frame["buy_and_hold_max_drawdown"], errors="coerce"
    )
    return {
        "fund_count": int(len(frame)),
        "mean_base_return": float(returns.mean()),
        "median_base_return": float(returns.median()),
        "positive_base_return_fraction": float((returns > 0).mean()),
        "mean_buy_and_hold_return": float(benchmark.mean()),
        "median_buy_and_hold_return": float(benchmark.median()),
        "mean_excess_return": float(excess.mean()),
        "median_excess_return": float(excess.median()),
        "outperformed_buy_and_hold_fraction": float((excess > 0).mean()),
        "mean_max_drawdown": float(drawdown.mean()),
        "median_max_drawdown": float(drawdown.median()),
        "mean_buy_and_hold_max_drawdown": float(benchmark_drawdown.mean()),
        "median_buy_and_hold_max_drawdown": float(benchmark_drawdown.median()),
        "fraction_lower_max_drawdown_than_buy_and_hold": float(
            (drawdown > benchmark_drawdown).mean()
        ),
        "mean_max_drawdown_improvement": float(
            (drawdown - benchmark_drawdown).mean()
        ),
        "mean_trade_count": float(frame["base_trade_count"].mean()),
        "median_trade_count": float(frame["base_trade_count"].median()),
        "funds_with_sell_fraction": float((frame["base_sell_trade_count"] > 0).mean()),
        "latest_action_counts": frame["latest_action"].value_counts().to_dict(),
        "aggregation_definition": (
            "cross-sectional fund-level statistics; each fund keeps its own "
            "observed-date history and initial cash"
        ),
    }


def run_research(
    *,
    nav_dir: Path,
    universe_file: Path,
    output_root: Path,
    run_id: str,
    sample_size: int = DEFAULT_SAMPLE_SIZE,
    seed: int = DEFAULT_SEED,
    strategy: str = "v5",
    initial_cash: float = 100_000.0,
) -> dict[str, Any]:
    """Run one supported strategy on a reproducible random local-fund sample."""

    if strategy == "v5":
        strategy_id = CANDIDATE_V5_STRATEGY_ID
        strategy_rule = dict(CANDIDATE_V5_RULE)
        signal_generator = generate_candidate_v5_signals
    elif strategy == "v5.1":
        strategy_id = CANDIDATE_V51_STRATEGY_ID
        strategy_rule = dict(CANDIDATE_V51_RULE)
        signal_generator = generate_candidate_v51_signals
    else:
        raise ValueError("strategy must be 'v5' or 'v5.1'")

    selected, selection = select_random_codes(
        nav_dir=nav_dir,
        universe_file=universe_file,
        sample_size=sample_size,
        seed=seed,
    )
    output_dir = output_root / run_id
    output_dir.mkdir(parents=True, exist_ok=False)
    selection_hash = _write_json(output_dir / "sample_selection.json", selection)
    summary_rows: list[dict[str, Any]] = []
    scenario_aggregates: dict[str, list[dict[str, Any]]] = {
        name: [] for name in COST_SCENARIOS
    }

    for code in selected:
        nav = load_local_unit_nav(nav_dir / f"{code}.csv")
        indicators = compute_pure_indicators(nav)
        signals = signal_generator(indicators)
        benchmark = buy_and_hold_portfolio(nav, initial_cash=initial_cash)
        scenario_results: dict[str, dict[str, Any]] = {}
        for scenario, (buy_bps, sell_bps) in COST_SCENARIOS.items():
            result = execute_next_real_nav(
                nav,
                signals,
                initial_cash=initial_cash,
                buy_cost_bps=buy_bps,
                sell_cost_bps=sell_bps,
            )
            scenario_results[scenario] = {
                "metrics": result["metrics"],
                "periods": summarize_periods(
                    result["portfolio"], result["ledger"], PERFORMANCE_PERIODS
                ),
                "buy_and_hold": summarize_periods(
                    benchmark, [], PERFORMANCE_PERIODS
                ),
                "assumptions": result["assumptions"],
            }
            scenario_aggregates[scenario].append(
                {
                    "return": result["metrics"]["total_return"],
                    "max_drawdown": result["metrics"]["max_drawdown"],
                    "trade_count": result["metrics"]["trade_count"],
                }
            )
        summary_rows.append(
            _fund_summary(
                code=code,
                nav=nav,
                signals=signals,
                benchmark=benchmark,
                scenario_results=scenario_results,
            )
        )

    summary_frame = pd.DataFrame(summary_rows).sort_values("code").reset_index(drop=True)
    summary_hash = _write_frame(summary_frame, output_dir / "fund_summary.csv")
    scenario_stats: dict[str, Any] = {}
    for scenario, values in scenario_aggregates.items():
        value_frame = pd.DataFrame(values)
        scenario_stats[scenario] = {
            "fund_count": len(value_frame),
            "mean_return": float(value_frame["return"].mean()),
            "median_return": float(value_frame["return"].median()),
            "mean_max_drawdown": float(value_frame["max_drawdown"].mean()),
            "median_max_drawdown": float(value_frame["max_drawdown"].median()),
            "mean_trade_count": float(value_frame["trade_count"].mean()),
        }

    report = {
        "schema": f"random_fund_{'v5' if strategy == 'v5' else 'v51'}_research/1",
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "strategy": strategy,
        "strategy_id": strategy_id,
        "strategy_rule": strategy_rule,
        "nav_basis": "unit_nav_unadjusted_research_only",
        "execution_rule": "signal_date_then_first_real_nav_strictly_later",
        "cost_scenarios_bps": {
            name: {"buy": buy, "sell": sell}
            for name, (buy, sell) in COST_SCENARIOS.items()
        },
        "performance_periods": {
            name: {"start": start, "end": end}
            for name, (start, end) in PERFORMANCE_PERIODS.items()
        },
        "sample_selection": selection,
        "sample_selection_sha256": selection_hash,
        "fund_summary_sha256": summary_hash,
        "scenario_stats": scenario_stats,
        "aggregate_base_cost": _aggregate_summary(summary_rows),
        "data_source": {
            "type": "local_historical_nav_catalog_intersection",
            "official_source_approval": False,
            "adjusted_nav_evidence": False,
        },
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }
    report_hash = _write_json(output_dir / "research_report.json", report)
    report["report_sha256"] = report_hash
    _write_json(output_dir / "research_report.with_hash.json", report)
    return report


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nav-dir", type=Path, default=DEFAULT_NAV_DIR)
    parser.add_argument("--universe-file", type=Path, default=DEFAULT_UNIVERSE_FILE)
    parser.add_argument("--output-root", type=Path, default=Path(r"D:\tmp"))
    parser.add_argument("--run-id", default=f"random_fund_v5_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    parser.add_argument("--sample-size", type=int, default=DEFAULT_SAMPLE_SIZE)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--strategy", choices=("v5", "v5.1"), default="v5")
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    report = run_research(
        nav_dir=args.nav_dir,
        universe_file=args.universe_file,
        output_root=args.output_root,
        run_id=args.run_id,
        sample_size=args.sample_size,
        seed=args.seed,
        strategy=args.strategy,
    )
    print(
        json.dumps(
            {
                "run_id": report["run_id"],
                "strategy": report["strategy"],
                "report": str(args.output_root / args.run_id / "research_report.with_hash.json"),
                "sample_size": report["sample_selection"]["sample_size"],
                "eligible_count": report["sample_selection"]["eligible_count"],
                "research_only": report["research_only"],
                "gate_unlock": report["gate_unlock"],
                "production_allowed": report["production_allowed"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
