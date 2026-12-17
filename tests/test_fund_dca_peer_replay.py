import numpy as np
import pandas as pd

from scripts.fund_dca_peer_replay import rank, returns


def test_flat_market_cost_and_future_isolation():
    dates = pd.bdate_range("2019-01-01", "2023-06-30")
    panel = pd.DataFrame(1.0, index=dates, columns=list("abcd"))
    window = (dates[[0, -2]], dates[-1])
    np.testing.assert_allclose(returns(panel, window), (1 + 0.985) / 2 / 1.0015 - 1)
    cutoff = pd.Timestamp("2022-12-31")
    before = rank(panel, cutoff)
    panel.loc[panel.index > cutoff, "a"] *= 10
    after = rank(panel, cutoff)
    pd.testing.assert_series_equal(before[0], after[0])
    pd.testing.assert_series_equal(before[1], after[1])
    assert before[2] == after[2] >= 6
