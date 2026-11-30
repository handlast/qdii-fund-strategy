from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from core.trading import engine as trading_engine
from scripts import research_factor_t_bridge as bridge


def _nav_frame(dates: list[str], values: list[float]) -> pd.DataFrame:
    return pd.DataFrame({"date": pd.to_datetime(dates), "nav": values})


def test_future_nav_does_not_change_past_factor_snapshot() -> None:
    dates = pd.date_range("2020-01-01", periods=330, freq="D")
    values = np.linspace(1.0, 1.35, len(dates))
    original = pd.Series(values, index=dates)
    extended = pd.concat(
        [
            original,
            pd.Series([0.20, 3.00, 0.10], index=pd.date_range(dates[-1] + pd.Timedelta(days=1), periods=3)),
        ]
    )

    before = bridge.compute_visible_factors(original, dates[-1])
    after = bridge.compute_visible_factors(extended, dates[-1])

    assert before
    assert after == before


def test_visible_factors_use_existing_hurst_accelerator(monkeypatch) -> None:
    dates = pd.date_range("2020-01-01", periods=330, freq="D")
    nav = pd.Series(np.linspace(1.0, 1.35, len(dates)), index=dates)
    seen: list[int] = []

    def fake_hurst(returns: np.ndarray) -> float:
        seen.append(len(returns))
        return 0.42

    monkeypatch.setattr(bridge, "_hurst_dfa", fake_hurst)

    factors = bridge.compute_visible_factors(nav, dates[-1])

    assert seen == [len(nav) - 2]
    assert factors["hurst"] == 0.42


def test_training_observations_stop_before_forward_outcomes_cross_cutoff() -> None:
    dates = pd.date_range("2020-01-01", periods=380, freq="D")
    base = np.linspace(1.0, 1.5, len(dates))
    nav_data = {
        f"FUND{i}": pd.Series(base * (1.0 + i * 0.01), index=dates)
        for i in range(4)
    }
    train_dates = [value.strftime("%Y-%m-%d") for value in dates[252:330:10]]
    cutoff = dates[330]
    observations = bridge.build_training_observations(
        nav_data,
        train_dates,
        cutoff,
        forward_days=20,
    )

    assert not observations.empty
    assert pd.to_datetime(observations["date"]).max() < cutoff

    model = bridge.fit_factor_model(
        observations,
        train_start=dates[0],
        train_end_exclusive=cutoff,
        top_k_factors=1,
        min_ic_dates=3,
        min_cross_section=3,
    )
    assert model is not None
    assert model.train_end_exclusive == cutoff.strftime("%Y-%m-%d")
    assert sum(abs(weight) for weight in model.weights.values()) == 1.0


