from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from core.candidate_t_strategy import (
    BudgetPolicy,
    CANDIDATE_STRATEGY_ID,
    CANDIDATE_V2_STRATEGY_ID,
    CANDIDATE_V3_STRATEGY_ID,
    CANDIDATE_V4_STRATEGY_ID,
    CANDIDATE_V5_STRATEGY_ID,
    CANDIDATE_V51_STRATEGY_ID,
    CANDIDATE_V41_STRATEGY_ID,
    CANDIDATE_V42_STRATEGY_ID,
    generate_candidate_signals,
    generate_candidate_v2_signals,
    generate_candidate_v3_signals,
    generate_candidate_v4_signals,
    generate_candidate_v5_signals,
    generate_candidate_v51_signals,
    generate_candidate_v41_signals,
    generate_candidate_v42_signals,
    run_candidate_t,
)
from core.pure_indicator import CORE_INDICATORS, compute_pure_indicators
from scripts.pure_indicator_t import run_pipeline


def _indicator_rows() -> pd.DataFrame:
    rows = []
    for i, values in enumerate(
        [
            # Trend + momentum: 2 + 1 = buy.
            (2.0, 1.0, 1.0, 0.5, 0.1, 0.2, 0.3, 50.0, 0.0),
            # Trend + negative momentum: -2 - 1 = sell.
            (1.0, 2.0, -0.5, 0.0, -0.1, -0.2, -0.3, 50.0, 0.0),
            # Mixed trend + oversold: enhancement alone is not an action.
            (1.0, 1.0, 0.1, 0.0, 0.1, 0.0, 0.0, 20.0, 0.0),
        ]
    ):
        ema12, ema26, macd, macd_signal, roc, mom20, mom60, rsi, z = values
        row = {
            "date": pd.Timestamp("2025-01-01") + pd.Timedelta(days=i),
            "unit_nav": 1.0 + i / 100,
            "baseline_ready": True,
        }
        row.update({column: 0.0 for column in CORE_INDICATORS})
        row.update(
            {
                "ema_12": ema12,
                "ema_26": ema26,
                "macd": macd,
                "macd_signal": macd_signal,
                "roc_12": roc,
                "momentum_20": mom20,
                "momentum_60": mom60,
                "rsi_14": rsi,
                "bollinger_z_20": z,
            }
        )
        rows.append(row)
    return pd.DataFrame(rows)


def test_candidate_rule_is_explainable_and_fixed() -> None:
    signals = generate_candidate_signals(_indicator_rows())
    assert signals["signal_score"].tolist() == [3, -3, 1]
    assert signals["action"].tolist() == ["buy", "sell", "hold"]
    assert signals["trend_state"].tolist() == ["bullish", "bearish", "mixed"]
    assert signals.attrs["strategy_id"] == CANDIDATE_STRATEGY_ID
    assert signals.attrs["strategy_rule"]["research_only"] is True


def test_candidate_respects_warmup_and_uses_no_future_values() -> None:
    dates = pd.date_range("2020-01-01", periods=320, freq="D")
    base = pd.DataFrame({"date": dates, "unit_nav": np.linspace(1.0, 1.8, len(dates))})
    changed = base.copy()
    changed.loc[300:, "unit_nav"] = np.linspace(8.0, 1.0, len(changed.loc[300:]))
    left = generate_candidate_signals(compute_pure_indicators(base))
    right = generate_candidate_signals(compute_pure_indicators(changed))
    assert left.loc[:250, "signal_status"].eq("warmup").all()
    assert left.loc[251, "signal_status"] == "ready"
    pd.testing.assert_frame_equal(
        left.loc[:299, ["signal_score", "action"]],
        right.loc[:299, ["signal_score", "action"]],
    )


