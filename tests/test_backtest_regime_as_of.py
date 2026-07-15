"""Synthetic tests: market-regime as-of clipping prevents look-ahead."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest

from core.backtest.data import BacktestData, PositionedFund, ScoredFund
from core.backtest.engine import BacktestConfig, _call_position_fn, run_backtest
from core.backtest.position import (
    apply_equal_weight,
    apply_quality_weight,
    apply_regime,
    clip_market_series_as_of,
    prepare_market_nav_series,
)
from scripts.pipeline import _build_market_nav, apply_market_regime


def _nav(start: str, values: list[float]) -> pd.Series:
    idx = pd.bdate_range(start=start, periods=len(values))
    return pd.Series(values, index=idx, dtype=float)


def _scored(code: str = "000001", score: float = 0.8) -> ScoredFund:
    return ScoredFund(code=code, name=f"F{code}", sector="科技", quality_score=score)


# ── clip helper ──────────────────────────────────────────────────────────────


def test_clip_excludes_dates_after_as_of() -> None:
    s = _nav("2024-01-02", [1.0, 1.01, 1.02, 1.03, 1.04])
    as_of = s.index[2]
    clipped = clip_market_series_as_of(s, as_of)
    assert len(clipped) == 3
    assert clipped.index.max() <= pd.Timestamp(as_of)
    assert not (clipped.index > pd.Timestamp(as_of)).any()


def test_clip_unparseable_index_fail_closed_empty() -> None:
    s = pd.Series([1.0, 1.1, 1.2], index=["not-a-date", "still-bad", "x"])
    clipped = clip_market_series_as_of(s, "2024-06-30")
    assert clipped.empty


def test_clip_unparseable_as_of_fail_closed_empty() -> None:
    s = _nav("2024-01-02", [1.0, 1.1, 1.2])
    clipped = clip_market_series_as_of(s, "not-a-real-date")
    assert clipped.empty


def test_clip_empty_input() -> None:
    assert clip_market_series_as_of(pd.Series(dtype=float), "2024-01-01").empty
    assert clip_market_series_as_of(None, "2024-01-01").empty


# ── modular apply_regime ─────────────────────────────────────────────────────


def test_apply_regime_ignores_post_as_of_extreme_future(monkeypatch: pytest.MonkeyPatch) -> None:
    """History-only regime must not flip when extreme future data is appended."""
    # 60-day mild rise → local fallback bull if mom>15; we force classify by series end.
    hist = _nav("2024-01-02", [1.0 + i * 0.001 for i in range(60)])
    future_crash = _nav("2024-04-01", [0.2] * 10)
    full = pd.concat([hist, future_crash]).sort_index()
    as_of = hist.index[-1]

    seen: list[pd.Series] = []

    def fake_classify(nav_series: pd.Series, window: int = 60, use_core_regime: bool = True) -> str:
        seen.append(nav_series.copy())
        # end value near 1.0 → calm; near 0.2 → panic
        last = float(nav_series.iloc[-1]) if len(nav_series) else 1.0
        return "panic" if last < 0.5 else "normal"

    monkeypatch.setattr("core.backtest.position.classify_market_regime", fake_classify)

    data_full = BacktestData(market_index=full)
    funds = [_scored()]

    # Full series without as_of sees crash → panic 30%
    pos_full, regime_full = apply_regime(funds, data_full, window=60)
    assert regime_full == "panic"
    assert pos_full[0].position_pct == pytest.approx(0.3)

    # With as_of, only history → normal 100%
    pos_hist, regime_hist = apply_regime(funds, data_full, window=60, as_of=as_of)
    assert regime_hist == "normal"
    assert pos_hist[0].position_pct == pytest.approx(1.0)
    assert seen[-1].index.max() <= pd.Timestamp(as_of)
    assert not (seen[-1].index > pd.Timestamp(as_of)).any()
    assert float(seen[-1].iloc[-1]) > 0.5


def test_apply_regime_decision_date_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    hist = _nav("2024-01-02", [1.0] * 30 + [1.2] * 30)
    future = _nav("2024-05-01", [0.1] * 5)
    full = pd.concat([hist, future])
    as_of = hist.index[-1]
    seen: list[Any] = []

    def fake_classify(nav_series: pd.Series, window: int = 60, use_core_regime: bool = True) -> str:
        seen.append(nav_series.index.max())
        return "normal"

    monkeypatch.setattr("core.backtest.position.classify_market_regime", fake_classify)
    data = BacktestData(market_index=full)
    _, _ = apply_regime([_scored()], data, decision_date=as_of)
    assert seen[-1] <= pd.Timestamp(as_of)


def test_apply_regime_empty_after_clip_defaults_normal() -> None:
    future_only = _nav("2025-01-02", [1.0, 1.1, 1.2])
    data = BacktestData(market_index=future_only)
    pos, regime = apply_regime([_scored()], data, as_of="2024-01-01")
    assert regime == "normal"
    assert pos[0].position_pct == pytest.approx(1.0)


def test_equal_and_quality_weight_still_work() -> None:
    funds = [_scored("1", 0.2), _scored("2", 0.8)]
    eq, r1 = apply_equal_weight(funds)
    assert r1 == "normal"
    assert all(p.position_pct == 1.0 for p in eq)
    qw, r2 = apply_quality_weight(funds)
    assert r2 == "normal"
    assert sum(p.position_pct for p in qw) == pytest.approx(1.0)


# ── pipeline apply_market_regime ─────────────────────────────────────────────


def test_pipeline_position_and_regime_use_same_clipped_slice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hist = _nav("2024-01-02", [1.0 + 0.002 * i for i in range(70)])
    crash = _nav("2024-06-03", [0.15] * 15)
    full = pd.concat([hist, crash]).sort_index()
    as_of = hist.index[-1]
    seen: list[pd.Series] = []

    def fake_classify(nav_series: pd.Series, window: int = 60, use_core_regime: bool = True) -> str:
        seen.append(nav_series.copy())
        last = float(nav_series.iloc[-1]) if len(nav_series) else 1.0
        return "panic" if last < 0.5 else "normal"

    monkeypatch.setattr("scripts.pipeline.classify_market_regime", fake_classify)

    funds = [
        type("SF", (), {"code": "000001", "name": "A", "sector": "科技", "quality_score": 0.9})()
    ]
    # Use real ScoredFund from pipeline module for type consistency
    from scripts.pipeline import ScoredFund as PScored

    funds = [PScored(code="000001", name="A", sector="科技", quality_score=0.9)]

    # Without as_of (or full) → panic
    pos_full, regime_full = apply_market_regime(funds, full, window=60, as_of=None)
    # as_of=None uses full series in our implementation
    assert regime_full == "panic"
    assert pos_full[0].position_pct == pytest.approx(0.3)

    pos, regime = apply_market_regime(funds, full, window=60, as_of=as_of)
    assert regime == "normal"
    assert pos[0].position_pct == pytest.approx(1.0)
    # single classify for the clipped call; last seen is clipped
    assert seen[-1].index.max() <= pd.Timestamp(as_of)
    # position pct matches regime mapping for returned regime
    from scripts.pipeline import REGIME_POSITION

    assert pos[0].position_pct == REGIME_POSITION[regime]


def test_pipeline_short_history_defaults_normal(monkeypatch: pytest.MonkeyPatch) -> None:
    short = _nav("2024-01-02", [1.0, 1.01])
    from scripts.pipeline import ScoredFund as PScored, REGIME_POSITION

    funds = [PScored(code="1", name="A", sector=None, quality_score=0.5)]

    def fake_classify(nav_series: pd.Series, window: int = 60, use_core_regime: bool = True) -> str:
        # mirror short-history default used by real classifier for old path
        if len(nav_series) < window:
            return "normal"
        return "panic"

    monkeypatch.setattr("scripts.pipeline.classify_market_regime", fake_classify)
    pos, regime = apply_market_regime(funds, short, window=60, as_of=short.index[-1])
    assert regime == "normal"
    assert pos[0].position_pct == REGIME_POSITION.get("normal", 1.0)


# ── engine wiring / custom position_fn ───────────────────────────────────────


def test_call_position_fn_injects_as_of_into_apply_regime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    received: dict[str, Any] = {}

    def spy(funds, data, window=60, as_of=None, decision_date=None):
        received["as_of"] = as_of
        return [
            PositionedFund(
                code=f.code, name=f.name, sector=f.sector,
                quality_score=f.quality_score, position_pct=1.0,
            )
            for f in funds
        ], "normal"

    monkeypatch.setattr("core.backtest.engine.apply_regime", spy)
    # identity check uses apply_regime from engine module
    from core.backtest import engine as eng

    data = BacktestData(market_index=_nav("2024-01-02", [1.0] * 5))
    as_of = pd.Timestamp("2024-01-31")
    pos, regime = _call_position_fn(eng.apply_regime, [_scored()], data, as_of, {})
    assert regime == "normal"
    assert received["as_of"] == as_of
    assert pos


def test_custom_position_fn_old_signature_no_as_of_kw() -> None:
    """Legacy (funds, data) callables must not receive unexpected kwargs."""

    def custom(funds, data):
        return [
            PositionedFund(
                code=f.code, name=f.name, sector=f.sector,
                quality_score=f.quality_score, position_pct=0.5,
            )
            for f in funds
        ], "custom"

    data = BacktestData(market_index=_nav("2024-01-02", [1.0] * 5))
    as_of = pd.Timestamp("2024-01-31")
    pos, regime = _call_position_fn(custom, [_scored()], data, as_of, {})
    assert regime == "custom"
    assert pos[0].position_pct == 0.5


def test_custom_position_fn_with_as_of_param_receives_boundary() -> None:
    got: dict[str, Any] = {}

    def custom(funds, data, as_of=None):
        got["as_of"] = as_of
        return [], "x"

    data = BacktestData()
    as_of = pd.Timestamp("2024-06-30")
    _call_position_fn(custom, [_scored()], data, as_of, {})
    assert got["as_of"] == as_of


def test_engine_passes_prev_month_end_as_of(monkeypatch: pytest.MonkeyPatch) -> None:
    """run_backtest wires month-start decision as_of = previous calendar day."""
    captured: list[pd.Timestamp] = []

    def spy_position(funds, data, window=60, as_of=None, decision_date=None):
        captured.append(as_of)
        return [
            PositionedFund(
                code=f.code, name=f.name, sector=f.sector,
                quality_score=f.quality_score, position_pct=1.0,
            )
            for f in funds
        ], "normal"

    def spy_select(data, top_k=5, sectors=(), as_of=None, **kw):
        return [
            type(
                "C",
                (),
                {"code": "000001", "name": "A", "sector": "科技", "match_method": "name"},
            )()
        ]

    def spy_score(candidates, data, as_of, **kw):
        return [
            ScoredFund(code=c.code, name=c.name, sector=c.sector, quality_score=0.9)
            for c in candidates
        ]

    monkeypatch.setattr("core.backtest.engine.apply_regime", spy_position)
    from core.backtest import engine as eng
    monkeypatch.setattr(eng, "apply_regime", spy_position)

    # Minimal data: need nav for forward return path; month may skip if no return
    idx = pd.bdate_range("2023-12-01", periods=80)
    nav = pd.Series([1.0 + 0.001 * i for i in range(len(idx))], index=idx)
    # attrs for basis metadata
    nav.attrs = {
        "return_basis": "unit_nav",
        "nav_basis_used": "unit_nav",
        "research_only": True,
        "production_allowed": False,
        "degraded_reason": "unit_only",
    }
    data = BacktestData(
        market_index=nav,
        nav_cache={"000001": nav},
    )
    # load_signals / load_holdings bypass via empty signals → months from range
    data.signals = {}  # type: ignore[attr-defined]

    def fake_load_signals(date_range, min_confidence=0.0):
        return {}

    def fake_load_holdings(as_of=None):
        return pd.DataFrame()

    data.load_signals = fake_load_signals  # type: ignore[method-assign]
    data.load_holdings = fake_load_holdings  # type: ignore[method-assign]

    cfg = BacktestConfig(
        name="asof_probe",
        date_range=("2024-01-01", "2024-01-31"),
        top_k=1,
        min_confidence=0.0,
        select_fn=spy_select,
        score_fn=spy_score,
        position_fn=spy_position,
    )
    results = run_backtest(cfg, data)
    assert captured, "position_fn should have been called"
    # signal month 2024-01 → as_of = 2023-12-31
    assert captured[0] == pd.Timestamp("2024-01-01") - pd.offsets.Day(1)
    assert captured[0] == pd.Timestamp("2023-12-31")
    # results may be empty if forward return missing; wiring is what we assert
    _ = results


def test_future_does_not_change_historical_decision_end_to_end_modular(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Full-series regime differs after crash; as_of decision stays historical."""
    hist = _nav("2024-01-02", [1.0 + 0.003 * i for i in range(65)])
    crash = _nav("2024-05-01", [0.1] * 20)
    full = pd.concat([hist, crash])
    as_of = hist.index[-1]

    def fake_classify(nav_series: pd.Series, window: int = 60, use_core_regime: bool = True) -> str:
        last = float(nav_series.iloc[-1]) if len(nav_series) else 1.0
        return "panic" if last < 0.5 else "normal"

    monkeypatch.setattr("core.backtest.position.classify_market_regime", fake_classify)

    data = BacktestData(market_index=full)
    funds = [_scored()]
    _, r_full = apply_regime(funds, data, window=60)  # no as_of
    _, r_hist = apply_regime(funds, data, window=60, as_of=as_of)
    assert r_full == "panic"
    assert r_hist == "normal"