def test_factor_filter_input_adapts_frozen_model_to_t_scores(monkeypatch) -> None:
    dates = pd.date_range("2020-01-01", periods=8, freq="D")
    nav_data = {
        "A": pd.Series(np.linspace(1.0, 1.1, len(dates)), index=dates),
        "B": pd.Series(np.linspace(1.0, 1.2, len(dates)), index=dates),
    }
    train_dates = ["2020-01-02", "2020-01-03"]
    signal_dates = ["2020-01-05", "2020-01-06"]
    captured: dict[str, object] = {}
    model = bridge.FactorModel(
        weights={"mom_1m": 1.0},
        transforms={
            "mom_1m": bridge.FactorTransform(
                center=0.0,
                scale=1.0,
                q_low=-1.0,
                q_high=1.0,
            )
        },
        stats=(),
        train_score_distribution=(0.0, 1.0),
        train_start="2020-01-02",
        train_end_exclusive="2020-01-05",
    )

    def fake_observations(*args, **kwargs):
        captured["observations_args"] = args
        captured["observations_kwargs"] = kwargs
        return pd.DataFrame({"date": train_dates, "forward_return": [0.1, 0.2], "mom_1m": [1.0, 2.0]})

    def fake_fit(observations, **kwargs):
        assert len(observations) == 2
        captured["fit_kwargs"] = kwargs
        return model

    def fake_scores(nav, dates_arg, model_arg, **kwargs):
        assert nav is not None
        assert model_arg is model
        captured["score_dates"] = list(dates_arg)
        captured["score_kwargs"] = kwargs
        return {code: {str(date): 20.0 for date in dates_arg} for code in nav}

    monkeypatch.setattr(bridge, "build_training_observations", fake_observations)
    monkeypatch.setattr(bridge, "fit_factor_model", fake_fit)
    monkeypatch.setattr(bridge, "build_factor_t_scores", fake_scores)

    returned_model, scores = bridge.build_factor_filter_input(
        nav_data,
        train_dates,
        signal_dates,
        train_end_exclusive="2020-01-05",
        forward_days=5,
        top_k_factors=1,
        selection_metric="mean_ic",
        min_ic_dates=1,
        min_cross_section=2,
        min_nav=20,
    )

    assert returned_model is model
    assert scores == {"A": {"2020-01-05": 20.0, "2020-01-06": 20.0}, "B": {"2020-01-05": 20.0, "2020-01-06": 20.0}}
    assert captured["fit_kwargs"] == {
        "train_start": "2020-01-02",
        "train_end_exclusive": "2020-01-05",
        "top_k_factors": 1,
        "selection_metric": "mean_ic",
        "min_ic_dates": 1,
        "min_cross_section": 2,
    }
    assert captured["score_dates"] == signal_dates
    assert captured["score_kwargs"]["min_nav"] == 20


def test_factor_filter_input_returns_fail_closed_scores_without_model(monkeypatch) -> None:
    nav_data = {
        "A": pd.Series([1.0, 1.01], index=pd.date_range("2020-01-01", periods=2)),
        "B": pd.Series([1.0, 1.02], index=pd.date_range("2020-01-01", periods=2)),
    }
    monkeypatch.setattr(
        bridge,
        "fit_factor_model",
        lambda *_args, **_kwargs: None,
    )

    model, scores = bridge.build_factor_filter_input(
        nav_data,
        ["2020-01-01"],
        ["2020-01-03"],
        train_end_exclusive="2020-01-03",
        min_nav=20,
    )

    assert model is None
    assert scores == {"A": {}, "B": {}}


def test_factor_score_to_t_score_has_frozen_train_only_polarity() -> None:
    train_distribution = [0.0, 1.0, 2.0, 3.0]

    low = bridge.factor_score_to_t_score(0.5, train_distribution)
    high = bridge.factor_score_to_t_score(2.5, train_distribution)

    assert low > high
    assert high < bridge.DEFAULT_T_BUY_SCORE
    assert low > bridge.DEFAULT_T_SELL_SCORE


def test_spearman_uses_average_ranks_for_ties() -> None:
    values = pd.Series([1.0, 1.0, 3.0, 4.0])
    target = pd.Series([4.0, 2.0, 2.0, 1.0])
    expected = np.corrcoef(
        values.rank(method="average"),
        target.rank(method="average"),
    )[0, 1]

    assert np.isclose(bridge._spearman(values, target), expected)


def test_factor_stats_preserves_grouped_ic_with_missing_values() -> None:
    observations = pd.DataFrame(
        {
            "date": [
                "2024-01-02",
                "2024-01-01",
                "2024-01-02",
                "2024-01-01",
                "2024-01-02",
                "2024-01-01",
            ],
            "forward_return": [1.0, 1.0, 2.0, 2.0, 3.0, 3.0],
            "sharpe": [1.0, 3.0, 2.0, 1.0, np.nan, 2.0],
        },
        index=[40, 10, 50, 20, 60, 30],
    )

    stats = bridge._factor_stats(
        observations,
        min_ic_dates=2,
        min_cross_section=2,
    )

    assert len(stats) == 1
    assert stats[0].factor == "sharpe"
    assert stats[0].mean_ic == pytest.approx(0.25)
    assert stats[0].ic_std == pytest.approx(np.sqrt(1.125))
    assert stats[0].icir == pytest.approx(0.25 / np.sqrt(1.125))
    assert stats[0].n_dates == 2
    assert stats[0].n_observations == 5


