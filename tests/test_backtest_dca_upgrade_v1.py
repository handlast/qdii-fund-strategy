from __future__ import annotations

import numpy as np
import pandas as pd

from scripts import backtest_dca_upgrade_v1 as upgrade
from scripts.backtest_external_filter_v1 import dca_curve


def frame(values: list[float], start: str = "2023-01-01") -> pd.DataFrame:
    return pd.DataFrame(
        {"A": values}, index=pd.date_range(start, periods=len(values), freq="D")
    )


def test_baseline_matches_original_and_fee_is_charged() -> None:
    prices = frame([100, 110, 99, 102])
    amounts = np.array([[100.0], [100.0], [100.0], [100.0]])
    zero = upgrade.simulate(prices, amounts, np.ones(4), "A", fee=0)
    paid = upgrade.simulate(prices, amounts, np.ones(4), "A")
    np.testing.assert_allclose(zero["curve"], dca_curve(prices.to_numpy(), amounts))
    assert np.isclose(paid["curve"][0], 1 / (1 + upgrade.FEE))
    assert paid["costs"].sum() > 0
    assert paid["curve"][-1] < zero["curve"][-1]


def test_ma60_confirms_twice_and_executes_next_day() -> None:
    prices = frame([100.0] * 60 + [90.0, 89.0, 88.0, 101.0, 102.0, 103.0])
    gate = upgrade.trend_gate(prices)[:, 0]
    assert gate[60] and gate[61] and not gate[62]
    assert not gate[63] and not gate[64] and gate[65]
    run = upgrade.simulate(
        prices, np.full((len(prices), 1), 10.0), np.ones(len(prices)), "C"
    )
    assert run["defensive_safe"][61] == 0
    assert run["defensive_safe"][62] > 0
    assert run["defensive_safe"][64] > 0
    assert run["defensive_safe"][65] == 0


def test_rebalance_order_is_fixed_at_t_and_filled_t_plus_one() -> None:
    dates = pd.to_datetime(["2023-03-30", "2023-03-31", "2023-04-03"])
    amounts = np.array([[100.0], [100.0], [100.0]])
    prices1 = pd.DataFrame({"A": [100.0, 200.0, 200.0]}, index=dates)
    prices2 = pd.DataFrame({"A": [100.0, 200.0, 400.0]}, index=dates)
    first = upgrade.simulate(prices1, amounts, np.ones(3), "B")
    second = upgrade.simulate(prices2, amounts, np.ones(3), "B")
    event1, event2 = first["rebalance_events"][0], second["rebalance_events"][0]
    assert event1["signal_date"] == "2023-03-31"
    assert event1["execution_date"] == "2023-04-03"
    assert event1["kind"] == "sell_equity"
    assert event1["fraction"] == event2["fraction"]
    assert np.isclose(event2["equity_notional"], 2 * event1["equity_notional"])


def test_plan_hits_target_in_signal_prices_including_two_sided_cost() -> None:
    equity, safe, safe_price = 900.0, 100.0, 1.0
    order = upgrade.plan_rebalance(
        equity, safe, safe, safe_price, np.array([1.0]), upgrade.FEE, upgrade.FEE
    )
    assert order and order["kind"] == "sell_equity"
    sold = equity * order["fraction"]
    post_equity = equity - sold
    post_safe = safe + sold * (1 - upgrade.FEE) / (1 + upgrade.FEE)
    assert np.isclose(post_equity / (post_equity + post_safe), upgrade.TARGET)


def test_empty_or_incomplete_hedge_falls_back_to_cash(tmp_path) -> None:
    days = pd.date_range("2023-01-01", periods=3)
    candidate = tmp_path / "511010.csv"
    candidate.write_text(
        "date,close\n2023-01-01,100\n2023-01-02,101\n", encoding="utf-8"
    )
    prices, details = upgrade.load_hedge(days, candidate, tmp_path)
    np.testing.assert_array_equal(prices, np.ones(3))
    assert details["asset"] == "cash"
    assert details["warnings"]
    candidate.write_text(
        "date,close\n2023-01-01,100\n2023-01-02,101\n2023-01-03,102\n", encoding="utf-8"
    )
    prices, details = upgrade.load_hedge(days, candidate, tmp_path)
    np.testing.assert_array_equal(prices, [100, 101, 102])
    assert details["asset"] == "511010"
    candidate.write_text(
        "date,close,etf_code\n2023-01-01,100,15110102\n2023-01-02,101,15110102\n2023-01-03,102,15110102\n",
        encoding="utf-8",
    )
    _, details = upgrade.load_hedge(days, candidate, tmp_path)
    assert details["asset"] == "cash"


def test_yearly_return_includes_first_trading_day_of_year() -> None:
    days = pd.to_datetime(["2024-12-31", "2025-01-02", "2025-01-03"])
    annual = upgrade.annual_metrics(np.array([1.0, 1.1, 0.99]), days)
    assert np.isclose(annual["2025"]["return"], -0.01)
    assert np.isclose(annual["2025"]["max_drawdown"], -0.1)


def test_ablation_groups_match_before_trend_warmup() -> None:
    prices = frame([100.0, 103.0, 101.0, 102.0])
    amounts = np.full((4, 1), 100.0)
    a = upgrade.simulate(prices, amounts, np.ones(4), "A")
    b = upgrade.simulate(prices, amounts, np.ones(4), "B")
    c = upgrade.simulate(prices, amounts, np.ones(4), "C")
    d = upgrade.simulate(prices, amounts, np.ones(4), "D")
    np.testing.assert_allclose(a["curve"], c["curve"])
    np.testing.assert_allclose(b["curve"], d["curve"])


def test_bond_purchase_pays_the_same_fee_as_equity() -> None:
    prices = frame([100.0, 100.0])
    amounts = np.full((2, 1), 100.0)
    bond = upgrade.simulate(prices, amounts, np.ones(2), "B", hedge_is_etf=True)
    cash = upgrade.simulate(prices, amounts, np.ones(2), "B", hedge_is_etf=False)
    assert np.isclose(bond["costs"].sum(), 200 * upgrade.FEE / (1 + upgrade.FEE))
    assert bond["costs"].sum() > cash["costs"].sum()
