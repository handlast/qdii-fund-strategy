"""Small, hand-computed regression cases for the backtest correctness audit."""

from __future__ import annotations

import hashlib
import json
import sys

import numpy as np
import pandas as pd
import pytest

from core.backtest.data import (
    BacktestData,
    FundCandidate,
    PolicySignal,
    PositionedFund,
    ScoredFund,
)
from core.backtest.engine import BacktestConfig, run_backtest
from core.config import BacktestConfig as DailyConfig, StrategySpec
from core.metrics import NavBasisError, compute_portfolio_daily_returns
from scripts import factor_walkforward as wf
from strategies.daily_strategy import run_strategy


def _engine_nav(values: dict[str, float]) -> pd.Series:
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


def test_unified_engine_uses_decision_to_month_end_and_full_turnover_cost() -> None:
    nav = {
        "A": _engine_nav(
            {
                "2023-12-31": 100.0,
                "2024-01-31": 220.0,
            }
        ),
        "B": _engine_nav(
            {
                "2023-12-31": 100.0,
                "2024-01-31": 110.0,
            }
        ),
    }
    data = BacktestData(universe={"A": "A", "B": "B"}, nav_cache=nav)
    data.load_signals = lambda *_args, **_kwargs: {}  # type: ignore[method-assign]
    data.load_holdings = lambda **_kwargs: pd.DataFrame()  # type: ignore[method-assign]

    def select_fn(_data, **_kwargs):
        return [
            FundCandidate(code="A", name="A", sector=None, match_method="fixture"),
            FundCandidate(code="B", name="B", sector=None, match_method="fixture"),
        ]

    def score_fn(candidates, _data, _as_of, **_kwargs):
        return [
            ScoredFund(code=c.code, name=c.name, sector=c.sector, quality_score=1.0)
            for c in candidates
        ]

    def position_fn(funds, _data, **_kwargs):
        return [
            PositionedFund(
                code=f.code,
                name=f.name,
                sector=f.sector,
                quality_score=f.quality_score,
                position_pct=0.25 if f.code == "A" else 0.75,
            )
            for f in funds
        ], "normal"

    result = run_backtest(
        BacktestConfig(
            name="fixture",
            date_range=("2024-01-01", "2024-01-31"),
            top_k=2,
            cost_bps=100.0,
            select_fn=select_fn,
            score_fn=score_fn,
            position_fn=position_fn,
        ),
        data,
    )[0]

    # A: 120%, B: 10%; weighted return 37.5%; one-time 1% cost.
    assert result.strategy_return == pytest.approx(0.365)
    # Benchmark uses the exact same decision-to-month-end interval.
    assert result.benchmark_return == pytest.approx(0.65)
    assert result.selected_funds[0].forward_return == pytest.approx(120.0)
    assert result.metadata["previous_holdings"] == []
    assert result.metadata["current_holdings"] == ["A", "B"]
    assert result.metadata["new_holdings"] == ["A", "B"]
    assert result.metadata["gross_strategy_return"] == pytest.approx(0.375)
    assert result.metadata["cost_basis"] == {
        "method": "full_weight_turnover",
        "cost_bps": 100.0,
        "turnover": pytest.approx(1.0),
        "cost_return": pytest.approx(-0.01),
    }


