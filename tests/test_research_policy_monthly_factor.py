from __future__ import annotations

import pandas as pd
import pytest

from scripts.research_policy_monthly_factor import (
    SW_CODE_NAMES,
    PolicyMonthlyFactorError,
    build_monthly_ic_results,
    build_monthly_signal_panel,
)


def test_monthly_signal_uses_trailing_window_and_month_end_timing() -> None:
    index = pd.date_range("2023-01-31", periods=4, freq="ME")
    rows, summary = build_monthly_signal_panel(
        [
            {
                "event_date": "2023-01-03",
                "ths_code": "801010",
                "factor_value": 2.0,
                "event_ids": ["e1"],
            },
            {
                "event_date": "2023-02-14",
                "ths_code": "801010",
                "factor_value": 1.0,
                "event_ids": ["e2"],
            },
        ],
        index,
        lookback_months=2,
    )

    by_date = {row["signal_date"]: row for row in rows}
    assert by_date["2023-01-31"]["factor_value"] == 2.0
    assert by_date["2023-02-28"]["factor_value"] == 3.0
    assert by_date["2023-03-31"]["factor_value"] == 1.0
    assert by_date["2023-02-28"]["signal_timing"] == "month_end_after_all_events_in_month"
    assert summary["signal_month_count"] == 3


def test_monthly_ic_starts_after_signal_month() -> None:
    index = pd.date_range("2023-01-31", periods=10, freq="ME")
    monthly = pd.DataFrame(
        {code: [100.0 + i * (j + 1) for i in range(len(index))] for j, code in enumerate(SW_CODE_NAMES)},
        index=index,
    )
    signal_rows = [
        {
            "signal_date": index[2].strftime("%Y-%m-%d"),
            "ths_code": code,
            "factor_value": float(j + 1),
        }
        for j, code in enumerate(SW_CODE_NAMES)
    ]

    result = build_monthly_ic_results(signal_rows, monthly, min_active=5, min_periods=1)

    period = result["horizons"]["1"]["periods"][0]
    assert period["entry_date"] == index[2].strftime("%Y-%m-%d")
    assert period["exit_date"] == index[3].strftime("%Y-%m-%d")
    assert result["horizons"]["1"]["all"]["n_valid_periods"] == 1


def test_monthly_ic_requires_minimum_active_codes() -> None:
    index = pd.date_range("2023-01-31", periods=10, freq="ME")
    monthly = pd.DataFrame(100.0, index=index, columns=sorted(SW_CODE_NAMES))
    signal_rows = [
        {"signal_date": index[0].strftime("%Y-%m-%d"), "ths_code": "801010", "factor_value": 1.0},
        {"signal_date": index[0].strftime("%Y-%m-%d"), "ths_code": "801030", "factor_value": 1.0},
    ]

    result = build_monthly_ic_results(signal_rows, monthly, min_active=5, min_periods=1)

    assert result["horizons"]["1"]["all"]["n_valid_periods"] == 0
    assert result["horizons"]["1"]["periods"][0]["invalid_reason"] == "insufficient_active_cross_section"


def test_monthly_signal_rejects_non_positive_lookback() -> None:
    with pytest.raises(PolicyMonthlyFactorError, match="lookback_months"):
        build_monthly_signal_panel([], pd.date_range("2023-01-31", periods=2, freq="ME"), lookback_months=0)


def test_monthly_independence_treats_missing_signal_month_as_unavailable() -> None:
    index = pd.date_range("2023-01-31", periods=10, freq="ME")
    monthly = pd.DataFrame(100.0, index=index, columns=sorted(SW_CODE_NAMES))
    signal_rows = [
        {
            "signal_date": "2022-12-31",
            "ths_code": code,
            "factor_value": float(i + 1),
        }
        for i, code in enumerate(SW_CODE_NAMES)
    ]

    result = build_monthly_ic_results(signal_rows, monthly, min_active=5, min_periods=1)

    assert result["horizons"]["1"]["independence"]["unavailable_dates"] == 1
