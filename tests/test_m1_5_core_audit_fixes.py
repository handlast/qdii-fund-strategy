from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest


class _Resolution:
    def __init__(self, series: pd.Series, basis: str) -> None:
        self.series = series
        self.metadata = {"return_basis": basis}

    def to_metadata(self) -> dict[str, str]:
        return {"return_basis": self.metadata["return_basis"]}


def _patch_walkforward_io(monkeypatch, weights, fund_codes):
    import core.walkforward as walkforward

    dates = pd.date_range("2024-01-01", periods=131, freq="D")
    combined = pd.DataFrame({"date": dates, "nav": np.arange(1.0, 132.0)})
    combined.attrs.update(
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

    returns = {
        code: pd.Series(np.arange(1.0, 132.0), index=dates, name=code)
        for code in fund_codes
    }
    executions = {
        code: pd.Series(np.arange(1001.0, 1132.0), index=dates, name=code)
        for code in fund_codes
    }

    def resolve(frame, *, purpose, code, **kwargs):
        values = returns if purpose == "factor_research" else executions
        return _Resolution(
            values[code], "unit_nav_unadjusted_research_only"
        )

    monkeypatch.setattr(walkforward, "load_fund_nav", lambda code: combined)
    monkeypatch.setattr(walkforward, "resolve_nav_basis", resolve)
    monkeypatch.setattr(
        walkforward, "select_dual_weights", lambda *args, **kwargs: weights
    )
    return returns, executions


def _signal(**kwargs):
    from core.trading.signal import DailySignal

    return DailySignal(
        kwargs["code"],
        kwargs["date"],
        "buy",
        10.0,
        0.0,
        "test",
        1.0,
        0.0,
    )


def test_sell_weights_rank_high_risk_highest(monkeypatch):
    import core.trading.engine as engine
    import core.walkforward as walkforward

    def factor_ir(name, effective):
        return walkforward.FactorIR(
            name, effective / 2.0, 0.5, effective / 2.5, 1, effective
        )

    monkeypatch.setattr(
        walkforward, "get_candidate_factors", lambda: ["risk_a", "risk_b"]
    )
    monkeypatch.setattr(
        walkforward,
        "compute_factor_ir",
        lambda *args: factor_ir(
            args[2], -0.6 if args[2] == "risk_a" else -0.4
        ),
    )
    weights = walkforward.select_dual_weights(
        [], {}, "2024-01-01", "2024-01-31"
    )
    assert weights.sell_weights == {"risk_a": 0.6, "risk_b": 0.4}
    assert all(value > 0 for value in weights.sell_weights.values())

    monkeypatch.setattr(
        engine,
        "compute_nav_factors",
        lambda values, min_nav=120: {"risk_a": float(values[-1])},
    )
    dates = pd.date_range("2024-01-01", periods=120, freq="D")
    low = pd.Series(np.r_[np.ones(119), 1.0], index=dates)
    middle = pd.Series(np.r_[np.ones(119), 1.5], index=dates)
    high = pd.Series(np.r_[np.ones(119), 2.0], index=dates)
    sell_weight = weights.sell_weights["risk_a"]
    raw = {
        "high": walkforward.compute_daily_factor_score(
            high, dates[-1], {"risk_a": sell_weight}
        ),
        "middle": walkforward.compute_daily_factor_score(
            middle, dates[-1], {"risk_a": sell_weight}
        ),
        "low": walkforward.compute_daily_factor_score(
            low, dates[-1], {"risk_a": sell_weight}
        ),
    }
    assert raw["high"] > raw["middle"] > raw["low"]
    scores = walkforward.normalize_factor_scores(raw)
    assert scores["high"] > scores["middle"] > scores["low"]


def test_walkforward_signal_uses_visible_execution_nav(monkeypatch):
    import core.walkforward as walkforward
    from core.trading.executor import TradingConfig

    weights = walkforward.DualWeights({"factor": 1.0}, {}, ["factor"], [], [])
    _, executions = _patch_walkforward_io(monkeypatch, weights, ["F"])
    monkeypatch.setattr(
        walkforward, "compute_daily_factor_score", lambda *args, **kwargs: 1.0
    )
    monkeypatch.setattr(
        walkforward,
        "normalize_factor_scores",
        lambda scores: {code: 1.0 for code in scores},
    )
    seen = []

    def signal(**kwargs):
        seen.append(kwargs["nav"])
        return _signal(**kwargs)

    monkeypatch.setattr(walkforward, "generate_dual_signal", signal)
    monkeypatch.setattr(
        walkforward, "execute_daily", lambda *args, **kwargs: []
    )
    result = walkforward.run_walkforward(
        ["F"],
        ("2024-01-01", "2024-05-10"),
        TradingConfig(),
        train_days=120,
        test_days=3,
    )

    assert result.trades == []
    assert seen and seen[0] == executions["F"].iloc[119]


def test_walkforward_empty_weights_hold_cash(monkeypatch):
    import core.walkforward as walkforward
    from core.trading.executor import TradingConfig

    weights = walkforward.DualWeights({}, {}, [], [], [])
    _patch_walkforward_io(monkeypatch, weights, ["F"])

    def forbidden(*args, **kwargs):
        raise AssertionError("empty weights must skip scoring and trading")

    monkeypatch.setattr(walkforward, "compute_daily_factor_score", forbidden)
    monkeypatch.setattr(walkforward, "generate_dual_signal", forbidden)
    monkeypatch.setattr(walkforward, "execute_daily", forbidden)
    result = walkforward.run_walkforward(
        ["F"],
        ("2024-01-01", "2024-05-10"),
        TradingConfig(),
        train_days=120,
        test_days=3,
    )

    assert result.trades == []
    assert result.daily_values
    assert all(value == 100_000.0 for _, value in result.daily_values)


def test_walkforward_filters_none_factor_scores(monkeypatch):
    import core.walkforward as walkforward
    from core.trading.executor import TradingConfig

    weights = walkforward.DualWeights({"factor": 1.0}, {}, ["factor"], [], [])
    _patch_walkforward_io(monkeypatch, weights, ["short", "ready"])
    monkeypatch.setattr(
        walkforward,
        "compute_daily_factor_score",
        lambda series, *args, **kwargs: None
        if series.name == "short"
        else 1.0,
    )
    seen = []
    monkeypatch.setattr(
        walkforward,
        "normalize_factor_scores",
        lambda scores: seen.append(dict(scores)) or {"ready": 1.0},
    )
    monkeypatch.setattr(
        walkforward, "generate_dual_signal", lambda **kwargs: _signal(**kwargs)
    )
    monkeypatch.setattr(
        walkforward, "execute_daily", lambda *args, **kwargs: []
    )
    walkforward.run_walkforward(
        ["short", "ready"],
        ("2024-01-01", "2024-05-10"),
        TradingConfig(),
        train_days=120,
        test_days=3,
    )

    assert seen and all(set(scores) <= {"ready"} for scores in seen)
    assert any(set(scores) == {"ready"} for scores in seen)


def test_ms_fallback_uses_following_calendar_month_end(monkeypatch):
    import core.walkforward as walkforward

    dates = pd.date_range("2023-09-01", "2024-05-31", freq="D")
    nav = {
        f"F{index}": pd.Series(
            np.cumprod(
                1.0 + np.full(len(dates), 0.001 * (index + 1))
            ),
            index=dates,
        )
        for index in range(3)
    }
    monkeypatch.setattr(
        walkforward,
        "compute_nav_factors",
        lambda values, min_nav=120: {"factor": float(values[-1])},
    )
    observations = walkforward.compute_factor_ic_series(
        list(nav),
        nav,
        "factor",
        "2024-02-01",
        "2024-04-30",
        return_observations=True,
    )

    assert observations[0]["return_end_date"] == "2024-03-31"
    assert observations[1]["return_end_date"] == "2024-04-30"


def test_regime_drawdown_uses_three_intervals():
    from core.regime import _calc_max_dd_3m

    result = _calc_max_dd_3m(pd.Series([100.0, 80.0, 70.0, 60.0]))
    assert result.iloc[:3].isna().all()
    assert result.iloc[3] == pytest.approx(-40.0)


def test_regime_lookup_is_strictly_before_signal_day():
    from core.regime import get_regime, get_regime_mask

    regimes = pd.DataFrame(
        {
            "date": ["2024-05-31", "2024-06-28"],
            "regime": ["bull", "bear"],
        }
    )
    same_day = pd.Timestamp("2024-06-28 15:00:00", tz="Asia/Shanghai")
    next_day = pd.Timestamp("2024-06-29 09:00:00", tz="Asia/Shanghai")

    assert get_regime(regimes, same_day) == "bull"
    assert get_regime(regimes, next_day) == "bear"
    assert get_regime_mask(regimes, [same_day], "bull") == [True]
    assert get_regime_mask(regimes, [next_day], "bear") == [True]


def test_regime_validation_rejects_neutral_and_unknown():
    from core.regime import validate_regimes

    assert not validate_regimes(
        pd.DataFrame({"date": [1, 2], "regime": ["neutral", "neutral"]})
    )
    assert not validate_regimes(
        pd.DataFrame({"date": [1, 2], "regime": ["unknown", "unknown"]})
    )


def test_load_regimes_keeps_real_last_observation_date(monkeypatch, tmp_path):
    import core.regime as regime

    index_dir = tmp_path / "raw" / "market" / "index"
    index_dir.mkdir(parents=True)
    pd.DataFrame(
        {
            "date": ["2024-01-31", "2024-02-29", "2024-03-15"],
            "close": [100.0, 110.0, 105.0],
        }
    ).to_csv(index_dir / f"{regime.BENCHMARK}.csv", index=False)
    monkeypatch.setattr(regime, "DATA_DIR", tmp_path)
    monkeypatch.setattr(regime, "REGIME_CACHE", tmp_path / "regimes.csv")

    result = regime.load_regimes(force_recompute=True)

    assert result["date"].iloc[-1] == pd.Timestamp("2024-03-15")
    assert not list(tmp_path.glob(".regimes.*.tmp"))


@pytest.mark.parametrize(
    "bad_value", [float("nan"), float("inf"), np.float64("nan")]
)
def test_lookahead_compare_rejects_non_finite_float(bad_value):
    from core.backtest.lookahead import _compare

    cutoff = datetime(2026, 12, 2, tzinfo=timezone.utc)
    baseline = {
        "fit": {("F", cutoff): {"metric": bad_value, "selected": True}}
    }
    replay = {
        "fit": {("F", cutoff): {"metric": 1.0, "selected": False}}
    }
    first, signal_flip = _compare(
        baseline, replay, frozenset({"selected"}), 1e-9
    )

    assert first is not None
    assert first["kind"] == "non_finite_float"
    assert signal_flip is None


def test_lookahead_checks_coverage_in_every_stage():
    from core.backtest.lookahead import audit_lookahead

    cutoff = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
    rows = [
        {"available_at": "2026-12-01T00:00:00+00:00", "value": 1.0}
    ]

    def pipeline(rows, context):
        return {
            "intermediate": {},
            "final": {("F", cutoff): {"factor": 1.0}},
        }

    result = audit_lookahead(
        rows,
        pipeline,
        assets_by_time={cutoff: ["F"]},
        warmup_start=datetime(2026, 12, 1, tzinfo=timezone.utc),
        exact_columns=[],
    )

    assert result["status"] == "not_evaluable"
    assert result["cutoffs"][0]["missing_assets"] == ["F"]
    assert result["not_evaluable_count"] == 1


def test_lookahead_keeps_not_evaluable_before_candidate_difference():
    from core.backtest.lookahead import audit_lookahead

    first = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
    second = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
    rows = [
        {"available_at": "2026-12-01T00:00:00+00:00", "value": 1.0},
        {"available_at": "2026-12-03T00:00:00+00:00", "value": 3.0},
        {"available_at": "2026-12-05T00:00:00+00:00", "value": 9.0},
    ]

    def pipeline(rows, context):
        by_time = {
            datetime.fromisoformat(row["available_at"]): row["value"]
            for row in rows
        }
        return {
            "fit": {
                ("F", first): {"factor": by_time[min(by_time)]},
                ("F", second): {"factor": by_time[max(by_time)]},
            }
        }

    result = audit_lookahead(
        rows,
        pipeline,
        assets_by_time={first: ["F", "G"], second: ["F"]},
        warmup_start=datetime(2026, 12, 1, tzinfo=timezone.utc),
        exact_columns=[],
    )

    assert result["status"] == "candidate_difference"
    assert result["not_evaluable_count"] == 1
    record = result["not_evaluable"][0]
    assert record["decision_at"] == first.isoformat()
    assert record["missing_assets"] == ["G"]


def _ledger_event(event_id, kind, at, **fields):
    return {"event_id": event_id, "kind": kind, "at": at, **fields}


def _redeem_open_ledger():
    from core.backtest.paper_ledger import _Ledger

    ledger = _Ledger()
    events = [
        _ledger_event(
            "cash", "cashflow", "2026-12-02T09:00:00+08:00", amount=1000
        ),
        _ledger_event(
            "buy",
            "place",
            "2026-12-02T09:01:00+08:00",
            order_id="b",
            code="F",
            side="buy",
            quantity=300,
            reserve=300,
        ),
        _ledger_event(
            "fill",
            "fill",
            "2026-12-02T09:02:00+08:00",
            order_id="b",
            quantity=300,
            price=1,
        ),
        _ledger_event(
            "redeem",
            "redeem_submit",
            "2026-12-02T14:59:59+08:00",
            order_id="r",
            code="F",
            quantity=300,
            cutoff="15:00:00",
            trading_dates=["2026-12-02", "2026-12-03"],
            pricing_date="2026-12-02",
        ),
    ]
    for event in events:
        ledger.apply(event)
    return ledger


@pytest.mark.parametrize("provided", ["nav", "nav_available_at"])
def test_redeem_confirm_rejects_half_nav_fields(provided):
    ledger = _redeem_open_ledger()
    fields = {
        provided: "1.04"
        if provided == "nav"
        else "2026-12-02T20:00:00+08:00"
    }
    event = _ledger_event(
        "confirm",
        "redeem_confirm",
        "2026-12-03T10:00:00+08:00",
        order_id="r",
        **fields,
    )

    with pytest.raises(
        ValueError,
        match="^nav and nav_available_at must be provided together$",
    ):
        ledger.apply(event)


def test_publish_nav_rejects_preclose_same_day_timestamp():
    from core.backtest.paper_ledger import _Ledger

    ledger = _Ledger()
    event = _ledger_event(
        "nav",
        "publish_nav",
        "2026-12-02T20:00:00+08:00",
        code="F",
        pricing_date="2026-12-02",
        nav_available_at="2026-12-02T00:00:00+08:00",
        nav="1.04",
    )
    with pytest.raises(ValueError, match="not yet available"):
        ledger.apply(event)

    event["event_id"] = "nav-close"
    event["nav_available_at"] = "2026-12-02T15:00:00+08:00"
    ledger.apply(event)


def test_paper_batch_rejects_symlinked_run_directory(monkeypatch, tmp_path):
    from core.backtest.paper_ledger import run_paper_batch

    original = Path.is_symlink
    run_dir = tmp_path / "ledger-link"
    monkeypatch.setattr(
        Path,
        "is_symlink",
        lambda self: self == run_dir or original(self),
    )

    with pytest.raises(ValueError, match="must not be a symbolic link"):
        run_paper_batch([], run_dir)


def test_paper_report_omits_zero_share_holding():
    ledger = _redeem_open_ledger()
    ledger.apply(
        _ledger_event(
            "nav",
            "publish_nav",
            "2026-12-02T20:00:00+08:00",
            code="F",
            pricing_date="2026-12-02",
            nav_available_at="2026-12-02T20:00:00+08:00",
            nav="1.04",
        )
    )
    ledger.apply(
        _ledger_event(
            "confirm",
            "redeem_confirm",
            "2026-12-03T10:00:00+08:00",
            order_id="r",
        )
    )

    assert "F" not in ledger.report()["holdings"]
