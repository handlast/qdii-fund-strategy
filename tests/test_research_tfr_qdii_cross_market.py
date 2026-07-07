from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import research_tfr_qdii_cross_market as qdii


def patch_minimal_research_inputs(monkeypatch) -> dict[str, object]:
    funds = pd.DataFrame([{"code": "000001", "theme": "美国科技/纳指"}])
    nav_wide = pd.DataFrame(
        {"000001": [1.0, 1.01, 1.02]},
        index=pd.date_range("2026-01-01", periods=3, freq="D"),
    )
    factors = pd.DataFrame(
        {"dxy_chg_20d": [0.1, 0.2, 0.3]},
        index=nav_wide.index,
    )
    metas = {
        "dxy_chg_20d": qdii.FactorMeta(
            "dxy_chg_20d",
            "currency",
            "DXY",
            "local",
            "test factor",
        )
    }
    calls: dict[str, object] = {"report_paths": []}

    monkeypatch.setattr(
        qdii,
        "select_qdii_pool",
        lambda data_dir, min_nav_rows=250: (
            funds,
            qdii.SourceInventory("pool", "csv", str(data_dir), "ok"),
        ),
    )
    monkeypatch.setattr(
        qdii,
        "load_nav_wide",
        lambda nav_dir, funds: (
            nav_wide,
            qdii.SourceInventory("nav", "csv", str(nav_dir), "ok"),
        ),
    )
    monkeypatch.setattr(
        qdii,
        "load_cross_market_factors",
        lambda data_dir: (
            factors,
            metas,
            [qdii.SourceInventory("factor", "csv", str(data_dir), "ok")],
        ),
    )
    monkeypatch.setattr(
        qdii,
        "evaluate_time_series_ic",
        lambda factors, metas, nav_wide, funds, horizons, min_obs=20: (
            pd.DataFrame(),
            pd.DataFrame(),
        ),
    )

    return calls


