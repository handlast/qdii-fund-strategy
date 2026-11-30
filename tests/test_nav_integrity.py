from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

import core.factor_utils as factor_utils
import core.metrics as metrics


def test_legacy_frame_selects_nav_as_unit_nav_unadjusted() -> None:
    df = pd.DataFrame(
        {
            "date": ["2026-01-01", "2026-01-02"],
            "nav": [1.0, 1.1],
        }
    )

    selection = metrics.select_nav_series(df, usage="return_metric", context="legacy_frame")

    assert selection.selected_column == "nav"
    assert selection.nav_type == "unit_nav"
    assert selection.return_basis == "unit_nav_unadjusted"
    assert selection.dividend_adjusted is False
    assert "unit_nav_unadjusted" in selection.flags
    assert "legacy_nav_column" in selection.flags


def test_legacy_csv_load_nav_series_marks_unit_nav_unadjusted(tmp_path, monkeypatch) -> None:
    dates = pd.date_range("2026-01-01", periods=60, freq="D")
    df = pd.DataFrame({"date": dates, "nav": np.linspace(1.0, 1.59, len(dates))})
    df.to_csv(tmp_path / "TEST.csv", index=False)
    monkeypatch.setattr(metrics, "NAV_DIR", tmp_path)

    series = metrics.load_nav_series("TEST")

    assert series is not None
    metadata = series.attrs["nav_selection"]
    assert metadata["selected_column"] == "nav"
    assert metadata["return_basis"] == "unit_nav_unadjusted"
    assert metadata["dividend_adjusted"] is False


def test_return_metric_prefers_adjusted_nav() -> None:
    df = pd.DataFrame(
        {
            "date": ["2026-01-01", "2026-01-02"],
            "nav": [1.0, 0.9],
            "acc_nav": [1.0, 1.0],
            "adjusted_nav": [1.0, 1.02],
        }
    )

    selection = metrics.select_nav_series(df, usage="return_metric")

    assert selection.selected_column == "adjusted_nav"
    assert selection.nav_type == "adjusted_nav"
    assert selection.return_basis == "adjusted_nav"
    assert selection.dividend_adjusted is True
    np.testing.assert_allclose(selection.series.to_numpy(), [1.0, 1.02])


def test_return_metric_uses_acc_nav_when_adjusted_missing() -> None:
    df = pd.DataFrame(
        {
            "date": ["2026-01-01", "2026-01-02"],
            "nav": [1.0, 0.9],
            "acc_nav": [1.0, 1.01],
        }
    )

    selection = metrics.select_nav_series(df, usage="drawdown")

    assert selection.selected_column == "acc_nav"
    assert selection.return_basis == "acc_nav"
    assert selection.dividend_adjusted is True


def test_execution_price_uses_unit_nav_even_when_adjusted_exists() -> None:
    df = pd.DataFrame(
        {
            "date": ["2026-01-01", "2026-01-02"],
            "unit_nav": [1.0, 0.9],
            "nav": [1.2, 1.3],
            "adjusted_nav": [1.0, 1.1],
        }
    )

    selection = metrics.select_nav_series(df, usage="execution_price")

    assert selection.selected_column == "unit_nav"
    assert selection.nav_type == "unit_nav"
    assert selection.usage == "execution_price"
    assert selection.return_basis == "execution_price_unit_nav"
    assert selection.dividend_adjusted is False
    np.testing.assert_allclose(selection.series.to_numpy(), [1.0, 0.9])


def test_qdii_nav_basis_marker_rejects_adjusted_claim_when_only_unit_nav() -> None:
    df = pd.DataFrame(
        {
            "date": ["2026-07-01", "2026-07-02"],
            "unit_nav": [1.0, 1.01],
        }
    )

    selection = metrics.select_nav_series(df, usage="return_metric", context="qdii_unit_only")

    assert selection.selected_column == "unit_nav"
    assert selection.return_basis == "unit_nav_unadjusted"
    assert selection.dividend_adjusted is False
    assert "unit_nav_unadjusted" in selection.flags
    assert "adjusted_nav" not in selection.return_basis


def test_qdii_execution_price_uses_unit_nav_even_when_return_basis_adjusted() -> None:
    df = pd.DataFrame(
        {
            "date": ["2026-07-01", "2026-07-02"],
            "unit_nav": [1.0, 0.9],
            "adjusted_nav": [1.0, 1.2],
        }
    )

    return_selection = metrics.select_nav_series(df, usage="return_metric", context="qdii_return")
    execution_selection = metrics.select_nav_series(df, usage="execution_price", context="qdii_execution")

    assert return_selection.selected_column == "adjusted_nav"
    assert return_selection.return_basis == "adjusted_nav"
    assert execution_selection.selected_column == "unit_nav"
    assert execution_selection.return_basis == "execution_price_unit_nav"
    np.testing.assert_allclose(execution_selection.series.to_numpy(), [1.0, 0.9])


