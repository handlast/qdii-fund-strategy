import pandas as pd
import pytest

from scripts.fund_dca_research import assess, replay


def test_replay_gross_budget_and_lot_redemption():
    dates = pd.DatetimeIndex(["2025-01-06", "2025-01-13", "2025-01-17"])
    nav = pd.Series([10.0, 8.0, 12.0], index=dates)
    result = replay(
        nav,
        dates[:2],
        dates[-1],
        101,
        {
            "purchase": 0.01,
            "redemption": [[0, 0.015], [7, 0.005]],
        },
    )
    assert result["invested"] == 202
    assert result["purchase_fees"] == pytest.approx(2)
    assert result["redemption_fees"] == pytest.approx(2.85)
    assert result["proceeds"] == pytest.approx(267.15)


def test_shared_windows_and_missing_comparison_data(tmp_path):
    dates = pd.bdate_range("2023-01-02", "2026-01-02")
    for code, daily_rate in (("000001", 0.0002), ("000002", 0.0004)):
        prices = (1 + daily_rate) ** pd.RangeIndex(len(dates))
        frame = pd.DataFrame({"date": dates, "unit_nav": prices, "acc_nav": prices})
        frame.to_csv(tmp_path / f"{code}.csv", index=False)
    fee = {"purchase": 0, "redemption": [[0, 0]], "source": "fixture"}
    config = {
        "reference": "000001",
        "peer_group": "fixture",
        "weekly_amount": 10,
        "max_drawdown": 0.3,
        "funds": {code: {"name": code, "fees": fee} for code in ("000001", "000002")},
    }
    first = assess(config, dates[-1], tmp_path)
    assert first["ranking"] == ["000002"]
    assert first["funds"]["000002"]["windows"]["104"]["excess_p25"] > 0
    assert (
        first["funds"]["000001"]["windows"]["104"]["count"]
        == (first["funds"]["000002"]["windows"]["104"]["count"])
    )
    frame.loc[100, "acc_nav"] += 0.02
    frame.to_csv(tmp_path / "000002.csv", index=False)
    second = assess(config, dates[-1], tmp_path)
    assert second["ranking"] == []
    assert second["funds"]["000002"]["reasons"] == [
        "REQUIRES_DISTRIBUTION_OR_EVENT_RECONCILIATION"
    ]
    (tmp_path / "000001.csv").unlink()
    third = assess(config, dates[-1], tmp_path)
    assert third["failure_count"] == 1 and third["ranking"] == []
    frame["acc_nav"] = frame["unit_nav"]
    frame.loc[100, "date"] = pd.NaT
    frame.to_csv(tmp_path / "000002.csv", index=False)
    fourth = assess(config, dates[-1], tmp_path)
    assert fourth["failures"]["000002"] == "missing NAV observation date"
    assert fourth["failure_count"] == 2 and fourth["ranking"] == []
