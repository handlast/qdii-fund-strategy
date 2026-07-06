from __future__ import annotations

from pathlib import Path

import pandas as pd

from core.config import BacktestConfig, StrategySpec
import strategies.daily_strategy as daily_strategy
from strategies.daily_strategy import run_backtest, run_strategy


def _cfg(**overrides) -> BacktestConfig:
    values = {
        "fund_code": "012922",
        "fixed_amount": 10.0,
        "min_dynamic_amount": 10.0,
        "max_dynamic_amount": 20.0,
        "signal_lag_days": 0,
        "fund_nav_signal_lag_days": 0,
        "fee_rate": 0.0,
        "output_prefix": "unit",
    }
    values.update(overrides)
    return BacktestConfig(**values)


def _scored(dates: list[str] | None = None, execution_scores: list[float] | None = None) -> pd.DataFrame:
    dates = dates or ["2026-01-02"]
    execution_scores = execution_scores or [100.0] * len(dates)
    return pd.DataFrame(
        {
            "date": pd.to_datetime(dates),
            "nav": [1.0] * len(dates),
            "score": execution_scores,
            "execution_score": execution_scores,
        }
    )


def _constraints(
    dates: list[str],
    statuses: list[str] | None = None,
    limits: list[float] | None = None,
    mins: list[float] | None = None,
    fund_codes: list[str] | None = None,
) -> pd.DataFrame:
    n = len(dates)
    return pd.DataFrame(
        {
            "date": pd.to_datetime(dates),
            "fund_code": fund_codes or ["012922"] * n,
            "purchase_status": statuses or ["开放申购"] * n,
            "daily_purchase_limit": limits or [1000.0] * n,
            "min_purchase_amount": mins or [1.0] * n,
        }
    )


def test_paused_purchase_sets_amount_cash_flow_and_shares_to_zero() -> None:
    cfg = _cfg()
    constraints = _constraints(["2026-01-02"], statuses=["暂停申购"])

    _, daily = run_strategy(
        _scored(),
        StrategySpec(name="dynamic", mode="dynamic"),
        cfg,
        purchase_constraints=constraints,
    )

    row = daily.iloc[0]
    assert row["model_amount"] == 20.0
    assert row["amount"] == 0.0
    assert row["cash_flow"] == 0.0
    assert row["shares_bought"] == 0.0
    assert bool(row["blocked_by_purchase_status"]) is True
    assert "暂停申购" in row["purchase_skip_reason"]


def test_daily_purchase_limit_caps_before_cash_budget() -> None:
    cfg = _cfg(cash_budget=10.0)
    constraints = _constraints(["2026-01-02"], limits=[8.0], mins=[1.0])

    _, daily = run_strategy(
        _scored(),
        StrategySpec(name="dynamic", mode="dynamic"),
        cfg,
        purchase_constraints=constraints,
    )

    row = daily.iloc[0]
    assert row["amount"] == 8.0
    assert row["budget_remaining"] == 2.0
    assert bool(row["capped_by_daily_limit"]) is True
    assert bool(row["capped_by_cash_budget"]) is False


def test_min_purchase_runs_after_cash_budget_and_does_not_consume_budget() -> None:
    cfg = _cfg(cash_budget=15.0)
    scored = _scored(["2026-01-02", "2026-01-05"])
    constraints = _constraints(
        ["2026-01-02", "2026-01-05"],
        limits=[100.0, 100.0],
        mins=[18.0, 1.0],
    )

    _, daily = run_strategy(
        scored,
        StrategySpec(name="dynamic", mode="dynamic"),
        cfg,
        purchase_constraints=constraints,
    )

    first = daily.iloc[0]
    second = daily.iloc[1]
    assert first["amount"] == 0.0
    assert first["cash_flow"] == 0.0
    assert first["shares_bought"] == 0.0
    assert first["budget_remaining"] == 15.0
    assert bool(first["blocked_by_min_purchase"]) is True
    assert second["amount"] == 15.0
    assert second["budget_remaining"] == 0.0


def test_purchase_constraints_filter_by_fund_code() -> None:
    cfg = _cfg()
    constraints = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-01-02", "2026-01-02"]),
            "fund_code": ["999999", "012922"],
            "purchase_status": ["暂停申购", "开放申购"],
            "daily_purchase_limit": [1.0, 9.0],
            "min_purchase_amount": [1.0, 1.0],
        }
    )

    _, daily = run_strategy(
        _scored(),
        StrategySpec(name="dynamic", mode="dynamic"),
        cfg,
        purchase_constraints=constraints,
    )

    row = daily.iloc[0]
    assert row["amount"] == 9.0
    assert row["purchase_constraint_fund_code"] == "012922"
    assert bool(row["blocked_by_purchase_status"]) is False
    assert bool(row["capped_by_daily_limit"]) is True


def test_purchase_constraints_none_preserves_old_run_strategy_result() -> None:
    cfg = _cfg(cash_budget=25.0)
    scored = _scored(["2026-01-02", "2026-01-05"])
    spec = StrategySpec(name="dynamic", mode="dynamic")

    summary_old, daily_old = run_strategy(scored, spec, cfg)
    summary_none, daily_none = run_strategy(scored, spec, cfg, purchase_constraints=None)

    pd.testing.assert_series_equal(pd.Series(summary_none), pd.Series(summary_old), check_names=False)
    pd.testing.assert_frame_equal(daily_none, daily_old)
    assert "model_amount" not in daily_none.columns


def test_run_backtest_passes_constraints_to_all_strategies() -> None:
    cfg = _cfg()
    scored = _scored(["2026-01-02", "2026-01-05"])
    constraints = _constraints(
        ["2026-01-02", "2026-01-05"],
        statuses=["暂停申购", "关闭申购"],
    )

    _, daily = run_backtest(scored, cfg, purchase_constraints=constraints)

    assert daily["strategy"].nunique() == 4
    assert daily.groupby("strategy")["amount"].sum().eq(0.0).all()
    assert daily["blocked_by_purchase_status"].all()
    assert "model_amount" in daily.columns


def test_save_outputs_does_not_recap_historical_daily_backtest(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(daily_strategy, "RESULTS_DIR", tmp_path)
    scored = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-01-02", "2026-01-05"]),
            "nav": [1.0, 1.0],
            "score": [100.0, 100.0],
            "execution_score": [100.0, 100.0],
            "pause_dynamic_amount": [20.0, 20.0],
            "pause_state": ["正常动态", "正常动态"],
            "pause_reason": ["", ""],
        }
    )
    summary = pd.DataFrame([{"策略": "dynamic", "投入本金": 20.0, "期末市值": 20.0}])
    daily = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-01-02", "2026-01-05"]),
            "amount": [0.0, 20.0],
            "cash_flow": [0.0, 20.0],
            "invested": [0.0, 20.0],
            "market_value": [0.0, 20.0],
            "portfolio_return": [float("nan"), 0.0],
        }
    )
    cfg = _cfg(output_prefix="save_test")

    daily_strategy.save_outputs(
        scored,
        summary,
        daily,
        cfg,
        purchase_status={
            "purchase_status": "开放申购",
            "daily_purchase_limit": 5.0,
            "min_purchase_amount": 1.0,
        },
    )

    saved_daily = pd.read_csv(tmp_path / "save_test_012922_daily_backtest.csv")
    assert saved_daily["amount"].tolist() == [0.0, 20.0]
