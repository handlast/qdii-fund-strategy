from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from core.config import BacktestConfig, StrategySpec
from core.metrics import NavBasisError, compute_daily_returns, validate_nav_aggregation_contract
from scripts import factor_walkforward as walkforward
from scripts.factor_walkforward import _stable_top_funds
from strategies.daily_strategy import run_strategy


def _contract_series(
    values: list[float],
    *,
    basis: str = "acc_nav_research_only",
    source_family: str = "fixture",
    source_version: str = "v1",
    dates: pd.DatetimeIndex | None = None,
) -> pd.Series:
    if dates is None:
        dates = pd.date_range("2024-01-01", periods=len(values), freq="D")
    series = pd.Series(values, index=dates, dtype=float)
    series.attrs["return_basis"] = basis
    series.attrs["source_metadata"] = {
        "source_id": "fixture-source",
        "source_family": source_family,
        "source_version": source_version,
        "currency": "CNY",
        "timezone": "Asia/Shanghai",
        "date_semantics": "fund_nav_date",
        "sha256": "a" * 64,
        "coverage_start": dates[0].strftime("%Y-%m-%d"),
        "coverage_end": dates[-1].strftime("%Y-%m-%d"),
    }
    series.attrs["nav_resolution"] = {"return_basis": basis}
    return series


def test_nav_contract_rejects_long_gaps_and_mixed_source_metadata() -> None:
    dates = pd.DatetimeIndex(["2024-01-01", "2024-02-17"])
    with pytest.raises(NavBasisError, match="maximum date gap"):
        validate_nav_aggregation_contract(
            {"A": _contract_series([1.0, 1.1], dates=dates)},
            context="fixture",
        )

    left = _contract_series([1.0, 1.1])
    right = _contract_series([1.0, 1.1], source_version="v2")
    with pytest.raises(NavBasisError, match="mixed source_version"):
        validate_nav_aggregation_contract({"A": left, "B": right}, context="fixture")


def test_nav_contract_requires_adjusted_semantics_proof() -> None:
    adjusted = _contract_series(
        [1.0, 1.1],
        basis="adjusted_nav_research_candidate",
    )
    with pytest.raises(NavBasisError, match="semantics proof"):
        validate_nav_aggregation_contract({"A": adjusted}, context="fixture")

    adjusted.attrs["source_metadata"]["adjusted_nav_semantics_proven"] = True
    result = validate_nav_aggregation_contract({"A": adjusted}, context="fixture")
    assert result["basis_by_code"] == {"A": "adjusted_nav_research_candidate"}


def test_long_internal_nav_gap_is_excluded_from_return_paths() -> None:
    series = pd.Series(
        [1.0, 1.01, 1.2],
        index=pd.DatetimeIndex(["2024-01-01", "2024-01-02", "2024-03-31"]),
        dtype=float,
    )
    assert compute_daily_returns(series, "2024-01-01", "2024-03-31").size == 0
    assert walkforward.compute_forward_returns(
        {"A": series}, "2024-01-02", "2024-03-31"
    ).empty


def test_daily_score_lag_zero_budget_and_unit_execution_nav() -> None:
    frame = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-01-01", "2024-01-02"]),
            "nav": [100.0, 200.0],
            "unit_nav": [1.0, 2.0],
            "acc_nav": [10.0, 20.0],
            "score": [10.0, 20.0],
            "execution_score": [10.0, 20.0],
        }
    )
    cfg = BacktestConfig(
        signal_lag_days=0,
        fund_nav_signal_lag_days=0,
        cash_budget=0.0,
    )
    _summary, daily = run_strategy(
        frame,
        StrategySpec(name="fixed", mode="fixed", fixed_amount=10.0),
        cfg,
    )
    assert daily["nav"].tolist() == [1.0, 2.0]
    assert daily["amount"].tolist() == [0.0, 0.0]

    with pytest.raises(ValueError, match="execution_score"):
        run_strategy(
            frame.assign(execution_score=[20.0, 10.0]),
            StrategySpec(name="fixed", mode="fixed", fixed_amount=10.0),
            cfg,
        )

    frame.attrs["execution_nav_basis"] = "acc_nav"
    with pytest.raises(ValueError, match="acc_nav"):
        run_strategy(
            frame,
            StrategySpec(name="fixed", mode="fixed", fixed_amount=10.0),
            cfg,
        )


def test_walkforward_top_k_requires_complete_rows_and_stable_ties() -> None:
    matrix = pd.DataFrame(
        {"b": [1.0, np.nan, 1.0], "a": [1.0, 1.0, 1.0]},
        index=["B", "A", "C"],
    )
    top, reason = _stable_top_funds(matrix, {"b": 0.5, "a": 0.5}, top_k=2)
    assert reason == ""
    assert top == ["B", "C"]


def test_dynamic_weights_use_monthly_point_in_time_ic(monkeypatch: pytest.MonkeyPatch) -> None:
    dates = pd.date_range("2024-01-01", periods=6 * 31, freq="D")
    nav_data = {
        f"F{index:02d}": _contract_series(
            list(np.linspace(1.0 + index / 100.0, 2.0 + index / 100.0, len(dates))),
            dates=dates,
        )
        for index in range(30)
    }
    factor_calls: list[pd.Timestamp] = []
    return_calls: list[tuple[pd.Timestamp, pd.Timestamp]] = []

    def factor_matrix(_nav_data, factor_names, as_of=None):
        factor_calls.append(pd.Timestamp(as_of))
        return pd.DataFrame(
            {factor_names[0]: np.arange(30, dtype=float)},
            index=sorted(nav_data),
        )

    def forward_returns(_nav_data, start_date, end_date):
        return_calls.append((pd.Timestamp(start_date), pd.Timestamp(end_date)))
        return pd.Series(np.arange(30, dtype=float) / 100.0, index=sorted(nav_data))

    monkeypatch.setattr(walkforward, "compute_factor_matrix", factor_matrix)
    monkeypatch.setattr(walkforward, "compute_forward_returns", forward_returns)
    monkeypatch.setattr(
        walkforward,
        "weight_by_train_ic",
        lambda *_args, **_kwargs: pytest.fail("legacy whole-training IC path used"),
    )

    result = walkforward.walk_forward_backtest(
        nav_data,
        ["factor"],
        {},
        train_months=3,
        test_months=1,
        top_k=1,
        scheme="dynamic",
    )

    assert result["n_periods"] == len(result["periods"]) == len(result["cumulative"])
    assert (pd.Timestamp("2024-02-01"), pd.Timestamp("2024-02-29")) in return_calls
    assert (pd.Timestamp("2024-03-01"), pd.Timestamp("2024-03-31")) in return_calls
