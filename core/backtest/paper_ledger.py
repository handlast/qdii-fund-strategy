"""Offline CNY paper ledger. Pass a JSON event array and a dedicated directory.

Each event has event_id, at (timezone required), and kind. Cashflow takes a
signed amount. Place takes order_id, code, side, quantity, and reserve for
buys. Fill takes order_id, quantity, price, and optional fee. Cancel takes
order_id. Redeem_submit takes order_id, code, quantity, cutoff (Shanghai
local time), and trading_dates. Publish_nav takes code, pricing_date,
nav_available_at, and nav. Redeem_confirm takes order_id and optional fee.
It may supply nav and nav_available_at together if not already recorded.
Redeem_settle takes order_id. Use decimal strings for fractional inputs.
"""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Any

from core.backtest.canonical import canonical_json_bytes, canonical_json_sha256
from core.backtest.contract import research_result_gate, validate_result_gate


_SCALE = 10**6  # Shares and unit NAV are exact to six places.
_CNY = _SCALE**2  # A share-times-NAV product needs no bucket-level rounding.
_MARKET_TZ = timezone(timedelta(hours=8))
_DATABASE = "paper_ledger.sqlite3"


def _scaled(value: object, scale: int, field: str) -> int:
    if type(value) not in (int, str):
        raise ValueError(f"{field} must be an exact decimal string or an integer")
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"invalid {field}") from exc
    if not parsed.is_finite():
        raise ValueError(f"invalid {field}")
    if parsed.is_zero():
        return 0
    if not -(len(str(scale)) - 1) <= parsed.adjusted() <= 17:
        raise ValueError(f"{field} exceeds supported magnitude or precision")
    numerator, denominator = parsed.as_integer_ratio()
    units, remainder = divmod(numerator * scale, denominator)
    if remainder:
        raise ValueError(f"{field} exceeds supported precision")
    return units


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"missing {field}")
    return value


def _timestamp(value: object) -> datetime:
    parsed = datetime.fromisoformat(_text(value, "timestamp"))
    if parsed.utcoffset() is None:
        raise ValueError("timestamp must have an explicit timezone")
    return parsed.astimezone(timezone.utc)


def _format_units(value: int, scale: int) -> str:
    whole, fractional = divmod(abs(value), scale)
    prefix = "-" if value < 0 else ""
    return f"{prefix}{whole}.{fractional:0{len(str(scale)) - 1}d}"


def redemption_pricing_date(
    submitted_at: datetime, cutoff: time, trading_dates: Sequence[date]
) -> date:
    """Apply the caller-supplied product/channel cutoff to a frozen exchange calendar."""
    if submitted_at.utcoffset() is None or cutoff.tzinfo is not None:
        raise ValueError("submission needs a timezone and cutoff must be a local time")
    local = submitted_at.astimezone(_MARKET_TZ)
    earliest = local.date() + timedelta(days=local.time() >= cutoff)
    candidates = [day for day in trading_dates if day >= earliest]
    if not candidates:
        raise ValueError("trading calendar does not cover redemption pricing")
    return min(candidates)


@dataclass
class _Order:
    code: str
    side: str
    remaining: int
    cash_reserved: int = 0
    status: str = "open"
    pricing_date: str | None = None
    nav_available_at: str | None = None
    confirmed_at: str | None = None
    settled_at: str | None = None
    locked_nav: int | None = None
    receivable: int = 0


