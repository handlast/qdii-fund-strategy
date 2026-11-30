from __future__ import annotations

from dataclasses import asdict

import numpy as np
import pandas as pd

from core.config import BacktestConfig, StrategySpec
from core.trading.position import Position
from core.trading.signal import generate_t_signal
from scripts import backtest_external_filter_v1 as backtest
from strategies import daily_strategy


def test_dca_null_filter_preserves_original_amounts_and_trades() -> None:
    days = pd.bdate_range("2023-01-03", periods=150)
    prices = pd.DataFrame({"512480": np.linspace(1.0, 1.2, len(days))}, index=days)
    original = backtest.prepare_dca(prices)
    actions, _ = backtest.build_dca_actions(prices, {}, original)
    filtered = backtest.dca_amounts(original, actions)
    cfg = BacktestConfig(min_dynamic_amount=10.0, max_dynamic_amount=20.0)
    frame = pd.DataFrame({"date": days, "nav": prices.iloc[:, 0].to_numpy()})
    scored = daily_strategy.prepare_scored_for_config(frame, cfg)
    _, rows = daily_strategy.run_strategy(
        scored, StrategySpec("dynamic", "dynamic"), cfg
    )
    np.testing.assert_array_equal(filtered[:, 0], rows["amount"].to_numpy())
    np.testing.assert_allclose(filtered[:, 0] / frame["nav"], rows["shares_bought"])


def test_t_null_filter_preserves_every_trade() -> None:
    days = pd.bdate_range("2023-01-03", periods=160)
    nav = {
        "512480": pd.DataFrame({"date": days, "nav": np.linspace(1.0, 0.7, len(days))}),
        "512800": pd.DataFrame({"date": days, "nav": np.linspace(1.0, 1.3, len(days))}),
    }
    a, _, _ = backtest.run_t(nav, {}, mode="A")
    c, _, blocked = backtest.run_t(nav, {}, mode="C")
    assert not blocked
    assert [[asdict(t) for t in row.trades] for row in a] == [
        [asdict(t) for t in row.trades] for row in c
    ]
    assert [row.portfolio_value for row in a] == [row.portfolio_value for row in c]


def test_risk_exits_are_never_blocked() -> None:
    for nav in (0.87, 1.09):
        pos = Position(
            code="512480", name="ETF", shares=100, cost_basis=1.0, current_nav=nav
        )
        signal = generate_t_signal(pos, nav, 0.0, 0.0, "2025-01-02", "512480", 1000)
        assert signal.action == "sell"
        assert "止损" in signal.reason or "止盈" in signal.reason
        assert backtest.filter_t_signal(signal, True) is signal


def test_placebo_dca_action_counts_are_exact() -> None:
    pool = [(i, 0) for i in range(30)]
    counts = {"blocked": 3, "half": 5, "boost": 2}
    result = backtest.placebo_actions(pool, counts, np.random.default_rng(42))
    assert len(result) == 10
    assert {key: list(result.values()).count(key) for key in counts} == counts


def test_t_placebo_replays_until_actual_count_matches(monkeypatch) -> None:
    opportunities = [("512480", f"2023-01-{day:02d}") for day in range(1, 11)]
    monkeypatch.setattr(backtest, "_WORKER_DATA", ({}, {}, opportunities, 3))
    seen = []

    def fake_run(_nav, _rows, *, mode, selected, target):
        seen.append(set(selected))
        actual = sorted(selected & set(opportunities[3:]))[:target]
        return [object()], opportunities, actual

    monkeypatch.setattr(backtest, "run_t", fake_run)
    monkeypatch.setattr(backtest, "t_metrics", lambda _: {"total_return": 0.0})
    result = backtest.t_placebo(1)
    assert result["interventions"] == 3
    assert len(seen) == result["attempts"]


def test_dca_filter_uses_previous_trading_day_and_risk_precedence() -> None:
    days = pd.bdate_range("2023-01-03", periods=3)
    prices = pd.DataFrame({"512480": [1.0, 1.0, 1.0]}, index=days)
    state = {
        ("512480", "2023-01-03"): {
            "laya_risk_prob_max_14d": 0.06,
            "laya_risk_flag_005_14d": True,
            "laya_trend_net_14d": 1.0,
            "laya_evidence_mean_14d": 4.0,
            "policy_ignited_14d": True,
        }
    }
    actions, _ = backtest.build_dca_actions(prices, state, np.full((3, 1), 10.0))
    assert actions == {(1, 0): "blocked"}
