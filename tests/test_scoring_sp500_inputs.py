from __future__ import annotations

import numpy as np
import pandas as pd

from core.scoring import add_market_indicators


def _nav() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=90, freq="D"),
            "nav": np.linspace(1.0, 1.1, 90),
        }
    )


def test_forward_pe_is_not_core_valuation_input() -> None:
    market = pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=90, freq="D"),
            "sp500_close": np.linspace(5000, 5100, 90),
            "sp500_pe": 20.0,
            "sp500_cape": 30.0,
            "sp500_forward_pe": np.linspace(10.0, 80.0, 90),
            "us10y_yield": 4.0,
        }
    )
    baseline = add_market_indicators(_nav(), market)
    changed = add_market_indicators(_nav(), market.assign(sp500_forward_pe=np.linspace(80.0, 10.0, 90)))

    pd.testing.assert_series_equal(
        baseline["valuation_rate_score"],
        changed["valuation_rate_score"],
        check_names=False,
    )
    pd.testing.assert_series_equal(
        baseline["earnings_yield_gap"],
        changed["earnings_yield_gap"],
        check_names=False,
    )


def test_rsp_spy_proxy_does_not_drive_market_width_score_without_true_breadth() -> None:
    dates = pd.date_range("2026-01-01", periods=260, freq="D")
    market = pd.DataFrame(
        {
            "date": dates,
            "sp500_close": np.linspace(5000, 5200, len(dates)),
            "spy_close": np.linspace(500, 520, len(dates)),
            "rsp_close": np.linspace(450, 700, len(dates)),
        }
    )
    out = add_market_indicators(
        pd.DataFrame({"date": dates, "nav": np.linspace(1.0, 1.2, len(dates))}),
        market,
    )

    assert out["equal_weight_ratio"].notna().any()
    assert out["market_width_score"].eq(50.0).all()
