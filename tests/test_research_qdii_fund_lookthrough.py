from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts.research_qdii_fund_lookthrough import (
    _normalise_holdings,
    _percentile,
    _rank_records,
    build_underlying_mapping,
    discover_qdii_candidates,
    strict_forward_return,
    visible_holdings,
)


def _nav(path: Path, values: list[float]) -> None:
    dates = pd.date_range("2024-01-01", periods=len(values), freq="D")
    pd.DataFrame({"date": dates, "nav": values}).to_csv(path, index=False)


def test_inventory_scans_all_nav_files_not_current_universe(tmp_path: Path) -> None:
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    _nav(nav_dir / "000001.csv", [1.0, 1.1])
    _nav(nav_dir / "000002.csv", [1.0, 1.2])
    names = tmp_path / "fund_names.json"
    names.write_text(json.dumps({"000001": "QDII A", "000002": "QDII B"}), encoding="utf-8")
    universe = tmp_path / "universe.csv"
    universe.write_text("code,name,type\n000001,QDII A,equity\n", encoding="utf-8")
    pool = tmp_path / "pool.csv"
    pool.write_text("fund_code,fund_name,active\n,\n", encoding="utf-8")
    profiles = tmp_path / "profiles.csv"
    profiles.write_text("code,route,status,source_id,source_version,effective_date,expiry_date\n", encoding="utf-8")

    records, inventory = discover_qdii_candidates(
        nav_dir,
        names_path=names,
        universe_path=universe,
        pool_path=pool,
        profile_path=profiles,
    )

    assert inventory["nav_file_count"] == 2
    assert [row["fund_code"] for row in records] == ["000001", "000002"]


def test_future_disclosure_is_not_visible_and_static_is_current_only() -> None:
    raw = pd.DataFrame(
        [
            {
                "fund_code": "000001",
                "stock_code": "AAA",
                "stock_name": "A",
                "weight_pct": 50,
                "report_date": "2024-06-30",
                "publication_date": "2024-08-31",
                "available_date": "2024-09-01",
            },
            {
                "fund_code": "000001",
                "stock_code": "BBB",
                "stock_name": "B",
                "weight_pct": 50,
            },
        ]
    )
    holdings = _normalise_holdings(raw)

    visible, status, reason, latest = visible_holdings(holdings, "000001", pd.Timestamp("2024-07-31"))
    assert len(visible) == 1
    assert visible.iloc[0]["security_code"] == "BBB"
    assert status == "static_current_only"
    assert reason == "disclosure_dates_missing"
    assert latest is None

    visible, status, reason, latest = visible_holdings(holdings.iloc[[0]], "000001", pd.Timestamp("2024-07-31"))
    assert visible.empty
    assert status == "missing"
    assert reason == "no_fully_visible_dated_snapshot"
    assert latest is None


def test_missing_underlying_kline_is_explicit_missing_data() -> None:
    holdings = _normalise_holdings(
        pd.DataFrame(
            [{"fund_code": "000001", "stock_code": "AAA", "stock_name": "A", "weight_pct": 100}]
        )
    )
    mapping, bars, hashes = build_underlying_mapping(holdings, None)

    assert len(mapping) == 1
    assert mapping[0]["match_status"] == "missing_data"
    assert mapping[0]["match_failure_reason"] == "kline_source_not_found"
    assert bars == {}
    assert hashes == {}


def test_domestic_suffix_mapping_finds_canonical_kline(tmp_path: Path) -> None:
    bars_dir = tmp_path / "bars"
    bars_dir.mkdir()
    pd.DataFrame({"date": ["2024-01-01"], "close": [100.0]}).to_csv(bars_dir / "019740.csv", index=False)
    holdings = _normalise_holdings(
        pd.DataFrame(
            [{"fund_code": "000001", "stock_code": "019740.SH", "stock_name": "Bond", "weight_pct": 100}]
        )
    )

    mapping, bars, hashes = build_underlying_mapping(holdings, bars_dir)

    assert mapping[0]["exchange"] == "SSE"
    assert mapping[0]["match_status"] == "matched"
    assert list(bars["019740.SH"]) == [100.0]
    assert hashes


def test_strict_forward_return_starts_after_decision_date() -> None:
    series = pd.Series(
        [100.0, 101.0, 110.0, 121.0],
        index=pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-04"]),
    )

    assert strict_forward_return(series, "2024-01-02", 1) == 0.0
    assert strict_forward_return(series, "2024-01-02", 2) == pytest.approx(0.1)


def test_route_percentiles_do_not_cross_compare() -> None:
    records = [
        {"fund_code": "000001", "name": "E1", "asset_route": "equity_qdii", "formal_scoring_eligible": True},
        {"fund_code": "000002", "name": "E2", "asset_route": "equity_qdii", "formal_scoring_eligible": True},
        {"fund_code": "000003", "name": "B1", "asset_route": "bond_credit_qdii", "formal_scoring_eligible": True},
        {"fund_code": "000004", "name": "B2", "asset_route": "bond_credit_qdii", "formal_scoring_eligible": True},
    ]
    factors = {row["fund_code"]: {
        "holding_momentum_20": value,
        "holding_momentum_60": value,
        "holding_momentum_120": value,
    } for row, value in zip(records, (1.0, 10.0, 100.0, 1000.0))}
    statuses = {code: {name: "valid" for name in factors[code]} for code in factors}

    ranked, rankings = _rank_records(
        records,
        factors,
        statuses,
        ["holding_momentum_20", "holding_momentum_60", "holding_momentum_120"],
    )

    assert _percentile({"000001": 1.0, "000002": 10.0}) == {"000001": 0.0, "000002": 1.0}
    assert ranked[0]["subscores"]["20"] == 0.0
    assert ranked[2]["subscores"]["20"] == 0.0
    assert ranked[1]["subscores"]["20"] == 1.0
    assert ranked[3]["subscores"]["20"] == 1.0
    assert all(row["total_score"] is not None for row in ranked)
