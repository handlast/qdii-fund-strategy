from __future__ import annotations

import json
import numpy as np
import pandas as pd
import pytest
import sys
from pathlib import Path

from core.backtest.data import BacktestData, FundCandidate, PositionedFund, ScoredFund
from core.backtest.engine import BacktestConfig, run_backtest
from core.backtest.personal_research import calculate_personal_research_returns, FeeSchedule
from scripts import check_backtest_result_artifact as artifact_checker
from scripts import factor_walkforward as wf


def _nav(values: dict[str, float]) -> pd.Series:
    series = pd.Series(values, dtype=float)
    series.index = pd.DatetimeIndex(series.index)
    series.attrs.update(
        {
            "return_basis": "unit_nav_unadjusted_research_only",
            "nav_basis_used": "unit_nav",
            "research_only": True,
            "production_allowed": False,
        }
    )
    return series


def _engine_config(*, benchmark: str = "equal_weight", cost_bps: float = 0.0) -> BacktestConfig:
    def select_fn(_data, as_of=None, **_kwargs):
        if str(as_of).startswith("2024-01"):
            return []
        return [
            FundCandidate("A", "A", None, "fixture"),
            FundCandidate("B", "B", None, "fixture"),
        ]

    def score_fn(candidates, _data, _as_of, **_kwargs):
        return [ScoredFund(c.code, c.name, c.sector, 1.0) for c in candidates]

    def position_fn(funds, _data, **_kwargs):
        return [
            PositionedFund(f.code, f.name, f.sector, f.quality_score, 0.5)
            for f in funds
        ], "normal"

    return BacktestConfig(
        name="contract-fixture",
        date_range=("2024-01-01", "2024-02-29"),
        top_k=2,
        cost_bps=cost_bps,
        benchmark=benchmark,
        select_fn=select_fn,
        score_fn=score_fn,
        position_fn=position_fn,
    )


def test_monthly_benchmark_modes_record_distinct_memberships() -> None:
    nav = {
        "A": _nav({"2023-12-31": 100, "2024-01-31": 100, "2024-02-29": 110, "2024-03-31": 110}),
        "B": _nav({"2023-12-31": 100, "2024-01-31": 100, "2024-02-29": 120, "2024-03-31": 120}),
        "C": _nav({"2023-12-31": 100, "2024-01-31": 100, "2024-02-29": 130, "2024-03-31": 130}),
    }
    equal_data = BacktestData(universe={code: code for code in nav}, nav_cache=nav)
    equal_data.load_signals = lambda *_args, **_kwargs: {}  # type: ignore[method-assign]
    equal_data.load_holdings = lambda **_kwargs: pd.DataFrame()  # type: ignore[method-assign]
    all_data = BacktestData(universe={code: code for code in nav}, nav_cache=nav)
    all_data.load_signals = equal_data.load_signals  # type: ignore[method-assign]
    all_data.load_holdings = equal_data.load_holdings  # type: ignore[method-assign]

    equal_result = run_backtest(_engine_config(benchmark="equal_weight"), equal_data)[0]
    all_result = run_backtest(_engine_config(benchmark="all_funds"), all_data)[0]

    equal_benchmark = equal_result.metadata["benchmark"]
    all_benchmark = all_result.metadata["benchmark"]
    assert equal_benchmark["members"] == ["A", "B"]
    assert all_benchmark["members"] == ["A", "B", "C"]
    assert equal_result.benchmark_return == pytest.approx(0.15)
    assert all_result.benchmark_return == pytest.approx(0.20)
    assert equal_benchmark["excluded_codes"] == {}
    assert all_benchmark["valid_members"] == ["A", "B", "C"]


