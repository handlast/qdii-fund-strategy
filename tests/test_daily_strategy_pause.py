import pandas as pd

from core.config import BacktestConfig
from strategies.daily_strategy import pause_dynamic_amounts


def _cfg(anti_smile_action: str = "min") -> BacktestConfig:
    return BacktestConfig(
        min_dynamic_amount=5.0,
        max_dynamic_amount=20.0,
        pause_threshold=40.0,
        pause_confirm_days=3,
        resume_threshold=50.0,
        normal_threshold=60.0,
        anti_smile_action=anti_smile_action,
    )


def _scores(values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2026-01-01", periods=len(values)))


def test_pause_requires_n_consecutive_low_scores_and_resets_after_interruption():
    plan = pause_dynamic_amounts(_scores([35.0, 35.0, 45.0, 35.0, 35.0, 35.0]), _cfg())

    assert plan["pause_state"].tolist() == [
        "最低额",
        "最低额",
        "最低额",
        "最低额",
        "最低额",
        "暂停",
    ]
    assert plan["amount"].tolist() == [5.0, 5.0, 5.0, 5.0, 5.0, 0.0]


def test_paused_state_waits_for_resume_threshold_then_resumes_on_boundary():
    plan = pause_dynamic_amounts(_scores([35.0, 35.0, 35.0, 49.0, 50.0]), _cfg())

    assert plan["pause_state"].tolist() == ["最低额", "最低额", "暂停", "暂停", "最低额"]
    assert plan["amount"].tolist() == [5.0, 5.0, 0.0, 0.0, 5.0]


def test_unpaused_score_below_normal_threshold_uses_min_dynamic_amount():
    plan = pause_dynamic_amounts(_scores([55.0]), _cfg())

    assert plan["pause_state"].tolist() == ["最低额"]
    assert plan["amount"].tolist() == [5.0]


def test_anti_smile_pause_action_sets_amount_to_zero_when_guard_active():
    scores = _scores([70.0])
    guard_active = pd.Series([True], index=scores.index)
    guard_reason = pd.Series(["guard active"], index=scores.index)

    plan = pause_dynamic_amounts(scores, _cfg(anti_smile_action="pause"), guard_active, guard_reason)

    assert plan["pause_state"].tolist() == ["防微笑暂停"]
    assert plan["amount"].tolist() == [0.0]
    assert plan["pause_reason"].tolist() == ["guard active"]


def test_anti_smile_min_action_uses_min_dynamic_amount_when_guard_active():
    scores = _scores([70.0])
    guard_active = pd.Series([True], index=scores.index)
    guard_reason = pd.Series(["guard active"], index=scores.index)

    plan = pause_dynamic_amounts(scores, _cfg(anti_smile_action="min"), guard_active, guard_reason)

    assert plan["pause_state"].tolist() == ["防微笑最低额"]
    assert plan["amount"].tolist() == [5.0]
    assert plan["pause_reason"].tolist() == ["guard active"]