def test_unified_engine_resets_previous_holdings_after_empty_cycle() -> None:
    nav = {
        "A": _engine_nav(
            {
                "2023-12-31": 100.0,
                "2024-01-31": 100.0,
                "2024-02-29": 110.0,
                "2024-03-31": 110.0,
                "2024-04-30": 120.0,
            }
        )
    }
    data = BacktestData(universe={"A": "A"}, nav_cache=nav)
    data.load_signals = lambda *_args, **_kwargs: {}  # type: ignore[method-assign]
    data.load_holdings = lambda **_kwargs: pd.DataFrame()  # type: ignore[method-assign]

    def select_fn(_data, as_of=None, **_kwargs):
        # Jan and Mar have a position; Feb is an intentionally empty cycle.
        if str(as_of).startswith("2023-12"):
            return [FundCandidate("A", "A", None, "fixture")]
        if str(as_of).startswith("2024-01"):
            return []
        return [FundCandidate("A", "A", None, "fixture")]

    def score_fn(candidates, _data, _as_of, **_kwargs):
        return [ScoredFund(c.code, c.name, c.sector, 1.0) for c in candidates]

    def position_fn(funds, _data, **_kwargs):
        return [PositionedFund(f.code, f.name, f.sector, f.quality_score, 1.0) for f in funds], "normal"

    results = run_backtest(
        BacktestConfig(
            name="empty-cycle",
            date_range=("2024-01-01", "2024-03-31"),
            top_k=1,
            cost_bps=100.0,
            select_fn=select_fn,
            score_fn=score_fn,
            position_fn=position_fn,
        ),
        data,
    )

    assert [row.month for row in results] == ["2024-01", "2024-02", "2024-03"]
    assert results[1].metadata["cycle_status"] == "cash"
    # The March signal re-enters after the February empty cycle, so it pays 1%;
    # the decision-to-month-end NAV is flat in the newly entered holding month.
    assert results[-1].strategy_return == pytest.approx(-0.01)


def test_unified_engine_does_not_skip_calendar_months_for_sparse_signals() -> None:
    nav = {
        "A": _engine_nav(
            {
                "2023-12-31": 100.0,
                "2024-01-31": 110.0,
                "2024-02-29": 110.0,
                "2024-03-31": 110.0,
                "2024-04-30": 120.0,
            }
        )
    }
    data = BacktestData(universe={"A": "A"}, nav_cache=nav)
    data.load_signals = lambda *_args, **_kwargs: {  # type: ignore[method-assign]
        "2024-01": PolicySignal("2024-01", (), 0.0, 1, 1.0)
    }
    data.load_holdings = lambda **_kwargs: pd.DataFrame()  # type: ignore[method-assign]

    def select_fn(_data, as_of=None, **_kwargs):
        # The missing February signal must still be processed as an empty cycle.
        if str(as_of).startswith("2024-01"):
            return []
        return [FundCandidate("A", "A", None, "fixture")]

    def score_fn(candidates, _data, _as_of, **_kwargs):
        return [ScoredFund(c.code, c.name, c.sector, 1.0) for c in candidates]

    def position_fn(funds, _data, **_kwargs):
        return [PositionedFund(f.code, f.name, f.sector, f.quality_score, 1.0) for f in funds], "normal"

    results = run_backtest(
        BacktestConfig(
            name="sparse-signals",
            date_range=("2024-01-01", "2024-03-31"),
            top_k=1,
            cost_bps=100.0,
            select_fn=select_fn,
            score_fn=score_fn,
            position_fn=position_fn,
        ),
        data,
    )

    assert [row.month for row in results] == ["2024-01", "2024-02", "2024-03"]
    assert results[1].metadata["cash_reason"] == "no_candidates"
    # The March signal re-enters after the February empty cycle and is measured
    # from the February month-end decision date to the March month-end NAV.
    assert results[-1].strategy_return == pytest.approx(-0.01)


def test_unified_engine_rejects_mixed_nav_basis() -> None:
    nav_a = _engine_nav({"2024-01-31": 1.0, "2024-02-29": 1.1})
    nav_b = _engine_nav({"2024-01-31": 1.0, "2024-02-29": 1.1})
    nav_b.attrs["return_basis"] = "acc_nav_research_only"
    data = BacktestData(
        universe={"A": "A", "B": "B"},
        nav_cache={"A": nav_a, "B": nav_b},
    )
    data.load_signals = lambda *_args, **_kwargs: {}  # type: ignore[method-assign]

    assert run_backtest(
        BacktestConfig(
            name="mixed-basis",
            date_range=("2024-01-01", "2024-01-31"),
            top_k=1,
            select_fn=lambda *_args, **_kwargs: [],
            score_fn=lambda *_args, **_kwargs: [],
            position_fn=lambda *_args, **_kwargs: ([], "normal"),
        ),
        data,
    ) == []


