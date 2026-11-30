from __future__ import annotations

import json
from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import research_tfr_a_share_sector_policy as tfr


def write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def write_nav(path: Path, rows: int = 260) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    dates = pd.date_range("2021-01-01", periods=rows, freq="D")
    nav = pd.Series(range(rows), index=dates).astype(float) / 1000.0 + 1.0
    pd.DataFrame({"date": dates, "nav": nav.values}).to_csv(path, index=False)


def test_strict_date_json_loader_skips_dynamic_metadata_dirs_and_bad_json(tmp_path: Path) -> None:
    source = tmp_path / "daily"
    source.mkdir()
    write_json(source / "2026-07-01.json", {"date": "2026-07-01", "policy_total_score": 1.0})
    write_json(source / "dynamic_pool.json", {"funds": ["000001"]})
    write_json(source / "_metadata.json", {"generated_at": "2026-07-01"})
    write_json(source / "latest.json", {"date": "2026-07-01"})
    write_json(source / "2026-07-02.json", ["not", "object"])
    (source / "subdir").mkdir()
    (source / "2026-07-03.json").write_text("{bad", encoding="utf-8")

    rows, stats = tfr.iter_date_json_payloads(source, "policy_daily")

    assert len(rows) == 1
    assert rows[0][0] == pd.Timestamp("2026-07-01")
    assert stats.files_read == 1
    assert stats.skipped_dynamic_pool == 1
    assert stats.skipped_metadata == 1
    assert stats.skipped_non_date_json == 1
    assert stats.skipped_directories == 1
    assert stats.skipped_non_object == 1
    assert stats.skipped_bad_json == 1


def test_policy_signal_routes_item_sector_to_expected_theme(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    write_json(
        data_dir / "factor" / "daily" / "2026-01-01.json",
        {
            "date": "2026-01-01",
            "policy_total_score": 8.0,
            "policy_composite_score": 6.0,
            "active_sectors": "电力设备|半导体|银行",
            "items": [
                {
                    "classification": "confirmed_real",
                    "adjusted_score": 7,
                    "direction": "positive",
                    "title": "支持新型储能发展",
                    "sectors": ["电力设备", "半导体"],
                },
                {
                    "source": "研报聚合",
                    "classification": "confirmed_real",
                    "adjusted_score": 99,
                    "direction": "positive",
                    "title": "legacy report",
                    "sectors": ["银行"],
                }
            ],
        },
    )

    signals, _ = tfr.build_route_signals(data_dir)

    routes = set(signals["route_id"])
    assert "new_energy" in routes
    assert "tech_growth" in routes
    assert signals.loc[signals["route_id"] == "new_energy", "policy_score"].iloc[0] > 0
    assert signals.loc[signals["route_id"] == "new_energy", "policy_score"].iloc[0] < 20


def test_signal_date_maps_to_next_nav_date_strictly_after_signal() -> None:
    signals = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-05"]),
            "route_id": ["new_energy", "new_energy", "new_energy"],
            "route_label": ["新能源", "新能源", "新能源"],
            "signal_score": [1.0, 2.0, 3.0],
        }
    )
    nav_calendar = pd.DatetimeIndex(pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-05"]))

    mapped = tfr.map_signal_events_to_nav_dates(signals, nav_calendar)

    assert list(mapped["signal_date"].dt.strftime("%Y-%m-%d")) == ["2026-01-01", "2026-01-02"]
    assert list(mapped["anchor_date"].dt.strftime("%Y-%m-%d")) == ["2026-01-02", "2026-01-05"]


def test_theme_pool_filters_exclusions_min_nav_and_dedupes_share_classes(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    nav_dir = data_dir / "historical" / "nav"
    names = {
        "000001": "测试新能源混合A",
        "000002": "测试新能源混合C",
        "000003": "测试债券A",
        "000004": "测试QDII股票A",
        "000005": "测试医药混合A",
        "000006": "测试科技混合A",
    }
    write_json(data_dir / "fund_names.json", names)
    write_nav(nav_dir / "000001.csv", 300)
    write_nav(nav_dir / "000002.csv", 280)
    write_nav(nav_dir / "000003.csv", 300)
    write_nav(nav_dir / "000004.csv", 300)
    write_nav(nav_dir / "000005.csv", 120)
    write_nav(nav_dir / "000006.csv", 300)

    pools, pool_rows, _ = tfr.select_theme_pools(nav_dir, data_dir, min_nav_rows=250)

    assert pools["new_energy"] == ["000001"]
    assert "000003" not in pools["full_market_control"]
    assert "000004" not in pools["full_market_control"]
    assert "000005" not in pools["full_market_control"]
    assert "000006" in pools["tech_growth"]
    new_energy_row = pool_rows[pool_rows["route_id"] == "new_energy"].iloc[0]
    assert bool(new_energy_row["low_confidence_pool"]) is True


def test_summary_reports_positive_ic_and_high_low_spread() -> None:
    frame = pd.DataFrame(
        {
            "signal_date": pd.date_range("2025-01-01", periods=20, freq="D"),
            "split": ["test"] * 20,
            "signal_score": list(range(20)),
            "forward_return": [value / 100.0 for value in range(20)],
            "forward_fund_count": [30] * 20,
        }
    )

    row = tfr.summarize_events(frame, "test", {"route_id": "x"}, min_obs=5)

    assert row["status"] == "ok"
    assert round(row["spearman_ic"], 6) == 1.0
    assert row["positive_ic_ratio"] == 1.0
    assert row["high_low_spread"] > 0
