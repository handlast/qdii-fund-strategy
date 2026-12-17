from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from core.ic_engine import (
    _nav_forward_pair,
    compute_group_ic,
    compute_panel_ic,
    compute_panel_ic_multi,
    compute_panel_ic_multi_period,
    compute_panel_ic_walkforward,
    compute_quantile_returns,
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


def test_quantile_long_short_follows_direction_not_best_observed_quantiles() -> None:
    dates = pd.date_range("2024-01-01", periods=14, freq="D")
    daily_returns = np.array([0.01, 0.03, 0.02, 0.0, -0.01])
    nav = pd.DataFrame(
        {
            f"f{index}": np.r_[1.0, np.cumprod(np.full(13, 1.0 + value))]
            for index, value in enumerate(daily_returns)
        },
        index=dates,
    )
    factors = {f"f{index}": float(index + 1) for index in range(5)}
    panels = {date: factors for date in dates[:13]}

    positive = compute_quantile_returns(
        panels, nav, direction=1, forward_days=1, quantiles=5, min_obs=5
    )
    negative = compute_quantile_returns(
        panels, nav, direction=-1, forward_days=1, quantiles=5, min_obs=5
    )

    assert positive is not None
    assert negative is not None
    assert positive["long_short"] == pytest.approx(-0.02)
    assert negative["long_short"] == pytest.approx(0.02)
    assert positive["mean_by_quantile"][5] - positive["mean_by_quantile"][1] == pytest.approx(
        positive["long_short"]
    )


def test_quantile_returns_reject_incomplete_quantile_bins() -> None:
    dates = pd.date_range("2024-01-01", periods=14, freq="D")
    nav = pd.DataFrame(
        {
            f"f{index}": np.r_[1.0, np.cumprod(np.full(13, 1.0 + 0.01 * index))]
            for index in range(5)
        },
        index=dates,
    )
    factors = {"f0": 1.0, "f1": 1.0, "f2": 2.0, "f3": 2.0, "f4": 3.0}

    result = compute_quantile_returns(
        {date: factors for date in dates[:13]},
        nav,
        direction=1,
        forward_days=1,
        quantiles=5,
        min_obs=5,
    )

    assert result is None


def test_forward_pair_rejects_stale_start_excess_gap_and_long_span() -> None:
    stale = pd.DataFrame(
        {"a": [1.0, np.nan, 1.2]},
        index=pd.to_datetime(["2024-01-01", "2024-01-16", "2024-01-17"]),
    )
    *_, stale_reason = _nav_forward_pair(
        stale, "a", pd.Timestamp("2024-01-16"), horizon=1
    )
    assert stale_reason == "stale_return_start"

    gapped = pd.DataFrame(
        {"a": [1.0, 1.1, 1.2]},
        index=pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-05"]),
    )
    *_, gap_reason = _nav_forward_pair(
        gapped, "a", pd.Timestamp("2024-01-01"), horizon=2, max_gap_days=2
    )
    assert gap_reason == "excessive_nav_gap"

    stretched = pd.DataFrame(
        {"a": np.linspace(1.0, 1.5, 6)},
        index=pd.to_datetime(
            ["2024-01-01", "2024-01-03", "2024-01-05", "2024-01-07", "2024-01-09", "2024-01-11"]
        ),
    )
    *_, span_reason = _nav_forward_pair(
        stretched, "a", pd.Timestamp("2024-01-01"), horizon=5, max_gap_days=2
    )
    assert span_reason == "horizon_span_exceeds_limit"


def test_group_ic_uses_each_funds_next_nav_and_rejects_mixed_basis() -> None:
    from core.metrics import NavBasisError

    dates = pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"])
    nav = pd.DataFrame(
        {"a": [1.0, np.nan, 1.1], "b": [1.0, 1.2, np.nan]},
        index=dates,
    )
    groupby = pd.Series(["same", "same"], index=["a", "b"])

    result = compute_group_ic(
        {dates[0]: {"a": 1.0, "b": 2.0}},
        nav,
        groupby,
        direction=1,
        forward_days=1,
        min_periods=1,
        min_obs_per_group=2,
    )

    assert result is not None
    assert result["same"]["mean_ic"] == pytest.approx(1.0)

    nav.attrs["nav_basis_by_code"] = {
        "a": "unit_nav_unadjusted_research_only",
        "b": "acc_nav_research_only",
    }
    with pytest.raises(NavBasisError):
        compute_group_ic(
            {dates[0]: {"a": 1.0, "b": 2.0}},
            nav,
            groupby,
            direction=1,
            forward_days=1,
            min_periods=1,
            min_obs_per_group=2,
        )


def test_regime_ic_normalizes_string_dates_before_matching(monkeypatch) -> None:
    import core.ic_engine as ic_engine

    captured_dates: list[pd.Timestamp] = []
    monkeypatch.setattr(
        ic_engine,
        "_compute_single_cross_section_ic",
        lambda factor_values, nav, dt, *args, **kwargs: captured_dates.append(dt) or 0.1,
    )
    regimes = pd.DataFrame(
        {"date": ["2024-01-01T08:30:00"], "regime": ["bull"]}
    )

    result = ic_engine.compute_panel_ic_by_regime(
        {pd.Timestamp("2024-01-01 13:00"): {"a": 1.0}},
        pd.DataFrame({"a": [1.0]}, index=pd.to_datetime(["2024-01-01"])),
        direction=1,
        regimes=regimes,
        min_periods=1,
    )

    assert captured_dates == [pd.Timestamp("2024-01-01")]
    assert result["bull"]["mean_ic"] == pytest.approx(0.1)


def test_time_series_ic_uses_method_p_value_and_reports_basis_and_reasons() -> None:
    import core.ic_engine as ic_engine

    dates = pd.date_range("2024-01-01", periods=7, freq="D")
    daily_returns = np.array([0.01, 0.02, 0.04, 0.03, 0.05, 0.06])
    nav_values = np.r_[1.0, np.cumprod(1.0 + daily_returns)]
    nav = pd.DataFrame(
        {"a": nav_values.copy(), "b": nav_values.copy()},
        index=dates,
    )
    nav.attrs.update(
        {
            "nav_basis_by_code": {
                "a": "unit_nav_unadjusted_research_only",
                "b": "unit_nav_unadjusted_research_only",
            },
            "gate_snapshot": {
                "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
                "gate_unlock": False,
                "production_allowed": False,
            },
        }
    )
    factor = pd.Series(np.arange(1.0, 8.0), index=dates)

    for method in ("pearson", "kendall", "ols"):
        result = compute_ts_ic(
            factor,
            nav,
            forward_days=1,
            method=method,
            include_insufficient=True,
        )
        expected = ic_engine._ic_p_value(
            factor.iloc[:6].to_numpy(), daily_returns, method
        )

        assert result is not None
        assert result["p_value"] == pytest.approx(round(float(expected), 4))
        assert result["nav_basis_by_code"] == nav.attrs["nav_basis_by_code"]
        assert result["gate_snapshot"]["production_allowed"] is False
        assert result["invalid_reason_counts"]["insufficient_forward_coverage"] == 2

    with pytest.raises(ValueError, match="NaT"):
        compute_ts_ic(
            pd.Series([1.0], index=pd.DatetimeIndex([pd.NaT])),
            nav,
            include_insufficient=True,
        )


def test_panel_ic_aggregates_normalize_nav_once(monkeypatch) -> None:
    import core.ic_engine as ic_engine

    original = ic_engine._normalise_nav_wide
    calls = 0

    def counted(frame: pd.DataFrame) -> pd.DataFrame:
        nonlocal calls
        calls += 1
        return original(frame)

    monkeypatch.setattr(ic_engine, "_normalise_nav_wide", counted)
    dates = pd.date_range("2024-01-01", periods=3, freq="D")
    nav = pd.DataFrame(
        {
            "a": [1.0, 1.1, 1.21],
            "b": [1.0, 1.2, 1.44],
            "c": [1.0, 1.3, 1.69],
        },
        index=dates,
    )
    panels = {
        date: {"a": 1.0, "b": 2.0, "c": 3.0}
        for date in dates[:2]
    }

    compute_panel_ic_multi_period(
        panels,
        nav,
        direction=1,
        periods=[1],
        min_obs=3,
    )
    assert calls == 1

    calls = 0
    compute_panel_ic_walkforward(
        panels,
        nav,
        direction=1,
        forward_days=1,
        min_train=1,
        min_obs=3,
    )
    assert calls == 1
