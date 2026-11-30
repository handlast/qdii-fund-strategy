#!/usr/bin/env python3
"""Research-only signal-hold strategy matrix for local fund NAVs.

The matrix tests the next step after the v5/v5.1 diagnostics:

* buy-and-hold and fixed-exposure controls;
* v5/v5.1 signal-hold entries and exits;
* full-allocation signal-hold variants;
* 50% core buy-and-hold plus a v5.1 tactical sleeve;
* an as-of NAV-factor entry confirmation and an exploratory exit
  confirmation variant.

The factor model is fit separately for each calendar window from prior NAV
observations only.  It is used to confirm entry/exit signals, never to invent
future prices or to alter the production factor registry.  Outputs default to
``D:\\tmp`` and the script never writes ``data/**`` or ``results/**``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.candidate_t_strategy import (  # noqa: E402
    CANDIDATE_V5_REENTRY_COOLDOWN,
    CANDIDATE_V5_RULE,
    CANDIDATE_V51_RULE,
    CANDIDATE_V5_STRATEGY_ID,
    CANDIDATE_V51_STRATEGY_ID,
    generate_candidate_v5_signals,
    generate_candidate_v51_signals,
)
from core.pure_indicator import (  # noqa: E402
    buy_and_hold_portfolio,
    compute_pure_indicators,
    execute_next_real_nav,
    normalize_unit_nav,
)
from scripts.random_fund_v5_research import (  # noqa: E402
    COST_SCENARIOS,
    load_local_unit_nav,
)
from scripts.random_fund_v52_exposure_oos import (  # noqa: E402
    _matched_fixed_result,
)
from scripts.random_fund_v52_overlay_research import (  # noqa: E402
    CORE_EXPOSURE,
    combine_core_overlay,
    fixed_exposure_portfolio,
)
from scripts.research_factor_t_bridge import (  # noqa: E402
    FactorSnapshotCache,
    build_factor_t_scores,
    build_training_observations,
    fit_factor_model,
)


DEFAULT_SELECTION_FILE = Path(
    r"D:\tmp\random_fund_v52_overlay_20260824_overlay1984_sample1000_r01"
) / "sample_selection.json"
DEFAULT_NAV_DIR = ROOT / "data" / "historical" / "nav"
DEFAULT_OUTPUT_ROOT = Path(r"D:\tmp")
DEFAULT_WARMUP_OBSERVATIONS = 252
DEFAULT_INITIAL_CASH = 100_000.0
DEFAULT_FACTOR_BUY_MAX = 35.0
DEFAULT_FACTOR_SELL_MIN = 65.0
DEFAULT_FACTOR_TRAIN_STEP_DAYS = 42

# Each evaluation window has a frozen two-year training period immediately
# before it.  The 2025--2026 window is still an OOS window; the 2026 tail is
# descriptive because the input ends in 2026-08-20.
WINDOWS: dict[str, dict[str, str]] = {
    "2021_2022": {
        "train_start": "2018-01-01",
        "eval_start": "2021-01-01",
        "eval_end": "2022-12-31",
    },
    "2023_2024": {
        "train_start": "2020-01-01",
        "eval_start": "2023-01-01",
        "eval_end": "2024-12-31",
    },
    "2025_2026": {
        "train_start": "2022-01-01",
        "eval_start": "2025-01-01",
        "eval_end": "2026-08-20",
    },
}

FIXED_EXPOSURES = {"fixed_50": 0.50, "fixed_75": 0.75}
SIGNAL_STRATEGIES = (
    "v5",
    "v5.1",
    "v5.1_all_in",
    "core50_v51_overlay",
    "core50_v51_overlay_all_in",
    "v5.1_factor_entry",
    "v5.1_factor_entry_all_in",
    "v5.1_factor_entry_exit_all_in",
    "core50_v51_factor_overlay_all_in",
)
ALL_STRATEGIES = ("buy_and_hold", *FIXED_EXPOSURES, *SIGNAL_STRATEGIES)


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
    payload["selected_codes"] = sorted(normalized)
    return payload


def _prepare_window(
    nav: pd.DataFrame,
    *,
    eval_start: str,
    eval_end: str,
    warmup_observations: int,
) -> dict[str, Any] | None:
    """Prepare a reset-window NAV and both technical signal families."""

    prices = normalize_unit_nav(nav).reset_index(drop=True)
    start_ts = pd.Timestamp(eval_start).normalize()
    end_ts = pd.Timestamp(eval_end).normalize()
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
    eval_nav = prices.iloc[eval_start_index : eval_end_index + 1].reset_index(
        drop=True
    )
    indicators = compute_pure_indicators(warmup_nav)
    eval_indicators = indicators[
        indicators["date"].ge(eval_nav["date"].iloc[0])
        & indicators["date"].le(eval_nav["date"].iloc[-1])
    ].reset_index(drop=True)
    if eval_indicators.empty:
        return None
    return {
        "nav": eval_nav,
        "v5_signals": generate_candidate_v5_signals(eval_indicators),
        "v51_signals": generate_candidate_v51_signals(eval_indicators),
        "actual_start": eval_nav["date"].iloc[0].strftime("%Y-%m-%d"),
        "actual_end": eval_nav["date"].iloc[-1].strftime("%Y-%m-%d"),
        "warmup_observations": warmup_observations,
    }


def _with_all_in_buy_budget(signals: pd.DataFrame) -> pd.DataFrame:
    out = signals.copy()
    out.loc[out["action"].eq("buy"), "trade_fraction"] = 1.0
    out.attrs.update(signals.attrs)
    out.attrs["allocation_variant"] = "all_in_on_entry"
    return out


def _factor_score(
    factor_scores: Mapping[str, float],
    date_value: object,
) -> float | None:
    try:
        value = factor_scores.get(str(pd.Timestamp(date_value).strftime("%Y-%m-%d")))
    except (TypeError, ValueError):
        return None
    try:
        score = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return score if np.isfinite(score) and 0.0 <= score <= 100.0 else None


def apply_factor_confirmation(
    signals: pd.DataFrame,
    factor_scores: Mapping[str, Mapping[str, float]],
    *,
    factor_buy_max: float = DEFAULT_FACTOR_BUY_MAX,
    factor_sell_min: float = DEFAULT_FACTOR_SELL_MIN,
    confirm_exits: bool = False,
    all_in: bool = False,
) -> pd.DataFrame:
    """Rebuild v5.1 state with an as-of factor gate.

    Entries require a low-is-buy factor score.  Normal exits optionally
    require a high-is-sell score; protective exits always pass.  Rebuilding
    the state machine avoids the false state where a rejected sell leaves the
    executor holding a position while the original v5.1 signal state says it
    is flat.
    """

    if not 0.0 <= factor_buy_max < factor_sell_min <= 100.0:
        raise ValueError("factor thresholds must satisfy 0 <= buy < sell <= 100")
    required = {
        "date",
        "unit_nav",
        "baseline_ready",
        "entry_candidate",
        "strong_trend_entry_candidate",
        "rebound_entry_candidate",
        "ensemble_exit_trigger",
        "anti_smile_protective_exit",
    }
    missing = required - set(signals.columns)
    if missing:
        raise ValueError(f"factor confirmation: missing columns {sorted(missing)}")

    out = signals.copy()
    actions: list[str] = []
    statuses: list[str] = []
    factor_values: list[float | None] = []
    entry_decisions: list[str] = []
    exit_decisions: list[str] = []
    trade_fractions: list[float] = []
    in_position = False
    cooldown = 0

    for row in signals.itertuples(index=False):
        date_value = getattr(row, "date")
        score = _factor_score(factor_scores, date_value)
        factor_values.append(score)
        if not bool(getattr(row, "baseline_ready")):
            action, status = "hold", "warmup"
            entry_decisions.append("not_ready")
            exit_decisions.append("not_ready")
            trade_fractions.append(0.0)
            actions.append(action)
            statuses.append(status)
            continue

        if cooldown > 0:
            cooldown -= 1

        protective = bool(getattr(row, "anti_smile_protective_exit"))
        exit_candidate = bool(getattr(row, "ensemble_exit_trigger"))
        entry_candidate = bool(getattr(row, "entry_candidate"))
        if in_position:
            exit_pass = False
            if exit_candidate:
                if protective or not confirm_exits:
                    exit_pass = True
                    exit_decisions.append("technical_exit_pass")
                elif score is not None and score > factor_sell_min:
                    exit_pass = True
                    exit_decisions.append("factor_exit_pass")
                else:
                    exit_decisions.append("factor_exit_not_confirmed")
            else:
                exit_decisions.append("no_exit_candidate")
            if exit_pass:
                action, status = "sell", "ready"
                in_position = False
                if protective:
                    cooldown = CANDIDATE_V5_REENTRY_COOLDOWN
            else:
                action, status = "hold", "ready"
            entry_decisions.append("in_position")
            trade_fractions.append(0.0)
        elif cooldown > 0:
            action, status = "hold", "cooldown"
            entry_decisions.append("cooldown")
            exit_decisions.append("flat")
            trade_fractions.append(0.0)
        elif entry_candidate:
            if score is not None and score < factor_buy_max:
                action, status = "buy", "ready"
                in_position = True
                entry_decisions.append("factor_entry_pass")
                exit_decisions.append("flat")
                raw_fraction = float(getattr(row, "trade_fraction", 0.0))
                trade_fractions.append(1.0 if all_in else raw_fraction)
            else:
                action, status = "hold", "factor_entry_not_confirmed"
                entry_decisions.append("factor_entry_not_confirmed")
                exit_decisions.append("flat")
                trade_fractions.append(0.0)
        else:
            action, status = "hold", "ready"
            entry_decisions.append("no_entry_candidate")
            exit_decisions.append("flat")
            trade_fractions.append(0.0)
        actions.append(action)
        statuses.append(status)

    out["action"] = actions
    out["signal_status"] = statuses
    out["factor_t_score"] = factor_values
    out["factor_entry_decision"] = entry_decisions
    out["factor_exit_decision"] = exit_decisions
    out["trade_fraction"] = trade_fractions
    out.attrs.update(signals.attrs)
    out.attrs["factor_confirmation"] = {
        "factor_buy_max": factor_buy_max,
        "factor_sell_min": factor_sell_min,
        "confirm_exits": confirm_exits,
        "protective_exit_bypasses_factor": True,
        "all_in": all_in,
        "research_only": True,
    }
    return out


def _exposure_metrics(result: dict[str, Any], *, initial_cash: float) -> dict[str, float]:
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
        "invested_day_fraction": float((invested > 1e-12).mean()),
        "mean_capital_exposure": float(capital.mean()),
    }


def _simulate(
    prepared: dict[str, Any],
    *,
    strategy: str,
    initial_cash: float,
    buy_cost_bps: float,
    sell_cost_bps: float,
    factor_signals: dict[str, pd.DataFrame] | None = None,
) -> dict[str, Any]:
    nav = prepared["nav"]
    if strategy == "buy_and_hold":
        return fixed_exposure_portfolio(
            nav,
            initial_cash=initial_cash,
            exposure=1.0,
            buy_cost_bps=buy_cost_bps,
        )
    if strategy in FIXED_EXPOSURES:
        return fixed_exposure_portfolio(
            nav,
            initial_cash=initial_cash,
            exposure=FIXED_EXPOSURES[strategy],
            buy_cost_bps=buy_cost_bps,
        )

    signals: pd.DataFrame
    if strategy == "v5":
        signals = prepared["v5_signals"]
    elif strategy == "v5.1":
        signals = prepared["v51_signals"]
    elif strategy == "v5.1_all_in":
        signals = _with_all_in_buy_budget(prepared["v51_signals"])
    elif strategy == "core50_v51_overlay":
        signals = prepared["v51_signals"]
    elif strategy == "core50_v51_overlay_all_in":
        signals = _with_all_in_buy_budget(prepared["v51_signals"])
    elif strategy in {
        "v5.1_factor_entry",
        "v5.1_factor_entry_all_in",
        "v5.1_factor_entry_exit_all_in",
        "core50_v51_factor_overlay_all_in",
    }:
        if (
            factor_signals is None
            or factor_signals.get("entry") is None
            or factor_signals.get("entry_exit") is None
        ):
            raise ValueError(f"factor signals unavailable for {strategy}")
        signals = factor_signals[
            "entry_exit" if strategy == "v5.1_factor_entry_exit_all_in" else "entry"
        ]
        if strategy in {
            "v5.1_factor_entry_all_in",
            "v5.1_factor_entry_exit_all_in",
            "core50_v51_factor_overlay_all_in",
        }:
            signals = _with_all_in_buy_budget(signals)
    else:
        raise ValueError(f"unsupported strategy: {strategy}")

    is_core = strategy in {
        "core50_v51_overlay",
        "core50_v51_overlay_all_in",
        "core50_v51_factor_overlay_all_in",
    }
    if is_core:
        overlay = execute_next_real_nav(
            nav,
            signals,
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
    return execute_next_real_nav(
        nav,
        signals,
        initial_cash=initial_cash,
        buy_cost_bps=buy_cost_bps,
        sell_cost_bps=sell_cost_bps,
    )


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
    exposure = _exposure_metrics(result, initial_cash=initial_cash)
    return {
        "code": code,
        "window": window,
        "scenario": scenario,
        "strategy": strategy,
        "actual_start": prepared["actual_start"],
        "actual_end": prepared["actual_end"],
        "total_return": float(metrics["total_return"]),
        "max_drawdown": float(metrics["max_drawdown"]),
        "sharpe_zero_rf": float(metrics.get("sharpe_zero_rf", 0.0)),
        "trade_count": int(metrics["trade_count"]),
        "sell_trade_count": int(metrics["sell_trade_count"]),
        "win_rate": metrics["win_rate"],
        **exposure,
    }


def _aggregate(frame: pd.DataFrame) -> dict[str, Any]:
    if frame.empty:
        return {"fund_count": 0}
    def num(name: str) -> pd.Series:
        return pd.to_numeric(frame[name], errors="coerce")

    return {
        "fund_count": int(len(frame)),
        "mean_return": float(num("total_return").mean()),
        "median_return": float(num("total_return").median()),
        "positive_return_fraction": float((num("total_return") > 0).mean()),
        "mean_max_drawdown": float(num("max_drawdown").mean()),
        "median_max_drawdown": float(num("max_drawdown").median()),
        "mean_sharpe_zero_rf": float(num("sharpe_zero_rf").mean()),
        "mean_gross_exposure": float(num("mean_gross_exposure").mean()),
        "median_gross_exposure": float(num("mean_gross_exposure").median()),
        "mean_invested_day_fraction": float(num("invested_day_fraction").mean()),
        "mean_trade_count": float(num("trade_count").mean()),
        "mean_sell_trade_count": float(num("sell_trade_count").mean()),
    }


def _paired_summary(paired_rows: list[dict[str, Any]]) -> pd.DataFrame:
    if not paired_rows:
        return pd.DataFrame()
    frame = pd.DataFrame(paired_rows)
    rows: list[dict[str, Any]] = []
    for (window, scenario, strategy, benchmark), group in frame.groupby(
        ["window", "scenario", "strategy", "benchmark"], sort=True
    ):
        delta = pd.to_numeric(group["delta_return"], errors="coerce")
        rows.append(
            {
                "window": window,
                "scenario": scenario,
                "strategy": strategy,
                "benchmark": benchmark,
                "fund_count": int(len(group)),
                "mean_delta_return": float(delta.mean()),
                "median_delta_return": float(delta.median()),
                "p25_delta_return": float(delta.quantile(0.25)),
                "p75_delta_return": float(delta.quantile(0.75)),
                "positive_delta_fraction": float((delta > 0).mean()),
            }
        )
    return pd.DataFrame(rows)


def _factor_train_dates(window: Mapping[str, str], step_days: int) -> list[str]:
    start = pd.Timestamp(window["train_start"])
    end = pd.Timestamp(window["eval_start"]) - pd.Timedelta(days=1)
    if end < start:
        return []
    return [
        value.strftime("%Y-%m-%d")
        for value in pd.date_range(start, end, freq=f"{int(step_days)}D")
    ]


def _event_dates(prepared_by_code: Mapping[str, dict[str, Any]]) -> list[str]:
    values: set[str] = set()
    for prepared in prepared_by_code.values():
        signals = prepared["v51_signals"]
        for value in signals.loc[signals["action"].isin(["buy", "sell"]), "date"]:
            values.add(pd.Timestamp(value).strftime("%Y-%m-%d"))
    return sorted(values)


def _candidate_signal_dates(prepared: Mapping[str, Any]) -> list[str]:
    signals = prepared["v51_signals"]
    candidate = signals["entry_candidate"].astype(bool) | signals[
        "ensemble_exit_trigger"
    ].astype(bool)
    return sorted(
        {
            pd.Timestamp(value).strftime("%Y-%m-%d")
            for value in signals.loc[candidate, "date"]
        }
    )


def _build_factor_signals(
    *,
    nav_series: Mapping[str, pd.Series],
    prepared_by_code: Mapping[str, dict[str, Any]],
    window: Mapping[str, str],
    train_step_days: int,
    factor_buy_max: float,
    factor_sell_min: float,
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    train_dates = _factor_train_dates(window, train_step_days)
    signal_dates = _event_dates(prepared_by_code)
    cache = FactorSnapshotCache(capacity=128)
    observations = build_training_observations(
        nav_series,
        train_dates,
        train_end_exclusive=window["eval_start"],
        forward_days=20,
        min_nav=DEFAULT_WARMUP_OBSERVATIONS,
        cache=cache,
        normalized_nav_data=nav_series,
    )
    model = fit_factor_model(
        observations,
        train_start=train_dates[0] if train_dates else window["eval_start"],
        train_end_exclusive=window["eval_start"],
        top_k_factors=4,
        selection_metric="icir",
        min_ic_dates=3,
        min_cross_section=3,
    )
    if model is None:
        return {}, {
            "status": "no_model",
            "train_date_count": len(train_dates),
            "event_date_count": len(signal_dates),
            "cache_hits": cache.hits,
            "cache_misses": cache.misses,
        }

    entry_by_code: dict[str, pd.DataFrame] = {}
    entry_exit_by_code: dict[str, pd.DataFrame] = {}
    factor_scores: dict[str, dict[str, float]] = {}
    coverage_available = 0
    coverage_expected = 0
    for code, prepared in prepared_by_code.items():
        # Only score dates that can change this fund's state.  The previous
        # implementation scored the Cartesian product of all event dates and
        # all funds, although apply_factor_confirmation only reads candidate
        # dates for the current fund.
        candidate_dates = _candidate_signal_dates(prepared)
        scores = build_factor_t_scores(
            {code: nav_series[code]},
            candidate_dates,
            model,
            min_nav=DEFAULT_WARMUP_OBSERVATIONS,
            cache=cache,
            normalized_nav_data={code: nav_series[code]},
        ).get(code, {})
        factor_scores[code] = scores
        coverage_expected += int(
            prepared["v51_signals"]["action"].isin(["buy", "sell"]).sum()
        )
        coverage_available += sum(
            _factor_score(scores, value) is not None
            for value in prepared["v51_signals"].loc[
                prepared["v51_signals"]["action"].isin(["buy", "sell"]), "date"
            ]
        )
        entry_by_code[code] = apply_factor_confirmation(
            prepared["v51_signals"],
            scores,
            factor_buy_max=factor_buy_max,
            factor_sell_min=factor_sell_min,
            confirm_exits=False,
            all_in=False,
        )
        entry_exit_by_code[code] = apply_factor_confirmation(
            prepared["v51_signals"],
            scores,
            factor_buy_max=factor_buy_max,
            factor_sell_min=factor_sell_min,
            confirm_exits=True,
            all_in=False,
        )

    return {"entry": entry_by_code, "entry_exit": entry_exit_by_code}, {
        "status": "fit",
        "model_id": model.model_id,
        "selected_factors": [
            {
                "factor": stat.factor,
                "mean_ic": stat.mean_ic,
                "icir": stat.icir,
                "n_dates": stat.n_dates,
                "n_observations": stat.n_observations,
            }
            for stat in model.stats
        ],
        "weights": model.weights,
        "train_start": model.train_start,
        "train_end_exclusive": model.train_end_exclusive,
        "train_date_count": len(train_dates),
        "event_date_count": len(signal_dates),
        "factor_score_coverage": {
            "available": coverage_available,
            "expected": coverage_expected,
            "ratio": (
                float(coverage_available / coverage_expected)
                if coverage_expected
                else 0.0
            ),
        },
        "cache_hits": cache.hits,
        "cache_misses": cache.misses,
    }


def run_research(
    *,
    selection_file: Path,
    output_root: Path,
    run_id: str,
    nav_dir: Path | None = None,
    windows: Mapping[str, Mapping[str, str]] | None = None,
    warmup_observations: int = DEFAULT_WARMUP_OBSERVATIONS,
    initial_cash: float = DEFAULT_INITIAL_CASH,
    factor_train_step_days: int = DEFAULT_FACTOR_TRAIN_STEP_DAYS,
    factor_buy_max: float = DEFAULT_FACTOR_BUY_MAX,
    factor_sell_min: float = DEFAULT_FACTOR_SELL_MIN,
) -> dict[str, Any]:
    if warmup_observations < 1:
        raise ValueError("warmup_observations must be positive")
    if factor_train_step_days < 1:
        raise ValueError("factor_train_step_days must be positive")
    selection = load_sample_selection(selection_file)
    codes = list(selection["selected_codes"])
    selected_nav_dir = nav_dir or Path(str(selection["nav_dir"]))
    selected_windows = dict(WINDOWS if windows is None else windows)
    output_dir = output_root / run_id
    output_dir.mkdir(parents=True, exist_ok=False)

    selection_hash = _sha256(selection_file)
    nav_data: dict[str, pd.DataFrame] = {}
    nav_series: dict[str, pd.Series] = {}
    input_rows: list[dict[str, Any]] = []
    for code in codes:
        nav = load_local_unit_nav(selected_nav_dir / f"{code}.csv")
        nav_data[code] = nav
        nav_series[code] = pd.Series(
            nav["unit_nav"].to_numpy(dtype=float),
            index=pd.DatetimeIndex(nav["date"]),
            name=code,
        )
        input_rows.append(
            {
                "code": code,
                "source_sha256": nav.attrs.get("source_sha256"),
                "observation_count": int(len(nav)),
                "first_date": nav["date"].iloc[0].strftime("%Y-%m-%d"),
                "last_date": nav["date"].iloc[-1].strftime("%Y-%m-%d"),
            }
        )
    input_frame = pd.DataFrame(input_rows).sort_values("code").reset_index(drop=True)
    input_payload = "\n".join(
        f"{row.code},{row.source_sha256},{row.observation_count},{row.first_date},{row.last_date}"
        for row in input_frame.itertuples(index=False)
    ).encode("utf-8")
    input_hash = hashlib.sha256(input_payload).hexdigest()
    input_file_hash = _write_frame(input_frame, output_dir / "input_manifest.csv")

    result_rows: list[dict[str, Any]] = []
    paired_rows: list[dict[str, Any]] = []
    coverage_rows: list[dict[str, Any]] = []
    factor_models: dict[str, Any] = {}

    for window_name, window in selected_windows.items():
        prepared_by_code: dict[str, dict[str, Any]] = {}
        for code, nav in nav_data.items():
            prepared = _prepare_window(
                nav,
                eval_start=window["eval_start"],
                eval_end=window["eval_end"],
                warmup_observations=warmup_observations,
            )
            if prepared is None:
                coverage_rows.append(
                    {
                        "code": code,
                        "window": window_name,
                        "status": "insufficient_prior_or_window_observations",
                    }
                )
                continue
            prepared_by_code[code] = prepared
            coverage_rows.append(
                {
                    "code": code,
                    "window": window_name,
                    "status": "eligible",
                    "actual_start": prepared["actual_start"],
                    "actual_end": prepared["actual_end"],
                }
            )

        factor_signals, factor_model = _build_factor_signals(
            nav_series=nav_series,
            prepared_by_code=prepared_by_code,
            window=window,
            train_step_days=factor_train_step_days,
            factor_buy_max=factor_buy_max,
            factor_sell_min=factor_sell_min,
        )
        factor_models[window_name] = factor_model

        for code, prepared in prepared_by_code.items():
            for scenario, (buy_bps, sell_bps) in COST_SCENARIOS.items():
                simulations: dict[str, dict[str, Any]] = {}
                for strategy in ALL_STRATEGIES:
                    simulations[strategy] = _simulate(
                        prepared,
                        strategy=strategy,
                        initial_cash=initial_cash,
                        buy_cost_bps=buy_bps,
                        sell_cost_bps=sell_bps,
                        factor_signals=(
                            {
                                "entry": factor_signals.get("entry", {}).get(code),
                                "entry_exit": factor_signals.get("entry_exit", {}).get(code),
                            }
                            if strategy
                            in {
                                "v5.1_factor_entry",
                                "v5.1_factor_entry_all_in",
                                "v5.1_factor_entry_exit_all_in",
                                "core50_v51_factor_overlay_all_in",
                            }
                            else None
                        ),
                    )
                    result_rows.append(
                        _result_row(
                            code=code,
                            window=window_name,
                            scenario=scenario,
                            strategy=strategy,
                            result=simulations[strategy],
                            prepared=prepared,
                            initial_cash=initial_cash,
                        )
                    )

                signal_names = [name for name in SIGNAL_STRATEGIES]
                for strategy in signal_names:
                    target = next(
                        row
                        for row in result_rows[::-1]
                        if row["code"] == code
                        and row["window"] == window_name
                        and row["scenario"] == scenario
                        and row["strategy"] == strategy
                    )
                    matched_exposure, matched_result = _matched_fixed_result(
                        prepared["nav"],
                        target_mean_gross_exposure=float(target["mean_gross_exposure"]),
                        initial_cash=initial_cash,
                        buy_cost_bps=buy_bps,
                    )
                    matched_name = f"matched_{strategy}"
                    matched_row = _result_row(
                        code=code,
                        window=window_name,
                        scenario=scenario,
                        strategy=matched_name,
                        result=matched_result,
                        prepared=prepared,
                        initial_cash=initial_cash,
                    )
                    matched_row["matched_exposure_parameter"] = matched_exposure
                    result_rows.append(matched_row)
                    for benchmark in ("buy_and_hold", "fixed_50", "fixed_75", matched_name):
                        benchmark_row = next(
                            row
                            for row in result_rows[::-1]
                            if row["code"] == code
                            and row["window"] == window_name
                            and row["scenario"] == scenario
                            and row["strategy"] == benchmark
                        )
                        paired_rows.append(
                            {
                                "code": code,
                                "window": window_name,
                                "scenario": scenario,
                                "strategy": strategy,
                                "benchmark": benchmark,
                                "target_return": float(target["total_return"]),
                                "benchmark_return": float(benchmark_row["total_return"]),
                                "delta_return": float(target["total_return"])
                                - float(benchmark_row["total_return"]),
                                "target_mean_gross_exposure": float(target["mean_gross_exposure"]),
                                "benchmark_mean_gross_exposure": float(benchmark_row["mean_gross_exposure"]),
                            }
                        )

    result_frame = pd.DataFrame(result_rows).sort_values(
        ["window", "scenario", "strategy", "code"]
    )
    result_hash = _write_frame(result_frame, output_dir / "fund_window_summary.csv")
    coverage_frame = pd.DataFrame(coverage_rows).sort_values(["window", "code"])
    coverage_hash = _write_frame(coverage_frame, output_dir / "window_coverage.csv")
    paired_frame = _paired_summary(paired_rows)
    paired_hash = _write_frame(paired_frame, output_dir / "paired_summary.csv")

    strategy_rows: list[dict[str, Any]] = []
    for (window_name, scenario, strategy), group in result_frame.groupby(
        ["window", "scenario", "strategy"], sort=True
    ):
        strategy_rows.append(
            {
                "window": window_name,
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
    for window_name in selected_windows:
        window_frame = coverage_frame[coverage_frame["window"] == window_name]
        coverage_summary[window_name] = {
            "eligible_count": int((window_frame["status"] == "eligible").sum()),
            "skipped_count": int((window_frame["status"] != "eligible").sum()),
        }

    report = {
        "schema": "research_signal_hold_factor_matrix/1",
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "sample_selection_file": str(selection_file),
        "sample_selection_sha256": selection_hash,
        "selected_codes_sha256": selection.get("selected_codes_sha256"),
        "sample_size": len(codes),
        "nav_dir": str(selected_nav_dir),
        "input_manifest_sha256": input_hash,
        "input_manifest_file_sha256": input_file_hash,
        "windows": selected_windows,
        "window_coverage": coverage_summary,
        "warmup_observations": warmup_observations,
        "initial_cash": initial_cash,
        "strategies": list(ALL_STRATEGIES),
        "signal_strategies": list(SIGNAL_STRATEGIES),
        "factor_model": {
            "fit_per_window": True,
            "train_step_days": factor_train_step_days,
            "forward_days": 20,
            "top_k_factors": 4,
            "selection_metric": "icir",
            "factor_buy_max": factor_buy_max,
            "factor_sell_min": factor_sell_min,
            "models": factor_models,
        },
        "cost_scenarios_bps": {
            name: {"buy": buy, "sell": sell}
            for name, (buy, sell) in COST_SCENARIOS.items()
        },
        "execution_rule": "signal_date_then_first_real_nav_strictly_later",
        "window_accounting": "fresh_initial_cash_per_window; no_position_carry_in",
        "matched_control_rule": "per_fund_target_mean_gross_exposure_fixed_buy_and_hold",
        "strategy_rule": {
            "v5": CANDIDATE_V5_RULE,
            "v5.1": CANDIDATE_V51_RULE,
            "factor_confirmation": {
                "entry_requires_factor_score_below_buy_max": True,
                "normal_exit_confirmation_variant": True,
                "protective_exit_bypasses_factor": True,
            },
        },
        "artifacts": {
            "fund_window_summary_sha256": result_hash,
            "window_coverage_sha256": coverage_hash,
            "paired_summary_sha256": paired_hash,
            "strategy_window_summary_sha256": strategy_hash,
        },
        "data_source": {
            "type": "local_historical_nav_catalog_intersection",
            "official_source_approval": False,
            "adjusted_nav_evidence": False,
        },
        "research_only": True,
        "gate_unlock": False,
        "shadow_allowed": False,
        "production_allowed": False,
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
    parser.add_argument("--factor-train-step-days", type=int, default=DEFAULT_FACTOR_TRAIN_STEP_DAYS)
    parser.add_argument("--factor-buy-max", type=float, default=DEFAULT_FACTOR_BUY_MAX)
    parser.add_argument("--factor-sell-min", type=float, default=DEFAULT_FACTOR_SELL_MIN)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    report = run_research(
        selection_file=args.selection_file,
        output_root=args.output_root,
        run_id=args.run_id,
        nav_dir=args.nav_dir,
        warmup_observations=args.warmup_observations,
        factor_train_step_days=args.factor_train_step_days,
        factor_buy_max=args.factor_buy_max,
        factor_sell_min=args.factor_sell_min,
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
