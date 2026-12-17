from datetime import date, timedelta
from math import sqrt
from statistics import mean, quantiles, stdev

import pytest

from scripts import audit_vol_targeting as audit


def test_signals_are_prefix_invariant_and_bands_exclude_today():
    frames = [
        (1 + i / 1000 + (-1) ** i * i / 10000, 1 + i / 2000, 1.0, 1.0)
        for i in range(145)
    ]
    original = list(audit.signals(frames))
    assert original[:141] == list(audit.signals(frames[:141]))
    assert original[19] == (None, None)
    expected_returns = [
        mean(b / a - 1 for a, b in zip(previous[:3], current[:3]))
        for previous, current in zip(frames, frames[1:21])
    ]
    assert original[20][0] == pytest.approx(stdev(expected_returns) * sqrt(252))
    assert original[139][1] is None
    historical = [vol for vol, _ in original[20:140]]
    assert original[140][1] == tuple(
        quantiles(historical, n=5, method="inclusive")[2:4]
    )


def test_signal_window_restarts_after_missing_nav():
    prices = [(1.0, 1.0, 1.0, 1.0)] * 23
    prices[1] = None
    history = list(audit.signals(prices))
    assert history[21] == (None, None)
    assert history[22] == (0.0, None)


def test_hysteresis_uses_strict_thresholds_and_holds_within_band():
    bands = (0.12, 0.18)
    state = 0.6
    for vol, expected in (
        (0.18, 0.6),
        (0.181, 0.3),
        (0.15, 0.3),
        (0.12, 0.3),
        (0.119, 0.6),
        (0.15, 0.6),
    ):
        state = audit.state_target(state, vol, bands)
        assert state == expected
    assert audit.state_target(0.6, None, None) == 0.6


@pytest.mark.parametrize("fee", [0.0, 0.0015])
def test_t_plus_one_keeps_old_exposure_until_trade_and_self_funds(fee):
    dates = [date(2024, 4, 1) + timedelta(days=i) for i in range(36)]
    trading = {d for d in dates if d.weekday() < 5}
    signal_day = sorted(trading)[24]  # Friday.
    execution_day = sorted(trading)[25]  # Monday.
    panel = [
        (day, (1.0, 1.0, 1.0, 1.0) if day < execution_day else (2.0, 2.0, 2.0, 1.0))
        for day in dates
    ]
    curve, orders, _ = audit.replay(
        panel, trading, set(), {signal_day}, audit.STRATEGIES[1], fee
    )
    assert dict(curve)[signal_day] == pytest.approx(18000)
    assert dict(curve)[execution_day - timedelta(days=1)] == pytest.approx(18000)
    order = orders[0]
    assert order["signal_date"] == signal_day.isoformat()
    assert order["execution_date"] == execution_day.isoformat()
    assert order["target_equity"] == 0.6
    assert order["pretrade_value"] == pytest.approx(28800)
    assert order["fee"] == pytest.approx(fee * (order["buys"] + order["sells"]))
    assert order["sells"] == pytest.approx(order["buys"] + order["fee"])
    assert dict(curve)[execution_day] + order["fee"] == pytest.approx(28800)
