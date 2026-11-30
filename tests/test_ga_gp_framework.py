"""GA/GP 因子框架契约测试（只读；不跑真实挖掘）。"""

from __future__ import annotations

import json
import hashlib

import numpy as np
import pandas as pd
import pytest

from scripts.ga_factor_combine import (
    _window_corr,
    load_ga_candidates,
    load_viable_factors,
    tsfresh_columns,
    walk_forward_ga,
)
from scripts.gp_factor_evolve import _build_xy, run_gp, walk_forward_gp
from scripts.factor_evolve import stable_factor_name
from scripts.factor_evolve import evolve_factors
from scripts.robust_combine import combine_equal, combine_ic_weighted, select_factors


def _ic_file(tmp_path, results: dict) -> object:
    p = tmp_path / "ic.json"
    p.write_text(json.dumps({"results": results}, ensure_ascii=False), encoding="utf-8")
    return p


def _entry(ic: float = 0.05, n: int = 30, source: str = "nav", direction: str = "+") -> dict:
    return {
        "spearman_ic": ic,
        "spearman_icir": 0.5,
        "n_periods": n,
        "source": source,
        "direction": direction,
    }


def test_load_viable_factors_filters(tmp_path) -> None:
    ic = _ic_file(tmp_path, {
        "mom_1m": _entry(0.05, 30),
        "mom_6m": _entry(0.01, 30),
        "short_history": _entry(0.08, 10),
        "policy.item_count": _entry(0.20, 40, source="policy"),
    })
    got = load_viable_factors(ic, min_n=20, min_abs_ic=0.02, top_n=0)
    names = {f["name"] for f in got}
    assert names == {"mom_1m", "policy.item_count"}

    got2 = load_viable_factors(ic, min_n=20, min_abs_ic=0.02, top_n=0, source_filter="policy")
    assert [f["name"] for f in got2] == ["policy.item_count"]

    got3 = load_viable_factors(ic, min_n=20, min_abs_ic=0.0, top_n=0, factor_subset=["mom_6m"])
    assert [f["name"] for f in got3] == ["mom_6m"]


def test_load_ga_candidates_merges_registry_and_filters_computable(tmp_path) -> None:
    ic = _ic_file(tmp_path, {
        "mom_1m": _entry(0.05, 30),
        "policy.item_count": _entry(0.20, 40, source="policy"),  # 市场级，GA/GP 不可算
    })
    reg_path = tmp_path / "registry.json"
    reg = {
        "factors": {
            "mom_1m": {"source": "nav", "direction": 1, "mean_ic": 0.02, "oos_months": 100},
            "zzz_custom_feature": {"source": "tsfresh", "direction": -1, "mean_ic": 0.12, "oos_months": 60},
            "composite_zzz": {"source": "composite", "direction": 1, "mean_ic": 0.3, "oos_months": 60},
            "star5_zzz": {"source": "static", "direction": 1, "mean_ic": 0.2, "oos_months": 60},
            "low_ic_nav": {"source": "nav", "direction": 1, "mean_ic": 0.005, "oos_months": 60},
        }
    }
    reg_path.write_text(json.dumps(reg, ensure_ascii=False), encoding="utf-8")

    got = load_ga_candidates(ic, registry_path=reg_path, min_n=20, min_abs_ic=0.02, top_n=0)
    by_name = {f["name"]: f for f in got}
    # IC 记录优先（不带 via_registry）
    assert by_name["mom_1m"]["spearman_ic"] == 0.05
    assert "via_registry" not in by_name["mom_1m"]
    # 注册表补齐 tsfresh
    assert by_name["zzz_custom_feature"]["via_registry"] is True
    assert by_name["zzz_custom_feature"]["direction"] == -1
    # 不可计算家族被排除
    assert "policy.item_count" not in by_name
    assert "composite_zzz" not in by_name
    assert "star5_zzz" not in by_name
    # 低 IC 被过滤
    assert "low_ic_nav" not in by_name

    # top_n 截断
    got_top = load_ga_candidates(ic, registry_path=reg_path, min_n=20, min_abs_ic=0.02, top_n=1)
    assert len(got_top) == 1
    assert got_top[0]["name"] == "zzz_custom_feature"  # |ic|=0.12 > 0.05


def test_load_ga_candidates_excludes_unapproved_gp_registry_entries(tmp_path) -> None:
    ic = _ic_file(tmp_path, {})
    reg_path = tmp_path / "registry.json"
    reg_path.write_text(json.dumps({
        "factors": {
            "gp_pending": {
                "source": "gp", "direction": 1, "mean_ic": 0.20,
                "research_approved": False,
            },
            "gp_approved": {
                "source": "gp", "direction": 1, "mean_ic": 0.10,
                "research_approved": True,
            },
        }
    }), encoding="utf-8")

    got = load_ga_candidates(ic, registry_path=reg_path, min_n=0, min_abs_ic=0.02, top_n=0)

    assert [item["name"] for item in got] == ["gp_approved"]