def test_run_t_trading_uses_next_available_nav_and_records_fee(monkeypatch) -> None:
    frame = _nav_frame(
        ["2026-07-01", "2026-07-02", "2026-07-03", "2026-07-04"],
        [1.0, 1.1, 1.0, 1.0],
    )
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: frame)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-04"),
        initial_cash=1_000.0,
        base_buy_amount=100.0,
        cost_bps=20.0,
        redeem_cost_bps=20.0,
        t_scores={"TEST": {"2026-07-01": 20.0, "2026-07-03": 80.0}},
    )

    trades = [trade for day in results for trade in day.trades]
    assert [trade.action for trade in trades] == ["buy", "sell"]
    assert [trade.date for trade in trades] == ["2026-07-02", "2026-07-04"]
    assert abs(trades[0].cost - 0.2) < 1e-12
    assert abs(trades[0].shares - 99.8 / 1.1) < 1e-12
    assert results[1].diagnostics["executed_signal_date_by_code"]["TEST"] == "2026-07-01"


def test_run_t_trading_uses_provided_nav_data_without_loading(monkeypatch) -> None:
    frame = _nav_frame(
        ["2026-07-01", "2026-07-02", "2026-07-03"],
        [1.0, 1.1, 1.0],
    )

    def fail_load(*args, **kwargs):
        raise AssertionError("provided NAV data must avoid repository loading")

    monkeypatch.setattr(trading_engine, "load_fund_nav", fail_load)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-03"),
        initial_cash=1_000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        t_scores={"TEST": {"2026-07-01": 20.0}},
        nav_data={"TEST": frame},
    )

    assert results
    assert [trade.date for day in results for trade in day.trades] == ["2026-07-02"]


def test_run_t_trading_keeps_last_signal_pending_when_no_next_nav(monkeypatch) -> None:
    frame = _nav_frame(["2026-07-01", "2026-07-02"], [1.0, 1.0])
    monkeypatch.setattr(trading_engine, "load_fund_nav", lambda code: frame)

    results = trading_engine.run_t_trading(
        ["TEST"],
        ("2026-07-01", "2026-07-02"),
        initial_cash=1_000.0,
        base_buy_amount=100.0,
        cost_bps=0.0,
        t_scores={"TEST": {"2026-07-02": 20.0}},
    )

    assert [trade for day in results for trade in day.trades] == []
    assert results[-1].diagnostics["pending_signal_date_by_code"]["TEST"] == "2026-07-02"


def test_cohort_diagnostic_requires_unit_basis_and_verified_source() -> None:
    rows = [
        {
            "code": "000001",
            "in_universe": True,
            "has_nav_file": True,
            "nav_basis_used": "unit_nav",
            "return_basis": bridge.DEFAULT_RETURN_BASIS,
            "date_start": "2018-01-01",
            "date_end": "2024-01-01",
        }
    ]
    complete = {field: "x" for field in bridge.NAV_SOURCE_METADATA_FIELDS}
    complete["sha256_verified"] = True

    ready = bridge.diagnose_cohort(rows, metadata_by_code={"000001": complete}, required_size=1)
    blocked = bridge.diagnose_cohort(rows, metadata_by_code={}, required_size=1)

    assert ready["status"] == "READY_FOR_RESEARCH"
    assert ready["eligible_codes"] == ["000001"]
    assert blocked["status"] == "BLOCKED_COHORT_INSUFFICIENT"
    assert "source_identity_version_or_sha256_incomplete" in blocked["excluded_by_code"]["000001"]


