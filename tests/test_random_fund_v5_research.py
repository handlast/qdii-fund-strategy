from __future__ import annotations

import json

import pandas as pd

from scripts.random_fund_v5_research import (
    load_local_unit_nav,
    run_research,
    select_random_codes,
)


def _write_fixture(path, *, rows: int = 320) -> None:
    dates = pd.bdate_range("2020-01-01", periods=rows)
    pd.DataFrame(
        {
            "date": dates,
            "unit_nav": 1.0 + pd.Series(range(rows), dtype=float) / 1000.0,
        }
    ).to_csv(path, index=False)


def test_random_selection_is_reproducible_and_requires_warmup(tmp_path) -> None:
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    for code in ("000001", "000002", "000003", "000004"):
        _write_fixture(nav_dir / f"{code}.csv")
    _write_fixture(nav_dir / "000005.csv", rows=100)
    universe = tmp_path / "funds_universe.csv"
    pd.DataFrame(
        {"code": ["000001", "000002", "000003", "000004", "000005"]}
    ).to_csv(universe, index=False)

    first, first_meta = select_random_codes(
        nav_dir=nav_dir,
        universe_file=universe,
        sample_size=3,
        seed=17,
    )
    second, second_meta = select_random_codes(
        nav_dir=nav_dir,
        universe_file=universe,
        sample_size=3,
        seed=17,
    )

    assert first == second
    assert first_meta["selected_codes_sha256"] == second_meta["selected_codes_sha256"]
    assert first_meta["eligible_count"] == 4
    assert "000005" not in first_meta["selected_codes"]


def test_explicit_unit_nav_can_be_selected_from_catalog_file_with_extra_fields(tmp_path) -> None:
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    dates = pd.bdate_range("2020-01-01", periods=320)
    pd.DataFrame(
        {
            "date": dates,
            "nav": 1.0,
            "unit_nav": 1.0 + pd.Series(range(len(dates)), dtype=float) / 1000.0,
            "daily_return_pct": 0.0,
            "acc_nav": 1.0,
        }
    ).to_csv(nav_dir / "000001.csv", index=False)
    universe = tmp_path / "funds_universe.csv"
    pd.DataFrame({"code": ["000001"]}).to_csv(universe, index=False)

    selected, selection = select_random_codes(
        nav_dir=nav_dir,
        universe_file=universe,
        sample_size=1,
        seed=17,
    )

    assert selected == ["000001"]
    assert selection["eligible_count"] == 1


def test_declared_legacy_nav_is_normalized_to_research_unit_nav(tmp_path) -> None:
    nav_path = tmp_path / "000001.csv"
    pd.DataFrame(
        {
            "date": pd.bdate_range("2020-01-01", periods=3),
            "nav": [1.0, 1.01, 1.02],
            "daily_return_pct": [0.0, 1.0, 0.99],
        }
    ).to_csv(nav_path, index=False)
    nav_path.with_suffix(".metadata.json").write_text(
        json.dumps(
            {
                "nav_basis_used": "nav",
                "return_basis": "unit_nav_unadjusted_research_only",
                "research_only": True,
                "production_allowed": False,
                "field_labels": {
                    "nav": "compatibility execution-price column corresponding to unit_nav"
                },
            }
        ),
        encoding="utf-8",
    )

    frame = load_local_unit_nav(nav_path)

    assert frame["unit_nav"].tolist() == [1.0, 1.01, 1.02]
    assert frame.attrs["nav_lane"] == "legacy_nav_declared_unit_nav"


def test_random_v5_report_is_research_only(tmp_path) -> None:
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    for code in ("000001", "000002", "000003"):
        _write_fixture(nav_dir / f"{code}.csv")
    universe = tmp_path / "funds_universe.csv"
    pd.DataFrame({"code": ["000001", "000002", "000003"]}).to_csv(
        universe, index=False
    )

    report = run_research(
        nav_dir=nav_dir,
        universe_file=universe,
        output_root=tmp_path / "output",
        run_id="test_run",
        sample_size=3,
        seed=17,
    )

    assert report["schema"] == "random_fund_v5_research/1"
    assert report["strategy_id"] == "ensemble_anti_smile_t_v5"
    assert report["sample_selection"]["sample_size"] == 3
    assert report["aggregate_base_cost"]["fund_count"] == 3
    assert "mean_buy_and_hold_max_drawdown" in report["aggregate_base_cost"]
    assert report["research_only"] is True
    assert report["gate_unlock"] is False
    assert report["production_allowed"] is False
    assert (tmp_path / "output" / "test_run" / "fund_summary.csv").exists()


def test_random_v51_report_uses_same_research_contract(tmp_path) -> None:
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    for code in ("000001", "000002", "000003"):
        _write_fixture(nav_dir / f"{code}.csv")
    universe = tmp_path / "funds_universe.csv"
    pd.DataFrame({"code": ["000001", "000002", "000003"]}).to_csv(
        universe, index=False
    )

    report = run_research(
        nav_dir=nav_dir,
        universe_file=universe,
        output_root=tmp_path / "output",
        run_id="test_v51_run",
        sample_size=3,
        seed=17,
        strategy="v5.1",
    )

    assert report["schema"] == "random_fund_v51_research/1"
    assert report["strategy"] == "v5.1"
    assert report["strategy_id"] == "ensemble_anti_smile_t_v5_1"
    assert report["aggregate_base_cost"]["fund_count"] == 3
    assert report["research_only"] is True
