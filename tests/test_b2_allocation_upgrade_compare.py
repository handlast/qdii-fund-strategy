from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from scripts import run_b2_allocation_upgrade_compare as compare

ALL_ASSETS = (*compare.BASE_ASSETS, *compare.EXTRA_ASSETS)


def _prices(
    *,
    years: tuple[int, ...] = (2019, 2020, 2021),
    assets: tuple[str, ...] = ALL_ASSETS,
    seed: int = 202612,
) -> pd.DataFrame:
    index = pd.bdate_range(f"{years[0]}-01-02", f"{years[-1]}-12-31")
    rng = np.random.default_rng(seed)
    drift = np.linspace(0.0002, 0.0007, len(assets))
    volatility = np.linspace(0.002, 0.014, len(assets))
    returns = rng.normal(drift, volatility, (len(index), len(assets)))
    return pd.DataFrame(
        100.0 * np.cumprod(1.0 + returns, axis=0),
        index=index,
        columns=assets,
    )


def _assert_long_only_sum_one(row: pd.Series) -> None:
    assert (row >= 0.0).all()
    assert row.sum() == pytest.approx(1.0, abs=1e-9)


def test_static_weight_sets_are_long_only_and_sum_to_one() -> None:
    for weights in (
        compare.STATIC_B2_WEIGHTS,
        compare.UPGRADE_A1_WEIGHTS,
        compare.UPGRADE_B_WEIGHTS,
    ):
        assert all(value >= 0.0 for value in weights.values())
        assert sum(weights.values()) == pytest.approx(1.0, abs=1e-12)

    assert set(compare.STATIC_B2_WEIGHTS) == set(compare.BASE_ASSETS)
    assert set(compare.UPGRADE_A1_WEIGHTS) == {
        *compare.BASE_ASSETS,
        compare.GOLD_ASSET,
    }
    assert set(compare.UPGRADE_B_WEIGHTS) == set(ALL_ASSETS)


def test_dynamic_five_asset_weights_keep_equity_bounds_and_fixed_legs() -> None:
    prices = _prices(assets=(*compare.BASE_ASSETS, compare.GOLD_ASSET))
    decisions = compare.compute_dynamic_decisions(
        prices,
        fixed_weights=compare.DYNAMIC_FIXED_WEIGHTS[
            "upgrade_a2_gold_eq_cvar"
        ],
    )

    assert not decisions.empty
    assert np.allclose(
        decisions[list(compare.EQUITY_ASSETS)].sum(axis=1),
        0.60,
        atol=1e-9,
    )
    assert (decisions[list(compare.EQUITY_ASSETS)] >= 0.10 - 1e-9).all().all()
    assert (decisions[list(compare.EQUITY_ASSETS)] <= 0.35 + 1e-9).all().all()
    assert decisions[compare.GOLD_ASSET].eq(0.10).all()
    assert decisions["511010"].eq(0.30).all()
    for _, row in decisions.iterrows():
        _assert_long_only_sum_one(row)


