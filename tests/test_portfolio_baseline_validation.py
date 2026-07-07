from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from scripts.check_portfolio_baseline import (
    BaselineValidationError,
    check_all_fixtures,
    check_fixture,
    discover_fixture_dirs,
)


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = Path(__file__).parent / "fixtures" / "portfolio_validation"
UNIT_NAV_MARKER = "unit_nav_unadjusted_research_only"


def _copy_fixture_tree(tmp_path: Path) -> Path:
    dst = tmp_path / "portfolio_validation"
    shutil.copytree(FIXTURE_DIR, dst)
    return dst


def _copy_scenario(tmp_path: Path, name: str) -> Path:
    dst = tmp_path / name
    shutil.copytree(FIXTURE_DIR / name, dst)
    return dst


def _mutate_expected(path: Path, field: str, value: str) -> None:
    expected_path = path / "expected_daily_nav.csv"
    with expected_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
        fieldnames = list(rows[0])
    rows[0][field] = value
    with expected_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _mutate_trade(path: Path, field: str, value: str) -> None:
    trades_path = path / "trades.csv"
    with trades_path.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
        fieldnames = list(rows[0])
    rows[0][field] = value
    with trades_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _load_manifest(path: Path) -> dict:
    return json.loads((path / "manifest.json").read_text(encoding="utf-8"))


