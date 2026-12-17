from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest


ROOT = Path(__file__).resolve().parent.parent


def test_ic_zero_is_valid_but_invalid_input_is_nan() -> None:
    from core.ic_engine import compute_ic

    assert compute_ic([1, 2, 3, 4, 5], [1, 5, 4, 3, 2]) == pytest.approx(0.0)
    assert np.isnan(compute_ic([1, 2, 3, 4], [1, 2, 3, 4]))
    assert np.isnan(compute_ic([1, 1, 1, 1, 1], [1, 2, 3, 4, 5]))


def test_walkforward_excludes_boundary_month(monkeypatch) -> None:
    import core.walkforward as walkforward

    dates = pd.date_range("2023-10-01", "2024-03-31", freq="D")
    nav = {
        str(i): pd.Series(np.arange(len(dates), dtype=float) + i, index=dates)
        for i in range(3)
    }
    monkeypatch.setattr(
        walkforward,
        "compute_nav_factors",
        lambda values, min_nav=120: {"factor": float(values[-1])},
    )

    ics = walkforward.compute_factor_ic_series(
        list(nav), nav, "factor", "2024-01-01", "2024-03-31"
    )
    assert len(ics) == 2


def test_walkforward_uses_prior_nav_for_signal_and_current_nav_for_execution(
    monkeypatch,
) -> None:
    import core.walkforward as walkforward
    from core.trading.executor import TradingConfig
    from core.trading.signal import DailySignal

    dates = pd.date_range("2024-01-01", periods=131, freq="D")
    nav = pd.DataFrame({"date": dates, "nav": np.arange(1.0, 132.0)})
    nav.attrs.update(
        {
            "return_nav_selection": {"return_basis": "unit_nav_unadjusted"},
            "source_metadata": {"source_id": "synthetic-test", "source_version": "v1"},
            "gate_snapshot": {
                "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
                "gate_unlock": False,
                "production_allowed": False,
            },
        }
    )
    weights = walkforward.DualWeights({"mom_1m": 1.0}, {"max_dd": -1.0}, [], [], [])
    score_end_dates: list[pd.Timestamp] = []
    execution_navs: list[float] = []

    monkeypatch.setattr(walkforward, "load_fund_nav", lambda code: nav)
    monkeypatch.setattr(
        walkforward, "select_dual_weights", lambda *args, **kwargs: weights
    )
    monkeypatch.setattr(
        walkforward,
        "compute_daily_factor_score",
        lambda series, *args, **kwargs: (
            score_end_dates.append(series.index.max()) or 1.0
        ),
    )
    monkeypatch.setattr(
        walkforward,
        "normalize_factor_scores",
        lambda scores: {code: 1.0 for code in scores},
    )
    monkeypatch.setattr(
        walkforward,
        "generate_dual_signal",
        lambda **kwargs: DailySignal(
            kwargs["code"], kwargs["date"], "buy", 10.0, 0.0, "test", 1.0, 0.0
        ),
    )
    monkeypatch.setattr(
        walkforward,
        "execute_daily",
        lambda portfolio, signals, config, navs, initial_cash: (
            execution_navs.append(navs["a"]) or []
        ),
    )

    walkforward.run_walkforward(
        ["a"],
        (dates[0].date().isoformat(), dates[-1].date().isoformat()),
        TradingConfig(),
        train_days=120,
        test_days=3,
    )

    assert score_end_dates[0] == dates[119]
    assert execution_navs[0] == 121.0


def test_hurst_panel_uses_as_of_history(monkeypatch) -> None:
    import core.factor_utils as factor_utils
    import scripts.custom_factors as custom_factors
    from core.ic_engine import build_nav_factor_panels

    dates = pd.date_range("2024-01-01", periods=6, freq="D")
    nav_data = {
        "000001": pd.DataFrame({"date": dates, "nav": np.arange(1, 7, dtype=float)}),
        "000002": pd.DataFrame({"date": dates, "nav": np.arange(2, 8, dtype=float)}),
    }
    for code, frame in nav_data.items():
        frame.attrs.update(
            {
                "return_nav_selection": {"return_basis": "unit_nav_unadjusted"},
                "source_metadata": {
                    "source_id": f"synthetic-test:{code}",
                    "source_version": "v1",
                },
                "gate_snapshot": {
                    "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
                    "gate_unlock": False,
                    "production_allowed": False,
                },
            }
        )
    seen: list[list[float]] = []
    monkeypatch.setattr(factor_utils, "_hurst_dfa", lambda returns: float(len(returns)))
    monkeypatch.setattr(
        factor_utils,
        "_compute_nav_factors_vectorized",
        lambda nav, dd, hurst: seen.append(hurst.tolist()) or {"hurst": hurst},
    )
    monkeypatch.setattr(factor_utils, "compute_composite_factors", lambda factors: {})
    monkeypatch.setattr(custom_factors, "compute_custom_factors", lambda df, dt: {})

    build_nav_factor_panels(nav_data, [dates[2], dates[5]], min_nav=3)
    assert len(seen) == 2
    assert seen[0] == [2.0, 2.0]
    assert seen[1] == [5.0, 5.0]


def test_nav_factor_panels_exclude_funds_below_min_history() -> None:
    from core.ic_engine import build_nav_factor_panels

    dates = pd.date_range("2024-01-01", periods=300, freq="D")
    nav_data = {
        "full": pd.DataFrame({"date": dates, "nav": np.linspace(1.0, 2.0, len(dates))}),
        "late": pd.DataFrame({"date": dates[200:], "nav": np.linspace(1.0, 1.2, 100)}),
    }
    for code, frame in nav_data.items():
        frame.attrs.update(
            {
                "return_nav_selection": {"return_basis": "unit_nav_unadjusted"},
                "source_metadata": {
                    "source_id": f"synthetic-test:{code}",
                    "source_version": "v1",
                },
                "gate_snapshot": {
                    "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
                    "gate_unlock": False,
                    "production_allowed": False,
                },
            }
        )

    panels, _ = build_nav_factor_panels(nav_data, [dates[-1]], min_nav=252)

    assert "late" not in panels["mom_1m"].get(dates[-1], {})