def _wf_nav_data(months: int = 6, funds: int = 30) -> dict[str, pd.Series]:
    dates = pd.date_range("2024-01-01", periods=months * 31, freq="D")
    result: dict[str, pd.Series] = {}
    for index in range(funds):
        series = pd.Series(1.0 + index * 0.001 + np.arange(len(dates)) * 0.0001, index=dates)
        series.attrs["nav_resolution"] = {"return_basis": "acc_nav_research_only"}
        result[f"F{index:02d}"] = series
    return result


def test_walkforward_uses_complete_non_overlapping_month_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    nav_data = _wf_nav_data()
    codes = list(nav_data)
    factor_calls: list[pd.Timestamp] = []
    return_calls: list[tuple[pd.Timestamp, pd.Timestamp]] = []

    def fake_factor_matrix(_nav_data, factor_names, as_of=None):
        factor_calls.append(pd.Timestamp(as_of))
        return pd.DataFrame({factor_names[0]: np.arange(len(codes), dtype=float)}, index=codes)

    def fake_forward_returns(_nav_data, start_date, end_date):
        return_calls.append((pd.Timestamp(start_date), pd.Timestamp(end_date)))
        return pd.Series(np.arange(len(codes), dtype=float) / 100.0, index=codes)

    monkeypatch.setattr(wf, "compute_factor_matrix", fake_factor_matrix)
    monkeypatch.setattr(wf, "compute_forward_returns", fake_forward_returns)

    result = wf.walk_forward_backtest(
        nav_data,
        ["factor"],
        {},
        train_months=2,
        test_months=2,
        top_k=3,
        scheme="equal",
    )

    assert result["periods"][0]["train"] == "2024-01-01~2024-02-29"
    assert result["periods"][0]["test"] == "2024-03-01~2024-04-30"
    assert any(
        start == pd.Timestamp("2024-03-01") and end == pd.Timestamp("2024-04-30")
        for start, end in return_calls
    )
    assert factor_calls[0] == pd.Timestamp("2024-02-29")
    assert factor_calls[1] == pd.Timestamp("2024-04-30")


