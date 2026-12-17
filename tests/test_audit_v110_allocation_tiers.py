from datetime import date

import pytest

from scripts.audit_v110_allocation_tiers import (
    TIERS,
    metrics,
    quarter_ends,
    rebalance,
    replay,
)


def days(*values):
    return [date.fromisoformat(value) for value in values]


@pytest.mark.parametrize("fee", [0.0, 0.0015])
def test_weights_and_fee_conserve_value(fee):
    for tiers in TIERS.values():
        for weights in tiers.values():
            assert sum(weights) == pytest.approx(1)
            target, turnover, cost = rebalance([70, 50, 10, 20], weights, fee)
            assert sum(target) + cost == pytest.approx(150)
            assert target == pytest.approx([sum(target) * w for w in weights])
            assert cost == pytest.approx(
                fee * sum(abs(a - b) for a, b in zip(target, [70, 50, 10, 20]))
            )
            assert cost == pytest.approx(fee * turnover)


def test_quarter_end_includes_last_trading_day_and_excludes_partial_quarter():
    calendar = days(
        "2024-03-28", "2024-03-29", "2024-04-01", "2024-06-28", "2024-07-01"
    )
    assert quarter_ends(calendar) == {calendar[1], calendar[3]}


def test_no_lookahead_and_quarter_end_returns_use_old_weights():
    dates = days("2024-03-28", "2024-03-29", "2024-04-01", "2024-04-02")
    panel = list(zip(dates, [(1, 1), (2, 1), (4, 1), (1, 8)]))
    schedule = quarter_ends(dates)
    curve, trades = replay(panel, (0.5, 0.5), schedule, 0.0)
    assert [v for _, v in curve[:3]] == pytest.approx([18000, 27000, 40500])
    assert [t["date"] for t in trades] == ["2024-03-29"]
    prefix_curve, prefix_trades = replay(panel[:2], (0.5, 0.5), schedule, 0.0)
    assert prefix_curve == curve[:2]
    assert prefix_trades == trades


def test_max_drawdown_date_and_scaled_loss():
    dates = days("2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05", "2024-01-08")
    result = metrics(list(zip(dates, [100, 125, 75, 150, 100])))
    assert result["max_drawdown"] == pytest.approx(-0.4)
    assert result["drawdown_peak"] == "2024-01-03"
    assert result["drawdown_trough"] == "2024-01-04"
    assert result["drawdown_on_18000"] == pytest.approx(7200)
