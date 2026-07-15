"""Synthetic tests: holdings publication/available-date as-of prevents look-ahead."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from core.backtest.data import (
    BacktestData,
    FundCandidate,
    PositionedFund,
    ScoredFund,
    filter_holdings_as_of,
)
from core.backtest.engine import BacktestConfig, run_backtest
from core.backtest.select import select_by_holdings, select_by_sector, select_universe
from scripts.pipeline import search_fund_candidates, run_pipeline_backtest


def _row(
    fund: str,
    stock: str,
    name: str,
    weight: float,
    report: str,
    pub: str,
    avail: str,
) -> dict[str, object]:
    return {
        "fund_code": fund,
        "stock_code": stock,
        "stock_name": name,
        "weight_pct": weight,
        "report_date": report,
        "publication_date": pub,
        "available_date": avail,
    }


def _holdings(rows: list[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def _nav_series(start: str, periods: int = 200, step: float = 0.001) -> pd.Series:
    idx = pd.bdate_range(start=start, periods=periods)
    s = pd.Series([1.0 + step * i for i in range(len(idx))], index=idx, dtype=float)
    s.attrs = {
        "return_basis": "unit_nav",
        "nav_basis_used": "unit_nav",
        "research_only": True,
        "production_allowed": False,
        "degraded_reason": "unit_only",
    }
    return s


# ── filter unit tests ────────────────────────────────────────────────────────


def test_same_quarter_hidden_until_available_then_visible() -> None:
    df = _holdings([
        _row("000001", "600000", "浦发银行", 10.0, "2024-03-31", "2024-04-20", "2024-04-22"),
    ])
    before = filter_holdings_as_of(df, "2024-04-15")
    after = filter_holdings_as_of(df, "2024-04-22")
    assert before.empty
    assert len(after) == 1
    assert after.iloc[0]["fund_code"] == "000001"


def test_filename_quarter_ok_but_available_after_as_of_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import core.backtest.data as data_mod

    reports = tmp_path / "reports"
    reports.mkdir()
    pd.DataFrame([
        _row("000001", "600000", "浦发银行", 12.0, "2024-03-31", "2024-07-01", "2024-07-05"),
    ]).to_csv(reports / "holdings_2024Q1.csv", index=False)

    monkeypatch.setattr(data_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(data_mod, "HOLDINGS_FILE", reports / "fund_holdings.csv")

    data = BacktestData()
    visible = data.load_holdings(as_of="2024-05-15")
    assert visible.empty


def test_missing_date_columns_fail_closed() -> None:
    df = pd.DataFrame([
        {"fund_code": "000001", "stock_code": "600000", "stock_name": "X", "weight_pct": 10.0},
    ])
    assert filter_holdings_as_of(df, "2024-06-30").empty


def test_nat_and_bad_dates_fail_closed() -> None:
    df = _holdings([
        _row("000001", "600000", "A", 10.0, "2024-03-31", "not-a-date", "2024-04-22"),
        _row("000002", "600001", "B", 10.0, "2024-03-31", "2024-04-20", "2024-04-22"),
    ])
    df.loc[1, "available_date"] = pd.NaT
    assert filter_holdings_as_of(df, "2024-12-31").empty


def test_chronology_contradiction_fail_closed() -> None:
    bad1 = _holdings([_row("000001", "600000", "A", 10.0, "2024-03-31", "2024-03-01", "2024-04-01")])
    bad2 = _holdings([_row("000002", "600001", "B", 10.0, "2024-03-31", "2024-04-20", "2024-04-10")])
    assert filter_holdings_as_of(bad1, "2024-12-31").empty
    assert filter_holdings_as_of(bad2, "2024-12-31").empty


def test_unparseable_as_of_fail_closed() -> None:
    df = _holdings([_row("000001", "600000", "A", 10.0, "2024-03-31", "2024-04-20", "2024-04-22")])
    assert filter_holdings_as_of(df, "not-a-date").empty
    assert filter_holdings_as_of(df, None).empty


def test_latest_visible_report_period_only() -> None:
    df = _holdings([
        _row("000001", "600000", "旧股", 50.0, "2023-12-31", "2024-01-20", "2024-01-22"),
        _row("000001", "600519", "茅台", 30.0, "2024-03-31", "2024-04-20", "2024-04-22"),
        _row("000001", "000858", "五粮液", 20.0, "2024-03-31", "2024-04-20", "2024-04-22"),
    ])
    visible = filter_holdings_as_of(df, "2024-05-01")
    assert set(visible["stock_name"]) == {"茅台", "五粮液"}
    assert (visible["report_date"] == pd.Timestamp("2024-03-31")).all()


def test_static_undated_holdings_excluded_from_historical_match() -> None:
    static = pd.DataFrame([
        {"fund_code": "000001", "stock_code": "600000", "stock_name": "未来泄露", "weight_pct": 99.0},
    ])
    assert filter_holdings_as_of(static, "2024-06-30").empty

    data = BacktestData(holdings=pd.DataFrame())
    data._load_all_holdings_raw = lambda: static  # type: ignore[method-assign]
    assert data.load_holdings(as_of="2024-06-30").empty


def test_future_holdings_extreme_change_does_not_affect_history() -> None:
    hist = _holdings([
        _row("000001", "600000", "银行股", 40.0, "2023-12-31", "2024-01-20", "2024-01-22"),
    ])
    future = _holdings([
        _row("000001", "688981", "半导体龙头", 80.0, "2024-06-30", "2024-07-20", "2024-07-22"),
        _row("000099", "688981", "半导体龙头", 70.0, "2024-06-30", "2024-07-20", "2024-07-22"),
    ])
    full = pd.concat([hist, future], ignore_index=True)
    as_of = "2024-03-31"
    v1 = filter_holdings_as_of(hist, as_of)
    v2 = filter_holdings_as_of(full, as_of)
    assert list(v1["stock_name"]) == list(v2["stock_name"]) == ["银行股"]
    assert "000099" not in set(v2["fund_code"])


def test_tz_aware_holdings_naive_as_of_fail_closed_no_raise() -> None:
    """Aware holdings dates + naive as_of must not TypeError; fail-closed empty."""
    df = _holdings([
        _row("000001", "600000", "A", 10.0, "2024-03-31", "2024-04-20", "2024-04-22"),
    ])
    for col in ("report_date", "publication_date", "available_date"):
        df[col] = pd.to_datetime(df[col]).dt.tz_localize("UTC")
    out = filter_holdings_as_of(df, "2024-12-31")  # naive as_of
    assert isinstance(out, pd.DataFrame)
    assert out.empty


def test_tz_naive_holdings_aware_as_of_fail_closed_no_raise() -> None:
    """Naive holdings dates + aware as_of must not TypeError; fail-closed empty."""
    df = _holdings([
        _row("000001", "600000", "A", 10.0, "2024-03-31", "2024-04-20", "2024-04-22"),
    ])
    as_of = pd.Timestamp("2024-12-31", tz="UTC")
    out = filter_holdings_as_of(df, as_of)
    assert isinstance(out, pd.DataFrame)
    assert out.empty


def test_mixed_awareness_within_holdings_fail_closed_no_raise() -> None:
    """Mixed tz awareness inside holdings must not raise; fail-closed empty."""
    df = _holdings([
        _row("000001", "600000", "A", 10.0, "2024-03-31", "2024-04-20", "2024-04-22"),
        _row("000002", "600001", "B", 10.0, "2024-03-31", "2024-04-20", "2024-04-22"),
    ])
    df["report_date"] = pd.to_datetime(df["report_date"])
    df["publication_date"] = pd.to_datetime(df["publication_date"])
    df["available_date"] = pd.to_datetime(df["available_date"])
    # first row aware, second naive on available_date after re-parse via filter
    # inject mixed awareness after to_datetime by constructing series manually
    df.loc[0, "available_date"] = pd.Timestamp("2024-04-22", tz="UTC")
    df.loc[1, "available_date"] = pd.Timestamp("2024-04-22")  # naive
    out = filter_holdings_as_of(df, "2024-12-31")
    assert isinstance(out, pd.DataFrame)
    assert out.empty


def test_both_aware_same_tz_compares_normally() -> None:
    """When both sides share awareness, chronology still applies (no invent)."""
    df = _holdings([
        _row("000001", "600000", "A", 10.0, "2024-03-31", "2024-04-20", "2024-04-22"),
    ])
    for col in ("report_date", "publication_date", "available_date"):
        df[col] = pd.to_datetime(df[col]).dt.tz_localize("UTC")
    before = filter_holdings_as_of(df, pd.Timestamp("2024-04-15", tz="UTC"))
    after = filter_holdings_as_of(df, pd.Timestamp("2024-04-22", tz="UTC"))
    assert before.empty
    assert len(after) == 1


# ── select wiring ────────────────────────────────────────────────────────────


def test_select_by_sector_passes_as_of_and_skips_future_holdings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = {
        "000001": "某银行主题基金",
        "000002": "纯科技主题基金",
        "000003": "普通混合基金",
    }
    holdings = _holdings([
        _row("000003", "688981", "半导体龙头", 25.0, "2024-06-30", "2024-08-01", "2024-08-05"),
        _row("000001", "600000", "浦发银行", 30.0, "2023-12-31", "2024-01-20", "2024-01-22"),
    ])
    data = BacktestData()
    monkeypatch.setattr(data, "load_universe", lambda include_historical=True: universe)
    monkeypatch.setattr(
        data,
        "load_holdings",
        lambda as_of=None: filter_holdings_as_of(holdings, as_of) if as_of else holdings,
    )

    cands = select_by_sector(data, sectors=("科技",), top_k=50, as_of="2024-03-31")
    codes = {c.code for c in cands}
    assert "000002" in codes
    assert "000003" not in codes

    cands_later = select_by_sector(data, sectors=("科技",), top_k=50, as_of="2024-08-10")
    codes_later = {c.code for c in cands_later}
    assert "000003" in codes_later


def test_select_by_holdings_requires_visible_as_of(monkeypatch: pytest.MonkeyPatch) -> None:
    holdings = _holdings([
        _row("000001", "688981", "半导体龙头", 20.0, "2024-03-31", "2024-04-25", "2024-04-28"),
    ])
    data = BacktestData()
    monkeypatch.setattr(data, "load_universe", lambda include_historical=True: {"000001": "基金A"})
    monkeypatch.setattr(
        data,
        "load_holdings",
        lambda as_of=None: filter_holdings_as_of(holdings, as_of) if as_of is not None else holdings,
    )

    early = select_by_holdings(data, target_stocks=["半导体龙头"], as_of="2024-04-01")
    late = select_by_holdings(data, target_stocks=["半导体龙头"], as_of="2024-04-28")
    assert early == []
    assert [c.code for c in late] == ["000001"]


def test_select_universe_unaffected_by_holdings_filter() -> None:
    nav = _nav_series("2023-01-01", periods=200)
    data = BacktestData(
        universe={"000001": "A股混合", "000002": "QDII全球"},
        nav_cache={"000001": nav, "000002": nav},
        _nav_loaded=True,
    )
    cands = select_universe(data, top_k=10, min_nav_days=50)
    assert [c.code for c in cands] == ["000001"]
    assert all(c.match_method == "universe" for c in cands)


# ── engine shared as_of ──────────────────────────────────────────────────────


def test_engine_load_select_display_share_prev_month_end_as_of(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    load_as_ofs: list[object] = []
    select_as_ofs: list[object] = []

    holdings_hist = _holdings([
        _row("000001", "600000", "银行股", 15.0, "2023-09-30", "2023-10-25", "2023-10-28"),
    ])
    holdings_future = _holdings([
        _row("000001", "688981", "半导体龙头", 90.0, "2024-03-31", "2024-04-20", "2024-04-22"),
    ])
    full = pd.concat([holdings_hist, holdings_future], ignore_index=True)

    nav = _nav_series("2023-11-01", periods=120)
    data = BacktestData(nav_cache={"000001": nav}, market_index=nav, _nav_loaded=True)

    def fake_load_holdings(as_of=None):
        load_as_ofs.append(as_of)
        if as_of is None:
            return full
        return filter_holdings_as_of(full, as_of)

    data.load_holdings = fake_load_holdings  # type: ignore[method-assign]
    data.load_signals = lambda date_range, min_confidence=0.0: {}  # type: ignore[method-assign]
    data.signals = {}

    def spy_select(data_obj, top_k=5, sectors=(), as_of=None, **kw):
        select_as_ofs.append(as_of)
        return [FundCandidate(code="000001", name="A", sector="科技", match_method="name")]

    def spy_score(candidates, data_obj, as_of, **kw):
        return [
            ScoredFund(code=c.code, name=c.name, sector=c.sector, quality_score=0.9)
            for c in candidates
        ]

    def spy_pos(funds, data_obj, **kw):
        return [
            PositionedFund(
                code=f.code, name=f.name, sector=f.sector,
                quality_score=f.quality_score, position_pct=1.0,
            )
            for f in funds
        ], "normal"

    cfg = BacktestConfig(
        name="holdings_asof",
        date_range=("2024-01-01", "2024-01-31"),
        top_k=1,
        min_confidence=0.0,
        select_fn=spy_select,
        score_fn=spy_score,
        position_fn=spy_pos,
    )
    results = run_backtest(cfg, data)

    assert load_as_ofs, "engine must load holdings with as_of"
    assert select_as_ofs
    assert load_as_ofs[0] == "2023-12-31"
    assert select_as_ofs[0] == "2023-12-31"
    assert load_as_ofs[0] == select_as_ofs[0]

    assert results, "engine must produce MonthResult for wired month"
    funds = results[0].selected_funds
    assert funds, "selected_funds must be non-empty"
    top = funds[0].top_holdings
    assert "银行股" in top
    assert "半导体龙头" not in top


# ── pipeline shared signal_end slice ─────────────────────────────────────────


def _pipeline_stubs(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import pipeline as pipe

    monkeypatch.setattr(pipe, "build_sector_earnings", lambda d: {})
    monkeypatch.setattr(pipe, "filter_sectors_by_earnings", lambda sectors, earnings: list(sectors))
    monkeypatch.setattr(pipe, "filter_by_main_force", lambda cands, *a, **k: cands)
    monkeypatch.setattr(
        pipe,
        "score_fund_quality",
        lambda cands, nav_cache, as_of: [
            type("Sc", (), {
                "code": c.code,
                "name": c.name,
                "sector": c.sector,
                "quality_score": 0.85,
                "match_method": c.match_method,
            })()
            for c in cands
        ],
    )
    monkeypatch.setattr(
        pipe,
        "apply_market_regime",
        lambda scored, market_nav, window, as_of=None: (
            [
                type("P", (), {
                    "code": s.code,
                    "name": s.name,
                    "sector": s.sector,
                    "quality_score": s.quality_score,
                    "position_pct": 1.0,
                })()
                for s in scored
            ],
            "normal",
        ),
    )


def test_pipeline_sector_map_selection_detail_share_signal_end_slice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts import pipeline as pipe

    universe = pd.DataFrame([
        {"code": "000001", "name": "纯科技主题基金", "code6": "000001"},
        {"code": "000003", "name": "普通混合基金", "code6": "000003"},
    ])
    holdings = _holdings([
        _row("000003", "688981", "半导体龙头", 40.0, "2024-03-31", "2024-04-20", "2024-04-22"),
        _row("000001", "000001", "平安银行", 5.0, "2023-12-31", "2024-01-20", "2024-01-22"),
    ])

    nav = _nav_series("2023-12-01", periods=220)
    nav_cache = {"000001": nav, "000003": nav}
    signals = {
        "2024-03": type("S", (), {
            "month": "2024-03",
            "sectors": ("科技",),
            "sentiment": 1.0,
            "item_count": 1,
            "confidence": 1.0,
        })(),
        "2024-04": type("S", (), {
            "month": "2024-04",
            "sectors": ("科技",),
            "sentiment": 1.0,
            "item_count": 1,
            "confidence": 1.0,
        })(),
    }

    _pipeline_stubs(monkeypatch)

    captured: list[dict[str, Any]] = []
    real_search = pipe.search_fund_candidates

    def wrap_search(sectors, universe, holdings, sector_map=None):
        cands = real_search(sectors, universe, holdings, sector_map)
        captured.append({
            "month_holdings_stocks": (
                sorted(holdings["stock_name"].tolist()) if not holdings.empty else []
            ),
            "n_holdings": len(holdings),
            "sectors": list(sectors),
            "candidates": [(c.code, c.match_method) for c in cands],
        })
        return cands

    monkeypatch.setattr(pipe, "search_fund_candidates", wrap_search)

    df, details = run_pipeline_backtest(
        signals, universe, holdings, nav_cache, top_k=5, cost_bps=0.0,
    )

    assert len(captured) == 2, "March and April search must both run"

    march_cap, april_cap = captured[0], captured[1]
    assert "半导体龙头" not in march_cap["month_holdings_stocks"]
    march_codes = {code for code, _ in march_cap["candidates"]}
    march_methods = {code: method for code, method in march_cap["candidates"]}
    assert "000003" not in march_codes
    assert "000001" in march_codes
    assert march_methods["000001"] == "name"

    assert "半导体龙头" in april_cap["month_holdings_stocks"]
    april_methods = {code: method for code, method in april_cap["candidates"]}
    assert "000003" in april_methods
    assert april_methods["000003"] == "holdings"

    march_details = [d for d in details if d.signal_month == "2024-03"]
    april_details = [d for d in details if d.signal_month == "2024-04"]
    assert march_details, "March must produce fund details"
    assert april_details, "April must produce fund details"
    assert all("半导体龙头" not in d.top_holdings for d in march_details)
    assert all(d.code != "000003" for d in march_details)

    april_003 = [d for d in april_details if d.code == "000003"]
    assert april_003, "April must select 000003 via holdings after available_date"
    assert "半导体龙头" in april_003[0].top_holdings
    assert not df.empty


def test_pipeline_empty_visible_holdings_name_match_continues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    universe = pd.DataFrame([
        {"code": "000002", "name": "纯科技主题基金", "code6": "000002"},
    ])
    holdings = pd.DataFrame([
        {"fund_code": "000002", "stock_code": "688981", "stock_name": "半导体龙头", "weight_pct": 50.0},
    ])
    nav = _nav_series("2024-01-01", periods=120)
    nav_cache = {"000002": nav}
    signals = {
        "2024-02": type("S", (), {
            "month": "2024-02",
            "sectors": ("科技",),
            "sentiment": 1.0,
            "item_count": 1,
            "confidence": 1.0,
        })(),
    }
    _pipeline_stubs(monkeypatch)

    df, details = run_pipeline_backtest(
        signals, universe, holdings, nav_cache, top_k=3, cost_bps=0.0,
    )

    assert details, "name-match path must produce details despite empty visible holdings"
    assert any(d.code == "000002" for d in details)
    assert all(d.top_holdings == "" for d in details)
    assert not df.empty


def test_search_with_empty_holdings_name_only() -> None:
    universe = pd.DataFrame([
        {"code": "000002", "name": "纯科技主题基金", "code6": "000002"},
        {"code": "000003", "name": "普通混合基金", "code6": "000003"},
    ])
    cands = search_fund_candidates(["科技"], universe, pd.DataFrame())
    assert {c.code for c in cands} == {"000002"}
    assert all(c.match_method == "name" for c in cands)
