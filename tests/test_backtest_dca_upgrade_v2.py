from __future__ import annotations

import json

import numpy as np
import pandas as pd

from scripts import backtest_dca_upgrade_v2 as upgrade


def frame(values: list[float], start: str = "2023-01-03") -> pd.DataFrame:
    return pd.DataFrame(
        {"A": values},
        index=pd.to_datetime(pd.date_range(start, periods=len(values), freq="B")),
    )


def test_hfq_panel_contains_28_complete_aligned_assets() -> None:
    prices, hedge, check = upgrade.load_hfq_data()
    assert prices.shape == (945, 27)
    assert hedge.shape == (945,)
    assert np.isfinite(prices.to_numpy(dtype=float)).all()
    assert np.isfinite(hedge).all()
    assert (prices.to_numpy(dtype=float) > 0).all()
    assert (hedge > 0).all()
    assert check["success_count"] == 28
    assert check["aligned_count"] == 28
    assert check["complete"] is True
    assert check["date_aligned"] is True
    assert len(check["assets"]) == 28
    assert {row["etf_code"] for row in check["assets"]} == set(prices.columns) | {
        upgrade.SAFE_CODE
    }
    assert all(row["trading_days"] == 945 for row in check["assets"])
    assert all(row["aligned_with_511010"] for row in check["assets"])
    assert all(value == [] for value in check["checks"].values())


def test_511010_holding_return_enters_time_weighted_nav() -> None:
    prices = frame([100.0, 100.0, 100.0])
    amounts = np.array([[100.0], [0.0], [0.0]])
    hedge = np.array([100.0, 110.0, 110.0])
    run = upgrade.simulate(prices, amounts, hedge, "B1", fee=0)
    assert np.isclose(run["equity"][0], 70.0)
    assert np.isclose(run["safe"][0], 30.0)
    assert np.isclose(run["equity"][1], 70.0)
    assert np.isclose(run["safe"][1], 33.0)
    assert np.isclose(run["curve"][1], 1.03)
    assert np.isclose(run["curve"][2], 1.03)


def test_quarter_end_signal_executes_on_next_trading_day() -> None:
    dates = pd.to_datetime(["2023-03-30", "2023-03-31", "2023-04-03"])
    prices = pd.DataFrame({"A": [100.0, 110.0, 110.0]}, index=dates)
    amounts = np.full((3, 1), 100.0)
    run = upgrade.simulate(
        prices,
        amounts,
        np.ones(3),
        "B1",
        fee=0,
    )
    event = run["rebalance_events"][0]
    assert event["trigger"] == "quarter_end"
    assert event["signal_date"] == "2023-03-31"
    assert event["execution_date"] == "2023-04-03"


def test_five_point_drift_triggers_next_day_rebalance() -> None:
    prices = frame([100.0, 200.0, 200.0, 200.0])
    amounts = np.array([[100.0], [0.0], [0.0], [0.0]])
    run = upgrade.simulate(
        prices,
        amounts,
        np.ones(4),
        "B1",
        fee=0,
    )
    event = run["rebalance_events"][0]
    assert event["trigger"] == "deviation_band"
    assert event["signal_date"] == "2023-01-04"
    assert event["execution_date"] == "2023-01-05"
    assert event["kind"] == "sell_equity"
    assert np.isclose(run["equity"][2] / run["portfolio"][2], 0.70)


def test_rebalance_plan_hits_60_40_after_two_sided_cost() -> None:
    equity, safe, safe_price = 900.0, 100.0, 1.0
    order = upgrade.plan_rebalance(
        equity,
        safe,
        safe,
        safe_price,
        np.array([1.0]),
        equity_target=0.60,
        fee=upgrade.FEE,
        safe_fee=upgrade.FEE,
    )
    assert order and order["kind"] == "sell_equity"
    sold = equity * order["fraction"]
    post_equity = equity - sold
    post_safe = safe + sold * (1 - upgrade.FEE) / (1 + upgrade.FEE)
    assert np.isclose(post_equity / (post_equity + post_safe), 0.60)


def test_report_metadata_preserves_research_boundary() -> None:
    report = json.loads((upgrade.OUTPUT / "summary.json").read_text(encoding="utf-8"))
    assert report["schema"] == "dca_upgrade_v2"
    assert report["research_only"] is True
    assert report["gate_unlock"] is False
    assert report["production_allowed"] is False
    assert report["backtest_credibility"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert set(report["groups"]) == {"A", "B1", "B2", "B3"}