def test_tsfresh_columns_reads_csv(tmp_path) -> None:
    csv = tmp_path / "tsf.csv"
    pd.DataFrame({"value__fft_coefficient": [1.0], "tsf_value__sum_values": [2.0]}).to_csv(csv)
    cols = tsfresh_columns(csv)
    assert cols == {"value__fft_coefficient", "tsf_value__sum_values"}


def test_window_corr_uses_train_only() -> None:
    rng = np.random.default_rng(7)
    n_periods, n_factors = 24, 4
    ic_matrix = rng.normal(size=(n_periods, n_factors))
    # 测试期人为制造与训练期不同的相关结构
    ic_matrix[12:, :] = ic_matrix[12:, 0][:, None] @ np.array([[1.0, 1.0, 1.0, 1.0]])
    train_slice = slice(0, 12)
    windowed = _window_corr(ic_matrix, train_slice)
    expected = np.nan_to_num(np.corrcoef(ic_matrix[train_slice].T), 0.0)
    full = np.nan_to_num(np.corrcoef(ic_matrix.T), 0.0)
    np.testing.assert_allclose(windowed, expected, atol=1e-12)
    assert not np.allclose(windowed, full, atol=1e-6)


def test_walk_forward_ga_minimal_runs_and_reports(tmp_path) -> None:
    rng = np.random.default_rng(3)
    n_factors, n_periods = 6, 30
    factor_names = [f"f{i}" for i in range(n_factors)]
    ic_vectors = {
        fname: [float(x) for x in rng.normal(0.02, 0.05, size=n_periods)]
        for fname in factor_names
    }
    dates = pd.date_range("2023-01-31", periods=n_periods, freq="ME")
    result = walk_forward_ga(
        ic_vectors, dates, factor_names,
        train_months=12, test_months=3, pop_size=20, n_generations=10,
    )
    assert "oos_ic_mean" in result
    assert result["n_oos_periods"] > 0
    assert result["n_windows"] > 0
    assert len(result["selected_factors"]) > 0


def test_run_gp_seed_reproducible() -> None:
    rng = np.random.default_rng(11)
    X = rng.normal(size=(60, 4))
    y = X[:, 0] * 0.5 + rng.normal(0, 0.1, size=60)
    names = [f"f{i}" for i in range(4)]

    exprs_a, fits_a, _ = run_gp(
        X, y, names, pop_size=12, n_generations=5,
        hall_of_fame=4, n_components=3, verbose=0, random_state=7,
        n_jobs=1)
    exprs_b, fits_b, _ = run_gp(
        X, y, names, pop_size=12, n_generations=5,
        hall_of_fame=4, n_components=3, verbose=0, random_state=7,
        n_jobs=1)
    assert exprs_a == exprs_b
    assert fits_a == fits_b


def test_evolved_factor_name_is_stable() -> None:
    expression = "add(mom_1m, sharpe)"
    expected = "evolved_" + hashlib.sha256(expression.encode("utf-8")).hexdigest()[:12]
    assert stable_factor_name(expression) == expected


def test_build_xy_excludes_missing_and_nonfinite_factor_values() -> None:
    dates = pd.to_datetime(["2024-01-31", "2024-02-01"])
    nav_wide = pd.DataFrame(
        {
            "000001": [1.0, 1.1],
            "000002": [1.0, 1.2],
            "000003": [1.0, 1.3],
        },
        index=dates,
    )
    panels = {
        dates[0]: {
            "factor_a": {
                "000001": 1.0,
                "000002": np.nan,
                "000003": np.inf,
            }
        }
    }

    X, y, _ = _build_xy(
        panels,
        nav_wide,
        ["factor_a"],
        [dates[0]],
        forward_days=1,
    )

    assert X.tolist() == [[1.0]]
    assert y.tolist() == pytest.approx([0.1])


def test_evolve_factors_drops_nonfinite_expression_output(monkeypatch) -> None:
    class _FakeProgram:
        fitness_ = 0.1
        depth_ = 1
        length_ = 2

        def __str__(self) -> str:
            return "add(X0, X1)"

        def execute(self, values: np.ndarray) -> np.ndarray:
            return np.array([1.0, np.nan, 3.0, 4.0])

    class _FakeTransformer:
        _best_programs = [_FakeProgram()]

        def __init__(self, **kwargs) -> None:
            self.run_details_ = {}

        def fit(self, X: np.ndarray, y: np.ndarray) -> None:
            return None

    monkeypatch.setattr("gplearn.genetic.SymbolicTransformer", _FakeTransformer)
    results, _ = evolve_factors(
        pd.DataFrame([[1.0, 2.0], [2.0, 3.0], [3.0, 4.0], [4.0, 5.0]]),
        pd.Series([0.3, 0.1, 0.2, 0.4]),
        ["f0", "f1"],
        generations=1,
        population=3,
        n_jobs=1,
    )

    assert len(results) == 1
    assert results[0]["eval_ic"] == pytest.approx(0.5)


