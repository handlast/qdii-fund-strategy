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
        return []

    monkeypatch.setattr(bridge, "run_t_trading", fake_run_t_trading)

    bridge.run_research_bridge(scored, "TEST", ("2026-07-01", "2026-07-02"))

    assert captured["fund_codes"] == ["TEST"]
    assert captured["date_range"] == ("2026-07-01", "2026-07-02")
    assert captured["t_scores"] == {"TEST": {"2026-07-01": 20.0, "2026-07-02": 80.0}}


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
