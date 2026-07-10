"""Synthetic, test-only executable specification for total-return mechanics.

This fixture uses no external data and does not approve a source, formula,
transform, adjusted NAV, or Gate state.  All business identifiers are
``SYNTH_*`` values.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from random import Random
from types import MappingProxyType
from typing import Dict, Iterable, List, Mapping, Optional, Tuple
import unittest


SEED = 20260710
D = Decimal
UTC = timezone.utc
BASE_TIME = datetime(2026, 7, 10, 9, tzinfo=UTC)
TimelinePosition = Tuple[datetime, int]


class ContractViolation(ValueError):
    """Raised when the synthetic reference model would violate the contract."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ContractViolation(message)


def require_text(value: Optional[str], name: str) -> str:
    require(isinstance(value, str) and value.strip() != "", "missing %s" % name)
    return value


def require_decimal(value: object, name: str, *, positive: bool = False) -> Decimal:
    require(isinstance(value, Decimal), "%s must be Decimal" % name)
    if positive:
        require(value > D("0"), "%s must be positive" % name)
    return value


def require_aware_datetime(value: object, name: str) -> datetime:
    require(isinstance(value, datetime), "missing or date-only %s" % name)
    require(value.tzinfo is not None and value.utcoffset() is not None, "%s must have timezone" % name)
    return value


def synth_time(hours: int = 0) -> datetime:
    return BASE_TIME + timedelta(hours=hours)


@dataclass(frozen=True)
class FXEvidence:
    source_identity: Optional[str]
    version_identity: Optional[str]
    snapshot_identity: Optional[str]
    rate: object
    rate_economic_datetime: object
    direction: Optional[str]
    native_currency: Optional[str]
    ledger_currency: Optional[str]
    journal_entry_identity: Optional[str]
    native_amount: object
    ledger_amount: object

    def validate(self, native_currency: str, ledger_currency: str, amount: Decimal) -> Decimal:
        require_text(self.source_identity, "FX source identity")
        require_text(self.version_identity, "FX version identity")
        require_text(self.snapshot_identity, "FX snapshot identity")
        rate = require_decimal(self.rate, "FX rate", positive=True)
        require_aware_datetime(self.rate_economic_datetime, "FX rate economic datetime")
        require(self.direction == "SYNTH_NATIVE_TO_LEDGER", "inverted or unknown FX direction")
        require(self.native_currency == native_currency, "FX native currency does not match component")
        require(self.ledger_currency == ledger_currency, "FX ledger currency does not match component")
        require_text(self.journal_entry_identity, "FX journal entry identity")
        require(require_decimal(self.native_amount, "FX native amount", positive=True) == amount, "FX native amount does not match component")
        ledger_amount = require_decimal(self.ledger_amount, "FX ledger amount", positive=True)
        require(ledger_amount == amount * rate, "FX ledger amount does not reconcile")
        return rate


class FXJournal:
    """One immutable conversion journal entry per synthetic component."""

    def __init__(self) -> None:
        self._used_entry_ids: set[str] = set()
        self._used_components: set[str] = set()

    def attach_ledger_history(self, entry_ids: set[str], component_ids: set[str]) -> None:
        self._used_entry_ids = entry_ids
        self._used_components = component_ids

    def convert_once(
        self,
        amount: Decimal,
        native_currency: str,
        ledger_currency: str,
        evidence: Optional[FXEvidence],
        component_identity: str,
    ) -> Decimal:
        require_decimal(amount, "native amount", positive=True)
        require_text(native_currency, "native currency")
        require_text(ledger_currency, "ledger currency")
        require_text(component_identity, "FX component identity")
        if native_currency == ledger_currency:
            require(evidence is None, "same-currency amount must not carry FX conversion")
            return amount
        require(evidence is not None, "missing FX evidence")
        rate = evidence.validate(native_currency, ledger_currency, amount)
        entry_id = evidence.journal_entry_identity or ""
        require(entry_id not in self._used_entry_ids, "duplicate FX conversion entry")
        require(component_identity not in self._used_components, "repeated FX overlay for component")
        self._used_entry_ids.add(entry_id)
        self._used_components.add(component_identity)
        return require_decimal(evidence.ledger_amount, "FX ledger amount", positive=True)


@dataclass(frozen=True)
class EventVersionEvidence:
    source_identity: Optional[str]
    version_identity: Optional[str]
    snapshot_identity: Optional[str]
    event_kind: Optional[str]
    economic_datetime: object
    journal_identity: Optional[str]

    def validate(self, expected_kind: str, expected_datetime: object) -> None:
        require_text(self.source_identity, "event evidence source identity")
        require_text(self.version_identity, "event evidence version identity")
        require_text(self.snapshot_identity, "event evidence snapshot identity")
        require(self.event_kind == expected_kind, "event journal kind does not match evidence")
        when = require_aware_datetime(self.economic_datetime, "event evidence economic datetime")
        expected = require_aware_datetime(expected_datetime, "event expected economic datetime")
        require(when == expected, "event journal time does not match evidence")
        require_text(self.journal_identity, "event evidence journal identity")


@dataclass(frozen=True)
class DividendEventEvidence:
    source_identity: Optional[str]
    version_identity: Optional[str]
    snapshot_identity: Optional[str]
    dividend_version_identity: Optional[str]
    entitlement_cutoff: object
    ex_nav_economic_datetime: object
    receivable_recognition: object
    payment_datetime: object
    native_amount: object
    ledger_amount: object
    native_currency: Optional[str]
    ledger_currency: Optional[str]
    fx_evidence: Optional[FXEvidence]
    path: Optional[str]
    event_version_evidence: Optional[EventVersionEvidence]

    def validate(self, ledger_currency: str, expected_native_amount: Decimal, expected_ledger_amount: Decimal) -> None:
        require_text(self.source_identity, "dividend evidence source identity")
        require_text(self.version_identity, "dividend evidence version identity")
        require_text(self.snapshot_identity, "dividend evidence snapshot identity")
        require(self.dividend_version_identity == self.version_identity, "dividend evidence version link is inconsistent")
        entitlement = require_aware_datetime(self.entitlement_cutoff, "dividend evidence entitlement cutoff")
        ex_nav = require_aware_datetime(self.ex_nav_economic_datetime, "dividend evidence ex-NAV time")
        recognition = require_aware_datetime(self.receivable_recognition, "dividend evidence recognition time")
        payment = require_aware_datetime(self.payment_datetime, "dividend evidence payment time")
        require(entitlement <= ex_nav <= recognition <= payment, "dividend evidence economic times are reversed")
        require(require_decimal(self.native_amount, "dividend evidence native amount", positive=True) == expected_native_amount,
                "dividend evidence native amount does not match facts")
        require(require_decimal(self.ledger_amount, "dividend evidence ledger amount", positive=True) == expected_ledger_amount,
                "dividend evidence ledger amount does not match facts")
        require(self.native_currency == require_text(self.native_currency, "dividend evidence native currency"),
                "dividend evidence native currency is invalid")
        require(self.ledger_currency == ledger_currency, "dividend evidence ledger currency does not match ledger")
        if self.native_currency == ledger_currency:
            require(self.fx_evidence is None, "same-currency dividend evidence has FX")
        else:
            require(self.fx_evidence is not None, "foreign dividend evidence lacks FX")
            self.fx_evidence.validate(self.native_currency or "", ledger_currency, expected_native_amount)
        require(self.path == "SYNTH_DIVIDEND", "unknown dividend evidence path")
        require(self.event_version_evidence is not None, "dividend evidence lacks event version evidence")
        self.event_version_evidence.validate("SYNTH_DIVIDEND", recognition)
        require(self.event_version_evidence.source_identity == self.source_identity,
                "dividend journal evidence source mismatch")
        require(self.event_version_evidence.version_identity == self.version_identity,
                "dividend journal evidence version mismatch")
        require(self.event_version_evidence.snapshot_identity == self.snapshot_identity,
                "dividend journal evidence snapshot mismatch")


@dataclass(frozen=True)
class PaymentEvidence:
    source_identity: Optional[str]
    version_identity: Optional[str]
    snapshot_identity: Optional[str]
    dividend_version_identity: Optional[str]
    native_amount: object
    ledger_amount: object
    payment_datetime: object
    native_currency: Optional[str]
    ledger_currency: Optional[str]
    fx_evidence: Optional[FXEvidence]
    path: Optional[str]
    event_version_evidence: Optional[EventVersionEvidence]

    def validate(self, dividend: DividendEventEvidence, amount: Decimal, ledger_currency: str) -> None:
        require_text(self.source_identity, "payment evidence source identity")
        require_text(self.version_identity, "payment evidence version identity")
        require_text(self.snapshot_identity, "payment evidence snapshot identity")
        require(self.dividend_version_identity == dividend.version_identity, "payment evidence dividend version mismatch")
        require(require_decimal(self.native_amount, "payment evidence native amount", positive=True) == dividend.native_amount,
                "payment evidence native amount mismatch")
        require(require_decimal(self.ledger_amount, "payment evidence ledger amount", positive=True) == amount,
                "payment evidence amount does not match payment")
        require(self.ledger_amount == dividend.ledger_amount, "payment evidence ledger amount mismatch")
        require(self.payment_datetime == dividend.payment_datetime, "payment evidence time mismatch")
        require(self.native_currency == dividend.native_currency, "payment evidence currency mismatch")
        require(self.ledger_currency == ledger_currency, "payment evidence ledger currency mismatch")
        require(self.fx_evidence == dividend.fx_evidence, "payment evidence FX reference mismatch")
        require(self.path == "SYNTH_CASH_PATH", "payment evidence path is not cash")
        require(self.event_version_evidence is not None, "payment evidence lacks event version evidence")
        self.event_version_evidence.validate("SYNTH_PAYMENT", require_aware_datetime(self.payment_datetime, "payment evidence time"))
        require(self.event_version_evidence.source_identity == self.source_identity,
                "payment journal evidence source mismatch")
        require(self.event_version_evidence.version_identity == self.version_identity,
                "payment journal evidence version mismatch")
        require(self.event_version_evidence.snapshot_identity == self.snapshot_identity,
                "payment journal evidence snapshot mismatch")


@dataclass(frozen=True)
class DirectReinvestmentEvidence:
    source_identity: Optional[str]
    version_identity: Optional[str]
    snapshot_identity: Optional[str]
    dividend_version_identity: Optional[str]
    native_amount: object
    ledger_amount: object
    reinvestment_datetime: object
    native_currency: Optional[str]
    ledger_currency: Optional[str]
    fx_evidence: Optional[FXEvidence]
    path: Optional[str]
    event_version_evidence: Optional[EventVersionEvidence]

    def validate(
        self,
        dividend: DividendEventEvidence,
        native_amount: Decimal,
        ledger_amount: Decimal,
        reinvestment_datetime: object,
        native_currency: str,
        ledger_currency: str,
        fx_evidence: Optional[FXEvidence],
    ) -> None:
        require_text(self.source_identity, "direct evidence source identity")
        require_text(self.version_identity, "direct evidence version identity")
        require_text(self.snapshot_identity, "direct evidence snapshot identity")
        require(self.dividend_version_identity == dividend.version_identity, "direct evidence dividend version mismatch")
        require(require_decimal(self.native_amount, "direct evidence native amount", positive=True) == native_amount,
                "direct evidence native amount mismatch")
        require(require_decimal(self.ledger_amount, "direct evidence ledger amount", positive=True) == ledger_amount,
                "direct evidence ledger amount mismatch")
        require(self.native_amount == dividend.native_amount, "direct evidence dividend native amount mismatch")
        require(self.ledger_amount == dividend.ledger_amount, "direct evidence dividend ledger amount mismatch")
        require(self.native_currency == dividend.native_currency, "direct evidence dividend currency mismatch")
        require(self.ledger_currency == dividend.ledger_currency, "direct evidence dividend ledger currency mismatch")
        require(self.fx_evidence == dividend.fx_evidence, "direct evidence dividend FX reference mismatch")
        require(self.reinvestment_datetime == require_aware_datetime(reinvestment_datetime, "direct reinvestment time"),
                "direct evidence time mismatch")
        require(self.native_currency == native_currency, "direct evidence currency mismatch")
        require(self.ledger_currency == ledger_currency, "direct evidence ledger currency mismatch")
        require(self.fx_evidence == fx_evidence, "direct evidence FX reference mismatch")
        require(self.path == "SYNTH_DIRECT_RECEIVABLE_PATH", "direct evidence path is not direct")
        require(self.event_version_evidence is not None, "direct evidence lacks event version evidence")
        self.event_version_evidence.validate("SYNTH_DIRECT_REINVESTMENT", self.reinvestment_datetime)
        require(self.event_version_evidence.source_identity == self.source_identity,
                "direct journal evidence source mismatch")
        require(self.event_version_evidence.version_identity == self.version_identity,
                "direct journal evidence version mismatch")
        require(self.event_version_evidence.snapshot_identity == self.snapshot_identity,
                "direct journal evidence snapshot mismatch")


@dataclass(frozen=True)
class DividendFacts:
    source_identity: Optional[str]
    version_identity: Optional[str]
    snapshot_identity: Optional[str]
    entitlement_cutoff: object
    ex_nav_economic_datetime: object
    receivable_recognition: object
    payment_datetime: object
    entitled_units: object
    cash_per_entitled_unit: object
    native_currency: Optional[str]
    fx_evidence: Optional[FXEvidence] = None
    event_journal_identity: Optional[str] = "SYNTH_DIVIDEND_JOURNAL"
    fee_rule: Optional[str] = "SYNTH_NO_FEE"
    tax_rule: Optional[str] = "SYNTH_NO_TAX"
    fractional_rule: Optional[str] = "SYNTH_EXACT_UNITS"
    event_evidence: Optional[DividendEventEvidence] = None

    def validate(self, ledger_currency: str) -> Decimal:
        require_text(self.source_identity, "dividend source identity")
        require_text(self.version_identity, "dividend version identity")
        require_text(self.snapshot_identity, "dividend snapshot identity")
        entitlement = require_aware_datetime(self.entitlement_cutoff, "entitlement cutoff")
        ex_nav = require_aware_datetime(self.ex_nav_economic_datetime, "ex-NAV economic datetime")
        recognition = require_aware_datetime(self.receivable_recognition, "dividend confirmation/recognition time")
        payment = require_aware_datetime(self.payment_datetime, "dividend payment time")
        require(entitlement <= ex_nav <= recognition <= payment, "dividend economic times are reversed")
        entitled = require_decimal(self.entitled_units, "entitled units", positive=True)
        cash_per_unit = require_decimal(self.cash_per_entitled_unit, "cash per entitled unit", positive=True)
        require_text(self.native_currency, "dividend currency")
        require_text(self.event_journal_identity, "dividend journal identity")
        require_text(self.fee_rule, "dividend fee rule")
        require_text(self.tax_rule, "dividend tax rule")
        require_text(self.fractional_rule, "dividend fractional-unit rule")
        if self.native_currency == ledger_currency:
            require(self.fx_evidence is None, "same-currency dividend has duplicate FX")
        else:
            require(self.fx_evidence is not None, "missing dividend FX evidence")
        native_amount = entitled * cash_per_unit
        if self.native_currency == ledger_currency:
            ledger_amount = native_amount
        else:
            fx = self.fx_evidence
            require(fx is not None, "missing dividend FX evidence")
            ledger_amount = fx.validate(self.native_currency or "", ledger_currency, native_amount)
            ledger_amount = native_amount * ledger_amount
        require(self.event_evidence is not None, "dividend lacks typed event evidence")
        self.event_evidence.validate(ledger_currency, native_amount, ledger_amount)
        require(self.event_evidence.source_identity == self.source_identity, "dividend evidence source mismatch")
        require(self.event_evidence.version_identity == self.version_identity, "dividend evidence version mismatch")
        require(self.event_evidence.snapshot_identity == self.snapshot_identity, "dividend evidence snapshot mismatch")
        require(self.event_evidence.entitlement_cutoff == entitlement, "dividend evidence entitlement mismatch")
        require(self.event_evidence.ex_nav_economic_datetime == ex_nav, "dividend evidence ex-NAV mismatch")
        require(self.event_evidence.receivable_recognition == recognition, "dividend evidence recognition mismatch")
        require(self.event_evidence.payment_datetime == payment, "dividend evidence payment mismatch")
        require(self.event_evidence.native_currency == self.native_currency, "dividend evidence currency mismatch")
        require(self.event_evidence.fx_evidence == self.fx_evidence, "dividend evidence FX mismatch")
        return native_amount


