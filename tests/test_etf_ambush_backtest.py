from __future__ import annotations

import math
from pathlib import Path

import pytest

from scripts.backtest_etf_ambush import (
    MAX_HOLDING_DAYS,
    ambush_entry_condition,
    compute_ambush_signals,
    run_backtests,
    simulate_ambush,
)
from scripts.backtest_short_term_etf import BacktestError, PriceRow, load_market_data


def _row(
    day: int,
    *,
    open_price: float = 10.0,
    high: float = 10.2,
    low: float = 9.8,
    close: float = 10.0,
    volume: float = 1000.0,
) -> PriceRow:
    return PriceRow(
        date=f"2024-{1 + (day - 1) // 28:02d}-{1 + (day - 1) % 28:02d}",
        open=open_price,
        high=high,
        low=low,
        close=close,
        volume=volume,
        amount=volume * close,
    )


def _flat_rows(count: int) -> list[PriceRow]:
    return [
        _row(
            index + 1,
            open_price=10.0,
            high=10.1,
            low=9.9,
            close=10.0,
            volume=1000.0,
        )
        for index in range(count)
    ]


def _pad_rows(rows: list[PriceRow], total: int = 20) -> list[PriceRow]:
    return [
        *rows,
        *[_row(len(rows) + offset + 1) for offset in range(total - len(rows))],
    ]


def _simulate(
    rows: list[PriceRow],
    signals: list[bool],
    atr14: list[float | None],
    box_low10: list[float | None],
    *,
    cost: float = 0.0005,
) -> dict:
    return simulate_ambush(
        rows,
        signals,
        atr14=atr14,
        box_low10=box_low10,
        cost_per_side=cost,
    )


def test_entry_conditions_are_all_required() -> None:
    values = {
        "close": 10.1,
        "close_ma60": 10.0,
        "volume_ma5": 90.0,
        "volume_ma20": 100.0,
        "atr_ratio": 0.02,
        "ratio_q20": 0.02,
    }
    assert ambush_entry_condition(**values) is True
    assert (
        ambush_entry_condition(**{**values, "volume_ma5": values["volume_ma20"]})
        is False
    )
    assert ambush_entry_condition(**{**values, "close": values["close_ma60"]}) is False
    assert (
        ambush_entry_condition(**{**values, "atr_ratio": values["ratio_q20"] + 0.001})
        is False
    )


def test_indicators_use_no_future_rows() -> None:
    rows = _flat_rows(80)
    baseline_signals, baseline = compute_ambush_signals(rows[:60])
    changed = list(rows[:60])
    changed.append(_row(61, open_price=100.0, high=120.0, low=80.0, close=110.0))
    extended_signals, extended = compute_ambush_signals(changed)
    assert baseline_signals == extended_signals[:60]
    for key in baseline:
        assert baseline[key] == extended[key][:60]


def test_all_three_conditions_can_emit_ambush_signal() -> None:
    rows = [
        _row(
            index + 1,
            open_price=10.0,
            high=10.5,
            low=9.5,
            close=10.0,
            volume=1000.0 if index < 67 else 100.0,
        )
        for index in range(73)
    ]
    rows[-1] = _row(
        73,
        open_price=10.0,
        high=10.01,
        low=9.99,
        close=10.01,
        volume=100.0,
    )
    signals, indicators = compute_ambush_signals(rows)
    assert signals[-1] is True
    assert float(indicators["volume_ma5"][-1]) < float(indicators["volume_ma20"][-1])
    assert rows[-1].close > float(indicators["close_ma60"][-1])
    assert float(indicators["atr_ratio"][-1]) <= float(indicators["ratio_q20"][-1])


def test_signal_enters_next_open_and_cannot_exit_same_day() -> None:
    rows = [
        _row(1),
        _row(2),
        _row(3, open_price=10.0, high=10.0, low=7.5, close=8.0),
        _row(4, open_price=8.0, high=8.4, low=7.8, close=8.2),
        _row(5),
        _row(6),
    ]
    rows = _pad_rows(rows)
    result = _simulate(
        rows,
        [False, True] + [False] * (len(rows) - 2),
        [0.5] * len(rows),
        [1.0] * len(rows),
    )
    trade = result["trades"][0]
    assert trade["signal_date"] == "2024-01-02"
    assert trade["entry_date"] == "2024-01-03"
    assert trade["exit_date"] == "2024-01-04"
    assert trade["holding_days"] == 2
    assert trade["exit_reason"] == "STOP_LOSS"


