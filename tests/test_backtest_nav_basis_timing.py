from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from core.metrics import (
    DEFAULT_RETURN_BASIS,
    NavBasisError,
    compute_period_return,
    select_nav_series,
    validate_nav_aggregation_contract,
    validate_research_nav_aggregation_contract,
)
from core.backtest.data import BacktestData
from core.trading import engine as trading_engine
from core.trading.executor import TradingConfig
from core.trading.signal import DailySignal
from scripts import disciplined_selection as disciplined


def _mixed_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=4, freq="D"),
            "unit_nav": [1.0, 1.0, 1.1, 1.1],
            "acc_nav": [1.0, 1.0, 2.0, 2.0],
        }
    )


def test_explicit_unit_basis_wins_and_mixed_basis_is_rejected() -> None:
    frame = _mixed_frame()
    unit = select_nav_series(frame, return_basis=DEFAULT_RETURN_BASIS)
    acc = select_nav_series(frame, return_basis="acc_nav_research_only")

    assert unit.selected_column == "unit_nav"
    assert acc.selected_column == "acc_nav"
    with pytest.raises(NavBasisError, match="mixed NAV bases"):
        validate_research_nav_aggregation_contract(
            {"unit": unit.series, "acc": acc.series},
            context="fixture",
        )


def test_missing_source_metadata_is_research_only_and_strict_contract_rejects() -> None:
    selection = select_nav_series(
        _mixed_frame(),
        return_basis=DEFAULT_RETURN_BASIS,
    )

    assert selection.series.attrs["source_metadata"] == {
        "return_basis": DEFAULT_RETURN_BASIS,
    }
    assert "source_id" in selection.series.attrs["missing_source_metadata"]
    research = validate_research_nav_aggregation_contract({"fixture": selection.series})
    assert research["research_only"] is True
    assert research["production_allowed"] is False
    with pytest.raises(NavBasisError, match="source metadata missing"):
        validate_nav_aggregation_contract({"fixture": selection.series})


def test_period_return_uses_last_decision_boundary_nav_not_first_month_nav() -> None:
    series = pd.Series(
        [100.0, 200.0, 110.0],
        index=pd.to_datetime(["2023-12-31", "2024-01-01", "2024-01-31"]),
    )

    result = compute_period_return(series, "2024-01-01", "2024-01-31")

    assert result == pytest.approx(0.10)


def test_backtest_data_load_keeps_legacy_date_range_keyword(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}
    monkeypatch.setattr(BacktestData, "load_universe", lambda self: self.universe)
    monkeypatch.setattr(BacktestData, "load_all_nav", lambda self: self.nav_cache)
    monkeypatch.setattr(BacktestData, "load_holdings", lambda self: self.holdings)
    monkeypatch.setattr(
        BacktestData,
        "load_signals",
        lambda self, date_range, min_confidence: captured.update(
            {"date_range": date_range, "min_confidence": min_confidence}
        ) or self.signals,
    )
    monkeypatch.setattr(BacktestData, "load_market_index", lambda self: self.market_index)
    monkeypatch.setattr(BacktestData, "load_factor_cache", lambda self: self.factor_cache)

    data = BacktestData.load(
        date_range=("2024-01-01", "2024-01-31"),
        min_confidence=0.7,
        return_basis=DEFAULT_RETURN_BASIS,
    )

    assert captured == {
        "date_range": ("2024-01-01", "2024-01-31"),
        "min_confidence": 0.7,
    }
    assert data.return_basis == DEFAULT_RETURN_BASIS


def _trading_frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
            "unit_nav": [1.0, 99.0, 50.0],
            "acc_nav": [1.0, 1.0, 1.0],
        }
    )