def write_nav(path: Path, start: str, values: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    dates = pd.date_range(start, periods=len(values), freq="D")
    pd.DataFrame(
        {
            "date": dates,
            "nav": values,
            "daily_return_pct": pd.Series(values).pct_change().fillna(0.0) * 100.0,
        }
    ).to_csv(path, index=False)


def write_nav_frame(path: Path, frame: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)


def test_qdii_pool_classifies_themes_and_dedupes_share_classes(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    nav_dir = data_dir / "historical" / "nav"
    values = list(np.linspace(1.0, 2.0, 260))
    write_nav(nav_dir / "000001.csv", "2021-01-01", values)
    write_nav(nav_dir / "000002.csv", "2021-01-01", values + [2.01])
    write_nav(nav_dir / "000003.csv", "2021-01-01", values)
    write_nav(nav_dir / "000004.csv", "2021-01-01", values)
    write_nav(nav_dir / "000005.csv", "2021-01-01", values)
    (data_dir / "historical").mkdir(exist_ok=True)
    pd.DataFrame(
        [
            {"code": "000001", "name": "华夏纳斯达克100ETF联接(QDII)人民币A", "type": "low"},
            {"code": "000002", "name": "华夏纳斯达克100ETF联接(QDII)人民币C", "type": "low"},
            {"code": "000003", "name": "易方达恒生科技(QDII)", "type": "medium"},
            {"code": "000004", "name": "华安黄金易ETF联接(QDII)A", "type": "medium"},
            {"code": "000005", "name": "普通A股基金", "type": "high"},
        ]
    ).to_csv(data_dir / "historical" / "funds_universe.csv", index=False)
    (data_dir / "fund_names.json").write_text("{}", encoding="utf-8")

    funds, inventory = qdii.select_qdii_pool(data_dir, min_nav_rows=250)

    assert len(funds) == 4
    assert "000001" not in set(funds["code"])
    assert "000002" in set(funds["code"])
    assert "000005" in set(funds["code"])
    assert funds.loc[funds["code"] == "000002", "theme"].iloc[0] == "美国科技/纳指"
    assert funds.loc[funds["code"] == "000003", "theme"].iloc[0] == "港股科技/港股互联网"
    assert funds.loc[funds["code"] == "000004", "theme"].iloc[0] == "黄金/油气/商品类 QDII"
    assert "A/C_share_classes_deduped_by_name" in inventory.notes


def test_signal_mapping_uses_strict_next_nav_date_without_same_day() -> None:
    signal = pd.Series([1.0], index=pd.to_datetime(["2026-01-02"]))
    nav_calendar = pd.DatetimeIndex(pd.to_datetime(["2026-01-02", "2026-01-05"]))

    mapped = qdii.map_signal_to_next_nav_date(signal, nav_calendar)

    assert list(mapped.index.strftime("%Y-%m-%d")) == ["2026-01-05"]
    assert mapped.iloc[0]["signal_date"] == pd.Timestamp("2026-01-02")
    assert mapped.iloc[0]["calendar_lag_days"] == 3


def test_forward_return_panel_uses_each_funds_own_nav_observations() -> None:
    dates = pd.to_datetime(["2026-01-01", "2026-01-02", "2026-01-08"])
    nav_wide = pd.DataFrame(
        {
            "000001": [100.0, 110.0, 121.0],
            "000002": [100.0, np.nan, 130.0],
        },
        index=dates,
    )

    forward = qdii.build_forward_return_panel(nav_wide, 1)

    assert round(forward.loc[pd.Timestamp("2026-01-01"), "000001"], 10) == 0.10
    assert round(forward.loc[pd.Timestamp("2026-01-02"), "000001"], 10) == 0.10
    assert round(forward.loc[pd.Timestamp("2026-01-01"), "000002"], 10) == 0.30
    assert pd.isna(forward.loc[pd.Timestamp("2026-01-08"), "000002"])


def test_load_nav_wide_records_unit_only_degraded_basis_metadata(tmp_path: Path) -> None:
    nav_dir = tmp_path / "nav"
    write_nav(nav_dir / "000001.csv", "2026-01-01", [1.0, 1.01, 1.02])
    funds = pd.DataFrame([{"code": "000001"}])

    nav_wide, inventory = qdii.load_nav_wide(nav_dir, funds)

    assert list(nav_wide.columns) == ["000001"]
    assert nav_wide.attrs["nav_basis_by_code"] == {"000001": "nav"}
    assert nav_wide.attrs["return_basis_by_code"] == {
        "000001": "unit_nav_unadjusted_research_only"
    }
    assert nav_wide.attrs["return_basis_counts"] == {
        "unit_nav_unadjusted_research_only": 1
    }
    assert nav_wide.attrs["degraded_by_code"] == {"000001": True}
    assert nav_wide.attrs["degraded_reason_by_code"] == {
        "000001": "legacy_nav_column_unit_nav_unadjusted"
    }
    assert nav_wide.attrs["research_only"] is True
    assert nav_wide.attrs["production_allowed"] is False
    assert "degraded_count=1" in inventory.notes
    assert "execution_price_basis=unit_nav" in inventory.notes


def test_load_nav_wide_uses_acc_nav_research_basis_without_adjusted_claim(tmp_path: Path) -> None:
    nav_dir = tmp_path / "nav"
    write_nav_frame(
        nav_dir / "000001.csv",
        pd.DataFrame(
            {
                "date": pd.date_range("2026-01-01", periods=3, freq="D"),
                "nav": [1.0, 0.98, 0.99],
                "unit_nav": [1.0, 0.98, 0.99],
                "acc_nav": [1.0, 1.02, 1.03],
            }
        ),
    )
    funds = pd.DataFrame([{"code": "000001"}])

    nav_wide, inventory = qdii.load_nav_wide(nav_dir, funds)

    np.testing.assert_allclose(nav_wide["000001"].to_numpy(), [1.0, 1.02, 1.03])
    assert nav_wide.attrs["nav_basis_by_code"] == {"000001": "acc_nav"}
    assert nav_wide.attrs["return_basis_by_code"] == {"000001": "acc_nav_research_only"}
    assert nav_wide.attrs["return_basis_counts"] == {"acc_nav_research_only": 1}
    assert nav_wide.attrs["degraded_by_code"] == {"000001": True}
    assert "adjusted_nav_research_candidate" not in inventory.notes
    assert "production_allowed=false" in inventory.notes


def test_sp500_breadth_factors_are_marked_proxy(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    dates = pd.date_range("2021-01-01", periods=30, freq="D")
    pd.DataFrame(
        {
            "date": dates,
            "sp500_above_50dma_pct": np.linspace(40, 80, len(dates)),
            "sp500_above_200dma_pct": np.linspace(50, 85, len(dates)),
            "sp500_advance_decline_line": np.arange(len(dates)),
            "sp500_new_highs_new_lows": np.linspace(-5, 5, len(dates)),
        }
    ).to_csv(data_dir / "sp500_breadth.csv", index=False)

    factors, metas, _ = qdii.load_cross_market_factors(data_dir)

    breadth_factors = [name for name in factors.columns if "sp500_" in name and "proxy" in name]
    assert breadth_factors
    assert all(metas[name].is_proxy for name in breadth_factors)
    assert all("not true S&P 500 constituent breadth" in metas[name].proxy_note for name in breadth_factors)


def test_cross_market_evaluation_outputs_time_series_only() -> None:
    dates = pd.date_range("2021-01-01", periods=40, freq="D")
    nav_wide = pd.DataFrame(
        {
            "000001": np.linspace(1.0, 1.4, len(dates)),
            "000002": np.linspace(1.0, 1.2, len(dates)),
            "000003": np.linspace(1.0, 1.1, len(dates)),
        },
        index=dates,
    )
    funds = pd.DataFrame(
        [
            {"code": "000001", "theme": "美国科技/纳指"},
            {"code": "000002", "theme": "美国科技/纳指"},
            {"code": "000003", "theme": "其他海外"},
        ]
    )
    factors = pd.DataFrame({"dxy_chg_20d": np.arange(len(dates), dtype=float)}, index=dates)
    metas = {
        "dxy_chg_20d": qdii.FactorMeta(
            "dxy_chg_20d",
            "currency",
            "DXY",
            "local",
            "test factor",
            "empirical_sign",
        )
    }

    summary, detail = qdii.evaluate_time_series_ic(factors, metas, nav_wide, funds, horizons=(1,), min_obs=3)

    assert not summary.empty
    assert set(summary["ic_type"]) == {"time_series_theme"}
    assert "fund_cross_section" not in set(summary["ic_type"])
    assert not detail.empty
    assert set(detail["period_type"]) == {"calendar_year"}


def test_train_test_boundaries_are_fixed() -> None:
    assert qdii.split_label("2021-01-01") == "train"
    assert qdii.split_label("2024-12-31") == "train"
    assert qdii.split_label("2025-01-01") == "test"
    assert qdii.split_label("2026-12-31") == "test"
    assert qdii.split_label("2020-12-31") == "other"


def test_run_research_defaults_to_dry_run_without_creating_results(tmp_path: Path, monkeypatch) -> None:
    calls = patch_minimal_research_inputs(monkeypatch)
    data_dir = tmp_path / "data"
    results_dir = tmp_path / "results" / "research"

    def fail_write_report(*args, **kwargs) -> None:
        raise AssertionError("write_report should not be called when write defaults to False")

    monkeypatch.setattr(qdii, "write_report", fail_write_report)

    result = qdii.run_research(data_dir=data_dir, results_dir=results_dir)

    assert not data_dir.exists()
    assert not results_dir.exists()
    assert calls["report_paths"] == []
    assert set(result) >= {"summary", "detail", "inventory", "factor_meta", "conclusions"}
    assert result["factor_meta"]["dxy_chg_20d"].source == "DXY"


def test_run_research_write_true_creates_only_requested_results_dir(tmp_path: Path, monkeypatch) -> None:
    calls = patch_minimal_research_inputs(monkeypatch)
    data_dir = tmp_path / "data"
    results_dir = tmp_path / "results" / "research"

    def fake_write_report(path: Path, *args, **kwargs) -> None:
        calls["report_paths"].append(path)
        path.write_text("report\n", encoding="utf-8")

    monkeypatch.setattr(qdii, "write_report", fake_write_report)

    qdii.run_research(data_dir=data_dir, results_dir=results_dir, write=True)

    assert not data_dir.exists()
    assert results_dir.exists()
    assert (results_dir / "tfr_qdii_cross_market_summary.csv").exists()
    assert (results_dir / "tfr_qdii_cross_market_detail.csv").exists()
    assert calls["report_paths"] == [results_dir / "tfr_qdii_cross_market_report.md"]


def test_main_defaults_to_dry_run(tmp_path: Path, monkeypatch, capsys) -> None:
    results_dir = tmp_path / "results" / "research"
    captured: dict[str, object] = {}

    def fake_run_research(**kwargs) -> dict[str, object]:
        captured.update(kwargs)
        return {
            "funds": pd.DataFrame([{"code": "000001"}]),
            "factors": pd.DataFrame({"factor": [1.0]}),
            "summary": pd.DataFrame(),
            "detail": pd.DataFrame(),
        }

    monkeypatch.setattr(qdii, "run_research", fake_run_research)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "research_tfr_qdii_cross_market.py",
            "--data-dir",
            str(tmp_path / "data"),
            "--results-dir",
            str(results_dir),
        ],
    )

    qdii.main()

    assert captured["write"] is False
    assert not results_dir.exists()
    assert "Dry-run only" in capsys.readouterr().out


def test_main_write_flag_opts_into_results_write(tmp_path: Path, monkeypatch, capsys) -> None:
    results_dir = tmp_path / "results" / "research"
    captured: dict[str, object] = {}

    def fake_run_research(**kwargs) -> dict[str, object]:
        captured.update(kwargs)
        return {
            "funds": pd.DataFrame([{"code": "000001"}]),
            "factors": pd.DataFrame({"factor": [1.0]}),
            "summary": pd.DataFrame(),
            "detail": pd.DataFrame(),
        }

    monkeypatch.setattr(qdii, "run_research", fake_run_research)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "research_tfr_qdii_cross_market.py",
            "--data-dir",
            str(tmp_path / "data"),
            "--results-dir",
            str(results_dir),
            "--write",
        ],
    )

    qdii.main()

    assert captured["write"] is True
    out = capsys.readouterr().out
    assert "Dry-run only" not in out
    assert f"Wrote {results_dir / 'tfr_qdii_cross_market_report.md'}" in out
