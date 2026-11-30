from __future__ import annotations

import numpy as np
import pandas as pd

from core.trading import engine as trading_engine
from core.trading.signal import evaluate_factor_t_filter
from scripts import research_factor_t_bridge as bridge


def _nav_frame(values: list[float]) -> pd.DataFrame:
    dates = pd.date_range("2026-07-01", periods=len(values), freq="D")
    return pd.DataFrame({"date": dates, "nav": values})


def _trades(results):
    return [trade for day in results for trade in day.trades]


def test_factor_filter_accepts_polarity_and_fails_closed() -> None:
    assert evaluate_factor_t_filter("buy", 34.9).reason == "factor_pass"
    assert evaluate_factor_t_filter("sell", 65.1).reason == "factor_pass"
    assert evaluate_factor_t_filter("buy", 35.0).reason == "factor_buy_not_confirmed"
    assert evaluate_factor_t_filter("sell", 65.0).reason == "factor_sell_not_confirmed"

    missing = evaluate_factor_t_filter("buy", None)
    assert missing.passed is False
    assert missing.reasons == ("factor_missing",)

    for value in (float("nan"), float("inf"), -0.1, 100.1, "not-a-score"):
        decision = evaluate_factor_t_filter("sell", value)
        assert decision.passed is False
        assert "factor_missing" in decision.reasons
        assert "factor_invalid" in decision.reasons


def test_factor_filter_keeps_original_t_intent_and_checks_only_signal_date() -> None:
    frame = _nav_frame([1.0, 1.1, 1.0, 1.0])
    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1_000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
        factor_t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-03": 60.0}},
        factor_model_id="fixture-model",
        nav_data={"TEST": frame},
    )

    trades = _trades(results)
    assert [trade.action for trade in trades] == ["buy"]
    assert trades[0].date == "2026-07-02"
    assert results[1].diagnostics["executed_factor_filter_by_code"]["TEST"]["reason"] == "factor_pass"
    rejected = results[2].diagnostics["factor_rejected_signals"]
    assert rejected[0]["reason"] == "factor_sell_not_confirmed"
    assert rejected[0]["signal_date"] == "2026-07-03"
    assert results[2].diagnostics["factor_filter_reason_counts"]["factor_sell_not_confirmed"] == 1
    assert results[2].diagnostics["assumptions"]["factor_model_id"] == "fixture-model"


def test_factor_filter_rejects_stop_loss_and_take_profit() -> None:
    stop_results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1_000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        t_scores={"TEST": {"2026-07-01": 20.0}},
        factor_t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-04": 50.0}},
        nav_data={"TEST": _nav_frame([1.0, 1.0, 0.87, 0.87])},
    )
    stop_rejection = stop_results[-1].diagnostics["factor_rejected_signals"][0]
    assert "止损" in stop_rejection["signal_reason"]
    assert stop_rejection["risk_exit"] is True
    assert stop_results[-1].diagnostics["factor_rejected_risk_exit_count"] == 1
    assert [trade.action for trade in _trades(stop_results)] == ["buy"]

    take_profit_results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1_000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        t_scores={"TEST": {"2026-07-01": 20.0}},
        factor_t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-04": 50.0}},
        nav_data={"TEST": _nav_frame([1.0, 1.0, 1.1, 1.1])},
    )
    take_profit_rejection = take_profit_results[-1].diagnostics["factor_rejected_signals"][0]
    assert "止盈" in take_profit_rejection["signal_reason"]
    assert take_profit_rejection["risk_exit"] is True
    assert [trade.action for trade in _trades(take_profit_results)] == ["buy"]


def test_factor_filter_disabled_preserves_t_results() -> None:
    kwargs = {
        "fund_codes": ["TEST"],
        "date_range": ("2026-07-01", "2026-07-04"),
        "initial_cash": 1_000.0,
        "base_buy_amount": 100.0,
        "cost_bps": 0.0,
        "redeem_cost_bps": 0.0,
        "t_scores": {"TEST": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
        "nav_data": {"TEST": _nav_frame([1.0, 1.1, 1.0, 1.0])},
    }
    omitted = trading_engine.run_t_trading(**kwargs)
    explicit_none = trading_engine.run_t_trading(**kwargs, factor_t_scores=None)
    assert [(day.date, day.portfolio_value, day.cash) for day in omitted] == [
        (day.date, day.portfolio_value, day.cash) for day in explicit_none
    ]
    assert [
        (trade.date, trade.action, trade.amount, trade.shares, trade.cost)
        for trade in _trades(omitted)
    ] == [
        (trade.date, trade.action, trade.amount, trade.shares, trade.cost)
        for trade in _trades(explicit_none)
    ]


def test_factor_threshold_grid_is_training_only_and_never_selects() -> None:
    grid = bridge.build_factor_threshold_grid(np.linspace(-2.0, 2.0, 101))
    assert grid[0]["threshold_id"] == "baseline_35_65"
    assert grid[0]["role"] == "baseline"
    candidates = [row for row in grid if row["role"] == "training_percentile_candidate"]
    assert {row["buy_percentile"] for row in candidates} <= set(bridge.FACTOR_BUY_PERCENTILES)
    assert {row["sell_percentile"] for row in candidates} <= set(bridge.FACTOR_SELL_PERCENTILES)
    assert all(row["factor_buy_max"] < row["factor_sell_min"] for row in grid)
    assert all("test" not in row for row in grid)

    model = bridge.FactorModel(
        weights={"mom_1m": 1.0},
        transforms={
            "mom_1m": bridge.FactorTransform(
                center=0.0,
                scale=1.0,
                q_low=-10.0,
                q_high=10.0,
            )
        },
        stats=(),
        train_score_distribution=tuple(np.linspace(-2.0, 2.0, 101)),
        train_start="2020-01-01",
        train_end_exclusive="2021-01-01",
    )
    assert model.model_id == bridge.factor_model_id(model)
    assert bridge.summarize_factor_t_distribution(model.train_score_distribution)["count"] == 101


def test_threshold_rows_report_relative_no_factor_metrics_without_selection() -> None:
    baseline = {
        "total_return": 0.01,
        "sharpe": 0.2,
        "calmar": 0.3,
        "max_drawdown": -0.05,
        "turnover": 0.1,
        "mean_cash_ratio": 0.4,
        "trade_count": 2,
        "factor_rejected_risk_exit_count": 0,
    }
    filtered = {**baseline, "total_return": 0.015, "trade_count": 1}
    delta = bridge.relative_to_no_factor_baseline(filtered, baseline)
    assert abs(delta["relative_no_factor_total_return"] - 0.005) < 1e-12
    assert delta["relative_no_factor_trade_count"] == -1.0

    rows = [
        {
            "comparison_role": "factor_filter",
            "cost_scenario": "base",
            "holdout": False,
            "threshold_id": "baseline_35_65",
            "threshold_role": "baseline",
            "metrics": {**delta},
        }
    ]
    summary = bridge.summarize_factor_threshold_grid(rows)
    assert summary[0]["selection_status"] == "baseline_saved"
    assert abs(summary[0]["mean_relative_no_factor_total_return"] - 0.005) < 1e-12