@dataclass(frozen=True)
class ReinvestmentFacts:
    path: Optional[str]
    price: object
    fee_rule: Optional[str]
    tax_rule: Optional[str]
    fractional_rule: Optional[str]
    source_identity: Optional[str] = "SYNTH_REINVESTMENT_SOURCE"
    version_identity: Optional[str] = "SYNTH_REINVESTMENT_VERSION_1"
    snapshot_identity: Optional[str] = "SYNTH_REINVESTMENT_SNAPSHOT_1"
    entitlement_cutoff: object = BASE_TIME + timedelta(hours=1)
    ex_nav_economic_datetime: object = BASE_TIME + timedelta(hours=2)
    receivable_recognition: object = BASE_TIME + timedelta(hours=3)
    payment_datetime: object = BASE_TIME + timedelta(hours=72)
    allocation_datetime: object = BASE_TIME + timedelta(hours=96)
    reinvestment_datetime: object = BASE_TIME + timedelta(hours=96)
    native_currency: Optional[str] = "SYNTH_LEDGER_CCY"
    ledger_currency: Optional[str] = "SYNTH_LEDGER_CCY"
    allocation_native: object = D("5")
    allocation_ledger: object = D("5")
    allocation_fx_evidence: Optional[FXEvidence] = None
    price_fx_evidence: Optional[FXEvidence] = None
    native_price: object = D("5")
    pricing_convention: Optional[str] = "SYNTH_OFFICIAL_REINVESTMENT_PRICE"
    cash_payment_journal_identity: Optional[str] = "SYNTH_PAYMENT_JOURNAL"
    direct_receivable_journal_identity: Optional[str] = "SYNTH_DIRECT_REINVESTMENT_JOURNAL"
    direct_no_intermediate_cash_rule: Optional[str] = "SYNTH_DIRECT_NO_CASH_CREDIT"
    dividend_evidence: Optional[DividendEventEvidence] = None
    payment_evidence: Optional[PaymentEvidence] = None
    direct_evidence: Optional[DirectReinvestmentEvidence] = None

    def validate(
        self,
        expected_path: str,
        allocation: Optional[Decimal] = None,
        *,
        registered_dividend: Optional[DividendEventEvidence] = None,
        registered_payment: Optional[PaymentEvidence] = None,
        registered_direct: Optional[DirectReinvestmentEvidence] = None,
    ) -> Decimal:
        require(self.path == expected_path, "unknown or incompatible reinvestment path")
        price = require_decimal(self.price, "reinvestment price", positive=True)
        require_text(self.source_identity, "reinvestment source identity")
        require_text(self.version_identity, "reinvestment version identity")
        require_text(self.snapshot_identity, "reinvestment snapshot identity")
        entitlement = require_aware_datetime(self.entitlement_cutoff, "reinvestment entitlement cutoff")
        ex_nav = require_aware_datetime(self.ex_nav_economic_datetime, "reinvestment ex-NAV time")
        recognition = require_aware_datetime(self.receivable_recognition, "reinvestment receivable recognition")
        allocation_time = require_aware_datetime(self.allocation_datetime, "reinvestment allocation time")
        reinvestment_time = require_aware_datetime(self.reinvestment_datetime, "reinvestment economic time")
        require(self.dividend_evidence is not None, "reinvestment lacks linked dividend evidence")
        require(self.dividend_evidence is registered_dividend, "reinvestment dividend evidence is not registered")
        dividend = self.dividend_evidence
        require(entitlement == dividend.entitlement_cutoff, "reinvestment entitlement is not linked to dividend")
        require(ex_nav == dividend.ex_nav_economic_datetime, "reinvestment ex-NAV is not linked to dividend")
        require(recognition == dividend.receivable_recognition, "reinvestment recognition is not linked to dividend")
        require(entitlement <= ex_nav <= recognition, "reinvestment economic times are reversed")
        require_text(self.native_currency, "reinvestment native currency")
        require_text(self.ledger_currency, "reinvestment ledger currency")
        native_allocation = require_decimal(self.allocation_native, "reinvestment native allocation", positive=True)
        ledger_allocation = require_decimal(self.allocation_ledger, "reinvestment ledger allocation", positive=True)
        native_price = require_decimal(self.native_price, "reinvestment native price", positive=True)
        if self.native_currency == self.ledger_currency:
            require(self.allocation_fx_evidence is None and self.price_fx_evidence is None, "same-currency reinvestment has FX")
            require(native_allocation == ledger_allocation, "same-currency reinvestment allocation differs")
            require(native_price == price, "same-currency reinvestment price differs")
        else:
            require(self.allocation_fx_evidence is not None, "missing reinvestment allocation FX")
            require(self.price_fx_evidence is not None, "missing reinvestment price FX")
            allocation_rate = self.allocation_fx_evidence.validate(
                self.native_currency or "", self.ledger_currency or "", native_allocation
            )
            price_rate = self.price_fx_evidence.validate(
                self.native_currency or "", self.ledger_currency or "", native_price
            )
            require(native_allocation * allocation_rate == ledger_allocation, "reinvestment FX allocation mismatch")
            require(native_price * price_rate == price, "reinvestment FX price mismatch")
        if allocation is not None:
            require(ledger_allocation == allocation, "reinvestment allocation lacks journal evidence")
        require(self.fee_rule == "SYNTH_NO_FEE", "reinvestment fee rule is not evidenced")
        require(self.tax_rule == "SYNTH_NO_TAX", "reinvestment tax rule is not evidenced")
        require(self.fractional_rule == "SYNTH_EXACT_UNITS", "reinvestment fractional-unit rule is not evidenced")
        require(self.pricing_convention == "SYNTH_OFFICIAL_REINVESTMENT_PRICE",
                "reinvestment pricing convention is not evidenced")
        if expected_path == "SYNTH_CASH_PATH":
            payment = require_aware_datetime(self.payment_datetime, "cash-path payment time")
            require(recognition <= payment <= allocation_time <= reinvestment_time,
                    "cash path requires recognition <= payment <= allocation <= reinvestment")
            require_text(self.cash_payment_journal_identity, "cash payment journal identity")
            require(self.payment_evidence is registered_payment, "reinvestment payment evidence is not registered")
            require(self.payment_evidence is not None, "cash reinvestment lacks typed payment evidence")
            self.payment_evidence.validate(dividend, ledger_allocation, self.ledger_currency or "")
            require(self.payment_evidence.payment_datetime == payment, "reinvestment payment time is not evidenced")
            require(self.payment_evidence.event_version_evidence is not None,
                    "payment evidence lacks event version evidence")
            require(self.cash_payment_journal_identity == self.payment_evidence.event_version_evidence.journal_identity,
                    "cash payment journal label does not match typed evidence")
        else:
            require(self.payment_datetime is None, "direct receivable path has intermediate cash credit")
            require(recognition <= allocation_time <= reinvestment_time,
                    "direct path requires recognition <= allocation <= reinvestment")
            require_text(self.direct_receivable_journal_identity, "direct reinvestment journal identity")
            require(self.direct_no_intermediate_cash_rule == "SYNTH_DIRECT_NO_CASH_CREDIT",
                    "direct no-cash rule is not evidenced")
            require(self.direct_evidence is not None, "direct reinvestment lacks typed evidence")
            require(self.direct_evidence is registered_direct, "direct reinvestment evidence is not registered")
            self.direct_evidence.validate(
                dividend,
                native_allocation,
                ledger_allocation,
                reinvestment_time,
                self.native_currency or "",
                self.ledger_currency or "",
                self.allocation_fx_evidence,
            )
            require(self.direct_evidence.event_version_evidence is not None,
                    "direct evidence lacks event version evidence")
            require(self.direct_receivable_journal_identity == self.direct_evidence.event_version_evidence.journal_identity,
                    "direct journal label does not match typed evidence")
        return price

    def consume_fx(self, fx_journal: FXJournal, ledger_state: Optional["LedgerState"] = None) -> None:
        if self.native_currency != self.ledger_currency:
            if ledger_state is not None:
                fx_journal.attach_ledger_history(ledger_state._consumed_fx_entry_ids, ledger_state._consumed_fx_components)
            fx_journal.convert_once(
                require_decimal(self.allocation_native, "reinvestment native allocation", positive=True),
                self.native_currency or "",
                self.ledger_currency or "",
                self.allocation_fx_evidence,
                (self.version_identity or "") + ":SYNTH_REINVESTMENT_ALLOCATION",
            )
            fx_journal.convert_once(
                require_decimal(self.native_price, "reinvestment native price", positive=True),
                self.native_currency or "",
                self.ledger_currency or "",
                self.price_fx_evidence,
                (self.version_identity or "") + ":SYNTH_REINVESTMENT_PRICE",
            )


