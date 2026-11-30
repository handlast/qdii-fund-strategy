from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import BacktestConfig
from core.trading import engine as trading_engine
from core.trading.position import Position, Trade
from scripts import research_dca_t_bridge as bridge
from strategies import daily_strategy


def test_dca_execution_score_maps_to_research_t_score_opposite_polarity() -> None:
    assert bridge.dca_execution_score_to_research_t_score(80.0) == 20.0
    assert bridge.dca_execution_score_to_research_t_score(20.0) == 80.0


def test_build_research_t_scores_uses_lagged_execution_score_column() -> None:
    scored = pd.DataFrame(
        {
            "date": ["2026-07-01", "2026-07-02"],
            "execution_score": [80.0, 20.0],
            "score": [10.0, 90.0],
        }
    )

    out = bridge.build_research_t_scores_from_scored(scored, "TEST")

    assert out == {"TEST": {"2026-07-01": 20.0, "2026-07-02": 80.0}}


def test_research_transform_does_not_change_buy_amount() -> None:
    scored = pd.DataFrame(
        {
            "date": ["2026-07-01", "2026-07-02"],
            "execution_score": [80.0, 20.0],
            "buy_amount": [12.0, 5.0],
        }
    )

    before = scored["buy_amount"].copy()
    bridge.build_research_t_scores_from_scored(scored, "TEST")

    pd.testing.assert_series_equal(scored["buy_amount"], before)


def test_summarize_results_reports_complete_research_metrics() -> None:
    trade = Trade(
        date="2026-07-02",
        code="TEST",
        action="buy",
        amount=100.0,
        shares=100.0,
        nav=10.0,
        cost=0.2,
        reason="buy",
    )
    position = Position(
        code="TEST",
        name="TEST",
        shares=100.0,
        cost_basis=10.0,
        current_nav=10.0,
        max_nav=10.0,
    )
    results = [
        bridge.DayResult("2026-07-01", 1000.0, 1000.0, {}, [], 0.0, {}),
        bridge.DayResult("2026-07-02", 1100.0, 100.0, {"TEST": position}, [trade], 0.1, {}),
        bridge.DayResult("2026-07-03", 1050.0, 100.0, {"TEST": position}, [], -0.0454545, {}),
    ]

    row = bridge.summarize_results(results, 1000.0).iloc[0]

    assert bool(row["research_only"]) is True
    assert row["backtest_credibility"] == "blocked"
    assert row["n_days"] == 3
    assert row["pnl"] == 50.0
    assert abs(row["total_return"] - 0.05) < 1e-12
    assert row["annualized_return"] > row["total_return"]
    assert row["sharpe"] > 0.0
    assert row["max_drawdown"] < 0.0
    assert row["win_rate"] == 1 / 3
    assert row["exposure_days"] == 2
    assert row["mean_exposure"] > 0.0
    assert row["total_trade_amount"] == 100.0
    assert row["turnover"] == 0.1
    assert row["total_cost"] == 0.2


def test_summarize_results_empty_and_single_day_are_finite() -> None:
    empty = bridge.summarize_results([], 1000.0).iloc[0]
    assert empty["n_days"] == 0
    assert empty["total_return"] == 0.0
    assert empty["annualized_return"] == 0.0
    assert empty["sharpe"] == 0.0
    assert empty["mean_cash_ratio"] == 1.0

    single = bridge.summarize_results(
        [bridge.DayResult("2026-07-01", 1010.0, 1010.0, {}, [], 0.01, {})],
        1000.0,
    ).iloc[0]
    assert single["n_days"] == 1
    assert single["sharpe"] == 0.0
    assert pd.notna(single["annualized_return"])
    assert pd.notna(single["calmar"])


def test_default_research_output_is_tmp_only() -> None:
    bridge.DEFAULT_RESEARCH_DIR.resolve().relative_to(Path("D:/tmp").resolve())