def test_walkforward_fixed_control_matches_benchmark_without_factor_ranking(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nav_data = _wf_nav_data(months=6)
    for series in nav_data.values():
        series.attrs["nav_resolution"] = {
            "return_basis": "unit_nav_unadjusted_research_only"
        }
    codes = sorted(nav_data)

    def fail_factor_path(*_args, **_kwargs):
        pytest.fail("fixed control must not call factor or ranking logic")

    monkeypatch.setattr(wf, "compute_factor_matrix", fail_factor_path)
    monkeypatch.setattr(wf, "_weights_for_scheme", fail_factor_path)
    monkeypatch.setattr(wf, "_stable_top_funds", fail_factor_path)
    monkeypatch.setattr(
        wf,
        "compute_forward_returns",
        lambda _nav_data, start_date, _end_date: pd.Series(
            pd.Timestamp(start_date).month / 100.0 + np.arange(len(codes)) / 1000.0,
            index=codes,
        ),
    )

    result = wf.walk_forward_backtest(
        nav_data,
        ["factor_that_must_not_run"],
        {},
        train_months=2,
        test_months=2,
        top_k=1,
        scheme="fixed",
    )

    assert result["n_factors"] == 0
    assert result["portfolio_returns"][0] == pytest.approx(
        result["benchmark_returns"][0] - 0.002
    )
    assert result["portfolio_returns"][1:] == result["benchmark_returns"][1:]
    assert result["alpha_total"] < 0.0
    assert all(period["n_funds"] == len(codes) for period in result["periods"])
    assert all(period["included_codes"] == codes for period in result["periods"])
    assert all(period["omitted_codes"] == [] for period in result["periods"])
    assert result["status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert result["research_only"] is True
    assert result["production_allowed"] is False
    assert result["gate_snapshot"]["gate_unlock"] is False


def test_walkforward_future_perturbation_does_not_change_prior_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dates = pd.date_range("2023-01-01", periods=24 * 31, freq="D")
    base: dict[str, pd.Series] = {}
    for index in range(30):
        series = pd.Series(
            1.0 + index * 0.01 + np.arange(len(dates)) * 0.001,
            index=dates,
        )
        series.attrs["nav_resolution"] = {"return_basis": "acc_nav_research_only"}
        base[f"F{index:02d}"] = series

    monkeypatch.setattr(
        wf,
        "compute_nav_factors",
        lambda values, min_nav=120: {"factor": float(values[-1])},
    )

    def run(nav_data: dict[str, pd.Series]) -> dict:
        return wf.walk_forward_backtest(
            nav_data,
            ["factor"],
            {},
            train_months=6,
            test_months=2,
            top_k=1,
            scheme="equal",
        )

    perturbed = {code: series.copy() for code, series in base.items()}
    cutoff = pd.Timestamp("2023-06-30")
    for series in perturbed.values():
        series.loc[series.index > cutoff] += 1000.0
        series.attrs["nav_resolution"] = {"return_basis": "acc_nav_research_only"}

    original = run(base)
    changed_future = run(perturbed)
    assert original["periods"][0]["included_codes"] == changed_future["periods"][0]["included_codes"]


def test_walkforward_ic_weights_do_not_read_global_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    nav_data = _wf_nav_data()
    codes = list(nav_data)

    def fake_factor_matrix(_nav_data, factor_names, as_of=None):
        del as_of
        values = np.arange(len(codes), dtype=float)
        return pd.DataFrame({factor_names[0]: values, factor_names[1]: values[::-1]}, index=codes)

    def fake_forward_returns(_nav_data, _start_date, _end_date):
        return pd.Series(np.arange(len(codes), dtype=float), index=codes)

    monkeypatch.setattr(wf, "compute_factor_matrix", fake_factor_matrix)
    monkeypatch.setattr(wf, "compute_forward_returns", fake_forward_returns)
    monkeypatch.setattr(
        wf,
        "weight_ic",
        lambda *_args, **_kwargs: pytest.fail("global registry weights used in walk-forward"),
    )

    result_a = wf.walk_forward_backtest(
        nav_data,
        ["f1", "f2"],
        {"f1": {"mean_ic": 1.0}, "f2": {"mean_ic": 0.0}},
        train_months=3,
        test_months=2,
        top_k=1,
        scheme="ic",
    )
    result_b = wf.walk_forward_backtest(
        nav_data,
        ["f1", "f2"],
        {"f1": {"mean_ic": 0.0}, "f2": {"mean_ic": 1.0}},
        train_months=3,
        test_months=2,
        top_k=1,
        scheme="ic",
    )

    assert result_a["periods"] == result_b["periods"]


def test_walkforward_excludes_nonfinite_test_returns_from_benchmark(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    nav_data = _wf_nav_data()
    codes = list(nav_data)

    monkeypatch.setattr(
        wf,
        "compute_factor_matrix",
        lambda _nav_data, factor_names, as_of=None: pd.DataFrame(
            {factor_names[0]: np.arange(len(codes), dtype=float)}, index=codes
        ),
    )

    def fake_forward_returns(_nav_data, start_date, _end_date):
        values = np.arange(len(codes), dtype=float) / 100.0
        if pd.Timestamp(start_date) == pd.Timestamp("2024-03-01"):
            values[0] = np.nan
        return pd.Series(values, index=codes)

    monkeypatch.setattr(wf, "compute_forward_returns", fake_forward_returns)
    result = wf.walk_forward_backtest(
        nav_data,
        ["factor"],
        {},
        train_months=2,
        test_months=2,
        top_k=1,
        scheme="equal",
    )

    assert result["periods"][0]["n_universe"] == len(codes) - 1
    assert result["periods"][0]["bench_ret"] == pytest.approx(0.15)


def test_daily_dca_manual_cashflow_fee_and_twr() -> None:
    scored = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03"]),
            "nav": ["10.0", "11.0", "10.0"],
            "score": [100.0, 100.0, 100.0],
        }
    )
    summary, daily = run_strategy(
        scored,
        StrategySpec(name="fixed", mode="fixed", fixed_amount=100.0),
        DailyConfig(fee_rate=0.01),
    )

    assert daily["amount"].tolist() == pytest.approx([100.0, 100.0, 100.0])
    assert daily["fee"].tolist() == pytest.approx([1.0, 1.0, 1.0])
    assert daily["cash_flow"].sum() == pytest.approx(303.0)
    assert daily["invested"].iloc[-1] == pytest.approx(303.0)
    assert daily["market_value"].iloc[-1] == pytest.approx(290.9090909091)
    assert daily.loc[0, "portfolio_return"] == pytest.approx(-0.01)
    assert daily.loc[1, "portfolio_return"] == pytest.approx(0.045)
    day_three_return = (210.0 * (10.0 / 11.0) - 210.0 - 1.0) / 310.0
    assert daily.loc[2, "portfolio_return"] == pytest.approx(day_three_return)
    assert summary["总收益率"] == pytest.approx(290.9090909091 / 303.0 - 1.0)
    assert summary["时间加权收益率"] == pytest.approx(
        (1 - 0.01) * 1.045 * (1 + day_three_return) - 1.0
    )


def test_daily_cash_budget_includes_fee_without_overspending() -> None:
    scored = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-02"]),
            "nav": [10.0, 10.0],
            "score": [100.0, 100.0],
        }
    )
    _summary, daily = run_strategy(
        scored,
        StrategySpec(name="fixed", mode="fixed", fixed_amount=100.0),
        DailyConfig(fee_rate=0.01, cash_budget=101.0),
    )

    assert daily["amount"].tolist() == pytest.approx([100.0, 0.0])
    assert daily["cash_flow"].sum() == pytest.approx(101.0)
    assert daily["budget_remaining"].iloc[-1] == pytest.approx(0.0)