def test_dynamic_cvar_decisions_are_invariant_to_same_day_and_future_changes() -> None:
    prices = _prices(assets=(*compare.BASE_ASSETS, compare.GOLD_ASSET))
    fixed = compare.DYNAMIC_FIXED_WEIGHTS["upgrade_a2_gold_eq_cvar"]
    baseline = compare.compute_dynamic_decisions(
        prices,
        fixed_weights=fixed,
    )
    # Tamper at an actual monthly decision date.  Even the decision for that
    # date may only use shifted returns through the preceding observation.
    cut_date = baseline.index[len(baseline) // 2]
    changed = prices.copy()
    changed.loc[changed.index >= cut_date] *= np.linspace(
        1.4,
        8.0,
        len(changed.columns),
    )
    mutated = compare.compute_dynamic_decisions(
        changed,
        fixed_weights=fixed,
    )

    pd.testing.assert_frame_equal(
        baseline.loc[baseline.index <= cut_date],
        mutated.loc[mutated.index <= cut_date],
    )
    assert baseline.index[baseline.index > cut_date].size > 0


def test_inner_join_does_not_fill_a_missing_optional_asset_observation() -> None:
    index = pd.DatetimeIndex(["2020-01-02", "2020-01-03", "2020-01-06"])
    base = pd.DataFrame(
        {
            "510300": [1.0, 1.1, 1.2],
            "510500": [2.0, 2.1, 2.2],
            "512890": [3.0, 3.1, 3.2],
            "511010": [4.0, 4.1, 4.2],
        },
        index=index,
    )
    extra = pd.DataFrame(
        {
            "518880": [5.0, 5.1, 5.2],
            "513500": [6.0, np.nan, 6.2],
        },
        index=index,
    )

    aligned = compare.align_market_prices(base, extra)

    assert list(aligned.index) == [index[0], index[2]]
    assert aligned["513500"].notna().all()
    assert aligned.loc[index[2], "513500"] == pytest.approx(6.2)


def test_fetch_cache_skips_optional_513500_when_fetch_fails(
    tmp_path: Path,
) -> None:
    base = _prices(years=(2019,), assets=compare.BASE_ASSETS)
    calls: list[str] = []

    def fetch(code: str, _start: str, end: str) -> pd.DataFrame:
        calls.append(code)
        if code == "513500":
            raise RuntimeError("optional provider unavailable")
        dates = pd.DatetimeIndex([base.index[0], pd.Timestamp(end)])
        frame = pd.DataFrame(
            {"date": dates, "close": [1.0, 1.2]},
        )
        frame.attrs["provider"] = "offline-test-hfq"
        return frame

    cache_path = tmp_path / "extra_assets_hfq.csv"
    extra, manifest = compare.prepare_extra_asset_cache(
        cache_path=cache_path,
        base_prices=base,
        refresh=True,
        fetcher=fetch,
    )

    assert calls == ["518880", "513500"]
    assert list(extra.columns) == ["518880"]
    assert manifest["status"] == "fetched_with_optional_skip"
    assert manifest["failed_codes"] == ["513500"]
    assert manifest["available_codes"] == ["518880"]
    cached = compare.load_extra_cache(cache_path, require_gold=True)
    assert list(cached.columns) == ["518880"]


def test_report_has_periods_annual_weights_and_tranche_comparison(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prices = _prices(years=(2019, 2020, 2021))
    monkeypatch.setattr(
        compare,
        "PERIOD_BOUNDARIES",
        {
            "in_sample": ("2019-01-01", "2020-12-31"),
            "out_of_sample": ("2021-01-01", "2021-12-31"),
        },
    )
    monkeypatch.setattr(compare, "RTL_OFFSETS", (1, 5))

    report = compare.run_allocation_comparison(
        prices,
        extra_manifest={
            "status": "offline_test",
            "available_codes": ["518880", "513500"],
        },
    )

    assert report["research_only"] is True
    assert report["gate_unlock"] is False
    assert report["data"]["six_asset_enabled"] is True
    assert set(report["periods"]["out_of_sample"]["strategies"]) == set(
        compare.STRATEGY_LABELS
    )
    assert set(report["annual_2019_2026"]) == set(compare.STRATEGY_LABELS)
    assert set(report["annual_2019_2026"]["static_b2_60_40"]) == {
        "2019",
        "2020",
        "2021",
    }
    assert set(report["dynamic_weight_diagnostics"]["in_sample"]) == {
        "fixed_bond40_cvar",
        "upgrade_a2_gold_eq_cvar",
    }
    tranche = report["best_strategy_two_tranche_comparison"]
    assert tranche["best_strategy"] in compare.STRATEGY_LABELS
    assert set(tranche["scopes"]) == {
        "full_2019_2026",
        "in_sample",
        "out_of_sample",
    }
    assert all(
        scope["cost_aware_verdict"] in {"USE_TRANCHED", "USE_SINGLE_DAY"}
        for scope in tranche["scopes"].values()
    )
    markdown = compare.render_markdown(report)
    assert "2019–2026 逐年收益与年内最大回撤" in markdown
    assert "严格按共同交易日内连接" in markdown
    assert "2-tranche" in markdown


def test_report_skips_six_asset_strategy_when_global_asset_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prices = _prices(
        years=(2019, 2021),
        assets=(*compare.BASE_ASSETS, compare.GOLD_ASSET),
    )
    monkeypatch.setattr(
        compare,
        "PERIOD_BOUNDARIES",
        {
            "in_sample": ("2019-01-01", "2019-12-31"),
            "out_of_sample": ("2021-01-01", "2021-12-31"),
        },
    )
    monkeypatch.setattr(compare, "RTL_OFFSETS", (1,))

    report = compare.run_allocation_comparison(
        prices,
        extra_manifest={
            "status": "fetched_with_optional_skip",
            "available_codes": ["518880"],
            "failed_codes": ["513500"],
        },
    )

    assert report["data"]["six_asset_enabled"] is False
    assert "upgrade_b_global_static" not in report["strategies"]
    assert "已按规则跳过第六套方案" in compare.render_markdown(report)