def test_nav_factor_panels_normalize_dates_and_drop_nonfinite_custom_values(
    monkeypatch,
) -> None:
    import core.factor_utils as factor_utils
    import scripts.custom_factors as custom_factors
    from core.ic_engine import build_nav_factor_panels

    dates = pd.date_range("2024-01-01 12:00", periods=4, freq="D")
    frame = pd.DataFrame({"date": dates, "nav": [1.0, 1.1, 1.2, 1.3]})
    frame.attrs.update(
        {
            "return_nav_selection": {"return_basis": "unit_nav_unadjusted"},
            "source_metadata": {
                "source_id": "synthetic-test:custom",
                "source_version": "v1",
            },
            "gate_snapshot": {
                "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
                "gate_unlock": False,
                "production_allowed": False,
            },
        }
    )
    seen_dates: list[list[pd.Timestamp]] = []
    monkeypatch.setattr(
        factor_utils, "compute_nav_factors", lambda values: {"nav_test": 0.0}
    )
    monkeypatch.setattr(
        factor_utils,
        "_compute_nav_factors_vectorized",
        lambda nav, dd, hurst: {},
    )
    monkeypatch.setattr(factor_utils, "_hurst_dfa", lambda returns: 0.5)
    monkeypatch.setattr(factor_utils, "compute_composite_factors", lambda factors: {})

    def fake_custom_factors(sub_df: pd.DataFrame, dt: pd.Timestamp) -> dict[str, float]:
        seen_dates.append(sub_df["date"].tolist())
        return {"nav_skewness": 1.5, "nav_recovery_days": np.inf}

    monkeypatch.setattr(custom_factors, "compute_custom_factors", fake_custom_factors)

    panels, _ = build_nav_factor_panels(
        {"custom": frame},
        [pd.Timestamp("2024-01-03 15:00")],
        min_nav=2,
    )

    factor_date = pd.Timestamp("2024-01-03")
    assert seen_dates == [list(pd.date_range("2024-01-01", periods=3, freq="D"))]
    assert panels["nav_skewness"][factor_date]["custom"] == pytest.approx(1.5)
    assert "custom" not in panels["nav_recovery_days"].get(factor_date, {})


def test_hurst_dfa_flat_series_uses_finite_default() -> None:
    from core.factor_utils import _hurst_dfa

    assert _hurst_dfa(np.zeros(200)) == pytest.approx(0.5)


def test_tencent_amount_is_volume_only(monkeypatch) -> None:
    from scripts import market_fetch

    class FakeAk:
        @staticmethod
        def stock_zh_a_hist_tx(**kwargs):
            return pd.DataFrame(
                {
                    "date": ["2024-01-02"],
                    "open": [10.0],
                    "close": [10.2],
                    "high": [10.3],
                    "low": [9.9],
                    "amount": [906890],
                }
            )

    monkeypatch.setattr(market_fetch, "_akshare", lambda: FakeAk())
    row = market_fetch._fetch_stock_kline_tx("000001", "20240101", "20240103")[0]
    assert row["volume"] == 906890
    assert row["amount"] == 0.0


def test_rolling_drawdown_uses_four_points_over_three_month_window() -> None:
    from core.regime import _calc_max_dd_3m

    result = _calc_max_dd_3m(pd.Series([100.0, 80.0, 70.0, 60.0]))
    assert result.iloc[:3].isna().all()
    assert result.iloc[3] == pytest.approx(-40.0)


def test_rolling_drawdown_ignores_interior_missing_value() -> None:
    from core.regime import _calc_max_dd_3m

    result = _calc_max_dd_3m(pd.Series([100.0, np.nan, 70.0, 90.0]))
    assert result.iloc[:3].isna().all()
    assert result.iloc[3] == pytest.approx(-30.0)


def test_explicit_provider_uses_its_model() -> None:
    from core.llm_provider import get_model

    assert get_model("deepseek") == "deepseek-v4-pro"


def test_explicit_provider_uses_its_own_api_key(monkeypatch) -> None:
    from core import llm_provider

    monkeypatch.setenv("LLM_API_KEY", "generic-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anthropic-key")
    assert llm_provider._get("api_key", "anthropic") == "anthropic-key"


def test_malformed_llm_fields_are_normalized() -> None:
    from core.extraction.llm_extractors import PolicyLLMExtractor

    item = PolicyLLMExtractor()._build_item(
        {"title": "test"},
        {
            "is_real": "true",
            "score": "nan",
            "direction": [],
            "duration": None,
            "impacts": [None, {"sector": "电子", "score": "999"}],
        },
    )
    assert item["score"] == 0.0
    assert item["is_real"] is True
    assert item["direction"] == "neutral"
    assert item["impacts"] == [{"sector": "电子", "score": 3}]


def test_malformed_llm_is_real_value_is_rejected() -> None:
    from core.extraction.llm_extractors import PolicyLLMExtractor

    item = PolicyLLMExtractor()._build_item(
        {"title": "test"},
        {
            "is_real": {"malformed": True},
            "score": 1,
            "direction": "neutral",
            "impacts": [],
        },
    )

    assert item["is_real"] is False


