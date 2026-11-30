from __future__ import annotations

import json

import pandas as pd

from scripts.random_fund_v52_exposure_oos import (
    MATCHED_STRATEGY,
    TARGET_STRATEGY,
    _matched_fixed_result,
    _window_inputs,
    exposure_metrics,
    run_exposure_oos_research,
)
from scripts.random_fund_v52_overlay_research import fixed_exposure_portfolio


def _write_fixture(path, *, rows: int = 24) -> None:
    dates = pd.bdate_range("2019-01-01", periods=rows)
    pd.DataFrame(
        {
            "date": dates,
            "unit_nav": 1.0 + pd.Series(range(rows), dtype=float) / 100.0,
        }
    ).to_csv(path, index=False)


def test_window_inputs_uses_prior_rows_and_resets_indicator_state() -> None:
    nav = pd.DataFrame(
        {
            "date": pd.bdate_range("2020-01-01", periods=8),
            "unit_nav": [1.0, 1.01, 1.02, 1.03, 1.04, 1.05, 1.06, 1.07],
        }
    )

    prepared = _window_inputs(
        nav,
        start="2020-01-08",
        end="2020-01-10",
        warmup_observations=3,
    )

    assert prepared is not None
    assert prepared["actual_start"] == "2020-01-08"
    assert prepared["actual_end"] == "2020-01-10"
    assert len(prepared["nav"]) == 3
    assert len(prepared["v51_signals"]) == 3


def test_exposure_metrics_reports_invested_fraction() -> None:
    nav = pd.DataFrame(
        {
            "date": pd.bdate_range("2020-01-01", periods=4),
            "unit_nav": [1.0, 1.1, 1.2, 1.3],
        }
    )
    result = fixed_exposure_portfolio(
        nav,
        initial_cash=1_000.0,
        exposure=0.5,
        buy_cost_bps=0.0,
    )

    metrics = exposure_metrics(result, initial_cash=1_000.0)

    assert metrics["mean_gross_exposure"] > 0.4
    assert metrics["mean_gross_exposure"] < 0.6
    assert metrics["invested_day_fraction"] == 1.0


def test_matched_fixed_result_matches_realized_gross_exposure() -> None:
    nav = pd.DataFrame(
        {
            "date": pd.bdate_range("2020-01-01", periods=5),
            "unit_nav": [1.0, 1.2, 1.1, 1.3, 1.25],
        }
    )
    target = fixed_exposure_portfolio(
        nav,
        initial_cash=1_000.0,
        exposure=0.65,
        buy_cost_bps=20.0,
    )
    target_exposure = exposure_metrics(target, initial_cash=1_000.0)[
        "mean_gross_exposure"
    ]

    matched_parameter, matched = _matched_fixed_result(
        nav,
        target_mean_gross_exposure=target_exposure,
        initial_cash=1_000.0,
        buy_cost_bps=20.0,
    )

    matched_exposure = exposure_metrics(matched, initial_cash=1_000.0)[
        "mean_gross_exposure"
    ]
    assert 0.0 <= matched_parameter <= 1.0
    assert abs(matched_exposure - target_exposure) < 1e-10


def test_run_writes_research_only_window_artifacts(tmp_path) -> None:
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    for code in ("000001", "000002"):
        _write_fixture(nav_dir / f"{code}.csv")
    selection_path = tmp_path / "selection.json"
    selection_path.write_text(
        json.dumps(
            {
                "selected_codes": ["000001", "000002"],
                "nav_dir": str(nav_dir),
                "research_only": True,
                "production_allowed": False,
                "selected_codes_sha256": "fixture",
            }
        ),
        encoding="utf-8",
    )

    report = run_exposure_oos_research(
        selection_file=selection_path,
        output_root=tmp_path / "out",
        run_id="window_test",
        windows={"fixture": ("2019-01-15", "2019-01-31")},
        warmup_observations=3,
    )

    output = tmp_path / "out" / "window_test"
    assert report["schema"] == "random_fund_v52_exposure_oos_research/1"
    assert report["window_coverage"]["fixture"]["eligible_count"] == 2
    assert TARGET_STRATEGY in report["strategies"]
    assert MATCHED_STRATEGY in report["strategies"]
    assert report["research_only"] is True
    assert report["gate_unlock"] is False
    assert report["production_allowed"] is False
    assert (output / "fund_window_summary.csv").exists()
    assert (output / "paired_summary.csv").exists()
    assert (output / "research_report.with_hash.json").exists()
