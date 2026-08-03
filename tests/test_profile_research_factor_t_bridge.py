from __future__ import annotations

import json

import pandas as pd
import pytest

from scripts import profile_research_factor_t_bridge as profiler


def test_profile_cli_defaults_to_bounded_sample() -> None:
    args = profiler.parse_args([])

    assert args.max_funds == profiler.DEFAULT_MAX_FUNDS
    assert args.max_dates == profiler.DEFAULT_MAX_DATES
    assert args.top == profiler.DEFAULT_TOP_FUNCTIONS
    assert args.out_dir == profiler.DEFAULT_OUT_DIR
    assert args.profile_full_run is False
    assert args.benchmark is False
    assert args.fold_id == profiler.DEFAULT_PROFILE_FOLD_ID
    assert args.profile_code is None


def test_full_run_requires_an_explicit_flag() -> None:
    args = profiler.parse_args(["--profile-full-run"])

    assert args.profile_full_run is True


def test_bounded_benchmark_requires_explicit_flag() -> None:
    args = profiler.parse_args(["--benchmark"])

    assert args.benchmark is True


def test_profile_code_selection_is_sorted_and_labels_subset() -> None:
    selected, sampled = profiler.select_profile_codes(
        ["000003", "000001", "000002"],
        max_funds=2,
    )
    all_codes, all_sampled = profiler.select_profile_codes(
        ["000003", "000001", "000002"],
        max_funds=0,
    )

    assert selected == ["000001", "000002"]
    assert sampled is True
    assert all_codes == ["000001", "000002", "000003"]
    assert all_sampled is False

    assert profiler.select_profile_code(selected, profile_code=None) == "000001"
    assert profiler.select_profile_code(selected, profile_code="2") == "000002"


def test_profile_fold_selection_is_explicit() -> None:
    folds = [
        profiler.bridge.WalkForwardFold(
            fold_id="oos_01",
            train_dates=("2020-01-01",),
            test_dates=("2020-01-02",),
        ),
        profiler.bridge.WalkForwardFold(
            fold_id="holdout",
            train_dates=("2020-01-02",),
            test_dates=("2020-01-03",),
            holdout=True,
        ),
    ]

    assert profiler.select_profile_fold(folds, fold_id="oos_01") is folds[0]
    with pytest.raises(ValueError, match="available folds"):
        profiler.select_profile_fold(folds, fold_id="oos_99")


def test_single_fold_profile_times_each_stage_and_one_execution(monkeypatch) -> None:
    calls: list[tuple[str, str]] = []

    class FakeModel:
        weights = {"sharpe": 1.0}

    monkeypatch.setattr(
        profiler.bridge,
        "build_training_observations",
        lambda *args, **kwargs: pd.DataFrame({"sharpe": [1.0]}),
    )
    monkeypatch.setattr(
        profiler.bridge,
        "fit_factor_model",
        lambda *args, **kwargs: FakeModel(),
    )
    monkeypatch.setattr(
        profiler.bridge,
        "build_factor_t_scores",
        lambda *args, **kwargs: {"000001": {"2020-01-02": 50.0}},
    )
    monkeypatch.setattr(
        profiler.bridge,
        "build_momentum_t_scores",
        lambda *args, **kwargs: {},
    )

    def fake_run_t(code, fold, scores, **kwargs):
        calls.append((code, kwargs["cost_bps"]))
        return []

    monkeypatch.setattr(profiler.bridge, "_run_t", fake_run_t)
    fold = profiler.bridge.WalkForwardFold(
        fold_id="oos_01",
        train_dates=("2020-01-01",),
        test_dates=("2020-01-02",),
    )

    details, _ = profiler._profile_single_fold(
        {},
        fold=fold,
        code="000001",
        config=profiler.bridge.BridgeConfig(),
    )

    assert details["model_status"] == "OK"
    assert details["profiled_code"] == "000001"
    assert set(details["stage_seconds"]) == {
        "build_training_observations",
        "fit_factor_model",
        "build_factor_t_scores",
        "build_momentum_t_scores",
        "run_t_single_fund_factor_base_cost",
    }
    assert calls == [("000001", profiler.bridge.BridgeConfig().cost_bps)]


def test_profile_date_window_defaults_to_recent_bounded_axis() -> None:
    dates = list(pd.date_range("2020-01-01", periods=10, freq="D"))

    start, end = profiler.effective_date_range(
        dates,
        start=None,
        end=None,
        max_dates=3,
    )

    assert start == "2020-01-08"
    assert end == "2020-01-10"


def test_profile_report_writer_preserves_boundary_flags(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(profiler, "_assert_tmp_output", lambda path: tmp_path)
    report = {"status": "PROFILE_COMPLETED", **profiler._boundary_flags()}

    path = profiler.write_profile_report(report, tmp_path)
    written = json.loads(path.read_text(encoding="utf-8"))

    assert written["profile_only"] is True
    assert written["research_only"] is True
    assert written["gate_unlock"] is False
    assert written["shadow_allowed"] is False
    assert written["optimization_allowed"] is False
    assert written["production_allowed"] is False
