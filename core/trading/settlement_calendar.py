"""Settlement-date resolver for research/backtest T trading lag assumptions."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timedelta
import math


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


def _is_blank(value: object) -> bool:
    return (
        value is None
        or (isinstance(value, float) and math.isnan(value))
        or str(value).strip().lower() in {"", "nan", "nat", "none"}
    )


def _as_rule_rows(fund_rule_calendar: object | None) -> list[dict[str, object]]:
    if fund_rule_calendar is None:
        return []

    if hasattr(fund_rule_calendar, "to_dict"):
        records = fund_rule_calendar.to_dict("records")
        if isinstance(records, list):
            return [dict(row) for row in records if isinstance(row, Mapping)]

    if isinstance(fund_rule_calendar, Mapping):
        for key in ("rules", "fixture_rules", "fund_rules"):
            if key in fund_rule_calendar:
                return _as_rule_rows(fund_rule_calendar[key])

        rule_keys = {
            "fund_code",
            "side",
            "trade_date",
            "lag_days",
            "lag_basis",
            "settlement_holidays",
            "roll_rule",
            "confirm_date",
            "confirmation_date",
            "settlement_date",
            "resolved_date",
            "date",
        }
        if any(key in fund_rule_calendar for key in rule_keys):
            return [dict(fund_rule_calendar)]

        rows: list[dict[str, object]] = []
        for fund_code, by_side in fund_rule_calendar.items():
            if not isinstance(by_side, Mapping):
                continue
            for side, by_date in by_side.items():
                if isinstance(by_date, Mapping):
                    for trade_date, resolved in by_date.items():
                        row = dict(resolved) if isinstance(resolved, Mapping) else {"date": resolved}
                        row.setdefault("fund_code", fund_code)
                        row.setdefault("side", side)
                        row.setdefault("trade_date", trade_date)
                        rows.append(row)
                else:
                    rows.append({"fund_code": fund_code, "side": side, "date": by_date})
        return rows

    if isinstance(fund_rule_calendar, (list, tuple)):
        return [dict(row) for row in fund_rule_calendar if isinstance(row, Mapping)]

    raise TypeError("fund_rule_calendar must be a mapping, list/tuple of mappings, or DataFrame-like object")


def _rule_matches(
    rule: dict[str, object],
    *,
    fund_code: str | None,
    side: str,
    trade_dt: date,
    lag_days: int,
    lag_basis: str,
    settlement_holidays: object | None,
    roll_rule: str,
) -> bool:
    if not _is_blank(rule.get("fund_code")) and str(rule["fund_code"]) != str(fund_code):
        return False
    if not _is_blank(rule.get("side")) and str(rule["side"]).strip().lower() != side.lower():
        return False
    if not _is_blank(rule.get("trade_date")) and _to_date(rule["trade_date"]) != trade_dt:
        return False
    if not _is_blank(rule.get("lag_days")) and int(rule["lag_days"]) != lag_days:
        return False
    if not _is_blank(rule.get("lag_basis")) and str(rule["lag_basis"]).strip() != lag_basis:
        return False
    if not _is_blank(rule.get("roll_rule")) and str(rule["roll_rule"]).strip() != roll_rule:
        return False
    if not _is_blank(rule.get("settlement_holidays")):
        if _normalize_holidays(rule["settlement_holidays"]) != _normalize_holidays(settlement_holidays):
            return False
    return True


def _rule_resolved_date(rule: dict[str, object], side: str) -> str | None:
    side_date_keys = (
        ("confirm_date", "confirmation_date")
        if side.lower() == "subscribe"
        else ("settlement_date",)
    )
    for key in (*side_date_keys, "resolved_date", "date"):
        value = rule.get(key)
        if not _is_blank(value):
            return _to_date(value).isoformat()
    return None


def resolve_settlement_date(
    fund_code: str | None,
    side: str,
    trade_date: str,
    lag_days: int,
    lag_basis: str = "calendar_days",
    settlement_holidays: object | None = None,
    roll_rule: str = "following",
    fund_rule_calendar: object | None = None,
) -> str:
    """Resolve a concrete confirmation/settlement date for research backtests.

    This is a fixture-level resolver only. It does not model real fund-company,
    QDII, exchange, or sales-channel settlement calendars.
    """
    if roll_rule != "following":
        raise ValueError(f"unsupported settlement roll_rule: {roll_rule!r}")

    trade_dt = _to_date(trade_date)
    if lag_basis not in {"calendar_days", "business_days"}:
        raise ValueError(f"unsupported settlement lag_basis: {lag_basis!r}")
    if lag_days <= 0:
        return trade_dt.isoformat()

    for rule in _as_rule_rows(fund_rule_calendar):
        if _rule_matches(
            rule,
            fund_code=fund_code,
            side=side,
            trade_dt=trade_dt,
            lag_days=lag_days,
            lag_basis=lag_basis,
            settlement_holidays=settlement_holidays,
            roll_rule=roll_rule,
        ):
            resolved_date = _rule_resolved_date(rule, side)
            if resolved_date is None:
                raise ValueError("matched fund_rule_calendar rule is missing a resolved date")
            return resolved_date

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
