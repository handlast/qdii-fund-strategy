import numpy as np
import pandas as pd

from scripts.backtest_b2_broad_v1_1 import DATA, INITIAL, STRATEGIES, replay

prices = pd.read_csv(DATA, index_col="date", parse_dates=True)


def test_single_asset():
    p = prices[["510300"]]
    assets = replay(p, [1], cost=0, lot=0).assets
    assert (assets / INITIAL - p.iloc[:, 0] / p.iloc[0, 0]).abs().max() < 1e-12


def test_daily_accounting():
    for weights in STRATEGIES.values():
        ledger = replay(prices, weights)
        trades = ledger.filter(like="trade_").to_numpy()
        shares = ledger.filter(like="shares_").to_numpy()
        flows = trades * prices.to_numpy()
        prior = ledger.cash.shift(fill_value=INITIAL)
        fees = abs(flows).sum(axis=1) * 0.0005
        np.testing.assert_allclose(ledger.fee, fees, rtol=0, atol=1e-9)
        np.testing.assert_allclose(
            ledger.cash, prior - flows.sum(axis=1) - fees, rtol=0, atol=1e-8
        )
        np.testing.assert_allclose(
            ledger.assets,
            ledger.cash + (shares * prices.to_numpy()).sum(axis=1),
            rtol=0,
            atol=1e-8,
        )
        np.testing.assert_array_equal(shares, trades.cumsum(axis=0))
        assert (shares % 100 == 0).all() and ledger.cash.min() >= -1e-8


def test_high_cost():
    weights = STRATEGIES["Broad-60/40"]
    assert (
        replay(prices, weights).assets.iloc[-1]
        - replay(prices, weights, cost=0.05).assets.iloc[-1]
        > INITIAL * 0.01
    )


def test_vector_drift():
    from scripts.b2_broad_sensitivity import drift_nav

    expected = replay(prices, [0.2, 0.2, 0.2, 0.4], 0, 0).assets / INITIAL
    assert max(abs(drift_nav(prices) - expected)) < 1e-10


def test_order_guards_and_sell_first():
    from datetime import date, timedelta
    from decimal import Decimal as D
    import pytest
    from scripts.run_b2_broad_v1_1 import plan, WEIGHTS

    today = date(2026, 12, 1)
    quotes = {c: (c, today, D(10), D(10), D(9), D(11)) for c in WEIGHTS}
    holdings = dict.fromkeys(WEIGHTS, 0)
    holdings["510300"] = 10000
    result = plan(0, holdings, quotes, today)
    assert result["orders"][0]["side"] == "卖出" and result["cash"] >= 0
    for p, age in [(10, 6), (9, 0), (11, 0), (0, 0), (D("NaN"), 0)]:
        bad = dict(quotes)
        bad["510300"] = ("ETF", today - timedelta(days=age), D(p), D(10), D(9), D(11))
        with pytest.raises(ValueError):
            plan(0, holdings, bad, today)
    del quotes["511010"]
    with pytest.raises(ValueError):
        plan(0, holdings, quotes, today)