class _Ledger:
    def __init__(self) -> None:
        self.cash = 0
        self.shares: dict[str, int] = {}
        self.marks: dict[str, int] = {}
        self.latest_nav_dates: dict[str, date] = {}
        self.published_nav: dict[tuple[str, str], tuple[datetime, int]] = {}
        self.orders: dict[str, _Order] = {}
        self.last_at: datetime | None = None

    def _holding_value(self) -> int:
        return sum(
            quantity * self.marks[code] for code, quantity in self.shares.items()
        ) + sum(
            order.remaining * (order.locked_nav - self.marks[order.code])
            for order in self.orders.values()
            if order.status == "open" and order.locked_nav is not None
        )

    def balances(self) -> dict[str, int]:
        balances = {
            "available_cash": self.cash,
            "frozen_cash": sum(order.cash_reserved for order in self.orders.values()),
            "holdings_value_incl_frozen": self._holding_value(),
            "receivables": sum(order.receivable for order in self.orders.values()),
            "payables": 0,  # Fully funded orders, no borrowing or deferred purchases.
        }
        balances["total_equity"] = (
            balances["available_cash"]
            + balances["frozen_cash"]
            + balances["holdings_value_incl_frozen"]
            + balances["receivables"]
            - balances["payables"]
        )
        return balances

    def _reserved_shares(self, code: str) -> int:
        return sum(
            order.remaining
            for order in self.orders.values()
            if order.code == code and order.status == "open" and order.side != "buy"
        )

    def _submit(self, kind: str, event: Mapping[str, Any], at: datetime) -> None:
        order_id = _text(event.get("order_id"), "order_id")
        code = _text(event.get("code"), "code")
        quantity = _scaled(event["quantity"], _SCALE, "quantity")
        if order_id in self.orders or quantity <= 0:
            raise ValueError("duplicate order or nonpositive quantity")
        side = "redeem" if kind == "redeem_submit" else event.get("side")
        if side not in ("buy", "sell", "redeem") or (
            side == "redeem" and kind != "redeem_submit"
        ):
            raise ValueError("invalid order side")
        order = _Order(code, side, quantity)
        if side == "buy":
            order.cash_reserved = _scaled(event["reserve"], _CNY, "reserve")
            if not 0 < order.cash_reserved <= self.cash:
                raise ValueError("insufficient available cash for order")
            self.cash -= order.cash_reserved
        elif quantity > self.shares.get(code, 0) - self._reserved_shares(code):
            raise ValueError("insufficient available shares for order")
        if side == "redeem":
            trading_dates = [date.fromisoformat(day) for day in event["trading_dates"]]
            cutoff = time.fromisoformat(event["cutoff"])
            pricing = redemption_pricing_date(at, cutoff, trading_dates).isoformat()
            if "pricing_date" in event and event["pricing_date"] != pricing:
                raise ValueError("pricing_date conflicts with the cutoff and calendar")
            if (code, pricing) in self.published_nav:
                raise ValueError(
                    "cannot submit a redemption at an already published pricing NAV"
                )
            order.pricing_date = pricing
        self.orders[order_id] = order

    def _publish_nav(
        self, code: str, pricing: str, event: Mapping[str, Any], at: datetime
    ) -> int:
        pricing_day = date.fromisoformat(pricing)
        available = _timestamp(event["nav_available_at"])
        market_close = datetime.combine(pricing_day, time(15), _MARKET_TZ)
        unit_nav = _scaled(event["nav"], _SCALE, "nav")
        if (
            available > at
            or available.astimezone(_MARKET_TZ).date() < pricing_day
            or (
                available.astimezone(_MARKET_TZ).date() == pricing_day
                and available < market_close
            )
        ):
            raise ValueError("pricing NAV was not yet available")
        if unit_nav <= 0:
            raise ValueError("NAV must be positive")
        key = (code, pricing_day.isoformat())
        prior = self.published_nav.get(key)
        if prior is not None and prior != (available, unit_nav):
            raise ValueError(
                "published pricing NAV conflicts with its previous observation"
            )
        before = self._holding_value()
        self.published_nav[key] = (available, unit_nav)
        latest = self.latest_nav_dates.get(code)
        if latest is None or pricing_day >= latest:
            self.marks[code] = unit_nav
            self.latest_nav_dates[code] = pricing_day
        for order in self.orders.values():
            if (
                order.status == "open"
                and order.code == code
                and order.pricing_date == key[1]
            ):
                order.nav_available_at = available.isoformat()
                order.locked_nav = unit_nav
        return self._holding_value() - before

    def _fill(self, order: _Order, event: Mapping[str, Any], fee: int) -> int:
        quantity = _scaled(event["quantity"], _SCALE, "quantity")
        price = _scaled(event["price"], _SCALE, "price")
        if (
            order.status != "open"
            or order.side == "redeem"
            or not 0 < quantity <= order.remaining
        ):
            raise ValueError("invalid fill for order")
        if price <= 0:
            raise ValueError("fill price must be positive")
        code = order.code
        mark = self.marks.setdefault(code, price)
        gross = quantity * price
        if order.side == "buy":
            if gross + fee > order.cash_reserved:
                raise ValueError("fill exceeds reserved cash")
            order.cash_reserved -= gross + fee
            self.shares[code] = self.shares.get(code, 0) + quantity
            revaluation = quantity * (mark - price)
        else:
            if fee > gross:
                raise ValueError("fee exceeds sale proceeds")
            self.cash += gross - fee
            self.shares[code] -= quantity
            revaluation = quantity * (price - mark)
        order.remaining -= quantity
        if order.remaining == 0:
            order.status = "filled"
            self.cash += order.cash_reserved
            order.cash_reserved = 0
        return revaluation

    def apply(self, event: Mapping[str, Any]) -> dict[str, Any]:
        at = _timestamp(event["at"])
        if self.last_at is not None and at < self.last_at:
            raise ValueError("events must be in nondecreasing timestamp order")
        self.last_at = at
        before = self.balances()["total_equity"]
        revaluation = fee = cashflow = 0
        kind = event["kind"]
        if kind == "cashflow":
            cashflow = _scaled(event["amount"], _CNY, "amount")
            self.cash += cashflow
        elif kind in ("place", "redeem_submit"):
            self._submit(kind, event, at)
        elif kind == "publish_nav":
            code = _text(event.get("code"), "code")
            revaluation = self._publish_nav(code, event["pricing_date"], event, at)
        elif kind in ("fill", "cancel", "redeem_confirm", "redeem_settle"):
            order = self.orders[_text(event.get("order_id"), "order_id")]
            if kind in ("fill", "redeem_confirm"):
                fee = _scaled(event.get("fee", 0), _CNY, "fee")
                if fee < 0:
                    raise ValueError("fee cannot be negative")
            if kind == "fill":
                revaluation = self._fill(order, event, fee)
            elif kind == "cancel":
                if order.status != "open" or order.side == "redeem":
                    raise ValueError("only an open exchange order can be canceled")
                self.cash += order.cash_reserved
                order.cash_reserved = 0
                order.status = "canceled"
            elif kind == "redeem_confirm":
                if order.status != "open" or order.pricing_date is None:
                    raise ValueError("invalid redemption confirmation")
                has_nav = "nav" in event
                has_nav_available_at = "nav_available_at" in event
                if has_nav != has_nav_available_at:
                    raise ValueError(
                        "nav and nav_available_at must be provided together"
                    )
                if has_nav:
                    revaluation = self._publish_nav(
                        order.code, order.pricing_date, event, at
                    )
                if order.locked_nav is None:
                    raise ValueError("confirmation requires the published pricing NAV")
                gross = order.remaining * order.locked_nav
                if fee > gross:
                    raise ValueError("fee exceeds redemption proceeds")
                self.shares[order.code] -= order.remaining
                order.remaining = 0
                order.receivable = gross - fee
                order.confirmed_at = at.isoformat()
                order.status = "confirmed"
            else:
                if order.status != "confirmed":
                    raise ValueError("settlement requires a confirmed redemption")
                self.cash += order.receivable
                order.receivable = 0
                order.settled_at = at.isoformat()
                order.status = "settled"
        else:
            raise ValueError(f"unknown paper ledger event: {kind}")

        after = self.balances()
        if self.cash < 0 or any(qty < 0 for qty in self.shares.values()):
            raise ValueError("paper ledger cannot borrow cash or shares")
        if after["total_equity"] - before != revaluation - fee + cashflow:
            raise ValueError("unexplained equity change")
        return {
            "event_id": event["event_id"],
            "kind": kind,
            "equity_before": _format_units(before, _CNY),
            "balances": {
                key: _format_units(value, _CNY) for key, value in after.items()
            },
            "revaluation_pnl": _format_units(revaluation, _CNY),
            "fees": _format_units(-fee, _CNY),
            "external_cashflows": _format_units(cashflow, _CNY),
        }

    def report(self) -> dict[str, Any]:
        return {
            "balances": {
                key: _format_units(value, _CNY)
                for key, value in self.balances().items()
            },
            "holdings": {
                code: {
                    "total_shares": _format_units(quantity, _SCALE),
                    "frozen_shares": _format_units(self._reserved_shares(code), _SCALE),
                    "available_shares": _format_units(
                        quantity - self._reserved_shares(code), _SCALE
                    ),
                    "mark": _format_units(self.marks[code], _SCALE),
                }
                for code, quantity in self.shares.items()
                if quantity > 0
            },
            "orders": {
                order_id: {
                    **asdict(order),
                    "remaining": _format_units(order.remaining, _SCALE),
                    "cash_reserved": _format_units(order.cash_reserved, _CNY),
                    "receivable": _format_units(order.receivable, _CNY),
                    "locked_nav": (
                        _format_units(order.locked_nav, _SCALE)
                        if order.locked_nav is not None
                        else None
                    ),
                }
                for order_id, order in self.orders.items()
            },
        }


