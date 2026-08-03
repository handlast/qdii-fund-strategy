from __future__ import annotations

import pandas as pd
import pytest

import core.db
import strategies.daily_strategy as daily_strategy
from core.config import BacktestConfig, SCORE_COMPONENTS
from core.scoring import compute_score


def _neutral_component_frame(dates: pd.DatetimeIndex) -> pd.DataFrame:
    out = pd.DataFrame({"date": dates})
    for component in SCORE_COMPONENTS:
        out[component] = 50.0
    return out


def test_compute_score_resonance_score_weight_moves_normal_regime_score() -> None:
    indicators = _neutral_component_frame(pd.date_range("2026-01-01", periods=3))
    indicators["resonance_score"] = [0.0, 50.0, 100.0]

    out = compute_score(indicators)

    assert out["score_regime"].tolist() == ["normal", "normal", "normal"]
    assert out["score"].tolist() == pytest.approx([48.0, 50.0, 52.0])
    assert out["score_weight_resonance"].tolist() == pytest.approx([0.04, 0.04, 0.04])


def test_prepare_scored_for_config_missing_resonance_score_is_neutral(monkeypatch: pytest.MonkeyPatch) -> None:
    dates = pd.date_range("2026-01-01", periods=3)

    def fake_compute_indicators(*_args: object, **_kwargs: object) -> pd.DataFrame:
        return pd.DataFrame({"date": dates})

    monkeypatch.setattr(daily_strategy, "compute_indicators", fake_compute_indicators)

    cfg = BacktestConfig(signal_lag_days=1, fund_nav_signal_lag_days=1)
    out = daily_strategy.prepare_scored_for_config(pd.DataFrame(), cfg)

    assert out["resonance_score"].tolist() == pytest.approx([50.0, 50.0, 50.0])
    assert out["score"].tolist() == pytest.approx([50.0, 50.0, 50.0])


def test_prepare_scored_for_config_merges_daily_factor_resonance_and_lags_execution_score(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dates = pd.date_range("2026-01-01", periods=4)
    factors = pd.DataFrame(
        {
            "snapshot_date": dates,
            "resonance_score": [50.0, 100.0, 0.0, 75.0],
        }
    )

    def fake_compute_indicators(*_args: object, **_kwargs: object) -> pd.DataFrame:
        return pd.DataFrame({"date": dates})

    def fake_load_daily_factors(_fund_code: str, days: int = 0) -> pd.DataFrame:
        assert days >= len(dates)
        return factors.copy()

    monkeypatch.setattr(daily_strategy, "compute_indicators", fake_compute_indicators)
    monkeypatch.setattr(core.db, "load_daily_factors", fake_load_daily_factors)

    cfg = BacktestConfig(signal_lag_days=1, fund_nav_signal_lag_days=1)
    out = daily_strategy.prepare_scored_for_config(pd.DataFrame(), cfg, fund_code="017641")

    assert out["resonance_score"].tolist() == pytest.approx([50.0, 100.0, 0.0, 75.0])
    assert out["score"].tolist() == pytest.approx([50.0, 52.0, 48.0, 51.0])
    pd.testing.assert_series_equal(
        out["execution_score"],
        out["score"].shift(1).fillna(50.0),
        check_names=False,
    )


def test_prepare_scored_for_config_rejects_unverifiable_execution_score(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dates = pd.date_range("2026-01-01", periods=3)

    def fake_compute_indicators(*_args: object, **_kwargs: object) -> pd.DataFrame:
        out = _neutral_component_frame(dates)
        out["execution_score"] = [50.0, 49.0, 50.0]
        return out

    monkeypatch.setattr(daily_strategy, "compute_indicators", fake_compute_indicators)

    cfg = BacktestConfig(signal_lag_days=0, fund_nav_signal_lag_days=0)
    with pytest.raises(ValueError, match="execution_score"):
        daily_strategy.prepare_scored_for_config(
            pd.DataFrame({"date": dates, "nav": [1.0, 1.0, 1.0]}),
            cfg,
        )