def test_runner_reuses_strict_next_nav_execution_and_keeps_research_only() -> None:
    dates = pd.date_range("2020-01-01", periods=320, freq="D")
    nav = pd.DataFrame({"date": dates, "unit_nav": np.linspace(1.0, 1.8, len(dates))})
    result = run_candidate_t(nav, initial_cash=1_000.0, trade_fraction=1.0)
    assert result["strategy_id"] == CANDIDATE_STRATEGY_ID
    assert result["assumptions"]["execution_rule"] == "signal_date_then_first_real_nav_strictly_later"
    assert result["assumptions"]["research_only"] is True
    assert result["assumptions"]["gate_unlock"] is False
    executed = [trade for trade in result["ledger"] if trade["status"] == "executed"]
    assert all(pd.Timestamp(t["execution_date"]) > pd.Timestamp(t["signal_date"]) for t in executed)


def test_v2_additive_signals_and_budget_policy_are_explicit() -> None:
    indicators = _indicator_rows()
    indicators["volatility_20"] = [0.04, 0.16, 0.08]
    indicators["volatility_60"] = [0.08, 0.08, 0.08]
    policy = BudgetPolicy()
    signals = generate_candidate_v2_signals(indicators, budget_policy=policy)
    assert signals.attrs["strategy_id"] == CANDIDATE_V2_STRATEGY_ID
    assert signals["trade_fraction"].iloc[0] == 0.25
    assert signals["trade_fraction"].iloc[1] < 0.25
    assert signals["trade_fraction"].between(0.05, 0.25).all()
    assert signals.attrs["strategy_rule"]["budget_policy"]["research_only"] is True


def test_v2_runner_accepts_budget_policy_without_changing_execution_contract() -> None:
    dates = pd.date_range("2020-01-01", periods=320, freq="D")
    nav = pd.DataFrame({"date": dates, "unit_nav": np.linspace(1.0, 1.8, len(dates))})
    result = run_candidate_t(
        nav,
        strategy="v2",
        budget_policy=BudgetPolicy(),
        initial_cash=1_000.0,
    )
    assert result["strategy_id"] == CANDIDATE_V2_STRATEGY_ID
    assert result["assumptions"]["signal_budget_column"] == "trade_fraction"
    assert result["strategy_rule"]["budget_policy"]["max_buy_fraction"] == 0.25


def test_v3_only_buys_on_a_ready_dip_and_never_emits_sell() -> None:
    indicators = _indicator_rows().copy()
    indicators["baseline_ready"] = [False, True, True]
    indicators["drawdown_60"] = [-0.10, -0.05, -0.04]
    indicators["rsi_14"] = [20.0, 35.0, 50.0]
    indicators["bollinger_z_20"] = [0.0, 0.0, -2.0]

    signals = generate_candidate_v3_signals(indicators)

    assert signals["action"].tolist() == ["hold", "buy", "hold"]
    assert signals["signal_status"].tolist() == ["warmup", "ready", "ready"]
    assert signals["drawdown_60_trigger"].tolist() == [True, True, False]
    assert signals["oversold_trigger"].tolist() == [True, True, True]
    assert not signals["action"].eq("sell").any()
    assert signals["trade_fraction"].eq(0.25).all()
    assert signals.attrs["strategy_id"] == CANDIDATE_V3_STRATEGY_ID
    assert signals.attrs["strategy_rule"]["sell_rule"] == "never sell"


def test_v4_buys_low_after_reversal_and_sells_high_after_weakening() -> None:
    rows = []
    for i, (macd, macd_signal, drawdown, rsi) in enumerate(
        [
            (0.0, 1.0, -0.10, 30.0),
            (1.0, 0.0, -0.10, 30.0),
            (1.0, 0.0, -0.02, 50.0),
            (1.0, 0.0, -0.02, 70.0),
            (0.0, 1.0, -0.02, 70.0),
        ]
    ):
        row = {
            "date": pd.Timestamp("2025-01-01") + pd.Timedelta(days=i),
            "unit_nav": 1.0 + i / 100,
            "baseline_ready": True,
        }
        row.update({column: 0.0 for column in CORE_INDICATORS})
        row.update(
            {
                "macd": macd,
                "macd_signal": macd_signal,
                "drawdown_60": drawdown,
                "rsi_14": rsi,
                "bollinger_z_20": 0.0,
                "volatility_20": 0.0,
                "volatility_60": 0.0,
            }
        )
        rows.append(row)
    indicators = pd.DataFrame(rows)

    signals = generate_candidate_v4_signals(indicators)

    assert signals["action"].tolist() == ["hold", "buy", "hold", "hold", "sell"]
    assert signals["signal_score"].tolist() == [0, 1, 0, 0, -1]
    assert signals["trade_fraction"].eq(0.25).all()
    assert signals.attrs["strategy_id"] == CANDIDATE_V4_STRATEGY_ID
    assert signals.attrs["strategy_rule"]["sell_rule"] == "sell full position on exit trigger"

    changed = indicators.copy()
    changed.loc[4, "macd"] = 100.0
    changed_signals = generate_candidate_v4_signals(changed)
    pd.testing.assert_frame_equal(
        signals.loc[:3, ["signal_score", "action"]],
        changed_signals.loc[:3, ["signal_score", "action"]],
    )