# ── date-boundary hardening (RangeIndex / tz / duplicates) ───────────────────


def test_clip_rangeindex_fail_closed_empty() -> None:
    s = pd.Series([1.0, 1.1, 1.2], index=pd.RangeIndex(3))
    clipped = clip_market_series_as_of(s, "2024-06-30")
    assert clipped.empty
    assert len(clipped) == 0


def test_clip_integer_index_fail_closed_empty() -> None:
    s = pd.Series([1.0, 1.1, 1.2], index=[0, 1, 2])
    assert clip_market_series_as_of(s, "2024-06-30").empty
    assert prepare_market_nav_series(s).empty


def test_build_market_nav_rangeindex_fail_closed() -> None:
    bad = pd.Series([1.0 + 0.01 * i for i in range(80)], index=pd.RangeIndex(80))
    out = _build_market_nav({"bad": bad}, window=60)
    assert out.empty


def test_clip_utc_index_naive_as_of_no_raise() -> None:
    idx = pd.bdate_range("2024-01-02", periods=5, tz="UTC")
    s = pd.Series([1.0, 1.01, 1.02, 1.03, 1.04], index=idx)
    as_of = pd.Timestamp("2024-01-04")  # naive; aligns as UTC wall via index tz localize
    clipped = clip_market_series_as_of(s, as_of)
    assert not clipped.empty
    # as_of localized to UTC wall clock 2024-01-04 00:00+00
    assert clipped.index.tz is not None
    assert clipped.index.max() <= pd.Timestamp("2024-01-04", tz="UTC")
    assert not (clipped.index > pd.Timestamp("2024-01-04", tz="UTC")).any()