def test_staggered_fund_start_keeps_cash(monkeypatch) -> None:
    import core.benchmark as benchmark

    dates_a = pd.date_range("2024-01-01", periods=30, freq="D")
    dates_b = pd.date_range("2024-01-15", periods=30, freq="D")
    series = {
        "a": pd.Series(
            np.r_[np.linspace(1.0, 1.1, 15), np.full(15, 1.1)], index=dates_a
        ),
        "b": pd.Series(1.0, index=dates_b),
    }
    monkeypatch.setattr(benchmark, "load_nav_series", lambda code: series[code])

    result = benchmark.buy_and_hold_return(
        ["a", "b"], ("2024-01-01", "2024-02-13"), initial_cash=1000
    )
    assert result.total_return == pytest.approx(0.05)


def test_gp_parser_rejects_trailing_tokens() -> None:
    from core.gp_parser import parse_expression

    parse_expression("add(1,2)")
    with pytest.raises(ValueError, match="trailing tokens"):
        parse_expression("add(1,2) garbage")


def test_credentials_are_not_in_source_and_env_is_ignored() -> None:
    patterns = [
        re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{16,}"),
        re.compile(r"[0-9a-f]{32}\.[A-Za-z0-9_-]{8,}"),
    ]
    excluded = {
        ".git",
        ".pytest_cache",
        "_libs",
        "archive-v0",
        "data",
        "logs",
        "results",
        "site-packages",
        "venvs",
    }
    upstream_snapshot_roots = {
        "开源投资Skills对比_20261202",
        "开源量化交易系统逆向_20261202",
    }
    paths = [
        path
        for path in ROOT.rglob("*.py")
        if path.relative_to(ROOT).parts[0] not in upstream_snapshot_roots
        and not excluded.intersection(path.parts)
    ]
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert not any(pattern.search(text) for pattern in patterns), path
    assert ".env" in (ROOT / ".gitignore").read_text(encoding="utf-8")


def test_market_factor_uses_next_month_return() -> None:
    from scripts.ic_all_sources import _align_market_factor_with_forward_returns

    dates = pd.date_range("2024-01-01", "2024-06-30", freq="D")
    factor = pd.DataFrame({"value": dates.month.astype(float)}, index=dates)
    returns = pd.Series(dates.month * 0.001, index=dates)
    monthly_returns = (1.0 + returns).resample("ME").prod().sub(1.0)

    aligned = _align_market_factor_with_forward_returns(factor, returns)

    assert aligned.iloc[0]["factor"] == 1.0
    assert aligned.iloc[0]["forward_return"] == pytest.approx(monthly_returns.iloc[1])


def test_market_factor_keeps_full_forward_month_when_factor_is_sparse() -> None:
    from scripts.ic_all_sources import _align_market_factor_with_forward_returns

    dates = pd.date_range("2024-01-01", "2024-06-30", freq="D")
    factor_dates = dates[dates.day == 1]
    factor = pd.DataFrame(
        {"value": factor_dates.month.astype(float)}, index=factor_dates
    )
    returns = pd.Series(dates.month * 0.001, index=dates)
    monthly_returns = (1.0 + returns).resample("ME").prod().sub(1.0)

    aligned = _align_market_factor_with_forward_returns(factor, returns)

    assert aligned.iloc[0]["factor"] == 1.0
    assert aligned.iloc[0]["forward_return"] == pytest.approx(monthly_returns.iloc[1])


def test_ic_result_keeps_real_zero_and_drops_invalid_values() -> None:
    from scripts.ic_all_sources import _build_result

    result = _build_result(
        "factor", 1, "nav", {"spearman": [0.0, 0.0, 0.0], "pearson": [np.nan] * 3}
    )

    assert result is not None
    assert result["spearman_ic"] == 0.0
    assert "pearson_ic" not in result


def test_time_series_ic_drops_invalid_correlation() -> None:
    from core.ic_engine import compute_ts_ic

    dates = pd.date_range("2024-01-01", periods=45, freq="D")
    nav = pd.DataFrame(
        {"a": np.arange(1.0, 46.0), "b": np.arange(2.0, 47.0)}, index=dates
    )

    assert compute_ts_ic(pd.Series(1.0, index=dates), nav, forward_days=1) is None


def test_regime_ic_drops_invalid_observations(monkeypatch) -> None:
    import core.ic_engine as ic_engine

    dates = pd.date_range("2024-01-01", periods=2, freq="D")
    monkeypatch.setattr(
        ic_engine, "_compute_single_cross_section_ic", lambda *args, **kwargs: np.nan
    )
    regimes = pd.DataFrame({"date": [dates[0]], "regime": ["bull"]})
    nav = pd.DataFrame({"a": [1.0, 1.1]}, index=dates)

    result = ic_engine.compute_panel_ic_by_regime(
        {dates[0]: {"a": 1.0}}, nav, 1, regimes, min_periods=1
    )

    assert all(value is None for value in result.values())


def test_factor_cache_status_matches_per_factor_cache(
    monkeypatch, tmp_path: Path
) -> None:
    from api import server
    from core import factor_cache

    index_path = tmp_path / "_index.json"
    index_path.write_text("{}", encoding="utf-8")

    class FakeCache:
        _data = np.empty((2, 3, 1))
        _factors = np.array(["mom_1m"], dtype=object)
        _funds = np.array(["a", "b"], dtype=object)
        _dates = np.array(["d1", "d2", "d3"], dtype=object)
        _built_at = time.time()

        @staticmethod
        def is_stale() -> bool:
            return False

    monkeypatch.setattr(factor_cache, "get_cache", lambda: FakeCache())
    monkeypatch.setattr(factor_cache, "INDEX_PATH", index_path)
    monkeypatch.setattr(factor_cache, "CACHE_DIR", tmp_path)

    status = server.api_cache_status()

    assert status["status"] == "ok"
    assert status["cache_file"] == str(index_path)
    assert status["n_factors"] == 1