def test_box_low_and_atr_stop_both_route_to_stop_loss() -> None:
    rows = [
        _row(1),
        _row(2),
        _row(3, open_price=10.0, close=10.0),
        _row(4, close=9.7),
        _row(5),
        _row(6),
    ]
    rows = _pad_rows(rows)
    signals = [False, True] + [False] * (len(rows) - 2)
    by_box = _simulate(
        rows,
        signals,
        [0.05] * len(rows),
        [9.8] * len(rows),
    )["trades"][0]
    assert by_box["exit_reason"] == "STOP_LOSS"
    assert by_box["exit_date"] == "2024-01-04"

    by_atr = _simulate(
        rows,
        signals,
        [0.15] * len(rows),
        [1.0] * len(rows),
    )["trades"][0]
    assert by_atr["exit_reason"] == "STOP_LOSS"
    assert by_atr["exit_date"] == "2024-01-04"


def test_trailing_stop_uses_peak_close_and_entry_atr() -> None:
    rows = [
        _row(1),
        _row(2),
        _row(3, open_price=10.0, close=10.5, high=10.6, low=9.9),
        _row(4, close=10.28, high=10.3, low=10.2),
        _row(5, close=10.2),
        _row(6, close=10.2),
    ]
    rows = _pad_rows(rows)
    trade = _simulate(
        rows,
        [False, True] + [False] * (len(rows) - 2),
        [0.1] * len(rows),
        [1.0] * len(rows),
    )["trades"][0]
    assert trade["peak_close"] == 10.5
    assert trade["exit_reason"] == "TRAILING_STOP"
    assert trade["exit_date"] == "2024-01-04"


def test_time_exit_occurs_on_fifteenth_holding_day() -> None:
    rows = [
        _row(
            day,
            open_price=10.0,
            high=10.1,
            low=9.9,
            close=10.0,
        )
        for day in range(1, 21)
    ]
    signals = [False, True] + [False] * 18
    trade = _simulate(
        rows,
        signals,
        [1.0] * len(rows),
        [1.0] * len(rows),
    )["trades"][0]
    assert trade["holding_days"] == MAX_HOLDING_DAYS
    assert trade["exit_reason"] == "TIME_EXIT"
    assert trade["entry_date"] == rows[2].date
    assert trade["exit_date"] == rows[16].date


def test_both_sides_charge_cost() -> None:
    rows = [
        _row(
            day,
            open_price=10.0,
            high=10.2,
            low=9.8,
            close=10.0,
        )
        for day in range(1, 20)
    ]
    cost = 0.001
    trade = _simulate(
        rows,
        [False, True] + [False] * 17,
        [1.0] * len(rows),
        [1.0] * len(rows),
        cost=cost,
    )["trades"][0]
    expected = (10.0 * (1.0 - cost)) / (10.0 * (1.0 + cost)) - 1.0
    assert math.isclose(trade["net_return"], expected, abs_tol=1e-12)


def test_incomplete_exit_horizon_is_skipped() -> None:
    rows = _flat_rows(16)
    result = _simulate(
        rows,
        [False] * 15 + [True],
        [1.0] * len(rows),
        [1.0] * len(rows),
    )
    assert result["trades"] == []
    assert result["skipped_for_end"] == 1


def test_manifest_and_trade_count_conservation() -> None:
    data, manifest = load_market_data()
    assert len(data) == 7
    assert len(manifest["excluded"]) == 28
    dates = {row.date for row in data["513100"].rows}
    assert "2022-01-13" not in dates

    result = run_backtests()
    for scenario in result["scenarios"].values():
        aggregate = scenario["aggregate"]
        assert aggregate["trade_count"] == len(scenario["trades"])
        assert aggregate["trade_count"] == sum(
            item["trade_count"] for item in aggregate["instrument_details"].values()
        )
        assert (
            sum(
                exit_data["count"] for exit_data in aggregate["exit_breakdown"].values()
            )
            == aggregate["trade_count"]
        )


def test_invalid_signal_context_is_rejected() -> None:
    rows = _flat_rows(17)
    with pytest.raises(BacktestError, match="ATR/box context"):
        _simulate(
            rows,
            [False, True] + [False] * (len(rows) - 2),
            [None] * len(rows),
            [None] * len(rows),
        )


def test_clean_files_are_not_rewritten() -> None:
    clean_dir = Path(__file__).resolve().parents[1] / "data" / "short_term" / "clean"
    before = {
        path.name: (path.stat().st_size, path.stat().st_mtime_ns)
        for path in clean_dir.glob("*.csv")
    }
    run_backtests()
    after = {
        path.name: (path.stat().st_size, path.stat().st_mtime_ns)
        for path in clean_dir.glob("*.csv")
    }
    assert after == before
