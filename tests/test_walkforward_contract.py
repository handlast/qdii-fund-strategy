from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from core.ic_engine import (
    compute_panel_ic,
    compute_panel_ic_multi,
    compute_ts_ic,
    compute_walkforward_from_series,
)


def _panel_nav(
    dates: list[str],
    values: dict[str, list[float]],
) -> pd.DataFrame:
    return pd.DataFrame(values, index=pd.to_datetime(dates))


def test_forward_pair_uses_each_funds_real_dates_without_ffill() -> None:
    nav = _panel_nav(
        ["2024-01-01", "2024-01-03", "2024-01-04"],
        {
            "a": [1.0, 1.1, 1.2],
            "b": [1.0, np.nan, 1.4],
            "c": [1.0, 1.3, 1.5],
        },
    )
    result = compute_panel_ic(
        {pd.Timestamp("2024-01-01"): {"a": 1.0, "b": 2.0, "c": 3.0}},
        nav,
        direction=1,
        forward_days=1,
        min_periods=1,
        min_obs=3,
    )

    assert result["mean_ic"] == pytest.approx(0.5)
    assert result["n_valid"] == 1
    chronology = result["chronology"][0]
    assert chronology["return_end_date_by_code"]["b"] == "2024-01-04"
    assert chronology["return_end_date_by_code"]["a"] == "2024-01-03"


def test_panel_ic_multi_default_requires_thirty_funds_per_date() -> None:
    dates = pd.date_range("2024-01-01", periods=2, freq="D")
    codes = [f"f{i:02d}" for i in range(29)]
    nav = pd.DataFrame(
        {code: [1.0, 1.0 + (i + 1) / 100.0] for i, code in enumerate(codes)},
        index=dates,
    )
    panels = {
        dates[0]: {code: float(i + 1) for i, code in enumerate(codes)},
    }

    result = compute_panel_ic_multi(panels, nav, direction=1, forward_days=1)

    assert result["spearman"]["n_valid"] == 0
    assert result["spearman"]["status"] == "insufficient_valid_observations"
    assert result["spearman"]["invalid_reason_counts"]["insufficient_cross_section"] == 1


def test_panel_ic_multi_default_requires_twelve_valid_periods() -> None:
    dates = pd.date_range("2024-01-01", periods=2, freq="D")
    codes = [f"f{i:02d}" for i in range(30)]
    nav = pd.DataFrame(
        {code: [1.0, 1.0 + (i + 1) / 100.0] for i, code in enumerate(codes)},
        index=dates,
    )
    panels = {dates[0]: {code: float(i + 1) for i, code in enumerate(codes)}}

    result = compute_panel_ic_multi(panels, nav, direction=1, forward_days=1)

    assert result["spearman"]["n_valid"] == 1
    assert result["spearman"]["valid"] is False
    assert result["spearman"]["status"] == "insufficient_valid_observations"


def test_return_end_after_train_end_is_excluded() -> None:
    dates = pd.date_range("2024-01-01", periods=4, freq="D")
    nav = _panel_nav(
        [str(value.date()) for value in dates],
        {
            "a": [1.0, 1.1, 1.2, 1.3],
            "b": [1.0, 1.2, 1.3, 1.4],
            "c": [1.0, 1.3, 1.4, 1.5],
        },
    )
    panels = {
        dates[0]: {"a": 1.0, "b": 2.0, "c": 3.0},
        dates[1]: {"a": 1.0, "b": 2.0, "c": 3.0},
    }
    result = compute_panel_ic(
        panels,
        nav,
        direction=1,
        forward_days=1,
        min_periods=1,
        min_obs=3,
        train_end=dates[1],
    )

    assert result["n_total"] == 2
    assert result["n_valid"] == 1
    assert result["n_invalid"] == 1
    assert result["invalid_reason_counts"]["return_end_after_train_end"] >= 1


