from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scripts import backtest_equity_rotation_oos_2019_2022 as oos


def _prices(periods: int = 130) -> pd.DataFrame:
    dates = pd.bdate_range("2018-12-03", periods=periods)
    trend = np.arange(periods, dtype=float)
    values = {
        f"{index:06d}": np.exp(index / 1000 + trend * (index + 1) / 100_000)
        for index in range(7)
    }
    frame = pd.DataFrame(values, index=dates)
    frame.iloc[:80, -3:] = np.nan
    return frame


def test_selection_is_asof_and_uses_available_pool() -> None:
    prices = _prices()
    signal_row = 85

    eligible = oos.eligibility(prices, signal_row, require_lookback=True)
    selected = oos.select_equities(prices, signal_row, "E2")

    assert eligible == list(prices.columns[:4])
    assert set(selected) == set(eligible)
    assert "000006" not in selected


def test_bond_rebalance_does_not_duplicate_capital() -> None:
    dates = pd.bdate_range("2020-01-02", periods=45)
    prices = pd.DataFrame(
        {f"{index:06d}": np.linspace(1.0, 1.2, len(dates)) for index in range(5)},
        index=dates,
    )
    bond = np.linspace(1.0, 1.01, len(dates))

    run = oos.simulate(prices, bond, "Bond-Only")

    expected = 1.0 - oos.FEE
    assert run["curve"][0] == pytest.approx(expected)
    assert run["curve"][-1] == pytest.approx(expected * bond[-1] / bond[0])
    assert run["costs"][1:].sum() == pytest.approx(0.0)


def test_simulation_handles_assets_without_prelisting_prices() -> None:
    prices = _prices()
    bond = np.linspace(1.0, 1.01, len(prices))

    run = oos.simulate(prices, bond, "B2")

    assert np.isfinite(run["curve"]).all()
    assert run["curve"][-1] > 0