def test_duplicate_date_raises() -> None:
    df = pd.DataFrame(
        {
            "date": ["2026-01-01", "2026-01-01"],
            "nav": [1.0, 1.1],
        }
    )

    with pytest.raises(ValueError, match="duplicate date"):
        metrics.validate_nav_dataframe(df, context="duplicate_test")


def test_non_positive_nav_raises() -> None:
    df = pd.DataFrame(
        {
            "date": ["2026-01-01", "2026-01-02"],
            "nav": [1.0, 0.0],
        }
    )

    with pytest.raises(ValueError, match="must be numeric and > 0"):
        metrics.validate_nav_dataframe(df, context="non_positive_test")


def test_empty_nav_frame_raises() -> None:
    df = pd.DataFrame(columns=["date", "nav"])

    with pytest.raises(ValueError, match="empty data"):
        metrics.validate_nav_dataframe(df, context="empty_test")


def test_compute_daily_returns_uses_adjusted_nav_for_dividend_sample() -> None:
    df = pd.DataFrame(
        {
            "date": ["2026-01-01", "2026-01-02"],
            "nav": [1.0, 0.9],
            "adjusted_nav": [1.0, 1.0],
        }
    )

    returns = metrics.compute_daily_returns(df, "2026-01-01", "2026-01-02")

    np.testing.assert_allclose(returns, [0.0])


def test_load_nav_data_attaches_return_basis_metadata(tmp_path, monkeypatch) -> None:
    df = pd.DataFrame(
        {
            "date": ["2026-01-01", "2026-01-02"],
            "nav": [1.0, 0.9],
            "adjusted_nav": [1.0, 1.0],
        }
    )
    df.to_csv(tmp_path / "000001.csv", index=False)
    monkeypatch.setattr(factor_utils, "NAV_DIR", tmp_path)

    nav_data = factor_utils.load_nav_data(min_len=2)

    assert nav_data["000001"].attrs["return_basis"] == "adjusted_nav"
    assert nav_data["000001"].attrs["dividend_adjusted"] is True


def test_compute_nav_factors_preserves_drawdown_and_monthly_segment_semantics() -> None:
    values = np.ones(252, dtype=float)
    values[20:22] = 0.90
    values[40:43] = 0.94

    factors = factor_utils.compute_nav_factors(
        values,
        min_nav=252,
        hurst_value=0.5,
    )

    peak = np.maximum.accumulate(values)
    drawdown = (values - peak) / np.clip(peak, 1e-10, None)
    recovery_speeds: list[float] = []
    i = 0
    while i < len(values):
        if drawdown[i] >= -0.03:
            i += 1
            continue
        trough_idx = i
        trough_value = drawdown[i]
        while i < len(values) and drawdown[i] < -0.03:
            if drawdown[i] < trough_value:
                trough_value = drawdown[i]
                trough_idx = i
            i += 1
        for recovery_idx in range(trough_idx, len(values)):
            if values[recovery_idx] >= peak[trough_idx]:
                recovery_speeds.append(
                    abs(trough_value) / max(recovery_idx - trough_idx, 1)
                )
                break

    monthly_starts = np.arange(0, len(values) - 20, 20)
    monthly_returns = values[monthly_starts + 20] / values[monthly_starts] - 1
    positive_runs: list[int] = []
    run = 0
    for value in monthly_returns:
        if value > 0:
            run += 1
        else:
            positive_runs.append(run)
            run = 0
    positive_runs.append(run)

    assert factors["recovery_speed"] == pytest.approx(np.mean(recovery_speeds))
    assert factors["dd_frequency"] == pytest.approx(2.0)
    assert factors["max_dd_duration"] == pytest.approx(3.0)
    assert factors["max_streak"] == pytest.approx(max(positive_runs))
    assert factors["avg_monthly_ret"] == pytest.approx(np.mean(monthly_returns))
    assert factors["positive_month_pct"] == pytest.approx(np.mean(monthly_returns > 0))


def test_compute_nav_factors_finite_fast_path_matches_nonfinite_filtering() -> None:
    finite_values = np.linspace(1.0, 1.8, 300, dtype=float)
    nonfinite_values = finite_values.copy()
    nonfinite_values[10] = np.nan
    nonfinite_values[11] = np.inf
    clean_values = nonfinite_values[np.isfinite(nonfinite_values)]

    finite_factors = factor_utils.compute_nav_factors(
        clean_values,
        min_nav=252,
        hurst_value=0.5,
    )
    nonfinite_factors = factor_utils.compute_nav_factors(
        nonfinite_values,
        min_nav=252,
        hurst_value=0.5,
    )

    assert nonfinite_factors == finite_factors