def test_research_cohort_membership_can_use_explicit_staging_scope() -> None:
    row = _research_cohort_row(in_universe=False)

    report = bridge.diagnose_cohort(
        [row],
        metadata_by_code={"000001": _verified_hash_metadata()},
        required_size=1,
        research_only=True,
        research_cohort_codes=["000001"],
    )

    assert report["status"] == "READY_FOR_RESEARCH"
    assert report["eligible_codes"] == ["000001"]
    assert report["membership_source"] == "explicit_research_cohort"


def test_collect_cohort_diagnostic_uses_frozen_cohort_file(tmp_path, monkeypatch) -> None:
    cohort_path = tmp_path / "cohort.json"
    cohort_path.write_text(
        json.dumps(
            {
                "artifact_type": "NAV_RESEARCH_ONLY_COHORT",
                "cohort_count": 1,
                "cohort_status": "READY_FOR_RESEARCH",
                "criteria": {"return_basis": bridge.DEFAULT_RETURN_BASIS},
                "eligible_codes": ["000001"],
            }
        ),
        encoding="utf-8",
    )
    row = _research_cohort_row(in_universe=False)
    monkeypatch.setattr(bridge, "build_coverage_rows", lambda **_: [row])
    monkeypatch.setattr(
        bridge,
        "load_nav_source_metadata",
        lambda _code, _path: _verified_hash_metadata(),
    )

    report = bridge.collect_cohort_diagnostic(
        manifest_path=tmp_path / "manifest.csv",
        nav_dir=tmp_path / "staging",
        funds_universe_path=tmp_path / "universe.csv",
        cohort_path=cohort_path,
        required_size=1,
        research_only=True,
    )

    assert report["status"] == "READY_FOR_RESEARCH"
    assert report["membership_source"] == "explicit_research_cohort"
    assert report["input"]["cohort_path"] == str(cohort_path)
    assert report["input"]["cohort_sha256"] == bridge._file_sha256(cohort_path)


def test_research_cohort_loader_uses_selected_codes(tmp_path) -> None:
    cohort_path = tmp_path / "cohort.json"
    cohort_path.write_text(
        json.dumps(
            {
                "artifact_type": "NAV_RESEARCH_ONLY_COHORT",
                "cohort_count": 1,
                "cohort_status": "READY_FOR_RESEARCH",
                "criteria": {"return_basis": bridge.DEFAULT_RETURN_BASIS},
                "eligible_codes": ["000001", "000002"],
                "selected_codes": ["000002"],
            }
        ),
        encoding="utf-8",
    )

    assert bridge._load_research_cohort_codes(cohort_path) == ("000002",)