def test_daily_input_rejects_duplicate_dates() -> None:
    scored = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-01"]),
            "nav": [10.0, 10.1],
            "score": [50.0, 50.0],
        }
    )
    with pytest.raises(ValueError, match="strictly increasing"):
        run_strategy(scored, StrategySpec(name="fixed", mode="fixed", fixed_amount=10.0), DailyConfig())


def test_daily_input_rejects_nonfinite_fee() -> None:
    scored = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01"]),
            "nav": [10.0],
            "score": [50.0],
        }
    )
    with pytest.raises(ValueError, match="finite and non-negative"):
        run_strategy(
            scored,
            StrategySpec(name="fixed", mode="fixed", fixed_amount=10.0),
            DailyConfig(fee_rate=float("nan")),
        )


def _basis_series(basis: str) -> pd.Series:
    series = pd.Series(np.linspace(1.0, 2.0, 20), index=pd.bdate_range("2024-01-01", periods=20))
    series.attrs["nav_resolution"] = {"return_basis": basis}
    return series


def test_portfolio_returns_reject_mixed_or_undeclared_nav_basis() -> None:
    with pytest.raises(NavBasisError, match="mixed NAV bases"):
        compute_portfolio_daily_returns(
            ["ACC", "UNIT"],
            {"ACC": _basis_series("acc_nav_research_only"), "UNIT": _basis_series("unit_nav_unadjusted_research_only")},
            "2024-01-01",
            "2024-02-01",
        )

    with pytest.raises(NavBasisError, match="metadata"):
        compute_portfolio_daily_returns(
            ["UNKNOWN"],
            {"UNKNOWN": pd.Series(np.linspace(1.0, 2.0, 20), index=pd.bdate_range("2024-01-01", periods=20))},
            "2024-01-01",
            "2024-02-01",
        )


