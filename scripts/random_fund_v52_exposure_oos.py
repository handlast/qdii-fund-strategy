#!/usr/bin/env python3
"""Research-only v5.2 exposure attribution and independent OOS replay.

This module replays the frozen v5.2 core/overlay rules on independent calendar
windows.  Each window gets a fresh account and uses only prior NAV rows for a
252-observation indicator warm-up.  It also compares the overlay with fixed
exposure and per-fund exposure-matched buy-and-hold controls.

The input lane is deliberately the existing explicit ``unit_nav`` research
overlay.  This script does not approve NAV semantics, write formal data, or
change any Gate/production state.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.candidate_t_strategy import (  # noqa: E402
    generate_candidate_v51_signals,
)
from core.pure_indicator import (  # noqa: E402
    compute_pure_indicators,
    execute_next_real_nav,
    normalize_unit_nav,
)
from scripts.random_fund_v5_research import (  # noqa: E402
    COST_SCENARIOS,
    load_local_unit_nav,
)
from scripts.random_fund_v52_overlay_research import (  # noqa: E402
    CORE_EXPOSURE,
    combine_core_overlay,
    fixed_exposure_portfolio,
)


DEFAULT_SELECTION_FILE = Path(
    r"D:\tmp\random_fund_v52_overlay_20260824_overlay1984_sample1000_r01"
) / "sample_selection.json"
DEFAULT_OUTPUT_ROOT = Path(r"D:\tmp")
DEFAULT_WARMUP_OBSERVATIONS = 252
DEFAULT_INITIAL_CASH = 100_000.0

WINDOWS: dict[str, tuple[str, str]] = {
    "2021_2022": ("2021-01-01", "2022-12-31"),
    "2023_2024": ("2023-01-01", "2024-12-31"),
    "2025_2026": ("2025-01-01", "2026-08-20"),
}
FIXED_EXPOSURE_GRID: dict[str, float] = {
    "fixed_50": 0.50,
    "fixed_60": 0.60,
    "fixed_65": 0.65,
    "fixed_70": 0.70,
    "fixed_75": 0.75,
}
TARGET_STRATEGY = "core50_v51_overlay50"
STRATEGIES = tuple(FIXED_EXPOSURE_GRID) + ("v5.1", TARGET_STRATEGY)
MATCHED_STRATEGY = "fixed_matched_target_exposure"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def load_sample_selection(path: Path) -> dict[str, Any]:
    """Load and validate the immutable research-only sample selection."""

    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("research_only") is not True:
        raise ValueError("sample selection must be research_only=true")
    if payload.get("production_allowed") is not False:
        raise ValueError("sample selection must set production_allowed=false")
    codes = payload.get("selected_codes")
    if not isinstance(codes, list) or not codes:
        raise ValueError("sample selection must contain selected_codes")
    normalized = [str(code).zfill(6) for code in codes]
    if len(set(normalized)) != len(normalized):
        raise ValueError("sample selection contains duplicate codes")
    payload["selected_codes"] = normalized
    return payload


def _window_inputs(
    nav: pd.DataFrame,
    *,
    start: str,
    end: str,
    warmup_observations: int,
) -> dict[str, Any] | None:
    """Prepare a reset-window NAV and indicators with a strictly prior warm-up."""

    prices = normalize_unit_nav(nav).reset_index(drop=True)
    start_ts = pd.Timestamp(start).normalize()
    end_ts = pd.Timestamp(end).normalize()
    dates = prices["date"]
    eval_mask = dates.ge(start_ts) & dates.le(end_ts)
    eval_positions = prices.index[eval_mask]
    if len(eval_positions) < 2:
        return None
    eval_start_index = int(eval_positions[0])
    eval_end_index = int(eval_positions[-1])
    warmup_start_index = eval_start_index - warmup_observations
    if warmup_start_index < 0:
        return None

    warmup_nav = prices.iloc[warmup_start_index : eval_end_index + 1].reset_index(
        drop=True
    )
    eval_nav = prices.iloc[eval_start_index : eval_end_index + 1].reset_index(drop=True)
    indicators = compute_pure_indicators(warmup_nav)
    eval_indicators = indicators[
        indicators["date"].ge(eval_nav["date"].iloc[0])
        & indicators["date"].le(eval_nav["date"].iloc[-1])
    ].reset_index(drop=True)
    if eval_indicators.empty:
        return None
    v51_signals = generate_candidate_v51_signals(eval_indicators)
    return {
        "nav": eval_nav,
        "v51_signals": v51_signals,
        "actual_start": eval_nav["date"].iloc[0].strftime("%Y-%m-%d"),
        "actual_end": eval_nav["date"].iloc[-1].strftime("%Y-%m-%d"),
        "warmup_observations": warmup_observations,
    }


def _simulate(
    prepared: dict[str, Any],
    *,
    strategy: str,
    initial_cash: float,
    buy_cost_bps: float,
    sell_cost_bps: float,
) -> dict[str, Any]:
    nav = prepared["nav"]
    if strategy in FIXED_EXPOSURE_GRID:
        return fixed_exposure_portfolio(
            nav,
            initial_cash=initial_cash,
            exposure=FIXED_EXPOSURE_GRID[strategy],
            buy_cost_bps=buy_cost_bps,
        )
    if strategy == "v5.1":
        return execute_next_real_nav(
            nav,
            prepared["v51_signals"],
            initial_cash=initial_cash,
            buy_cost_bps=buy_cost_bps,
            sell_cost_bps=sell_cost_bps,
        )
    if strategy == TARGET_STRATEGY:
        overlay = execute_next_real_nav(
            nav,
            prepared["v51_signals"],
            initial_cash=initial_cash * (1.0 - CORE_EXPOSURE),
            buy_cost_bps=buy_cost_bps,
            sell_cost_bps=sell_cost_bps,
        )
        return combine_core_overlay(
            nav,
            overlay=overlay,
            initial_cash=initial_cash,
            core_exposure=CORE_EXPOSURE,
            buy_cost_bps=buy_cost_bps,
        )
    raise ValueError(f"unsupported strategy: {strategy}")


def exposure_metrics(result: dict[str, Any], *, initial_cash: float) -> dict[str, float]:
    """Describe actual gross and capital exposure from the auditable history."""

    history = result["portfolio"]
    invested = pd.to_numeric(history["shares"], errors="coerce") * pd.to_numeric(
        history["unit_nav"], errors="coerce"
    )
    value = pd.to_numeric(history["portfolio_value"], errors="coerce")
    gross = (invested / value.where(value > 0)).fillna(0.0)
    capital = invested / float(initial_cash)
    return {
        "mean_gross_exposure": float(gross.mean()),
        "median_gross_exposure": float(gross.median()),
        "p05_gross_exposure": float(gross.quantile(0.05)),
        "p95_gross_exposure": float(gross.quantile(0.95)),
        "mean_capital_exposure": float(capital.mean()),
        "invested_day_fraction": float((invested > 1e-12).mean()),
        "gross_exposure_start": float(gross.iloc[0]),
        "gross_exposure_end": float(gross.iloc[-1]),
    }


def _matched_fixed_result(
    nav: pd.DataFrame,
    *,
    target_mean_gross_exposure: float,
    initial_cash: float,
    buy_cost_bps: float,
) -> tuple[float, dict[str, Any]]:
    """Find the fixed initial exposure whose realized mean gross exposure matches."""

    prices = normalize_unit_nav(nav)
    first_price = float(prices["unit_nav"].iloc[0])
    nav_values = prices["unit_nav"].to_numpy(dtype=float)

    def realized_mean(candidate: float) -> float:
        budget = float(initial_cash) * candidate
        notional = budget / (1.0 + buy_cost_bps / 10_000.0)
        shares = notional / first_price
        invested = shares * nav_values
        value = float(initial_cash) - budget + invested
        return float(np.mean(invested / value))

    target = min(1.0, max(0.0, float(target_mean_gross_exposure)))
    low = 0.0
    high = 1.0
    for _ in range(40):
        candidate = (low + high) / 2.0
        realized = realized_mean(candidate)
        if realized < target:
            low = candidate
        else:
            high = candidate
    candidates = []
    for candidate in (low, high):
        realized = realized_mean(candidate)
        result = fixed_exposure_portfolio(
            nav,
            initial_cash=initial_cash,
            exposure=candidate,
            buy_cost_bps=buy_cost_bps,
        )
        candidates.append((abs(realized - target), candidate, result))
    _, exposure, result = min(candidates, key=lambda item: item[0])
    return float(exposure), result


def _result_row(
    *,
    code: str,
    window: str,
    scenario: str,
    strategy: str,
    result: dict[str, Any],
    prepared: dict[str, Any],
    initial_cash: float,
) -> dict[str, Any]:
    metrics = result["metrics"]
    exposure = exposure_metrics(result, initial_cash=initial_cash)
    return {
        "code": code,
        "window": window,
        "scenario": scenario,
        "strategy": strategy,
        "actual_start": prepared["actual_start"],
        "actual_end": prepared["actual_end"],
        "warmup_observations": prepared["warmup_observations"],
        "total_return": float(metrics["total_return"]),
        "max_drawdown": float(metrics["max_drawdown"]),
        "trade_count": int(metrics["trade_count"]),
        "sell_trade_count": int(metrics["sell_trade_count"]),
        "win_rate": metrics["win_rate"],
        **exposure,
    }


def _aggregate(frame: pd.DataFrame) -> dict[str, Any]:
    if frame.empty:
        return {"fund_count": 0}
    numeric = {
        name: pd.to_numeric(frame[name], errors="coerce")
        for name in (
            "total_return",
            "max_drawdown",
            "mean_gross_exposure",
            "mean_capital_exposure",
            "invested_day_fraction",
            "trade_count",
            "sell_trade_count",
        )
    }
    return {
        "fund_count": int(len(frame)),
        "mean_return": float(numeric["total_return"].mean()),
        "median_return": float(numeric["total_return"].median()),
        "positive_return_fraction": float((numeric["total_return"] > 0).mean()),
        "mean_max_drawdown": float(numeric["max_drawdown"].mean()),
        "median_max_drawdown": float(numeric["max_drawdown"].median()),
        "mean_gross_exposure": float(numeric["mean_gross_exposure"].mean()),
        "median_gross_exposure": float(numeric["mean_gross_exposure"].median()),
        "mean_capital_exposure": float(numeric["mean_capital_exposure"].mean()),
        "mean_invested_day_fraction": float(
            numeric["invested_day_fraction"].mean()
        ),
        "mean_trade_count": float(numeric["trade_count"].mean()),
        "mean_sell_trade_count": float(numeric["sell_trade_count"].mean()),
    }


def _paired_summary(rows: list[dict[str, Any]]) -> pd.DataFrame:
    frame = pd.DataFrame(rows)
    if frame.empty:
        return pd.DataFrame(
            columns=[
                "window",
                "scenario",
                "benchmark",
                "fund_count",
                "mean_delta_return",
                "median_delta_return",
                "p25_delta_return",
                "p75_delta_return",
                "positive_delta_fraction",
            ]
        )
    grouped = []
    for (window, scenario, benchmark), group in frame.groupby(
        ["window", "scenario", "benchmark"], sort=True
    ):
        delta = pd.to_numeric(group["delta_return"], errors="coerce")
        grouped.append(
            {
                "window": window,
                "scenario": scenario,
                "benchmark": benchmark,
                "fund_count": int(len(group)),
                "mean_delta_return": float(delta.mean()),
                "median_delta_return": float(delta.median()),
                "p25_delta_return": float(delta.quantile(0.25)),
                "p75_delta_return": float(delta.quantile(0.75)),
                "positive_delta_fraction": float((delta > 0).mean()),
            }
        )
    return pd.DataFrame(grouped)


def _input_manifest(
    codes: list[str], *, nav_dir: Path
) -> tuple[pd.DataFrame, str]:
    rows = []
    for code in codes:
        path = nav_dir / f"{code}.csv"
        if not path.is_file():
            raise FileNotFoundError(path)
        nav = load_local_unit_nav(path)
        rows.append(
            {
                "code": code,
                "path": str(path),
                "source_sha256": nav.attrs.get("source_sha256", _sha256(path)),
                "observation_count": int(len(nav)),
                "first_date": nav["date"].iloc[0].strftime("%Y-%m-%d"),
                "last_date": nav["date"].iloc[-1].strftime("%Y-%m-%d"),
            }
        )
    frame = pd.DataFrame(rows).sort_values("code").reset_index(drop=True)
    payload = "\n".join(
        f"{row.code},{row.source_sha256},{row.observation_count},{row.first_date},{row.last_date}"
        for row in frame.itertuples(index=False)
    ).encode("utf-8")
    return frame, hashlib.sha256(payload).hexdigest()


def run_exposure_oos_research(
    *,
    selection_file: Path,
    output_root: Path,
    run_id: str,
    nav_dir: Path | None = None,
    windows: dict[str, tuple[str, str]] | None = None,
    warmup_observations: int = DEFAULT_WARMUP_OBSERVATIONS,
    initial_cash: float = DEFAULT_INITIAL_CASH,
) -> dict[str, Any]:
    """Run reset-window OOS exposure attribution on a frozen sample."""

    if warmup_observations < 1:
        raise ValueError("warmup_observations must be positive")
    selection = load_sample_selection(selection_file)
    codes = list(selection["selected_codes"])
    selected_nav_dir = nav_dir or Path(str(selection["nav_dir"]))
    selected_windows = WINDOWS if windows is None else windows
    if not selected_windows:
        raise ValueError("at least one evaluation window is required")

    output_dir = output_root / run_id
    output_dir.mkdir(parents=True, exist_ok=False)
    manifest, input_manifest_hash = _input_manifest(codes, nav_dir=selected_nav_dir)
    manifest_hash = _write_frame(manifest, output_dir / "input_manifest.csv")

    rows: list[dict[str, Any]] = []
    paired_rows: list[dict[str, Any]] = []
    coverage_rows: list[dict[str, Any]] = []
    for code in codes:
        nav = load_local_unit_nav(selected_nav_dir / f"{code}.csv")
        for window_name, (start, end) in selected_windows.items():
            prepared = _window_inputs(
                nav,
                start=start,
                end=end,
                warmup_observations=warmup_observations,
            )
            if prepared is None:
                coverage_rows.append(
                    {
                        "code": code,
                        "window": window_name,
                        "status": "insufficient_prior_or_window_observations",
                        "actual_start": None,
                        "actual_end": None,
                    }
                )
                continue
            coverage_rows.append(
                {
                    "code": code,
                    "window": window_name,
                    "status": "eligible",
                    "actual_start": prepared["actual_start"],
                    "actual_end": prepared["actual_end"],
                }
            )
            for scenario, (buy_bps, sell_bps) in COST_SCENARIOS.items():
                result_rows: dict[str, dict[str, Any]] = {}
                for strategy in STRATEGIES:
                    result = _simulate(
                        prepared,
                        strategy=strategy,
                        initial_cash=initial_cash,
                        buy_cost_bps=buy_bps,
                        sell_cost_bps=sell_bps,
                    )
                    row = _result_row(
                        code=code,
                        window=window_name,
                        scenario=scenario,
                        strategy=strategy,
                        result=result,
                        prepared=prepared,
                        initial_cash=initial_cash,
                    )
                    result_rows[strategy] = row
                    rows.append(row)

                target_row = result_rows[TARGET_STRATEGY]
                target_mean_gross_exposure = float(target_row["mean_gross_exposure"])
                matched_exposure, matched = _matched_fixed_result(
                    prepared["nav"],
                    target_mean_gross_exposure=target_mean_gross_exposure,
                    initial_cash=initial_cash,
                    buy_cost_bps=buy_bps,
                )
                matched_row = _result_row(
                    code=code,
                    window=window_name,
                    scenario=scenario,
                    strategy=MATCHED_STRATEGY,
                    result=matched,
                    prepared=prepared,
                    initial_cash=initial_cash,
                )
                matched_row["matched_target_mean_gross_exposure"] = (
                    target_mean_gross_exposure
                )
                matched_row["matched_exposure_parameter"] = matched_exposure
                result_rows[MATCHED_STRATEGY] = matched_row
                rows.append(matched_row)

                target_return = float(target_row["total_return"])
                for benchmark in (*FIXED_EXPOSURE_GRID, MATCHED_STRATEGY):
                    benchmark_row = result_rows[benchmark]
                    paired_rows.append(
                        {
                            "code": code,
                            "window": window_name,
                            "scenario": scenario,
                            "benchmark": benchmark,
                            "target_strategy": TARGET_STRATEGY,
                            "target_return": target_return,
                            "benchmark_return": float(benchmark_row["total_return"]),
                            "delta_return": target_return
                            - float(benchmark_row["total_return"]),
                            "target_mean_gross_exposure": float(
                                target_row["mean_gross_exposure"]
                            ),
                            "benchmark_mean_gross_exposure": float(
                                benchmark_row["mean_gross_exposure"]
                            ),
                        }
                    )

    fund_frame = pd.DataFrame(rows).sort_values(
        ["window", "scenario", "strategy", "code"]
    )
    fund_hash = _write_frame(fund_frame, output_dir / "fund_window_summary.csv")
    coverage_frame = pd.DataFrame(coverage_rows).sort_values(["window", "code"])
    coverage_hash = _write_frame(coverage_frame, output_dir / "window_coverage.csv")
    paired_frame = _paired_summary(paired_rows)
    paired_hash = _write_frame(paired_frame, output_dir / "paired_summary.csv")

    strategy_rows: list[dict[str, Any]] = []
    if not fund_frame.empty:
        for (window, scenario, strategy), group in fund_frame.groupby(
            ["window", "scenario", "strategy"], sort=True
        ):
            strategy_rows.append(
                {
                    "window": window,
                    "scenario": scenario,
                    "strategy": strategy,
                    **_aggregate(group),
                }
            )
    strategy_frame = pd.DataFrame(strategy_rows)
    strategy_hash = _write_frame(
        strategy_frame, output_dir / "strategy_window_summary.csv"
    )

    coverage_summary: dict[str, Any] = {}
    for window in selected_windows:
        window_frame = coverage_frame[coverage_frame["window"] == window]
        coverage_summary[window] = {
            "eligible_count": int((window_frame["status"] == "eligible").sum()),
            "skipped_count": int(
                (window_frame["status"] != "eligible").sum()
            ),
        }
    report = {
        "schema": "random_fund_v52_exposure_oos_research/1",
        "run_id": run_id,
        "sample_selection_file": str(selection_file),
        "sample_selection_sha256": _sha256(selection_file),
        "selected_codes_sha256": selection.get("selected_codes_sha256"),
        "sample_size": len(codes),
        "nav_dir": str(selected_nav_dir),
        "input_manifest_sha256": input_manifest_hash,
        "input_manifest_file_sha256": manifest_hash,
        "window_coverage": coverage_summary,
        "windows": {
            name: {"start": start, "end": end}
            for name, (start, end) in selected_windows.items()
        },
        "warmup_observations": warmup_observations,
        "initial_cash": initial_cash,
        "strategies": list(STRATEGIES) + [MATCHED_STRATEGY],
        "target_strategy": TARGET_STRATEGY,
        "fixed_exposure_grid": FIXED_EXPOSURE_GRID,
        "cost_scenarios_bps": {
            name: {"buy": buy, "sell": sell}
            for name, (buy, sell) in COST_SCENARIOS.items()
        },
        "execution_rule": "signal_date_then_first_real_nav_strictly_later",
        "window_accounting": "fresh_initial_cash_per_window; no_position_carry_in",
        "warmup_rule": (
            f"{warmup_observations}_prior_observed_NAV_rows; "
            "no_calendar_fill_or_forward_fill"
        ),
        "matched_control_rule": "per_fund_target_mean_gross_exposure_fixed_buy_and_hold",
        "fund_window_summary_sha256": fund_hash,
        "window_coverage_sha256": coverage_hash,
        "paired_summary_sha256": paired_hash,
        "strategy_window_summary_sha256": strategy_hash,
        "research_only": True,
        "gate_unlock": False,
        "shadow_allowed": False,
        "production_allowed": False,
        "adjusted_nav_evidence": False,
    }
    report_hash = _write_json(output_dir / "research_report.json", report)
    report["report_sha256"] = report_hash
    _write_json(output_dir / "research_report.with_hash.json", report)
    return report


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection-file", type=Path, default=DEFAULT_SELECTION_FILE)
    parser.add_argument("--nav-dir", type=Path, default=None)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--warmup-observations", type=int, default=DEFAULT_WARMUP_OBSERVATIONS)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    report = run_exposure_oos_research(
        selection_file=args.selection_file,
        nav_dir=args.nav_dir,
        output_root=args.output_root,
        run_id=args.run_id,
        warmup_observations=args.warmup_observations,
    )
    print(
        json.dumps(
            {
                "run_id": report["run_id"],
                "report": str(args.output_root / args.run_id / "research_report.with_hash.json"),
                "sample_size": report["sample_size"],
                "window_coverage": report["window_coverage"],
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
