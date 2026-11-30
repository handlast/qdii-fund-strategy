from __future__ import annotations

import json
import sys

import numpy as np
import pandas as pd
import pytest

from core.backtest.data import BacktestData, FundCandidate
from core.backtest.fund_profile import (
    DOMESTIC_FUND,
    QDII_FUND,
    FundProfileRegistry,
    ProfileValidationError,
)
from core.backtest.routing import (
    MISSING_DATA,
    NOT_APPLICABLE,
    VALID,
    audit_factor_applicability,
    score_routed,
)
from core.backtest.score import score_combined
from scripts.validate_fund_profiles import profile_validation_report


def _candidate(code: str, name: str | None = None) -> FundCandidate:
    return FundCandidate(code, name or code, None, "fixture")


def _profiles(*routes: tuple[str, str]) -> FundProfileRegistry:
    return FundProfileRegistry([
        {
            "code": code,
            "route": route,
            "status": "approved",
            "source_id": "fixture",
            "source_version": "v1",
            "effective_date": "2024-01-01",
            "expiry_date": "",
        }
        for code, route in routes
    ])


def _nav(days: int = 300, slope: float = 0.001) -> pd.Series:
    index = pd.date_range("2024-01-01", periods=days, freq="D")
    return pd.Series(1.0 + slope * np.arange(days), index=index)


def test_unknown_or_unapproved_profile_never_enters_route_score() -> None:
    candidates = [_candidate("000001"), _candidate("000002")]
    data = BacktestData(nav_cache={candidate.code: _nav() for candidate in candidates})
    profiles = FundProfileRegistry([
        {
            "code": "000001",
            "route": DOMESTIC_FUND,
            "status": "candidate",
            "source_id": "fixture",
            "source_version": "v1",
            "effective_date": "2024-01-01",
        }
    ])

    result = score_routed(candidates, data, "2024-12-31", profile_registry=profiles)

    assert all(item.score_status == "unknown_profile" for item in result)
    assert all(item.quality_score == -1 for item in result)
    assert all(item.model_id is None for item in result)


def test_route_scores_use_separate_normalization_and_explicit_audit_metadata() -> None:
    candidates = [
        _candidate("000001"), _candidate("000002"), _candidate("000003"),
        _candidate("000004"), _candidate("000005"), _candidate("000006"),
    ]
    data = BacktestData()

    def cached(_as_of, _weights, codes):
        values = {"000001": 1.0, "000002": 2.0, "000003": 3.0, "000004": 10.0, "000005": 20.0, "000006": 30.0}
        return {code: values[code] for code in codes}

    data.cache_weighted_scores = cached  # type: ignore[method-assign]
    profiles = _profiles(
        ("000001", DOMESTIC_FUND), ("000002", DOMESTIC_FUND), ("000003", DOMESTIC_FUND),
        ("000004", QDII_FUND), ("000005", QDII_FUND), ("000006", QDII_FUND),
    )

    result = score_routed(candidates, data, "2024-12-31", profile_registry=profiles)

    assert [item.quality_score for item in result[:3]] == [0.0, 0.5, 1.0]
    assert [item.quality_score for item in result[3:]] == [0.0, 0.5, 1.0]
    assert {item.route for item in result[:3]} == {DOMESTIC_FUND}
    assert {item.model_id for item in result[3:]} == {"qdii_fund_v1"}

    audit = audit_factor_applicability(
        candidates,
        data,
        "2024-12-31",
        requested_factors=("sharpe", "policy", "industry"),
        profile_registry=profiles,
    )
    assert all(row["factor_states"]["policy"] == NOT_APPLICABLE for row in audit["records"])
    assert all(row["factor_states"]["industry"] == NOT_APPLICABLE for row in audit["records"])
    assert sum(row["scored_count"] for row in audit["summary"]) == 6