def test_v5_combines_v4_entry_and_blocks_averaging_down() -> None:
    rows = []
    for i, (macd, macd_signal, drawdown, rsi, price) in enumerate(
        [
            (0.0, 1.0, -0.10, 30.0, 1.00),
            (1.0, 0.0, -0.10, 30.0, 1.01),
            (0.0, 1.0, -0.10, 30.0, 1.00),
            (1.0, 0.0, -0.10, 30.0, 1.02),
            (1.0, 0.0, -0.02, 70.0, 1.03),
            (0.0, 1.0, -0.02, 70.0, 1.02),
        ]
    ):
        row = {
            "date": pd.Timestamp("2025-01-01") + pd.Timedelta(days=i),
            "unit_nav": price,
            "baseline_ready": True,
        }
        row.update({column: 0.0 for column in CORE_INDICATORS})
        row.update(
            {
                "macd": macd,
                "macd_signal": macd_signal,
                "drawdown_60": drawdown,
                "rsi_14": rsi,
                "bollinger_z_20": 0.0,
                "volatility_20": 0.0,
                "volatility_60": 0.0,
            }
        )
        rows.append(row)

    signals = generate_candidate_v5_signals(pd.DataFrame(rows))

    assert signals["action"].tolist() == ["hold", "buy", "hold", "hold", "hold", "sell"]
    assert bool(signals.loc[3, "entry_candidate"])
    assert signals.loc[3, "action"] == "hold"
    assert signals.attrs["strategy_id"] == CANDIDATE_V5_STRATEGY_ID
    assert signals.attrs["strategy_rule"]["anti_smile_curve_guard"]["no_averaging_down"]


def test_v5_protective_exit_starts_reentry_cooldown() -> None:
    rows = []
    for i, (macd, macd_signal, drawdown, rsi, price) in enumerate(
        [
            (0.0, 1.0, -0.10, 30.0, 1.00),
            (1.0, 0.0, -0.10, 30.0, 1.01),
            (1.0, 0.0, -0.21, 50.0, 0.90),
            (0.0, 1.0, -0.21, 30.0, 0.91),
        ]
    ):
        row = {
            "date": pd.Timestamp("2025-01-01") + pd.Timedelta(days=i),
            "unit_nav": price,
            "baseline_ready": True,
        }
        row.update({column: 0.0 for column in CORE_INDICATORS})
        row.update(
            {
                "macd": macd,
                "macd_signal": macd_signal,
                "drawdown_60": drawdown,
                "rsi_14": rsi,
                "bollinger_z_20": 0.0,
                "volatility_20": 0.0,
                "volatility_60": 0.0,
            }
        )
        rows.append(row)

    signals = generate_candidate_v5_signals(pd.DataFrame(rows))

    assert signals["action"].tolist() == ["hold", "buy", "sell", "hold"]
    assert bool(signals.loc[2, "anti_smile_protective_exit"])
    assert signals.loc[2, "cooldown_observations_remaining"] == 5
    assert signals.loc[3, "signal_status"] == "cooldown"


