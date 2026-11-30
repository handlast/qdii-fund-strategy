from __future__ import annotations

import pandas as pd
import pytest

from scripts.demo_policy_probe_relation import (
    build_daily_rows,
    build_event_rows,
    build_target_daily_rows,
    build_target_scoped_event_rows,
    forward_return_from_entry,
    forward_return,
)


def test_forward_return_does_not_use_a_fund_before_inception_or_event_day() -> None:
    series = pd.Series(
        [1.0, 1.2, 1.5],
        index=pd.to_datetime(["2023-01-03", "2023-01-04", "2023-01-05"]),
    )

    assert forward_return(series, pd.Timestamp("2022-12-30"), 1) is None
    assert forward_return(series, pd.Timestamp("2023-01-03"), 1) == pytest.approx(0.25)


def test_forward_return_from_entry_requires_one_exact_common_entry_date() -> None:
    series = pd.Series(
        [1.0, 1.1, 1.3],
        index=pd.to_datetime(["2023-01-02", "2023-01-04", "2023-01-05"]),
    )

    assert forward_return_from_entry(series, pd.Timestamp("2023-01-02"), 1) == pytest.approx(0.1)
    assert forward_return_from_entry(series, pd.Timestamp("2023-01-03"), 1) is None


def test_event_summary_uses_prior_intensity_and_strict_post_event_nav() -> None:
    dates = pd.date_range("2023-01-01", periods=30, freq="D")
    nav = pd.Series([1.0 + index / 100 for index in range(len(dates))], index=dates)
    daily = []
    for date, score in zip(dates[:4], [1.0, 1.0, 2.0, 100.0]):
        daily.append(
            {
                "date": date.strftime("%Y-%m-%d"),
                "net_strength": score,
                "gross_strength": score,
                "document_count": 1,
                "claim_count": 1,
                "intensity_score": score,
                "signal_available_at": f"{date.strftime('%Y-%m-%d')}T00:00:00+00:00",
                "signal_availability_known": True,
            }
        )

    events, summary = build_event_rows(
        daily,
        {"agri": nav},
        {"control": nav},
        minimum_intensity_history=2,
        independence_gap=1,
        minimum_group_size=1,
        historical_universe_available=True,
        probe_coverage_complete=True,
        return_basis_is_total_return=True,
    )

    assert events[0]["high_intensity"] is None
    assert events[1]["high_intensity"] is None
    assert events[2]["intensity_threshold"] == pytest.approx(1.0)
    assert events[2]["high_intensity"] is True
    assert events[2]["analysis_eligible"] is True
    assert events[0]["entry_date"] == "2023-01-02"
    assert events[0]["agri_1d"] == pytest.approx(nav.iloc[2] / nav.iloc[1] - 1.0)
    assert summary["intensity_threshold_method"] == "expanding_p75_of_prior_events_only"

    late_events, late_summary = build_event_rows(
        [dict(row, signal_available_at="2024-01-01T00:00:00+00:00") for row in daily],
        {"agri": nav},
        {"control": nav},
        minimum_intensity_history=2,
        independence_gap=1,
        minimum_group_size=1,
        historical_universe_available=True,
        probe_coverage_complete=True,
        return_basis_is_total_return=True,
    )
    assert all(not row["signal_available_before_entry"] for row in late_events)
    assert late_summary["analysis_eligible_event_count"] == 0
    assert late_summary["horizons"]["1d"]["agri"]["all"]["n"] == 0


def test_daily_rows_exclude_explicitly_invalid_probe_records() -> None:
    probe = [
        {
            "status": "completed",
            "validation_ok": True,
            "published_at": "2021-08-27",
            "available_at": "2021-08-28T00:00:00+00:00",
            "claims": [
                {
                    "claim_id": "good",
                    "status": "observed",
                    "direction": "positive",
                    "strength_score": 8,
                }
            ],
        },
        {
            "status": "completed",
            "validation_ok": False,
            "published_at": "2021-08-28",
            "claims": [
                {
                    "claim_id": "bad",
                    "status": "observed",
                    "direction": "positive",
                    "strength_score": 100,
                }
            ],
        },
    ]

    rows = build_daily_rows(probe, [], [])

    assert [row["date"] for row in rows] == ["2021-08-27"]
    assert rows[0]["net_strength"] == 8.0


def test_unmatched_target_is_missing_not_a_zero_intensity() -> None:
    rows = build_daily_rows(
        [
            {
                "status": "completed",
                "validation_ok": True,
                "published_at": "2021-08-27",
                "claims": [
                    {
                        "claim_id": "unmatched",
                        "status": "observed",
                        "direction": "positive",
                        "strength_score": 8,
                    }
                ],
            }
        ],
        [],
        [],
    )

    assert rows[0]["target_claim_count"] == 0
    assert rows[0]["target_intensity_score"] is None