def test_run_trading_uses_visible_nav_and_next_real_unit_nav(monkeypatch: pytest.MonkeyPatch) -> None:
    frame = _trading_frame()
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda _code: frame)

    seen_factor_dates: list[pd.Timestamp] = []

    def fake_factor_score(nav: pd.Series, as_of: pd.Timestamp, _weights: dict[str, float]) -> float:
        if not nav.empty:
            seen_factor_dates.append(pd.Timestamp(nav.index[-1]))
            assert pd.Timestamp(nav.index[-1]) < as_of
        return 1.0

    def fake_signal(**kwargs: object) -> DailySignal:
        position = kwargs["position"]
        action = "hold" if position is not None and not position.is_empty else "buy"
        return DailySignal(
            code=str(kwargs["code"]),
            date=str(kwargs["date"]),
            action=action,
            amount=100.0 if action == "buy" else 0.0,
            sell_pct=0.0,
            reason="fixture",
            factor_score=float(kwargs["factor_score"]),
            nav_change_pct=float(kwargs["nav_change_pct"]),
        )

    monkeypatch.setattr(trading_engine, "compute_daily_factor_score", fake_factor_score)
    monkeypatch.setattr(trading_engine, "generate_signal", fake_signal)

    results = trading_engine.run_trading(
        ["TEST"],
        {"momentum": 1.0},
        ("2024-01-01", "2024-01-03"),
        TradingConfig(base_buy_amount=100.0, min_buy_amount=10.0, cost_bps=0.0),
        initial_cash=1000.0,
    )

    assert seen_factor_dates
    assert all(date < pd.Timestamp("2024-01-03") for date in seen_factor_dates)
    assert results[1].trades == []
    assert len(results[2].trades) == 1
    assert results[2].trades[0].date == "2024-01-03"
    assert results[2].trades[0].nav == pytest.approx(50.0)
    assert results[2].diagnostics["executed_signal_date_by_code"]["TEST"] == "2024-01-02"
    assert results[2].diagnostics["signal_nav_date_by_code"]["TEST"] == "2024-01-02"


def test_run_trading_keeps_pending_signal_when_no_next_real_nav(monkeypatch: pytest.MonkeyPatch) -> None:
    frame = _trading_frame().iloc[:2].copy()
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda _code: frame)
    monkeypatch.setattr(trading_engine, "compute_daily_factor_score", lambda *_args: 1.0)

    def buy_signal(**kwargs: object) -> DailySignal:
        return DailySignal(
            code=str(kwargs["code"]),
            date=str(kwargs["date"]),
            action="buy",
            amount=100.0,
            sell_pct=0.0,
            reason="fixture",
            factor_score=1.0,
            nav_change_pct=0.0,
        )

    monkeypatch.setattr(trading_engine, "generate_signal", buy_signal)
    results = trading_engine.run_trading(
        ["TEST"],
        {"momentum": 1.0},
        ("2024-01-01", "2024-01-02"),
        TradingConfig(base_buy_amount=100.0, min_buy_amount=10.0, cost_bps=0.0),
        initial_cash=1000.0,
    )

    assert all(not day.trades for day in results)
    assert results[-1].diagnostics["pending_signal_date_by_code"]["TEST"] == "2024-01-02"


def test_disciplined_strategy_benchmark_and_random_use_unit_basis() -> None:
    dates = pd.date_range("2024-01-01", periods=70, freq="D")
    funds: dict[str, pd.DataFrame] = {}
    for index in range(3):
        unit = np.ones(len(dates))
        unit[61:] = 1.1
        acc = np.ones(len(dates))
        acc[61:] = 2.0
        funds[f"F{index}"] = pd.DataFrame(
            {
                "date": dates,
                "unit_nav": unit,
                "acc_nav": acc,
            }
        )

    result = disciplined.run_backtest(
        funds,
        {code: "historical" for code in funds},
        {code: 0 for code in funds},
        top_k=1,
        rebal_days=2,
        lookback_days=2,
        return_basis=DEFAULT_RETURN_BASIS,
    )
    random_result = disciplined.run_random_baseline(
        funds,
        top_k=1,
        rebal_days=2,
        lookback_days=2,
        n_trials=2,
        return_basis=DEFAULT_RETURN_BASIS,
    )

    assert not result.empty
    assert result.attrs["return_basis"] == DEFAULT_RETURN_BASIS
    assert result.attrs["execution_basis"] == DEFAULT_RETURN_BASIS
    assert result.iloc[0]["benchmark_return"] == pytest.approx(10.0)
    assert result.iloc[0]["portfolio_return"] == pytest.approx(10.0)
    assert random_result.attrs["return_basis"] == DEFAULT_RETURN_BASIS
    assert random_result.iloc[0]["cumulative_return"] > 0.0