def test_feature_as_of_and_available_dates_are_chronology_gated() -> None:
    dates = pd.date_range("2024-01-01", periods=3, freq="D")
    nav = _panel_nav(
        [str(value.date()) for value in dates],
        {
            "a": [1.0, 1.1, 1.2],
            "b": [1.0, 1.2, 1.3],
            "c": [1.0, 1.3, 1.4],
        },
    )
    result = compute_panel_ic(
        {dates[0]: {"a": 1.0, "b": 2.0, "c": 3.0}},
        nav,
        direction=1,
        forward_days=1,
        min_periods=1,
        min_obs=3,
        decision_date=dates[0],
        feature_metadata={
            dates[0]: {
                "feature_as_of_date": "2024-01-02",
                "feature_available_date": "2024-01-02",
            }
        },
    )

    assert result["n_valid"] == 0
    assert result["invalid_reason_counts"]["feature_as_of_after_evaluation"] == 1
    assert result["invalid_reason_counts"]["feature_available_after_decision"] == 1


def test_hand_calculated_positive_and_zero_spearman_are_preserved() -> None:
    dates = pd.date_range("2024-01-01", periods=3, freq="D")
    positive = _panel_nav(
        [str(value.date()) for value in dates],
        {code: [1.0, value, value + 0.01] for code, value in zip("abc", [1.1, 1.2, 1.3])},
    )
    positive_result = compute_panel_ic(
        {dates[0]: {"a": 1.0, "b": 2.0, "c": 3.0}},
        positive,
        1,
        forward_days=1,
        min_periods=1,
        min_obs=3,
    )
    assert positive_result["mean_ic"] == pytest.approx(1.0)

    zero = _panel_nav(
        [str(value.date()) for value in dates],
        {
            "a": [1.0, 2.0, 2.1],
            "b": [1.0, 4.0, 4.1],
            "c": [1.0, 1.0, 1.1],
            "d": [1.0, 3.0, 3.1],
        },
    )
    zero_result = compute_panel_ic(
        {dates[0]: {"a": 1.0, "b": 2.0, "c": 3.0, "d": 4.0}},
        zero,
        1,
        forward_days=1,
        min_periods=1,
        min_obs=4,
    )
    assert zero_result["mean_ic"] == pytest.approx(0.0)
    assert zero_result["n_valid"] == 1


def test_zero_variance_icir_is_undefined_and_direction_is_applied_once() -> None:
    dates = pd.date_range("2024-01-01", periods=4, freq="D")
    nav = _panel_nav(
        [str(value.date()) for value in dates],
        {
            "a": [1.0, 1.3, 1.6, 1.9],
            "b": [1.0, 1.2, 1.4, 1.6],
            "c": [1.0, 1.1, 1.2, 1.3],
        },
    )
    panels = {
        dates[0]: {"a": 1.0, "b": 2.0, "c": 3.0},
        dates[1]: {"a": 1.0, "b": 2.0, "c": 3.0},
    }
    result = compute_panel_ic(
        panels,
        nav,
        direction=-1,
        forward_days=1,
        min_periods=1,
        min_obs=3,
    )
    assert result["mean_ic"] == pytest.approx(1.0)
    assert result["ic_std"] == pytest.approx(0.0)
    assert result["icir"] is None
    assert result["icir_status"] == "zero_variance_undefined"


def test_invalid_observations_and_all_invalid_weights_do_not_create_baseline() -> None:
    dates = pd.date_range("2024-01-01", periods=2, freq="D")
    nav = _panel_nav(
        [str(value.date()) for value in dates],
        {"a": [1.0, 1.1], "b": [1.0, 1.2], "c": [1.0, 1.3]},
    )
    invalid = compute_panel_ic(
        {dates[0]: {"a": 1.0, "b": 1.0, "c": 1.0}},
        nav,
        1,
        forward_days=1,
        min_periods=1,
        min_obs=3,
    )
    assert invalid["n_valid"] == 0
    assert invalid["invalid_reason_counts"]["constant_factor"] >= 1

    from scripts.factor_walkforward import weight_by_train_ic

    weights = weight_by_train_ic(
        pd.DataFrame({"factor": [1.0] * 30}, index=[f"f{i}" for i in range(30)]),
        pd.Series(np.linspace(0.0, 1.0, 30), index=[f"f{i}" for i in range(30)]),
        ["factor"],
    )
    assert weights == {}