def test_research_bridge_wires_external_scores_and_explicit_baselines(monkeypatch) -> None:
    dates = pd.date_range("2020-01-01", periods=25, freq="D")
    nav_data = {
        "A": pd.Series(np.linspace(1.0, 1.2, len(dates)), index=dates),
        "B": pd.Series(np.linspace(1.0, 1.3, len(dates)), index=dates),
    }
    config = bridge.BridgeConfig(
        train_days=10,
        test_days=5,
        step_days=5,
        holdout_fraction=0.20,
        min_ic_dates=1,
        min_cross_section=2,
        min_oos_windows=1,
        top_k_factors=1,
        required_cohort_size=2,
    )
    training_rows = []
    for date_value in ("2020-01-03", "2020-01-04", "2020-01-05"):
        training_rows.extend(
            [
                {"date": date_value, "code": "A", "forward_return": 0.01, "mom_1m": 1.0},
                {"date": date_value, "code": "B", "forward_return": 0.02, "mom_1m": 2.0},
            ]
        )
    captured: list[dict[str, object]] = []

    monkeypatch.setattr(
        bridge,
        "build_training_observations",
        lambda *args, **kwargs: pd.DataFrame(training_rows),
    )
    monkeypatch.setattr(
        bridge,
        "build_factor_t_scores",
        lambda nav, test_dates, model, **kwargs: {
            code: {date: 20.0 for date in test_dates} for code in nav
        },
    )
    monkeypatch.setattr(
        bridge,
        "build_momentum_t_scores",
        lambda nav, train_dates, test_dates, **kwargs: {
            code: {date: 50.0 for date in test_dates} for code in nav
        },
    )

    def fake_executor(*args, **kwargs):
        captured.append(kwargs)
        return []

    monkeypatch.setattr(bridge, "run_t_trading", fake_executor)
    result = bridge.run_research(nav_data, config=config)

    strategies = {row["strategy"] for row in result["comparisons"]}
    assert {"factor_t", "momentum_120d_t", "hold", "cash", "exposure_matched_cash_hold"} <= strategies
    assert captured
    assert all("t_scores" in kwargs and "return_basis" in kwargs for kwargs in captured)
    assert all(kwargs["nav_data"] is nav_data for kwargs in captured)
    assert {kwargs["cost_bps"] for kwargs in captured} == {0.0, 20.0, 50.0}
    assert result["status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert result["research_status"] == "RESEARCH_COMPLETED_NOT_ACCEPTED"
    assert result["research_only"] is True
    assert result["gate_unlock"] is False
    assert result["shadow_allowed"] is False
    assert result["optimization_allowed"] is False
    assert result["production_allowed"] is False
    assert result["contract"]["next_observation_assumption"] == bridge.NEXT_OBSERVATION_ASSUMPTION


def test_manifest_and_result_hashes_are_canonical_and_repeatable() -> None:
    frame = _nav_frame(["2026-01-01", "2026-01-02"], [1.0, 1.01])
    config = bridge.BridgeConfig(required_cohort_size=1)

    first = bridge.build_manifest({1: frame}, config=config)
    second = bridge.build_manifest({1: frame.copy()}, config=config)
    result = {"research_only": True, "comparisons": [], "gate": bridge.RESEARCH_GATE_SNAPSHOT}

    assert first == second
    assert bridge.build_result_hash(result) == bridge.build_result_hash(dict(result))


def _research_cohort_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "code": "000001",
        "in_universe": True,
        "has_nav_file": True,
        "has_unit_nav": True,
        "has_acc_nav": False,
        "has_adjusted_nav": False,
        "nav_basis_used": "unit_nav",
        "return_basis": bridge.DEFAULT_RETURN_BASIS,
        "date_start": "2018-01-01",
        "date_end": "2024-01-01",
        "rows": bridge.MIN_COHORT_OBSERVATIONS,
    }
    row.update(overrides)
    return row


def _verified_hash_metadata(**overrides: object) -> dict[str, object]:
    metadata: dict[str, object] = {
        "sha256": "a" * 64,
        "sha256_verified": True,
    }
    metadata.update(overrides)
    return metadata


def test_research_only_accepts_verified_hash_with_unverified_source() -> None:
    row = _research_cohort_row()
    research = bridge.diagnose_cohort(
        [row],
        metadata_by_code={"000001": _verified_hash_metadata()},
        required_size=1,
        research_only=True,
    )
    strict = bridge.diagnose_cohort(
        [row],
        metadata_by_code={"000001": _verified_hash_metadata()},
        required_size=1,
    )

    assert research["status"] == "READY_FOR_RESEARCH"
    assert research["source_credibility"] == "UNVERIFIED"
    assert "source_id" in research["missing_source_fields_by_code"]["000001"]
    assert research["unknown_source_fields_by_code"]["000001"]["currency"] == "UNKNOWN"
    assert research["next_observation_assumption"] == bridge.NEXT_OBSERVATION_ASSUMPTION
    assert research["gate_unlock"] is False
    assert research["shadow_allowed"] is False
    assert research["optimization_allowed"] is False
    assert research["production_allowed"] is False
    assert strict["status"] == "BLOCKED_COHORT_INSUFFICIENT"
    assert "source_identity_version_or_sha256_incomplete" in strict["excluded_by_code"]["000001"]