def test_clip_naive_index_utc_as_of_no_raise() -> None:
    idx = pd.bdate_range("2024-01-02", periods=5)
    s = pd.Series([1.0, 1.01, 1.02, 1.03, 1.04], index=idx)
    as_of = pd.Timestamp("2024-01-04", tz="UTC")
    clipped = clip_market_series_as_of(s, as_of)
    assert not clipped.empty
    # as_of converted to naive UTC wall 2024-01-04
    assert clipped.index.max() <= pd.Timestamp("2024-01-04")
    assert not (clipped.index > pd.Timestamp("2024-01-04")).any()


def test_build_market_nav_duplicate_dates_mixed_with_good_no_crash() -> None:
    good_idx = pd.bdate_range("2024-01-02", periods=70)
    good = pd.Series([1.0 + 0.001 * i for i in range(70)], index=good_idx)
    # duplicate labels
    dup_idx = pd.DatetimeIndex(
        list(pd.bdate_range("2024-01-02", periods=60)) + [pd.Timestamp("2024-01-02")]
    )
    dup = pd.Series([1.0] * len(dup_idx), index=dup_idx)
    out = _build_market_nav({"good": good, "dup": dup}, window=60)
    # only good series contributes; no crash
    assert not out.empty
    assert not bool(out.index.has_duplicates)
    assert len(out) == len(good)