def test_gp_cache_axes_must_match() -> None:
    from api.server import _cache_axes_match

    index = {"funds": ["a"], "dates": ["2024-01-31"], "factors": {"old": {}}}

    assert not _cache_axes_match(index, ["b"], ["2024-01-31"])
    assert _cache_axes_match(index, ["a"], ["2024-01-31"])


def test_factor_cache_rejects_incremental_build_when_axes_change(
    monkeypatch, tmp_path: Path
) -> None:
    from core import factor_cache
    import core.ic_engine as ic_engine

    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(factor_cache, "CACHE_DIR", cache_dir)
    monkeypatch.setattr(factor_cache, "INDEX_PATH", cache_dir / "_index.json")

    old = factor_cache.FactorPanelCache()
    old._data = np.array([[[1.0]]])
    old._funds = np.array(["old"], dtype=object)
    old._dates = np.array(["2024-01-31"], dtype=object)
    old._factors = np.array(["old_factor"], dtype=object)
    old._meta = {"old_factor": {"source": "nav"}}
    old._built_at = time.time()
    old.save()

    cache = factor_cache.FactorPanelCache()
    nav_data = {
        "new": pd.DataFrame({"date": pd.to_datetime(["2024-02-29"]), "nav": [1.0]})
    }
    monkeypatch.setattr(cache, "_load_nav_data", lambda **kwargs: nav_data)
    monkeypatch.setattr(
        ic_engine,
        "build_monthly_dates",
        lambda *args, **kwargs: [pd.Timestamp("2024-02-29")],
    )

    with pytest.raises(ValueError, match="axes changed"):
        cache.build(factor_names=["old_factor"], sources=["nav"], incremental=True)