def test_monthly_missing_selected_nav_stays_cash_and_turnover_is_complete() -> None:
    data = BacktestData(
        universe={"A": "A", "B": "B"},
        nav_cache={
            "A": _nav({"2023-12-31": 100, "2024-01-31": 100, "2024-02-29": 120, "2024-03-31": 120}),
        },
    )
    data.load_signals = lambda *_args, **_kwargs: {}  # type: ignore[method-assign]
    data.load_holdings = lambda **_kwargs: pd.DataFrame()  # type: ignore[method-assign]

    results = run_backtest(_engine_config(cost_bps=100.0), data)

    first = results[0].metadata
    assert first["calculation_status"] == "RESEARCH_CONTRACT_VERIFIED"
    assert first["source_evidence_status"] == "not_proven"
    assert first["input_manifest_sha256"]
    assert first["gate_snapshot"]["gate_unlock"] is False
    assert first["current_weights"] == {"A": pytest.approx(0.5)}
    assert first["cash_weight"] == pytest.approx(0.5)
    assert first["period_ledger"]["turnover"] == pytest.approx(0.5)
    assert first["lots"] == []
    assert first["daily_ledger"] == []
    assert results[0].strategy_return == pytest.approx(0.5 * 0.2 - 0.005)
    assert first["turnover"] == pytest.approx(0.5)
    second = results[1].metadata
    assert second["cycle_status"] == "cash"
    assert second["turnover"] == pytest.approx(0.5)
    assert second["cost_basis"]["cost_return"] == pytest.approx(-0.005)


def test_monthly_position_contract_rejects_duplicate_and_invalid_weights() -> None:
    data = BacktestData(
        universe={"A": "A"},
        nav_cache={"A": _nav({"2023-12-31": 100, "2024-01-31": 110, "2024-02-29": 110})},
    )
    data.load_signals = lambda *_args, **_kwargs: {}  # type: ignore[method-assign]
    data.load_holdings = lambda **_kwargs: pd.DataFrame()  # type: ignore[method-assign]

    def bad_position(funds, _data, **_kwargs):
        fund = funds[0]
        return [
            PositionedFund(fund.code, fund.name, fund.sector, fund.quality_score, 0.5),
            PositionedFund(fund.code, fund.name, fund.sector, fund.quality_score, np.nan),
        ], "normal"

    config = _engine_config()
    config.position_fn = bad_position
    with pytest.raises(ValueError, match="duplicate positioned fund code"):
        run_backtest(config, data)


def test_backtest_data_load_all_nav_honors_min_days_on_repeated_calls(monkeypatch) -> None:
    data = BacktestData(universe={"A": "A"})
    series = _nav({"2024-01-01": 1.0, "2024-01-02": 1.1, "2024-01-03": 1.2})
    calls: list[int] = []

    def fake_load_nav(code: str, min_days: int = 60):
        calls.append(min_days)
        if len(series) >= min_days:
            data.nav_cache[code] = series
        return data.nav_cache.get(code)

    monkeypatch.setattr(data, "load_nav", fake_load_nav)
    assert list(data.load_all_nav(min_days=3)) == ["A"]
    assert data.load_all_nav(min_days=4) == {}
    assert list(data.load_all_nav(min_days=2)) == ["A"]
    assert calls == [3]


def _factor_nav_data() -> dict[str, pd.Series]:
    dates = pd.date_range("2024-01-01", periods=6 * 31, freq="D")
    result: dict[str, pd.Series] = {}
    for index in range(50):
        series = pd.Series(
            1.0 + index * 0.001 + np.arange(len(dates)) * 0.0001,
            index=dates,
        )
        series.attrs.update(
            {
                "return_basis": "unit_nav_unadjusted_research_only",
                "nav_resolution": {"return_basis": "unit_nav_unadjusted_research_only"},
            }
        )
        result[f"F{index:02d}"] = series
    return result


def _patch_factor_fixture(monkeypatch: pytest.MonkeyPatch, nav_data: dict[str, pd.Series]) -> None:
    codes = sorted(nav_data)
    monkeypatch.setattr(wf, "load_all_nav", lambda *_args, **_kwargs: nav_data)
    monkeypatch.setattr(wf, "load_registered_factors", lambda: {"f1": {}})
    monkeypatch.setattr(wf, "compute_nav_factors", lambda *_args, **_kwargs: {"f1": 1.0})
    monkeypatch.setattr(
        wf,
        "compute_factor_matrix",
        lambda _nav, factor_names, as_of=None: pd.DataFrame(
            {factor_names[0]: np.arange(len(codes), dtype=float)}, index=codes
        ),
    )
    monkeypatch.setattr(
        wf,
        "compute_forward_returns",
        lambda _nav, start_date, _end_date: pd.Series(
            pd.Timestamp(start_date).month / 100.0 + np.arange(len(codes)) / 1000.0,
            index=codes,
        ),
    )


