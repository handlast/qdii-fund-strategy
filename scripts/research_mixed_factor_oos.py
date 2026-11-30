"""Research-only OOS test for NAV, policy/industry, and frozen GP gates.

The script extends the already-frozen signal-hold matrix with three explicit
controls: NAV-only, GP-only, and a global policy/industry context.  It never
fits an expression or threshold on an OOS window.  All output belongs under
``tmp/**`` (or another explicitly supplied scratch directory), and the
research safety flags are hard-coded in the report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.gp_parser import build_compute_fn  # noqa: E402
from scripts.industry_factor_mine import load_returns  # noqa: E402
from scripts.random_fund_v5_research import COST_SCENARIOS, load_local_unit_nav  # noqa: E402
from scripts.random_fund_v52_exposure_oos import _matched_fixed_result  # noqa: E402
from scripts.random_fund_v52_overlay_research import fixed_exposure_portfolio  # noqa: E402
from scripts.research_factor_t_bridge import (  # noqa: E402
    factor_score_to_t_score,
)
from scripts.research_signal_hold_factor_matrix import (  # noqa: E402
    DEFAULT_FACTOR_BUY_MAX,
    DEFAULT_FACTOR_SELL_MIN,
    DEFAULT_INITIAL_CASH,
    DEFAULT_WARMUP_OBSERVATIONS,
    WINDOWS,
    _build_factor_signals,
    _candidate_signal_dates,
    _exposure_metrics,
    _prepare_window,
    _result_row,
    apply_factor_confirmation,
    load_sample_selection,
)
from core.pure_indicator import execute_next_real_nav  # noqa: E402


EXPECTED_SELECTED_CODES_SHA256 = (
    "7a093a93f192b5df31368b7773d8790e27a11c174a9ab663416551a002953286"
)
EXPECTED_NAV_MANIFEST_SHA256 = (
    "407c0b38d45775237c62d3938ce1d3c35db35a51ea38e5c31069d615167427a4"
)
DEFAULT_SELECTION_FILE = Path(
    r"D:\tmp\random_fund_v52_overlay_20260824_overlay1984_sample1000_r01"
) / "sample_selection.json"
DEFAULT_OUTPUT_DIR = ROOT / "tmp" / "mixed_factor_oos_20260824_r01" / "mixed"
DEFAULT_CONTRACT = ROOT / "tmp" / "mixed_factor_oos_20260824_r01" / "RESEARCH_CONTRACT.md"
GP_SOURCE = ROOT / "data" / "factor" / "ic" / "gp_evolve_2026-08-21_multiseed.json"
GP_EXPRESSION = "log(abs(mom_1m))"
GP_LOOKBACK_OBSERVATIONS = 20
GP_TRAIN_STEP_DAYS = 42
POLICY_SCORE_SCALE = 20.0
BOOTSTRAP_RESAMPLES = 1_000
INITIAL_CASH = DEFAULT_INITIAL_CASH

MODEL_NAMES = (
    "buy_and_hold",
    "v5.1",
    "policy_industry_only",
    "nav_only",
    "gp_only",
    "nav_policy_industry",
    "nav_gp",
    "mixed_nav_policy_industry_gp",
)
GATED_MODELS = tuple(name for name in MODEL_NAMES if name not in {"buy_and_hold", "v5.1"})


@dataclass(frozen=True)
class GlobalContext:
    """As-of-safe global context, independent of the fund universe."""

    industry_dates: np.ndarray
    industry_goodness: np.ndarray
    policy_dates: np.ndarray
    policy_goodness: np.ndarray
    industry_file_count: int
    policy_file_count: int
    industry_source_sha256: str
    policy_source_sha256: str

    def lookup(self, value: object) -> dict[str, object] | None:
        date = pd.Timestamp(value).normalize().to_datetime64()
        components: list[float] = []
        component_names: list[str] = []
        industry_pos = int(np.searchsorted(self.industry_dates, date, side="right") - 1)
        if 0 <= industry_pos < len(self.industry_goodness):
            goodness = float(self.industry_goodness[industry_pos])
            if math.isfinite(goodness):
                components.append(goodness)
                component_names.append("industry_breadth_20")
        policy_pos = int(np.searchsorted(self.policy_dates, date, side="right") - 1)
        if 0 <= policy_pos < len(self.policy_goodness):
            goodness = float(self.policy_goodness[policy_pos])
            if math.isfinite(goodness):
                components.append(goodness)
                component_names.append("policy_composite_score")
        if not components:
            return None
        context_t = float(100.0 * (1.0 - np.mean(components)))
        return {
            "context_t_score": max(0.0, min(100.0, context_t)),
            "state": "risk_on" if context_t <= 50.0 else "risk_off",
            "component_count": len(components),
            "components": component_names,
        }


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hash_paths(paths: Iterable[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted((p for p in paths if p.is_file()), key=lambda p: str(p)):
        try:
            label = path.relative_to(ROOT).as_posix()
        except ValueError:
            label = str(path)
        digest.update(label.encode("utf-8"))
        digest.update(_sha256_file(path).encode("ascii"))
    return digest.hexdigest()


def _write_json(path: Path, payload: object) -> str:
    data = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode(
        "utf-8"
    )
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _write_frame(frame: pd.DataFrame, path: Path) -> str:
    frame.to_csv(path, index=False, encoding="utf-8-sig")
    return _sha256_file(path)


def _assert_scratch(path: Path) -> None:
    resolved = path.resolve()
    for forbidden in (ROOT / "data", ROOT / "results"):
        if resolved == forbidden.resolve() or forbidden.resolve() in resolved.parents:
            raise ValueError(f"research output must not be under {forbidden}: {path}")


def _load_global_context() -> GlobalContext:
    industry_files = sorted((ROOT / "data" / "raw" / "market" / "industry_ths").glob("*.csv"))
    if industry_files:
        closes: dict[str, pd.Series] = {}
        for path in industry_files:
            frame = pd.read_csv(path)
            if {"date", "close"}.issubset(frame.columns):
                closes[path.stem] = pd.Series(
                    pd.to_numeric(frame["close"], errors="coerce").to_numpy(dtype=float),
                    index=pd.to_datetime(frame["date"], errors="coerce").dt.normalize(),
                )
        industry_prices = pd.DataFrame(closes).sort_index()
        momentum = industry_prices.pct_change(20, fill_method=None)
        valid_count = momentum.notna().sum(axis=1)
        breadth = (momentum.gt(0).sum(axis=1) / valid_count.replace(0, np.nan)).where(
            valid_count >= 8
        )
        industry_dates = breadth.dropna().index.to_numpy(dtype="datetime64[ns]")
        industry_goodness = breadth.dropna().to_numpy(dtype=float)
    else:
        industry_dates = np.array([], dtype="datetime64[ns]")
        industry_goodness = np.array([], dtype=float)

    policy_files = sorted(
        path
        for path in (ROOT / "data" / "factor" / "daily").glob("*.json")
        if path.name != "dynamic_pool.json"
    )
    policy_rows: list[tuple[pd.Timestamp, float]] = []
    for path in policy_files:
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
            date = pd.Timestamp(row.get("date")).normalize()
            score = float(row.get("policy_composite_score") or 0.0)
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            continue
        if pd.notna(date) and math.isfinite(score):
            # Fixed, pre-registered squashing; no OOS calibration is performed.
            goodness = 0.5 + 0.5 * math.tanh(score / POLICY_SCORE_SCALE)
            policy_rows.append((date, goodness))
    policy_rows.sort(key=lambda item: item[0])
    policy_dates = np.array([item[0].to_datetime64() for item in policy_rows], dtype="datetime64[ns]")
    policy_goodness = np.array([item[1] for item in policy_rows], dtype=float)
    return GlobalContext(
        industry_dates=industry_dates,
        industry_goodness=industry_goodness,
        policy_dates=policy_dates,
        policy_goodness=policy_goodness,
        industry_file_count=len(industry_files),
        policy_file_count=len(policy_files),
        industry_source_sha256=_hash_paths(industry_files),
        policy_source_sha256=_hash_paths(policy_files),
    )


def _gp_raw_score(nav: pd.Series, signal_date: object, gp_fn: Any) -> float | None:
    cutoff = pd.Timestamp(signal_date).normalize()
    stop = int(nav.index.searchsorted(cutoff, side="left"))
    if stop < GP_LOOKBACK_OBSERVATIONS:
        return None
    values = nav.to_numpy(dtype=float)
    base = float(values[stop - GP_LOOKBACK_OBSERVATIONS])
    last = float(values[stop - 1])
    if not math.isfinite(base) or not math.isfinite(last) or base <= 0:
        return None
    mom_1m = last / base - 1.0
    try:
        value = float(gp_fn({"mom_1m": mom_1m}))
    except (TypeError, ValueError, OverflowError):
        return None
    return value if math.isfinite(value) else None


def _gp_scores(
    nav_series: Mapping[str, pd.Series],
    candidate_dates: Mapping[str, Sequence[str]],
    window: Mapping[str, str],
) -> tuple[dict[str, dict[str, float]], dict[str, object]]:
    if not GP_SOURCE.is_file():
        raise FileNotFoundError(f"frozen GP source artifact missing: {GP_SOURCE}")
    gp_payload = json.loads(GP_SOURCE.read_text(encoding="utf-8"))
    expressions = {
        str(row.get("expression"))
        for row in (gp_payload.get("result", {}).get("top_expressions") or [])
        if isinstance(row, dict)
    }
    if GP_EXPRESSION not in expressions:
        raise ValueError(f"GP expression is not present in frozen artifact: {GP_EXPRESSION}")
    gp_fn = build_compute_fn(GP_EXPRESSION)
    train_dates = pd.date_range(
        pd.Timestamp(window["train_start"]),
        pd.Timestamp(window["eval_start"]) - pd.Timedelta(days=1),
        freq=f"{GP_TRAIN_STEP_DAYS}D",
    )
    train_values: list[float] = []
    for date in train_dates:
        for nav in nav_series.values():
            value = _gp_raw_score(nav, date, gp_fn)
            if value is not None:
                train_values.append(value)
    train_values.sort()
    scores: dict[str, dict[str, float]] = {code: {} for code in nav_series}
    for code, dates in candidate_dates.items():
        for date in dates:
            raw = _gp_raw_score(nav_series[code], date, gp_fn)
            if raw is not None and train_values:
                scores[code][date] = factor_score_to_t_score(raw, train_values)
    return scores, {
        "expression": GP_EXPRESSION,
        "formula_sha256": hashlib.sha256(GP_EXPRESSION.encode("utf-8")).hexdigest(),
        "source_artifact": str(GP_SOURCE.relative_to(ROOT)).replace("\\", "/"),
        "source_artifact_sha256": _sha256_file(GP_SOURCE),
        "decision": "pending",
        "promotion_allowed": False,
        "train_start": window["train_start"],
        "train_end_exclusive": window["eval_start"],
        "train_step_days": GP_TRAIN_STEP_DAYS,
        "train_observations": len(train_values),
        "score_polarity": "high_raw_expression_is_good_then_reversed_to_low_is_buy_T",
    }


def _score_map_from_nav_signals(signals: pd.DataFrame | None) -> dict[str, float]:
    if signals is None or "factor_t_score" not in signals:
        return {}
    output: dict[str, float] = {}
    for date, score in zip(signals["date"], signals["factor_t_score"]):
        try:
            value = float(score)
        except (TypeError, ValueError):
            continue
        if math.isfinite(value) and 0.0 <= value <= 100.0:
            output[pd.Timestamp(date).strftime("%Y-%m-%d")] = value
    return output


def _combine_scores(*maps: Mapping[str, float]) -> dict[str, float]:
    if not maps:
        return {}
    dates = set(maps[0])
    for mapping in maps[1:]:
        dates.intersection_update(mapping)
    return {
        date: float(np.mean([float(mapping[date]) for mapping in maps]))
        for date in sorted(dates)
    }


def _context_scores(
    context: GlobalContext, dates: Sequence[str]
) -> tuple[dict[str, float], dict[str, int]]:
    scores: dict[str, float] = {}
    component_counts: dict[str, int] = {}
    for date in dates:
        observed = context.lookup(date)
        if observed is None:
            continue
        key = pd.Timestamp(date).strftime("%Y-%m-%d")
        scores[key] = float(observed["context_t_score"])
        component_counts[key] = int(observed["component_count"])
    return scores, component_counts


def _annual_rows(
    *,
    code: str,
    window: str,
    scenario: str,
    model: str,
    result: Mapping[str, Any],
    context: GlobalContext,
) -> list[dict[str, object]]:
    history = result["portfolio"]
    dates = pd.to_datetime(history["date"], errors="coerce")
    values = pd.to_numeric(history["portfolio_value"], errors="coerce")
    rows: list[dict[str, object]] = []
    for year, group in pd.DataFrame({"date": dates, "value": values}).dropna().groupby(
        dates.dt.year
    ):
        if len(group) < 1 or float(group["value"].iloc[0]) <= 0:
            continue
        start_date = group["date"].iloc[0]
        context_row = context.lookup(start_date)
        rows.append(
            {
                "code": code,
                "window": window,
                "scenario": scenario,
                "model": model,
                "year": int(year),
                "annual_return": float(group["value"].iloc[-1] / group["value"].iloc[0] - 1.0),
                "context_state": str(context_row["state"]) if context_row else "unknown",
            }
        )
    return rows


def _aggregate(frame: pd.DataFrame, column: str = "total_return") -> dict[str, object]:
    if frame.empty:
        return {"fund_count": 0}
    values = pd.to_numeric(frame[column], errors="coerce").dropna()
    return {
        "fund_count": int(len(values)),
        "mean_return": float(values.mean()),
        "median_return": float(values.median()),
        "p25_return": float(values.quantile(0.25)),
        "p75_return": float(values.quantile(0.75)),
        "positive_return_fraction": float((values > 0).mean()),
        "mean_max_drawdown": float(pd.to_numeric(frame["max_drawdown"], errors="coerce").mean()),
        "median_max_drawdown": float(pd.to_numeric(frame["max_drawdown"], errors="coerce").median()),
        "mean_gross_exposure": float(pd.to_numeric(frame["mean_gross_exposure"], errors="coerce").mean()),
        "mean_trade_count": float(pd.to_numeric(frame["trade_count"], errors="coerce").mean()),
    }


def _bootstrap_median(values: np.ndarray, seed: int) -> tuple[float, float]:
    if len(values) < 2:
        value = float(values[0]) if len(values) else math.nan
        return value, value
    rng = np.random.default_rng(seed)
    samples = rng.integers(0, len(values), size=(BOOTSTRAP_RESAMPLES, len(values)))
    medians = np.median(values[samples], axis=1)
    return float(np.quantile(medians, 0.025)), float(np.quantile(medians, 0.975))


def _paired_summary(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame()
    rows: list[dict[str, object]] = []
    keys = ["window", "scenario", "model", "benchmark"]
    for key, group in frame.groupby(keys, sort=True):
        values = pd.to_numeric(group["delta_return"], errors="coerce").dropna().to_numpy(dtype=float)
        seed = int(hashlib.sha256("|".join(map(str, key)).encode("utf-8")).hexdigest()[:8], 16)
        ci_low, ci_high = _bootstrap_median(values, seed)
        positive = values[values > 0]
        positive_sum = float(positive.sum())
        sorted_positive = np.sort(positive)[::-1]
        rows.append(
            {
                "window": key[0],
                "scenario": key[1],
                "model": key[2],
                "benchmark": key[3],
                "fund_count": int(len(values)),
                "mean_delta_return": float(values.mean()) if len(values) else math.nan,
                "median_delta_return": float(np.median(values)) if len(values) else math.nan,
                "p25_delta_return": float(np.quantile(values, 0.25)) if len(values) else math.nan,
                "p75_delta_return": float(np.quantile(values, 0.75)) if len(values) else math.nan,
                "positive_delta_fraction": float((values > 0).mean()) if len(values) else math.nan,
                "bootstrap_median_ci_low": ci_low,
                "bootstrap_median_ci_high": ci_high,
                "top5_positive_share": float(sorted_positive[:5].sum() / positive_sum)
                if positive_sum > 0
                else math.nan,
                "top10_positive_share": float(sorted_positive[:10].sum() / positive_sum)
                if positive_sum > 0
                else math.nan,
            }
        )
    return pd.DataFrame(rows)


def _acceptance(paired: pd.DataFrame, model: str) -> dict[str, object]:
    checks: list[dict[str, object]] = []
    for scenario in ("base_cost", "stress_cost"):
        for window in WINDOWS:
            selected = paired[
                (paired["model"] == model)
                & (paired["benchmark"] == "matched_exposure")
                & (paired["scenario"] == scenario)
                & (paired["window"] == window)
            ]
            if selected.empty:
                checks.append({"window": window, "scenario": scenario, "pass": False, "reason": "missing"})
                continue
            row = selected.iloc[0]
            median_positive = float(row["median_delta_return"]) > 0.0
            stress_not_concentrated = (
                float(row["top10_positive_share"]) <= 0.50
                if pd.notna(row["top10_positive_share"])
                else False
            )
            checks.append(
                {
                    "window": window,
                    "scenario": scenario,
                    "median_positive": median_positive,
                    "positive_fraction_at_least_half": float(row["positive_delta_fraction"]) >= 0.50,
                    "top10_positive_share_at_most_half": stress_not_concentrated,
                    "pass": median_positive and stress_not_concentrated,
                }
            )
    return {
        "checks": checks,
        "all_windows_base_and_stress_pass": bool(checks) and all(bool(row["pass"]) for row in checks),
    }


def run_research(
    *,
    selection_file: Path = DEFAULT_SELECTION_FILE,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    contract_path: Path = DEFAULT_CONTRACT,
    nav_dir: Path | None = None,
    initial_cash: float = INITIAL_CASH,
) -> dict[str, object]:
    """Run all folds and write only scratch artifacts."""

    _assert_scratch(output_dir)
    if output_dir.exists():
        raise FileExistsError(f"refusing to overwrite existing research output: {output_dir}")
    selection = load_sample_selection(selection_file)
    codes = list(selection["selected_codes"])
    if len(codes) != 1_000:
        raise ValueError(f"this frozen run requires exactly 1,000 codes, got {len(codes)}")
    if selection.get("selected_codes_sha256") not in {None, EXPECTED_SELECTED_CODES_SHA256}:
        raise ValueError("selection code hash does not match the frozen contract")
    selected_nav_dir = nav_dir or Path(str(selection["nav_dir"]))
    context = _load_global_context()
    gp_formula_hash = hashlib.sha256(GP_EXPRESSION.encode("utf-8")).hexdigest()
    output_dir.mkdir(parents=True, exist_ok=False)

    input_rows: list[dict[str, object]] = []
    nav_data: dict[str, pd.DataFrame] = {}
    nav_series: dict[str, pd.Series] = {}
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
    if input_hash != EXPECTED_NAV_MANIFEST_SHA256:
        raise ValueError(
            "NAV manifest hash changed from the frozen contract: "
            f"{input_hash} != {EXPECTED_NAV_MANIFEST_SHA256}"
        )
    input_file_hash = _write_frame(input_frame, output_dir / "input_manifest.csv")

    result_rows: list[dict[str, object]] = []
    paired_rows: list[dict[str, object]] = []
    annual_rows: list[dict[str, object]] = []
    coverage_rows: list[dict[str, object]] = []
    fold_models: dict[str, object] = {}

    for window_name, window in WINDOWS.items():
        prepared_by_code: dict[str, dict[str, Any]] = {}
        for code, nav in nav_data.items():
            prepared = _prepare_window(
                nav,
                eval_start=window["eval_start"],
                eval_end=window["eval_end"],
                warmup_observations=DEFAULT_WARMUP_OBSERVATIONS,
            )
            if prepared is not None:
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
            else:
                coverage_rows.append(
                    {"code": code, "window": window_name, "status": "insufficient_history"}
                )

        nav_factor_signals, nav_model = _build_factor_signals(
            nav_series=nav_series,
            prepared_by_code=prepared_by_code,
            window=window,
            train_step_days=42,
            factor_buy_max=DEFAULT_FACTOR_BUY_MAX,
            factor_sell_min=DEFAULT_FACTOR_SELL_MIN,
        )
        candidate_dates = {
            code: _candidate_signal_dates(prepared)
            for code, prepared in prepared_by_code.items()
        }
        gp_scores_by_code: dict[str, dict[str, float]] = {}
        gp_meta: dict[str, object] | None = None
        for code in prepared_by_code:
            gp_scores_by_code[code] = {}
        if candidate_dates:
            gp_scores_by_code, gp_meta = _gp_scores(nav_series, candidate_dates, window)

        fold_models[window_name] = {
            "nav_model": nav_model,
            "gp_model": gp_meta,
            "context": {
                "component_formula": "equal_weight_available(industry_breadth_20, policy_composite_score)",
                "policy_score_scale": POLICY_SCORE_SCALE,
                "industry_lookback": 20,
            },
        }

        for code, prepared in prepared_by_code.items():
            nav_scores = _score_map_from_nav_signals(nav_factor_signals.get("entry", {}).get(code))
            context_scores, component_counts = _context_scores(context, candidate_dates[code])
            gp_scores = gp_scores_by_code.get(code, {})
            score_maps: dict[str, dict[str, float]] = {
                "policy_industry_only": context_scores,
                "nav_only": nav_scores,
                "gp_only": gp_scores,
                "nav_policy_industry": _combine_scores(nav_scores, context_scores),
                "nav_gp": _combine_scores(nav_scores, gp_scores),
                "mixed_nav_policy_industry_gp": _combine_scores(nav_scores, context_scores, gp_scores),
            }
            factor_signals: dict[str, pd.DataFrame] = {}
            for model in GATED_MODELS:
                factor_signals[model] = apply_factor_confirmation(
                    prepared["v51_signals"],
                    score_maps[model],
                    factor_buy_max=DEFAULT_FACTOR_BUY_MAX,
                    factor_sell_min=DEFAULT_FACTOR_SELL_MIN,
                    confirm_exits=False,
                    all_in=False,
                )
            for date in candidate_dates[code]:
                coverage_rows.append(
                    {
                        "code": code,
                        "window": window_name,
                        "status": "factor_coverage",
                        "candidate_date": date,
                        "nav_score_available": date in nav_scores,
                        "gp_score_available": date in gp_scores,
                        "context_score_available": date in context_scores,
                        "context_component_count": component_counts.get(date),
                    }
                )

            for scenario, (buy_bps, sell_bps) in COST_SCENARIOS.items():
                simulations: dict[str, dict[str, Any]] = {
                    "buy_and_hold": fixed_exposure_portfolio(
                        prepared["nav"], initial_cash=initial_cash, exposure=1.0, buy_cost_bps=buy_bps
                    ),
                    "v5.1": execute_next_real_nav(
                        prepared["nav"],
                        prepared["v51_signals"],
                        initial_cash=initial_cash,
                        buy_cost_bps=buy_bps,
                        sell_cost_bps=sell_bps,
                    ),
                }
                for model in GATED_MODELS:
                    simulations[model] = execute_next_real_nav(
                        prepared["nav"],
                        factor_signals[model],
                        initial_cash=initial_cash,
                        buy_cost_bps=buy_bps,
                        sell_cost_bps=sell_bps,
                    )
                row_by_model: dict[str, dict[str, object]] = {}
                for model in MODEL_NAMES:
                    row = _result_row(
                        code=code,
                        window=window_name,
                        scenario=scenario,
                        strategy=model,
                        result=simulations[model],
                        prepared=prepared,
                        initial_cash=initial_cash,
                    )
                    result_rows.append(row)
                    row_by_model[model] = row
                    annual_rows.extend(
                        _annual_rows(
                            code=code,
                            window=window_name,
                            scenario=scenario,
                            model=model,
                            result=simulations[model],
                            context=context,
                        )
                    )

                for model in GATED_MODELS:
                    target = row_by_model[model]
                    _, matched = _matched_fixed_result(
                        prepared["nav"],
                        target_mean_gross_exposure=float(target["mean_gross_exposure"]),
                        initial_cash=initial_cash,
                        buy_cost_bps=buy_bps,
                    )
                    for benchmark, benchmark_result in (
                        ("buy_and_hold", simulations["buy_and_hold"]),
                        ("matched_exposure", matched),
                    ):
                        benchmark_return = float(benchmark_result["metrics"]["total_return"])
                        paired_rows.append(
                            {
                                "code": code,
                                "window": window_name,
                                "scenario": scenario,
                                "model": model,
                                "benchmark": benchmark,
                                "target_return": float(target["total_return"]),
                                "benchmark_return": benchmark_return,
                                "delta_return": float(target["total_return"]) - benchmark_return,
                                "target_mean_gross_exposure": float(target["mean_gross_exposure"]),
                                "matched_exposure": float(_exposure_metrics(matched, initial_cash=initial_cash)["mean_gross_exposure"]),
                            }
                        )

    result_frame = pd.DataFrame(result_rows).sort_values(
        ["window", "scenario", "strategy", "code"]
    )
    paired_frame = pd.DataFrame(paired_rows)
    annual_frame = pd.DataFrame(annual_rows)
    coverage_frame = pd.DataFrame(coverage_rows)
    strategy_rows: list[dict[str, object]] = []
    for key, group in result_frame.groupby(["window", "scenario", "strategy"], sort=True):
        strategy_rows.append(
            {
                "window": key[0],
                "scenario": key[1],
                "strategy": key[2],
                **_aggregate(group),
            }
        )
    strategy_frame = pd.DataFrame(strategy_rows)
    paired_summary = _paired_summary(paired_frame)
    annual_summary_rows: list[dict[str, object]] = []
    if not annual_frame.empty:
        for key, group in annual_frame.groupby(
            ["window", "scenario", "model", "year", "context_state"], sort=True
        ):
            values = pd.to_numeric(group["annual_return"], errors="coerce").dropna()
            annual_summary_rows.append(
                {
                    "window": key[0],
                    "scenario": key[1],
                    "model": key[2],
                    "year": key[3],
                    "context_state": key[4],
                    "fund_count": int(len(values)),
                    "mean_annual_return": float(values.mean()),
                    "median_annual_return": float(values.median()),
                    "positive_annual_fraction": float((values > 0).mean()),
                }
            )
    annual_summary = pd.DataFrame(annual_summary_rows)

    artifact_hashes = {
        "input_manifest_sha256": input_file_hash,
        "fund_window_summary_sha256": _write_frame(result_frame, output_dir / "fund_window_summary.csv"),
        "strategy_window_summary_sha256": _write_frame(strategy_frame, output_dir / "strategy_window_summary.csv"),
        "paired_fund_delta_sha256": _write_frame(paired_frame, output_dir / "paired_fund_delta.csv"),
        "paired_summary_sha256": _write_frame(paired_summary, output_dir / "paired_summary.csv"),
        "annual_fund_return_sha256": _write_frame(annual_frame, output_dir / "annual_fund_return.csv"),
        "annual_summary_sha256": _write_frame(annual_summary, output_dir / "annual_summary.csv"),
        "coverage_sha256": _write_frame(coverage_frame, output_dir / "coverage.csv"),
    }
    acceptance = _acceptance(paired_summary, "mixed_nav_policy_industry_gp")
    eligible_counts = {
        window: int(
            coverage_frame.loc[
                (coverage_frame["window"] == window) & (coverage_frame["status"] == "eligible"),
                "code",
            ].nunique()
        )
        for window in WINDOWS
    }
    report: dict[str, object] = {
        "schema": "research_mixed_factor_oos/1",
        "run_id": "mixed_factor_oos_20260824_r01",
        "research_only": True,
        "gate_unlock": False,
        "shadow_allowed": False,
        "production_allowed": False,
        "universe": {
            "sample_selection_file": str(selection_file),
            "sample_selection_sha256": _sha256_file(selection_file),
            "selected_codes_sha256": selection.get("selected_codes_sha256"),
            "sample_size": len(codes),
            "eligible_funds_by_window": eligible_counts,
        },
        "nav_contract": {
            "manifest_sha256": input_hash,
            "basis": "explicit_unit_nav_only",
            "execution": "signal_date_then_first_real_nav_strictly_later",
            "no_interpolation_or_forward_fill": True,
            "fresh_initial_cash_per_window": True,
        },
        "models": list(MODEL_NAMES),
        "factor_rules": {
            "entry_confirmation_only": True,
            "factor_buy_max": DEFAULT_FACTOR_BUY_MAX,
            "factor_sell_min": DEFAULT_FACTOR_SELL_MIN,
            "combined_score": "equal_weight_available_components_only_when_all_components_are_present",
            "policy_industry": {
                "status": "exploratory_proxy_only",
                "source": "global_asof_policy_score_plus_industry_breadth_20",
                "industry_source_sha256": context.industry_source_sha256,
                "policy_source_sha256": context.policy_source_sha256,
                "industry_file_count": context.industry_file_count,
                "policy_file_count": context.policy_file_count,
                "policy_score_scale": POLICY_SCORE_SCALE,
            },
            "gp": {
                "expression": GP_EXPRESSION,
                "formula_sha256": gp_formula_hash,
                "source_artifact": str(GP_SOURCE.relative_to(ROOT)).replace("\\", "/"),
                "source_artifact_sha256": _sha256_file(GP_SOURCE),
                "decision": "pending",
                "promotion_allowed": False,
            },
        },
        "windows": WINDOWS,
        "fold_models": fold_models,
        "cost_scenarios_bps": {
            name: {"buy": buy, "sell": sell} for name, (buy, sell) in COST_SCENARIOS.items()
        },
        "paired_control": "per_fund realized mean gross exposure matched fixed buy_and_hold",
        "acceptance_rule": {
            "positive_cross_sectional_median_each_window": True,
            "positive_under_stress_cost": True,
            "top10_positive_delta_share_at_most_50pct": True,
            "result": acceptance,
        },
        "formal_eligibility": {
            "policy_factor_eligible": False,
            "gp_factor_promoted": False,
            "reason": "policy source is exploratory proxy and GP review decision remains pending",
        },
        "artifacts": artifact_hashes,
    }
    report_hash = _write_json(report_path := output_dir / "research_report.json", report)
    report["report_sha256"] = report_hash
    artifact_hashes["research_report_sha256"] = _write_json(
        output_dir / "research_report.with_hash.json", report
    )
    manifest = {
        "schema": "research_mixed_factor_oos_manifest/1",
        "report_sha256": artifact_hashes["research_report_sha256"],
        "contract_path": str(contract_path),
        "contract_sha256": _sha256_file(contract_path) if contract_path.is_file() else None,
        "script_sha256": _sha256_file(Path(__file__)),
        "artifacts": artifact_hashes,
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }
    _write_json(output_dir / "run_manifest.json", manifest)
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection-file", type=Path, default=DEFAULT_SELECTION_FILE)
    parser.add_argument("--nav-dir", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--contract", type=Path, default=DEFAULT_CONTRACT)
    args = parser.parse_args(argv)
    report = run_research(
        selection_file=args.selection_file,
        output_dir=args.output_dir,
        contract_path=args.contract,
        nav_dir=args.nav_dir,
    )
    print(
        json.dumps(
            {
                "run_id": report["run_id"],
                "output_dir": str(args.output_dir),
                "eligible_funds_by_window": report["universe"]["eligible_funds_by_window"],
                "acceptance": report["acceptance_rule"]["result"],
                "formal_eligibility": report["formal_eligibility"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
