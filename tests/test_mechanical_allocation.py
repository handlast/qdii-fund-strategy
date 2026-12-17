from __future__ import annotations

import math

import pytest

from scripts.mechanical_allocation import (
    DEFAULT_TARGETS,
    calc_incremental_buys,
)


def test_incremental_buys_follow_positive_target_gaps() -> None:
    buys = calc_incremental_buys(
        {
            "460300": 300.0,
            "160119": 300.0,
            "020602": 200.0,
            "006961": 200.0,
        },
        1000.0,
        DEFAULT_TARGETS,
    )
    assert buys == {
        "460300": 300.0,
        "160119": 300.0,
        "020602": 200.0,
        "006961": 200.0,
    }


def test_overweight_equity_receives_no_new_cash() -> None:
    buys = calc_incremental_buys(
        {
            "460300": 5000.0,
            "160119": 3000.0,
            "020602": 1000.0,
            "006961": 1000.0,
        },
        1000.0,
        DEFAULT_TARGETS,
    )
    assert buys == {
        "460300": 0.0,
        "160119": 111.11,
        "020602": 444.45,
        "006961": 444.44,
    }
    assert round(sum(buys.values()), 2) == 1000.0


def test_rounding_remainder_is_assigned_to_largest_gap() -> None:
    targets = {"a": 1 / 3, "b": 1 / 3, "c": 1 / 3}
    buys = calc_incremental_buys({"a": 0.0, "b": 0.0, "c": 0.0}, 10.0, targets)
    assert list(buys.values()) == [3.34, 3.33, 3.33]
    assert round(sum(buys.values()), 2) == 10.0
    assert all(math.isclose(value, 3.33, abs_tol=0.01) for value in buys.values())


def test_zero_cash_returns_zeros() -> None:
    current = {"460300": 600.0, "160119": 600.0, "020602": 400.0, "006961": 400.0}
    assert calc_incremental_buys(current, 0.0) == {
        code: 0.0 for code in DEFAULT_TARGETS
    }


def test_invalid_inputs_fail_closed() -> None:
    current = {code: 0.0 for code in DEFAULT_TARGETS}
    with pytest.raises(ValueError, match="总和"):
        calc_incremental_buys(current, 100.0, {"460300": 0.5})
    with pytest.raises(ValueError, match="新增资金"):
        calc_incremental_buys(current, -1.0)
    with pytest.raises(ValueError, match="缺少当前市值"):
        calc_incremental_buys({"460300": 0.0}, 100.0)