def test_run_research_bridge_passes_transformed_t_scores(monkeypatch) -> None:
    scored = pd.DataFrame(
        {
            "date": ["2026-07-01", "2026-07-02"],
            "execution_score": [80.0, 20.0],
        }
    )
    captured = {}

    def fake_run_t_trading(fund_codes, date_range, initial_cash=100000.0, *, base_buy_amount=10.0, t_scores=None, **kwargs):
        captured["fund_codes"] = fund_codes
        captured["date_range"] = date_range
        captured["t_scores"] = t_scores
        captured["kwargs"] = kwargs
        return []

    monkeypatch.setattr(bridge, "run_t_trading", fake_run_t_trading)

    bridge.run_research_bridge(
        scored,
        "TEST",
        ("2026-07-01", "2026-07-02"),
        t_buy_score=30.0,
        t_sell_score=70.0,
        diagnostics=False,
    )

    assert captured["fund_codes"] == ["TEST"]
    assert captured["date_range"] == ("2026-07-01", "2026-07-02")
    assert captured["t_scores"] == {"TEST": {"2026-07-01": 20.0, "2026-07-02": 80.0}}
    assert captured["kwargs"]["t_buy_score"] == 30.0
    assert captured["kwargs"]["t_sell_score"] == 70.0


def test_research_bridge_transformed_signal_executes_on_next_nav_day(monkeypatch) -> None:
    scored = pd.DataFrame(
        {
            "date": ["2026-07-01"],
            "execution_score": [80.0],
        }
    )
    nav_df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-01", "2026-07-02"]),
            "nav": [1.0, 1.1],
        }
    )

    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results, research_t_scores = bridge.run_research_bridge(
        scored,
        "TEST",
        ("2026-07-01", "2026-07-02"),
        initial_cash=1000.0,
        base_buy_amount=110.0,
        cost_bps=0.0,
        diagnostics=False,
    )

    trades = [trade for day in results for trade in day.trades]
    assert research_t_scores == {"TEST": {"2026-07-01": 20.0}}
    assert len(trades) == 1
    assert trades[0].date == "2026-07-02"
    assert trades[0].nav == 1.1
    assert abs(trades[0].shares - 100.0) < 1e-12


def test_research_bridge_neutral_toy_score_produces_no_action(monkeypatch) -> None:
    """Research-only timing/plumbing evidence only; not return credibility."""
    scored = pd.DataFrame(
        {
            "date": ["2026-07-01"],
            "execution_score": [50.0],
        }
    )
    nav_df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-01", "2026-07-02"]),
            "nav": [1.0, 1.1],
        }
    )

    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: nav_df)

    results, research_t_scores = bridge.run_research_bridge(
        scored,
        "TEST",
        ("2026-07-01", "2026-07-02"),
        initial_cash=1000.0,
        base_buy_amount=110.0,
        cost_bps=0.0,
        diagnostics=False,
    )

    trades = [trade for day in results for trade in day.trades]
    assert research_t_scores == {"TEST": {"2026-07-01": 50.0}}
    assert trades == []


def test_diagnostics_counts_known_buy_sell_triggers() -> None:
    scored = pd.DataFrame(
        {
            "date": ["2026-07-01", "2026-07-02", "2026-07-03"],
            "execution_score": [80.0, 20.0, 55.0],
        }
    )
    nav_df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-01", "2026-07-02", "2026-07-03"]),
            "nav": [1.0, 1.01, 1.02],
        }
    )

    diagnostics, summary = bridge.build_research_t_score_diagnostics(
        scored,
        "TEST",
        ("2026-07-01", "2026-07-03"),
        nav_df=nav_df,
    )

    coverage = summary["trigger_coverage"]
    effective = summary["effective_trigger_coverage"]
    assert coverage["score_count"] == 3
    assert coverage["buy_trigger_count"] == 1
    assert coverage["sell_trigger_count"] == 1
    assert abs(coverage["buy_trigger_ratio"] - 1 / 3) < 1e-12
    assert effective == coverage
    assert bool(diagnostics.loc[diagnostics["date"].eq("2026-07-01"), "buy_trigger"].iloc[0]) is True
    assert bool(diagnostics.loc[diagnostics["date"].eq("2026-07-02"), "sell_trigger"].iloc[0]) is True


def test_no_low_score_entry_reports_no_entry_trigger() -> None:
    scored = pd.DataFrame(
        {
            "date": ["2026-07-01", "2026-07-02"],
            "execution_score": [20.0, 40.0],
        }
    )
    nav_df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-01", "2026-07-02"]),
            "nav": [1.0, 1.01],
        }
    )

    _, summary = bridge.build_research_t_score_diagnostics(
        scored,
        "TEST",
        ("2026-07-01", "2026-07-02"),
        nav_df=nav_df,
    )
    summary = bridge.add_trade_outcome_to_diagnostics(summary, [])

    assert summary["effective_trigger_coverage"]["buy_trigger_count"] == 0
    assert summary["effective_trigger_coverage"]["sell_trigger_count"] == 1
    assert summary["trade_outcome"]["direct_cause"].startswith("no_entry_trigger")