def test_factor_api_cli_shared_runner_and_dynamic_alias(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    nav_data = _factor_nav_data()
    _patch_factor_fixture(monkeypatch, nav_data)
    api = wf.walk_forward_backtest(
        nav_data,
        ["f1"],
        {"f1": {"mean_ic": 99}},
        train_months=2,
        test_months=1,
        top_k=3,
        scheme="equal",
        cost_bps=20.0,
    )
    alias = wf.walk_forward_backtest(
        nav_data,
        ["f1"],
        {},
        train_months=2,
        test_months=1,
        top_k=3,
        scheme="dynamic",
        cost_bps=20.0,
    )

    monkeypatch.setattr(wf, "OUT_DIR", tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "factor_walkforward.py",
            "--train", "2", "--test", "1", "--top", "3",
            "--min-nav", "1", "--scheme", "equal", "--stdout-json",
        ],
    )
    wf.main()
    cli = json.loads(capsys.readouterr().out)["results"][0]

    assert api["portfolio_returns"] == cli["portfolio_returns"]
    assert api["benchmark_returns"] == cli["benchmark_returns"]
    assert api["periods"] == cli["periods"]
    assert alias["canonical_scheme"] == "ic"
    assert alias["portfolio_returns"] == wf.walk_forward_backtest(
        nav_data, ["f1"], {}, train_months=2, test_months=1, top_k=3, scheme="ic", cost_bps=20.0
    )["portfolio_returns"]


def test_factor_all_does_not_emit_dynamic_duplicate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    nav_data = _factor_nav_data()
    _patch_factor_fixture(monkeypatch, nav_data)
    monkeypatch.setattr(wf, "OUT_DIR", tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        ["factor_walkforward.py", "--train", "2", "--test", "1", "--top", "3", "--min-nav", "1", "--scheme", "all", "--stdout-json"],
    )
    wf.main()
    schemes = [row["scheme"] for row in json.loads(capsys.readouterr().out)["results"]]
    assert schemes == ["fixed", "equal", "ic", "icir"]


def test_personal_replay_exposes_common_contract_fields() -> None:
    frame = pd.DataFrame(
        {"date": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-02-01"]), "unit_nav": [1.0, 1.1, 1.2]}
    )
    frame.attrs["return_basis"] = "unit_nav_unadjusted_research_only"
    result = calculate_personal_research_returns(
        frame,
        [100.0, 0.0, 0.0],
        fee_schedule=FeeSchedule(buy_rate=0.01, redemption_rate=0.02),
    )
    assert result["calculation_status"] == "RESEARCH_CONTRACT_VERIFIED"
    assert result["source_evidence_status"] == "not_proven"
    assert result["input_manifest_sha256"]
    assert result["gate_snapshot"]["gate_unlock"] is False
    assert result["gate_snapshot"]["production_allowed"] is False
    assert isinstance(result["daily_ledger"], list)
    assert result["daily_ledger"][0]["unit_nav"] == pytest.approx(1.0)
    assert result["period_ledger"] == result["lots"]


def test_generated_factor_artifact_passes_contract_checker(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys) -> None:
    nav_data = _factor_nav_data()
    _patch_factor_fixture(monkeypatch, nav_data)
    monkeypatch.setattr(wf, "OUT_DIR", tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        ["factor_walkforward.py", "--train", "2", "--test", "1", "--top", "3", "--min-nav", "1", "--scheme", "fixed"],
    )
    wf.main()
    capsys.readouterr()
    manifest_path = next(tmp_path.rglob("artifact_manifest.json"))
    summary = artifact_checker.build_result_artifact_summary(manifest_path)
    assert summary["status"] == artifact_checker.STATUS_CONTRACT_ONLY
    assert summary["factor_mining_allowed"] is False
    assert summary["optimization_allowed"] is False
    assert summary["shadow_allowed"] is False
    assert summary["production_allowed"] is False
