from __future__ import annotations

from datetime import date
from decimal import Decimal as D
import inspect

import numpy as np
import pandas as pd
import pytest
from scipy.stats import pearsonr, spearmanr

from core.backtest.data import (
    BacktestData,
    FundCandidate,
    PositionedFund,
    ScoredFund,
)
from core.backtest.engine import (
    BacktestConfig,
    _get_monthly_return,
    run_backtest,
)
from core.ic_engine import (
    _nav_forward_pair,
    compute_panel_ic_by_regime,
    compute_quantile_returns,
    compute_ts_ic,
)
from scripts import run_b2_broad_v1_1 as b2_cli


def _research_nav(values: dict[str, float]) -> pd.Series:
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


def test_run_backtest_uses_holding_month_and_renormalises_valid_positions() -> None:
    data = BacktestData(
        universe={"A": "A", "B": "B"},
        nav_cache={
            "A": _research_nav({"2025-12-31": 100.0, "2026-01-31": 110.0}),
        },
    )
    data.load_signals = lambda *_args, **_kwargs: {}  # type: ignore[method-assign]
    data.load_holdings = lambda **_kwargs: pd.DataFrame()  # type: ignore[method-assign]

    def select_fn(_data, **_kwargs):
        return [
            FundCandidate("A", "A", None, "fixture"),
            FundCandidate("B", "B", None, "fixture"),
        ]

    def score_fn(candidates, _data, _as_of, **_kwargs):
        return [ScoredFund(c.code, c.name, c.sector, 1.0) for c in candidates]

    def position_fn(funds, _data, **_kwargs):
        return [
            PositionedFund(
                fund.code, fund.name, fund.sector, 1.0, 0.8 if fund.code == "A" else 0.4
            )
            for fund in funds
        ], "normal"

    config = BacktestConfig(
        name="m1-holding-month-fixture",
        date_range=("2026-01-01", "2026-01-31"),
        top_k=2,
        cost_bps=10.0,
        min_confidence=0.0,
        benchmark="equal_weight",
        select_fn=select_fn,
        score_fn=score_fn,
        position_fn=position_fn,
    )

    result = run_backtest(config, data)[0]
    ledger = result.metadata["period_ledger"]

    assert result.metadata["decision_date"] == "2025-12-31"
    assert ledger["return_start_nav_date"] == "2025-12-31"
    assert ledger["return_end_nav_date"] == "2026-01-31"
    assert result.metadata["benchmark"]["decision_date"] == "2025-12-31"
    assert result.selected_funds[0].return_month == "2026-01"
    assert result.selected_funds[0].forward_return == pytest.approx(10.0)

    assert result.metadata["excluded_funds"] == {
        "B": "missing_or_stale_decision_or_month_end_nav"
    }
    assert result.metadata["current_weights"] == {"A": pytest.approx(1.0)}
    assert sum(result.metadata["current_weights"].values()) == pytest.approx(1.0)
    assert result.metadata["weight_normalization_policy"] == (
        "relative_weights_renormalized_after_nav_exclusion"
    )
    assert result.metadata["requested_weight_sum"] == pytest.approx(1.2)
    assert result.metadata["valid_requested_weight_sum"] == pytest.approx(0.8)

    assert result.metadata["net_return"] is not None
    assert result.metadata["net_return"] == pytest.approx(ledger["net_return"])
    assert result.metadata["net_return"] == pytest.approx(0.099)
    assert result.metadata["net_return_status"] == "blocked_missing_fee_schedule"


def test_monthly_gap_check_is_limited_to_the_return_window() -> None:
    nav = pd.Series(
        [1.0, 1.0, 1.1],
        index=pd.to_datetime(["2020-01-01", "2025-12-31", "2026-01-31"]),
    )

    assert _get_monthly_return(nav, 2026, 1) == pytest.approx(0.1)


def test_quantile_direction_and_incomplete_bins_are_not_filled_with_zero() -> None:
    dates = pd.date_range("2024-01-01", periods=14, freq="D")
    daily_returns = np.array([-0.02, -0.01, 0.0, 0.01, 0.02])
    nav = pd.DataFrame(
        {
            f"f{index}": np.r_[1.0, np.cumprod(np.full(13, 1.0 + value))]
            for index, value in enumerate(daily_returns)
        },
        index=dates,
    )
    factors = {f"f{index}": float(index + 1) for index in range(5)}
    panels = {dt: factors for dt in dates[:13]}

    reverse_result = compute_quantile_returns(
        panels,
        nav,
        direction=-1,
        forward_days=1,
        quantiles=5,
        min_obs=5,
    )
    assert reverse_result is not None
    assert reverse_result["long_short"] < 0
    assert reverse_result["long_short"] == pytest.approx(
        reverse_result["mean_by_quantile"][5] - reverse_result["mean_by_quantile"][1]
    )

    tied_factors = {"f0": 1.0, "f1": 1.0, "f2": 2.0, "f3": 2.0, "f4": 3.0}
    tied_result = compute_quantile_returns(
        {dt: tied_factors for dt in dates[:13]},
        nav,
        direction=1,
        forward_days=1,
        quantiles=5,
        min_obs=5,
    )
    assert tied_result is None


def test_forward_pair_rejects_gaps_above_limit() -> None:
    nav = pd.DataFrame(
        {"A": [1.0, 1.1, 1.2]},
        index=pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-20"]),
    )

    start, end, _, _, reason = _nav_forward_pair(
        nav,
        "A",
        pd.Timestamp("2024-01-01"),
        horizon=2,
        max_gap_days=5,
    )
    assert reason == "excessive_nav_gap"
    assert np.isnan(start) and np.isnan(end)