def test_research_cohort_rejects_missing_or_mismatched_hash() -> None:
    for metadata, reason in (
        ({}, "sha256_missing"),
        (_verified_hash_metadata(sha256_verified=False), "sha256_unverified_or_mismatch"),
    ):
        report = bridge.diagnose_cohort(
            [_research_cohort_row()],
            metadata_by_code={"000001": metadata},
            required_size=1,
            research_only=True,
        )
        assert report["status"] == "BLOCKED_COHORT_INSUFFICIENT"
        assert reason in report["excluded_by_code"]["000001"]


def test_research_cohort_rejects_adjusted_acc_mixed_and_short_inputs() -> None:
    cases = (
        ({"has_acc_nav": True}, "acc_nav_present"),
        ({"has_adjusted_nav": True}, "adjusted_nav_present"),
        ({"has_acc_nav": True, "has_unit_nav": True}, "acc_nav_present"),
        ({"date_end": "2022-01-01"}, "less_than_5_years_history"),
        ({"rows": bridge.MIN_COHORT_OBSERVATIONS - 1}, f"fewer_than_{bridge.MIN_COHORT_OBSERVATIONS}_observations"),
    )
    for overrides, reason in cases:
        report = bridge.diagnose_cohort(
            [_research_cohort_row(**overrides)],
            metadata_by_code={"000001": _verified_hash_metadata()},
            required_size=1,
            research_only=True,
        )
        assert report["status"] == "BLOCKED_COHORT_INSUFFICIENT"
        assert reason in report["excluded_by_code"]["000001"]


def test_research_cohort_requires_at_least_50_eligible_funds() -> None:
    rows = [
        _research_cohort_row(code=f"{index:06d}")
        for index in range(49)
    ]
    metadata = {
        row["code"]: _verified_hash_metadata()
        for row in rows
    }

    report = bridge.diagnose_cohort(
        rows,
        metadata_by_code=metadata,
        research_only=True,
    )

    assert report["eligible_count"] == 49
    assert report["status"] == "BLOCKED_COHORT_INSUFFICIENT"


def test_research_manifest_records_raw_hash_and_boundary_flags(tmp_path) -> None:
    path = tmp_path / "000001.csv"
    path.write_text("date,nav\n2026-01-01,1.0\n2026-01-02,1.01\n", encoding="utf-8")
    raw_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    frame = _nav_frame(["2026-01-01", "2026-01-02"], [1.0, 1.01])
    frame.attrs["source_path"] = str(path)
    frame.attrs["source_metadata"] = {
        "sha256": raw_hash,
        "sha256_verified": True,
    }

    manifest = bridge.build_manifest(
        {"000001": frame},
        config=bridge.BridgeConfig(required_cohort_size=1),
        metadata_by_code={"000001": frame.attrs["source_metadata"]},
    )
    input_record = manifest["nav_inputs"][0]

    assert input_record["raw_file_sha256"] == raw_hash
    assert input_record["sha256_verified"] is True
    assert manifest["source_credibility"] == "UNVERIFIED"
    assert manifest["unknown_source_fields"]["currency"] == "UNKNOWN"
    assert manifest["gate_unlock"] is False
    assert manifest["shadow_allowed"] is False
    assert manifest["optimization_allowed"] is False
    assert manifest["production_allowed"] is False
    assert manifest["status"] == "BACKTEST_CREDIBILITY_BLOCKED"


