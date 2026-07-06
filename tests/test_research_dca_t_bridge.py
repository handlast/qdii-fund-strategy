from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import BacktestConfig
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