def test_daily_rows_aggregate_claim_strength_and_code_derived_delta() -> None:
    probe = [
        {
            "status": "completed",
            "published_at": "2021-08-27",
            "claims": [
                {
                    "claim_id": "c1",
                    "status": "observed",
                    "direction": "positive",
                    "strength_score": 8,
                },
                {
                    "claim_id": "c2",
                    "status": "observed",
                    "direction": "negative",
                    "strength_score": 3,
                },
            ],
        }
    ]
    derived = [
        {"claim_id": "c1", "policy_delta": 1},
        {"claim_id": "c2", "policy_delta": -1},
    ]
    normalized = [
        {
            "claim_id": "c1",
            "matched_subsets": [
                {"sw_industry": ["农林牧渔"]},
            ],
        },
        {"claim_id": "c2", "matched_subsets": []},
    ]

    rows = build_daily_rows(probe, derived, normalized)

    assert rows[0]["claim_count"] == 2
    assert rows[0]["net_strength"] == 5.0
    assert rows[0]["gross_strength"] == 11.0
    assert rows[0]["policy_delta_net"] == 0
    assert rows[0]["matched_industry_claims"] == 1
    assert rows[0]["policy_target_ids"] == []
    assert rows[0]["policy_target_names"] == []


def test_target_scoped_event_rows_exclude_unrelated_funds() -> None:
    dates = pd.date_range("2023-01-01", periods=5, freq="D")
    auto = pd.Series([1.0, 1.1, 1.2, 1.3, 1.4], index=dates)
    agriculture = pd.Series([1.0, 0.8, 0.7, 0.6, 0.5], index=dates)
    daily = [
        {
            "date": "2023-01-01",
            "target_scope": {
                "status": "resolved",
                "reason_codes": [],
                "industry_codes": ["881125"],
                "fund_codes": ["000001"],
                "fund_count": 1,
            },
            "signal_available_at": "2022-12-31T00:00:00+00:00",
        }
    ]

    events = build_target_scoped_event_rows(
        daily,
        {"000001": auto, "000002": agriculture},
        minimum_group_size=1,
    )

    assert events[0]["target_fund_codes"] == ["000001"]
    assert events[0]["target_nav_series_loaded"] == 1
    assert events[0]["target_1d"] == pytest.approx(auto.iloc[2] / auto.iloc[1] - 1.0)


def test_target_daily_rows_keep_policy_targets_in_separate_related_scopes() -> None:
    probe = [
        {
            "status": "completed",
            "validation_ok": True,
            "published_at": "2023-01-01",
            "available_at": "2023-01-01T01:00:00+00:00",
            "record_id": "doc-1",
            "claims": [
                {
                    "claim_id": "auto-claim",
                    "status": "observed",
                    "direction": "positive",
                    "strength_score": 8,
                },
                {
                    "claim_id": "agri-claim",
                    "status": "observed",
                    "direction": "negative",
                    "strength_score": 3,
                },
            ],
        }
    ]
    normalized = [
        {"claim_id": "auto-claim", "matched_subsets": [{"name": "汽车行业"}]},
        {"claim_id": "agri-claim", "matched_subsets": [{"name": "农业"}]},
    ]
    pools = {
        "881125": {"funds": ["000001"]},
        "881126": {"funds": ["000003"]},
        "881128": {"funds": ["000004"]},
        "881101": {"funds": ["000002"]},
        "881102": {"funds": ["000005"]},
        "881103": {"funds": ["000006"]},
    }

    rows = build_target_daily_rows(probe, normalized, pools)

    assert [row["target_key"] for row in rows] == ["农业", "汽车行业"]
    assert rows[0]["target_scope"]["fund_codes"] == ["000002", "000005", "000006"]
    assert rows[1]["target_scope"]["fund_codes"] == ["000001", "000003", "000004"]
    assert rows[0]["net_strength"] == pytest.approx(-3.0)
    assert rows[1]["net_strength"] == pytest.approx(8.0)


def test_target_scoped_event_rows_keep_unknown_scope_out_of_returns() -> None:
    dates = pd.date_range("2023-01-01", periods=3, freq="D")
    nav = pd.Series([1.0, 1.1, 1.2], index=dates)
    events = build_target_scoped_event_rows(
        [
            {
                "date": "2023-01-01",
                "target_scope": {
                    "status": "unknown",
                    "reason_codes": ["policy_target_unmapped"],
                    "industry_codes": [],
                    "fund_codes": [],
                    "fund_count": 0,
                },
                "signal_available_at": None,
            }
        ],
        {"000001": nav},
        minimum_group_size=1,
    )

    assert events[0]["scope_status"] == "unknown"
    assert events[0]["target_fund_codes"] == []
    assert events[0]["target_1d"] is None