def test_v51_adds_strong_trend_entry_and_dynamic_budget() -> None:
    indicators = _indicator_rows().copy()
    indicators["drawdown_60"] = -0.02
    indicators["volatility_20"] = 0.0
    indicators["volatility_60"] = 0.0

    signals = generate_candidate_v51_signals(indicators)

    assert signals.loc[0, "action"] == "buy"
    assert bool(signals.loc[0, "strong_trend_entry_candidate"])
    assert signals.loc[0, "trade_fraction"] == 0.75
    assert signals.attrs["strategy_id"] == CANDIDATE_V51_STRATEGY_ID
    assert signals.attrs["strategy_rule"]["parent_strategy_id"] == CANDIDATE_V5_STRATEGY_ID


def test_v5_runner_keeps_strict_next_nav_execution() -> None:
    dates = pd.date_range("2020-01-01", periods=320, freq="D")
    nav = pd.DataFrame({"date": dates, "unit_nav": np.linspace(1.0, 1.8, len(dates))})

    result = run_candidate_t(nav, strategy="v5", initial_cash=1_000.0)

    assert result["strategy_id"] == CANDIDATE_V5_STRATEGY_ID
    assert result["strategy_rule"]["anti_smile_curve_guard"]["protective_drawdown"] == (
        "drawdown_60 <= -0.20"
    )
    assert result["assumptions"]["research_only"] is True
    assert result["assumptions"]["gate_unlock"] is False
    executed = [trade for trade in result["ledger"] if trade["status"] == "executed"]
    assert all(
        pd.Timestamp(trade["execution_date"]) > pd.Timestamp(trade["signal_date"])
        for trade in executed
    )


def test_v51_runner_keeps_strict_next_nav_execution() -> None:
    dates = pd.date_range("2020-01-01", periods=320, freq="D")
    nav = pd.DataFrame({"date": dates, "unit_nav": np.linspace(1.0, 1.8, len(dates))})

    result = run_candidate_t(nav, strategy="v5.1", initial_cash=1_000.0)

    assert result["strategy_id"] == CANDIDATE_V51_STRATEGY_ID
    assert result["strategy_rule"]["buy_budget"]["strong_trend_fraction"] == 0.75
    assert result["assumptions"]["research_only"] is True
    executed = [trade for trade in result["ledger"] if trade["status"] == "executed"]
    assert all(
        pd.Timestamp(trade["execution_date"]) > pd.Timestamp(trade["signal_date"])
        for trade in executed
    )


def test_v4_runner_uses_strict_next_nav_execution() -> None:
    dates = pd.date_range("2020-01-01", periods=320, freq="D")
    nav = pd.DataFrame({"date": dates, "unit_nav": np.linspace(1.0, 1.8, len(dates))})
    result = run_candidate_t(nav, strategy="v4", initial_cash=1_000.0)

    assert result["strategy_id"] == CANDIDATE_V4_STRATEGY_ID
    assert result["strategy_rule"]["entry"]["drawdown_60"] == "drawdown_60 <= -0.05"
    assert result["assumptions"]["execution_rule"] == "signal_date_then_first_real_nav_strictly_later"
    assert result["assumptions"]["research_only"] is True
    assert result["assumptions"]["gate_unlock"] is False


def test_v41_enters_on_improving_histogram_and_waits_for_stronger_exit() -> None:
    rows = []
    for i, (histogram, drawdown, rsi) in enumerate(
        [
            (-1.0, -0.10, 30.0),
            (-0.5, -0.10, 30.0),
            (-0.4, -0.02, 50.0),
            (-0.3, -0.02, 72.0),
            (-0.4, -0.02, 72.0),
            (-0.5, -0.02, 72.0),
        ]
    ):
        row = {
            "date": pd.Timestamp("2025-01-01") + pd.Timedelta(days=i),
            "unit_nav": 1.0 + i / 100,
            "baseline_ready": True,
        }
        row.update({column: 0.0 for column in CORE_INDICATORS})
        row.update(
            {
                "macd": histogram,
                "macd_signal": 0.0,
                "drawdown_60": drawdown,
                "rsi_14": rsi,
                "bollinger_z_20": 0.0,
            }
        )
        rows.append(row)
    indicators = pd.DataFrame(rows)

    signals = generate_candidate_v41_signals(indicators)

    assert signals["action"].tolist() == ["hold", "buy", "hold", "hold", "hold", "sell"]
    assert signals["trade_fraction"].eq(0.50).all()
    assert signals.attrs["strategy_id"] == CANDIDATE_V41_STRATEGY_ID
    assert signals.attrs["strategy_rule"]["entry"]["early_reversal_confirmation"]
    assert signals.attrs["strategy_rule"]["exit"]["overbought"] == (
        "rsi_14 >= 70 or bollinger_z_20 >= 1.5"
    )