def test_regime_dates_are_normalised_before_lookup(monkeypatch) -> None:
    import core.ic_engine as ic_engine

    captured: list[pd.Timestamp] = []

    def fake_single_ic(_factor_values, _nav, dt, *_args, **_kwargs):
        captured.append(dt)
        return 0.1

    monkeypatch.setattr(ic_engine, "_compute_single_cross_section_ic", fake_single_ic)
    regimes = pd.DataFrame({"date": ["2024-01-01T08:30:00"], "regime": ["bull"]})

    result = compute_panel_ic_by_regime(
        {pd.Timestamp("2024-01-01 13:00"): {"A": 1.0}},
        pd.DataFrame({"A": [1.0]}, index=pd.to_datetime(["2024-01-01"])),
        direction=1,
        regimes=regimes,
        min_periods=1,
    )

    assert result["bull"]["mean_ic"] == pytest.approx(0.1)
    assert captured == [pd.Timestamp("2024-01-01")]


def test_time_series_pearson_p_value_and_basis_metadata() -> None:
    dates = pd.date_range("2024-01-01", periods=24, freq="D")
    x = np.arange(23, dtype=float)
    daily_returns = 0.001 * (x + 1.0)
    daily_returns[0] = 0.2
    nav_values = np.r_[1.0, np.cumprod(1.0 + daily_returns)]
    nav = pd.DataFrame(
        {"A": nav_values, "B": nav_values.copy()},
        index=dates,
    )
    basis = {
        "A": "unit_nav_unadjusted_research_only",
        "B": "unit_nav_unadjusted_research_only",
    }
    gate = {
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "gate_unlock": False,
        "production_allowed": False,
    }
    nav.attrs.update({"nav_basis_by_code": basis, "gate_snapshot": gate})
    factor = pd.Series(np.arange(1.0, 25.0), index=dates)

    result = compute_ts_ic(
        factor,
        nav,
        forward_days=1,
        method="pearson",
    )

    assert result is not None
    expected = pearsonr(x, daily_returns).pvalue
    spearman = spearmanr(x, daily_returns).pvalue
    assert round(float(spearman), 4) != round(float(expected), 4)
    assert result["p_value"] == pytest.approx(round(float(expected), 4))
    assert result["basis_metadata"] == {
        "nav_basis_by_code": basis,
        "gate_snapshot": gate,
    }


def _quote_payload(*, stamp: str = "20261201150000") -> str:
    lines = []
    for index, code in enumerate(b2_cli.WEIGHTS, start=1):
        fields = [""] * 49
        fields[1] = f"ETF-{index}"
        fields[2] = code
        fields[3] = "10.03"
        fields[4] = "10.00"
        fields[30] = stamp
        fields[47] = "9.80"
        fields[48] = "10.20"
        lines.append(f'v_sh{code}="{"~".join(fields)}";')
    return "\n".join(lines)


class _FakeResponse:
    status = 200

    def __init__(self, body: bytes) -> None:
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, limit: int) -> bytes:
        assert limit == b2_cli.MAX_QUOTE_RESPONSE_BYTES + 1
        return self.body


def test_b2_fetch_uses_stdlib_validation_and_explicit_quote_date(monkeypatch) -> None:
    payload = _quote_payload()
    calls: list[tuple[object, int]] = []

    def fake_urlopen(url, timeout):
        calls.append((url, timeout))
        return _FakeResponse(payload.encode("gb18030"))

    monkeypatch.setattr(b2_cli.urllib.request, "urlopen", fake_urlopen)
    quotes, quote_date = b2_cli.fetch_quotes()

    assert calls and calls[0][1] == 8
    assert set(quotes) == set(b2_cli.WEIGHTS)
    assert quote_date == date(2026, 12, 1)
    source = inspect.getsource(b2_cli)
    assert "curl.exe" not in source
    assert "subprocess" not in source

    with pytest.raises(ValueError, match="timestamp"):
        b2_cli._parse_quote_response(_quote_payload(stamp="2026-12-01"))


def test_b2_order_plan_uses_explicit_asset_classes_and_cent_fees(monkeypatch) -> None:
    reordered_weights = {
        "511010": D(".4"),
        "512890": D(".2"),
        "510300": D(".2"),
        "510500": D(".2"),
    }
    monkeypatch.setattr(b2_cli, "WEIGHTS", reordered_weights)
    monkeypatch.setattr(b2_cli, "FEE", D(".00055"))
    today = date(2026, 12, 1)
    quotes = {
        code: (f"ETF-{code}", today, D("10.03"), D("10.00"), D("9.80"), D("10.20"))
        for code in reordered_weights
    }
    holdings = dict.fromkeys(reordered_weights, 0)

    result = b2_cli.plan(
        "100000",
        holdings,
        quotes,
        today,
        quote_date=today,
    )

    final_holdings = dict(holdings)
    for order in result["orders"]:
        direction = 1 if order["side"] == "买入" else -1
        final_holdings[order["code"]] += direction * order["shares"]
        expected_fee = (D(str(order["amount"])) * D(".00055")).quantize(D("0.01"))
        assert D(str(order["fee"])) == expected_fee

    market_value = {
        code: D(final_holdings[code]) * quotes[code][2] for code in reordered_weights
    }
    total = sum(market_value.values()) + D(str(result["cash"]))
    expected_equity = float(
        100 * sum(market_value[code] for code in b2_cli.EQUITY_CODES) / total
    )
    expected_bond = float(
        100 * sum(market_value[code] for code in b2_cli.BOND_CODES) / total
    )

    assert result["quote_date"] == today.isoformat()
    assert result["equity_pct"] == pytest.approx(expected_equity)
    assert result["bond_pct"] == pytest.approx(expected_bond)
    assert result["equity_pct"] + result["bond_pct"] < 100.0