def test_diagnostics_reports_nav_date_mismatch() -> None:
    scored = pd.DataFrame(
        {
            "date": ["2026-07-01", "2026-07-02"],
            "execution_score": [80.0, 75.0],
        }
    )
    nav_df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-03", "2026-07-04"]),
            "nav": [1.0, 1.01],
        }
    )

    _, summary = bridge.build_research_t_score_diagnostics(
        scored,
        "TEST",
        ("2026-07-01", "2026-07-04"),
        nav_df=nav_df,
    )
    summary = bridge.add_trade_outcome_to_diagnostics(summary, [])

    assert summary["date_coverage"]["nav_missing_count"] == 2
    assert summary["date_coverage"]["effective_score_trading_day_count"] == 0
    assert summary["date_coverage"]["nav_trading_days_without_score_count"] == 2
    assert summary["trade_outcome"]["direct_cause"] == "score_nav_date_mismatch"


def test_threshold_grid_keeps_only_buy_less_than_sell() -> None:
    grid = bridge.build_threshold_grid((50.0, 60.0), (55.0, 60.0))

    assert grid == [(50.0, 55.0), (50.0, 60.0)]
    assert all(buy < sell for buy, sell in grid)


def test_threshold_grid_outputs_all_legal_combinations(tmp_path: Path, monkeypatch) -> None:
    scored = pd.DataFrame(
        {
            "date": ["2026-07-01", "2026-07-02", "2026-07-03"],
            "execution_score": [50.0, 48.0, 40.0],
        }
    )
    nav_df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-01", "2026-07-02", "2026-07-03"]),
            "nav": [1.0, 1.01, 1.02],
        }
    )

    def fake_load_fund_nav(code):
        return nav_df

    def fake_run_t_trading(
        fund_codes,
        date_range,
        initial_cash=100000.0,
        *,
        base_buy_amount=10.0,
        t_scores=None,
        **kwargs,
    ):
        return []

    monkeypatch.setattr(bridge, "load_fund_nav", fake_load_fund_nav)
    monkeypatch.setattr(bridge, "run_t_trading", fake_run_t_trading)

    grid = bridge.run_threshold_grid(
        scored,
        "TEST",
        ("2026-07-01", "2026-07-03"),
        buy_grid=(50.0, 60.0),
        sell_grid=(55.0, 60.0),
        out_dir=tmp_path,
    )

    assert len(grid) == 2
    assert set(zip(grid["t_buy_score"], grid["t_sell_score"], strict=False)) == {
        (50.0, 55.0),
        (50.0, 60.0),
    }
    assert (tmp_path / "TEST_threshold_grid.csv").exists()
    assert (tmp_path / "TEST_threshold_grid_summary.json").exists()


def test_threshold_grid_counts_nonzero_buy_triggers(monkeypatch) -> None:
    scored = pd.DataFrame(
        {
            "date": ["2026-07-01", "2026-07-02", "2026-07-03"],
            "execution_score": [55.0, 45.0, 40.0],
        }
    )
    nav_df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-01", "2026-07-02", "2026-07-03"]),
            "nav": [1.0, 1.01, 1.02],
        }
    )

    def fake_load_fund_nav(code):
        return nav_df

    def fake_run_t_trading(
        fund_codes,
        date_range,
        initial_cash=100000.0,
        *,
        base_buy_amount=10.0,
        t_scores=None,
        **kwargs,
    ):
        return []

    monkeypatch.setattr(bridge, "load_fund_nav", fake_load_fund_nav)
    monkeypatch.setattr(bridge, "run_t_trading", fake_run_t_trading)

    grid = bridge.run_threshold_grid(
        scored,
        "TEST",
        ("2026-07-01", "2026-07-03"),
        buy_grid=(50.0,),
        sell_grid=(60.0,),
    )

    row = grid.iloc[0]
    assert row["buy_trigger_count"] == 1
    assert abs(row["buy_trigger_rate"] - 1 / 3) < 1e-12