@dataclass
class LedgerState:
    U: Decimal
    P: Decimal
    C: Decimal
    R: Decimal
    ledger_currency: str = "SYNTH_LEDGER_CCY"
    share_class: str = "SYNTH_SHARE_CLASS_A"
    _paid_cash_journals: set[str] = field(default_factory=set, init=False, repr=False)
    _used_direct_reinvestment_journals: set[str] = field(default_factory=set, init=False, repr=False)
    _dividend_evidence: Dict[str, DividendEventEvidence] = field(default_factory=dict, init=False, repr=False)
    _payment_evidence: Dict[str, PaymentEvidence] = field(default_factory=dict, init=False, repr=False)
    _direct_evidence: Dict[str, DirectReinvestmentEvidence] = field(default_factory=dict, init=False, repr=False)
    _consumed_fx_entry_ids: set[str] = field(default_factory=set, init=False, repr=False)
    _consumed_fx_components: set[str] = field(default_factory=set, init=False, repr=False)

    def __post_init__(self) -> None:
        require_decimal(self.U, "units", positive=True)
        require_decimal(self.P, "unit NAV", positive=True)
        require_decimal(self.C, "cash")
        require_decimal(self.R, "receivable")
        require(self.C >= D("0"), "cash cannot be negative")
        require(self.R >= D("0"), "receivable cannot be negative")
        require_text(self.ledger_currency, "ledger currency")
        require_text(self.share_class, "share class")

    def wealth(self) -> Decimal:
        return self.U * self.P + self.C + self.R

    def set_nav(
        self,
        nav: Decimal,
        *,
        nav_currency: Optional[str] = None,
        fx_embedded: bool = False,
        fx_overlay_rate: Optional[Decimal] = None,
        fx_evidence: Optional[FXEvidence] = None,
        fx_journal: Optional[FXJournal] = None,
        component_identity: str = "SYNTH_NAV_COMPONENT",
    ) -> None:
        require_decimal(nav, "unit NAV", positive=True)
        native_currency = nav_currency or self.ledger_currency
        require_text(native_currency, "NAV currency")
        require(fx_overlay_rate is None, "unused FX overlay input is prohibited")
        if native_currency == self.ledger_currency:
            require(fx_evidence is None, "same-currency NAV has FX conversion")
            self.P = nav
        else:
            require(not fx_embedded, "FX-inclusive NAV cannot be converted again")
            require(fx_journal is not None, "cross-currency NAV lacks FX journal")
            fx_journal.attach_ledger_history(self._consumed_fx_entry_ids, self._consumed_fx_components)
            self.P = fx_journal.convert_once(nav, native_currency, self.ledger_currency, fx_evidence, component_identity)

    def recognize_dividend(self, facts: DividendFacts, fx_journal: FXJournal) -> Decimal:
        native_amount = facts.validate(self.ledger_currency)
        require(facts.event_evidence is not None, "dividend lacks typed event evidence")
        if facts.native_currency == self.ledger_currency:
            ledger_amount = native_amount
        else:
            require(facts.fx_evidence is not None, "missing dividend FX evidence")
            ledger_amount = native_amount * facts.fx_evidence.rate  # type: ignore[operator]
        evidence = facts.event_evidence
        require(evidence is not None, "dividend lacks typed event evidence")
        require(evidence.version_identity not in self._dividend_evidence, "dividend evidence already registered")
        fx_journal.attach_ledger_history(self._consumed_fx_entry_ids, self._consumed_fx_components)
        ledger_amount = fx_journal.convert_once(
            native_amount,
            facts.native_currency or "",
            self.ledger_currency,
            facts.fx_evidence,
            facts.event_journal_identity or "",
        )
        require(ledger_amount == evidence.ledger_amount, "dividend ledger amount lacks evidence")
        self.R += ledger_amount
        self._dividend_evidence[evidence.version_identity or ""] = evidence
        return ledger_amount

    def register_dividend_evidence(self, evidence: DividendEventEvidence, ledger_amount: Decimal) -> None:
        require(isinstance(evidence, DividendEventEvidence), "untyped dividend evidence is prohibited")
        evidence.validate(self.ledger_currency, require_decimal(evidence.native_amount, "dividend native amount", positive=True), ledger_amount)
        identity = require_text(evidence.version_identity, "dividend evidence version identity")
        require(identity not in self._dividend_evidence, "dividend evidence already registered")
        self._dividend_evidence[identity] = evidence

    def receivable_to_cash(
        self,
        amount: Decimal,
        payment_evidence: Optional[PaymentEvidence] = None,
        journal_identity: Optional[str] = None,
    ) -> None:
        require_decimal(amount, "payment amount", positive=True)
        require(isinstance(payment_evidence, PaymentEvidence), "typed payment evidence is required")
        require(payment_evidence.event_version_evidence is not None, "payment evidence lacks event version evidence")
        evidenced_entry = payment_evidence.event_version_evidence.journal_identity
        entry = require_text(journal_identity or evidenced_entry, "payment journal identity")
        require(entry == evidenced_entry, "payment journal identity does not match evidence")
        dividend = self._dividend_evidence.get(payment_evidence.dividend_version_identity or "")
        require(dividend is not None, "payment evidence dividend is not registered")
        payment_evidence.validate(dividend, amount, self.ledger_currency)
        require(entry not in self._paid_cash_journals, "payment journal reused")
        require(amount <= self.R, "payment exceeds receivable")
        before = self.wealth()
        self.R -= amount
        self.C += amount
        self._paid_cash_journals.add(entry)
        self._payment_evidence[dividend.version_identity or ""] = payment_evidence
        require(self.wealth() == before, "receivable-to-cash created wealth")

    def register_direct_reinvestment_evidence(self, evidence: DirectReinvestmentEvidence) -> None:
        require(isinstance(evidence, DirectReinvestmentEvidence), "typed direct reinvestment evidence is required")
        dividend = self._dividend_evidence.get(evidence.dividend_version_identity or "")
        require(dividend is not None, "direct evidence dividend is not registered")
        evidence.validate(
            dividend,
            require_decimal(evidence.native_amount, "direct evidence native amount", positive=True),
            require_decimal(evidence.ledger_amount, "direct evidence ledger amount", positive=True),
            evidence.reinvestment_datetime,
            require_text(evidence.native_currency, "direct evidence native currency"),
            require_text(evidence.ledger_currency, "direct evidence ledger currency"),
            evidence.fx_evidence,
        )
        identity = require_text(evidence.version_identity, "direct evidence version identity")
        require(identity not in self._direct_evidence, "direct evidence already registered")
        self._direct_evidence[identity] = evidence

    def reinvest_from_cash(
        self,
        facts: ReinvestmentFacts,
        allocation: Decimal,
        units_purchased: Decimal,
        fx_journal: Optional[FXJournal] = None,
    ) -> None:
        dividend = self._dividend_evidence.get((facts.dividend_evidence.version_identity if facts.dividend_evidence else ""))
        payment = self._payment_evidence.get(dividend.version_identity if dividend else "")
        price = facts.validate("SYNTH_CASH_PATH", allocation, registered_dividend=dividend, registered_payment=payment)
        require_decimal(allocation, "cash allocation", positive=True)
        require_decimal(units_purchased, "purchased units", positive=True)
        require(allocation <= self.C, "cash allocation exceeds cash")
        require(payment is not None, "cash reinvestment lacks registered payment evidence")
        require(payment.event_version_evidence is not None, "cash payment lacks event evidence")
        require(payment.event_version_evidence.journal_identity in self._paid_cash_journals,
                "cash reinvestment lacks proven payment journal")
        if facts.native_currency != facts.ledger_currency:
            require(fx_journal is not None, "cash reinvestment lacks FX journal")
            facts.consume_fx(fx_journal, self)
        require(price == self.P, "reinvestment price lacks compatible NAV basis")
        require(units_purchased * price == allocation, "reinvestment units do not reconcile to allocation")
        before = self.wealth()
        self.C -= allocation
        self.U += units_purchased
        require(self.wealth() == before, "cash reinvestment created wealth")

    def reinvest_from_receivable(
        self,
        facts: ReinvestmentFacts,
        allocation: Decimal,
        units_purchased: Decimal,
        fx_journal: Optional[FXJournal] = None,
    ) -> None:
        dividend = self._dividend_evidence.get((facts.dividend_evidence.version_identity if facts.dividend_evidence else ""))
        registered_direct = self._direct_evidence.get(facts.direct_evidence.version_identity if facts.direct_evidence else "")
        price = facts.validate(
            "SYNTH_DIRECT_RECEIVABLE_PATH",
            allocation,
            registered_dividend=dividend,
            registered_direct=registered_direct,
        )
        require_decimal(allocation, "receivable allocation", positive=True)
        require_decimal(units_purchased, "purchased units", positive=True)
        require(allocation <= self.R, "receivable allocation exceeds receivable")
        direct_journal = facts.direct_receivable_journal_identity or ""
        require(direct_journal not in self._used_direct_reinvestment_journals, "direct reinvestment journal reused")
        require(facts.direct_evidence is not None, "direct reinvestment lacks typed evidence")
        if facts.native_currency != facts.ledger_currency:
            require(fx_journal is not None, "direct reinvestment lacks FX journal")
            facts.consume_fx(fx_journal, self)
        require(price == self.P, "reinvestment price lacks compatible NAV basis")
        require(units_purchased * price == allocation, "direct reinvestment units do not reconcile")
        before = self.wealth()
        self.R -= allocation
        self.U += units_purchased
        self._used_direct_reinvestment_journals.add(direct_journal)
        require(self.wealth() == before, "direct reinvestment created wealth")

    def apply_split(
        self,
        ratio: Decimal,
        post_event_nav: Decimal,
        *,
        ratio_direction: Optional[str],
        source_identity: Optional[str],
    ) -> None:
        require_text(source_identity, "split source identity")
        require(ratio_direction == "SYNTH_NEW_UNITS_PER_OLD_UNIT", "unknown split ratio direction")
        require_decimal(ratio, "split ratio", positive=True)
        require_decimal(post_event_nav, "post-split NAV", positive=True)
        before = self.wealth()
        self.U *= ratio
        self.P = post_event_nav
        require(self.wealth() == before, "split does not conserve wealth")

    def apply_conversion(
        self,
        ratio: Decimal,
        credited_units: Decimal,
        post_event_nav: Decimal,
        cash_compensation: Decimal,
        *,
        old_share_class: Optional[str],
        new_share_class: Optional[str],
        ratio_direction: Optional[str],
        fractional_rule: Optional[str],
        compensation_rule: Optional[str],
        fee_rule: Optional[str],
        tax_rule: Optional[str],
        cash_compensation_native: Optional[Decimal] = None,
        cash_compensation_currency: Optional[str] = None,
        cash_compensation_fx_evidence: Optional[FXEvidence] = None,
        fx_journal: Optional[FXJournal] = None,
        conversion_journal_identity: str = "SYNTH_CONVERSION_COMPENSATION",
    ) -> None:
        require_text(old_share_class, "old share class")
        require_text(new_share_class, "new share class")
        require(old_share_class == self.share_class, "conversion old share class does not match ledger")
        require(ratio_direction == "SYNTH_NEW_UNITS_PER_OLD_UNIT", "unknown conversion ratio direction")
        require_decimal(ratio, "conversion ratio", positive=True)
        require_decimal(credited_units, "credited conversion units", positive=True)
        require_decimal(post_event_nav, "post-conversion NAV", positive=True)
        require_decimal(cash_compensation, "cash compensation")
        require(cash_compensation >= D("0"), "cash compensation cannot be negative")
        require_text(fractional_rule, "conversion fractional-unit rule")
        require_text(compensation_rule, "conversion compensation rule")
        require_text(fee_rule, "conversion fee rule")
        require_text(tax_rule, "conversion tax rule")
        native_compensation = cash_compensation if cash_compensation_native is None else cash_compensation_native
        compensation_currency = cash_compensation_currency or self.ledger_currency
        require_decimal(native_compensation, "conversion native compensation")
        require_text(compensation_currency, "conversion compensation currency")
        if compensation_currency == self.ledger_currency:
            require(cash_compensation_fx_evidence is None, "same-currency conversion has FX")
            require(native_compensation == cash_compensation, "same-currency conversion compensation differs")
        else:
            require(fx_journal is not None, "conversion compensation lacks FX journal")
            fx_journal.attach_ledger_history(self._consumed_fx_entry_ids, self._consumed_fx_components)
            converted = fx_journal.convert_once(
                native_compensation,
                compensation_currency,
                self.ledger_currency,
                cash_compensation_fx_evidence,
                conversion_journal_identity,
            )
            require(converted == cash_compensation, "conversion compensation FX does not reconcile")
        expected_units = self.U * ratio
        require(credited_units <= expected_units, "conversion credits more than exchange rule")
        before = self.wealth()
        self.U = credited_units
        self.P = post_event_nav
        self.C += cash_compensation
        self.share_class = new_share_class or ""
        require(self.wealth() == before, "conversion does not conserve wealth")


@dataclass(frozen=True)
class IndexPoint:
    economic_datetime: datetime
    total_return_index: Decimal
    unit_nav: Decimal
    same_time_ordinal: int = 1

    @property
    def timeline_position(self) -> TimelinePosition:
        return (self.economic_datetime, self.same_time_ordinal)


@dataclass(frozen=True)
class LedgerJournal:
    identity: Optional[str]
    kind: Optional[str]
    economic_datetime: object
    before_wealth: object
    after_wealth: object
    nav_mutation: bool = False
    delta_units: object = D("0")
    delta_cash: object = D("0")
    delta_receivable: object = D("0")
    same_time_ordinal: object = None
    evidence: Optional[EventVersionEvidence] = None

    def validate(self, baseline_datetime: datetime, prior_position: Optional[TimelinePosition]) -> TimelinePosition:
        require_text(self.identity, "event journal identity")
        require(self.kind in {
            "SYNTH_DIVIDEND", "SYNTH_PAYMENT", "SYNTH_REINVESTMENT", "SYNTH_DIRECT_REINVESTMENT",
            "SYNTH_SPLIT", "SYNTH_CONVERSION",
        }, "unknown event journal kind")
        when = require_aware_datetime(self.economic_datetime, "event journal economic datetime")
        require(isinstance(self.same_time_ordinal, int) and self.same_time_ordinal > 0, "event journal ordinal must be positive")
        position = (when, self.same_time_ordinal)
        require(position > (baseline_datetime, 0), "event cannot precede or enter baseline")
        if prior_position is not None:
            require(position > prior_position, "event journal timeline descends or reuses ordinal")
        require_decimal(self.before_wealth, "event journal before wealth", positive=True)
        require_decimal(self.after_wealth, "event journal after wealth", positive=True)
        require_decimal(self.delta_units, "event journal unit delta")
        require_decimal(self.delta_cash, "event journal cash delta")
        require_decimal(self.delta_receivable, "event journal receivable delta")
        require(not self.nav_mutation, "unvalued event journal cannot mutate NAV")
        require(self.evidence is not None, "event journal lacks immutable version evidence")
        self.evidence.validate(self.kind or "", when)
        require(self.evidence.journal_identity == self.identity, "event journal identity does not match evidence")
        if self.kind == "SYNTH_DIVIDEND":
            require(self.delta_units == D("0") and self.delta_cash == D("0") and self.delta_receivable > D("0"),
                    "dividend journal delta shape is invalid")
        elif self.kind == "SYNTH_PAYMENT":
            require(self.delta_units == D("0") and self.delta_receivable < D("0") and self.delta_cash > D("0") and
                    self.delta_cash == -self.delta_receivable, "payment journal delta shape is invalid")
        elif self.kind == "SYNTH_REINVESTMENT":
            require(self.delta_units > D("0") and self.delta_cash < D("0") and self.delta_receivable == D("0"),
                    "cash reinvestment journal delta shape is invalid")
        elif self.kind == "SYNTH_DIRECT_REINVESTMENT":
            require(self.delta_units > D("0") and self.delta_cash == D("0") and self.delta_receivable < D("0"),
                    "direct reinvestment journal delta shape is invalid")
        elif self.kind == "SYNTH_SPLIT":
            require(self.delta_units != D("0") and self.delta_cash == D("0") and self.delta_receivable == D("0"),
                    "split journal delta shape is invalid")
        else:
            require(self.delta_units != D("0") and self.delta_cash >= D("0") and self.delta_receivable == D("0"),
                    "conversion journal delta shape is invalid")
        return position


class TotalReturnLedger:
    """Minimal index wrapper: index points require an actual compatible NAV."""

    def __init__(
        self,
        state: LedgerState,
        baseline_datetime: object,
        *,
        index_base: Decimal = D("100"),
        initial_wealth: Optional[Decimal] = None,
    ) -> None:
        self.state = state
        self.baseline_datetime = require_aware_datetime(baseline_datetime, "baseline valuation datetime")
        require_decimal(index_base, "index base", positive=True)
        actual_wealth = state.wealth()
        if initial_wealth is not None:
            require_decimal(initial_wealth, "initial wealth", positive=True)
            require(initial_wealth == actual_wealth, "initial wealth does not match closing ledger state")
        require(actual_wealth > D("0"), "initial wealth must be positive")
        self.initial_wealth = actual_wealth
        self.index_base = index_base
        self.points: List[IndexPoint] = []
        self.event_journals: List[LedgerJournal] = []
        self.last_timeline_position: TimelinePosition = (self.baseline_datetime, 0)

    def record_event_without_nav(self, journal: LedgerJournal) -> None:
        require(isinstance(journal, LedgerJournal), "untyped event callback is prohibited")
        journal_position = journal.validate(self.baseline_datetime, self.last_timeline_position)
        require(self.state.wealth() == journal.before_wealth, "event journal before-state mismatches ledger")
        self.state.U += require_decimal(journal.delta_units, "event journal unit delta")
        self.state.C += require_decimal(journal.delta_cash, "event journal cash delta")
        self.state.R += require_decimal(journal.delta_receivable, "event journal receivable delta")
        require(self.state.U > D("0") and self.state.C >= D("0") and self.state.R >= D("0"), "event journal creates invalid balance")
        require(self.state.wealth() == journal.after_wealth, "event journal after-state mismatches ledger")
        self.event_journals.append(journal)
        self.last_timeline_position = journal_position

    def index_point(
        self,
        economic_datetime: object,
        nav: Decimal,
        *,
        nav_status: str = "SYNTH_ACTUAL_NAV",
        nav_identity: Optional[str] = "SYNTH_NAV_VERSION",
        same_time_ordinal: int = 1,
    ) -> IndexPoint:
        when = require_aware_datetime(economic_datetime, "NAV valuation datetime")
        require(nav_status == "SYNTH_ACTUAL_NAV", "forward-filled or stale NAV cannot create index point")
        require_text(nav_identity, "NAV source/version identity")
        require(isinstance(same_time_ordinal, int) and same_time_ordinal > 0, "index point ordinal must be positive")
        require(when > self.baseline_datetime, "index point must follow baseline")
        position = (when, same_time_ordinal)
        require(position > self.last_timeline_position, "index point timeline descends or reuses ordinal")
        self.state.set_nav(nav)
        point = IndexPoint(when, self.index_base * self.state.wealth() / self.initial_wealth, nav, same_time_ordinal)
        self.points.append(point)
        self.last_timeline_position = position
        return point


@dataclass(frozen=True)
class OrderedEvent:
    identity: str
    economic_datetime: object
    sequence: object


def ordered_same_day_events(events: Iterable[OrderedEvent]) -> List[OrderedEvent]:
    materialized = list(events)
    require(len(materialized) > 0, "same-day event set is empty")
    seen: set[int] = set()
    for event in materialized:
        require_text(event.identity, "event identity")
        require_aware_datetime(event.economic_datetime, "event datetime")
        require(isinstance(event.sequence, int) and event.sequence > 0, "unknown same-day event order")
        require(event.sequence not in seen, "same-day event order is not total")
        seen.add(event.sequence)
    ordered = sorted(materialized, key=lambda event: event.sequence)
    for prior, current in zip(ordered, ordered[1:]):
        prior_time = require_aware_datetime(prior.economic_datetime, "prior event datetime")
        current_time = require_aware_datetime(current.economic_datetime, "current event datetime")
        require(prior_time <= current_time, "same-day sequence contradicts economic datetime")
        if prior_time == current_time:
            require(prior.sequence < current.sequence, "same-time event sequence is not increasing")
    return ordered


