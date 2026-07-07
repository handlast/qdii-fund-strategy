from __future__ import annotations

from core.trading.settlement_calendar import resolve_settlement_date


def test_resolve_settlement_date_qdii_fund_rule_overrides_subscribe_confirmation() -> None:
    rules = [
        {
            "fund_code": "QDII001",
            "side": "subscribe",
            "trade_date": "2026-07-01",
            "lag_days": 1,
            "lag_basis": "business_days",
            "confirm_date": "2026-07-04",
        }
    ]

    resolved = resolve_settlement_date(
        fund_code="QDII001",
        side="subscribe",
        trade_date="2026-07-01",
        lag_days=1,
        lag_basis="business_days",
        fund_rule_calendar=rules,
    )

    assert resolved == "2026-07-04"


def test_resolve_settlement_date_qdii_fund_rule_overrides_redeem_settlement() -> None:
    rules = [
        {
            "fund_code": "QDII001",
            "side": "redeem",
            "trade_date": "2026-07-02",
            "lag_days": 1,
            "lag_basis": "business_days",
            "settlement_date": "2026-07-08",
        }
    ]

    resolved = resolve_settlement_date(
        fund_code="QDII001",
        side="redeem",
        trade_date="2026-07-02",
        lag_days=1,
        lag_basis="business_days",
        fund_rule_calendar=rules,
    )

    assert resolved == "2026-07-08"


def test_resolve_settlement_date_qdii_rule_missing_falls_back_to_business_days() -> None:
    rules = [
        {
            "fund_code": "OTHER",
            "side": "subscribe",
            "trade_date": "2026-07-03",
            "lag_days": 1,
            "lag_basis": "business_days",
            "confirm_date": "2026-07-10",
        }
    ]

    resolved = resolve_settlement_date(
        fund_code="QDII001",
        side="subscribe",
        trade_date="2026-07-03",
        lag_days=1,
        lag_basis="business_days",
        fund_rule_calendar=rules,
    )

    assert resolved == "2026-07-06"


def test_resolve_settlement_date_qdii_rule_does_not_override_lag_zero() -> None:
    resolved = resolve_settlement_date(
        fund_code="QDII001",
        side="subscribe",
        trade_date="2026-07-01",
        lag_days=0,
        lag_basis="business_days",
        fund_rule_calendar=[
            {
                "fund_code": "QDII001",
                "side": "subscribe",
                "trade_date": "2026-07-01",
                "confirm_date": "2026-07-04",
            }
        ],
    )

    assert resolved == "2026-07-01"
