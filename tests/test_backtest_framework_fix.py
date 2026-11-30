from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from core.backtest import data as data_module
from core.backtest.data import (
    BacktestData,
    FundCandidate,
    FundDetail,
    PositionedFund,
    ScoredFund,
)
from core.backtest.engine import BacktestConfig, MonthResult, run_backtest
from core.backtest.report import print_summary, save_csv
from core.backtest.select import select_qdii, select_universe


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


def test_engine_keeps_absolute_subtotal_and_cash_exposure() -> None:
    nav = {
        code: _engine_nav(
            {
                "2023-12-31": 100.0,
                "2024-01-31": 100.0,
                "2024-02-29": 110.0,
            }
        )
        for code in ("A", "B")
    }
    data = BacktestData(universe={code: code for code in nav}, nav_cache=nav)
    data.load_signals = lambda *_args, **_kwargs: {}  # type: ignore[method-assign]
    data.load_holdings = lambda **_kwargs: pd.DataFrame()  # type: ignore[method-assign]

    def select_fn(_data, **_kwargs):
        return [
            FundCandidate(code=code, name=code, sector=None, match_method="fixture")
            for code in nav
        ]

    def score_fn(candidates, _data, _as_of, **_kwargs):
        return [ScoredFund(c.code, c.name, c.sector, 1.0) for c in candidates]

    def position_fn(funds, _data, **_kwargs):
        return [
            PositionedFund(f.code, f.name, f.sector, f.quality_score, 0.3)
            for f in funds
        ], "panic"

    config = BacktestConfig(
        name="absolute-exposure-fixture",
        date_range=("2024-01-01", "2024-01-31"),
        top_k=2,
        cost_bps=0.0,
        min_confidence=0.0,
        benchmark="equal_weight",
        select_fn=select_fn,
        score_fn=score_fn,
        position_fn=position_fn,
    )

    result = run_backtest(config, data)[0]

    assert result.metadata["current_weights"] == {
        "A": pytest.approx(0.3),
        "B": pytest.approx(0.3),
    }
    assert result.metadata["cash_weight"] == pytest.approx(0.4)


def test_load_signals_cache_is_bound_to_range_and_confidence(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    factor_dir = tmp_path / "factor"
    news_dir = tmp_path / "news"
    factor_dir.mkdir()
    news_dir.mkdir()
    for date in ("2024-01-15", "2026-01-15"):
        (factor_dir / f"{date}.json").write_text(
            json.dumps(
                {
                    "date": date,
                    "items": [
                        {
                            "sectors": ["科技"],
                            "adjusted_score": 1.0,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

    monkeypatch.setattr(data_module, "FACTOR_DAILY_DIR", factor_dir)
    monkeypatch.setattr(data_module, "NEWS_DAILY_DIR", news_dir)
    monkeypatch.setattr(
        "scripts._backtest_common.map_sectors_to_thematic",
        lambda sectors: sectors,
    )

    data = BacktestData()
    first = data.load_signals(("2024-01-01", "2024-12-31"), min_confidence=0.0)
    second = data.load_signals(("2026-01-01", "2026-12-31"), min_confidence=1.0)

    assert set(first) == {"2024-01"}
    assert set(second) == {"2026-01"}
    assert first is not second


class _SelectionData:
    def __init__(self, universe: dict[str, str]) -> None:
        self.universe = universe
        self.nav = {
            code: pd.Series(np.ones(40), index=pd.date_range("2024-01-01", periods=40))
            for code in universe
        }
        self.load_calls: list[dict[str, object]] = []

    def load_universe(self):
        return self.universe

    def load_all_nav(self, **kwargs):
        self.load_calls.append(kwargs)
        return self.nav


def test_selection_passes_requested_min_nav_days_to_loader() -> None:
    regular = _SelectionData({"A": "A股混合"})
    qdii = _SelectionData({"Q": "QDII全球"})

    assert [candidate.code for candidate in select_universe(regular, min_nav_days=30)] == ["A"]
    assert [candidate.code for candidate in select_qdii(qdii, min_nav_days=30)] == ["Q"]
    assert regular.load_calls == [{"min_days": 30}]
    assert qdii.load_calls == [{"min_days": 30}]


def test_load_nav_reloads_cached_series_when_min_days_increases(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    nav_dir = tmp_path / "nav"
    nav_dir.mkdir()
    (nav_dir / "000001.csv").write_text(
        "date,unit_nav\n"
        "2024-01-01,1.0\n"
        "2024-01-02,1.1\n"
        "2024-01-03,1.2\n",
        encoding="utf-8",
    )
    csv_path = nav_dir / "000001.csv"
    (nav_dir / "000001.metadata.json").write_text(
        json.dumps(
            {
                "source_id": "fixture",
                "source_family": "fixture",
                "source_version": "1",
                "currency": "CNY",
                "timezone": "Asia/Shanghai",
                "date_semantics": "valuation_date",
                "sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(),
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(data_module, "NAV_DIR", nav_dir)

    data = BacktestData()
    first = data.load_nav("000001", min_days=2)
    assert first is not None
    assert len(first) == 3

    reloaded = data.load_nav("000001", min_days=4)
    assert reloaded is None

    reloaded = data.load_nav("000001", min_days=3)
    assert reloaded is not None
    assert len(reloaded) == 3


def test_load_market_index_uses_historical_benchmark_close(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    benchmark_dir = tmp_path / "historical"
    (benchmark_dir / "nav").mkdir(parents=True)
    (benchmark_dir / "benchmark_csi300.csv").write_text(
        "date,close\n"
        "2024-01-02,100.0\n"
        "2024-01-03,101.0\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(data_module, "DATA_DIR", tmp_path)
    monkeypatch.setattr(data_module, "NAV_DIR", benchmark_dir / "nav")

    data = BacktestData()
    market = data.load_market_index()

    assert list(market.index) == list(pd.to_datetime(["2024-01-02", "2024-01-03"]))
    assert market.tolist() == [100.0, 101.0]


def test_report_labels_signal_and_return_month_and_blocks_incomplete_benchmark(
    tmp_path, capsys
) -> None:
    result = MonthResult(
        month="2024-01",
        strategy_return=0.1,
        benchmark_return=float("nan"),
        selected_funds=[
            FundDetail(
                signal_month="2024-01",
                return_month="2024-02",
                code="A",
                name="A",
                sector=None,
                quality_score=1.0,
                position_pct=0.3,
                forward_return=10.0,
                top_holdings="",
            )
        ],
        regime="panic",
        n_candidates=1,
        metadata={"holding_month": "2024-02"},
    )
    config = BacktestConfig(
        name="report-fixture",
        date_range=("2024-01-01", "2024-02-29"),
    )

    print_summary([result], config)
    output = capsys.readouterr().out
    assert "信号月" in output
    assert "收益月" in output
    assert "2024-01" in output
    assert "2024-02" in output
    assert "N/A" in output
    assert "nan" not in output.lower()
    assert "+nan" not in output.lower()
    assert "月度胜率" in output and "N/A" in output

    save_csv([result], tmp_path)
    summary = pd.read_csv(tmp_path / "summary.csv", keep_default_na=False)
    assert {"signal_month", "return_month"}.issubset(summary.columns)
    assert summary.loc[0, "signal_month"] == "2024-01"
    assert summary.loc[0, "return_month"] == "2024-02"
    assert summary.loc[0, "benchmark_return"] == "N/A"
    assert summary.loc[0, "excess_return"] == "N/A"