@dataclass(frozen=True)
class BoundaryEvent:
    economic_datetime: object
    relation_to_closing_nav: Optional[str]
    included_in_baseline: bool


def closing_baseline(
    state: LedgerState,
    closing_datetime: object,
    boundary_event: BoundaryEvent,
) -> TotalReturnLedger:
    closing = require_aware_datetime(closing_datetime, "baseline closing datetime")
    event_time = require_aware_datetime(boundary_event.economic_datetime, "baseline boundary event datetime")
    require(
        boundary_event.relation_to_closing_nav in {"SYNTH_BEFORE_CLOSING_NAV", "SYNTH_AFTER_CLOSING_NAV"},
        "ambiguous baseline boundary event",
    )
    if event_time > closing:
        require(not boundary_event.included_in_baseline, "post-closing event entered baseline")
    elif event_time < closing:
        require(boundary_event.included_in_baseline, "pre-closing event omitted from baseline")
    elif boundary_event.relation_to_closing_nav == "SYNTH_BEFORE_CLOSING_NAV":
        require(boundary_event.included_in_baseline, "pre-closing boundary event omitted")
    else:
        require(not boundary_event.included_in_baseline, "post-closing boundary event entered")
    ledger = TotalReturnLedger(state, closing)
    require(ledger.initial_wealth == state.wealth(), "baseline state does not match declared closing state")
    return ledger


@dataclass(frozen=True)
class VersionRecord:
    business_key: Optional[str]
    value: object
    economic_datetime: object
    source_identity: Optional[str]
    source_version_identity: Optional[str]
    revision_identity: Optional[str]
    first_publication_datetime: object
    first_visible_datetime: object
    snapshot_identity: Optional[str]
    supersedes: Optional[str] = None
    relationship_kind: str = "SYNTH_ORIGINAL"
    withdrawn: bool = False
    withdrawal_of: Optional[str] = None

    def validate(self) -> Decimal:
        require_text(self.business_key, "business identity")
        value = require_decimal(self.value, "version value", positive=True)
        require_aware_datetime(self.economic_datetime, "economic datetime")
        require_text(self.source_identity, "source identity")
        require_text(self.source_version_identity, "source/version identity")
        require_text(self.revision_identity, "revision identity")
        publication = require_aware_datetime(self.first_publication_datetime, "first publication datetime")
        visible = require_aware_datetime(self.first_visible_datetime, "first visible datetime")
        require(publication <= visible, "version becomes visible before publication")
        require_text(self.snapshot_identity, "snapshot identity")
        require(
            self.relationship_kind in {"SYNTH_ORIGINAL", "SYNTH_CORRECTION", "SYNTH_REPLACEMENT", "SYNTH_WITHDRAWAL"},
            "unknown version relationship",
        )
        if self.relationship_kind == "SYNTH_ORIGINAL":
            require(self.supersedes is None and not self.withdrawn and self.withdrawal_of is None, "original has relationship")
        elif self.relationship_kind == "SYNTH_WITHDRAWAL":
            require(self.withdrawn and self.withdrawal_of is not None, "withdrawal lacks authoritative target")
        else:
            require(self.supersedes is not None and not self.withdrawn, "replacement/correction lacks authoritative predecessor")
        return value

    @property
    def version_key(self) -> Tuple[object, ...]:
        return (
            self.business_key,
            self.source_identity,
            self.source_version_identity,
            self.revision_identity,
            self.first_publication_datetime,
            self.first_visible_datetime,
        )


@dataclass(frozen=True)
class SeriesProduct:
    series_purpose: Optional[str]
    values: Mapping[str, Decimal]
    as_of_cutoff: Optional[datetime] = None
    version_selection_policy: Optional[str] = None
    source_snapshot_identity: Optional[str] = None
    selected_records: Tuple[VersionRecord, ...] = ()
    audit_records: Tuple[VersionRecord, ...] = ()


class VersionStore:
    def __init__(self, records: Iterable[VersionRecord]) -> None:
        self.records = tuple(records)
        require(len(self.records) > 0, "version store is empty")
        seen_keys: set[Tuple[object, ...]] = set()
        for record in self.records:
            record.validate()
            require(record.version_key not in seen_keys, "duplicate version key")
            seen_keys.add(record.version_key)

    def _lineages(self) -> Dict[str, Tuple[VersionRecord, Dict[str, VersionRecord]]]:
        grouped: Dict[str, List[VersionRecord]] = {}
        for record in self.records:
            grouped.setdefault(record.business_key or "", []).append(record)
        output: Dict[str, Tuple[VersionRecord, Dict[str, VersionRecord]]] = {}
        for business_key, versions in grouped.items():
            by_id: Dict[str, VersionRecord] = {}
            children: Dict[str, str] = {}
            roots: List[VersionRecord] = []
            for record in versions:
                version_id = record.source_version_identity or ""
                require(version_id not in by_id, "duplicate source/version identity")
                by_id[version_id] = record
            for record in versions:
                if record.relationship_kind == "SYNTH_WITHDRAWAL":
                    target = record.withdrawal_of or ""
                    require(target in by_id, "withdrawal predecessor is missing")
                    require(target not in children, "withdrawal conflicts with successor")
                    children[target] = record.source_version_identity or ""
                elif record.supersedes is None:
                    roots.append(record)
                else:
                    require(record.supersedes in by_id, "supersession predecessor is missing")
                    require(record.supersedes not in children, "unresolved supersession conflict")
                    children[record.supersedes] = record.source_version_identity or ""
            require(len(roots) == 1, "unresolved conflict/supersession")
            visited: set[str] = set()
            node = roots[0]
            while True:
                node_id = node.source_version_identity or ""
                require(node_id not in visited, "cyclic supersession")
                visited.add(node_id)
                if node_id not in children:
                    break
                node = by_id[children[node_id]]
            require(len(visited) == len(versions), "unresolved supersession")
            output[business_key] = (roots[0], by_id)
        return output

    @staticmethod
    def _snapshot(records: Iterable[VersionRecord]) -> str:
        selected = sorted(
            "%s|%s|%s|%s|%s|%s" % (
                record.business_key,
                record.source_identity,
                record.source_version_identity,
                record.revision_identity,
                record.snapshot_identity,
                record.first_visible_datetime.isoformat() if isinstance(record.first_visible_datetime, datetime) else "",
            )
            for record in records
        )
        return "SYNTH_SNAPSHOT:" + ",".join(selected or ["SYNTH_EMPTY"])

    @staticmethod
    def _successors(by_id: Mapping[str, VersionRecord]) -> Dict[str, VersionRecord]:
        successors: Dict[str, VersionRecord] = {}
        for record in by_id.values():
            predecessor = record.withdrawal_of if record.relationship_kind == "SYNTH_WITHDRAWAL" else record.supersedes
            if predecessor is not None:
                successors[predecessor] = record
        return successors

    @staticmethod
    def _series(
        purpose: str,
        values: Dict[str, Decimal],
        selected: List[VersionRecord],
        cutoff: Optional[datetime] = None,
        audit_records: Iterable[VersionRecord] = (),
    ) -> SeriesProduct:
        return SeriesProduct(
            purpose,
            MappingProxyType(dict(values)),
            cutoff,
            "SYNTH_VISIBLE_AUTHORITATIVE_SUPERSESSION" if cutoff else "SYNTH_FINAL_AUTHORITATIVE_SUPERSESSION",
            VersionStore._snapshot(selected),
            tuple(selected),
            tuple(audit_records),
        )

    def performance_economic_series(self) -> SeriesProduct:
        values: Dict[str, Decimal] = {}
        selected: List[VersionRecord] = []
        for business_key, (root, by_id) in self._lineages().items():
            node = root
            successors = self._successors(by_id)
            while (node.source_version_identity or "") in successors:
                node = successors[node.source_version_identity or ""]
            require(not node.withdrawn, "final selected version is withdrawn")
            values[business_key] = node.value  # type: ignore[assignment]
            selected.append(node)
        return self._series("performance_only", values, selected, audit_records=self.records)

    def strategy_as_of_series(self, cutoff: object) -> SeriesProduct:
        cutoff_datetime = require_aware_datetime(cutoff, "strategy cutoff")
        values: Dict[str, Decimal] = {}
        selected: List[VersionRecord] = []
        for business_key, (root, by_id) in self._lineages().items():
            if (root.first_visible_datetime or cutoff_datetime) > cutoff_datetime:
                continue
            node = root
            successors = self._successors(by_id)
            while (node.source_version_identity or "") in successors:
                successor = successors[node.source_version_identity or ""]
                if (successor.first_visible_datetime or cutoff_datetime) > cutoff_datetime:
                    break
                node = successor
            require(not node.withdrawn, "selected version is withdrawn without replacement")
            values[business_key] = node.value  # type: ignore[assignment]
            selected.append(node)
        return self._series("strategy_as_of", values, selected, cutoff_datetime, self.records)


def validate_strategy_consumer(series: SeriesProduct, trusted_store: VersionStore) -> None:
    require(isinstance(trusted_store, VersionStore), "strategy consumer lacks trusted version store")
    require(series.series_purpose == "strategy_as_of", "strategy requires labelled strategy_as_of series")
    require_aware_datetime(series.as_of_cutoff, "strategy as-of cutoff")
    require_text(series.version_selection_policy, "version selection policy")
    require_text(series.source_snapshot_identity, "source snapshot identity")
    require(isinstance(series.values, MappingProxyType), "strategy values are mutable or forged")
    require(len(series.audit_records) > 0, "strategy lacks immutable version audit evidence")
    selected_keys = {record.business_key for record in series.selected_records}
    require(selected_keys == set(series.values), "strategy values and selected keys differ")
    for record in series.selected_records:
        record.validate()
        require_visible_at(record, series.as_of_cutoff)
        require(not record.withdrawn, "strategy selected a withdrawn record")
        require(series.values[record.business_key or ""] == record.value, "strategy value differs from selected record")
    require(series.source_snapshot_identity == VersionStore._snapshot(series.selected_records), "strategy snapshot is forged")
    expected = trusted_store.strategy_as_of_series(series.as_of_cutoff)
    require(series.selected_records == expected.selected_records, "strategy selection differs from trusted version store")
    require(dict(series.values) == dict(expected.values), "strategy values differ from trusted version store")
    require(series.source_snapshot_identity == expected.source_snapshot_identity,
            "strategy snapshot differs from trusted version store")


def require_visible_at(record: VersionRecord, cutoff: object) -> None:
    cutoff_datetime = require_aware_datetime(cutoff, "strategy cutoff")
    require_aware_datetime(record.first_visible_datetime, "first visible datetime")
    require(record.first_visible_datetime <= cutoff_datetime, "version entered strategy before visibility")


def require_own_decision_cutoff(decision_cutoff: object, history_cutoff: object) -> None:
    decision = require_aware_datetime(decision_cutoff, "decision cutoff")
    history = require_aware_datetime(history_cutoff, "history selection cutoff")
    require(decision == history, "final-cutoff history cannot rebuild early signal")


def execution_price(price_kind: Optional[str], price: object) -> Decimal:
    require(price_kind == "unit_nav", "total_return_index is not an execution price")
    return require_decimal(price, "execution unit NAV", positive=True)


@dataclass(frozen=True)
class QDIIObservation:
    condition: Optional[str]
    source_identity: Optional[str]
    economic_datetime: object
    publication_datetime: object
    visible_datetime: object
    actual_valuation: bool
    official_rule_identity: Optional[str]
    max_staleness: Optional[timedelta]
    observation_datetime: object
    next_actual_valuation_datetime: Optional[datetime] = None
    staleness: Optional[timedelta] = None


@dataclass(frozen=True)
class QDIIOutcome:
    creates_index_point: bool
    strategy_eligible: bool
    deferred: bool
    rejected: bool


def evaluate_qdii_observation(observation: QDIIObservation, cutoff: object) -> QDIIOutcome:
    decision = require_aware_datetime(cutoff, "QDII strategy cutoff")
    require_text(observation.source_identity, "QDII source identity")
    economic = require_aware_datetime(observation.economic_datetime, "QDII economic datetime")
    publication = require_aware_datetime(observation.publication_datetime, "QDII publication datetime")
    visible = require_aware_datetime(observation.visible_datetime, "QDII visible datetime")
    observed = require_aware_datetime(observation.observation_datetime, "QDII observation datetime")
    require(economic <= publication <= visible <= observed, "QDII evidence chronology is reversed")
    require(observation.condition in {
        "SYNTH_DOMESTIC_HOLIDAY",
        "SYNTH_OVERSEAS_HOLIDAY",
        "SYNTH_VALUATION_LAG",
        "SYNTH_DELAYED_PUBLICATION",
        "SYNTH_STALE_NAV",
    }, "unknown QDII condition")
    require_text(observation.official_rule_identity, "QDII official rule identity")
    if observation.condition in {"SYNTH_DOMESTIC_HOLIDAY", "SYNTH_OVERSEAS_HOLIDAY"}:
        if not observation.actual_valuation:
            require(observation.max_staleness is None, "holiday no-valuation must defer, not invent staleness")
            return QDIIOutcome(False, False, True, False)
        if observation.max_staleness is not None:
            require(observation.max_staleness >= timedelta(0), "negative QDII staleness rule")
            require(observed - economic <= observation.max_staleness,
                    "QDII holiday valuation exceeds maximum staleness")
        return QDIIOutcome(True, visible <= decision, False, False)
    if observation.condition in {"SYNTH_VALUATION_LAG", "SYNTH_DELAYED_PUBLICATION"}:
        require(observation.actual_valuation, "lag/publication condition lacks actual valuation")
        require(observation.max_staleness is not None, "lag/publication lacks staleness rule")
        require(observation.max_staleness >= timedelta(0), "negative QDII staleness rule")
        require(observed - economic <= observation.max_staleness,
                "QDII lag/publication exceeds maximum staleness")
        return QDIIOutcome(True, visible <= decision, visible > decision, False)
    require(not observation.actual_valuation, "stale NAV cannot create actual valuation")
    require(observation.next_actual_valuation_datetime is not None, "stale NAV lacks next actual valuation")
    next_actual = require_aware_datetime(observation.next_actual_valuation_datetime, "QDII next actual valuation")
    require(observation.staleness is not None and observation.max_staleness is not None, "stale NAV lacks staleness evidence")
    require(observation.staleness >= timedelta(0), "negative stale duration")
    require(observation.max_staleness >= timedelta(0), "negative maximum staleness")
    require(observation.staleness == observed - economic,
            "QDII stale duration does not match observation minus economic time")
    require(observation.staleness <= observation.max_staleness, "QDII stale NAV exceeds maximum staleness")
    require(economic < observed < next_actual, "stale NAV timing is not bounded")
    return QDIIOutcome(False, False, True, False)


def validate_qdii_observation(
    source_identity: Optional[str],
    economic_datetime: object,
    publication_datetime: object,
    visible_datetime: object,
) -> None:
    evaluate_qdii_observation(
        QDIIObservation(
            "SYNTH_DELAYED_PUBLICATION",
            source_identity,
            economic_datetime,
            publication_datetime,
            visible_datetime,
            True,
            "SYNTH_QDII_DELAY_RULE",
            timedelta(days=3),
            visible_datetime,
        ),
        visible_datetime,
    )


