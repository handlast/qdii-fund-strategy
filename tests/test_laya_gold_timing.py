from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from scripts import laya_gold_timing as timing


def _report(
    report_id: str,
    date: str,
    improve: float,
    worsen: float,
    risk: float = 0.0,
) -> dict[str, object]:
    return {
        "report_id": report_id,
        "title": f"黄金周报 {report_id}",
        "published_at": date,
        "sw_name": "贵金属",
        "predicted": {
            "risk_true_probability": risk,
            "trend_probabilities": {
                "改善": improve,
                "持平": max(0.0, 1.0 - improve - worsen),
                "恶化": worsen,
            },
            "evidence_raw_score": 4.0,
        },
    }


def _prices(dates: list[str], gold: list[float], safe: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "gold_price": gold,
            "safe_price": safe,
            "lookback_report_count": 2,
            "risk_probability": 0.0,
            "timing_score": [9.0] * len(dates),
            "last_report_age_days": 1,
            "support": [True] * len(dates),
        },
        index=pd.DatetimeIndex(dates),
    )


def test_same_day_report_is_not_visible(tmp_path: Path) -> None:
    path = tmp_path / "prediction.jsonl"
    path.write_text(
        json.dumps(_report("same-day", "2024-01-05", 0.9, 0.0), ensure_ascii=False)
        + "\n",
        encoding="utf-8",
    )
    reports = timing.load_reports(path)
    prices = pd.DataFrame(
        {"gold_price": [10.0], "safe_price": [1.0]},
        index=pd.DatetimeIndex(["2024-01-05"]),
    )
    policy = timing.TimingPolicy(60, 1, 1.0, 0.0, True)
    frame = timing.build_signal_frame(reports, prices, policy)
    assert frame["lookback_report_count"].iloc[0] == 0
    assert not bool(frame["support"].iloc[0])


def test_friday_signal_executes_at_next_trading_day_close() -> None:
    dates = ["2024-01-05", "2024-01-08", "2024-01-09"]
    frame = _prices(dates, [10.0, 11.0, 12.0], [1.0, 1.0, 1.0])
    policy = timing.TimingPolicy(60, 1, 1.0, 0.0, True, max_gold_weight=0.15)
    ledger, trades, decisions = timing.run_policy(
        frame,
        policy,
        pd.Timestamp("2024-01-05"),
        pd.Timestamp("2024-01-09"),
    )
    assert decisions.iloc[0]["execution_date"] == pd.Timestamp("2024-01-08")
    assert decisions.iloc[0]["action"] == "BUY"
    assert trades.iloc[0]["entry_date"] == pd.Timestamp("2024-01-08")
    assert ledger.index[2] == pd.Timestamp("2024-01-09")


def test_amount_is_target_minus_current_and_take_profit_is_explicit() -> None:
    policy = timing.TimingPolicy(60, 1, 1.0, 0.0, True, max_gold_weight=0.15)
    bullish = _prices(["2024-01-05"], [10.0], [1.0])
    buy = timing.recommendation(bullish, policy, 10_000.0, 0.0)
    assert buy["action"] == "BUY"
    assert buy["amount"] == 1_500.0
    assert buy["buy_amount"] == 1_500.0
    assert buy["sell_amount"] == 0.0

    bearish = bullish.copy()
    bearish.loc[bearish.index[-1], "support"] = False
    sell = timing.recommendation(
        bearish,
        policy,
        10_000.0,
        1_650.0,
        current_gold_price=11.0,
        entry_price=10.0,
    )
    assert sell["action"] == "SELL"
    assert sell["amount"] == 1_650.0
    assert sell["buy_amount"] == 0.0
    assert sell["sell_amount"] == 1_650.0
    assert sell["reason"] == "take_profit"


def test_sell_proceeds_retain_safe_assets() -> None:
    dates = [
        "2024-01-05",
        "2024-01-08",
        "2024-01-09",
        "2024-01-12",
        "2024-01-15",
    ]
    frame = _prices(dates, [10.0] * 5, [1.0] * 5)
    frame.loc[pd.Timestamp("2024-01-12") :, "support"] = False
    policy = timing.TimingPolicy(60, 1, 1.0, 0.0, True, max_gold_weight=0.15)
    ledger, _, decisions = timing.run_policy(
        frame,
        policy,
        pd.Timestamp("2024-01-05"),
        pd.Timestamp("2024-01-15"),
    )
    assert decisions["action"].tolist() == ["BUY", "SELL"]
    sell = decisions.iloc[1]
    assert sell["safe_value_after"] > sell["safe_value_before"]
    assert abs(ledger["nav"].iloc[-1] - 10_000.0) < 3.0


def test_compound_objective_uses_log_growth() -> None:
    dates = pd.date_range("2024-01-01", periods=3)
    ledger = pd.DataFrame(
        {"nav": [100.0, 110.0, 99.0], "gold_weight": 1.0}, index=dates
    )
    result = timing.performance(ledger)
    expected = float(np.log1p(ledger["nav"].pct_change().dropna()).mean() * 252.0)
    assert result["annualized_log_growth"] == expected
    assert abs(result["total_return"] - (-0.01)) < 1e-12