def test_walkforward_result_is_reproducible_after_normalization(monkeypatch: pytest.MonkeyPatch) -> None:
    nav_data = _wf_nav_data()
    codes = list(nav_data)

    monkeypatch.setattr(
        wf,
        "compute_factor_matrix",
        lambda _nav_data, factor_names, as_of=None: pd.DataFrame(
            {factor_names[0]: np.arange(len(codes), dtype=float)}, index=codes
        ),
    )
    monkeypatch.setattr(
        wf,
        "compute_forward_returns",
        lambda _nav_data, _start_date, _end_date: pd.Series(
            np.arange(len(codes), dtype=float) / 100.0, index=codes
        ),
    )

    def run_once() -> str:
        result = wf.walk_forward_backtest(
            nav_data,
            ["factor"],
            {},
            train_months=2,
            test_months=2,
            top_k=3,
            scheme="equal",
        )
        normalized = json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    assert run_once() == run_once()


def test_walkforward_main_aligns_benchmark_to_each_scheme_period(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    dates = pd.date_range("2024-01-01", "2024-04-30", freq="D")
    nav_data = {}
    for index in range(50):
        series = pd.Series(1.0 + np.arange(len(dates)) * 0.0001, index=dates)
        series.attrs["nav_resolution"] = {"return_basis": "unit_nav_unadjusted_research_only"}
        nav_data[f"F{index:02d}"] = series
    codes = list(nav_data)

    monkeypatch.setattr(wf, "load_all_nav", lambda *_args, **_kwargs: nav_data)
    monkeypatch.setattr(wf, "load_registered_factors", lambda: {"f1": {}})
    monkeypatch.setattr(
        wf,
        "compute_nav_factors",
        lambda *_args, **_kwargs: {"f1": 1.0},
    )
    monkeypatch.setattr(
        wf,
        "compute_factor_matrix",
        lambda _nav_data, factor_names, as_of=None: pd.DataFrame(
            {factor_names[0]: np.arange(len(codes), dtype=float)}, index=codes
        ),
    )

    def fake_forward_returns(_nav_data, start_date, _end_date):
        values = {1: 0.05, 2: 0.1, 3: 0.2, 4: 0.3}
        return pd.Series(values[pd.Timestamp(start_date).month], index=codes, dtype=float)

    monkeypatch.setattr(wf, "compute_forward_returns", fake_forward_returns)
    monkeypatch.setattr(wf, "weight_equal", lambda factor_names: {factor_names[0]: 1.0})
    monkeypatch.setattr(
        wf,
        "_weight_by_train_period_ic",
        lambda _nav_data, factor_names, _train_start, _train_end, _scheme: {factor_names[0]: 1.0},
    )
    dynamic_calls = {"count": 0}

    def dynamic_weights(_factor_matrix, _returns, factor_names):
        dynamic_calls["count"] += 1
        if dynamic_calls["count"] == 1:
            return {}
        return {factor_names[0]: 1.0}

    monkeypatch.setattr(wf, "weight_by_train_ic", dynamic_weights)
    output_dir = tmp_path / "walkforward"
    monkeypatch.setattr(wf, "OUT_DIR", output_dir)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "factor_walkforward.py",
            "--train",
            "1",
            "--test",
            "1",
            "--top",
            "1",
            "--min-nav",
            "1",
            "--scheme",
            "all",
        ],
    )

    wf.main()

    payload = json.loads((output_dir / "walkforward_results.json").read_text(encoding="utf-8"))
    results = {row["scheme"]: row for row in payload["results"]}
    assert [row["scheme"] for row in payload["results"]] == [
        "fixed",
        "equal",
        "ic",
        "icir",
    ]
    run_record = json.loads((output_dir / "walkforward_run_record.json").read_text(encoding="utf-8"))
    assert payload["research_only"] is True
    assert payload["production_allowed"] is False
    assert payload["gate_snapshot"]["gate_unlock"] is False
    assert "run_at" not in payload
    assert "run_at" in run_record
    # Every scheme shares the canonical February+March+April benchmark.
    assert results["ic"]["benchmark_return"] == pytest.approx(0.716, abs=1e-4)
    assert results["fixed"]["n_factors"] == 0
    assert results["fixed"]["period_returns"][0] == pytest.approx(
        results["fixed"]["period_benchmark_returns"][0] - 0.002
    )
    assert results["fixed"]["period_returns"][1:] == results["fixed"]["period_benchmark_returns"][1:]
    assert results["fixed"]["alpha_total"] < 0.0
