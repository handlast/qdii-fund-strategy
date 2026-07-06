from __future__ import annotations

import csv
import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from scripts.check_portfolio_baseline import BaselineValidationError, check_fixture


FIXTURE_DIR = Path(__file__).parent / "fixtures" / "portfolio_validation"


def _copy_fixture(tmp_path: Path) -> Path:
    dst = tmp_path / "portfolio_validation"
    shutil.copytree(FIXTURE_DIR, dst)
    return dst


def _mutate_expected(path: Path, field: str, value: str) -> None:
    expected_path = path / "expected_daily_nav.csv"
    with expected_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
        fieldnames = list(rows[0])
    rows[0][field] = value
    with expected_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _load_manifest(path: Path) -> dict:
    return json.loads((path / "manifest.json").read_text(encoding="utf-8"))


def _write_manifest(path: Path, manifest: dict) -> None:
    (path / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def test_portfolio_baseline_fixture_passes() -> None:
    rows = check_fixture(FIXTURE_DIR)

    assert rows[-1]["portfolio_value"] == Decimal("1004.84")
    assert rows[-1]["daily_return"] == Decimal("-0.014708")


def test_bad_expected_portfolio_value_fails(tmp_path: Path) -> None:
    fixture = _copy_fixture(tmp_path)
    _mutate_expected(fixture, "portfolio_value", "1.00")

    with pytest.raises(BaselineValidationError, match="portfolio_value"):
        check_fixture(fixture)


@pytest.mark.parametrize("field", ["n_trades", "daily_return"])
def test_bad_expected_trade_count_or_daily_return_fails(tmp_path: Path, field: str) -> None:
    fixture = _copy_fixture(tmp_path)
    _mutate_expected(fixture, field, "99")

    with pytest.raises(BaselineValidationError, match=field):
        check_fixture(fixture)


@pytest.mark.parametrize(
    "mutate,match",
    [
        (lambda manifest: manifest.pop("return_basis"), "return_basis"),
        (lambda manifest: manifest.update({"return_basis": "adjusted_nav"}), "return_basis"),
        (lambda manifest: manifest.pop("production_allowed"), "production_allowed"),
        (lambda manifest: manifest.update({"production_allowed": True}), "production_allowed"),
    ],
)
def test_manifest_return_basis_and_production_boundary_are_required(tmp_path: Path, mutate, match: str) -> None:
    fixture = _copy_fixture(tmp_path)
    manifest = _load_manifest(fixture)
    mutate(manifest)
    _write_manifest(fixture, manifest)

    with pytest.raises(BaselineValidationError, match=match):
        check_fixture(fixture)
