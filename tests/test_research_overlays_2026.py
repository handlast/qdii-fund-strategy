from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from core.backtest import rtl_stress
from core.research import risk_premium_allocation as erp
from core.research import stock_bond_regime as regime
from core.research import vol_target_overlay as vol_target


def _index(periods: int) -> pd.DatetimeIndex:
    return pd.date_range("2022-01-03", periods=periods, freq="B")


def _assert_long_only(weights: dict[str, float]) -> None:
    assert all(value >= 0.0 for value in weights.values())
    assert sum(weights.values()) == pytest.approx(1.0)


def test_research_modules_declare_research_only_flags() -> None:
    assert regime.RESEARCH_ONLY is True
    assert regime.GATE_UNLOCK is False
    assert erp.RESEARCH_ONLY is True
    assert erp.GATE_UNLOCK is False
    assert rtl_stress.RESEARCH_ONLY is True
    assert rtl_stress.GATE_UNLOCK is False
    assert vol_target.RESEARCH_ONLY is True
    assert vol_target.GATE_UNLOCK is False


def test_stock_bond_regime_future_price_tampering_is_invariant() -> None:
    index = _index(260)
    rng = np.random.default_rng(7)
    equity = pd.Series(rng.normal(0.0, 0.01, len(index)), index=index)
    bond = pd.Series(rng.normal(0.0, 0.002, len(index)), index=index)
    cut = 210
    baseline = regime.classify_stock_bond_regime(equity, bond)

    changed_equity = equity.copy()
    changed_bond = bond.copy()
    changed_equity.iloc[cut:] = np.tile([0.08, -0.08], 25)
    changed_bond.iloc[cut:] = changed_equity.iloc[cut:]
    mutated = regime.classify_stock_bond_regime(
        changed_equity, changed_bond
    )

    pd.testing.assert_series_equal(
        baseline.iloc[: cut + 1], mutated.iloc[: cut + 1]
    )


def test_stock_bond_regime_hysteresis_passes_through_neutral() -> None:
    index = _index(360)
    wave = np.sin(np.linspace(0.0, 24.0 * np.pi, len(index)))
    equity = pd.Series(wave, index=index)
    bond = pd.Series(
        np.concatenate([wave[:180], -wave[180:]]), index=index
    )

    states = regime.classify_stock_bond_regime(
        equity,
        bond,
        short_window=30,
        long_window=60,
        negative_threshold=-0.20,
        positive_threshold=0.20,
        negative_exit=-0.08,
        positive_exit=0.08,
    ).tolist()
    compressed = [
        state
        for position, state in enumerate(states)
        if position == 0 or state != states[position - 1]
    ]
    positive_at = compressed.index("positive")
    negative_at = compressed.index("negative", positive_at)

    assert "neutral" in compressed[positive_at:negative_at]


def test_correlation_defensive_shift_is_only_applied_in_positive_state() -> None:
    base = {
        "510300": 0.20,
        "510500": 0.20,
        "512890": 0.20,
        "511010": 0.40,
    }
    neutral = regime.adjust_weights_for_correlation_regime(base, "neutral")
    positive = regime.adjust_weights_for_correlation_regime(base, "positive")

    assert neutral == base
    assert positive["512890"] > base["512890"]
    assert positive["511010"] < base["511010"]
    _assert_long_only(positive)


