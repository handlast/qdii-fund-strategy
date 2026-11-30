from __future__ import annotations

import pandas as pd

from scripts import research_factor_t_bridge as bridge
from scripts import research_random_qdii_factor_t as runner


def test_walk_forward_runner_freezes_high_ic_rule_and_holdout(monkeypatch, tmp_path) -> None:
    dates = pd.date_range("2020-01-01", periods=16, freq="D")
    selected = (("000001", "Fund A"), ("000002", "Fund B"))
    frames = {
        code: pd.DataFrame({"date": dates, "nav": [1.0 + i * 0.01 for i in range(len(dates))]})
        for code, _ in selected
    }
    captured: dict[str, object] = {}

    monkeypatch.setattr(runner, "select_qdii_codes", lambda *args, **kwargs: selected)
    monkeypatch.setattr(runner.bridge, "_load_nav_inputs", lambda *args, **kwargs: frames)

    def fake_run_research(nav_data, *, config, **kwargs):
        captured["nav_codes"] = sorted(nav_data)
        captured["config"] = config
        captured["kwargs"] = kwargs
        return {
            "status": "BACKTEST_CREDIBILITY_BLOCKED",
            "research_only": True,
            "gate_unlock": False,
            "optimization_allowed": False,
            "shadow_allowed": False,
            "production_allowed": False,
            "folds": [
                {
                    "fold_id": "oos_01",
                    "test_dates": ("2020-01-06", "2020-01-07"),
                    "holdout": False,
                },
                {
                    "fold_id": "holdout",
                    "test_dates": ("2020-01-14", "2020-01-15"),
                    "holdout": True,
                },
            ],
        }

    monkeypatch.setattr(runner.bridge, "run_research", fake_run_research)

    result = runner.run_walk_forward_experiment(
        fund_count=2,
        factor_count=1,
        min_rows=1,
        train_days=5,
        test_days=2,
        step_days=2,
        min_oos_windows=1,
        base_buy_amount=1000.0,
        nav_dir=tmp_path,
        universe_path=tmp_path / "universe.csv",
    )

    config = captured["config"]
    assert isinstance(config, bridge.BridgeConfig)
    assert config.selection_metric == "mean_ic"
    assert config.top_k_factors == 1
    assert config.train_days == 5
    assert config.test_days == 2
    assert config.step_days == 2
    assert config.base_buy_amount == 1000.0
    assert captured["nav_codes"] == ["000001", "000002"]
    assert captured["kwargs"] == {
        "date_calendar": sorted(
            pd.to_datetime(dates).normalize().tolist()
        ),
        "enforce_cohort": False,
        "retain_daily_scenarios": ("base",),
    }
    assert result["selection"]["mode"] == "high_ic"
    assert result["final_holdout"]["fold_id"] == "holdout"
    assert result["final_holdout"]["included_in_oos_summaries"] is False
