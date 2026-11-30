"""Bounded research-only random QDII factor/T experiment.

This is a diagnostic, not a model-selection or production entry point.  It
uses a fixed seed, one recent out-of-sample window, a small QDII sample, and
the existing T executor.  The default factor selection is random; the
``high_ic`` mode uses the bridge's training-only IC/ICIR selector.  Results
are written to ``D:\\tmp``.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Mapping

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.factor_utils import FACTOR_DIRECTION
from core.metrics import DEFAULT_RETURN_BASIS
from core.trading.engine import run_t_trading
from scripts import research_factor_t_bridge as bridge


DEFAULT_SEED = 20260807
DEFAULT_FUND_COUNT = 5
DEFAULT_TRIALS = 8
DEFAULT_MIN_ROWS = 1_800
DEFAULT_TRAIN_DAYS = 252
DEFAULT_TEST_DAYS = 63
DEFAULT_INITIAL_CASH = 100_000.0
DEFAULT_BASE_BUY_AMOUNT = 10.0
DEFAULT_FACTOR_COUNT = 3
DEFAULT_OUT = Path("D:/tmp/random_qdii_factor_t_20260807.json")
DEFAULT_WALK_FORWARD_OUT = Path(
    "D:/tmp/qdii_factor_t_walkforward_20260808_high_ic_buy1000"
)
RANDOM_FACTOR_POOL = (
    "sharpe",
    "sortino",
    "calmar",
    "max_dd",
    "volatility",
    "mom_1m",
    "mom_3m",
    "mom_6m",
    "mom_12m",
    "mom_weighted",
    "vol_adj_mom",
    "consistency",
    "hit_rate",
    "downside_vol_ratio",
    "gain_loss_ratio",
)
COST_SCENARIOS = {"zero": 0.0, "base": 20.0, "stress": 50.0}
FACTOR_SELECTION_MODES = ("random", "high_ic")


def summarize_t_score_intents(
    t_scores: Mapping[str, Mapping[str, float]],
    dates: tuple[str, ...],
    *,
    buy_score: float = 35.0,
    sell_score: float = 65.0,
) -> dict[str, dict[str, float | int]]:
    """Count raw T threshold intents before position-state constraints.

    A low score is a buy intent and a high score is a sell intent.  These are
    diagnostic counts, not executable trade counts: a sell intent still needs
    an existing position, and a buy can be limited by position sizing.
    """

    summary: dict[str, dict[str, float | int]] = {}
    for code, score_by_date in t_scores.items():
        values = [
            float(score_by_date[date])
            for date in dates
            if date in score_by_date
            and score_by_date[date] is not None
            and math.isfinite(float(score_by_date[date]))
        ]
        buy_count = sum(value < buy_score for value in values)
        sell_count = sum(value > sell_score for value in values)
        summary[str(code)] = {
            "available_score_days": len(values),
            "buy_intent_days": buy_count,
            "sell_intent_days": sell_count,
            "neutral_days": len(values) - buy_count - sell_count,
            "min_t_score": float(min(values)) if values else 50.0,
            "max_t_score": float(max(values)) if values else 50.0,
            "mean_t_score": float(np.mean(values)) if values else 50.0,
        }
    return summary


def select_qdii_codes(
    universe_path: Path,
    nav_dir: Path,
    *,
    seed: int,
    count: int,
    min_rows: int,
) -> tuple[tuple[str, str], ...]:
    """Select a deterministic random sample from local QDII NAV files."""

    universe = pd.read_csv(universe_path, dtype={"code": str})
    candidates: list[tuple[str, str]] = []
    for row in universe.itertuples(index=False):
        code = str(getattr(row, "code")).zfill(6)
        name = str(getattr(row, "name"))
        path = nav_dir / f"{code}.csv"
        if "QDII" not in name or not path.exists():
            continue
        try:
            rows = pd.read_csv(path, usecols=["date"])
        except (OSError, ValueError, pd.errors.ParserError):
            continue
        if len(rows) >= min_rows:
            candidates.append((code, name))
    if len(candidates) < count:
        raise ValueError(f"only {len(candidates)} eligible QDII funds, need {count}")
    rng = np.random.default_rng(seed)
    selected = rng.choice(len(candidates), size=count, replace=False)
    return tuple(sorted(candidates[int(index)] for index in selected))


def build_random_factor_model(
    observations: pd.DataFrame,
    *,
    train_start: str,
    train_end_exclusive: str,
    rng: np.random.Generator,
    n_factors: int = 3,
) -> bridge.FactorModel:
    """Build one direction-aware random frozen model from train rows only."""

    available = [
        factor
        for factor in RANDOM_FACTOR_POOL
        if factor in observations and bridge._fit_transform(observations[factor]) is not None
    ]
    if len(available) < n_factors:
        raise ValueError("training observations do not cover enough random factors")
    selected = sorted(str(value) for value in rng.choice(available, n_factors, replace=False))
    transforms = {
        factor: bridge._fit_transform(observations[factor])
        for factor in selected
    }
    transforms = {factor: transform for factor, transform in transforms.items() if transform is not None}
    if len(transforms) != len(selected):
        raise ValueError("random factor transform is missing")

    raw_weights = {
        factor: float(rng.uniform(0.5, 1.5)) * int(FACTOR_DIRECTION.get(factor, 1))
        for factor in selected
    }
    normalizer = sum(abs(value) for value in raw_weights.values())
    weights = {factor: value / normalizer for factor, value in raw_weights.items()}
    provisional = bridge.FactorModel(
        weights=weights,
        transforms=transforms,
        stats=(),
        train_score_distribution=(),
        train_start=train_start,
        train_end_exclusive=train_end_exclusive,
    )
    train_scores = [
        float(score)
        for row in observations.to_dict("records")
        if (score := provisional.score(row)) is not None and math.isfinite(float(score))
    ]
    if not train_scores:
        raise ValueError("random factor model has no finite training scores")
    return bridge.FactorModel(
        weights=weights,
        transforms=transforms,
        stats=(),
        train_score_distribution=tuple(sorted(train_scores)),
        train_start=train_start,
        train_end_exclusive=train_end_exclusive,
    )


def build_high_ic_factor_model(
    observations: pd.DataFrame,
    *,
    train_start: str,
    train_end_exclusive: str,
    n_factors: int = DEFAULT_FACTOR_COUNT,
) -> bridge.FactorModel:
    """Fit the existing training-only IC/ICIR selected frozen model."""

    model = bridge.fit_factor_model(
        observations,
        train_start=train_start,
        train_end_exclusive=train_end_exclusive,
        top_k_factors=n_factors,
        min_ic_dates=3,
        min_cross_section=3,
        selection_metric="mean_ic",
    )
    if model is None:
        raise ValueError("training observations do not produce a valid high-IC factor model")
    return model


def _run_one(
    code: str,
    dates: tuple[str, ...],
    scores: Mapping[str, Mapping[str, float]],
    nav_data: Mapping[str, pd.DataFrame],
    *,
    cost_bps: float,
    base_buy_amount: float = DEFAULT_BASE_BUY_AMOUNT,
    factor_scores: Mapping[str, Mapping[str, float]] | None = None,
    factor_model_id: str | None = None,
) -> dict[str, object]:
    results = run_t_trading(
        [code],
        (dates[0], dates[-1]),
        initial_cash=DEFAULT_INITIAL_CASH,
        base_buy_amount=base_buy_amount,
        t_buy_score=35.0,
        t_sell_score=65.0,
        cost_bps=cost_bps,
        redeem_cost_bps=cost_bps,
        t_scores={code: dict(scores.get(code, {}))},
        factor_t_scores=(
            {code: dict(factor_scores.get(code, {}))}
            if factor_scores is not None
            else None
        ),
        factor_buy_max=35.0,
        factor_sell_min=65.0,
        factor_model_id=factor_model_id,
        return_basis=DEFAULT_RETURN_BASIS,
        nav_data=nav_data,
    )
    nav = bridge.normalize_nav_series(nav_data[code])
    return bridge.summarize_execution(
        results,
        nav,
        initial_cash=DEFAULT_INITIAL_CASH,
        cost_bps=cost_bps,
    )


def run_experiment(
    *,
    seed: int = DEFAULT_SEED,
    fund_count: int = DEFAULT_FUND_COUNT,
    trials: int = DEFAULT_TRIALS,
    test_days: int = DEFAULT_TEST_DAYS,
    factor_selection: str = "random",
    factor_count: int = DEFAULT_FACTOR_COUNT,
    min_rows: int = DEFAULT_MIN_ROWS,
    base_buy_amount: float = DEFAULT_BASE_BUY_AMOUNT,
    nav_dir: Path = Path("data/historical/nav"),
    universe_path: Path = Path("data/historical/funds_universe.csv"),
) -> dict[str, object]:
    if test_days <= 0:
        raise ValueError("test_days must be positive")
    if factor_selection not in FACTOR_SELECTION_MODES:
        raise ValueError(f"factor_selection must be one of {FACTOR_SELECTION_MODES}")
    if factor_count <= 0:
        raise ValueError("factor_count must be positive")
    selected = select_qdii_codes(
        universe_path,
        nav_dir,
        seed=seed,
        count=fund_count,
        min_rows=min_rows,
    )
    codes = [code for code, _ in selected]
    nav_frames = bridge._load_nav_inputs(codes, DEFAULT_RETURN_BASIS, nav_dir=nav_dir)
    if set(nav_frames) != set(codes):
        raise ValueError(f"NAV load incomplete: expected={codes}, actual={sorted(nav_frames)}")
    series = bridge.normalize_nav_data(nav_frames)
    common_dates = sorted(set.intersection(*(set(nav.index) for nav in series.values())))
    required = DEFAULT_TRAIN_DAYS + test_days
    if len(common_dates) < required:
        raise ValueError(f"only {len(common_dates)} common dates, need {required}")
    train_dates = tuple(value.strftime("%Y-%m-%d") for value in common_dates[-required:-test_days])
    test_dates = tuple(value.strftime("%Y-%m-%d") for value in common_dates[-test_days:])
    snapshot_cache = bridge.FactorSnapshotCache(capacity=required + 32)
    observations = bridge.build_training_observations(
        series,
        train_dates,
        test_dates[0],
        forward_days=20,
        min_nav=DEFAULT_TRAIN_DAYS,
        cache=snapshot_cache,
        normalized_nav_data=series,
    )
    if observations.empty:
        raise ValueError("training observations are empty")
    t_scores = bridge.build_momentum_t_scores(
        series,
        train_dates,
        test_dates,
        normalized_nav_data=series,
    )
    baseline_metrics = {
        scenario: {
            code: _run_one(
                code,
                test_dates,
                t_scores,
                nav_frames,
                cost_bps=cost,
                base_buy_amount=base_buy_amount,
            )
            for code in codes
        }
        for scenario, cost in COST_SCENARIOS.items()
    }

    rng = np.random.default_rng(seed + 1)
    trial_records: list[dict[str, object]] = []
    for trial in range(trials):
        if factor_selection == "high_ic":
            model = build_high_ic_factor_model(
                observations,
                train_start=train_dates[0],
                train_end_exclusive=test_dates[0],
                n_factors=factor_count,
            )
        else:
            model = build_random_factor_model(
                observations,
                train_start=train_dates[0],
                train_end_exclusive=test_dates[0],
                rng=rng,
                n_factors=factor_count,
            )
        factor_scores = bridge.build_factor_t_scores(
            series,
            test_dates,
            model,
            min_nav=DEFAULT_TRAIN_DAYS,
            cache=snapshot_cache,
            normalized_nav_data=series,
        )
        coverage = bridge.summarize_factor_t_coverage(factor_scores, test_dates)
        scenarios: dict[str, object] = {}
        for scenario, cost in COST_SCENARIOS.items():
            per_fund: dict[str, object] = {}
            for code in codes:
                filtered = _run_one(
                    code,
                    test_dates,
                    t_scores,
                    nav_frames,
                    cost_bps=cost,
                    base_buy_amount=base_buy_amount,
                    factor_scores=factor_scores,
                    factor_model_id=model.model_id,
                )
                baseline = baseline_metrics[scenario][code]
                per_fund[code] = {
                    "baseline_total_return": baseline["total_return"],
                    "factor_total_return": filtered["total_return"],
                    "delta_total_return": float(filtered["total_return"]) - float(baseline["total_return"]),
                    "baseline_trade_count": baseline["trade_count"],
                    "factor_trade_count": filtered["trade_count"],
                    "delta_trade_count": int(filtered["trade_count"]) - int(baseline["trade_count"]),
                    "baseline_mean_cash_ratio": baseline["mean_cash_ratio"],
                    "factor_mean_cash_ratio": filtered["mean_cash_ratio"],
                    "delta_mean_cash_ratio": float(filtered["mean_cash_ratio"]) - float(baseline["mean_cash_ratio"]),
                    "baseline_mean_exposure": baseline["mean_exposure"],
                    "factor_mean_exposure": filtered["mean_exposure"],
                    "delta_mean_exposure": float(filtered["mean_exposure"]) - float(baseline["mean_exposure"]),
                    "baseline_turnover": baseline["turnover"],
                    "factor_turnover": filtered["turnover"],
                    "delta_turnover": float(filtered["turnover"]) - float(baseline["turnover"]),
                    "baseline_total_cost": baseline["total_cost"],
                    "factor_total_cost": filtered["total_cost"],
                    "delta_total_cost": float(filtered["total_cost"]) - float(baseline["total_cost"]),
                    "factor_filter_signal_count": filtered["factor_filter_signal_count"],
                    "factor_filter_pass_count": filtered["factor_filter_pass_count"],
                    "factor_filter_reject_count": filtered["factor_filter_reject_count"],
                    "factor_filter_reason_counts": filtered["factor_filter_reason_counts"],
                    "factor_rejected_risk_exit_count": filtered["factor_rejected_risk_exit_count"],
                }
            deltas = np.asarray([float(row["delta_total_return"]) for row in per_fund.values()])
            factor_signal_counts = np.asarray(
                [int(row["factor_filter_signal_count"]) for row in per_fund.values()],
                dtype=float,
            )
            factor_pass_counts = np.asarray(
                [int(row["factor_filter_pass_count"]) for row in per_fund.values()],
                dtype=float,
            )
            factor_reject_counts = np.asarray(
                [int(row["factor_filter_reject_count"]) for row in per_fund.values()],
                dtype=float,
            )
            reason_counts: dict[str, int] = {}
            for row in per_fund.values():
                for reason, count in row["factor_filter_reason_counts"].items():
                    reason_counts[str(reason)] = reason_counts.get(str(reason), 0) + int(count)
            scenarios[scenario] = {
                "baseline_mean_total_return": float(np.mean([row["baseline_total_return"] for row in per_fund.values()])),
                "factor_mean_total_return": float(np.mean([row["factor_total_return"] for row in per_fund.values()])),
                "mean_delta_total_return": float(np.mean(deltas)),
                "median_delta_total_return": float(np.median(deltas)),
                "positive_delta_fund_ratio": float(np.mean(deltas > 0)),
                "mean_delta_trade_count": float(
                    np.mean([int(row["delta_trade_count"]) for row in per_fund.values()])
                ),
                "mean_delta_mean_cash_ratio": float(
                    np.mean([float(row["delta_mean_cash_ratio"]) for row in per_fund.values()])
                ),
                "mean_delta_mean_exposure": float(
                    np.mean([float(row["delta_mean_exposure"]) for row in per_fund.values()])
                ),
                "mean_delta_turnover": float(
                    np.mean([float(row["delta_turnover"]) for row in per_fund.values()])
                ),
                "factor_filter_signal_count": int(np.sum(factor_signal_counts)),
                "factor_filter_pass_count": int(np.sum(factor_pass_counts)),
                "factor_filter_reject_count": int(np.sum(factor_reject_counts)),
                "factor_filter_reason_counts": reason_counts,
                "mean_rejected_risk_exit_count": float(np.mean([row["factor_rejected_risk_exit_count"] for row in per_fund.values()])),
                "per_fund": per_fund,
            }
        trial_records.append(
            {
                "trial": trial,
                "model_id": model.model_id,
                "selected_factors": sorted(model.weights),
                "weights": model.weights,
                "factor_ic_stats": [
                    {
                        "factor": stat.factor,
                        "mean_ic": stat.mean_ic,
                        "ic_std": stat.ic_std,
                        "icir": stat.icir,
                        "n_dates": stat.n_dates,
                        "n_observations": stat.n_observations,
                    }
                    for stat in model.stats
                ],
                "train_score_count": len(model.train_score_distribution),
                "train_score_distribution_summary": bridge.summarize_factor_t_distribution(
                    model.train_score_distribution
                ),
                "factor_t_coverage": coverage,
                "scenarios": scenarios,
            }
        )

    return {
        "artifact_type": "RESEARCH_RANDOM_QDII_FACTOR_T",
        "research_only": True,
        "gate_unlock": False,
        "shadow_allowed": False,
        "optimization_allowed": False,
        "production_allowed": False,
        "seed": seed,
        "initial_cash": DEFAULT_INITIAL_CASH,
        "base_buy_amount": base_buy_amount,
        "exposure_variant": (
            "current_t_default"
            if math.isclose(base_buy_amount, DEFAULT_BASE_BUY_AMOUNT)
            else "exposure_sensitivity_only"
        ),
        "funds": [{"code": code, "name": name} for code, name in selected],
        "train_dates": [train_dates[0], train_dates[-1]],
        "test_dates": [test_dates[0], test_dates[-1]],
        "train_days": len(train_dates),
        "test_days": len(test_dates),
        "factor_selection": factor_selection,
        "factor_selection_criterion": (
            "training_abs_mean_ic_then_abs_icir_signed_mean_ic_weights"
            if factor_selection == "high_ic"
            else "random_direction_aware_weights"
        ),
        "factor_count": factor_count,
        "factor_pool": list(
            bridge.NAV_FACTOR_NAMES if factor_selection == "high_ic" else RANDOM_FACTOR_POOL
        ),
        "factor_polarity": "low_is_buy_high_is_sell",
        "thresholds": {"factor_buy_max": 35.0, "factor_sell_min": 65.0},
        "t_score_intent_summary": summarize_t_score_intents(t_scores, test_dates),
        "cost_scenarios_bps": COST_SCENARIOS,
        "trials": trial_records,
    }


def run_walk_forward_experiment(
    *,
    seed: int = DEFAULT_SEED,
    fund_count: int = DEFAULT_FUND_COUNT,
    factor_count: int = DEFAULT_FACTOR_COUNT,
    min_rows: int = DEFAULT_MIN_ROWS,
    train_days: int = DEFAULT_TRAIN_DAYS,
    test_days: int = DEFAULT_TEST_DAYS,
    step_days: int = DEFAULT_TEST_DAYS,
    holdout_fraction: float = 0.20,
    min_oos_windows: int = 8,
    base_buy_amount: float = 1000.0,
    nav_dir: Path = Path("data/historical/nav"),
    universe_path: Path = Path("data/historical/funds_universe.csv"),
    out_dir: Path | None = None,
) -> dict[str, object]:
    """Run the fixed high-IC rule over rolling OOS folds plus one holdout.

    The factor rule is fixed before the run: select by absolute mean training
    IC, break ties by absolute ICIR, and use signed mean-IC weights.  The
    final holdout is represented by the bridge as a separate fold and is
    excluded from all OOS summaries.
    """

    if factor_count <= 0:
        raise ValueError("factor_count must be positive")
    if train_days <= 0 or test_days <= 0 or step_days <= 0:
        raise ValueError("train_days, test_days, and step_days must be positive")
    if min_oos_windows <= 0:
        raise ValueError("min_oos_windows must be positive")

    selected = select_qdii_codes(
        universe_path,
        nav_dir,
        seed=seed,
        count=fund_count,
        min_rows=min_rows,
    )
    codes = [code for code, _ in selected]
    nav_frames = bridge._load_nav_inputs(codes, DEFAULT_RETURN_BASIS, nav_dir=nav_dir)
    if set(nav_frames) != set(codes):
        raise ValueError(f"NAV load incomplete: expected={codes}, actual={sorted(nav_frames)}")

    normalized = bridge.normalize_nav_data(nav_frames)
    common_dates = sorted(set.intersection(*(set(nav.index) for nav in normalized.values())))
    required = train_days + test_days
    if len(common_dates) < required:
        raise ValueError(f"only {len(common_dates)} common dates, need {required}")
    common_nav_data = nav_frames

    config = bridge.BridgeConfig(
        train_days=train_days,
        test_days=test_days,
        step_days=step_days,
        top_k_factors=factor_count,
        selection_metric="mean_ic",
        holdout_fraction=holdout_fraction,
        min_oos_windows=min_oos_windows,
        required_cohort_size=fund_count,
        initial_cash=DEFAULT_INITIAL_CASH,
        base_buy_amount=base_buy_amount,
        return_basis=DEFAULT_RETURN_BASIS,
    )
    result = bridge.run_research(
        common_nav_data,
        config=config,
        date_calendar=common_dates,
        enforce_cohort=False,
        retain_daily_scenarios=("base",),
    )
    result = dict(result)
    holdout_folds = [
        fold for fold in result.get("folds", [])
        if isinstance(fold, Mapping) and fold.get("holdout") is True
    ]
    if len(holdout_folds) != 1:
        raise RuntimeError("walk-forward run did not produce exactly one final holdout")
    holdout = holdout_folds[0]
    result.update(
        {
            "artifact_type": "RESEARCH_QDII_FACTOR_T_WALK_FORWARD",
            "seed": seed,
            "funds": [{"code": code, "name": name} for code, name in selected],
            "common_observation_count": len(common_dates),
            "common_date_range": {
                "start": common_dates[0].strftime("%Y-%m-%d"),
                "end": common_dates[-1].strftime("%Y-%m-%d"),
            },
            "selection": {
                "mode": "high_ic",
                "criterion": "absolute_mean_ic_then_absolute_icir",
                "weights": "signed_mean_ic_normalized_by_absolute_sum",
                "factor_count": factor_count,
                "fit_scope": "each_training_fold_only",
                "thresholds": {
                    "factor_buy_max": config.factor_buy_max,
                    "factor_sell_min": config.factor_sell_min,
                },
            },
            "final_holdout": {
                "fold_id": holdout["fold_id"],
                "train_end_exclusive": holdout["test_dates"][0],
                "test_dates": [holdout["test_dates"][0], holdout["test_dates"][-1]],
                "untouched_by_model_selection": True,
                "included_in_oos_summaries": False,
            },
            "base_buy_amount": base_buy_amount,
        }
    )
    if out_dir is not None:
        cohort = {
            "lane": "bounded_qdii_walk_forward",
            "status": "READY_FOR_RESEARCH",
            "eligible_count": len(codes),
            "eligible_codes": codes,
            "required_cohort_size": fund_count,
            "minimum_observations": config.minimum_observations,
            "criteria": {
                "minimum_history_years": config.minimum_history_years,
                "minimum_observations": config.minimum_observations,
            },
        }
        manifest = bridge.build_manifest(
            common_nav_data,
            config=config,
            start=common_dates[0],
            end=common_dates[-1],
            cohort=cohort,
            retain_daily_scenarios=("base",),
        )
        result["manifest_sha256"] = manifest["manifest_sha256"]
        bridge.write_research_outputs(manifest, result, out_dir)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Research-only random QDII factor/T experiment")
    parser.add_argument(
        "--walk-forward",
        action="store_true",
        help="run the fixed high-IC rule over rolling OOS folds plus one holdout",
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--fund-count", type=int, default=DEFAULT_FUND_COUNT)
    parser.add_argument("--trials", type=int, default=DEFAULT_TRIALS)
    parser.add_argument("--test-days", type=int, default=DEFAULT_TEST_DAYS)
    parser.add_argument("--factor-selection", choices=FACTOR_SELECTION_MODES, default="random")
    parser.add_argument("--factor-count", type=int, default=DEFAULT_FACTOR_COUNT)
    parser.add_argument("--base-buy-amount", type=float, default=DEFAULT_BASE_BUY_AMOUNT)
    parser.add_argument("--walk-forward-base-buy-amount", type=float, default=1000.0)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--train-days", type=int, default=DEFAULT_TRAIN_DAYS)
    parser.add_argument("--step-days", type=int, default=DEFAULT_TEST_DAYS)
    parser.add_argument("--holdout-fraction", type=float, default=0.20)
    parser.add_argument("--min-oos-windows", type=int, default=8)
    parser.add_argument("--walk-forward-out-dir", type=Path, default=DEFAULT_WALK_FORWARD_OUT)
    args = parser.parse_args()
    if args.walk_forward:
        if args.factor_selection != "high_ic":
            parser.error("--walk-forward requires --factor-selection high_ic")
        result = run_walk_forward_experiment(
            seed=args.seed,
            fund_count=args.fund_count,
            factor_count=args.factor_count,
            test_days=args.test_days,
            train_days=args.train_days,
            step_days=args.step_days,
            holdout_fraction=args.holdout_fraction,
            min_oos_windows=args.min_oos_windows,
            base_buy_amount=args.walk_forward_base_buy_amount,
            out_dir=args.walk_forward_out_dir,
        )
        print(
            json.dumps(
                {
                    "path": str(args.walk_forward_out_dir),
                    "status": result.get("status"),
                    "oos_windows": sum(
                        1
                        for fold in result.get("folds", [])
                        if not fold.get("holdout")
                    ),
                    "holdout": result.get("final_holdout"),
                    "canonical_result_hash": bridge.build_result_hash(result),
                    "research_only": True,
                    "gate_unlock": False,
                    "production_allowed": False,
                },
                ensure_ascii=False,
            )
        )
        return 0
    result = run_experiment(
        seed=args.seed,
        fund_count=args.fund_count,
        trials=args.trials,
        test_days=args.test_days,
        factor_selection=args.factor_selection,
        factor_count=args.factor_count,
        base_buy_amount=args.base_buy_amount,
    )
    output_path = bridge._assert_tmp_output(args.out)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    base = result["trials"][0]["scenarios"]["base"]
    print(json.dumps({"path": str(output_path), "funds": result["funds"], "first_trial_base": base}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
