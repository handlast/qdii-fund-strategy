from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd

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


def test_factor_score_to_t_score_has_frozen_train_only_polarity() -> None:
    train_distribution = [0.0, 1.0, 2.0, 3.0]

    low = bridge.factor_score_to_t_score(0.5, train_distribution)
    high = bridge.factor_score_to_t_score(2.5, train_distribution)

    assert low > high
    assert high < bridge.DEFAULT_T_BUY_SCORE
    assert low > bridge.DEFAULT_T_SELL_SCORE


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

    result = bridge.run_research(nav_data, config=config, executor=fake_executor)

    strategies = {row["strategy"] for row in result["comparisons"]}
    assert {"factor_t", "momentum_120d_t", "hold", "cash", "exposure_matched_cash_hold"} <= strategies
    assert captured
    assert all("t_scores" in kwargs and "return_basis" in kwargs for kwargs in captured)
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


def test_run_research_fixture_hash_and_gate_flags_are_repeatable(monkeypatch) -> None:
    dates = pd.date_range("2020-01-01", periods=50, freq="D")
    nav_data = {
        f"FUND{i}": pd.Series(
            np.linspace(1.0, 1.0 + (i + 1) * 0.6, len(dates)),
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
