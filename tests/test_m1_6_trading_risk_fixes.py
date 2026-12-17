from __future__ import annotations

from decimal import Decimal

import numpy as np
import pandas as pd
import pytest

from core.config import BacktestConfig
from core.scoring import add_market_indicators, classify_score_regime
from core.trading import engine as trading_engine
from core.trading.executor import (
    TradingConfig,
    execute_daily,
    run_daily_signals,
)
from core.trading.position import Portfolio
from core.trading.signal import DailySignal
from scripts import run_b2_rebalance_v1 as b2
from strategies.daily_strategy import StrategySpec, run_strategy


def _nav_frame(values: list[float]) -> pd.DataFrame:
    dates = pd.date_range("2026-07-01", periods=len(values), freq="D")
    return pd.DataFrame({"date": dates, "nav": values})


def _trades(results):
    return [trade for day in results for trade in day.trades]


def test_risk_exit_bypasses_factor_rejection_and_executes() -> None:
    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-06"),
        initial_cash=1_000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        t_scores={"TEST": {"2026-07-01": 20.0}},
        factor_t_scores={
            "TEST": {
                "2026-07-01": 20.0,
                "2026-07-04": 50.0,
            }
        },
        nav_data={"TEST": _nav_frame([1.0, 1.0, 1.0, 0.87, 0.87, 0.87])},
    )

    trades = _trades(results)
    assert [(trade.date, trade.action) for trade in trades] == [
        ("2026-07-02", "buy"),
        ("2026-07-06", "sell"),
    ]
    assert trades[-1].shares == pytest.approx(results[1].positions["TEST"].shares)
    execution = results[-1].diagnostics["executed_factor_filter_by_code"]["TEST"]
    assert execution["status"] == "risk_exit_bypass"
    assert execution["risk_exit"] is True
    assert results[-2].diagnostics["factor_rejected_risk_exit_count"] == 1


def test_suspended_pending_order_is_retried_instead_of_dropped() -> None:
    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-03"),
        initial_cash=1_000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        purchase_suspensions={"TEST": {"2026-07-02"}},
        t_scores={"TEST": {"2026-07-01": 20.0}},
        nav_data={"TEST": _nav_frame([1.0, 1.0, 1.0])},
    )

    assert [trade.date for trade in _trades(results)] == ["2026-07-03"]
    assert results[1].diagnostics["skipped_trades"][0]["reason"] == "purchase_suspended"
    assert results[1].diagnostics["pending_signal_date_by_code"]["TEST"] == "2026-07-01"
    assert results[2].diagnostics["executed_signal_date_by_code"]["TEST"] == "2026-07-01"


def test_today_signal_uses_post_execution_positions_and_stays_under_cap() -> None:
    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-05"),
        initial_cash=1_000.0,
        base_buy_amount=300.0,
        max_position_pct=0.30,
        cost_bps=0.0,
        t_scores={
            "TEST": {
                date: 20.0
                for date in pd.date_range("2026-07-01", periods=5).strftime(
                    "%Y-%m-%d"
                )
            }
        },
        nav_data={"TEST": _nav_frame([1.0, 1.0, 1.0, 1.0, 1.0])},
    )

    assert [trade.action for trade in _trades(results)] == ["buy"]
    assert all(
        position.shares * position.current_nav / day.portfolio_value <= 0.30 + 1e-12
        for day in results
        for position in day.positions.values()
    )


def test_high_water_mark_drawdown_blocks_buys_after_a_peak() -> None:
    portfolio = Portfolio(cash=1_000.0, initial_cash=1_000.0)
    portfolio.buy(
        code="TEST",
        name="TEST",
        amount=500.0,
        nav=1.0,
        date="2026-07-01",
        cost_bps=0.0,
    )
    config = TradingConfig(max_portfolio_drawdown=-0.10)

    portfolio.update_nav("TEST", 2.0)
    execute_daily(portfolio, [], config, initial_cash=1_000.0)
    assert portfolio._peak_value == pytest.approx(1_500.0)

    portfolio.update_nav("TEST", 1.35)
    signal = DailySignal(
        code="TEST",
        action="buy",
        amount=100.0,
        sell_pct=0.0,
        nav_change_pct=0.0,
        factor_score=50.0,
        date="2026-07-03",
        reason="buy",
    )
    trades = execute_daily(portfolio, [signal], config, initial_cash=1_000.0)

    assert trades == []
    assert portfolio.total_value == pytest.approx(1_175.0)


def test_naive_same_day_signal_entry_is_guardable_only_explicitly() -> None:
    portfolio = Portfolio(cash=1_000.0, initial_cash=1_000.0)
    config = TradingConfig()

    with pytest.raises(ValueError, match="run_daily_signals"):
        run_daily_signals(
            portfolio,
            ["TEST"],
            {"TEST": 1.0},
            {"TEST": 0.0},
            {"TEST": 50.0},
            "2026-07-01",
            config,
            initial_cash=1_000.0,
        )

    legacy_trades = run_daily_signals(
        portfolio,
        ["TEST"],
        {"TEST": 1.0},
        {"TEST": 0.0},
        {"TEST": 50.0},
        "2026-07-01",
        config,
        initial_cash=1_000.0,
        allow_same_day_naive_execution=True,
    )
    assert len(legacy_trades) == 1


