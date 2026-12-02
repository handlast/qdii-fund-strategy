from __future__ import annotations

import math
from pathlib import Path

import pytest

from scripts.backtest_short_term_etf import (
    ALLOWED_ETFS,
    BacktestError,
    PriceRow,
    compute_signals,
    load_market_data,
    simulate_strategy,
)


def _row(
    day: int,
    *,
    open_price: float = 10.0,
    high: float = 10.2,
    low: float = 9.8,
    close: float = 10.0,
) -> PriceRow:
    return PriceRow(
        date=f"2024-01-{day:02d}",
        open=open_price,
        high=high,
        low=low,
        close=close,
        volume=1000.0,
        amount=10000.0,
    )


def test_manifest_selects_exactly_seven_complete_liquid_etfs() -> None:
    data, manifest = load_market_data()
    assert tuple(data) == ALLOWED_ETFS
    assert manifest["included"] == list(ALLOWED_ETFS)
    assert len(manifest["excluded"]) == 28
    assert all(item.rows for item in data.values())


def test_known_513100_gap_is_not_filled() -> None:
    data, _ = load_market_data()
    dates = {row.date for row in data["513100"].rows}
    assert "2022-01-13" not in dates
    assert "2022-01-12" in dates
    assert "2022-01-14" in dates


def test_breakout_uses_only_prior_highs() -> None:
    rows = [_row(day, high=10.2, low=9.8, close=10.0) for day in range(1, 11)]
    rows.append(_row(11, high=10.6, low=10.0, close=10.5))
    signals = compute_signals(rows, "breakout", lookback_high=10)
    assert signals == [False] * 10 + [True]


def test_pullback_requires_drop_and_ma_rebound() -> None:
    rows = [_row(day, high=10.5, low=9.8, close=10.0) for day in range(1, 11)]
    rows.extend(
        [
            _row(11, high=9.7, low=9.2, close=9.4),
            _row(12, high=10.0, low=9.5, close=9.9),
        ]
    )
    signals = compute_signals(
        rows,
        "pullback",
        lookback_high=10,
        pullback_drop=0.03,
        rebound_ma=3,
    )
    assert signals[-1] is True


def test_signal_does_not_depend_on_future_rows() -> None:
    rows = [_row(day, high=10.2, low=9.8, close=10.0) for day in range(1, 11)]
    rows.append(_row(11, high=10.6, low=10.0, close=10.5))
    baseline = compute_signals(rows[:11], "breakout", lookback_high=10)
    extended = compute_signals(
        [*rows[:11], _row(12, high=20.0, low=19.0, close=20.0)],
        "breakout",
        lookback_high=10,
    )
    assert baseline == extended[:11]


def test_signal_enters_only_next_open_and_cannot_exit_same_day() -> None:
    rows = [
        _row(1),
        _row(2),
        _row(3, open_price=10.0, low=7.0, close=8.0),
        _row(4, open_price=8.0, low=7.5, close=8.2),
        _row(5, open_price=8.2, low=8.0, close=8.1),
        _row(6),
    ]
    signals = [False, True, False, False, False, False]
    result = simulate_strategy(
        rows,
        signals,
        strategy="breakout",
        cost_per_side=0.0005,
    )
    trade = result["trades"][0]
    assert trade["signal_date"] == "2024-01-02"
    assert trade["entry_date"] == "2024-01-03"
    assert trade["exit_date"] == "2024-01-04"
    assert trade["exit_reason"] == "STOP_LOSS"
    assert trade["holding_days"] == 2


def test_both_sides_charge_cost() -> None:
    rows = [_row(day) for day in range(1, 7)]
    signals = [False, True, False, False, False, False]
    cost = 0.001
    result = simulate_strategy(
        rows,
        signals,
        strategy="breakout",
        cost_per_side=cost,
        stop_loss=0.5,
        take_profit=0.5,
        max_holding_days=2,
    )
    trade = result["trades"][0]
    expected = (10.0 * (1.0 - cost)) / (10.0 * (1.0 + cost)) - 1.0
    assert math.isclose(trade["net_return"], expected, rel_tol=0, abs_tol=1e-12)


def test_take_profit_and_time_exit_are_close_based() -> None:
    take_profit_rows = [
        _row(1),
        _row(2),
        _row(3, open_price=10.0, close=10.5, high=10.6, low=9.9),
        _row(4, close=10.5, high=10.6, low=10.0),
        _row(5, close=10.0),
        _row(6),
    ]
    take_profit = simulate_strategy(
        take_profit_rows,
        [False, True, False, False, False, False],
        strategy="breakout",
        cost_per_side=0.0005,
    )["trades"][0]
    assert take_profit["exit_reason"] == "TAKE_PROFIT"
    assert take_profit["exit_date"] == "2024-01-04"

    time_rows = [
        _row(1),
        _row(2),
        _row(3, open_price=10.0),
        _row(4),
        _row(5, close=10.01),
        _row(6, close=10.0),
        _row(7, close=10.0),
        _row(8, close=10.0),
    ]
    time_exit = simulate_strategy(
        time_rows,
        [False, True, False, False, False, False, False, False],
        strategy="breakout",
        cost_per_side=0.0005,
    )["trades"][0]
    assert time_exit["exit_reason"] == "TIME_EXIT"
    assert time_exit["holding_days"] == 4
    assert time_exit["exit_date"] == "2024-01-06"


def test_no_signal_rejected_when_exit_horizon_is_incomplete() -> None:
    rows = [_row(day) for day in range(1, 6)]
    signals = [False, False, False, False, True]
    result = simulate_strategy(
        rows,
        signals,
        strategy="breakout",
        cost_per_side=0.0005,
    )
    assert result["trades"] == []
    assert result["skipped_for_end"] == 1


def test_clean_inputs_do_not_get_rewritten() -> None:
    clean_dir = Path(__file__).resolve().parents[1] / "data" / "short_term" / "clean"
    before = {
        path.name: (path.stat().st_size, path.stat().st_mtime_ns)
        for path in clean_dir.glob("*.csv")
    }
    load_market_data()
    after = {
        path.name: (path.stat().st_size, path.stat().st_mtime_ns)
        for path in clean_dir.glob("*.csv")
    }
    assert after == before


def test_invalid_manifest_contract_is_rejected(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        '{"schema_version":"short-term-etf-clean-v1","instruments":[]}',
        encoding="utf-8",
    )
    with pytest.raises(BacktestError, match="lacks required ETF"):
        load_market_data(manifest)