def test_threshold_grid_keeps_zero_trade_reason(monkeypatch) -> None:
    scored = pd.DataFrame(
        {
            "date": ["2026-07-01", "2026-07-02"],
            "execution_score": [40.0, 30.0],
        }
    )
    nav_df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-01", "2026-07-02"]),
            "nav": [1.0, 1.01],
        }
    )

    def fake_load_fund_nav(code):
        return nav_df

    def fake_run_t_trading(
        fund_codes,
        date_range,
        initial_cash=100000.0,
        *,
        base_buy_amount=10.0,
        t_scores=None,
        **kwargs,
    ):
        return []

    monkeypatch.setattr(bridge, "load_fund_nav", fake_load_fund_nav)
    monkeypatch.setattr(bridge, "run_t_trading", fake_run_t_trading)

    grid = bridge.run_threshold_grid(
        scored,
        "TEST",
        ("2026-07-01", "2026-07-02"),
        buy_grid=(50.0,),
        sell_grid=(60.0,),
    )

    row = grid.iloc[0]
    assert row["n_trades"] == 0
    assert row["no_trade_reason"] == "no_entry_trigger_sell_only_empty_position"
    assert row["diagnostic_reason"] == "no_entry_trigger_sell_only_empty_position"


def test_scale_sanity_grid_expands_legal_combinations() -> None:
    grid = bridge.build_scale_sanity_grid(
        cash_grid=(10000.0, 100000.0),
        buy_amount_grid=(10.0,),
        cost_bps_grid=(0.0, 20.0),
        scale_thresholds=((50.0, 60.0), (65.0, 65.0), (70.0, 60.0)),
    )

    assert len(grid) == 4
    assert all(row["t_buy_score"] < row["t_sell_score"] for row in grid)
    assert {row["cost_bps"] for row in grid} == {0.0, 20.0}


def test_scale_sanity_buy_amount_to_cash_pct() -> None:
    grid = bridge.build_scale_sanity_grid(
        cash_grid=(100000.0,),
        buy_amount_grid=(100.0,),
        cost_bps_grid=(0.0,),
        scale_thresholds=((50.0, 60.0),),
    )

    assert len(grid) == 1
    assert grid[0]["buy_amount_to_cash_pct"] == 0.001


def test_scale_sanity_summarizes_trade_amount_cost_and_unit_metrics() -> None:
    trade_buy = Trade(
        date="2026-07-01",
        code="TEST",
        action="buy",
        amount=100.0,
        shares=99.8,
        nav=1.0,
        cost=0.2,
        reason="buy",
    )
    trade_sell = Trade(
        date="2026-07-02",
        code="TEST",
        action="sell",
        amount=60.0,
        shares=60.0,
        nav=1.0,
        cost=0.1,
        reason="sell",
    )
    results = [
        bridge.DayResult("2026-07-01", 100010.0, 99900.0, {}, [trade_buy], 0.0, {}),
        bridge.DayResult("2026-07-02", 100020.0, 99960.0, {}, [trade_sell], 0.0, {}),
    ]
    diagnostics_summary = {"trade_outcome": {"direct_cause": "trades_present"}}

    row = bridge.summarize_scale_sanity_results(
        results,
        diagnostics_summary,
        fund_code="TEST",
        date_range=("2026-07-01", "2026-07-02"),
        initial_cash=100000.0,
        base_buy_amount=100.0,
        cost_bps=20.0,
        t_buy_score=50.0,
        t_sell_score=60.0,
    )

    assert row["total_trade_amount"] == 160.0
    assert abs(row["total_cost"] - 0.3) < 1e-12
    assert row["pnl"] == 20.0
    assert abs(row["return_per_trade"] - 0.0001) < 1e-12
    assert row["pnl_per_10k_cash"] == 2.0


