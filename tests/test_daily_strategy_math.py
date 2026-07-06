from __future__ import annotations

import math

import numpy as np
import pandas as pd

from core.config import BacktestConfig
from core.scoring import purchase_execution_status, score_to_amount
from strategies.daily_strategy import build_execution_score


def test_score_to_amount_bounds_nan_and_half_up_rounding() -> None:
    assert score_to_amount(0, min_amount=5, max_amount=20) == 5.0
    assert score_to_amount(100, min_amount=5, max_amount=20) == 20.0
    assert score_to_amount(np.nan, min_amount=5, max_amount=20) == 5.0
    assert score_to_amount(50, min_amount=0, max_amount=1) == float(math.floor(0.5 + 0.5))


def test_build_execution_score_uses_max_lag_and_fills_leading_values() -> None:
    scored = pd.DataFrame({"score": [10.0, 20.0, 30.0, 40.0, 50.0]})
    cfg = BacktestConfig(signal_lag_days=1, fund_nav_signal_lag_days=3)

    out = build_execution_score(scored, cfg)

    pd.testing.assert_series_equal(
        out,
        pd.Series([50.0, 50.0, 50.0, 10.0, 20.0], name="score"),
    )


def test_purchase_execution_status_blocks_paused_purchase() -> None:
    out = purchase_execution_status(
        15.0,
        {"purchase_status": "暂停申购", "daily_purchase_limit": 100.0, "min_purchase_amount": 1.0},
    )

    assert out["buy_amount"] == 0.0
    assert out["blocked_by_purchase_status"] is True
    assert out["is_purchasable"] is False


def test_purchase_execution_status_caps_daily_limit() -> None:
    out = purchase_execution_status(
        25.0,
        {"purchase_status": "开放申购", "daily_purchase_limit": 10.0, "min_purchase_amount": 1.0},
    )

    assert out["buy_amount"] == 10.0
    assert out["capped_by_daily_limit"] is True
    assert out["blocked_by_min_purchase"] is False


def test_purchase_execution_status_blocks_below_min_purchase() -> None:
    out = purchase_execution_status(
        8.0,
        {"purchase_status": "开放申购", "daily_purchase_limit": 100.0, "min_purchase_amount": 10.0},
    )

    assert out["buy_amount"] == 0.0
    assert out["blocked_by_min_purchase"] is True
    assert out["is_purchasable"] is False


def test_purchase_execution_status_without_status_uses_model_amount() -> None:
    out = purchase_execution_status(12.5, None)

    assert out["buy_amount"] == 12.5
    assert out["is_purchasable"] is True
    assert out["blocked_by_purchase_status"] is False
    assert out["blocked_by_min_purchase"] is False
    assert out["capped_by_daily_limit"] is False