def test_v41_runner_keeps_strict_next_nav_execution() -> None:
    dates = pd.date_range("2020-01-01", periods=320, freq="D")
    nav = pd.DataFrame({"date": dates, "unit_nav": np.linspace(1.0, 1.8, len(dates))})
    result = run_candidate_t(nav, strategy="v4.1", initial_cash=1_000.0)

    assert result["strategy_id"] == CANDIDATE_V41_STRATEGY_ID
    assert result["strategy_rule"]["buy_budget"] == "50% of remaining cash per trigger"
    assert result["assumptions"]["execution_rule"] == "signal_date_then_first_real_nav_strictly_later"


def test_v42_trades_only_after_confirmed_valley_and_peak() -> None:
    prices = [
        1.20,
        1.15,
        1.12,
        1.10,
        1.08,
        1.06,
        1.04,
        1.03,
        1.02,
        1.00,
        1.02,
        1.04,
        1.06,
        1.08,
        1.10,
        1.12,
        1.13,
        1.14,
        1.15,
        1.16,
        1.18,
        1.15,
        1.12,
        1.10,
    ]
    rows = []
    for i, price in enumerate(prices):
        row = {
            "date": pd.Timestamp("2025-01-01") + pd.Timedelta(days=i),
            "unit_nav": price,
            "baseline_ready": True,
        }
        row.update({column: 0.0 for column in CORE_INDICATORS})
        row.update(
            {
                "drawdown_60": -0.10 if i == 9 else -0.02,
                "rsi_14": 30.0 if i == 9 else 75.0 if i == 20 else 50.0,
                "bollinger_z_20": 0.0,
            }
        )
        rows.append(row)
    indicators = pd.DataFrame(rows)

    signals = generate_candidate_v42_signals(indicators)

    assert signals[signals["action"] == "buy"].index.tolist() == [12]
    assert signals[signals["action"] == "sell"].index.tolist() == [23]
    assert signals["action"].eq("hold").sum() == len(prices) - 2
    assert signals["trade_fraction"].eq(1.0).all()
    assert signals.loc[12, "confirmed_valley"]
    assert signals.loc[23, "confirmed_peak"]
    assert signals.attrs["strategy_id"] == CANDIDATE_V42_STRATEGY_ID
    assert signals.attrs["strategy_rule"]["confirmation"]["confirmation_delay"] == (
        "three subsequent real NAV observations"
    )


def test_v42_runner_keeps_strict_next_nav_execution() -> None:
    dates = pd.date_range("2020-01-01", periods=320, freq="D")
    nav = pd.DataFrame({"date": dates, "unit_nav": np.linspace(1.0, 1.8, len(dates))})
    result = run_candidate_t(nav, strategy="v4.2", initial_cash=1_000.0)

    assert result["strategy_id"] == CANDIDATE_V42_STRATEGY_ID
    assert result["strategy_rule"]["buy_budget"] == "100% of remaining cash per confirmed valley"
    assert result["assumptions"]["execution_rule"] == "signal_date_then_first_real_nav_strictly_later"


def test_pipeline_rejects_v1_budget_before_creating_output(tmp_path) -> None:
    output_root = tmp_path / "research"
    with pytest.raises(ValueError, match="only supported by strategy='v2'"):
        run_pipeline(
            ["000001"],
            output_root=output_root,
            run_id="invalid",
            input_dir=tmp_path / "input",
            strategy="v1",
            budget_policy=BudgetPolicy(),
        )
    assert not output_root.exists()
