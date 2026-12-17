from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from core.research import etf_crowding_guard as crowding
from core.research import cvar_tail_allocation as cvar
from core.research import fx_qdii_tilt as fx
from core.research import regime_risk_parity as risk_parity
from scripts import run_b2_research_suite_v2 as suite


ASSETS = ("510300", "510500", "512890", "511010")


def _returns(rows: int = 180, seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    index = pd.bdate_range("2023-01-02", periods=rows)
    frame = pd.DataFrame(
        rng.normal(0.0, [0.012, 0.014, 0.009, 0.003], (rows, len(ASSETS))),
        index=index,
        columns=ASSETS,
    )
    return frame


def _assert_long_only(weights: dict[str, float]) -> None:
    assert all(value >= 0.0 for value in weights.values())
    assert sum(weights.values()) == pytest.approx(1.0, abs=1e-9)


def test_regime_risk_parity_is_causal_bounded_and_deadbanded() -> None:
    returns = _returns()
    regimes = pd.Series(
        np.where(np.arange(len(returns)) % 45 < 15, "bear", "neutral"),
        index=returns.index,
    )
    cut = 130
    baseline = risk_parity.compute_regime_risk_parity_weights(
        returns,
        regimes,
        min_weight=0.05,
        max_weight=0.50,
        deadband=0.03,
        min_state_samples=10,
    )
    changed_returns = returns.copy()
    changed_returns.iloc[cut:] *= -8.0
    changed_regimes = regimes.copy()
    changed_regimes.iloc[cut:] = "bull"
    mutated = risk_parity.compute_regime_risk_parity_weights(
        changed_returns,
        changed_regimes,
        min_weight=0.05,
        max_weight=0.50,
        deadband=0.03,
        min_state_samples=10,
    )

    pd.testing.assert_series_equal(baseline.iloc[cut], mutated.iloc[cut])
    assert (baseline >= 0.0).all().all()
    assert (baseline <= 0.50 + 1e-12).all().all()
    assert baseline.sum(axis=1).sub(1.0).abs().max() < 1e-9

    frozen = risk_parity.compute_regime_risk_parity_weights(
        returns,
        regimes,
        deadband=1.0,
        min_state_samples=10,
    )
    assert frozen.iloc[-1].to_dict() == pytest.approx(
        {code: 0.25 for code in ASSETS}
    )


def test_crowding_score_and_buy_guard_are_causal_and_block_only_additions() -> None:
    index = pd.bdate_range("2023-01-02", periods=300)
    rng = np.random.default_rng(21)
    prices = pd.DataFrame(
        100.0 * np.cumprod(1.0 + rng.normal(0.0005, 0.01, (len(index), 1)), axis=0),
        index=index,
        columns=["510500"],
    )
    amount = pd.DataFrame(
        rng.lognormal(12.0, 0.4, (len(index), 1)),
        index=index,
        columns=["510500"],
    )
    turnover = amount.copy()
    premium = pd.DataFrame(
        np.linspace(-1.0, 8.0, len(index)),
        index=index,
        columns=["510500"],
    )
    cut = 240
    args = {
        "amount": amount,
        "turnover": turnover,
        "premium_pct": premium,
    }
    baseline = crowding.compute_etf_crowding_scores(prices, **args)
    changed_prices = prices.copy()
    changed_prices.iloc[cut:] *= 2.5
    changed_amount = amount.copy()
    changed_amount.iloc[cut:] *= 10.0
    changed_turnover = turnover.copy()
    changed_turnover.iloc[cut:] *= 10.0
    changed_premium = premium.copy()
    changed_premium.iloc[cut:] = 40.0
    mutated = crowding.compute_etf_crowding_scores(
        changed_prices,
        amount=changed_amount,
        turnover=changed_turnover,
        premium_pct=changed_premium,
    )

    pd.testing.assert_series_equal(baseline.iloc[cut], mutated.iloc[cut])
    assert baseline[cut:].to_numpy().min() >= 0.0
    assert baseline[cut:].to_numpy().max() <= 1.0

    target = {"510300": 0.50, "510500": 0.20, "511010": 0.30}
    current = {"510300": 0.30, "510500": 0.30, "511010": 0.40}
    guarded = crowding.apply_crowding_buy_guard(
        target,
        current,
        {"510300": 0.95},
    )

    _assert_long_only(guarded)
    assert guarded["510300"] <= current["510300"]
    assert guarded["511010"] == pytest.approx(0.50)

    reducing = crowding.apply_crowding_buy_guard(
        {"510300": 0.20, "510500": 0.40, "511010": 0.40},
        current,
        {"510300": 0.95},
    )
    assert reducing["510300"] == pytest.approx(0.20)
    assert crowding.apply_crowding_buy_guard(
        target,
        current,
        {"510300": 0.84},
    ) == pytest.approx(target)


def _fx_inputs(rows: int = 900) -> tuple[pd.Series, pd.Series, pd.Series]:
    index = pd.bdate_range("2021-01-04", periods=rows)
    phase = np.arange(rows, dtype=float)
    fx_values = 6.5 + 0.25 * np.sin(phase / 80.0) + phase * 0.00002
    us = 3.2 + 0.5 * np.sin(phase / 130.0)
    cn = 2.5 + 0.3 * np.cos(phase / 90.0)
    return (
        pd.Series(fx_values, index=index),
        pd.Series(us, index=index),
        pd.Series(cn, index=index),
    )


def test_fx_tilt_is_causal_bounded_and_degrades_safely() -> None:
    fx_series, us_rate, cn_rate = _fx_inputs(1100)
    kwargs = {
        "carry_window": 120,
        "ppp_window": 360,
        "trend_windows": (30, 60),
    }
    baseline = fx.compute_qdii_fx_multiplier_series(
        fx_series,
        us_rate,
        cn_rate,
        **kwargs,
    )
    cut = 900
    changed_fx = fx_series.copy()
    changed_us = us_rate.copy()
    changed_cn = cn_rate.copy()
    changed_fx.iloc[cut:] *= 1.8
    changed_us.iloc[cut:] = 15.0
    changed_cn.iloc[cut:] = -5.0
    mutated = fx.compute_qdii_fx_multiplier_series(
        changed_fx,
        changed_us,
        changed_cn,
        **kwargs,
    )

    pd.testing.assert_series_equal(baseline.iloc[cut], mutated.iloc[cut])
    multipliers = baseline["multiplier"].dropna()
    assert multipliers.between(0.5, 1.2).all()
    assert not bool(baseline.loc[baseline.index >= fx_series.index[720], "degraded"].iloc[-1])

    missing = fx.compute_qdii_fx_multiplier_series(
        pd.Series(np.nan, index=fx_series.index),
        us_rate,
        cn_rate,
        **kwargs,
    )
    assert missing["multiplier"].eq(1.0).all()
    assert missing["degraded"].all()
    latest = fx.compute_qdii_fx_multiplier(
        fx_series.iloc[:100],
        us_rate.iloc[:100],
        cn_rate.iloc[:100],
    )
    assert latest["multiplier"] == pytest.approx(1.0)
    assert latest["degraded"] is True


def test_min_cvar_is_causal_long_only_and_improves_an_extreme_tail() -> None:
    rows = 150
    index = pd.bdate_range("2023-01-02", periods=rows)
    extreme = np.zeros(rows, dtype=bool)
    extreme[112:120] = True
    returns = pd.DataFrame(
        index=index,
        data={
            "510300": np.where(extreme, -0.08, 0.001),
            "510500": np.where(extreme, 0.012, 0.0015),
            "512890": np.where(extreme, 0.008, 0.0008),
            "511010": np.where(extreme, 0.004, 0.0004),
        },
    )
    cut = index[-12]
    baseline = cvar.compute_min_cvar_weights(
        returns,
        bounds=(0.10, 0.50),
        prev_weights=None,
        turnover_penalty=0.0,
        window=60,
        as_of=cut,
    )
    changed = returns.copy()
    changed.loc[index >= cut, "510500"] = -0.99
    mutated = cvar.compute_min_cvar_weights(
        changed,
        bounds=(0.10, 0.50),
        prev_weights=None,
        turnover_penalty=0.0,
        window=60,
        as_of=cut,
    )

    assert baseline == mutated
    _assert_long_only(baseline)
    equal = {code: 0.25 for code in ASSETS}
    equal_tail = cvar.portfolio_cvar_95(
        returns.loc[:cut],
        equal,
        window=60,
    )
    optimized_tail = cvar.portfolio_cvar_95(
        returns.loc[:cut],
        baseline,
        window=60,
    )
    assert equal_tail > 0.0
    assert optimized_tail < equal_tail * 0.50


def test_unified_suite_reports_all_modules_and_research_only_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rng = np.random.default_rng(2026)
    index = pd.bdate_range("2019-01-02", "2021-12-31")
    prices = pd.DataFrame(
        100.0
        * np.cumprod(
            1.0
            + rng.normal(
                [0.0003, 0.00035, 0.00025, 0.00015],
                [0.010, 0.012, 0.008, 0.002],
                (len(index), len(ASSETS)),
            ),
            axis=0,
        ),
        index=index,
        columns=ASSETS,
    )
    monkeypatch.setattr(
        suite,
        "PERIOD_BOUNDARIES",
        {
            "in_sample": ("2019-01-01", "2020-12-31"),
            "out_of_sample": ("2021-01-01", "2021-12-31"),
        },
    )
    monkeypatch.setattr(suite, "RTL_OFFSETS", (1, 5))
    monkeypatch.setattr(suite, "discover_cache", lambda **_: None)

    report = suite.run_suite(
        prices,
        regime_path=Path("missing-regimes.csv"),
    )
    oos = report["periods"]["out_of_sample"]

    assert report["research_only"] is True
    assert report["gate_unlock"] is False
    assert report["production_default_weights_modified"] is False
    assert set(oos["modules"]) == {
        "stock_bond_regime",
        "risk_premium_allocation",
        "rtl_cost_aware_tranched_rebalance",
        "vol_target_overlay",
        "regime_risk_parity",
        "etf_crowding_guard",
        "fx_qdii_tilt",
        "cvar_tail_allocation",
    }
    assert all(
        module["auto_gate"]["label"] in {"KEEP_CANDIDATE", "REJECTED"}
        for module in oos["modules"].values()
    )
    assert oos["modules"]["fx_qdii_tilt"]["auto_gate"]["label"] == "REJECTED"
    assert oos["modules"]["risk_premium_allocation"]["auto_gate"]["label"] == "REJECTED"
    assert set(oos["same_risk_controls"]) == {
        "static_50_50",
        "fixed_bond40_cvar",
    }
    diagnostics = oos["modules"]["cvar_tail_allocation"]["weight_diagnostics"]
    assert diagnostics["decision_count"] > 0
    assert sum(diagnostics["average_weights"].values()) == pytest.approx(1.0)
    assert 0.0 <= diagnostics["bond_cap_share"] <= 1.0
    same_risk_gate = oos["modules"]["cvar_tail_allocation"][
        "same_risk_control_gate"
    ]
    assert same_risk_gate["label"] in {"PASS", "FAIL"}
    if not same_risk_gate["criteria_met"]:
        assert oos["modules"]["cvar_tail_allocation"]["auto_gate"]["label"] == "REJECTED"
    markdown = suite.render_markdown(report)
    assert "P2-4 同风险对照组证伪" in markdown
    assert "平均目标权重" in markdown
    assert "静态 50/50" in markdown
    assert "锁定国债 40%" in markdown


def test_fixed_bond40_control_keeps_bond_locked_and_equities_invested() -> None:
    returns = _returns(rows=180)
    prices = 100.0 * (1.0 + returns).cumprod()

    decisions = suite._fixed_bond40_cvar_decisions(prices)
    cut = prices.index[130]
    changed = prices.copy()
    changed.loc[changed.index >= cut] *= 5.0
    mutated = suite._fixed_bond40_cvar_decisions(changed)

    assert np.allclose(decisions["511010"].to_numpy(), 0.40)
    assert np.allclose(
        decisions[list(suite.EQUITY_ASSETS)].sum(axis=1).to_numpy(),
        0.60,
    )
    assert (decisions >= 0.0).all().all()
    assert np.allclose(decisions.sum(axis=1).to_numpy(), 1.0)
    assert (decisions[list(suite.EQUITY_ASSETS)] <= 0.50 + 1e-9).all().all()
    pd.testing.assert_frame_equal(
        decisions.loc[decisions.index <= cut],
        mutated.loc[mutated.index <= cut],
    )


def test_same_risk_gate_rejects_static_50_50_lookalike() -> None:
    control = {
        "cagr": 0.05,
        "sharpe": 0.80,
        "max_dd": -0.10,
        "cvar_95": -0.015,
        "annual_turnover": 0.50,
    }
    gate = suite._same_risk_control_gate(
        oos={
            "OOS_CAGR": control["cagr"],
            "OOS_Sharpe": control["sharpe"],
            "OOS_MaxDD": control["max_dd"],
            "OOS_CVaR_95": control["cvar_95"],
            "Annual_Turnover": control["annual_turnover"],
            "RTL_cagr_spread_bps": 100.0,
        },
        control=control,
        status="evaluated",
        degraded=False,
    )

    assert gate["label"] == "FAIL"
    assert gate["criteria_met"] is False
    assert "no_material_improvement_over_static_50_50" in gate["reasons"]