def _synthetic_nav() -> tuple[dict[str, pd.DataFrame], list[pd.Timestamp]]:
    rng = np.random.default_rng(5)
    n_funds, n_days = 18, 500
    dates = pd.bdate_range("2023-01-02", periods=n_days)
    nav_data: dict[str, pd.DataFrame] = {}
    for i in range(n_funds):
        nav = 1.0 + np.cumsum(rng.normal(0.0003, 0.01, size=n_days))
        nav_data[f"{i:06d}"] = pd.DataFrame({"date": dates, "nav": nav})
    monthly = dates.to_period("M").unique()
    monthly_dates = [dates[dates.to_period("M") == p][-1] for p in monthly]
    return nav_data, monthly_dates


def test_walk_forward_gp_multiseed_dedup(monkeypatch) -> None:
    class _EmptyCache:
        _data = None
        _factors = set()

        def is_stale(self) -> bool:
            return True

    monkeypatch.setattr("core.factor_cache.get_cache", lambda: _EmptyCache())

    nav_data, monthly_dates = _synthetic_nav()
    frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()
    factor_names = ["mom_1m", "max_dd"]

    result = walk_forward_gp(
        factor_names, nav_data, nav_wide, monthly_dates,
        direction_map={"mom_1m": 1, "max_dd": -1},
        train_months=12, test_months=3, forward_days=20,
        pop_size=30, n_generations=2, stream=False, seeds=[1, 2],
    )

    assert result["n_windows"] >= 1
    assert result["n_seeds"] == 2
    assert result["seeds"] == [1, 2]
    assert result["n_unique_expressions"] >= 1
    max_per_window = 2 * 10  # n_seeds × n_components
    for d in result["window_details"]:
        assert 1 <= d["n_unique_expressions"] <= max_per_window
        assert d["seeds"] == [1, 2]
        assert len(d["all_oos_ics"]) == d["n_unique_expressions"]
    # 窗口内去重后，同一表达式跨窗口最多出现 n_windows 次
    for e in result["top_expressions"]:
        assert e["count"] <= result["n_windows"]


def test_walk_forward_gp_checkpoint_resume(monkeypatch, tmp_path) -> None:
    class _FakeGP:
        def transform(self, values: np.ndarray) -> np.ndarray:
            return values[:, :1]

    calls = 0

    def flaky_run_gp(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("synthetic interruption")
        return ["mom_1m"], [0.1], _FakeGP()

    monkeypatch.setattr("scripts.gp_factor_evolve.run_gp", flaky_run_gp)
    nav_data, monthly_dates = _synthetic_nav()
    frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()
    checkpoint = tmp_path / "gp.checkpoint.json"
    kwargs = {
        "direction_map": {"mom_1m": 1, "max_dd": -1},
        "train_months": 12,
        "test_months": 3,
        "forward_days": 20,
        "pop_size": 30,
        "n_generations": 2,
        "stream": False,
        "seeds": [1],
        "n_jobs": 1,
        "checkpoint_path": checkpoint,
    }

    with np.testing.assert_raises(RuntimeError):
        walk_forward_gp(["mom_1m", "max_dd"], nav_data, nav_wide, monthly_dates, **kwargs)
    assert checkpoint.exists()
    saved = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert saved["completed_starts"] == [0]

    monkeypatch.setattr(
        "scripts.gp_factor_evolve.run_gp",
        lambda *args, **kwargs: (["mom_1m"], [0.1], _FakeGP()),
    )
    resumed = walk_forward_gp(
        ["mom_1m", "max_dd"], nav_data, nav_wide, monthly_dates,
        resume=True, **kwargs,
    )
    assert resumed["n_windows"] >= 1
    assert resumed["window_selection"] == "train_fitness_only_oos_evaluation_only"


def test_robust_combine_select_and_weights() -> None:
    ic_results = [
        {"factor": "a", "mean_ic": 0.10},
        {"factor": "b", "mean_ic": 0.09},
        {"factor": "c", "mean_ic": 0.08},
        {"factor": "d", "mean_ic": 0.001},
    ]
    corr = pd.DataFrame(
        [
            [1.00, 0.90, 0.10, 0.0],
            [0.90, 1.00, 0.10, 0.0],
            [0.10, 0.10, 1.00, 0.0],
            [0.00, 0.00, 0.00, 1.0],
        ],
        index=["a", "b", "c", "d"],
        columns=["a", "b", "c", "d"],
    )
    selected = select_factors(ic_results, corr, min_ic=0.03, max_corr=0.5, max_factors=6)
    assert selected[0] == "a"
    assert "b" not in selected  # 与 a 高相关被跳过
    assert "c" in selected
    assert "d" not in selected  # IC 低于阈值

    factors = {"a": 1.0, "b": 2.0, "c": 3.0}
    assert combine_equal(factors, ["a", "c"]) == 2.0
    assert combine_ic_weighted(factors, ["a", "c"], {"a": 0.3, "c": 0.1}) == 1.5
    # IC 全零回退等权
    assert combine_ic_weighted(factors, ["a", "c"], {"a": 0.0, "c": 0.0}) == 2.0
