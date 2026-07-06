from __future__ import annotations

import sys
import types

import numpy as np
import pandas as pd

import core.data_fetcher as data_fetcher
import core.metrics as metrics


def _install_fake_akshare(monkeypatch, handler) -> None:
    fake_akshare = types.SimpleNamespace(fund_open_fund_info_em=handler)
    monkeypatch.setitem(sys.modules, "akshare", fake_akshare)


def _unit_nav_raw() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "净值日期": ["2026-01-01", "2026-01-02", "2026-01-03"],
            "单位净值": ["1.0000", "1.0100", "1.0200"],
            "日增长率": ["0.00", "1.00", "0.99"],
        }
    )


def test_fetch_fund_nav_includes_acc_nav_when_fully_covered(monkeypatch) -> None:
    def fake_fund_open_fund_info_em(symbol: str, indicator: str, period: str) -> pd.DataFrame:
        assert symbol == "000001"
        assert period == "成立来"
        if indicator == "单位净值走势":
            return _unit_nav_raw()
        if indicator == "累计净值走势":
            return pd.DataFrame(
                {
                    "净值日期": ["2026-01-01", "2026-01-02", "2026-01-03"],
                    "累计净值": ["1.0000", "1.1100", "1.1200"],
                }
            )
        raise AssertionError(f"unexpected indicator: {indicator}")

    _install_fake_akshare(monkeypatch, fake_fund_open_fund_info_em)

    df = data_fetcher.fetch_fund_nav_from_akshare("000001")

    assert {"date", "nav", "unit_nav", "daily_return_pct", "acc_nav"} <= set(df.columns)
    assert "adjusted_nav" not in df.columns
    np.testing.assert_allclose(df["nav"].to_numpy(), df["unit_nav"].to_numpy())
    assert not np.allclose(df["acc_nav"].to_numpy(), df["unit_nav"].to_numpy())
    assert df.attrs["nav_type"] == "unit_nav"
    assert df.attrs["return_basis"] == "acc_nav"
    assert df.attrs["acc_nav_available"] is True

    return_selection = metrics.select_nav_series(df, usage="return_metric")
    execution_selection = metrics.select_nav_series(df, usage="execution_price")

    assert return_selection.selected_column == "acc_nav"
    assert return_selection.return_basis == "acc_nav"
    assert execution_selection.selected_column == "unit_nav"
    assert execution_selection.return_basis == "execution_price_unit_nav"


def test_fetch_fund_nav_returns_unit_only_when_acc_nav_fetch_fails(monkeypatch) -> None:
    def fake_fund_open_fund_info_em(symbol: str, indicator: str, period: str) -> pd.DataFrame:
        if indicator == "单位净值走势":
            return _unit_nav_raw()
        if indicator == "累计净值走势":
            raise RuntimeError("acc nav unavailable")
        raise AssertionError(f"unexpected indicator: {indicator}")

    _install_fake_akshare(monkeypatch, fake_fund_open_fund_info_em)

    df = data_fetcher.fetch_fund_nav_from_akshare("000001")

    assert {"date", "nav", "unit_nav", "daily_return_pct"} <= set(df.columns)
    assert "acc_nav" not in df.columns
    assert "adjusted_nav" not in df.columns
    np.testing.assert_allclose(df["nav"].to_numpy(), df["unit_nav"].to_numpy())
    assert df.attrs["return_basis"] == "unit_nav_unadjusted"
    assert df.attrs["acc_nav_available"] is False

    selection = metrics.select_nav_series(df, usage="return_metric")

    assert selection.selected_column == "unit_nav"
    assert selection.return_basis == "unit_nav_unadjusted"


def test_fetch_fund_nav_drops_partial_acc_nav_coverage(monkeypatch) -> None:
    def fake_fund_open_fund_info_em(symbol: str, indicator: str, period: str) -> pd.DataFrame:
        if indicator == "单位净值走势":
            return _unit_nav_raw()
        if indicator == "累计净值走势":
            return pd.DataFrame(
                {
                    "净值日期": ["2026-01-01", "2026-01-03"],
                    "累计净值": ["1.0000", "1.1200"],
                }
            )
        raise AssertionError(f"unexpected indicator: {indicator}")

    _install_fake_akshare(monkeypatch, fake_fund_open_fund_info_em)

    df = data_fetcher.fetch_fund_nav_from_akshare("000001")

    assert "acc_nav" not in df.columns
    assert "adjusted_nav" not in df.columns
    assert df.attrs["return_basis"] == "unit_nav_unadjusted"
    assert df.attrs["acc_nav_available"] is False
    metrics.validate_nav_dataframe(df, context="partial_acc_nav_coverage")

    selection = metrics.select_nav_series(df, usage="return_metric")

    assert selection.selected_column == "unit_nav"
    assert selection.return_basis == "unit_nav_unadjusted"