def test_obv_momentum_is_bounded_and_preserves_net_flow_direction() -> None:
    dates = pd.date_range("2026-01-01", periods=80, freq="D")
    closes = np.concatenate(
        [
            np.linspace(110.0, 80.0, 40),
            np.linspace(81.0, 120.0, 40),
        ]
    )
    market = pd.DataFrame(
        {
            "date": dates,
            "sp500_close": closes,
            "sp500_volume": 1_000.0,
        }
    )
    out = add_market_indicators(pd.DataFrame({"date": dates, "nav": 1.0}), market)

    momentum = out["obv_momentum_20d"]
    assert not np.isinf(momentum).any()
    assert np.isfinite(momentum.dropna()).all()
    assert momentum.dropna().abs().max() <= 1.0
    assert momentum.iloc[-1] > 0.0


def test_panic_exit_requires_recovery_and_respects_dollar_shock() -> None:
    index = pd.date_range("2026-01-01", periods=5, freq="D")
    regimes = classify_score_regime(
        pd.Series([np.nan, np.nan, np.nan, 0.0, 0.0], index=index),
        pd.Series([np.nan, np.nan, np.nan, 0.0, 0.0], index=index),
        pd.Series([np.nan, np.nan, np.nan, 10.0, 10.0], index=index),
        pd.Series([np.nan, np.nan, np.nan, 0.0, 0.0], index=index),
        pd.Series([10.0, 10.0, 0.0, 0.0, 10.0], index=index),
        pd.Series([10.0, 0.0, 0.0, 0.0, 10.0], index=index),
    )

    assert regimes.tolist() == ["panic", "panic", "panic", "normal", "panic"]


def test_modified_dietz_includes_new_contribution_in_denominator() -> None:
    scored = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
            "nav": [10.0, 11.0, 10.0],
            "score": [100.0, 100.0, 100.0],
        }
    )
    cfg = BacktestConfig(fee_rate=0.01)
    _summary, daily = run_strategy(
        scored,
        StrategySpec(name="fixed", mode="fixed", fixed_amount=100.0),
        cfg,
    )

    assert daily["portfolio_return"].iloc[0] == pytest.approx(-0.01)
    assert daily["portfolio_return"].iloc[1] == pytest.approx(9.0 / 200.0)
    assert daily["portfolio_return"].iloc[2] == pytest.approx(
        (210.0 * (10.0 / 11.0) - 210.0 - 1.0) / 310.0
    )


def test_precomputed_pause_state_is_not_reused_for_a_new_slice() -> None:
    scored = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-02"]),
            "nav": [1.0, 1.0],
            "score": [70.0, 70.0],
            "pause_dynamic_amount": [0.0, 0.0],
            "pause_state": ["暂停", "暂停"],
            "pause_reason": ["carried state", "carried state"],
            "anti_smile_guard_active": [False, False],
            "anti_smile_guard_reason": ["", ""],
        }
    )
    cfg = BacktestConfig(
        min_dynamic_amount=5.0,
        max_dynamic_amount=20.0,
        pause_threshold=40.0,
        pause_confirm_days=2,
        resume_threshold=50.0,
        normal_threshold=60.0,
        anti_smile_guard=False,
        signal_lag_days=0,
        fund_nav_signal_lag_days=0,
    )
    _summary, daily = run_strategy(
        scored,
        StrategySpec(name="pause", mode="pause_dynamic"),
        cfg,
    )

    assert daily["pause_state"].tolist() == ["正常动态", "正常动态"]
    assert (daily["amount"] > 0.0).all()


def _fixture_registry() -> dict[str, str]:
    return {f"51{i:04d}": f"行业ETF{i}" for i in range(27)}


def test_b2_adjusted_price_guard_requires_explicit_research_flag_and_sorts(
    tmp_path,
) -> None:
    registry = _fixture_registry()
    header = ["date", *registry, b2.BOND_CODE]
    hfq_path = tmp_path / "prices_hfq.csv"
    hfq_path.write_text(
        "\n".join(
            [
                ",".join(header),
                "2026-11-27," + ",".join(["2.0"] * len(header[1:])),
                "2026-11-26," + ",".join(["1.0"] * len(header[1:])),
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="hfq"):
        b2.load_latest_prices(hfq_path, list(registry))

    as_of, prices = b2.load_latest_prices(
        hfq_path,
        list(registry),
        allow_hfq_research_only=True,
    )
    assert as_of == "2026-11-27"
    assert set(prices.values()) == {Decimal("2.0")}

    normal_path = tmp_path / "prices.csv"
    normal_path.write_text(hfq_path.read_text(encoding="utf-8"), encoding="utf-8")
    assert b2.load_latest_prices(normal_path, list(registry))[0] == "2026-11-27"


def test_b2_plan_scales_buys_so_sell_fees_and_buy_fees_stay_reserved() -> None:
    registry = _fixture_registry()
    prices = {code: Decimal("1") for code in registry}
    prices[b2.BOND_CODE] = Decimal("1")
    plan = b2.build_plan(
        registry,
        Decimal("0"),
        {b2.BOND_CODE: 60_000},
        prices,
        "2026-11-27",
    )

    assert plan["reserved_cash_balance"] >= 0
    assert plan["cash_shortfall"] == 0
    assert all(
        row["trade_shares"] % b2.LOT_SIZE == 0
        for row in plan["rows"]
    )
    assert plan["buy_amount"] + plan["estimated_friction_cost"] <= plan["sell_amount"]
    scaled_buys = [
        row
        for row in plan["rows"]
        if row["etf_code"] != b2.BOND_CODE and row["trade_shares"] > 0
    ]
    assert scaled_buys
    assert all(row["target_shares"] == row["current_shares"] + row["trade_shares"] for row in plan["rows"])