def test_scale_sanity_outputs_required_metrics(tmp_path: Path, monkeypatch) -> None:
    scored = pd.DataFrame(
        {
            "date": ["2026-07-01", "2026-07-02"],
            "execution_score": [50.0, 40.0],
        }
    )
    nav_df = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-01", "2026-07-02"]),
            "nav": [1.0, 1.01],
        }
    )

    def fake_load_fund_nav(code):
        return nav_df

    def fake_run_t_trading(
        fund_codes,
        date_range,
        initial_cash=100000.0,
        *,
        base_buy_amount=10.0,
        t_scores=None,
        **kwargs,
    ):
        trade = Trade(
            date="2026-07-01",
            code=fund_codes[0],
            action="buy",
            amount=base_buy_amount,
            shares=base_buy_amount,
            nav=1.0,
            cost=base_buy_amount * kwargs["cost_bps"] / 10000,
            reason="buy",
        )
        return [bridge.DayResult("2026-07-01", initial_cash + 1.0, initial_cash - base_buy_amount, {}, [trade], 0.0, {})]

    monkeypatch.setattr(bridge, "load_fund_nav", fake_load_fund_nav)
    monkeypatch.setattr(bridge, "run_t_trading", fake_run_t_trading)

    scale = bridge.run_scale_sanity(
        scored,
        "TEST",
        ("2026-07-01", "2026-07-02"),
        cash_grid=(100000.0,),
        buy_amount_grid=(100.0,),
        cost_bps_grid=(20.0,),
        scale_thresholds=((50.0, 60.0),),
        out_dir=tmp_path,
    )

    row = scale.iloc[0]
    assert row["pnl_per_10k_cash"] == 0.1
    assert abs(row["return_per_trade"] - 0.00001) < 1e-12
    assert row["total_trade_amount"] == 100.0
    assert row["total_cost"] == 0.2
    assert {"annualized_return", "sharpe", "calmar"}.issubset(scale.columns)
    assert {"mean_exposure", "mean_cash_ratio"}.issubset(scale.columns)
    scale_summary = bridge.summarize_scale_sanity_dataframe(scale)
    assert scale_summary["metric_ranges"]["total_return"]["min"] == row["total_return"]
    assert scale_summary["metric_ranges"]["total_cost"]["max"] == row["total_cost"]
    assert (tmp_path / "TEST_scale_sanity.csv").exists()
    assert (tmp_path / "TEST_scale_sanity_summary.json").exists()


def test_scale_sanity_does_not_write_production_daily_outputs(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(daily_strategy, "RESULTS_DIR", tmp_path)
    scored = pd.DataFrame(
        {
            "date": ["2026-07-01"],
            "execution_score": [50.0],
        }
    )
    nav_df = pd.DataFrame({"date": pd.to_datetime(["2026-07-01"]), "nav": [1.0]})

    def fake_load_fund_nav(code):
        return nav_df

    def fake_run_t_trading(*args, **kwargs):
        return []

    monkeypatch.setattr(bridge, "load_fund_nav", fake_load_fund_nav)
    monkeypatch.setattr(bridge, "run_t_trading", fake_run_t_trading)

    research_dir = tmp_path / "research"
    bridge.run_scale_sanity(
        scored,
        "TEST",
        ("2026-07-01", "2026-07-01"),
        cash_grid=(100000.0,),
        buy_amount_grid=(10.0,),
        cost_bps_grid=(0.0,),
        scale_thresholds=((50.0, 60.0),),
        out_dir=research_dir,
    )

    assert (research_dir / "TEST_scale_sanity.csv").exists()
    assert not list(tmp_path.glob("*daily_suggestion.csv"))
    assert not list(tmp_path.glob("*today_buy_amount.csv"))


def test_research_transform_is_not_written_to_production_daily_outputs(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(daily_strategy, "RESULTS_DIR", tmp_path)
    scored = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-01", "2026-07-02"]),
            "nav": [1.0, 1.01],
            "score": [40.0, 60.0],
            "execution_score": [50.0, 40.0],
            "research_t_score": [50.0, 60.0],
            "pause_dynamic_amount": [5.0, 5.0],
            "pause_state": ["正常动态", "正常动态"],
            "pause_reason": ["", ""],
        }
    )
    summary = pd.DataFrame([{"投入本金": 10.0, "期末市值": 10.0}])
    daily = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-07-01", "2026-07-02"]),
            "amount": [5.0, 5.0],
            "cash_flow": [5.0, 5.0],
            "invested": [5.0, 10.0],
            "market_value": [5.0, 10.0],
            "portfolio_return": [0.0, 0.0],
        }
    )
    cfg = BacktestConfig(fund_code="TEST", output_prefix="unit", min_dynamic_amount=5.0, max_dynamic_amount=20.0)

    daily_strategy.save_outputs(scored, summary, daily, cfg)

    daily_suggestion = pd.read_csv(tmp_path / "unit_TEST_daily_suggestion.csv")
    latest = pd.read_csv(tmp_path / "unit_TEST_latest_recommendation.csv")
    simple = pd.read_csv(tmp_path / "unit_TEST_today_buy_amount.csv")
    assert "research_t_score" not in daily_suggestion.columns
    assert "research_t_score" not in latest.columns
    assert "research_t_score" not in simple.columns