def reference_ledger_from_unit_nav(unit_nav: Decimal, acc_nav: Optional[Decimal] = None) -> LedgerState:
    require(acc_nav is None, "acc_nav cannot infer or overwrite reference ledger")
    return LedgerState(D("1"), require_decimal(unit_nav, "unit NAV", positive=True), D("0"), D("0"))


def synth_dividend_facts(**overrides: object) -> DividendFacts:
    fields: Dict[str, object] = {
        "source_identity": "SYNTH_DIVIDEND_SOURCE",
        "version_identity": "SYNTH_DIVIDEND_VERSION_1",
        "snapshot_identity": "SYNTH_DIVIDEND_SNAPSHOT_1",
        "entitlement_cutoff": synth_time(1),
        "ex_nav_economic_datetime": synth_time(2),
        "receivable_recognition": synth_time(2),
        "payment_datetime": synth_time(72),
        "entitled_units": D("1"),
        "cash_per_entitled_unit": D("1"),
        "native_currency": "SYNTH_LEDGER_CCY",
        "fx_evidence": None,
    }
    fields.update(overrides)
    native_amount = (
        fields["entitled_units"] * fields["cash_per_entitled_unit"]
        if isinstance(fields["entitled_units"], Decimal) and isinstance(fields["cash_per_entitled_unit"], Decimal)
        else D("1")
    )
    fx_evidence = fields["fx_evidence"] if isinstance(fields["fx_evidence"], FXEvidence) else None
    ledger_currency = fx_evidence.ledger_currency if fx_evidence is not None else "SYNTH_LEDGER_CCY"
    ledger_amount = fx_evidence.ledger_amount if fx_evidence is not None else native_amount
    event_evidence = EventVersionEvidence(
        fields["source_identity"],
        fields["version_identity"],
        fields["snapshot_identity"],
        "SYNTH_DIVIDEND",
        fields["receivable_recognition"],
        "SYNTH_DIVIDEND_JOURNAL",
    )
    fields["event_evidence"] = DividendEventEvidence(
        fields["source_identity"],
        fields["version_identity"],
        fields["snapshot_identity"],
        fields["version_identity"],
        fields["entitlement_cutoff"],
        fields["ex_nav_economic_datetime"],
        fields["receivable_recognition"],
        fields["payment_datetime"],
        native_amount,
        ledger_amount,
        fields["native_currency"],
        ledger_currency,
        fx_evidence,
        "SYNTH_DIVIDEND",
        event_evidence,
    )
    return DividendFacts(**fields)  # type: ignore[arg-type]


def synth_payment_evidence(
    dividend: DividendEventEvidence,
    *,
    version: str = "SYNTH_PAYMENT_VERSION_1",
    dividend_version: Optional[str] = None,
    native_currency: Optional[str] = None,
    ledger_currency: Optional[str] = None,
    fx_evidence: Optional[FXEvidence] = None,
    path: str = "SYNTH_CASH_PATH",
) -> PaymentEvidence:
    event = EventVersionEvidence(
        "SYNTH_PAYMENT_SOURCE",
        version,
        "SYNTH_PAYMENT_SNAPSHOT_1",
        "SYNTH_PAYMENT",
        dividend.payment_datetime,
        "SYNTH_PAYMENT_JOURNAL",
    )
    return PaymentEvidence(
        "SYNTH_PAYMENT_SOURCE",
        version,
        "SYNTH_PAYMENT_SNAPSHOT_1",
        dividend_version or dividend.version_identity,
        dividend.native_amount,
        dividend.ledger_amount,
        dividend.payment_datetime,
        native_currency or dividend.native_currency,
        ledger_currency or dividend.ledger_currency,
        dividend.fx_evidence if fx_evidence is None else fx_evidence,
        path,
        event,
    )


def synth_direct_evidence(
    dividend: DividendEventEvidence,
    *,
    version: str = "SYNTH_DIRECT_VERSION_1",
    dividend_version: Optional[str] = None,
    native_currency: Optional[str] = None,
    ledger_currency: Optional[str] = None,
    fx_evidence: Optional[FXEvidence] = None,
) -> DirectReinvestmentEvidence:
    reinvestment_time = synth_time(96)
    event = EventVersionEvidence(
        "SYNTH_DIRECT_SOURCE",
        version,
        "SYNTH_DIRECT_SNAPSHOT_1",
        "SYNTH_DIRECT_REINVESTMENT",
        reinvestment_time,
        "SYNTH_DIRECT_REINVESTMENT_JOURNAL",
    )
    return DirectReinvestmentEvidence(
        "SYNTH_DIRECT_SOURCE",
        version,
        "SYNTH_DIRECT_SNAPSHOT_1",
        dividend_version or dividend.version_identity,
        dividend.native_amount,
        dividend.ledger_amount,
        reinvestment_time,
        native_currency or dividend.native_currency,
        ledger_currency or dividend.ledger_currency,
        dividend.fx_evidence if fx_evidence is None else fx_evidence,
        "SYNTH_DIRECT_RECEIVABLE_PATH",
        event,
    )


def synth_event_version(identity: str, kind: str, when: datetime) -> EventVersionEvidence:
    return EventVersionEvidence(
        "SYNTH_EVENT_SOURCE",
        "SYNTH_EVENT_VERSION_" + identity,
        "SYNTH_EVENT_SNAPSHOT_" + identity,
        kind,
        when,
        identity,
    )


def synth_fx_evidence(
    entry_id: str = "SYNTH_FX_ENTRY_1",
    *,
    native_currency: str = "SYNTH_FOREIGN_CCY",
    ledger_currency: str = "SYNTH_LEDGER_RMB_CCY",
    rate: Decimal = D("7"),
    direction: str = "SYNTH_NATIVE_TO_LEDGER",
    rate_hours: int = 2,
    native_amount: Decimal = D("1"),
) -> FXEvidence:
    return FXEvidence(
        "SYNTH_FX_SOURCE",
        "SYNTH_FX_VERSION_" + entry_id,
        "SYNTH_FX_SNAPSHOT_" + entry_id,
        rate,
        synth_time(rate_hours),
        direction,
        native_currency,
        ledger_currency,
        entry_id,
        native_amount,
        native_amount * rate,
    )


def synth_reinvestment_facts(path: str = "SYNTH_CASH_PATH", **overrides: object) -> ReinvestmentFacts:
    dividend = overrides.get("dividend_evidence")
    if not isinstance(dividend, DividendEventEvidence):
        dividend = synth_dividend_facts(cash_per_entitled_unit=D("5")).event_evidence
    require(isinstance(dividend, DividendEventEvidence), "synthetic reinvestment lacks dividend evidence")
    fields: Dict[str, object] = {
        "path": path,
        "price": D("5"),
        "fee_rule": "SYNTH_NO_FEE",
        "tax_rule": "SYNTH_NO_TAX",
        "fractional_rule": "SYNTH_EXACT_UNITS",
        "payment_datetime": synth_time(72) if path == "SYNTH_CASH_PATH" else None,
        "entitlement_cutoff": dividend.entitlement_cutoff,
        "ex_nav_economic_datetime": dividend.ex_nav_economic_datetime,
        "receivable_recognition": dividend.receivable_recognition,
        "dividend_evidence": dividend,
        "payment_evidence": synth_payment_evidence(dividend) if path == "SYNTH_CASH_PATH" else None,
        "direct_evidence": synth_direct_evidence(dividend) if path == "SYNTH_DIRECT_RECEIVABLE_PATH" else None,
    }
    fields.update(overrides)
    return ReinvestmentFacts(**fields)  # type: ignore[arg-type]


def synth_version(
    version: str,
    value: Decimal,
    visible_hours: int,
    *,
    supersedes: Optional[str] = None,
    business_key: str = "SYNTH_NAV_T0",
    relationship_kind: Optional[str] = None,
    withdrawn: bool = False,
    withdrawal_of: Optional[str] = None,
    publication_hours: Optional[int] = None,
) -> VersionRecord:
    publication = visible_hours - 1 if publication_hours is None else publication_hours
    relationship = relationship_kind or ("SYNTH_CORRECTION" if supersedes is not None else "SYNTH_ORIGINAL")
    return VersionRecord(
        business_key,
        value,
        synth_time(0),
        "SYNTH_NAV_PUBLISHER",
        version,
        "SYNTH_REVISION_" + version,
        synth_time(publication),
        synth_time(visible_hours),
        "SYNTH_SNAPSHOT_" + version,
        supersedes,
        relationship,
        withdrawn,
        withdrawal_of,
    )