def test_chronology_exposes_distinct_signal_decision_execution_dates() -> None:
    dates = pd.date_range("2024-01-01", periods=2, freq="D")
    nav = _panel_nav(
        [str(value.date()) for value in dates],
        {"a": [1.0, 1.1], "b": [1.0, 1.2], "c": [1.0, 1.3]},
    )
    result = compute_panel_ic(
        {dates[0]: {"a": 1.0, "b": 2.0, "c": 3.0}},
        nav,
        1,
        forward_days=1,
        min_periods=1,
        min_obs=3,
        signal_date="2024-01-01",
        decision_date="2024-01-02",
        execution_date="2024-01-03",
        basis_metadata={"return_basis": "unit_nav_unadjusted_research_only"},
        registry_snapshot={"factor": {"direction": 1}},
    )
    chronology = result["chronology"][0]
    assert chronology["signal_date"] != chronology["execution_date"]
    assert chronology["decision_date"] == "2024-01-02"
    assert chronology["basis_metadata"]["return_basis"] == "unit_nav_unadjusted_research_only"
    assert chronology["registry_snapshot"]["factor"]["direction"] == 1


def test_walkforward_keeps_invalid_dates_and_does_not_shift_oos_pair() -> None:
    observations = [
        {"evaluation_date": "2024-01-01", "ic": 0.1},
        {"evaluation_date": "2024-01-02", "ic": None, "invalid_reason": "constant_factor"},
        {"evaluation_date": "2024-01-03", "ic": 0.2},
        {"evaluation_date": "2024-01-04", "ic": 0.3},
    ]
    result = compute_walkforward_from_series(observations, min_train=2)

    assert result["strict_oos"] is True
    assert result["n_total"] == 4
    assert result["n_invalid"] == 1
    assert result["invalid_reason_counts"]["constant_factor"] == 1
    assert result["oos_series"][0]["evaluation_date"] == "2024-01-04"
    assert result["oos_series"][0]["train_end"] == "2024-01-03"


def test_scalar_market_factor_uses_time_series_ic_not_panel_ic() -> None:
    dates = pd.date_range("2024-01-01", periods=35, freq="D")
    increments = np.linspace(0.001, 0.035, len(dates))
    nav = pd.DataFrame(
        {
            "a": np.cumprod(1.0 + increments),
            "b": np.cumprod(1.0 + increments * 1.1),
        },
        index=dates,
    )
    scalar = pd.Series(np.linspace(1.0, 2.0, len(dates)), index=dates)

    ts_result = compute_ts_ic(scalar, nav, forward_days=1)
    assert ts_result is not None
    assert ts_result["metric_kind"] == "time_series"
    assert "n_valid" in ts_result

    panel_result = compute_panel_ic(
        {dt: {"a": float(index), "b": float(index)} for index, dt in enumerate(dates[:-1])},
        nav,
        1,
        forward_days=1,
        min_periods=1,
        min_obs=2,
    )
    assert panel_result["n_valid"] == 0
    assert panel_result["invalid_reason_counts"]["constant_factor"] >= 1


def test_future_nav_after_train_end_does_not_change_factor_ic_series(monkeypatch) -> None:
    import core.walkforward as walkforward

    dates = pd.date_range("2023-10-01", "2024-04-30", freq="D")
    base = {
        str(index): pd.Series(np.arange(len(dates), dtype=float) + index + 1.0, index=dates)
        for index in range(3)
    }
    future_changed = {code: series.copy() for code, series in base.items()}
    future_changed = {
        code: series.where(series.index <= pd.Timestamp("2024-02-29"), series + 10000.0)
        for code, series in future_changed.items()
    }
    monkeypatch.setattr(
        walkforward,
        "compute_nav_factors",
        lambda values, min_nav=120: {"factor": float(values[-1])},
    )

    original = walkforward.compute_factor_ic_series(
        list(base), base, "factor", "2023-10-01", "2024-02-29"
    )
    changed = walkforward.compute_factor_ic_series(
        list(future_changed), future_changed, "factor", "2023-10-01", "2024-02-29"
    )
    assert original == changed