def test_build_market_nav_all_duplicate_or_invalid_returns_empty() -> None:
    dup_idx = pd.DatetimeIndex(
        list(pd.bdate_range("2024-01-02", periods=60)) + [pd.Timestamp("2024-01-03")]
    )
    # force a true duplicate
    dup_idx = dup_idx.append(pd.DatetimeIndex([dup_idx[0]]))
    dup = pd.Series([1.0] * len(dup_idx), index=dup_idx)
    rng = pd.Series([1.0] * 80, index=pd.RangeIndex(80))
    out = _build_market_nav({"dup": dup, "rng": rng}, window=60)
    assert out.empty


def test_prepare_market_nav_series_rejects_duplicates() -> None:
    idx = pd.DatetimeIndex(["2024-01-02", "2024-01-03", "2024-01-02"])
    s = pd.Series([1.0, 1.1, 1.2], index=idx)
    assert prepare_market_nav_series(s).empty


# ── engine-owned as_of / decision_date (no caller override) ───────────────────


def test_call_position_fn_overrides_future_as_of_in_kwargs() -> None:
    got: dict[str, object] = {}

    def custom(funds, data, as_of=None, window=60):
        got["as_of"] = as_of
        got["window"] = window
        return [
            PositionedFund(
                code=f.code, name=f.name, sector=f.sector,
                quality_score=f.quality_score, position_pct=1.0,
            )
            for f in funds
        ], "normal"

    data = BacktestData()
    engine_as_of = pd.Timestamp("2023-12-31")
    pos, regime = _call_position_fn(
        custom,
        [_scored()],
        data,
        engine_as_of,
        {"as_of": pd.Timestamp("2099-12-31"), "window": 42},
    )
    assert regime == "normal"
    assert pos
    assert got["as_of"] == engine_as_of
    assert got["as_of"] != pd.Timestamp("2099-12-31")
    assert got["window"] == 42  # unrelated kwargs preserved


