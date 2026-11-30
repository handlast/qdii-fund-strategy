from __future__ import annotations

import json

import pandas as pd
import pytest

from scripts.research_policy_factor import (
    _default_output_dir,
    _cross_section_results,
    _forward_window,
    _independent_dates,
    build_decay_factor_panel,
    build_factor_panel,
)


def _event(event_id: str, score: float, codes: list[str]) -> dict:
    return {
        "event_id": event_id,
        "event_date": "2023-01-03",
        "signed_strength_sum": score,
        "ths_candidates": [{"ths_code": code} for code in codes],
        "candidate_status": "candidate_only",
        "target_id_assigned": False,
        "mapping_changes_applied": False,
        "research_only": True,
        "production_allowed": False,
        "signal_availability_status": "retrospective_retrieval_only",
    }


def test_factor_panel_splits_one_event_across_multiple_ths_candidates() -> None:
    rows, summary = build_factor_panel([_event("event-1", 8.0, ["881101", "881102"])])

    assert [(row["ths_code"], row["factor_value"]) for row in rows] == [
        ("881101", 4.0),
        ("881102", 4.0),
    ]
    assert rows[0]["event_ids"] == ["event-1"]
    assert summary["factor_row_count"] == 2


def test_forward_window_refuses_event_before_price_history() -> None:
    series = pd.Series(
        [1.0, 1.1, 1.3],
        index=pd.to_datetime(["2023-01-03", "2023-01-04", "2023-01-05"]),
    )

    assert _forward_window(series, pd.Timestamp("2022-12-30"), 1) is None
    window = _forward_window(series, pd.Timestamp("2023-01-03"), 1)
    assert window is not None
    assert window[0] == pd.Timestamp("2023-01-04")
    assert window[1] == pd.Timestamp("2023-01-05")
    assert window[2] == pytest.approx(1.3 / 1.1 - 1.0)


def test_independent_event_windows_exclude_overlapping_dates() -> None:
    series = pd.Series(
        [1.0] * 8,
        index=pd.date_range("2023-01-03", periods=8, freq="B"),
    )

    kept, counts = _independent_dates(
        ["2023-01-03", "2023-01-04", "2023-01-09"],
        series,
        2,
    )

    assert kept == ["2023-01-03", "2023-01-09"]
    assert counts["overlap_excluded_dates"] == 1


def test_default_research_output_changes_when_input_lineage_changes(tmp_path) -> None:
    base = tmp_path / "policy_factor_research_base"
    base.mkdir()
    (base / "manifest.json").write_text(
        json.dumps(
            {
                "inputs": {
                    "events": {"sha256": "0" * 64},
                    "industry_files": [{"code": "881101", "sha256": "0" * 64}],
                }
            }
        ),
        encoding="utf-8",
    )

    resolved = _default_output_dir(
        base,
        {"events": "1" * 64, "industry_files": {"881101": "0" * 64}},
    )

    assert resolved != base
    assert resolved.name.startswith("policy_factor_research_base_")
    assert (base / "manifest.json").is_file()


def test_default_research_output_changes_when_signal_config_changes(tmp_path) -> None:
    base = tmp_path / "policy_factor_research_base"
    base.mkdir()
    hashes = {"events": "1" * 64, "industry_files": {"881101": "2" * 64}}
    (base / "manifest.json").write_text(
        json.dumps({"inputs": {"events": {"sha256": hashes["events"]}, "industry_files": [{"code": "881101", "sha256": "2" * 64}]}}),
        encoding="utf-8",
    )

    resolved = _default_output_dir(
        base,
        hashes,
        {"signal_mode": "trailing_decay", "decay_window": 20, "decay_half_life": 10.0},
    )

    assert resolved != base
    assert resolved.name.startswith("policy_factor_research_base_")


def test_default_research_output_changes_when_observation_threshold_changes(tmp_path) -> None:
    base = tmp_path / "policy_factor_research_base"
    base.mkdir()
    hashes = {"events": "1" * 64, "industry_files": {"881101": "2" * 64}}
    (base / "manifest.json").write_text(
        json.dumps(
            {
                "inputs": {
                    "events": {"sha256": hashes["events"]},
                    "industry_files": [{"code": "881101", "sha256": "2" * 64}],
                },
                "research_config": {
                    "mode": "post_hoc",
                    "signal_mode": "event_impulse",
                    "min_cross_section": 5,
                    "min_periods": 12,
                },
            }
        ),
        encoding="utf-8",
    )

    resolved = _default_output_dir(
        base,
        hashes,
        {
            "mode": "post_hoc",
            "signal_mode": "event_impulse",
            "min_cross_section": 5,
            "min_periods": 1,
        },
    )

    assert resolved != base
    assert resolved.name.startswith("policy_factor_research_base_")


def test_decay_factor_panel_carries_impulse_without_future_prices() -> None:
    calendar = pd.date_range("2023-01-03", periods=4, freq="B")
    closes = {
        code: pd.Series([100.0, 101.0, 102.0, 103.0], index=calendar, name=code)
        for code in ("881101", "881102")
    }
    rows, summary = build_decay_factor_panel(
        [
            {
                "event_date": "2023-01-03",
                "ths_code": "881101",
                "factor_value": 8.0,
                "event_ids": ["event-1"],
                "doc_ids": ["doc-1"],
                "signal_availability_status": "retrospective_retrieval_only",
            }
        ],
        closes,
        window=3,
        half_life=1.0,
    )

    assert summary["signal_method"] == "trailing_decay"
    assert [row["event_date"] for row in rows] == [
        "2023-01-03",
        "2023-01-04",
        "2023-01-05",
    ]
    assert [row["factor_value"] for row in rows] == [8.0, 4.0, 2.0]


def test_cross_section_ic_requires_enough_active_industries() -> None:
    calendar = pd.date_range("2023-01-03", periods=5, freq="B")
    closes = {
        code: pd.Series([100.0, 101.0, 102.0, 103.0, 104.0], index=calendar)
        for code in ("881101", "881102", "881103")
    }
    benchmark = pd.Series([1.0, 1.01, 1.02, 1.03, 1.04], index=calendar)
    cross_section, periods = _cross_section_results(
        [
            {
                "event_date": "2023-01-03",
                "ths_code": "881101",
                "factor_value": 1.0,
            }
        ],
        closes,
        benchmark,
        min_cross_section=3,
        min_periods=1,
    )

    assert periods[1][0]["invalid_reason"] == "insufficient_active_cross_section"
    assert cross_section[1]["n_valid_periods"] == 0
