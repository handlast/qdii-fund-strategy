from __future__ import annotations

from pathlib import Path

import pandas as pd

import core.metrics as metrics
from scripts import build_nav_manifest


def test_classify_nav_basis_marks_unit_only_as_research_degraded() -> None:
    df = pd.DataFrame({"date": ["2026-01-01", "2026-01-02"], "unit_nav": [1.0, 1.01]})

    basis = metrics.classify_nav_basis(df, context="unit_only_contract")

    assert basis["nav_basis_used"] == "unit_nav"
    assert basis["return_basis"] == "unit_nav_unadjusted_research_only"
    assert basis["research_only"] is True
    assert basis["production_allowed"] is False
    assert basis["degraded"] is True
    assert basis["degraded_reason"] == "missing_adjusted_and_acc_nav"


def test_classify_nav_basis_acc_nav_is_not_adjusted_or_production_grade() -> None:
    df = pd.DataFrame(
        {
            "date": ["2026-01-01", "2026-01-02"],
            "unit_nav": [1.0, 0.98],
            "acc_nav": [1.0, 1.02],
        }
    )

    basis = metrics.classify_nav_basis(df, context="acc_only_contract")

    assert basis["nav_basis_used"] == "acc_nav"
    assert basis["return_basis"] == "acc_nav_research_only"
    assert basis["return_basis"] != "adjusted_nav_research_candidate"
    assert basis["research_only"] is True
    assert basis["production_allowed"] is False
    assert basis["degraded"] is True
    assert basis["degraded_reason"] == "missing_adjusted_nav"


def test_manifest_schema_includes_nav_basis_production_boundary() -> None:
    required = {
        "adjusted_nav_complete_positive",
        "nav_basis_used",
        "return_basis_candidate",
        "return_basis",
        "research_only",
        "production_allowed",
        "degraded",
        "degraded_reason",
    }

    assert required <= set(build_nav_manifest.MANIFEST_FIELDS)


def test_pilot_manifest_rows_mark_acc_nav_research_only_without_adjusted_claim() -> None:
    rows = build_nav_manifest.build_manifest_rows()

    assert rows
    for row in rows:
        assert row["has_acc_nav"] == "true"
        assert row["has_adjusted_nav"] == "false"
        assert row["adjusted_nav_complete_positive"] == "false"
        assert row["nav_basis_used"] == "acc_nav"
        assert row["return_basis"] == "acc_nav_research_only"
        assert row["return_basis_candidate"] == "acc_nav_research_only"
        assert row["research_only"] == "true"
        assert row["production_allowed"] == "false"
        assert row["degraded"] == "true"
        assert row["degraded_reason"] == "missing_adjusted_nav"


def test_tracked_manifest_file_uses_current_contract_schema() -> None:
    rows = build_nav_manifest.read_manifest(Path("docs/nav_historical_manifest.csv"))

    assert rows
    assert all(row["return_basis"] == "acc_nav_research_only" for row in rows)
    assert all(row["production_allowed"] == "false" for row in rows)


def test_nav_integrity_audit_reports_chronological_gap_without_reordering_rows(
    tmp_path: Path,
    monkeypatch,
) -> None:
    path = tmp_path / "fixture.csv"
    path.write_text(
        "date,unit_nav\n"
        "2024-03-01,1.2\n"
        "2024-01-01,1.0\n"
        "2024-01-02,1.1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(build_nav_manifest, "_rel_path", lambda value: Path(value).name)

    report = build_nav_manifest.audit_nav_integrity((path,))
    row = report["funds"]["fixture"]

    assert row["date_monotonic"] is False
    assert row["non_increasing_steps"] == 1
    assert row["max_gap_days"] == 59
    assert row["coverage_start"] == "2024-01-01"
    assert row["coverage_end"] == "2024-03-01"
    assert report["valid_fund_count"] == 0
