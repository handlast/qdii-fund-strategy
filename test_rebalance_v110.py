from __future__ import annotations

import pytest

from rebalance_v110 import DEFAULT_TARGETS, calc_incremental_buys


def test_exact_rebalance_to_target_weights() -> None:
    current = {"460300": 1900.0, "160119": 1800.0, "020602": 1700.0, "006961": 12600.0}
    cash = 2000.0
    buys = calc_incremental_buys(current, cash)

    assert DEFAULT_TARGETS == {
        "460300": 0.10,
        "160119": 0.10,
        "020602": 0.10,
        "006961": 0.70,
    }
    assert buys == {"460300": 100.0, "160119": 200.0, "020602": 300.0, "006961": 1400.0}
    assert round(sum(buys.values()), 2) == cash
    total_after = sum(current.values()) + cash
    for code, target in DEFAULT_TARGETS.items():
        assert (current[code] + buys[code]) / total_after == pytest.approx(target)


def test_insufficient_cash_allocates_by_positive_gap_proportion() -> None:
    # 注入后正缺口分别为 80、120、200 元。只有 300 元可分配。
    current = {"460300": 1130.0, "160119": 950.0, "020602": 910.0, "006961": 7010.0}
    buys = calc_incremental_buys(current, 300.0, DEFAULT_TARGETS)

    assert buys == {"460300": 0.0, "160119": 60.0, "020602": 90.0, "006961": 150.0}
    assert round(sum(buys.values()), 2) == 300.0


def test_rounding_remainder_goes_to_largest_buy() -> None:
    current = {"460300": 700.0, "160119": 700.0, "020602": 700.0, "006961": 5800.0}
    buys = calc_incremental_buys(current, 100.0, DEFAULT_TARGETS)

    assert buys == {"460300": 33.34, "160119": 33.33, "020602": 33.33, "006961": 0.0}
    assert round(sum(buys.values()), 2) == 100.0


def test_zero_sell_constraint_when_equity_surges() -> None:
    current = {"460300": 3000.0, "160119": 2500.0, "020602": 2000.0, "006961": 10500.0}
    cash = 2000.0
    buys = calc_incremental_buys(current, cash, DEFAULT_TARGETS)

    assert buys == {"460300": 0.0, "160119": 0.0, "020602": 0.0, "006961": 2000.0}
    assert all(amount >= 0.0 for amount in buys.values())
    assert round(sum(buys.values()), 2) == cash