def test_erp_corridor_future_valuation_tampering_is_invariant() -> None:
    index = _index(360)
    earnings = pd.Series(
        0.06 + np.sin(np.arange(len(index)) / 18.0) * 0.01,
        index=index,
    )
    bonds = pd.Series(0.025 + np.arange(len(index)) * 0.00001, index=index)
    dividend = pd.Series(0.03 + np.cos(np.arange(len(index)) / 25.0) * 0.005, index=index)
    cut = 300
    kwargs = {
        "lookback": 60,
        "min_periods": 40,
        "deadband": 0.03,
    }
    baseline = erp.compute_erp_corridor_weights(
        earnings, bonds, dividend, **kwargs
    )

    changed_earnings = earnings.copy()
    changed_earnings.iloc[cut:] = 0.50
    changed_bonds = bonds.copy()
    changed_bonds.iloc[cut:] = -0.20
    changed_dividend = dividend.copy()
    changed_dividend.iloc[cut:] = -0.20
    mutated = erp.compute_erp_corridor_weights(
        changed_earnings,
        changed_bonds,
        changed_dividend,
        **kwargs,
    )

    pd.testing.assert_frame_equal(
        baseline.iloc[: cut + 1], mutated.iloc[: cut + 1]
    )


def test_erp_corridor_missing_valuation_falls_back_to_static_b2() -> None:
    index = _index(30)
    missing = pd.Series(np.nan, index=index)
    weights = erp.compute_erp_corridor_weights(missing, missing)

    assert len(weights) == len(index)
    for _, row in weights.iterrows():
        assert row.to_dict() == pytest.approx(erp.BASE_WEIGHTS)
        assert row.sum() == pytest.approx(1.0)
        assert (row >= 0.0).all()


def test_erp_deadband_holds_small_moves_and_allows_material_moves() -> None:
    index = _index(21)
    bonds = pd.Series(0.03, index=index)

    # At decision 20 the lagged percentile is 0.45: target equity is 0.58,
    # which is a 0.02 move from 0.60 and inside the 0.03 deadband.
    small = pd.Series([0.0] * 8 + [1.0] * 11 + [0.4, 0.0], index=index)
    held = erp.compute_erp_corridor_weights(
        small,
        bonds,
        lookback=20,
        min_periods=20,
        deadband=0.03,
    ).iloc[20]
    assert held["510300"] + held["510500"] + held["512890"] == pytest.approx(
        0.60
    )

    # A percentile of 0.40 moves target equity to 0.56, past the deadband.
    material = pd.Series([0.0] * 7 + [1.0] * 12 + [0.4, 0.0], index=index)
    moved = erp.compute_erp_corridor_weights(
        material,
        bonds,
        lookback=20,
        min_periods=20,
        deadband=0.03,
    ).iloc[20]
    assert moved["510300"] + moved["510500"] + moved["512890"] == pytest.approx(
        0.56
    )
    assert 0.50 <= moved["510300"] + moved["510500"] + moved["512890"] <= 0.70
    assert moved.sum() == pytest.approx(1.0)
    assert (moved >= 0.0).all()


def test_high_dividend_spread_modestly_raises_defensive_equity_share() -> None:
    index = _index(21)
    bonds = pd.Series(0.03, index=index)
    earnings = pd.Series([0.0] * 19 + [0.10, 0.0], index=index)
    low_dividend = pd.Series([1.0] * 18 + [0.0, 0.0, 0.0], index=index)
    high_dividend = pd.Series([0.0] * 19 + [1.0, 0.0], index=index)

    low = erp.compute_erp_corridor_weights(
        earnings,
        bonds,
        low_dividend,
        lookback=20,
        min_periods=20,
    ).iloc[20]
    high = erp.compute_erp_corridor_weights(
        earnings,
        bonds,
        high_dividend,
        lookback=20,
        min_periods=20,
    ).iloc[20]

    assert high["512890"] > low["512890"]
    assert high["512890"] - low["512890"] <= 0.15 * 0.70 + 1e-12
    assert high.sum() == pytest.approx(1.0)
    assert (high >= 0.0).all()