def test_gp_register_does_not_write_when_axes_mismatch(
    monkeypatch, tmp_path: Path
) -> None:
    from api import server
    from core import factor_cache, factor_registry

    monkeypatch.setattr(
        server, "evaluate_formal_gate", lambda scope: {"allowed": True, "scope": scope}
    )
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    index_path = cache_dir / "_index.json"
    index_path.write_text(
        json.dumps(
            {
                "funds": ["old"],
                "dates": ["2024-01-31"],
                "factors": {"old": {}},
                "built_at": 0,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(factor_cache, "CACHE_DIR", cache_dir)
    monkeypatch.setattr(factor_cache, "INDEX_PATH", index_path)
    monkeypatch.setattr(
        server,
        "_compute_gp_factor_array",
        lambda expression, max_funds: (np.array([[1.0]]), ["new"], ["2024-02-29"], []),
    )
    monkeypatch.setattr(factor_registry, "save_gp_factor", lambda *args, **kwargs: None)
    monkeypatch.setattr(factor_registry, "reset_registry", lambda: None)

    response = asyncio.run(
        server.api_gp_register({"expression": "add(1,2)", "name": "gp_test"})
    )

    assert response.status_code == 409
    assert not (cache_dir / "gp_test.npy").exists()


def test_compute_gp_factor_array_supports_mixed_basis_pool(
    monkeypatch, tmp_path: Path
) -> None:
    """注册链路必须支持 mixed-basis 研究池（acc + unit 混存），与 GA/GP 面板口径一致。"""
    from api import server
    import core.factor_utils as factor_utils

    tsf_name = 'value__fft_coefficient__attr_"real"__coeff_12'
    n_funds = 30
    codes = [f"{i:06d}" for i in range(1, n_funds + 1)]
    dates = pd.bdate_range("2023-01-02", periods=400)
    rng = np.random.default_rng(42)
    base_path = np.linspace(1.0, 1.5, len(dates))

    def _fake_frame(code: str, basis: str) -> pd.DataFrame:
        nav_values = base_path * (1.0 + 0.05 * rng.standard_normal(len(dates)))
        frame = pd.DataFrame({"date": dates, "nav": nav_values})
        if basis == "acc":
            frame["acc_nav"] = nav_values
            selected, label = "acc_nav", "acc_nav"
        else:
            frame["unit_nav"] = nav_values
            selected, label = "unit_nav", "unit_nav_unadjusted"
        frame.attrs = {
            "return_nav_selection": {
                "return_basis": label,
                "selected_column": selected,
            },
            "nav_resolution": {"return_basis": label, "selected_column": selected},
            "source_metadata": {
                "source_id": "test",
                "source_version": "1",
                "return_basis": label,
            },
            "gate_snapshot": {
                "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
                "gate_unlock": False,
                "production_allowed": False,
            },
        }
        return frame

    nav_data = {
        code: _fake_frame(code, "acc" if i % 2 else "unit")
        for i, code in enumerate(codes)
    }
    monkeypatch.setattr(factor_utils, "load_nav_data", lambda **kwargs: nav_data)
    tsf_dir = tmp_path / "factor" / "tsfresh"
    tsf_dir.mkdir(parents=True)
    tsf_df = pd.DataFrame(
        {tsf_name: np.linspace(0.0, 1.0, n_funds)},
        index=codes,
    )
    tsf_df.to_csv(tsf_dir / "tsfresh_features.csv")
    monkeypatch.setattr(server, "DATA", tmp_path)

    arr, fund_codes, date_strs, ic_series = server._compute_gp_factor_array(
        tsf_name, max_funds=n_funds
    )

    assert len(fund_codes) == n_funds
    assert arr.shape[0] == n_funds
    assert len(ic_series) > 0
    assert all(np.isfinite(ic) for ic in ic_series)


def test_factor_cache_reset_drops_loaded_singleton(monkeypatch) -> None:
    from core import factor_cache

    monkeypatch.setattr(factor_cache, "_cache", object())
    factor_cache.reset_cache()

    assert factor_cache._cache is None


def test_report_provider_defaults_to_active_provider(monkeypatch) -> None:
    from core import llm_provider
    from tools.news_fetch import _resolve_report_provider

    monkeypatch.setattr(llm_provider, "PROVIDER", "openai")

    assert _resolve_report_provider(None) == "openai"
    assert _resolve_report_provider("deepseek") == "deepseek"


def test_tsfresh_ic_source_returns_research_payload_and_bad_source_rejected() -> None:
    """tsfresh as-of IC 已接入 /api/ic；未知 source 仍显式 400。"""
    from api.server import api_ic

    payload = api_ic("tsfresh")
    assert payload.get("research_only") is True

    invalid = api_ic("unknown_source")
    assert invalid.status_code == 400


def test_formal_gate_blocks_http_task_before_subprocess_or_task_record(
    monkeypatch,
) -> None:
    from api import server, tasks

    decision = {
        "allowed": False,
        "status": "blocked",
        "reason": "formal_gate_blocked",
        "scope": "factor_mine",
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "permissions": {},
        "blockers": ["formal_gate_blocked"],
    }
    monkeypatch.setattr(tasks, "_evaluate_task_gate", lambda scope: decision)
    monkeypatch.setattr(
        tasks.subprocess,
        "Popen",
        lambda *args, **kwargs: pytest.fail("Popen must not run"),
    )
    before = set(tasks._tasks)

    response = asyncio.run(server.api_start_task("factor_mine"))

    assert response.status_code == 409
    payload = json.loads(response.body)
    assert payload["status"] == "blocked"
    assert payload["reason"] == "formal_gate_blocked"
    assert set(tasks._tasks) == before


def test_formal_gate_blocks_websocket_task_before_subprocess_or_task_record(
    monkeypatch,
) -> None:
    from fastapi import WebSocketDisconnect

    from api import server, tasks

    decision = {
        "allowed": False,
        "status": "blocked",
        "reason": "formal_gate_blocked",
        "scope": "walkforward",
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "permissions": {},
        "blockers": ["formal_gate_blocked"],
    }
    monkeypatch.setattr(tasks, "_evaluate_task_gate", lambda scope: decision)
    monkeypatch.setattr(
        tasks.subprocess,
        "Popen",
        lambda *args, **kwargs: pytest.fail("Popen must not run"),
    )

    class FakeWebSocket:
        def __init__(self) -> None:
            self.sent: list[dict] = []
            self.received = False

        async def accept(self) -> None:
            return None

        async def receive_json(self) -> dict:
            if self.received:
                raise WebSocketDisconnect()
            self.received = True
            return {
                "action": "start",
                "task": "walkforward",
                "args": ["--authorized", "true"],
            }

        async def send_json(self, payload: dict) -> None:
            self.sent.append(payload)

    websocket = FakeWebSocket()
    before = set(tasks._tasks)
    asyncio.run(server.ws_task(websocket))

    assert websocket.sent[0]["type"] == "blocked"
    assert websocket.sent[0]["status"] == "blocked"
    assert websocket.sent[0]["reason"] == "formal_gate_blocked"
    assert set(tasks._tasks) == before


def test_policy_legacy_normalizer_matches_extraction_and_fails_closed(
    monkeypatch,
) -> None:
    import tools.policy_mine as policy_mine
    from core.extraction.llm_extractors import PolicyLLMExtractor

    response = json.dumps(
        [
            {
                "is_real": "false",
                "score": "nan",
                "direction": "bogus",
                "sectors": {"银行": 1},
            },
            {
                "is_real": {"malformed": True},
                "score": float("inf"),
                "direction": [],
                "sectors": ["银行"],
            },
            {
                "is_real": True,
                "score": "nan",
                "direction": "bogus",
                "sectors": ["银行", "不存在行业"],
            },
        ]
    )
    monkeypatch.setattr(policy_mine, "_llm_call_with_retry", lambda **kwargs: response)

    items = [{"title": "a"}, {"title": "b"}, {"title": "c"}]
    result = policy_mine.llm_analyze_policy_batch(items)

    assert [item["classification"] for item in result] == [
        "confirmed_fake",
        "confirmed_fake",
        "confirmed_real",
    ]
    assert result[0]["adjusted_score"] == 0.0
    assert result[0]["direction"] == "neutral"
    assert result[0]["sectors"] == []
    assert result[2]["direction"] == "neutral"
    assert result[2]["sectors"] == ["银行"]

    extracted = PolicyLLMExtractor()._build_item(
        {"title": "c"},
        {"is_real": True, "score": "nan", "direction": "bogus", "impacts": []},
    )
    assert (result[2]["classification"] == "confirmed_real") == extracted["is_real"]
    assert result[2]["adjusted_score"] == extracted["score"] == 0.0
    assert result[2]["direction"] == extracted["direction"] == "neutral"


def test_policy_uses_active_provider_resolver_for_deepseek(monkeypatch) -> None:
    import tools.policy_mine as policy_mine
    from core import llm_provider

    calls: list[dict] = []

    def fake_chat(**kwargs):
        calls.append(kwargs)
        return '[{"is_real": false, "score": 0, "direction": "neutral", "sectors": []}]'

    monkeypatch.setattr(llm_provider, "PROVIDER", "deepseek")
    monkeypatch.setattr(llm_provider, "chat", fake_chat)
    result = policy_mine.llm_analyze_policy_batch([{"title": "test"}])

    assert len(calls) == 1
    assert "provider_name" not in calls[0]
    assert result[0]["classification"] == "confirmed_fake"
    import inspect

    assert (
        "siliconflow" not in inspect.getsource(policy_mine._llm_call_with_retry).lower()
    )


def test_news_llm_normalizes_malformed_fields_and_writes_strict_json(
    monkeypatch, tmp_path: Path
) -> None:
    from core import llm_provider
    from tools import news_fetch

    class FakeProvider:
        def chat(self, **kwargs) -> str:
            return json.dumps(
                {
                    "sentiment": {"bad": True},
                    "confidence": "nan",
                    "score": "Infinity",
                    "key_points": "test",
                    "risk_flags": ["valid", {"bad": True}, 1, ""],
                    "sector_impact": {
                        "电子": "利好",
                        "不存在行业": "利空",
                        "银行": {"bad": True},
                    },
                }
            )

    monkeypatch.setattr(llm_provider, "get_provider", lambda name=None: FakeProvider())
    monkeypatch.setattr(llm_provider, "get_model", lambda name=None: "fake-model")
    analysis = news_fetch.llm_extract_item(
        {"title": "test", "sectors": ["电子"]}, provider_name="deepseek"
    )

    assert analysis == {
        "sentiment": "中性",
        "confidence": 0.0,
        "key_points": "test",
        "risk_flags": ["valid"],
        "sector_impact": {"电子": "利好"},
    }

    monkeypatch.setattr(news_fetch, "LLM_FACTORS_DIR", tmp_path)
    news_fetch._save_llm_factors(
        "2026-07-13", [{"title": "test", "llm_analysis": analysis}]
    )
    output = json.loads((tmp_path / "2026-07-13.json").read_text(encoding="utf-8"))
    assert output["items"][0]["confidence"] == 0.0
    assert output["items"][0]["sector_impact"] == {"电子": "利好"}
    assert "NaN" not in (tmp_path / "2026-07-13.json").read_text(encoding="utf-8")


def test_ic_all_sources_main_keeps_zero_and_omits_invalid_panel_ic(
    monkeypatch, tmp_path: Path
) -> None:
    import sys
    import scripts.ic_all_sources as ic_all_sources

    dates = pd.date_range("2024-01-01", periods=90, freq="D")
    nav_data = {
        f"f{i:02d}": pd.DataFrame({"date": dates, "nav": np.arange(1.0, 91.0) + i})
        for i in range(30)
    }
    for code, frame in nav_data.items():
        frame.attrs.update(
            {
                "return_nav_selection": {"return_basis": "unit_nav_unadjusted"},
                "source_metadata": {
                    "source_id": f"synthetic-test:{code}",
                    "source_version": "v1",
                },
                "gate_snapshot": {
                    "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
                    "gate_unlock": False,
                    "production_allowed": False,
                },
            }
        )
    monkeypatch.setattr(ic_all_sources, "load_nav_data", lambda min_len=60: nav_data)
    monkeypatch.setattr(ic_all_sources, "FACTOR_SOURCES", {})
    monkeypatch.setattr(ic_all_sources, "NAV_FACTOR_DIRECTION", {"factor": 1})
    monkeypatch.setattr(ic_all_sources, "CUSTOM_FACTOR_DIRECTION", {})
    monkeypatch.setattr(
        ic_all_sources,
        "compute_nav_factors",
        lambda values: {"factor": float(values[-1])},
    )
    monkeypatch.setattr(
        ic_all_sources, "compute_custom_factors", lambda *args, **kwargs: {}
    )
    monkeypatch.setattr(
        ic_all_sources,
        "run_factor_ic_multi",
        lambda *args, **kwargs: {
            "factor": "factor",
            "direction": "+",
            "source": "nav",
            "spearman_ic": 0.0,
            "spearman_icir": 0.0,
            "spearman_pos_pct": 0.5,
            "n_periods": 3,
        },
    )
    monkeypatch.setattr(
        ic_all_sources, "compute_panel_ic", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(ic_all_sources, "IC_OUT_DIR", tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "ic_all_sources.py",
            "--min-nav",
            "1",
            "--forward",
            "1",
            "--min-funds",
            "1",
            "--max-months",
            "3",
            "--max-funds",
            "30",
        ],
    )

    ic_all_sources.main()

    output_file = next(tmp_path.glob("ic_all_sources_*.json"))
    result = json.loads(output_file.read_text(encoding="utf-8"))["results"]["factor"]
    assert result["spearman_ic"] == 0.0
    assert "panel_ic" not in result


def test_ic_suite_regime_main_omits_invalid_ic_fields(
    monkeypatch, tmp_path: Path
) -> None:
    import argparse
    import scripts.ic_suite as ic_suite

    dt = pd.Timestamp("2024-01-31")
    nav_data = {
        "a": pd.DataFrame(
            {"date": pd.date_range("2024-01-01", periods=2), "nav": [1.0, 1.1]}
        )
    }
    nav_wide = pd.DataFrame(
        {"a": [1.0, 1.1]}, index=pd.date_range("2024-01-01", periods=2)
    )
    monkeypatch.setattr(
        ic_suite,
        "load_regimes",
        lambda: pd.DataFrame({"date": [dt], "regime": ["bull"]}),
    )
    monkeypatch.setattr(ic_suite, "validate_regimes", lambda value: None)
    monkeypatch.setattr(
        ic_suite, "load_nav_data", lambda *args, **kwargs: (nav_data, nav_wide)
    )
    monkeypatch.setattr(ic_suite, "build_monthly_dates", lambda *args, **kwargs: [dt])
    monkeypatch.setattr(ic_suite, "_try_cache_panels", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        ic_suite,
        "build_nav_factor_panels",
        lambda *args, **kwargs: ({"factor": {dt: {"a": 1.0}}}, {"factor": 1}),
    )
    monkeypatch.setattr(
        ic_suite,
        "compute_panel_ic_by_regime",
        lambda *args, **kwargs: {
            "all": None,
            "bull": None,
            "bear": None,
            "neutral": None,
        },
    )
    monkeypatch.setattr(ic_suite, "IC_OUT_DIR", tmp_path)

    ic_suite.run_regime(argparse.Namespace(pool="all", min_nav=1, forward=1))

    result = json.loads(
        next(tmp_path.glob("ic_regime_*.json")).read_text(encoding="utf-8")
    )["results"][0]
    assert result["all_n"] == 0
    assert "all_ic" not in result
    assert "all_icir" not in result


@pytest.mark.parametrize("expression", ["unknown_op(1)", "add(unknown_factor, 1)"])
def test_gp_register_rejects_unknown_expression_without_files(
    monkeypatch, tmp_path: Path, expression: str
) -> None:
    from api import server
    from core import factor_cache, factor_registry
    from core.gp_parser import build_compute_fn

    monkeypatch.setattr(
        server, "evaluate_formal_gate", lambda scope: {"allowed": True, "scope": scope}
    )
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(factor_cache, "CACHE_DIR", cache_dir)
    monkeypatch.setattr(factor_cache, "INDEX_PATH", cache_dir / "_index.json")
    monkeypatch.setattr(factor_registry, "DATA_DIR", tmp_path / "data")

    def compute(expression_value, max_funds):
        value = build_compute_fn(expression_value)({"known": 1.0})
        return np.array([[value]]), ["a"], ["d1"], [0.1]

    monkeypatch.setattr(server, "_compute_gp_factor_array", compute)
    response = asyncio.run(
        server.api_gp_register({"expression": expression, "name": "gp_test"})
    )

    assert response.status_code in {400, 500}
    assert not list(tmp_path.rglob("*"))


@pytest.mark.parametrize(
    "arr,ics,message",
    [
        (np.full((2, 2), np.nan), [], "no finite values"),
        (np.ones((2, 2)), [np.nan], "no valid IC"),
    ],
)
def test_gp_register_rejects_empty_products_before_persistence(
    monkeypatch, tmp_path: Path, arr, ics, message: str
) -> None:
    from api import server
    from core import factor_cache, factor_registry

    monkeypatch.setattr(
        server, "evaluate_formal_gate", lambda scope: {"allowed": True, "scope": scope}
    )
    cache_dir = tmp_path / "cache"
    monkeypatch.setattr(factor_cache, "CACHE_DIR", cache_dir)
    monkeypatch.setattr(factor_cache, "INDEX_PATH", cache_dir / "_index.json")
    monkeypatch.setattr(factor_registry, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(
        server,
        "_compute_gp_factor_array",
        lambda expression, max_funds: (arr, ["a", "b"], ["d1", "d2"], ics),
    )

    response = asyncio.run(
        server.api_gp_register({"expression": "add(1,2)", "name": "gp_test"})
    )

    assert response.status_code == 400
    assert message in response.body.decode("utf-8")
    assert not list(tmp_path.rglob("*"))


@pytest.mark.parametrize(
    "old_funds,old_dates",
    [
        (["other", "b"], ["d1", "d2"]),
        (["b", "a"], ["d1", "d2"]),
        (["a", "b"], ["d2", "d1"]),
    ],
)
def test_interim_cache_rejects_same_shape_different_or_reordered_axes(
    tmp_path: Path, old_funds, old_dates
) -> None:
    from core import factor_cache

    path = tmp_path / "_interim.npz"
    np.savez(
        path,
        data=np.ones((2, 2, 1)),
        funds=np.array(old_funds, dtype=object),
        dates=np.array(old_dates, dtype=object),
        factors=np.array(["factor"], dtype=object),
    )

    assert factor_cache._load_interim(path, ["a", "b"], ["d1", "d2"]) is None
    assert not path.exists()


def test_interim_cache_legacy_without_axes_is_discarded(tmp_path: Path) -> None:
    from core import factor_cache

    path = tmp_path / "_interim.npz"
    np.savez(path, data=np.ones((2, 2, 1)), factors=np.array(["factor"], dtype=object))

    assert factor_cache._load_interim(path, ["a", "b"], ["d1", "d2"]) is None
    assert not path.exists()


def test_interim_cache_rebuilds_after_incompatible_checkpoint(tmp_path: Path) -> None:
    from core import factor_cache

    path = tmp_path / "_interim.npz"
    np.savez(
        path,
        data=np.full((1, 1, 1), 99.0),
        funds=np.array(["old"], dtype=object),
        dates=np.array(["old-date"], dtype=object),
        factors=np.array(["old-factor"], dtype=object),
    )
    factor_cache._save_interim(
        path, {"new-factor": np.array([[7.0]])}, ["new"], ["new-date"]
    )

    with np.load(path, allow_pickle=True) as saved:
        assert list(saved["factors"]) == ["new-factor"]
        assert saved["data"].tolist() == [[[7.0]]]


def test_gate_capabilities_endpoint_returns_required_scopes_and_fields(
    monkeypatch,
) -> None:
    from api import server

    def fake_eval(scope: str) -> dict:
        restricted = {
            "factor_mine",
            "gp_evolve",
            "walkforward",
            "backtest_run",
            "backtest_unified",
            "backtest_dual",
            "backtest_compare",
            "gp_register",
            "daily_signal",
            "daily_pipeline",
            "daily_fetch",
            "ga_save",
            "factor_combine",
            "policy_backfill",
            "ic_full",
            "ic_rolling",
            "alphalens",
            "ic_test",
            "factor_eval",
            "register",
        }
        if scope in restricted:
            return {
                "allowed": False,
                "status": "blocked",
                "reason": "formal_gate_blocked",
                "scope": scope,
                "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
                "permissions": {
                    "factor_mining_allowed": False,
                    "optimization_allowed": False,
                    "shadow_allowed": False,
                    "production_allowed": False,
                },
                "adjusted_nav_source_approved": False,
                "gate_unlock": False,
                "blockers": ["fixture_blocker", "formal_gate_blocked"],
            }
        return {
            "allowed": True,
            "status": "allowed",
            "reason": "",
            "scope": scope,
            "gate_status": "",
            "permissions": {},
            "adjusted_nav_source_approved": False,
            "gate_unlock": False,
            "blockers": [],
        }

    monkeypatch.setattr(server, "evaluate_formal_gate", fake_eval)
    payload = server.api_gate_capabilities()
    assert payload["ok"] is True
    assert payload["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert payload["research_only"] is True
    assert payload["production_allowed"] is False
    assert payload["adjusted_nav_source_approved"] is False
    assert payload["gate_unlock"] is False
    assert (
        "fixture_blocker" in payload["blockers"]
        or "formal_gate_blocked" in payload["blockers"]
    )
    required = {
        "factor_mine",
        "gp_evolve",
        "walkforward",
        "backtest_run",
        "backtest_unified",
        "backtest_dual",
        "backtest_compare",
        "gp_register",
        "daily_signal",
        "daily_pipeline",
        "daily_fetch",
        "ga_save",
        "factor_combine",
        "policy_backfill",
        "ic_full",
        "ic_rolling",
        "alphalens",
        "ic_test",
        "factor_eval",
        "register",
    }
    assert required.issubset(set(payload["capabilities"]))
    blocked = payload["capabilities"]["factor_mine"]
    assert blocked["allowed"] is False
    assert blocked["status"] == "blocked"
    assert blocked["reason"] == "formal_gate_blocked"
    assert blocked["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert blocked["research_only"] is True
    assert blocked["production_allowed"] is False
    assert blocked["gate_unlock"] is False
    # daily_signal is restricted (mixed signal+backtest) and blocked under Gate
    assert payload["capabilities"]["daily_signal"]["allowed"] is False


def test_gate_capabilities_fail_closed_on_checker_exception(monkeypatch) -> None:
    from api import server

    def boom(scope: str):
        raise RuntimeError("checker exploded")

    monkeypatch.setattr(server, "evaluate_formal_gate", boom)
    payload = server.api_gate_capabilities()
    assert payload["ok"] is True
    assert payload["gate_unlock"] is False
    assert payload["production_allowed"] is False
    assert payload["research_only"] is True
    for scope, cap in payload["capabilities"].items():
        assert cap["allowed"] is False
        assert cap["status"] == "blocked"
        assert (
            "formal_gate_check_failed" in cap["blockers"]
            or "formal_gate_blocked" in cap["blockers"]
        )


def test_gate_capabilities_has_no_task_thread_or_file_side_effects(
    monkeypatch, tmp_path
) -> None:
    from api import server, tasks

    before_tasks = set(tasks._tasks)
    calls = {"n": 0}

    def fake_eval(scope: str) -> dict:
        calls["n"] += 1
        return {
            "allowed": False,
            "status": "blocked",
            "reason": "formal_gate_blocked",
            "scope": scope,
            "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
            "permissions": {"production_allowed": False},
            "adjusted_nav_source_approved": False,
            "gate_unlock": False,
            "blockers": ["formal_gate_blocked"],
        }

    monkeypatch.setattr(server, "evaluate_formal_gate", fake_eval)
    monkeypatch.setattr(
        tasks.subprocess, "Popen", lambda *a, **k: pytest.fail("Popen must not run")
    )
    payload = server.api_gate_capabilities()
    assert payload["ok"] is True
    assert calls["n"] == len(server.GATE_CAPABILITY_SCOPES)
    assert set(tasks._tasks) == before_tasks


def test_http_blocked_body_includes_gate_fields(monkeypatch) -> None:
    from api import server

    decision = {
        "allowed": False,
        "status": "blocked",
        "reason": "formal_gate_blocked",
        "scope": "backtest_run",
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "permissions": {},
        "adjusted_nav_source_approved": False,
        "gate_unlock": False,
        "blockers": ["formal_gate_blocked"],
    }
    monkeypatch.setattr(server, "evaluate_formal_gate", lambda scope: decision)
    resp = server._formal_gate_response("backtest_run")
    assert resp is not None
    assert resp.status_code == 409
    body = json.loads(resp.body)
    assert body["status"] == "blocked"
    assert body["reason"] == "formal_gate_blocked"
    assert body["scope"] == "backtest_run"
    assert body["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert body["task_id"] is None
    assert "formal_gate_blocked" in body["blockers"]


def test_ws_blocked_task_id_null_is_stable(monkeypatch) -> None:
    from fastapi import WebSocketDisconnect
    from api import server, tasks

    decision = {
        "allowed": False,
        "status": "blocked",
        "reason": "formal_gate_blocked",
        "scope": "walkforward",
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "permissions": {},
        "adjusted_nav_source_approved": False,
        "gate_unlock": False,
        "blockers": ["formal_gate_blocked"],
    }
    monkeypatch.setattr(tasks, "_evaluate_task_gate", lambda scope: decision)
    monkeypatch.setattr(
        tasks.subprocess, "Popen", lambda *a, **k: pytest.fail("Popen must not run")
    )

    class FakeWebSocket:
        def __init__(self) -> None:
            self.sent: list[dict] = []
            self.received = False

        async def accept(self) -> None:
            return None

        async def receive_json(self) -> dict:
            if self.received:
                raise WebSocketDisconnect()
            self.received = True
            return {"action": "start", "task": "walkforward", "args": []}

        async def send_json(self, payload: dict) -> None:
            self.sent.append(payload)

    ws = FakeWebSocket()
    before = set(tasks._tasks)
    asyncio.run(server.ws_task(ws))
    assert ws.sent[0]["type"] == "blocked"
    assert ws.sent[0]["task_id"] is None
    assert ws.sent[0]["status"] == "blocked"
    assert ws.sent[0]["scope"] == "walkforward"
    assert set(tasks._tasks) == before