def _write_manifest(path: Path, manifest: dict) -> None:
    (path / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def _by_date(rows: list[dict]) -> dict[str, dict]:
    return {row["date"]: row for row in rows}


def test_checker_discovers_legacy_root_and_scenario_subdirectories() -> None:
    fixture_dirs = discover_fixture_dirs(FIXTURE_DIR)
    scenario_names = {path.name for path in fixture_dirs if path != FIXTURE_DIR}

    assert fixture_dirs[0] == FIXTURE_DIR
    assert {
        "immediate_confirm_baseline",
        "settlement_lag_baseline",
        "business_day_settlement_baseline",
        "short_redemption_fee_baseline",
        "nav_basis_marker_baseline",
    }.issubset(scenario_names)


def test_legacy_root_fixture_still_passes() -> None:
    rows = check_fixture(FIXTURE_DIR)

    assert rows[-1]["portfolio_value"] == Decimal("1004.84")
    assert rows[-1]["total_value"] == Decimal("1004.84")
    assert rows[-1]["daily_return"] == Decimal("-0.014708")


def test_all_valid_portfolio_fixtures_pass() -> None:
    results = check_all_fixtures(FIXTURE_DIR)

    assert "legacy_root" in results
    assert "settlement_lag_baseline" in results
    assert results["nav_basis_marker_baseline"][-1]["nav_basis_used"] == UNIT_NAV_MARKER


def test_bad_expected_total_value_fails(tmp_path: Path) -> None:
    fixture = _copy_scenario(tmp_path, "immediate_confirm_baseline")
    _mutate_expected(fixture, "total_value", "1.00")

    with pytest.raises(BaselineValidationError, match="total_value"):
        check_fixture(fixture)


@pytest.mark.parametrize("field", ["n_trades", "daily_return"])
def test_bad_expected_trade_count_or_daily_return_fails(tmp_path: Path, field: str) -> None:
    fixture = _copy_scenario(tmp_path, "immediate_confirm_baseline")
    _mutate_expected(fixture, field, "99")

    with pytest.raises(BaselineValidationError, match=field):
        check_fixture(fixture)


def test_expected_fee_attribution_sum_mismatch_fails_clearly(tmp_path: Path) -> None:
    fixture = _copy_scenario(tmp_path, "immediate_confirm_baseline")
    _mutate_expected(fixture, "fees", "1.00")
    _mutate_expected(fixture, "subscribe_fee", "0.00")
    _mutate_expected(fixture, "redeem_fee", "0.00")
    _mutate_expected(fixture, "short_redemption_fee", "0.00")

    with pytest.raises(BaselineValidationError) as excinfo:
        check_fixture(fixture)

    message = str(excinfo.value)
    assert "immediate_confirm_baseline" in message
    assert "2026-02-02" in message
    for keyword in (
        "fees",
        "subscribe_fee",
        "redeem_fee",
        "short_redemption_fee",
        "attribution_sum",
    ):
        assert keyword in message


def test_new_scenario_positive_fee_requires_fee_type(tmp_path: Path) -> None:
    fixture = _copy_scenario(tmp_path, "immediate_confirm_baseline")
    _mutate_trade(fixture, "fee_type", "")

    with pytest.raises(BaselineValidationError, match="fee_type"):
        check_fixture(fixture)


def test_scenario_subdirectory_without_manifest_fails_clearly(tmp_path: Path) -> None:
    fixture_root = _copy_fixture_tree(tmp_path)
    (fixture_root / "missing_manifest_scenario").mkdir()

    with pytest.raises(BaselineValidationError, match="missing manifest.json"):
        check_all_fixtures(fixture_root)


def test_production_allowed_true_fixture_fails(tmp_path: Path) -> None:
    fixture = _copy_scenario(tmp_path, "immediate_confirm_baseline")
    manifest = _load_manifest(fixture)
    manifest["production_allowed"] = True
    _write_manifest(fixture, manifest)

    with pytest.raises(BaselineValidationError, match="production_allowed"):
        check_fixture(fixture)


@pytest.mark.parametrize("field", ["return_basis", "nav_basis_used"])
def test_new_scenario_requires_return_and_nav_basis_markers(tmp_path: Path, field: str) -> None:
    fixture = _copy_scenario(tmp_path, "nav_basis_marker_baseline")
    manifest = _load_manifest(fixture)
    manifest.pop(field)
    _write_manifest(fixture, manifest)

    with pytest.raises(BaselineValidationError, match=field):
        check_fixture(fixture)


def test_pending_redemption_receivable_affects_total_value_not_cash() -> None:
    rows = _by_date(check_fixture(FIXTURE_DIR / "settlement_lag_baseline"))
    sell_day = rows["2026-03-05"]

    assert sell_day["cash"] == Decimal("899.90")
    assert sell_day["pending_redemption_receivable"] == Decimal("51.95")
    assert sell_day["total_value"] == Decimal("1029.85")


def test_pending_subscription_excluded_before_confirmation() -> None:
    rows = _by_date(check_fixture(FIXTURE_DIR / "settlement_lag_baseline"))
    pending_day = rows["2026-03-03"]

    assert pending_day["confirmed_position_value"] == Decimal("0.00")
    assert pending_day["pending_subscription_amount"] == Decimal("100.00")
    assert pending_day["total_value"] == Decimal("899.90")
    assert pending_day["n_positions"] == 0


def test_short_redemption_fee_attribution_is_checked() -> None:
    rows = _by_date(check_fixture(FIXTURE_DIR / "short_redemption_fee_baseline"))
    sell_day = rows["2026-05-06"]

    assert sell_day["fees"] == Decimal("0.55")
    assert sell_day["redeem_fee"] == Decimal("0.00")
    assert sell_day["short_redemption_fee"] == Decimal("0.55")
    assert sell_day["total_value"] == Decimal("1009.35")


def test_nav_basis_marker_uses_unit_nav_not_adjusted_nav() -> None:
    rows = _by_date(check_fixture(FIXTURE_DIR / "nav_basis_marker_baseline"))

    assert rows["2026-06-01"]["confirmed_position_value"] == Decimal("100.00")
    assert rows["2026-06-01"]["nav_basis_used"] == UNIT_NAV_MARKER
    assert rows["2026-06-02"]["total_value"] == Decimal("1009.90")


@pytest.mark.parametrize("field", ["return_basis", "nav_basis_used"])
def test_qdii_nav_basis_marker_rejects_adjusted_claim_when_only_unit_nav(
    tmp_path: Path,
    field: str,
) -> None:
    fixture = _copy_scenario(tmp_path, "nav_basis_marker_baseline")
    manifest = _load_manifest(fixture)
    manifest[field] = "adjusted_nav"
    _write_manifest(fixture, manifest)

    with pytest.raises(BaselineValidationError, match=field):
        check_fixture(fixture)


def test_check_command_passes_all_valid_fixtures() -> None:
    result = subprocess.run(
        [sys.executable, "scripts\\check_portfolio_baseline.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