def test_vol_target_future_return_tampering_is_invariant() -> None:
    index = _index(120)
    returns = pd.Series(
        np.tile([0.01, -0.01], len(index) // 2), index=index
    )
    cut = 90
    changed = returns.copy()
    changed.iloc[cut:] = 0.20

    # Both calls use the same pre-cut volatility window at cut.
    baseline = vol_target.apply_vol_target_overlay(
        erp.BASE_WEIGHTS, returns.iloc[: cut + 1]
    )
    mutated = vol_target.apply_vol_target_overlay(
        erp.BASE_WEIGHTS, changed.iloc[: cut + 1]
    )
    assert baseline == mutated
    _assert_long_only(baseline)
    _assert_long_only(mutated)


def test_vol_target_deadband_and_no_leverage_constraints() -> None:
    index = _index(90)
    target = 0.10
    # The shifted 60-observation window has sample volatility about 1.03x
    # target, still inside the 5% buffer.
    edge_scale = 1.03 / (np.sqrt(60.0 / 59.0) * np.sqrt(252.0))
    inside = pd.Series(
        np.tile([target * edge_scale, -target * edge_scale], 45),
        index=index,
    )
    held = vol_target.apply_vol_target_overlay(
        erp.BASE_WEIGHTS,
        inside,
        target_vol=target,
        window=60,
        deadband=0.05,
    )
    assert held == pytest.approx(erp.BASE_WEIGHTS)

    high_vol = pd.Series(
        np.tile([0.05, -0.05], 45),
        index=index,
    )
    reduced = vol_target.apply_vol_target_overlay(
        erp.BASE_WEIGHTS,
        high_vol,
        target_vol=target,
        window=60,
        max_leverage=2.0,
    )
    assert reduced["510300"] < erp.BASE_WEIGHTS["510300"]
    assert reduced["510500"] < erp.BASE_WEIGHTS["510500"]
    assert reduced["512890"] < erp.BASE_WEIGHTS["512890"]
    assert reduced["511010"] > erp.BASE_WEIGHTS["511010"]
    assert sum(reduced.values()) == pytest.approx(1.0)
    assert all(value >= 0.0 for value in reduced.values())
    reduced_equity = (
        reduced["510300"]
        + reduced["510500"]
        + reduced["512890"]
    )
    assert reduced_equity <= 0.60
    missing = pd.Series(np.nan, index=index)
    assert vol_target.apply_vol_target_overlay(
        erp.BASE_WEIGHTS, missing
    ) == pytest.approx(erp.BASE_WEIGHTS)


def test_low_vol_gate_uses_only_prior_observation_and_fails_closed() -> None:
    index = _index(5)
    values = pd.Series([0.05, 0.05, 0.05, 0.20, 0.20], index=index)
    cut = 3
    baseline = vol_target.low_vol_signal_gate(values, 0.10)
    mutated = values.copy()
    mutated.iloc[cut:] = 0.01
    changed = vol_target.low_vol_signal_gate(mutated, 0.10)

    pd.testing.assert_series_equal(
        baseline.iloc[: cut + 1], changed.iloc[: cut + 1]
    )
    assert bool(baseline.iloc[-1]) is False
    assert vol_target.low_vol_signal_gate(float("nan"), 0.10) is False

    static = erp.BASE_WEIGHTS
    aggressive = {
        "510300": 0.30,
        "510500": 0.30,
        "512890": 0.20,
        "511010": 0.20,
    }
    blocked = vol_target.apply_low_vol_signal_gate(
        static, aggressive, values, 0.10
    )
    allowed = vol_target.apply_low_vol_signal_gate(
        static, aggressive, values, 0.20
    )
    assert blocked == static
    assert allowed == aggressive


def _rtl_prices() -> pd.DataFrame:
    index = _index(150)
    phase = np.arange(len(index), dtype=float)
    returns = pd.DataFrame(
        {
            "510300": 0.0004
            + 0.004 * np.sin(phase / 7.0)
            + 0.001 * np.cos(phase / 3.0),
            "511010": 0.0001 + 0.0005 * np.sin(phase / 11.0),
        },
        index=index,
    )
    return 100.0 * (1.0 + returns).cumprod()


def test_rtl_targets_are_strictly_before_each_scheduled_execution() -> None:
    prices = _rtl_prices()
    calls: list[pd.Timestamp] = []

    def target(signal_date: pd.Timestamp) -> dict[str, float]:
        calls.append(signal_date)
        return {"510300": 0.60, "511010": 0.40}

    rtl_stress.evaluate_rebalance_timing_luck(
        prices, target, offsets=(1, 10), fee_rate=0.0005
    )
    month_positions = (
        pd.Series(np.arange(len(prices)), index=prices.index)
        .groupby(prices.index.to_period("M"))
        .apply(list)
    )
    expected: list[pd.Timestamp] = []
    for offset in (1, 10):
        for positions in month_positions:
            execution = positions[min(offset - 1, len(positions) - 1)]
            expected.append(
                prices.index[execution - 1]
                if execution > 0
                else prices.index[0] - pd.Timedelta(days=1)
            )
    assert calls == expected


def test_rtl_offsets_are_deterministic_and_report_required_metrics() -> None:
    prices = _rtl_prices()

    def target(signal_date: pd.Timestamp) -> dict[str, float]:
        equity = 0.70 if signal_date.month % 2 else 0.50
        return {"510300": equity, "511010": 1.0 - equity}

    first = rtl_stress.evaluate_rebalance_timing_luck(
        prices,
        target,
        offsets=(1, 5, 10, 15, 20),
        fee_rate=0.0005,
    )
    second = rtl_stress.evaluate_rebalance_timing_luck(
        prices,
        target,
        offsets=(1, 5, 10, 15, 20),
        fee_rate=0.0005,
    )
    required = {
        "cagr_min",
        "cagr_max",
        "cagr_spread_bps",
        "sharpe_std",
        "max_dd_worst",
        "avg_annual_turnover",
    }
    assert required <= first.keys()
    assert first == second
    assert first["cagr_max"] >= first["cagr_min"]
    assert first["cagr_spread_bps"] >= 0.0
    assert first["avg_annual_turnover"] >= 0.0


def test_tranched_cost_verdict_compares_rtl_gain_with_real_fees(
    monkeypatch,
) -> None:
    calls: list[int] = []

    def evaluate(_prices, _target, _offsets, fee_rate, n_tranches):
        calls.append(n_tranches)
        spread = 80.0 if n_tranches == 1 else 30.0
        turnover = 0.20 if n_tranches == 1 else 0.30
        return {
            "cagr_spread_bps": spread,
            "avg_annual_turnover": turnover,
        }

    monkeypatch.setattr(rtl_stress, "_evaluate", evaluate)
    prices = _rtl_prices()
    result = rtl_stress.compare_tranched_rebalance(
        prices,
        lambda _date: {"510300": 0.6, "511010": 0.4},
        fee_rate=0.0005,
        n_tranches=2,
    )

    assert calls == [1, 2]
    assert result["extra_cost_bps"] == pytest.approx(0.50)
    assert result["rtl_reduction_bps"] == pytest.approx(50.0)
    assert result["net_benefit_bps"] == pytest.approx(49.50)
    assert result["cost_aware_verdict"] == "USE_TRANCHED"

    def evaluate_without_net_benefit(
        _prices, _target, _offsets, fee_rate, n_tranches
    ):
        return {
            "cagr_spread_bps": 40.0 if n_tranches == 1 else 70.0,
            "avg_annual_turnover": 0.20 if n_tranches == 1 else 0.30,
        }

    monkeypatch.setattr(
        rtl_stress, "_evaluate", evaluate_without_net_benefit
    )
    rejected = rtl_stress.compare_tranched_rebalance(
        prices,
        lambda _date: {"510300": 0.6, "511010": 0.4},
        fee_rate=0.0005,
        n_tranches=2,
    )
    assert rejected["rtl_reduction_bps"] < 0.0
    assert rejected["cost_aware_verdict"] == "USE_SINGLE_DAY"
