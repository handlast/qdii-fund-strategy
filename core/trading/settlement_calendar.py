"""Settlement-date resolver for research/backtest T trading lag assumptions."""

from __future__ import annotations

from datetime import date, datetime, timedelta


def _to_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value)[:10]
    return date.fromisoformat(text)


def _normalize_holidays(settlement_holidays: object | None) -> set[date]:
    if settlement_holidays is None:
        return set()
    if not isinstance(settlement_holidays, (set, list, tuple)):
        raise TypeError("settlement_holidays must be a set/list/tuple of date-like values")
    return {_to_date(value) for value in settlement_holidays}


def resolve_settlement_date(
    fund_code: str | None,
    side: str,
    trade_date: str,
    lag_days: int,
    lag_basis: str = "calendar_days",
    settlement_holidays: object | None = None,
    roll_rule: str = "following",
) -> str:
    """Resolve a concrete confirmation/settlement date for research backtests.

    This is a fixture-level resolver only. It does not model real fund-company,
    QDII, exchange, or sales-channel settlement calendars.
    """
    del fund_code, side

    if roll_rule != "following":
        raise ValueError(f"unsupported settlement roll_rule: {roll_rule!r}")

    trade_dt = _to_date(trade_date)
    if lag_basis not in {"calendar_days", "business_days"}:
        raise ValueError(f"unsupported settlement lag_basis: {lag_basis!r}")
    if lag_days <= 0:
        return trade_dt.isoformat()

    if lag_basis == "calendar_days":
        return (trade_dt + timedelta(days=lag_days)).isoformat()

    holidays = _normalize_holidays(settlement_holidays)
    current = trade_dt
    counted = 0
    while counted < lag_days:
        current += timedelta(days=1)
        if current.weekday() >= 5 or current in holidays:
            continue
        counted += 1
    return current.isoformat()
