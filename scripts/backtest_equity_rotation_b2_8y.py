"""Offline continuous B2 replay. Run with python -m scripts.backtest_equity_rotation_b2_8y."""

import numpy as np
import pandas as pd

from scripts import backtest_dca_upgrade_v2 as v2
from scripts import backtest_equity_rotation_oos_2019_2022 as early
from scripts.backtest_equity_rotation_v1 import FEE, rebalance


def replay(panel, bond_only=False):
    amount = 405.0
    shares = np.zeros(len(panel.columns))
    cash = cost = 0.0
    curve = peak = 1.0
    drawdown = 0.0
    wealth = 0.0
    weights = shares.copy()
    shares_before = shares.copy()
    marks = panel.ffill().fillna(0).to_numpy()
    for i, date in enumerate(panel.index):
        price = marks[i]
        available = panel.iloc[i].notna().to_numpy()
        cash += amount
        traded = 0.0
        if i == 0 or date.month != panel.index[i - 1].month:
            signal = max(0, i - 1)
            equities = panel.iloc[signal, :-1].notna().to_numpy()
            weights[:] = 0
            if equities.any() and not bond_only:
                weights[:-1] = equities * (0.6 / equities.sum())
            weights[-1] = 1 - weights.sum()
            prior = marks[signal]
            target, _, _ = rebalance(shares * prior, cash, weights, FEE)
            delta = target - shares * prior
            sell_units = np.divide(np.maximum(-delta, 0), prior,
                                   out=np.zeros_like(shares), where=prior > 0)
            sell_units = np.minimum(sell_units, shares) * available
            shares -= sell_units
            traded = float(sell_units @ price)
            cash += traded * (1 - FEE)
            buy = np.maximum(delta, 0) * available
        else:
            buy = weights * cash / (1 + FEE) * available
        if buy.sum() > 0:
            buy *= min(1, cash / ((1 + FEE) * buy.sum()))
            shares += np.divide(buy, price, out=np.zeros_like(shares), where=price > 0)
            cash -= buy.sum() * (1 + FEE)
        traded += buy.sum()
        cost += traded * FEE
        previous = wealth
        wealth = float(shares @ price + cash)
        assert cash >= -1e-7 and (shares >= 0).all()
        if i:
            expected = previous + amount + shares_before @ (price - marks[i - 1]) - traded * FEE
            assert abs(expected - wealth) < 1e-6
        curve *= (wealth - amount) / previous if i else wealth / amount
        peak = max(peak, curve)
        drawdown = min(drawdown, curve / peak - 1)
        shares_before = shares.copy()
    return wealth, cost, curve - 1, drawdown


if __name__ == "__main__":
    first, bond1, *_ = early.load_data()
    last, bond2, _ = v2.load_hfq_data()
    assert set(first.columns) == set(last.columns) and first.index[-1] < last.index[0]
    prices = pd.concat([first, last[first.columns]])
    prices[v2.SAFE_CODE] = np.r_[bond1, bond2]
    print(prices.index[0], prices.index[-1], len(prices), len(prices) * 405)
    for label in ("B2", "Bond-Only"):
        print(label, *replay(prices, label == "Bond-Only"))