def test_research_output_writer_keeps_boundary_flags_and_hash(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(bridge, "_assert_tmp_output", lambda path: tmp_path)
    manifest = {"research_only": True, "status": "BACKTEST_CREDIBILITY_BLOCKED"}
    result = {"research_only": True, "status": "BACKTEST_CREDIBILITY_BLOCKED"}

    manifest_path, result_path = bridge.write_research_outputs(manifest, result, tmp_path)
    written_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    written_result = json.loads(result_path.read_text(encoding="utf-8"))

    for payload in (written_manifest, written_result):
        assert payload["research_only"] is True
        assert payload["gate_unlock"] is False
        assert payload["shadow_allowed"] is False
        assert payload["optimization_allowed"] is False
        assert payload["production_allowed"] is False
    assert written_result["canonical_result_hash"] == bridge.build_result_hash(
        {key: value for key, value in written_result.items() if key != "canonical_result_hash"}
    )


def test_research_only_cli_switch_is_explicit() -> None:
    assert bridge.parse_args(["--research-only"]).research_only is True
    assert bridge.parse_args([]).research_only is False


def test_factor_snapshot_cache_caches_empty_results_and_evicts_lru(monkeypatch) -> None:
    dates = pd.date_range("2020-01-01", periods=5, freq="D")
    nav = pd.Series(np.linspace(1.0, 1.4, len(dates)), index=dates)
    calls: list[tuple[str, str, int]] = []

    def fake_compute(nav_series, signal_date, *, min_nav=252):
        date = pd.Timestamp(signal_date).strftime("%Y-%m-%d")
        calls.append((str(nav_series.name), date, min_nav))
        if date == "2020-01-01":
            return {}
        return {"sharpe": float(len(calls))}

    nav.name = "fixture"
    monkeypatch.setattr(bridge, "compute_visible_factors", fake_compute)
    cache = bridge.FactorSnapshotCache(capacity=2)

    assert cache.get("A", nav, dates[0], min_nav=20) == {}
    assert cache.get("A", nav, dates[0], min_nav=20) == {}
    cache.get("A", nav, dates[1], min_nav=20)
    cache.get("A", nav, dates[2], min_nav=20)
    cache.get("A", nav, dates[1], min_nav=20)
    cache.get("A", nav, dates[0], min_nav=20)
    cache.get("A", nav, dates[1], min_nav=21)

    assert len(calls) == 5
    assert cache.hits == 2
    assert cache.misses == 5
    assert calls[-1][1:] == ("2020-01-02", 21)


def test_cached_training_and_factor_scores_match_uncached() -> None:
    dates = pd.date_range("2020-01-01", periods=360, freq="D")
    nav_data = {
        f"FUND{i}": pd.Series(
            np.linspace(1.0 + i * 0.02, 1.8 + i * 0.03, len(dates)),
            index=dates,
        )
        for i in range(3)
    }
    train_dates = [value.strftime("%Y-%m-%d") for value in dates[40:140:10]]
    test_dates = [value.strftime("%Y-%m-%d") for value in dates[160:190:10]]
    cutoff = dates[170]
    normalized = bridge.normalize_nav_data(nav_data)
    cache = bridge.FactorSnapshotCache(capacity=400)

    uncached_observations = bridge.build_training_observations(
        nav_data,
        train_dates,
        cutoff,
        forward_days=5,
        min_nav=20,
    )
    cached_observations = bridge.build_training_observations(
        nav_data,
        train_dates,
        cutoff,
        forward_days=5,
        min_nav=20,
        cache=cache,
        normalized_nav_data=normalized,
    )
    pd.testing.assert_frame_equal(cached_observations, uncached_observations)

    model = bridge.FactorModel(
        weights={"mom_1m": 1.0},
        transforms={
            "mom_1m": bridge.FactorTransform(
                center=0.0,
                scale=1.0,
                q_low=-1_000.0,
                q_high=1_000.0,
            )
        },
        stats=(),
        train_score_distribution=(0.0, 1.0),
        train_start=train_dates[0],
        train_end_exclusive=cutoff.strftime("%Y-%m-%d"),
    )
    uncached_scores = bridge.build_factor_t_scores(
        nav_data,
        test_dates,
        model,
        min_nav=20,
    )
    cached_scores = bridge.build_factor_t_scores(
        nav_data,
        test_dates,
        model,
        min_nav=20,
        cache=cache,
        normalized_nav_data=normalized,
    )
    assert cached_scores == uncached_scores


def test_searchsorted_hot_paths_keep_strict_signal_and_cutoff_boundaries() -> None:
    dates = pd.date_range("2020-01-01", periods=5, freq="D")
    nav = pd.Series([1.0, 2.0, 3.0, 4.0, 5.0], index=dates)

    assert bridge._forward_return(nav, dates[2], 1) == 4.0 / 2.0 - 1.0
    assert (
        bridge._forward_return(
            nav,
            dates[2],
            1,
            cutoff_exclusive=dates[4],
        )
        == 4.0 / 2.0 - 1.0
    )
    assert bridge._forward_return(nav, dates[2], 2, cutoff_exclusive=dates[4]) is None
    assert bridge._momentum_value(nav, dates[2], lookback=2) == 2.0 / 1.0 - 1.0


def test_walk_forward_folds_keep_final_holdout_out_of_oos_windows() -> None:
    dates = pd.date_range("2020-01-01", periods=30, freq="D")
    config = bridge.BridgeConfig(
        train_days=6,
        test_days=3,
        step_days=3,
        holdout_fraction=0.20,
        min_oos_windows=1,
        required_cohort_size=1,
    )

    folds = bridge.build_walk_forward_folds(dates, config)
    oos_folds = [fold for fold in folds if not fold.holdout]
    holdout_folds = [fold for fold in folds if fold.holdout]

    assert len(oos_folds) == 6
    assert len(holdout_folds) == 1
    holdout = holdout_folds[0]
    assert holdout.fold_id == "holdout"
    assert all(
        set(fold.test_dates).isdisjoint(holdout.test_dates)
        for fold in oos_folds
    )
    assert max(fold.test_end for fold in oos_folds) < holdout.test_start
    assert holdout.train_end_exclusive == holdout.test_start


def test_run_research_fixture_hash_and_gate_flags_are_repeatable(monkeypatch) -> None:
    dates = pd.date_range("2020-01-01", periods=50, freq="D")
    nav_data = {
        f"FUND{i}": pd.Series(
            np.linspace(1.0 + i * 0.1, 1.0 + (i + 1) * 0.6 + i * 0.1, len(dates)),
            index=dates,
        )
        for i in range(3)
    }

    def deterministic_factors(nav, signal_date, *, min_nav=252):
        stop = int(nav.index.searchsorted(pd.Timestamp(signal_date), side="left"))
        return {"sharpe": float(stop) + float(nav.iloc[0])}

    monkeypatch.setattr(bridge, "compute_visible_factors", deterministic_factors)
    config = bridge.BridgeConfig(
        train_days=10,
        test_days=5,
        step_days=5,
        forward_days=2,
        top_k_factors=1,
        holdout_fraction=0.20,
        min_ic_dates=1,
        min_cross_section=3,
        min_oos_windows=1,
        required_cohort_size=3,
    )
    first = bridge.run_research(
        nav_data,
        config=config,
        executor=lambda *args, **kwargs: [],
    )
    second = bridge.run_research(
        nav_data,
        config=config,
        executor=lambda *args, **kwargs: [],
    )

    assert bridge.build_result_hash(first) == bridge.build_result_hash(second)
    for result in (first, second):
        assert result["research_only"] is True
        assert result["gate_unlock"] is False
        assert result["optimization_allowed"] is False
        assert result["shadow_allowed"] is False
        assert result["production_allowed"] is False
        assert result["acceptance"]["criteria"]["holdout_locked"] is True
        assert result["holdout"]["included_in_oos_summaries"] is False
        assert result["holdout_summaries"]
        assert all(summary["holdout"] is False for summary in result["summaries"])
        assert all(summary["holdout"] is True for summary in result["holdout_summaries"])
