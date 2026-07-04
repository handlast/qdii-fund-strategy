from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.audit_signal_factor_coverage import audit_signal_factor_coverage


def test_coverage_audit_reports_empty_csv_missing_fields_and_short_history(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    results_dir = tmp_path / "results"
    data_dir.mkdir()
    (data_dir / "sp500_valuation.csv").write_text("date,sp500_pe\n", encoding="utf-8")
    (data_dir / "sp500_breadth.csv").write_text(
        "date,sp500_above_50dma_pct\n2026-07-01,55\n2026-07-02,56\n",
        encoding="utf-8",
    )

    result = audit_signal_factor_coverage(
        data_dir,
        results_dir,
        as_of=date(2026, 7, 4),
    )

    valuation = result["sources"]["sp500_valuation"]
    assert valuation["exists"] is True
    assert valuation["status"] == "empty_file"
    assert "sp500_forward_pe" in valuation["missing_fields"]
    assert "sp500_cape" in valuation["missing_fields"]

    breadth = result["sources"]["sp500_breadth"]
    assert breadth["row_count"] == 2
    assert "sp500_above_200dma_pct" in breadth["missing_fields"]
    assert breadth["recent_3y_coverage_pct"] < 1.0

    assert (results_dir / "signal_factor_coverage.json").exists()
    assert (results_dir / "signal_factor_coverage.csv").exists()


def test_coverage_audit_reports_short_market_json_files(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    results_dir = tmp_path / "results"
    stock_dir = data_dir / "market" / "stock"
    stock_dir.mkdir(parents=True)
    (stock_dir / "000001.json").write_text(
        """
        {
          "code": "000001",
          "report_count": 3,
          "fetched_at": "2026-07-04",
          "kline_count": 2,
          "klines": [
            {"date": "2026-07-01", "open": 1, "close": 1, "high": 1, "low": 1, "volume": 1, "amount": 1, "pct_chg": 0, "turnover": 1},
            {"date": "2026-07-02", "open": 1, "close": 1, "high": 1, "low": 1, "volume": 1, "amount": 1, "pct_chg": 0, "turnover": 1}
          ]
        }
        """,
        encoding="utf-8",
    )

    result = audit_signal_factor_coverage(
        data_dir,
        results_dir,
        as_of=date(2026, 7, 4),
    )

    stock = result["sources"]["market.stock"]
    assert stock["status"] == "ok"
    assert stock["short_history_file_count"] == 1
    assert stock["per_file_recent_3y_ge80_pct"] == 0.0
    assert "market.stock: per_file_recent_3y_ge80_pct=0.0" in result["issues"]


def write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_report_raw_consistency_uses_legacy_and_signal_raw_union(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    results_dir = tmp_path / "results"
    write_json(data_dir / "reports" / "raw_json" / "2026-07-01.json", {"date": "2026-07-01", "items": []})
    write_json(data_dir / "raw" / "signal" / "reports_daily" / "2026-07-02.json", {"date": "2026-07-02", "items": []})
    write_json(data_dir / "factor" / "daily" / "report_heat" / "2026-07-01.json", {"date": "2026-07-01", "report_count": 1})
    write_json(data_dir / "factor" / "daily" / "report_momentum" / "2026-07-02.json", {"date": "2026-07-02", "coverage_count": 1})

    result = audit_signal_factor_coverage(data_dir, results_dir, as_of=date(2026, 7, 4), write=False)

    consistency = result["sources"]["reports.raw_vs_derived_consistency"]
    assert consistency["raw_date_count"] == 2
    assert consistency["derived_only_date_count"] == 0
    assert consistency["sample_derived_only_dates"] == []


def test_report_consistency_ignores_zero_fill_derived_calendar_files(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    results_dir = tmp_path / "results"
    write_json(data_dir / "factor" / "daily" / "report_heat" / "2026-07-01.json", {"date": "2026-07-01", "report_count": 0})
    write_json(data_dir / "factor" / "daily" / "sector_density" / "2026-07-01.json", {"date": "2026-07-01", "sector_count": 0, "sectors": []})
    write_json(data_dir / "factor" / "daily" / "report_momentum" / "2026-07-01.json", {
        "date": "2026-07-01",
        "rating_upgrades": 0,
        "rating_downgrades": 0,
        "new_coverage_count": 0,
        "consensus_count": 0,
        "coverage_count": 0,
    })

    result = audit_signal_factor_coverage(data_dir, results_dir, as_of=date(2026, 7, 4), write=False)

    consistency = result["sources"]["reports.raw_vs_derived_consistency"]
    assert consistency["zero_fill_date_count"] == 1
    assert consistency["derived_only_date_count"] == 0
    assert consistency["legacy_derived_no_raw_date_count"] == 0


def test_report_consistency_flags_nonzero_derived_without_raw_as_legacy_issue(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    results_dir = tmp_path / "results"
    write_json(data_dir / "factor" / "daily" / "report_heat" / "2026-07-01.json", {"date": "2026-07-01", "report_count": 2})

    result = audit_signal_factor_coverage(data_dir, results_dir, as_of=date(2026, 7, 4), write=False)

    consistency = result["sources"]["reports.raw_vs_derived_consistency"]
    assert consistency["derived_only_date_count"] == 1
    assert consistency["legacy_derived_no_raw_date_count"] == 1
    assert consistency["sample_legacy_derived_no_raw_dates"] == ["2026-07-01"]
    assert "legacy_derived_no_raw" in consistency["notes"]
    assert any("reports.raw_vs_derived_consistency: legacy_derived_no_raw" in issue for issue in result["issues"])
