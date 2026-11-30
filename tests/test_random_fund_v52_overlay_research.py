from __future__ import annotations

import pandas as pd

from scripts.random_fund_v52_overlay_research import (
    CORE_EXPOSURE,
    STRATEGY_NAMES,
    combine_core_overlay,
    fixed_exposure_portfolio,
    run_overlay_research,
)
from core.pure_indicator import execute_next_real_nav


def _write_fixture(path, *, rows: int = 320) -> None:
    dates = pd.bdate_range("2020-01-01", periods=rows)
    pd.DataFrame(
        {
            "date": dates,
            "unit_nav": 1.0 + pd.Series(range(rows), dtype=float) / 1000.0,
        }
    ).to_csv(path, index=False)


def test_fixed_exposure_portfolio_starts_with_requested_budget(tmp_path) -> None:
    nav_path = tmp_path / "000001.csv"
    _write_fixture(nav_path)
    nav = pd.read_csv(nav_path)

    result = fixed_exposure_portfolio(
        nav,
        initial_cash=1_000.0,
        exposure=0.5,
        buy_cost_bps=0.0,
    )

    first = result["portfolio"].iloc[0]
    assert first["cash"] == 500.0
    assert first["portfolio_value"] == 1_000.0
    assert result["metrics"]["total_return"] > 0


def test_core_overlay_preserves_total_starting_cash(tmp_path) -> None:
    nav_path = tmp_path / "000001.csv"
    _write_fixture(nav_path)
    nav = pd.read_csv(nav_path)
    overlay = execute_next_real_nav(
        nav,
        pd.DataFrame({"date": ["2020-01-01"], "action": ["hold"]}),
        initial_cash=500.0,
        buy_cost_bps=0.0,
        sell_cost_bps=0.0,
    )

    result = combine_core_overlay(
        nav,
        overlay=overlay,
        initial_cash=1_000.0,
        core_exposure=0.5,
        buy_cost_bps=0.0,
    )

    assert result["portfolio"]["portfolio_value"].iloc[0] == 1_000.0
    assert result["metrics"]["initial_cash"] == 1_000.0


def test_overlay_report_contains_matrix_and_research_flags(tmp_path) -> None:
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    for code in ("000001", "000002", "000003"):
        _write_fixture(nav_dir / f"{code}.csv")
    universe = tmp_path / "funds_universe.csv"
    pd.DataFrame({"code": ["000001", "000002", "000003"]}).to_csv(
        universe, index=False
    )

    report = run_overlay_research(
        nav_dir=nav_dir,
        universe_file=universe,
        output_root=tmp_path / "output",
        run_id="test_overlay",
        sample_size=3,
        seed=17,
    )

    assert report["schema"] == "random_fund_v52_overlay_research/1"
    assert report["strategy_matrix"] == list(STRATEGY_NAMES)
    assert report["core_exposure"] == CORE_EXPOSURE
    assert report["research_only"] is True
    assert report["gate_unlock"] is False
    assert report["production_allowed"] is False
    assert report["strategy_stats"]["base_cost"]["core50_v51_overlay50"]["fund_count"] == 3
    assert (tmp_path / "output" / "test_overlay" / "fund_summary.csv").exists()