def test_missing_required_factor_is_not_zero_in_realtime_and_cache_paths() -> None:
    good = _nav()
    short = _nav(days=100)
    candidates = [_candidate("000001"), _candidate("000002")]
    data = BacktestData(nav_cache={"000001": good, "000002": short})
    profiles = _profiles(("000001", DOMESTIC_FUND), ("000002", DOMESTIC_FUND))

    realtime = score_routed(candidates, data, "2024-12-31", profile_registry=profiles)
    assert realtime[0].score_status == "scored"
    assert realtime[1].score_status == MISSING_DATA
    assert realtime[1].quality_score == -1
    assert "sharpe" in realtime[1].missing_factors

    data.cache_weighted_scores = lambda *_args, **_kwargs: {"000001": 1.0}  # type: ignore[method-assign]
    cached = score_routed(candidates, data, "2024-12-31", profile_registry=profiles)
    assert cached[1].score_status == MISSING_DATA
    assert cached[1].quality_score == -1


def test_combined_score_does_not_downgrade_factor_failure_to_quality() -> None:
    candidates = [_candidate("000001"), _candidate("000002")]
    data = BacktestData(nav_cache={candidate.code: _nav(days=100) for candidate in candidates})
    result = score_combined(
        candidates,
        data,
        pd.Timestamp("2024-12-31"),
        factor_weights={"sharpe": 1.0},
    )
    assert all(item.score_status == MISSING_DATA for item in result)
    assert all(item.quality_score == -1 for item in result)


def test_profile_versions_and_conflicts_are_validated() -> None:
    registry = FundProfileRegistry([
        {
            "code": "000001", "route": DOMESTIC_FUND, "status": "approved",
            "source_id": "fixture", "source_version": "v1",
            "effective_date": "2024-01-01", "expiry_date": "2025-01-01",
        },
        {
            "code": "000001", "route": QDII_FUND, "status": "approved",
            "source_id": "fixture", "source_version": "v2",
            "effective_date": "2025-01-01", "expiry_date": "",
        },
    ])
    assert registry.approved_route("000001", "2024-12-31") == DOMESTIC_FUND
    assert registry.approved_route("000001", "2025-01-01") == QDII_FUND

    with pytest.raises(ProfileValidationError):
        FundProfileRegistry([
            {
                "code": "000001", "route": DOMESTIC_FUND, "status": "approved",
                "source_id": "fixture", "source_version": "v1",
                "effective_date": "2024-01-01", "expiry_date": "",
            },
            {
                "code": "000001", "route": QDII_FUND, "status": "approved",
                "source_id": "fixture", "source_version": "v2",
                "effective_date": "2024-01-01", "expiry_date": "",
            },
        ])


def test_profile_validation_report_is_read_only_and_exposes_coverage() -> None:
    profiles = _profiles(("000001", DOMESTIC_FUND), ("000002", QDII_FUND))

    report = profile_validation_report(
        profiles,
        {"000001": "domestic", "000003": "unprofiled"},
        as_of="2024-12-31",
    )

    assert report["approved_route_counts"] == {"domestic_fund": 1, "qdii_fund": 1}
    assert report["approved_not_in_universe"] == ["000002"]
    assert report["universe_without_approved_profile"] == ["000003"]
    assert report["active_approved_count"] == 2
    assert report["production_allowed"] is False


def test_ic_route_rejects_when_no_approved_profiles_exist(monkeypatch, tmp_path) -> None:
    import scripts.ic_all_sources as ic_all_sources

    monkeypatch.setattr(ic_all_sources, "IC_OUT_DIR", tmp_path)
    monkeypatch.setattr(ic_all_sources, "load_nav_data", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(
        sys,
        "argv",
        ["ic_all_sources.py", "--route", QDII_FUND, "--min-periods", "24"],
    )

    ic_all_sources.main()

    output_file = next(tmp_path.glob("ic_all_sources_*.json"))
    output = json.loads(output_file.read_text(encoding="utf-8"))
    assert output["profile_status"] == "no_approved_profiles"
    assert output["profile_route_rejected"] is True
    assert output["min_valid_periods"] == 24
    assert output["results"] == {}
    assert output["production_allowed"] is False
