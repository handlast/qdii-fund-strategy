from __future__ import annotations

from types import SimpleNamespace

import pandas as pd

from core.candidate_t_strategy import CANDIDATE_V51_STRATEGY_ID
import scripts.research_signal_hold_factor_matrix as matrix
from scripts.research_signal_hold_factor_matrix import (
    _build_factor_signals,
    apply_factor_confirmation,
)


def _signals() -> pd.DataFrame:
    dates = pd.date_range("2026-01-01", periods=5, freq="D")
    return pd.DataFrame(
        {
            "date": dates,
            "unit_nav": [1.0, 1.01, 1.02, 1.01, 1.0],
            "baseline_ready": [True] * 5,
            "entry_candidate": [True, False, False, False, False],
            "strong_trend_entry_candidate": [True, False, False, False, False],
            "rebound_entry_candidate": [False] * 5,
            "ensemble_exit_trigger": [False, False, True, False, False],
            "anti_smile_protective_exit": [False] * 5,
            "trade_fraction": [0.75] * 5,
            "signal_score": [3, 0, -3, 0, 0],
            "action": ["buy", "hold", "sell", "hold", "hold"],
        }
    )


def test_factor_rejected_entry_does_not_create_hidden_position() -> None:
    signals = _signals()
    scores = {
        "2026-01-01": 50.0,
        "2026-01-03": 20.0,
    }
    filtered = apply_factor_confirmation(signals, scores)

    assert filtered.loc[0, "action"] == "hold"
    assert filtered.loc[0, "factor_entry_decision"] == "factor_entry_not_confirmed"
    assert not filtered["action"].eq("sell").any()


def test_factor_confirmed_entry_stays_until_technical_exit() -> None:
    signals = _signals()
    scores = {
        "2026-01-01": 20.0,
        "2026-01-03": 20.0,
    }
    filtered = apply_factor_confirmation(signals, scores, all_in=True)

    assert filtered.loc[0, "action"] == "buy"
    assert filtered.loc[0, "trade_fraction"] == 1.0
    assert filtered.loc[2, "action"] == "sell"
    assert filtered.loc[2, "factor_exit_decision"] == "technical_exit_pass"


def test_protective_exit_bypasses_factor_when_exit_confirmation_enabled() -> None:
    signals = _signals()
    signals.loc[2, "anti_smile_protective_exit"] = True
    scores = {"2026-01-01": 20.0, "2026-01-03": 20.0}

    filtered = apply_factor_confirmation(
        signals,
        scores,
        confirm_exits=True,
        all_in=True,
    )

    assert filtered.loc[2, "action"] == "sell"
    assert filtered.loc[2, "factor_exit_decision"] == "technical_exit_pass"
    assert filtered.attrs["factor_confirmation"]["protective_exit_bypasses_factor"] is True


def test_factor_confirmation_preserves_candidate_strategy_metadata() -> None:
    signals = _signals()
    signals.attrs["strategy_id"] = CANDIDATE_V51_STRATEGY_ID
    filtered = apply_factor_confirmation(
        signals,
        {"F": {"2026-01-01": 20.0}},
    )

    assert filtered.attrs["strategy_id"] == CANDIDATE_V51_STRATEGY_ID


def test_factor_scoring_uses_each_fund_candidate_dates(monkeypatch) -> None:
    calls: list[tuple[str, list[str]]] = []

    monkeypatch.setattr(
        matrix,
        "build_training_observations",
        lambda *args, **kwargs: pd.DataFrame(),
    )
    monkeypatch.setattr(
        matrix,
        "fit_factor_model",
        lambda *args, **kwargs: SimpleNamespace(
            model_id="test-model",
            stats=(),
            weights={},
            train_start="2025-01-01",
            train_end_exclusive="2026-01-01",
        ),
    )

    def fake_scores(nav_data, signal_dates, model, **kwargs):
        code = next(iter(nav_data))
        dates = list(signal_dates)
        calls.append((code, dates))
        return {code: {date: 20.0 for date in dates}}

    monkeypatch.setattr(matrix, "build_factor_t_scores", fake_scores)

    first = _signals()
    second = _signals()
    second["entry_candidate"] = [False, False, False, True, False]
    second["ensemble_exit_trigger"] = [False, False, False, False, True]
    nav = pd.Series(
        [1.0, 1.01, 1.02, 1.01, 1.0],
        index=pd.date_range("2026-01-01", periods=5, freq="D"),
    )

    _build_factor_signals(
        nav_series={"A": nav, "B": nav},
        prepared_by_code={
            "A": {"v51_signals": first},
            "B": {"v51_signals": second},
        },
        window={
            "train_start": "2025-01-01",
            "eval_start": "2026-01-01",
            "eval_end": "2026-01-05",
        },
        train_step_days=252,
        factor_buy_max=35.0,
        factor_sell_min=65.0,
    )

    assert calls == [
        ("A", ["2026-01-01", "2026-01-03"]),
        ("B", ["2026-01-04", "2026-01-05"]),
    ]