def test_call_position_fn_overrides_future_decision_date_in_kwargs() -> None:
    got: dict[str, object] = {}

    def custom(funds, data, decision_date=None):
        got["decision_date"] = decision_date
        got["keys"] = sorted(k for k in ("as_of", "decision_date") if k in got)
        return [], "x"

    # capture exact kwargs via wrapper
    received: dict[str, object] = {}

    def custom2(funds, data, decision_date=None):
        received["decision_date"] = decision_date
        received["has_as_of"] = False
        return [], "x"

    data = BacktestData()
    engine_as_of = pd.Timestamp("2024-01-31")
    _call_position_fn(
        custom2,
        [_scored()],
        data,
        engine_as_of,
        {"decision_date": pd.Timestamp("2099-01-01")},
    )
    assert received["decision_date"] == engine_as_of


def test_call_position_fn_varkw_strips_future_dates_injects_engine_as_of() -> None:
    received: dict[str, object] = {}

    def custom(funds, data, **kwargs):
        received.clear()
        received.update(kwargs)
        return [], "ok"

    data = BacktestData()
    engine_as_of = pd.Timestamp("2023-12-31")
    _call_position_fn(
        custom,
        [_scored()],
        data,
        engine_as_of,
        {
            "as_of": pd.Timestamp("2099-06-01"),
            "decision_date": pd.Timestamp("2099-07-01"),
            "alpha": 0.5,
        },
    )
    assert received.get("as_of") == engine_as_of
    assert "decision_date" not in received
    assert received.get("alpha") == 0.5


def test_call_position_fn_old_signature_strips_reserved_date_keys() -> None:
    received: dict[str, object] = {"called": False}

    def custom(funds, data):
        received["called"] = True
        return [
            PositionedFund(
                code=f.code, name=f.name, sector=f.sector,
                quality_score=f.quality_score, position_pct=0.5,
            )
            for f in funds
        ], "custom"

    data = BacktestData()
    engine_as_of = pd.Timestamp("2023-12-31")
    pos, regime = _call_position_fn(
        custom,
        [_scored()],
        data,
        engine_as_of,
        {
            "as_of": pd.Timestamp("2099-12-31"),
            "decision_date": pd.Timestamp("2099-01-01"),
            # old signature cannot accept extra keys; reserved stripped.
            # unrelated keys would TypeError — only reserved dates present here.
        },
    )
    assert received["called"] is True
    assert regime == "custom"
    assert pos[0].position_pct == 0.5


def test_call_position_fn_preserves_unrelated_kwargs() -> None:
    received: dict[str, object] = {}

    def custom(funds, data, as_of=None, window=60, tag="x"):
        received["as_of"] = as_of
        received["window"] = window
        received["tag"] = tag
        return [], "n"

    data = BacktestData()
    engine_as_of = pd.Timestamp("2024-06-30")
    _call_position_fn(
        custom,
        [_scored()],
        data,
        engine_as_of,
        {"as_of": "2099-01-01", "window": 99, "tag": "keep-me"},
    )
    assert received["as_of"] == engine_as_of
    assert received["window"] == 99
    assert received["tag"] == "keep-me"


def test_call_position_fn_builtin_apply_regime_ignores_future_kwargs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    received: dict[str, object] = {}

    def spy(funds, data, window=60, as_of=None, decision_date=None):
        received["as_of"] = as_of
        received["window"] = window
        return [
            PositionedFund(
                code=f.code, name=f.name, sector=f.sector,
                quality_score=f.quality_score, position_pct=1.0,
            )
            for f in funds
        ], "normal"

    from core.backtest import engine as eng

    monkeypatch.setattr(eng, "apply_regime", spy)
    data = BacktestData(market_index=_nav("2024-01-02", [1.0] * 5))
    engine_as_of = pd.Timestamp("2023-12-31")
    _call_position_fn(
        eng.apply_regime,
        [_scored()],
        data,
        engine_as_of,
        {"as_of": pd.Timestamp("2099-12-31"), "window": 30},
    )
    assert received["as_of"] == engine_as_of
    assert received["window"] == 30
