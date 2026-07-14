from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.audit_ic_calculation import (
    build_forward_return_panel,
    build_nav_factor_panels,
    compute_cross_section_ic_series,
    load_market_json_source,
    split_label,
)


def write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_date_json_filter_skips_dynamic_pool_metadata_and_invalid_files(tmp_path: Path) -> None:
    source_dir = tmp_path / "daily"
    source_dir.mkdir()
    write_json(source_dir / "2026-07-01.json", {"date": "2026-07-01", "score": 1.5})
    write_json(source_dir / "dynamic_pool.json", {"funds": ["000001"]})
    write_json(source_dir / "_metadata.json", {"generated_at": "2026-07-02"})
    write_json(source_dir / "latest.json", {"date": "2026-07-01", "score": 9.0})
    write_json(source_dir / "2026-07-02.json", {"date": "2026-07-02", "label": "strong"})
    write_json(source_dir / "2026-07-03.json", {"score": 3.0})
    (source_dir / "subdir").mkdir()
    (source_dir / "2026-07-04.json").write_text("{bad", encoding="utf-8")

    frame, coverage = load_market_json_source(source_dir, "market")

    assert list(frame.columns) == ["market.score"]
    assert list(frame.index.strftime("%Y-%m-%d")) == ["2026-07-01"]
    assert coverage.skipped_dynamic_pool == 1
    assert coverage.skipped_metadata == 1
    assert coverage.skipped_non_date_json == 1
    assert coverage.skipped_directories == 1
    assert coverage.skipped_no_numeric_fields == 1
    assert coverage.skipped_missing_date == 1
    assert coverage.skipped_bad_json == 1


def test_market_level_signals_are_not_fund_cross_section_factors() -> None:
    dates = pd.date_range("2021-01-01", periods=300, freq="D")
    nav_wide = pd.DataFrame(
        {
            "000001": np.linspace(1.0, 2.0, len(dates)),
            "000002": np.linspace(1.0, 1.5, len(dates)),
        },
        index=dates,
    )

    factors = build_nav_factor_panels(nav_wide)

    assert factors
    assert all(name.startswith("nav_") for name in factors)
    assert not any(name.startswith(("market.", "policy_daily.", "report_heat.")) for name in factors)


def test_forward_return_uses_dates_after_t_without_same_day_leakage() -> None:
    dates = pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-05"])
    nav_wide = pd.DataFrame({"000001": [100.0, 110.0, 121.0]}, index=dates)

    forward = build_forward_return_panel(nav_wide, 1)

    assert round(forward.loc[pd.Timestamp("2026-01-01"), "000001"], 10) == 0.10
    assert round(forward.loc[pd.Timestamp("2026-01-02"), "000001"], 10) == 0.10
    assert pd.isna(forward.loc[pd.Timestamp("2026-01-05"), "000001"])


def test_right_edge_without_enough_future_nav_is_dropped() -> None:
    dates = pd.date_range("2026-01-01", periods=4, freq="D")
    nav_wide = pd.DataFrame({"000001": [1.0, 2.0, 3.0, 4.0]}, index=dates)

    forward_5d = build_forward_return_panel(nav_wide, 5)
    forward_1d = build_forward_return_panel(nav_wide, 1)

    assert forward_5d["000001"].isna().all()
    assert forward_1d["000001"].iloc[:-1].notna().all()
    assert pd.isna(forward_1d["000001"].iloc[-1])


def test_train_test_split_boundaries_are_fixed() -> None:
    assert split_label("2021-01-01") == "train"
    assert split_label("2024-12-31") == "train"
    assert split_label("2025-01-01") == "test"
    assert split_label("2026-12-31") == "test"
    assert split_label("2020-12-31") == "other"
    assert split_label("2027-01-01") == "other"


def test_cross_section_ic_skips_dates_below_min_fund_count() -> None:
    dates = pd.to_datetime(["2026-01-01", "2026-01-02"])
    factor = pd.DataFrame(
        {
            "000001": [1.0, 1.0],
            "000002": [2.0, 2.0],
            "000003": [3.0, np.nan],
        },
        index=dates,
    )
    forward = pd.DataFrame(
        {
            "000001": [0.01, 0.01],
            "000002": [0.02, 0.02],
            "000003": [0.03, 0.03],
        },
        index=dates,
    )

    ic, counts, skipped = compute_cross_section_ic_series(factor, forward, min_funds=3)

    assert list(ic.index.strftime("%Y-%m-%d")) == ["2026-01-01"]
    assert counts.iloc[0] == 3
    assert skipped == 1
