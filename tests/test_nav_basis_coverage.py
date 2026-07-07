from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from scripts import check_nav_basis_coverage as coverage


def _write_nav(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_manifest(path: Path, codes: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["code", "path"], lineterminator="\n")
        writer.writeheader()
        for code in codes:
            writer.writerow({"code": code, "path": f"data/historical/nav/{code}.csv"})


def _write_universe(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["code", "name", "type"], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_names(path: Path, names: dict[str, str] | None = None) -> None:
    path.write_text(json.dumps(names or {}, ensure_ascii=False), encoding="utf-8")


def _rows(
    tmp_path: Path,
    *,
    manifest_codes: list[str] | None = None,
    universe_rows: list[dict[str, str]] | None = None,
    fund_names: dict[str, str] | None = None,
) -> list[dict[str, object]]:
    manifest = tmp_path / "manifest.csv"
    nav_dir = tmp_path / "nav"
    universe = tmp_path / "universe.csv"
    names = tmp_path / "fund_names.json"
    nav_dir.mkdir(exist_ok=True)
    _write_manifest(manifest, manifest_codes or [])
    _write_universe(universe, universe_rows or [])
    _write_names(names, fund_names)
    return coverage.build_coverage_rows(manifest, nav_dir, universe, names)


def _row_by_code(rows: list[dict[str, object]], code: str) -> dict[str, object]:
    return {str(row["code"]): row for row in rows}[code]


def test_unit_only_nav_fixture_is_degraded_research_only(tmp_path: Path) -> None:
    _write_nav(
        tmp_path / "nav" / "000001.csv",
        [
            {"date": "2026-01-01", "nav": "1.00"},
            {"date": "2026-01-02", "nav": "1.01"},
        ],
    )

    row = _row_by_code(_rows(tmp_path), "000001")

    assert row["return_basis"] == "unit_nav_unadjusted_research_only"
    assert row["nav_basis_used"] == "nav"
    assert row["degraded"] is True
    assert row["production_allowed"] is False


def test_unit_nav_column_fixture_is_degraded_research_only(tmp_path: Path) -> None:
    _write_nav(
        tmp_path / "nav" / "000002.csv",
        [
            {"date": "2026-01-01", "unit_nav": "1.00"},
            {"date": "2026-01-02", "unit_nav": "1.01"},
        ],
    )

    row = _row_by_code(_rows(tmp_path), "000002")

    assert row["return_basis"] == "unit_nav_unadjusted_research_only"
    assert row["nav_basis_used"] == "unit_nav"
    assert row["degraded"] is True
    assert row["production_allowed"] is False


def test_complete_acc_nav_fixture_is_research_only_not_adjusted(tmp_path: Path) -> None:
    _write_nav(
        tmp_path / "nav" / "000003.csv",
        [
            {"date": "2026-01-01", "nav": "1.00", "unit_nav": "1.00", "acc_nav": "1.00"},
            {"date": "2026-01-02", "nav": "0.99", "unit_nav": "0.99", "acc_nav": "1.02"},
        ],
    )

    row = _row_by_code(_rows(tmp_path), "000003")

    assert row["return_basis"] == "acc_nav_research_only"
    assert row["nav_basis_used"] == "acc_nav"
    assert row["acc_nav_complete_positive"] is True
    assert row["has_adjusted_nav"] is False
    assert row["adjusted_nav_complete_positive"] is False
    assert row["production_allowed"] is False


def test_complete_adjusted_nav_preferred_over_acc_nav_but_not_production(tmp_path: Path) -> None:
    _write_nav(
        tmp_path / "nav" / "000004.csv",
        [
            {
                "date": "2026-01-01",
                "unit_nav": "1.00",
                "acc_nav": "1.00",
                "adjusted_nav": "1.00",
            },
            {
                "date": "2026-01-02",
                "unit_nav": "0.99",
                "acc_nav": "1.01",
                "adjusted_nav": "1.03",
            },
        ],
    )

    row = _row_by_code(_rows(tmp_path), "000004")

    assert row["nav_basis_used"] == "adjusted_nav"
    assert row["return_basis"] == "adjusted_nav_research_candidate"
    assert row["adjusted_nav_complete_positive"] is True
    assert row["production_allowed"] is False


@pytest.mark.parametrize(
    ("acc_values", "reason_fragment"),
    [
        (["1.00", ""], "acc_nav_incomplete_or_non_positive"),
        (["1.00", "0"], "acc_nav_incomplete_or_non_positive"),
        (["1.00", "-1.00"], "acc_nav_incomplete_or_non_positive"),
    ],
)
def test_partial_or_bad_acc_nav_falls_back_to_unit_nav(
    tmp_path: Path,
    acc_values: list[str],
    reason_fragment: str,
) -> None:
    _write_nav(
        tmp_path / "nav" / "000005.csv",
        [
            {"date": "2026-01-01", "unit_nav": "1.00", "acc_nav": acc_values[0]},
            {"date": "2026-01-02", "unit_nav": "1.01", "acc_nav": acc_values[1]},
        ],
    )

    row = _row_by_code(_rows(tmp_path), "000005")

    assert row["nav_basis_used"] == "unit_nav"
    assert row["return_basis"] == "unit_nav_unadjusted_research_only"
    assert row["acc_nav_complete_positive"] is False
    assert row["degraded"] is True
    assert reason_fragment in str(row["degraded_reason"])


def test_universe_only_missing_file_is_reported(tmp_path: Path) -> None:
    row = _row_by_code(
        _rows(
            tmp_path,
            universe_rows=[{"code": "000006", "name": "Missing Fund", "type": "qdii"}],
        ),
        "000006",
    )

    assert row["has_nav_file"] is False
    assert row["in_universe"] is True
    assert row["degraded"] is True
    assert row["degraded_reason"] == "missing_nav_file"
    assert row["production_allowed"] is False
    assert row["fund_name"] == "Missing Fund"


def test_manifest_file_and_universe_sources_are_reconciled(tmp_path: Path) -> None:
    _write_nav(
        tmp_path / "nav" / "000008.csv",
        [{"date": "2026-01-01", "unit_nav": "1.00"}],
    )
    _write_nav(
        tmp_path / "nav" / "000009.csv",
        [{"date": "2026-01-01", "unit_nav": "1.00"}],
    )
    _write_nav(
        tmp_path / "nav" / "000010.csv",
        [{"date": "2026-01-01", "unit_nav": "1.00"}],
    )

    rows = _rows(
        tmp_path,
        manifest_codes=["000007", "000008"],
        universe_rows=[{"code": "000009", "name": "Universe Fund", "type": "qdii"}],
    )
    by_code = {str(row["code"]): row for row in rows}

    assert set(by_code) == {"000007", "000008", "000009", "000010"}
    assert by_code["000007"]["source"] == "manifest"
    assert by_code["000007"]["in_manifest"] is True
    assert by_code["000007"]["has_nav_file"] is False
    assert by_code["000008"]["source"] == "manifest+nav_file"
    assert by_code["000008"]["in_manifest"] is True
    assert by_code["000008"]["has_nav_file"] is True
    assert by_code["000009"]["source"] == "nav_file+universe"
    assert by_code["000009"]["in_manifest"] is False
    assert by_code["000009"]["has_nav_file"] is True
    assert by_code["000009"]["in_universe"] is True
    assert by_code["000010"]["source"] == "nav_file"
    assert by_code["000010"]["in_manifest"] is False
    assert by_code["000010"]["has_nav_file"] is True
    assert by_code["000010"]["in_universe"] is False


def test_coverage_summary_buckets_unit_only_in_and_out_of_universe(tmp_path: Path) -> None:
    _write_nav(
        tmp_path / "nav" / "000013.csv",
        [{"date": "2026-01-01", "unit_nav": "1.00"}],
    )
    _write_nav(
        tmp_path / "nav" / "000014.csv",
        [{"date": "2026-01-01", "nav": "1.00"}],
    )
    _write_nav(
        tmp_path / "nav" / "000015.csv",
        [
            {"date": "2026-01-01", "unit_nav": "1.00", "acc_nav": "1.00"},
            {"date": "2026-01-02", "unit_nav": "0.99", "acc_nav": "1.02"},
        ],
    )
    _write_nav(
        tmp_path / "nav" / "000016.csv",
        [
            {"date": "2026-01-01", "unit_nav": "1.00", "adjusted_nav": "1.00"},
            {"date": "2026-01-02", "unit_nav": "0.99", "adjusted_nav": "1.02"},
        ],
    )

    rows = _rows(
        tmp_path,
        universe_rows=[
            {"code": "000013", "name": "Unit In Universe", "type": "qdii"},
            {"code": "000017", "name": "Missing In Universe", "type": "qdii"},
        ],
    )

    summary = coverage.build_coverage_summary(rows)

    assert summary["unit_only_in_universe"] == 1
    assert summary["unit_only_out_universe"] == 1
    assert summary["acc_nav_complete_codes"] == ["000015"]
    assert summary["adjusted_nav_complete_codes"] == ["000016"]
    assert summary["missing_in_universe"] == 1
    assert summary["missing_in_universe_codes"] == ["000017"]


def test_fund_names_json_used_when_universe_name_missing(tmp_path: Path) -> None:
    _write_nav(
        tmp_path / "nav" / "000010.csv",
        [{"date": "2026-01-01", "unit_nav": "1.00"}],
    )

    row = _row_by_code(_rows(tmp_path, fund_names={"000010": "Named Fund"}), "000010")

    assert row["fund_name"] == "Named Fund"


def test_cli_writes_json_to_stdout_only(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    manifest = tmp_path / "manifest.csv"
    nav_dir = tmp_path / "nav"
    universe = tmp_path / "universe.csv"
    names = tmp_path / "fund_names.json"
    nav_dir.mkdir()
    _write_manifest(manifest, [])
    _write_universe(universe, [])
    _write_names(names)
    _write_nav(
        nav_dir / "000011.csv",
        [{"date": "2026-01-01", "unit_nav": "1.00"}],
    )

    rc = coverage.main(
        [
            "--manifest",
            str(manifest),
            "--nav-dir",
            str(nav_dir),
            "--funds-universe",
            str(universe),
            "--fund-names",
            str(names),
            "--format",
            "json",
        ]
    )

    assert rc == 0
    output = capsys.readouterr().out
    parsed = json.loads(output)
    assert parsed[0]["code"] == "000011"
    assert not (tmp_path / "data").exists()
    assert not (tmp_path / "results").exists()


def test_cli_writes_csv_to_stdout_only(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    manifest = tmp_path / "manifest.csv"
    nav_dir = tmp_path / "nav"
    universe = tmp_path / "universe.csv"
    names = tmp_path / "fund_names.json"
    nav_dir.mkdir()
    _write_manifest(manifest, [])
    _write_universe(universe, [])
    _write_names(names)
    _write_nav(
        nav_dir / "000012.csv",
        [{"date": "2026-01-01", "unit_nav": "1.00"}],
    )

    rc = coverage.main(
        [
            "--manifest",
            str(manifest),
            "--nav-dir",
            str(nav_dir),
            "--funds-universe",
            str(universe),
            "--fund-names",
            str(names),
            "--format",
            "csv",
        ]
    )

    assert rc == 0
    output = capsys.readouterr().out
    assert output.splitlines()[0].startswith("code,source,rows,date_start,date_end")
    assert "000012" in output
    assert not (tmp_path / "data").exists()
    assert not (tmp_path / "results").exists()
