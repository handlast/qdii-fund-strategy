from __future__ import annotations

import json
from pathlib import Path
import math

import pandas as pd
import pytest

from core.config import BacktestConfig as DailyConfig, StrategySpec
from core.backtest.personal_research import (
    FeeSchedule,
    InputManifestMismatch,
    PersonalResearchContract,
    calculate_personal_research_returns,
)
from core.backtest.replay import (
    build_input_manifest,
    canonical_result_sha256,
    verify_input_manifest,
)
from strategies.daily_strategy import run_strategy


def _frame() -> pd.DataFrame:
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-02-01"]),
            "unit_nav": [1.0, 1.1, 1.2],
        }
    )
    frame.attrs["return_basis"] = "unit_nav_unadjusted_research_only"
    return frame


def test_personal_contract_uses_next_observation_and_31_day_deadline() -> None:
    result = calculate_personal_research_returns(
        _frame(),
        [100.0, 0.0, 0.0],
        fee_schedule=FeeSchedule(buy_rate=0.01, redemption_rate=0.02),
    )

    lot = result["lots"][0]
    assert lot["signal_date"] == "2024-01-01"
    assert lot["buy_date"] == "2024-01-02"
    assert lot["sell_date"] == "2024-02-01"
    assert lot["holding_period_days"] == 30
    assert lot["status"] == "closed"
    assert result["summary"]["net_return"] == pytest.approx(
        (100.0 / 1.1 * 1.2 * (1 - 0.02)) / (100.0 * 1.01) - 1
    )
    assert result["summary"]["net_twr"] == pytest.approx(result["summary"]["net_return"])
    assert result["summary"]["timing_assumption"] == "next_observation_assumption"


def test_personal_contract_blocks_net_without_fee_schedule() -> None:
    result = calculate_personal_research_returns(_frame(), [100.0, 0.0, 0.0])

    assert result["summary"]["gross_price_return"] == pytest.approx(1.2 / 1.1 - 1)
    assert result["summary"]["net_return"] is None
    assert result["summary"]["net_return_status"] == "blocked_missing_fee_schedule"
    assert result["summary"]["net_twr"] is None


def test_personal_contract_calculates_cash_flow_neutral_twr() -> None:
    frame = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=4, freq="D"),
            "unit_nav": [1.0, 1.1, 1.0, 1.0],
        }
    )
    frame.attrs["return_basis"] = "unit_nav_unadjusted_research_only"
    result = calculate_personal_research_returns(frame, [100.0, 100.0, 0.0, 0.0])

    assert result["summary"]["gross_price_return"] == pytest.approx(
        ((100.0 / 1.1) + 100.0) / 200.0 - 1.0
    )
    assert result["summary"]["gross_twr"] == pytest.approx(1.0 / 1.1 - 1.0)


def test_personal_contract_does_not_report_net_for_missing_sell_nav() -> None:
    frame = _frame().iloc[:2].copy()
    result = calculate_personal_research_returns(
        frame,
        [100.0, 0.0],
        fee_schedule=FeeSchedule(buy_rate=0.01, redemption_rate=0.02),
    )

    assert result["lots"][0]["status"] == "data_insufficient"
    assert result["summary"]["net_return"] is None
    assert result["summary"]["net_twr"] is None
    assert result["summary"]["net_return_status"] == "data_insufficient_missing_sell_nav"


def test_daily_strategy_personal_profile_executes_on_next_nav() -> None:
    frame = _frame()
    frame["score"] = [100.0, 100.0, 100.0]
    summary, daily = run_strategy(
        frame,
        StrategySpec(name="personal", mode="fixed", fixed_amount=100.0),
        DailyConfig(personal_research=True, cash_budget=101.0),
        fee_schedule=FeeSchedule(buy_rate=0.01, redemption_rate=0.02),
    )

    assert daily["amount"].tolist() == pytest.approx([0.0, 100.0, 0.0])
    assert daily["signal_amount"].tolist() == pytest.approx([100.0, 0.0, 0.0])
    assert summary["execution_nav_basis"] == "unit_nav"
    assert summary["net_return_status"] == "ok"


def test_daily_strategy_blocks_partial_fee_schedule_xirr() -> None:
    frame = _frame()
    frame["score"] = [100.0, 100.0, 100.0]
    summary, _ = run_strategy(
        frame,
        StrategySpec(name="personal", mode="fixed", fixed_amount=100.0),
        DailyConfig(personal_research=True),
        fee_schedule=FeeSchedule(buy_rate=0.01),
    )

    assert summary["net_return"] is None
    assert summary["net_return_status"] == "blocked_missing_fee_schedule"
    assert summary["net_XIRR"] is None
    assert math.isnan(summary["XIRR"])
    assert math.isnan(summary["gross_XIRR"])


@pytest.mark.parametrize(
    "mutator",
    [
        lambda frame: frame.assign(acc_nav=[1.0, 1.1, 1.2]),
        lambda frame: frame.assign(unit_nav=[1.0, float("nan"), 1.2]),
    ],
)
def test_personal_contract_rejects_mixed_or_invalid_nav(mutator) -> None:
    with pytest.raises(ValueError):
        PersonalResearchContract().validate_frame(mutator(_frame()))


def test_personal_contract_rejects_missing_nav_basis_metadata() -> None:
    frame = _frame()
    frame.attrs.clear()
    with pytest.raises(ValueError, match="basis metadata"):
        PersonalResearchContract().validate_frame(frame)


def test_manifest_detects_input_changes(tmp_path: Path) -> None:
    source = tmp_path / "nav.csv"
    source.write_text("date,unit_nav\n2024-01-01,1.0\n", encoding="utf-8")
    manifest = build_input_manifest(
        csv_paths=[source],
        fields=["date", "unit_nav"],
        nav_basis="unit_nav_unadjusted_research_only",
        config={"test_months": 1},
    )
    assert verify_input_manifest(manifest, manifest) is True

    source.write_text("date,unit_nav\n2024-01-01,2.0\n", encoding="utf-8")
    current = build_input_manifest(
        csv_paths=[source],
        fields=["date", "unit_nav"],
        nav_basis="unit_nav_unadjusted_research_only",
        config={"test_months": 1},
    )
    with pytest.raises(InputManifestMismatch, match="INPUT_MANIFEST_MISMATCH"):
        verify_input_manifest(manifest, current)

    tampered = dict(manifest)
    tampered["manifest_sha256"] = "0" * 64
    with pytest.raises(InputManifestMismatch, match="manifest hash is invalid"):
        verify_input_manifest(manifest, tampered)

    assert canonical_result_sha256({"b": 2, "a": 1}) == canonical_result_sha256(
        json.loads('{"a":1,"b":2}')
    )