def _publish(path: Path, body: bytes) -> None:
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as handle:
            temporary = Path(handle.name)
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _validate_ledger_paths(run_dir: Path, database: Path) -> None:
    if run_dir.is_symlink():
        raise ValueError("paper ledger directory must not be a symbolic link")
    if run_dir.exists() and not run_dir.is_dir():
        raise ValueError("paper ledger path must be a directory")
    if run_dir.exists() and not database.exists() and any(run_dir.iterdir()):
        raise ValueError("paper ledger requires a dedicated directory")
    if database.is_symlink():
        raise ValueError("paper ledger database must be an independent file")
    if database.exists() and database.stat().st_nlink != 1:
        raise ValueError("paper ledger database must be an independent file")


def run_paper_batch(
    events: Sequence[Mapping[str, Any]], run_dir: Path
) -> dict[str, Any]:
    """Freeze an input batch, commit each event once, then publish from the committed result."""
    frozen = canonical_json_bytes(list(events))
    snapshot = json.loads(frozen)
    input_hash = sha256(frozen).hexdigest()
    database = run_dir / _DATABASE
    _validate_ledger_paths(run_dir, database)
    run_dir.mkdir(parents=True, exist_ok=True)
    _validate_ledger_paths(run_dir, database)

    with closing(sqlite3.connect(database, timeout=30)) as connection:
        # Recheck immediately after opening to narrow the check/open window.
        _validate_ledger_paths(run_dir, database)
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "CREATE TABLE IF NOT EXISTS paper_events (seq INTEGER PRIMARY KEY, event_id TEXT UNIQUE, payload BLOB)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS paper_runs (input_hash TEXT PRIMARY KEY, snapshot BLOB, report BLOB)"
        )
        if (
            connection.execute(
                "SELECT 1 FROM paper_runs WHERE input_hash = ?", (input_hash,)
            ).fetchone()
            is None
        ):
            ledger = _Ledger()
            prior = {}
            # ponytail: replay this small offline ledger on append. Add checkpoints if replay becomes material.
            for event_id, payload in connection.execute(
                "SELECT event_id, payload FROM paper_events ORDER BY seq"
            ):
                ledger.apply(json.loads(payload))
                prior[event_id] = payload
            audit = []
            for event in snapshot:
                event_id = _text(event.get("event_id"), "event_id")
                payload = canonical_json_bytes(event)
                if event_id in prior:
                    if prior[event_id] != payload:
                        raise ValueError(
                            f"conflicting payload for event_id: {event_id}"
                        )
                    continue
                audit.append(ledger.apply(event))
                connection.execute(
                    "INSERT INTO paper_events (event_id, payload) VALUES (?, ?)",
                    (event_id, payload),
                )
                prior[event_id] = payload
            result = {
                **ledger.report(),
                **research_result_gate(
                    {"status": "pass", "ref": "report.json#/balances"}
                ),
                "research_only": True,
                "gate_unlock": False,
                "commit_id": canonical_json_sha256(
                    {
                        "input_hash": input_hash,
                        "journal": [
                            sha256(payload).hexdigest() for payload in prior.values()
                        ],
                    }
                ),
                "input_snapshot_sha256": input_hash,
                "events_applied": audit,
            }
            connection.execute(
                "INSERT INTO paper_runs VALUES (?, ?, ?)",
                (input_hash, frozen, canonical_json_bytes(result)),
            )
        connection.commit()
        frozen, published = connection.execute(
            "SELECT snapshot, report FROM paper_runs WHERE input_hash = ?",
            (input_hash,),
        ).fetchone()

    report = json.loads(published)
    validate_result_gate(report)
    commit_id = report["commit_id"]
    if (
        len(commit_id) != 64
        or any(char not in "0123456789abcdef" for char in commit_id)
        or report["input_snapshot_sha256"] != input_hash
        or sha256(frozen).hexdigest() != input_hash
    ):
        raise ValueError("committed report does not match the input snapshot")
    output = run_dir / commit_id
    if output.is_symlink() or output.resolve().parent != run_dir.resolve():
        raise ValueError("paper report directory must be local to its ledger")
    output.mkdir(exist_ok=True)
    summary = (
        f"# Paper ledger\n\nCommit `{commit_id}`\n\n"
        f"Events applied: {len(report['events_applied'])}\n\n"
        + "".join(
            f"- {key}: {value} CNY\n" for key, value in report["balances"].items()
        )
    )
    for name, body in (
        ("input_snapshot.json", frozen),
        ("report.json", published),
        ("report.md", summary.encode("utf-8")),
    ):
        target = output / name
        if target.is_symlink():
            raise ValueError("paper report target must be an independent file")
        if not target.is_file() or target.read_bytes() != body:
            _publish(target, body)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("events_json", type=Path)
    parser.add_argument("run_dir", type=Path)
    args = parser.parse_args()
    inputs = json.loads(args.events_json.read_text(encoding="utf-8"))
    if not isinstance(inputs, list):
        parser.error("events_json must contain an array of events")
    print(run_paper_batch(inputs, args.run_dir)["commit_id"])
