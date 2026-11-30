from __future__ import annotations

import pandas as pd
import pytest

from scripts.research_policy_event_study import (
    _align_common_calendar,
    _backward_window,
    _benchmark,
    _bootstrap_ci,
    _guard_output_lineage,
    build_event_study,
)
from scripts.research_policy_factor import _forward_window, _load_industry_files


def test_bootstrap_p_value_uses_a_zero_null_sign_flip() -> None:
    result = _bootstrap_ci([1.0, 1.0, 1.0, 1.0], n_bootstrap=200, seed=7)

    assert result["p_value_method"] == "event_date_rademacher_sign_flip"
    assert 0.0 <= result["p_two_sided"] <= 1.0


def test_event_study_uses_date_as_sampling_unit_and_controls() -> None:
    dates = pd.date_range("2023-01-03", periods=6, freq="B")
    closes = {
        "a": pd.Series([100, 101, 102, 103, 104, 105], index=dates, dtype=float),
        "b": pd.Series([100, 100, 100, 100, 100, 100], index=dates, dtype=float),
        "c": pd.Series([100, 99, 98, 97, 96, 95], index=dates, dtype=float),
    }
    events = [
        {"event_date": "2023-01-03", "ths_code": "a", "factor_value": 1.0, "research_only": True},
        {"event_date": "2023-01-03", "ths_code": "b", "factor_value": 1.0, "research_only": True},
        {"event_date": "2023-01-04", "ths_code": "a", "factor_value": 1.0, "research_only": True},
        {"event_date": "2023-01-04", "ths_code": "b", "factor_value": 1.0, "research_only": True},
    ]

    result = build_event_study(events, closes, min_control=1, n_bootstrap=100, seed=7)

    assert result["active_signal_date_count"] == 2
    assert result["results"]["horizons"]["1"]["n_event_dates"] == 2
    assert result["results"]["horizons"]["1"]["treatment_effect"]["n"] == 2
    assert "pre_treatment_effect" in result["results"]["horizons"]["1"]


def test_zero_signal_is_not_counted_as_active_and_pre_window_is_before_event() -> None:
    dates = pd.date_range("2023-01-03", periods=5, freq="B")
    series = pd.Series([100, 101, 102, 103, 104], index=dates, dtype=float)
    closes = {"a": series, "b": series.copy(), "c": series.copy()}
    result = build_event_study(
        [
            {"event_date": "2023-01-05", "ths_code": "a", "factor_value": 1.0, "research_only": True},
            {"event_date": "2023-01-05", "ths_code": "b", "factor_value": 0.0, "research_only": True},
        ],
        closes,
        min_control=1,
        n_bootstrap=100,
    )

    period = result["results"]["periods"]["1"][0]
    assert period["n_active"] == 1
    window = _backward_window(series, pd.Timestamp("2023-01-05"), 1)
    assert window is not None
    assert window[1] < pd.Timestamp("2023-01-05")


def test_event_study_keeps_research_boundary() -> None:
    dates = pd.date_range("2023-01-03", periods=5, freq="B")
    closes = {code: pd.Series([100, 100, 100, 100, 100], index=dates, dtype=float) for code in ("a", "b", "c")}
    result = build_event_study(
        [{"event_date": "2023-01-03", "ths_code": "a", "factor_value": 1.0, "research_only": True}],
        closes,
        min_control=1,
        n_bootstrap=100,
    )

    assert result["research_only"] is True
    assert result["formal_status"]["factor_ready"] is False


def test_benchmark_uses_common_dates_when_industry_calendars_differ() -> None:
    dates = pd.date_range("2023-01-03", periods=5, freq="B")
    closes = {
        "a": pd.Series([100, 101, 103, 104], index=dates.delete(2), dtype=float),
        "b": pd.Series([100, 100, 100, 100, 100], index=dates, dtype=float),
    }

    benchmark = _benchmark(closes)

    assert list(benchmark.index) == [dates[0], dates[1], dates[3], dates[4]]
    assert benchmark.notna().all()


def test_event_study_aligns_asset_windows_to_common_calendar() -> None:
    dates = pd.date_range("2023-01-03", periods=30, freq="B")
    closes = {
        "a": pd.Series(
            [100 + i for i in range(len(dates)) if i != 10],
            index=dates.delete(10),
            dtype=float,
        ),
        "b": pd.Series([100] * len(dates), index=dates, dtype=float),
        "c": pd.Series([100] * len(dates), index=dates, dtype=float),
    }

    aligned = _align_common_calendar(closes)
    result = build_event_study(
        [
            {
                "event_date": dates[5].strftime("%Y-%m-%d"),
                "ths_code": "a",
                "factor_value": 1.0,
                "research_only": True,
            }
        ],
        closes,
        min_control=2,
        n_bootstrap=100,
    )

    window = _forward_window(aligned["a"], dates[5], 5)
    assert window is not None
    period = result["results"]["periods"]["5"][0]
    assert period["n_active"] == 1
    assert period["n_control"] == 2
    assert period["treatment_effect"] == pytest.approx(window[2])


def test_event_loader_can_opt_into_mixed_calendars_without_fill(tmp_path) -> None:
    full = tmp_path / "full.csv"
    partial = tmp_path / "partial.csv"
    full.write_text(
        "date,close\n2023-01-03,100\n2023-01-04,101\n",
        encoding="utf-8",
    )
    partial.write_text("date,close\n2023-01-03,100\n", encoding="utf-8")

    loaded = _load_industry_files(
        [("full", full), ("partial", partial)],
        require_same_calendar=False,
    )

    assert list(loaded["full"].index) != list(loaded["partial"].index)


def test_event_study_refuses_lineage_or_parameter_overwrite(tmp_path) -> None:
    events = tmp_path / "events.jsonl"
    industry = tmp_path / "881101.csv"
    events.write_text("{}\n", encoding="utf-8")
    industry.write_text("date,close\n2023-01-03,1\n", encoding="utf-8")
    output = tmp_path / "output"
    output.mkdir()
    (output / "manifest.json").write_text(
        __import__("json").dumps(
            {
                "inputs": {
                    "events": {"sha256": "0" * 64},
                    "industry_files": [{"code": "881101", "sha256": "0" * 64}],
                },
                "research_config": {"min_control": 20},
            }
        ),
        encoding="utf-8",
    )

    import pytest

    with pytest.raises(RuntimeError, match="different input lineage"):
        _guard_output_lineage(
            output,
            events_path=events,
            industry_paths={"881101": industry},
            research_config={"min_control": 20},
        )