class TotalReturnTransformToyTests(unittest.TestCase):
    def assertDecimalEqual(self, left: Decimal, right: Decimal, message: str = "") -> None:
        self.assertEqual(left, right, message)

    def recognize_synth_dividend(self, state: LedgerState, **overrides: object) -> DividendFacts:
        facts = synth_dividend_facts(**overrides)
        state.recognize_dividend(facts, FXJournal())
        return facts

    def pay_synth_dividend(self, state: LedgerState, facts: DividendFacts, amount: Decimal) -> PaymentEvidence:
        dividend = facts.event_evidence
        self.assertIsInstance(dividend, DividendEventEvidence)
        payment = synth_payment_evidence(dividend)  # type: ignore[arg-type]
        state.receivable_to_cash(amount, payment)
        return payment

    def test_no_event_index_return_equals_unit_nav_return(self) -> None:
        state = LedgerState(D("10"), D("10"), D("0"), D("0"))
        ledger = TotalReturnLedger(state, synth_time())
        point = ledger.index_point(synth_time(24), D("12"))
        self.assertDecimalEqual(point.total_return_index / ledger.index_base - D("1"), D("12") / D("10") - D("1"))

    def test_multi_day_receivable_keeps_wealth_continuous(self) -> None:
        state = LedgerState(D("1"), D("100"), D("0"), D("0"))
        ledger = TotalReturnLedger(state, synth_time())
        state.set_nav(D("99"))
        facts = self.recognize_synth_dividend(state)
        ex_point = ledger.index_point(synth_time(3), D("99"))
        self.assertDecimalEqual(state.wealth(), D("100"))
        self.pay_synth_dividend(state, facts, D("1"))
        paid_point = ledger.index_point(synth_time(72), D("99"))
        self.assertDecimalEqual(ex_point.total_return_index, paid_point.total_return_index)

    def test_receivable_to_cash_does_not_create_return(self) -> None:
        state = LedgerState(D("1"), D("99"), D("0"), D("1"))
        dividend = synth_dividend_facts().event_evidence
        self.assertIsInstance(dividend, DividendEventEvidence)
        state.register_dividend_evidence(dividend, D("1"))  # type: ignore[arg-type]
        before = state.wealth()
        state.receivable_to_cash(D("1"), synth_payment_evidence(dividend))  # type: ignore[arg-type]
        self.assertDecimalEqual(state.wealth(), before)
        self.assertDecimalEqual(state.C, D("1"))
        self.assertDecimalEqual(state.R, D("0"))

    def test_cash_reinvestment_does_not_double_count(self) -> None:
        state = LedgerState(D("1"), D("5"), D("0"), D("5"))
        dividend = synth_dividend_facts(
            entitled_units=D("1"), cash_per_entitled_unit=D("5")
        ).event_evidence
        self.assertIsInstance(dividend, DividendEventEvidence)
        state.register_dividend_evidence(dividend, D("5"))  # type: ignore[arg-type]
        payment = synth_payment_evidence(dividend)  # type: ignore[arg-type]
        before = state.wealth()
        state.receivable_to_cash(D("5"), payment)
        state.reinvest_from_cash(
            synth_reinvestment_facts(dividend_evidence=dividend, payment_evidence=payment), D("5"), D("1")
        )
        self.assertDecimalEqual(state.wealth(), before)
        self.assertDecimalEqual(state.U, D("2"))
        self.assertDecimalEqual(state.C, D("0"))

    def test_direct_receivable_reinvestment_closes_with_proven_path(self) -> None:
        state = LedgerState(D("1"), D("5"), D("0"), D("5"))
        dividend = synth_dividend_facts(
            entitled_units=D("1"), cash_per_entitled_unit=D("5")
        ).event_evidence
        self.assertIsInstance(dividend, DividendEventEvidence)
        state.register_dividend_evidence(dividend, D("5"))  # type: ignore[arg-type]
        direct = synth_direct_evidence(dividend)  # type: ignore[arg-type]
        state.register_direct_reinvestment_evidence(direct)
        before = state.wealth()
        state.reinvest_from_receivable(
            synth_reinvestment_facts(
                "SYNTH_DIRECT_RECEIVABLE_PATH", dividend_evidence=dividend, direct_evidence=direct
            ),
            D("5"),
            D("1"),
        )
        self.assertDecimalEqual(state.wealth(), before)
        self.assertDecimalEqual(state.C, D("0"))
        self.assertDecimalEqual(state.R, D("0"))

    def test_one_for_two_split_with_halved_nav_conserves_wealth(self) -> None:
        state = LedgerState(D("10"), D("10"), D("0"), D("0"))
        before = state.wealth()
        state.apply_split(
            D("2"),
            D("5"),
            ratio_direction="SYNTH_NEW_UNITS_PER_OLD_UNIT",
            source_identity="SYNTH_SPLIT_SOURCE",
        )
        self.assertDecimalEqual(state.wealth(), before)
        self.assertDecimalEqual(state.U, D("20"))

    def test_conversion_with_fractional_cash_compensation_conserves_wealth(self) -> None:
        state = LedgerState(D("3"), D("10"), D("0"), D("0"))
        state.apply_conversion(
            D("0.5"),
            D("1"),
            D("20"),
            D("10"),
            old_share_class="SYNTH_SHARE_CLASS_A",
            new_share_class="SYNTH_SHARE_CLASS_B",
            ratio_direction="SYNTH_NEW_UNITS_PER_OLD_UNIT",
            fractional_rule="SYNTH_CASH_FOR_HALF_UNIT",
            compensation_rule="SYNTH_OFFICIAL_CASH_COMPENSATION",
            fee_rule="SYNTH_NO_FEE",
            tax_rule="SYNTH_NO_TAX",
        )
        self.assertDecimalEqual(state.wealth(), D("30"))
        self.assertDecimalEqual(state.C, D("10"))
        self.assertEqual(state.share_class, "SYNTH_SHARE_CLASS_B")

    def test_same_day_dividend_split_and_nav_use_proven_sequence(self) -> None:
        state = LedgerState(D("10"), D("10"), D("0"), D("0"))
        ledger = TotalReturnLedger(state, synth_time())
        events = ordered_same_day_events(
            [
                OrderedEvent("SYNTH_DIVIDEND", synth_time(24), 1),
                OrderedEvent("SYNTH_SPLIT", synth_time(24), 2),
                OrderedEvent("SYNTH_NAV", synth_time(24), 3),
            ]
        )
        for event in events:
            if event.identity == "SYNTH_DIVIDEND":
                state.set_nav(D("9"))
                self.recognize_synth_dividend(
                    state,
                    entitled_units=D("10"),
                    cash_per_entitled_unit=D("1"),
                )
            elif event.identity == "SYNTH_SPLIT":
                state.apply_split(
                    D("2"),
                    D("4.5"),
                    ratio_direction="SYNTH_NEW_UNITS_PER_OLD_UNIT",
                    source_identity="SYNTH_SPLIT_SOURCE",
                )
            else:
                point = ledger.index_point(event.economic_datetime, D("4.5"))
        self.assertDecimalEqual(state.wealth(), D("100"))
        self.assertDecimalEqual(point.total_return_index, D("100"))

    def test_t0_closing_state_places_boundary_event_on_proven_side(self) -> None:
        closing = synth_time()
        included_state = LedgerState(D("2"), D("5"), D("0"), D("0"))
        included = closing_baseline(
            included_state,
            closing,
            BoundaryEvent(closing, "SYNTH_BEFORE_CLOSING_NAV", True),
        )
        self.assertDecimalEqual(included.initial_wealth, D("10"))
        excluded_state = LedgerState(D("1"), D("10"), D("0"), D("0"))
        excluded = closing_baseline(
            excluded_state,
            closing,
            BoundaryEvent(closing, "SYNTH_AFTER_CLOSING_NAV", False),
        )
        self.assertDecimalEqual(excluded.initial_wealth, D("10"))

    def test_event_without_nav_only_updates_ledger_until_actual_nav(self) -> None:
        state = LedgerState(D("1"), D("100"), D("0"), D("0"))
        ledger = TotalReturnLedger(state, synth_time())
        before = state.wealth()
        ledger.record_event_without_nav(
            LedgerJournal(
                "SYNTH_EVENT_WITHOUT_NAV", "SYNTH_DIVIDEND", synth_time(24), before, before + D("1"),
                delta_receivable=D("1"), same_time_ordinal=1,
                evidence=synth_event_version("SYNTH_EVENT_WITHOUT_NAV", "SYNTH_DIVIDEND", synth_time(24)),
            )
        )
        self.assertEqual(ledger.points, [])
        with self.assertRaises(ContractViolation):
            ledger.index_point(synth_time(24), D("99"), nav_status="SYNTH_FORWARD_FILLED_NAV")
        point = ledger.index_point(synth_time(48), D("99"))
        self.assertDecimalEqual(point.total_return_index, D("100"))

    def test_qdii_delayed_publication_is_invisible_before_cutoff(self) -> None:
        record = synth_version("SYNTH_QDII_NAV_V1", D("101"), 48, business_key="SYNTH_QDII_NAV_T0")
        validate_qdii_observation("SYNTH_QDII_SOURCE", record.economic_datetime, record.first_publication_datetime, record.first_visible_datetime)
        as_of = VersionStore([record]).strategy_as_of_series(synth_time(24))
        self.assertEqual(as_of.values, {})
        self.assertEqual(VersionStore([record]).performance_economic_series().values["SYNTH_QDII_NAV_T0"], D("101"))

    def test_t0_t4_correction_keeps_early_as_of_history(self) -> None:
        original = synth_version("SYNTH_NAV_V1", D("100"), 1)
        correction = synth_version("SYNTH_NAV_V2", D("105"), 72, supersedes="SYNTH_NAV_V1")
        store = VersionStore([original, correction])
        final_performance = store.performance_economic_series()
        as_of_t2 = store.strategy_as_of_series(synth_time(24))
        as_of_t4 = store.strategy_as_of_series(synth_time(96))
        self.assertEqual(final_performance.values["SYNTH_NAV_T0"], D("105"))
        self.assertEqual(as_of_t2.values["SYNTH_NAV_T0"], D("100"))
        self.assertEqual(as_of_t4.values["SYNTH_NAV_T0"], D("105"))
        require_visible_at(original, synth_time(24))
        with self.assertRaises(ContractViolation):
            require_visible_at(correction, synth_time(24))

    def test_rmb_nav_with_embedded_fx_rejects_overlay(self) -> None:
        state = LedgerState(D("1"), D("10"), D("0"), D("0"), ledger_currency="SYNTH_RMB_CLASS_CCY")
        state.set_nav(D("10"), nav_currency="SYNTH_RMB_CLASS_CCY", fx_embedded=True)
        with self.assertRaises(ContractViolation):
            state.set_nav(D("10"), nav_currency="SYNTH_RMB_CLASS_CCY", fx_embedded=True, fx_overlay_rate=D("7"))

    def test_cross_currency_cash_event_converts_exactly_once(self) -> None:
        journal = FXJournal()
        state = LedgerState(D("1"), D("86"), D("0"), D("0"), ledger_currency="SYNTH_LEDGER_RMB_CCY")
        facts = synth_dividend_facts(
            entitled_units=D("1"),
            cash_per_entitled_unit=D("2"),
            native_currency="SYNTH_FOREIGN_CCY",
            fx_evidence=synth_fx_evidence("SYNTH_FX_EVENT_1", native_amount=D("2")),
        )
        state.recognize_dividend(facts, journal)
        self.assertDecimalEqual(state.R, D("14"))
        with self.assertRaises(ContractViolation):
            state.recognize_dividend(facts, journal)

    def test_index_is_performance_only_and_unit_nav_is_execution_candidate(self) -> None:
        store = VersionStore([synth_version("SYNTH_NAV_V1", D("101"), 1)])
        performance = store.performance_economic_series()
        with self.assertRaises(ContractViolation):
            validate_strategy_consumer(performance, store)
        self.assertDecimalEqual(execution_price("unit_nav", D("10")), D("10"))
        with self.assertRaises(ContractViolation):
            execution_price("total_return_index", D("101"))

    def test_nonpositive_nav_reinvestment_ratio_and_initial_wealth_reject(self) -> None:
        for bad in (D("0"), D("-1")):
            with self.subTest(value=bad):
                with self.assertRaises(ContractViolation):
                    LedgerState(D("1"), bad, D("0"), D("0"))
                with self.assertRaises(ContractViolation):
                    LedgerState(D("1"), D("1"), D("0"), D("0")).apply_split(
                        bad,
                        D("1"),
                        ratio_direction="SYNTH_NEW_UNITS_PER_OLD_UNIT",
                        source_identity="SYNTH_SPLIT_SOURCE",
                    )
                with self.assertRaises(ContractViolation):
                    LedgerState(D("1"), D("1"), D("0"), D("0")).apply_conversion(
                        bad,
                        D("1"),
                        D("1"),
                        D("0"),
                        old_share_class="SYNTH_SHARE_CLASS_A",
                        new_share_class="SYNTH_SHARE_CLASS_B",
                        ratio_direction="SYNTH_NEW_UNITS_PER_OLD_UNIT",
                        fractional_rule="SYNTH_EXACT_UNITS",
                        compensation_rule="SYNTH_NO_COMPENSATION",
                        fee_rule="SYNTH_NO_FEE",
                        tax_rule="SYNTH_NO_TAX",
                    )
                with self.assertRaises(ContractViolation):
                    synth_reinvestment_facts(price=bad).validate("SYNTH_CASH_PATH")
                with self.assertRaises(ContractViolation):
                    TotalReturnLedger(LedgerState(D("1"), D("1"), D("0"), D("0")), synth_time(), initial_wealth=bad)

    def test_missing_or_timezone_free_datetime_and_date_only_cutoff_reject(self) -> None:
        for missing in (None, datetime(2026, 7, 10, 9), date(2026, 7, 10)):
            with self.subTest(value=missing):
                with self.assertRaises(ContractViolation):
                    require_aware_datetime(missing, "SYNTH_TIME")
        with self.assertRaises(ContractViolation):
            VersionStore([synth_version("SYNTH_NAV_V1", D("100"), 1)]).strategy_as_of_series(date(2026, 7, 10))

    def test_missing_source_version_and_snapshot_identity_reject(self) -> None:
        for field in ("source_identity", "source_version_identity", "snapshot_identity"):
            values = {field: None}
            with self.subTest(field=field), self.assertRaises(ContractViolation):
                VersionStore([synth_version("SYNTH_NAV_V1", D("100"), 1), VersionRecord(
                    "SYNTH_OTHER_NAV_T0", D("100"), synth_time(), values.get("source_identity", "SYNTH_SOURCE"),
                    values.get("source_version_identity", "SYNTH_OTHER_V1"), "SYNTH_REVISION_OTHER", synth_time(), synth_time(1),
                    values.get("snapshot_identity", "SYNTH_SNAPSHOT_OTHER"),
                )])

    def test_dividend_requires_confirmation_payment_currency_and_entitled_units(self) -> None:
        invalids = {
            "receivable_recognition": None,
            "payment_datetime": None,
            "native_currency": None,
            "entitled_units": None,
        }
        for field, value in invalids.items():
            with self.subTest(field=field), self.assertRaises(ContractViolation):
                LedgerState(D("1"), D("10"), D("0"), D("0")).recognize_dividend(
                    synth_dividend_facts(**{field: value}), FXJournal()
                )

    def test_reinvestment_requires_price_path_fee_tax_and_fractional_rule(self) -> None:
        invalids = {
            "price": None,
            "path": None,
            "fee_rule": None,
            "tax_rule": None,
            "fractional_rule": None,
        }
        for field, value in invalids.items():
            with self.subTest(field=field), self.assertRaises(ContractViolation):
                synth_reinvestment_facts(**{field: value}).validate("SYNTH_CASH_PATH")

    def test_unknown_order_and_incomplete_conversion_reject(self) -> None:
        with self.assertRaises(ContractViolation):
            ordered_same_day_events([OrderedEvent("SYNTH_DIVIDEND", synth_time(), None)])
        with self.assertRaises(ContractViolation):
            LedgerState(D("1"), D("10"), D("0"), D("0")).apply_split(
                D("2"),
                D("5"),
                ratio_direction=None,
                source_identity="SYNTH_SPLIT_SOURCE",
            )
        missing_conversion_rules = {
            "old_share_class": None,
            "new_share_class": None,
            "compensation_rule": None,
        }
        for field, value in missing_conversion_rules.items():
            kwargs: Dict[str, Optional[str]] = {
                "old_share_class": "SYNTH_SHARE_CLASS_A",
                "new_share_class": "SYNTH_SHARE_CLASS_B",
                "ratio_direction": "SYNTH_NEW_UNITS_PER_OLD_UNIT",
                "fractional_rule": "SYNTH_EXACT_UNITS",
                "compensation_rule": "SYNTH_NO_COMPENSATION",
                "fee_rule": "SYNTH_NO_FEE",
                "tax_rule": "SYNTH_NO_TAX",
            }
            kwargs[field] = value
            with self.subTest(field=field), self.assertRaises(ContractViolation):
                LedgerState(D("1"), D("10"), D("0"), D("0")).apply_conversion(
                    D("1"), D("1"), D("10"), D("0"), **kwargs
                )

    def test_duplicate_version_key_and_unresolved_conflict_reject(self) -> None:
        record = synth_version("SYNTH_NAV_V1", D("100"), 1)
        with self.assertRaises(ContractViolation):
            VersionStore([record, record])
        with self.assertRaises(ContractViolation):
            VersionStore([
                synth_version("SYNTH_NAV_V1", D("100"), 1),
                synth_version("SYNTH_NAV_V2", D("101"), 2),
            ]).performance_economic_series()

    def test_correction_cannot_enter_earlier_cutoff_or_rebuild_early_signal(self) -> None:
        correction = synth_version("SYNTH_NAV_V2", D("105"), 72, supersedes="SYNTH_NAV_V1")
        with self.assertRaises(ContractViolation):
            require_visible_at(correction, synth_time(24))
        with self.assertRaises(ContractViolation):
            require_own_decision_cutoff(synth_time(24), synth_time(96))

    def test_strategy_rejects_unlabelled_mixed_and_performance_series(self) -> None:
        trusted = VersionStore([synth_version("SYNTH_TRUSTED", D("100"), 1)])
        for purpose in (None, "mixed", "performance_only"):
            with self.subTest(purpose=purpose), self.assertRaises(ContractViolation):
                validate_strategy_consumer(
                    SeriesProduct(purpose, {}, synth_time(), "SYNTH_POLICY", "SYNTH_SNAPSHOT"), trusted
                )
        with self.assertRaises(ContractViolation):
            validate_strategy_consumer(SeriesProduct("strategy_as_of", {}, synth_time(), None, None), trusted)

    def test_qdii_missing_publication_or_visible_time_rejects(self) -> None:
        for publication, visible in ((None, synth_time(2)), (synth_time(1), None)):
            with self.subTest(publication=publication, visible=visible), self.assertRaises(ContractViolation):
                validate_qdii_observation("SYNTH_QDII_SOURCE", synth_time(), publication, visible)

    def test_acc_nav_cannot_infer_or_overwrite_reference_ledger(self) -> None:
        self.assertDecimalEqual(reference_ledger_from_unit_nav(D("10")).P, D("10"))
        with self.assertRaises(ContractViolation):
            reference_ledger_from_unit_nav(D("10"), acc_nav=D("12"))

    def test_strategy_consumer_recomputes_selected_provenance_and_rejects_forgery(self) -> None:
        original = synth_version("SYNTH_NAV_V1", D("100"), 1)
        late = synth_version("SYNTH_NAV_V2", D("105"), 72, supersedes="SYNTH_NAV_V1")
        trusted = VersionStore([original, late])
        valid = trusted.strategy_as_of_series(synth_time(24))
        validate_strategy_consumer(valid, trusted)
        forged_values = SeriesProduct(
            valid.series_purpose,
            MappingProxyType({"SYNTH_NAV_T0": D("105")}),
            valid.as_of_cutoff,
            valid.version_selection_policy,
            valid.source_snapshot_identity,
            valid.selected_records,
            valid.audit_records,
        )
        forged_snapshot = SeriesProduct(
            valid.series_purpose,
            valid.values,
            valid.as_of_cutoff,
            valid.version_selection_policy,
            "SYNTH_SNAPSHOT:FORGED",
            valid.selected_records,
            valid.audit_records,
        )
        mismatched_keys = SeriesProduct(
            valid.series_purpose,
            MappingProxyType({"SYNTH_OTHER_KEY": D("100")}),
            valid.as_of_cutoff,
            valid.version_selection_policy,
            valid.source_snapshot_identity,
            valid.selected_records,
            valid.audit_records,
        )
        for forged in (forged_values, forged_snapshot, mismatched_keys):
            with self.subTest(forged=forged), self.assertRaises(ContractViolation):
                validate_strategy_consumer(forged, trusted)

    def test_dividend_and_reinvestment_reversed_order_reject(self) -> None:
        reversed_dividends = (
            {"ex_nav_economic_datetime": synth_time(0)},
            {"receivable_recognition": synth_time(1), "ex_nav_economic_datetime": synth_time(2)},
            {"payment_datetime": synth_time(1)},
        )
        for fields in reversed_dividends:
            with self.subTest(dividend_fields=fields), self.assertRaises(ContractViolation):
                synth_dividend_facts(**fields).validate("SYNTH_LEDGER_CCY")
        reversed_payment = synth_reinvestment_facts(allocation_datetime=synth_time(48))
        with self.assertRaises(ContractViolation):
            reversed_payment.validate("SYNTH_CASH_PATH", D("5"))
        with self.assertRaises(ContractViolation):
            synth_reinvestment_facts("SYNTH_DIRECT_RECEIVABLE_PATH", payment_datetime=synth_time(72)).validate(
                "SYNTH_DIRECT_RECEIVABLE_PATH", D("5")
            )

    def test_version_publication_visibility_and_withdrawal_rules_reject_or_preserve_audit(self) -> None:
        with self.assertRaises(ContractViolation):
            VersionStore([synth_version("SYNTH_BAD_VISIBLE", D("100"), 1, publication_hours=2)])
        original = synth_version("SYNTH_NAV_V1", D("100"), 1)
        withdrawal = synth_version(
            "SYNTH_NAV_WITHDRAWN", D("100"), 48, relationship_kind="SYNTH_WITHDRAWAL", withdrawn=True,
            withdrawal_of="SYNTH_NAV_V1",
        )
        with self.assertRaises(ContractViolation):
            VersionStore([original, withdrawal]).performance_economic_series()
        replacement = synth_version("SYNTH_NAV_V2", D("101"), 72, supersedes="SYNTH_NAV_WITHDRAWN", relationship_kind="SYNTH_REPLACEMENT")
        store = VersionStore([original, withdrawal, replacement])
        self.assertEqual(store.strategy_as_of_series(synth_time(24)).values["SYNTH_NAV_T0"], D("100"))
        self.assertEqual(store.strategy_as_of_series(synth_time(96)).values["SYNTH_NAV_T0"], D("101"))
        with self.assertRaises(ContractViolation):
            VersionStore([
                original,
                synth_version("SYNTH_CONFLICT_A", D("101"), 48, supersedes="SYNTH_NAV_V1"),
                synth_version("SYNTH_CONFLICT_B", D("102"), 72, supersedes="SYNTH_NAV_V1"),
            ]).performance_economic_series()

    def test_typed_ledger_timeline_rejects_boundary_duplicate_descending_and_unproven_nav_mutation(self) -> None:
        state = LedgerState(D("1"), D("10"), D("0"), D("0"))
        ledger = TotalReturnLedger(state, synth_time())
        with self.assertRaises(ContractViolation):
            ledger.index_point(synth_time(), D("10"))
        ledger.index_point(synth_time(24), D("11"))
        for when in (synth_time(24), synth_time(12)):
            with self.subTest(when=when), self.assertRaises(ContractViolation):
                ledger.index_point(when, D("12"))
        with self.assertRaises(ContractViolation):
            ledger.record_event_without_nav(
                LedgerJournal(
                    "SYNTH_BAD_NAV_EVENT", "SYNTH_DIVIDEND", synth_time(48), D("11"), D("12"),
                    nav_mutation=True, delta_receivable=D("1"), same_time_ordinal=1,
                    evidence=synth_event_version("SYNTH_BAD_NAV_EVENT", "SYNTH_DIVIDEND", synth_time(48)),
                )
            )
        with self.assertRaises(ContractViolation):
            ledger.record_event_without_nav("SYNTH_CALLBACK")  # type: ignore[arg-type]
        ledger.record_event_without_nav(
            LedgerJournal(
                "SYNTH_FUTURE_EVENT", "SYNTH_DIVIDEND", synth_time(72), D("11"), D("12"),
                delta_receivable=D("1"), same_time_ordinal=1,
                evidence=synth_event_version("SYNTH_FUTURE_EVENT", "SYNTH_DIVIDEND", synth_time(72)),
            )
        )
        with self.assertRaises(ContractViolation):
            ledger.index_point(synth_time(48), D("12"))
        with self.assertRaises(ContractViolation):
            ordered_same_day_events([
                OrderedEvent("SYNTH_LATER", synth_time(25), 1),
                OrderedEvent("SYNTH_EARLIER", synth_time(24), 2),
            ])

    def test_qdii_five_conditions_execute_required_outcomes(self) -> None:
        cutoff = synth_time(48)
        base = dict(
            source_identity="SYNTH_QDII_SOURCE", economic_datetime=synth_time(24), publication_datetime=synth_time(30),
            visible_datetime=synth_time(36), official_rule_identity="SYNTH_QDII_RULE", max_staleness=timedelta(days=3),
            observation_datetime=synth_time(36),
        )
        cases = {
            "SYNTH_DOMESTIC_HOLIDAY": QDIIObservation(
                "SYNTH_DOMESTIC_HOLIDAY", actual_valuation=False, **{**base, "max_staleness": None}
            ),
            "SYNTH_OVERSEAS_HOLIDAY": QDIIObservation("SYNTH_OVERSEAS_HOLIDAY", actual_valuation=True, **base),
            "SYNTH_VALUATION_LAG": QDIIObservation("SYNTH_VALUATION_LAG", actual_valuation=True, **base),
            "SYNTH_DELAYED_PUBLICATION": QDIIObservation("SYNTH_DELAYED_PUBLICATION", actual_valuation=True, **base),
            "SYNTH_STALE_NAV": QDIIObservation(
                "SYNTH_STALE_NAV", actual_valuation=False, next_actual_valuation_datetime=synth_time(96),
                staleness=timedelta(days=2), observation_datetime=synth_time(72), **{key: value for key, value in base.items() if key != "observation_datetime"},
            ),
        }
        expected = {
            "SYNTH_DOMESTIC_HOLIDAY": (False, False, True),
            "SYNTH_OVERSEAS_HOLIDAY": (True, True, False),
            "SYNTH_VALUATION_LAG": (True, True, False),
            "SYNTH_DELAYED_PUBLICATION": (True, True, False),
            "SYNTH_STALE_NAV": (False, False, True),
        }
        for condition, observation in cases.items():
            with self.subTest(condition=condition):
                outcome = evaluate_qdii_observation(observation, cutoff)
                self.assertEqual((outcome.creates_index_point, outcome.strategy_eligible, outcome.deferred), expected[condition])
            with self.subTest(condition=condition, rejection="missing-rule"), self.assertRaises(ContractViolation):
                evaluate_qdii_observation(QDIIObservation(**{**observation.__dict__, "official_rule_identity": None}), cutoff)
        stale = cases["SYNTH_STALE_NAV"]
        with self.assertRaises(ContractViolation):
            evaluate_qdii_observation(
                QDIIObservation(**{**stale.__dict__, "staleness": timedelta(days=4)}), cutoff
            )

    def test_fx_and_reinvestment_evidence_reject_missing_inverted_and_cross_leg_reuse(self) -> None:
        with self.assertRaises(ContractViolation):
            LedgerState(D("1"), D("10"), D("0"), D("0"), ledger_currency="SYNTH_LEDGER_RMB_CCY").recognize_dividend(
                synth_dividend_facts(native_currency="SYNTH_FOREIGN_CCY"), FXJournal()
            )
        with self.assertRaises(ContractViolation):
            synth_fx_evidence(direction="SYNTH_LEDGER_TO_NATIVE").validate(
                "SYNTH_FOREIGN_CCY", "SYNTH_LEDGER_RMB_CCY", D("1")
            )
        journal = FXJournal()
        evidence = synth_fx_evidence("SYNTH_SHARED_FX")
        journal.convert_once(D("1"), "SYNTH_FOREIGN_CCY", "SYNTH_LEDGER_RMB_CCY", evidence, "SYNTH_DIVIDEND_COMPONENT")
        with self.assertRaises(ContractViolation):
            journal.convert_once(D("1"), "SYNTH_FOREIGN_CCY", "SYNTH_LEDGER_RMB_CCY", evidence, "SYNTH_REINVESTMENT_COMPONENT")
        with self.assertRaises(ContractViolation):
            synth_reinvestment_facts(source_identity=None).validate("SYNTH_CASH_PATH", D("5"))
        with self.assertRaises(ContractViolation):
            synth_reinvestment_facts(native_currency="SYNTH_FOREIGN_CCY", ledger_currency="SYNTH_LEDGER_CCY").validate(
                "SYNTH_CASH_PATH", D("5")
            )
        with self.assertRaises(ContractViolation):
            LedgerState(D("1"), D("10"), D("0"), D("0"), ledger_currency="SYNTH_LEDGER_RMB_CCY").set_nav(
                D("2"), nav_currency="SYNTH_FOREIGN_CCY"
            )
        with self.assertRaises(ContractViolation):
            LedgerState(D("1"), D("10"), D("0"), D("0"), ledger_currency="SYNTH_LEDGER_RMB_CCY").apply_conversion(
                D("1"), D("1"), D("10"), D("14"),
                old_share_class="SYNTH_SHARE_CLASS_A", new_share_class="SYNTH_SHARE_CLASS_B",
                ratio_direction="SYNTH_NEW_UNITS_PER_OLD_UNIT", fractional_rule="SYNTH_EXACT_UNITS",
                compensation_rule="SYNTH_CASH_COMPENSATION", fee_rule="SYNTH_NO_FEE", tax_rule="SYNTH_NO_TAX",
                cash_compensation_native=D("2"), cash_compensation_currency="SYNTH_FOREIGN_CCY",
            )

    def test_consumer_rejects_self_consistent_product_outside_trusted_store(self) -> None:
        trusted_record = synth_version("SYNTH_TRUSTED_LATE", D("100"), 72)
        trusted_store = VersionStore([trusted_record])
        forged_record = synth_version("SYNTH_TRUSTED_LATE", D("100"), 1)
        rogue_product = VersionStore([forged_record]).strategy_as_of_series(synth_time(24))
        with self.assertRaisesRegex(ContractViolation, "trusted version store"):
            validate_strategy_consumer(rogue_product, trusted_store)
        manual_product = SeriesProduct(
            rogue_product.series_purpose,
            MappingProxyType(dict(rogue_product.values)),
            rogue_product.as_of_cutoff,
            rogue_product.version_selection_policy,
            rogue_product.source_snapshot_identity,
            tuple(rogue_product.selected_records),
            tuple(rogue_product.audit_records),
        )
        with self.assertRaisesRegex(ContractViolation, "trusted version store"):
            validate_strategy_consumer(manual_product, trusted_store)

    def test_reinvestment_rejects_payment_before_receivable_recognition(self) -> None:
        dividend = synth_dividend_facts(
            receivable_recognition=synth_time(3), payment_datetime=synth_time(2), cash_per_entitled_unit=D("5")
        ).event_evidence
        self.assertIsInstance(dividend, DividendEventEvidence)
        payment = synth_payment_evidence(dividend)  # type: ignore[arg-type]
        facts = synth_reinvestment_facts(
            dividend_evidence=dividend,
            payment_evidence=payment,
            receivable_recognition=synth_time(3),
            payment_datetime=synth_time(2),
        )
        with self.assertRaisesRegex(
            ContractViolation, "recognition <= payment <= allocation <= reinvestment"
        ):
            facts.validate(
                "SYNTH_CASH_PATH", D("5"), registered_dividend=dividend, registered_payment=payment
            )

    def test_unified_timeline_rejects_retroactive_events_and_ordinal_conflicts(self) -> None:
        ledger = TotalReturnLedger(LedgerState(D("1"), D("10"), D("0"), D("0")), synth_time())
        ledger.index_point(synth_time(48), D("11"), same_time_ordinal=1)
        retroactive = LedgerJournal(
            "SYNTH_RETROACTIVE", "SYNTH_DIVIDEND", synth_time(24), D("11"), D("12"),
            delta_receivable=D("1"), same_time_ordinal=99,
            evidence=synth_event_version("SYNTH_RETROACTIVE", "SYNTH_DIVIDEND", synth_time(24)),
        )
        with self.assertRaisesRegex(ContractViolation, "timeline descends"):
            ledger.record_event_without_nav(retroactive)

        same_time = TotalReturnLedger(LedgerState(D("1"), D("10"), D("0"), D("0")), synth_time())
        first = LedgerJournal(
            "SYNTH_FIRST", "SYNTH_DIVIDEND", synth_time(24), D("10"), D("11"),
            delta_receivable=D("1"), same_time_ordinal=1,
            evidence=synth_event_version("SYNTH_FIRST", "SYNTH_DIVIDEND", synth_time(24)),
        )
        same_time.record_event_without_nav(first)
        with self.assertRaisesRegex(ContractViolation, "reuses ordinal"):
            same_time.index_point(synth_time(24), D("9"), same_time_ordinal=1)
        same_time.index_point(synth_time(24), D("9"), same_time_ordinal=2)

        event_then_earlier_point = TotalReturnLedger(
            LedgerState(D("1"), D("10"), D("0"), D("0")), synth_time()
        )
        event_then_earlier_point.record_event_without_nav(first)
        with self.assertRaisesRegex(ContractViolation, "timeline descends"):
            event_then_earlier_point.index_point(synth_time(12), D("9"), same_time_ordinal=99)
        with self.assertRaisesRegex(ContractViolation, "sequence contradicts economic datetime"):
            ordered_same_day_events([
                OrderedEvent("SYNTH_LATER_TIME", synth_time(25), 1),
                OrderedEvent("SYNTH_EARLIER_TIME", synth_time(24), 2),
            ])

    def test_qdii_rejects_unproved_chronology_and_elapsed_staleness(self) -> None:
        base = dict(
            source_identity="SYNTH_QDII_SOURCE",
            economic_datetime=synth_time(24),
            publication_datetime=synth_time(30),
            visible_datetime=synth_time(36),
            actual_valuation=True,
            official_rule_identity="SYNTH_QDII_RULE",
            max_staleness=timedelta(days=3),
            observation_datetime=synth_time(36),
        )
        holiday_reversed = QDIIObservation(
            "SYNTH_OVERSEAS_HOLIDAY", **{**base, "observation_datetime": synth_time(35)}
        )
        with self.assertRaisesRegex(ContractViolation, "evidence chronology"):
            evaluate_qdii_observation(holiday_reversed, synth_time(48))
        lag_too_long = QDIIObservation(
            "SYNTH_VALUATION_LAG",
            **{**base, "max_staleness": timedelta(hours=12), "observation_datetime": synth_time(48)},
        )
        with self.assertRaisesRegex(ContractViolation, "exceeds maximum staleness"):
            evaluate_qdii_observation(lag_too_long, synth_time(72))
        stale_mismatch = QDIIObservation(
            "SYNTH_STALE_NAV", **{
                **base,
                "actual_valuation": False,
                "observation_datetime": synth_time(72),
                "next_actual_valuation_datetime": synth_time(96),
                "staleness": timedelta(hours=24),
            }
        )
        with self.assertRaisesRegex(ContractViolation, "does not match observation minus economic time"):
            evaluate_qdii_observation(stale_mismatch, synth_time(72))
        stale_too_long = QDIIObservation(
            "SYNTH_STALE_NAV", **{
                **base,
                "actual_valuation": False,
                "max_staleness": timedelta(hours=24),
                "observation_datetime": synth_time(72),
                "next_actual_valuation_datetime": synth_time(96),
                "staleness": timedelta(hours=48),
            }
        )
        with self.assertRaisesRegex(ContractViolation, "exceeds maximum staleness"):
            evaluate_qdii_observation(stale_too_long, synth_time(72))

    def test_qdii_no_valuation_holidays_reject_reversed_chronology(self) -> None:
        reversed_chronologies = {
            "SYNTH_DOMESTIC_HOLIDAY": (synth_time(24), synth_time(12), synth_time(18), synth_time(6)),
            "SYNTH_OVERSEAS_HOLIDAY": (synth_time(24), synth_time(30), synth_time(36), synth_time(35)),
        }
        for condition, (economic, publication, visible, observed) in reversed_chronologies.items():
            observation = QDIIObservation(
                condition, "SYNTH_QDII_SOURCE", economic, publication, visible, False,
                "SYNTH_QDII_RULE", None, observed,
            )
            with self.subTest(condition=condition), self.assertRaisesRegex(
                ContractViolation, "QDII evidence chronology"
            ):
                evaluate_qdii_observation(observation, synth_time(48))

    def test_ledger_owns_fx_deduplication_across_journal_instances(self) -> None:
        state = LedgerState(D("1"), D("10"), D("0"), D("0"), ledger_currency="SYNTH_LEDGER_RMB_CCY")
        first = synth_fx_evidence("SYNTH_LEDGER_FX_1", native_amount=D("2"))
        state.set_nav(
            D("2"), nav_currency="SYNTH_FOREIGN_CCY", fx_evidence=first,
            fx_journal=FXJournal(), component_identity="SYNTH_NAV_T24",
        )
        with self.assertRaisesRegex(ContractViolation, "duplicate FX conversion entry"):
            state.set_nav(
                D("2"), nav_currency="SYNTH_FOREIGN_CCY", fx_evidence=first,
                fx_journal=FXJournal(), component_identity="SYNTH_NAV_T48",
            )
        second = synth_fx_evidence("SYNTH_LEDGER_FX_2", native_amount=D("2"))
        with self.assertRaisesRegex(ContractViolation, "repeated FX overlay for component"):
            state.set_nav(
                D("2"), nav_currency="SYNTH_FOREIGN_CCY", fx_evidence=second,
                fx_journal=FXJournal(), component_identity="SYNTH_NAV_T24",
            )
        with self.assertRaisesRegex(ContractViolation, "unused FX overlay input"):
            state.set_nav(D("14"), fx_embedded=False, fx_overlay_rate=D("7"))

    def test_reinvestment_requires_registered_matching_typed_evidence(self) -> None:
        dividend = synth_dividend_facts(cash_per_entitled_unit=D("5")).event_evidence
        self.assertIsInstance(dividend, DividendEventEvidence)
        state = LedgerState(D("1"), D("5"), D("0"), D("5"))
        state.register_dividend_evidence(dividend, D("5"))  # type: ignore[arg-type]

        unrelated = synth_payment_evidence(dividend, version="SYNTH_UNRELATED_PAYMENT")  # type: ignore[arg-type]
        with self.assertRaisesRegex(ContractViolation, "payment evidence is not registered"):
            state.reinvest_from_cash(
                synth_reinvestment_facts(dividend_evidence=dividend, payment_evidence=unrelated), D("5"), D("1")
            )
        wrong_version = synth_payment_evidence(dividend, dividend_version="SYNTH_OTHER_DIVIDEND")  # type: ignore[arg-type]
        with self.assertRaisesRegex(ContractViolation, "dividend is not registered"):
            state.receivable_to_cash(D("5"), wrong_version)
        wrong_currency = synth_payment_evidence(
            dividend, native_currency="SYNTH_FOREIGN_CCY",
            fx_evidence=synth_fx_evidence("SYNTH_WRONG_PAYMENT_FX", native_amount=D("5")),
        )  # type: ignore[arg-type]
        with self.assertRaisesRegex(ContractViolation, "currency mismatch"):
            state.receivable_to_cash(D("5"), wrong_currency)
        wrong_fx = synth_payment_evidence(
            dividend, fx_evidence=synth_fx_evidence("SYNTH_WRONG_PAYMENT_FX", native_amount=D("5"))
        )  # type: ignore[arg-type]
        with self.assertRaisesRegex(ContractViolation, "FX reference mismatch"):
            state.receivable_to_cash(D("5"), wrong_fx)

        payment = synth_payment_evidence(dividend)  # type: ignore[arg-type]
        state.receivable_to_cash(D("5"), payment)
        arbitrary_rule = synth_reinvestment_facts(
            dividend_evidence=dividend, payment_evidence=payment, fee_rule="SYNTH_ARBITRARY_AUTHORIZATION"
        )
        with self.assertRaisesRegex(ContractViolation, "fee rule is not evidenced"):
            state.reinvest_from_cash(arbitrary_rule, D("5"), D("1"))

    def test_ledger_journal_requires_event_evidence_and_kind_specific_deltas(self) -> None:
        raw_ledger = TotalReturnLedger(LedgerState(D("1"), D("10"), D("0"), D("0")), synth_time())
        raw = LedgerJournal(
            "SYNTH_RAW", "SYNTH_DIVIDEND", synth_time(24), D("10"), D("11"),
            delta_receivable=D("1"), same_time_ordinal=1,
        )
        with self.assertRaisesRegex(ContractViolation, "lacks immutable version evidence"):
            raw_ledger.record_event_without_nav(raw)

        invalid_shapes = {
            "SYNTH_DIVIDEND": (D("1"), D("0"), D("0"), "dividend journal delta shape"),
            "SYNTH_PAYMENT": (D("0"), D("1"), D("0"), "payment journal delta shape"),
            "SYNTH_REINVESTMENT": (D("1"), D("0"), D("0"), "cash reinvestment journal delta shape"),
            "SYNTH_DIRECT_REINVESTMENT": (D("1"), D("1"), D("-1"), "direct reinvestment journal delta shape"),
            "SYNTH_SPLIT": (D("0"), D("0"), D("0"), "split journal delta shape"),
            "SYNTH_CONVERSION": (D("1"), D("-1"), D("0"), "conversion journal delta shape"),
        }
        for kind, (delta_u, delta_c, delta_r, message) in invalid_shapes.items():
            identity = "SYNTH_BAD_SHAPE_" + kind
            journal = LedgerJournal(
                identity, kind, synth_time(24), D("10"), D("10"),
                delta_units=delta_u, delta_cash=delta_c, delta_receivable=delta_r,
                same_time_ordinal=1, evidence=synth_event_version(identity, kind, synth_time(24)),
            )
            with self.assertRaisesRegex(ContractViolation, message):
                journal.validate(synth_time(), (synth_time(), 0))

        evidenced = LedgerJournal(
            "SYNTH_EVIDENCED_NO_NAV", "SYNTH_DIVIDEND", synth_time(24), D("10"), D("11"),
            delta_receivable=D("1"), same_time_ordinal=1,
            evidence=synth_event_version("SYNTH_EVIDENCED_NO_NAV", "SYNTH_DIVIDEND", synth_time(24)),
        )
        raw_ledger.record_event_without_nav(evidenced)
        self.assertEqual(raw_ledger.points, [])
        point = raw_ledger.index_point(synth_time(48), D("9"))
        self.assertDecimalEqual(point.total_return_index, D("100"))

    def test_negative_property_visibility_order_for_250_cases(self) -> None:
        rng = Random(SEED + 1)
        for case_index in range(250):
            visible = rng.randint(1, 100)
            publication = visible + rng.randint(1, 100)
            record = synth_version("SYNTH_BAD_%s" % case_index, D("100"), visible, publication_hours=publication,
                                   business_key="SYNTH_BAD_BUSINESS_%s" % case_index)
            with self.assertRaises(ContractViolation, msg="seed=%s case=%s input=%r" % (SEED + 1, case_index, (publication, visible))):
                VersionStore([record])

    def test_negative_property_economic_order_for_250_cases(self) -> None:
        rng = Random(SEED + 2)
        for case_index in range(250):
            entitlement = rng.randint(2, 100)
            recognition = rng.randint(1, entitlement - 1)
            facts = synth_dividend_facts(entitlement_cutoff=synth_time(entitlement), ex_nav_economic_datetime=synth_time(entitlement),
                                         receivable_recognition=synth_time(recognition))
            with self.assertRaises(ContractViolation, msg="seed=%s case=%s input=%r" % (SEED + 2, case_index, (entitlement, recognition))):
                facts.validate("SYNTH_LEDGER_CCY")

    def test_negative_property_non_monotonic_timeline_for_250_cases(self) -> None:
        rng = Random(SEED + 3)
        for case_index in range(250):
            first = rng.randint(2, 100)
            second = rng.randint(1, first)
            ledger = TotalReturnLedger(LedgerState(D("1"), D("10"), D("0"), D("0")), synth_time())
            ledger.index_point(synth_time(first), D("10"))
            with self.assertRaises(ContractViolation, msg="seed=%s case=%s input=%r" % (SEED + 3, case_index, (first, second))):
                ledger.index_point(synth_time(second), D("10"))

    def test_negative_property_forged_provenance_for_250_cases(self) -> None:
        rng = Random(SEED + 4)
        for case_index in range(250):
            visible = rng.randint(1, 50)
            record = synth_version("SYNTH_VISIBLE_%s" % case_index, D("100"), visible,
                                   business_key="SYNTH_BUSINESS_%s" % case_index)
            valid = VersionStore([record]).strategy_as_of_series(synth_time(visible))
            forged = SeriesProduct(valid.series_purpose, MappingProxyType({record.business_key or "": D("101")} ),
                                   valid.as_of_cutoff, valid.version_selection_policy, valid.source_snapshot_identity,
                                   valid.selected_records, valid.audit_records)
            with self.assertRaises(ContractViolation, msg="seed=%s case=%s input=%r" % (SEED + 4, case_index, (visible, forged.values))):
                validate_strategy_consumer(forged, VersionStore([record]))

    def test_negative_property_qdii_states_for_250_cases(self) -> None:
        rng = Random(SEED + 5)
        conditions = ("SYNTH_DOMESTIC_HOLIDAY", "SYNTH_OVERSEAS_HOLIDAY", "SYNTH_VALUATION_LAG", "SYNTH_DELAYED_PUBLICATION", "SYNTH_STALE_NAV")
        for case_index in range(250):
            condition = conditions[case_index % len(conditions)]
            lag = rng.randint(1, 72)
            max_staleness = None
            publication = synth_time(lag)
            visible = synth_time(lag + 1)
            if condition == "SYNTH_DOMESTIC_HOLIDAY":
                max_staleness = timedelta(hours=1)
            elif condition == "SYNTH_OVERSEAS_HOLIDAY":
                publication = synth_time(lag + 1)
                visible = synth_time(lag)
            observation = QDIIObservation(
                condition, "SYNTH_QDII_SOURCE", synth_time(1), publication, visible,
                condition not in {"SYNTH_DOMESTIC_HOLIDAY", "SYNTH_STALE_NAV"}, "SYNTH_QDII_RULE", max_staleness,
                synth_time(lag), synth_time(lag + 24) if condition == "SYNTH_STALE_NAV" else None,
                timedelta(hours=lag) if condition == "SYNTH_STALE_NAV" else None,
            )
            with self.assertRaises(ContractViolation, msg="seed=%s case=%s input=%r" % (SEED + 5, case_index, observation)):
                evaluate_qdii_observation(observation, synth_time(200))

    def test_property_no_event_returns_match_unit_nav_for_1000_paths(self) -> None:
        rng = Random(SEED)
        for case_index in range(1000):
            units = D(rng.randint(1, 1000))
            start_nav = D(rng.randint(1, 100000)) / D("100")
            end_nav = D(rng.randint(1, 100000)) / D("100")
            ledger = TotalReturnLedger(LedgerState(units, start_nav, D("0"), D("0")), synth_time())
            point = ledger.index_point(synth_time(24), end_nav)
            self.assertDecimalEqual(
                point.total_return_index / ledger.index_base - D("1"),
                end_nav / start_nav - D("1"),
                "seed=%s case=%s input=%r" % (SEED, case_index, (units, start_nav, end_nav)),
            )

    def test_property_dividend_payment_reinvestment_conserve_wealth_for_1000_cases(self) -> None:
        rng = Random(SEED)
        for case_index in range(1000):
            holder_units = D(rng.randint(1, 100))
            price = D(rng.randint(1, 1000))
            cash_multiple = D(rng.randint(1, 20))
            purchased_units = holder_units * cash_multiple
            cash_per_unit = price * cash_multiple
            allocation = price * purchased_units
            state = LedgerState(holder_units, price + cash_per_unit, D("0"), D("0"))
            before = state.wealth()
            state.set_nav(price)
            facts = self.recognize_synth_dividend(
                state, entitled_units=holder_units, cash_per_entitled_unit=cash_per_unit
            )
            after_receivable = state.wealth()
            payment = self.pay_synth_dividend(state, facts, holder_units * cash_per_unit)
            after_payment = state.wealth()
            state.reinvest_from_cash(
                synth_reinvestment_facts(
                    price=price,
                    native_price=price,
                    allocation_native=allocation,
                    allocation_ledger=allocation,
                    dividend_evidence=facts.event_evidence,
                    payment_evidence=payment,
                ),
                allocation,
                purchased_units,
            )
            self.assertDecimalEqual(
                after_receivable,
                before,
                "seed=%s case=%s input=%r" % (SEED, case_index, (holder_units, price, cash_per_unit, allocation)),
            )
            self.assertDecimalEqual(
                after_payment,
                before,
                "seed=%s case=%s input=%r" % (SEED, case_index, (holder_units, price, cash_per_unit, allocation)),
            )
            self.assertDecimalEqual(
                state.wealth(),
                before,
                "seed=%s case=%s input=%r" % (SEED, case_index, (holder_units, price, cash_per_unit, allocation)),
            )

    def test_property_positive_split_ratios_conserve_wealth_for_1000_cases(self) -> None:
        rng = Random(SEED)
        for case_index in range(1000):
            units = D(rng.randint(1, 1000))
            ratio = D(rng.randint(1, 1000)) / D("10")
            post_nav = D(rng.randint(1, 100000)) / D("100")
            state = LedgerState(units, ratio * post_nav, D("0"), D("0"))
            before = state.wealth()
            state.apply_split(
                ratio,
                post_nav,
                ratio_direction="SYNTH_NEW_UNITS_PER_OLD_UNIT",
                source_identity="SYNTH_SPLIT_SOURCE",
            )
            self.assertDecimalEqual(
                state.wealth(),
                before,
                "seed=%s case=%s input=%r" % (SEED, case_index, (units, ratio, post_nav)),
            )

    def test_property_visibility_selection_respects_1000_cutoffs(self) -> None:
        rng = Random(SEED)
        for case_index in range(1000):
            original_visible = rng.randint(1, 20)
            correction_visible = original_visible + rng.randint(1, 20)
            cutoff_hours = rng.randint(original_visible, correction_visible + 20)
            original = synth_version("SYNTH_V1_%s" % case_index, D("100"), original_visible, business_key="SYNTH_BUSINESS_%s" % case_index)
            correction = synth_version(
                "SYNTH_V2_%s" % case_index,
                D("101"),
                correction_visible,
                supersedes="SYNTH_V1_%s" % case_index,
                business_key="SYNTH_BUSINESS_%s" % case_index,
            )
            as_of = VersionStore([original, correction]).strategy_as_of_series(synth_time(cutoff_hours))
            expected = D("101") if cutoff_hours >= correction_visible else D("100")
            self.assertDecimalEqual(
                as_of.values["SYNTH_BUSINESS_%s" % case_index],
                expected,
                "seed=%s case=%s input=%r" % (SEED, case_index, (original_visible, correction_visible, cutoff_hours)),
            )
