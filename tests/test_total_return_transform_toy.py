"""Synthetic, test-only executable specification for total-return mechanics.

This fixture uses no external data and does not approve a source, formula,
transform, adjusted NAV, or Gate state.  All business identifiers are
``SYNTH_*`` values.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from random import Random
from typing import Callable, Dict, Iterable, List, Optional, Tuple
import unittest


SEED = 20260710
D = Decimal
UTC = timezone.utc
BASE_TIME = datetime(2026, 7, 10, 9, tzinfo=UTC)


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


class FXJournal:
    """One conversion entry per evidenced synthetic event amount."""

    def __init__(self) -> None:
        self._used_entry_ids: set[str] = set()

    def convert_once(
        self,
        amount: Decimal,
        native_currency: str,
        ledger_currency: str,
        rate: Optional[Decimal],
        entry_id: Optional[str],
    ) -> Decimal:
        require_decimal(amount, "native amount", positive=True)
        require_text(native_currency, "native currency")
        require_text(ledger_currency, "ledger currency")
        if native_currency == ledger_currency:
            require(rate is None and entry_id is None, "same-currency amount must not carry FX conversion")
            return amount
        require_decimal(rate, "FX rate", positive=True)
        require_text(entry_id, "FX entry identity")
        require(entry_id not in self._used_entry_ids, "duplicate FX conversion")
        self._used_entry_ids.add(entry_id)
        return amount * rate


@dataclass(frozen=True)
class DividendFacts:
    source_identity: Optional[str]
    version_identity: Optional[str]
    snapshot_identity: Optional[str]
    entitlement_cutoff: object
    receivable_recognition: object
    payment_datetime: object
    entitled_units: object
    cash_per_entitled_unit: object
    native_currency: Optional[str]
    fx_rate: Optional[Decimal] = None
    fx_entry_id: Optional[str] = None

    def validate(self, ledger_currency: str) -> Decimal:
        require_text(self.source_identity, "dividend source identity")
        require_text(self.version_identity, "dividend version identity")
        require_text(self.snapshot_identity, "dividend snapshot identity")
        require_aware_datetime(self.entitlement_cutoff, "entitlement cutoff")
        require_aware_datetime(self.receivable_recognition, "dividend confirmation/recognition time")
        require_aware_datetime(self.payment_datetime, "dividend payment time")
        entitled = require_decimal(self.entitled_units, "entitled units", positive=True)
        cash_per_unit = require_decimal(self.cash_per_entitled_unit, "cash per entitled unit", positive=True)
        require_text(self.native_currency, "dividend currency")
        if self.native_currency == ledger_currency:
            require(self.fx_rate is None and self.fx_entry_id is None, "same-currency dividend has duplicate FX")
        else:
            require_decimal(self.fx_rate, "dividend FX rate", positive=True)
            require_text(self.fx_entry_id, "dividend FX identity")
        return entitled * cash_per_unit


@dataclass(frozen=True)
class ReinvestmentFacts:
    path: Optional[str]
    price: object
    fee_rule: Optional[str]
    tax_rule: Optional[str]
    fractional_rule: Optional[str]

    def validate(self, expected_path: str) -> Decimal:
        require(self.path == expected_path, "unknown or incompatible reinvestment path")
        price = require_decimal(self.price, "reinvestment price", positive=True)
        require_text(self.fee_rule, "reinvestment fee rule")
        require_text(self.tax_rule, "reinvestment tax rule")
        require_text(self.fractional_rule, "reinvestment fractional-unit rule")
        return price


@dataclass
class LedgerState:
    U: Decimal
    P: Decimal
    C: Decimal
    R: Decimal
    ledger_currency: str = "SYNTH_LEDGER_CCY"
    share_class: str = "SYNTH_SHARE_CLASS_A"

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
    ) -> None:
        require_decimal(nav, "unit NAV", positive=True)
        if nav_currency is not None:
            require_text(nav_currency, "NAV currency")
        require(not (fx_embedded and fx_overlay_rate is not None), "FX-inclusive NAV cannot receive FX overlay")
        self.P = nav

    def recognize_dividend(self, facts: DividendFacts, fx_journal: FXJournal) -> Decimal:
        native_amount = facts.validate(self.ledger_currency)
        ledger_amount = fx_journal.convert_once(
            native_amount,
            facts.native_currency or "",
            self.ledger_currency,
            facts.fx_rate,
            facts.fx_entry_id,
        )
        self.R += ledger_amount
        return ledger_amount

    def receivable_to_cash(self, amount: Decimal) -> None:
        require_decimal(amount, "payment amount", positive=True)
        require(amount <= self.R, "payment exceeds receivable")
        before = self.wealth()
        self.R -= amount
        self.C += amount
        require(self.wealth() == before, "receivable-to-cash created wealth")

    def reinvest_from_cash(
        self,
        facts: ReinvestmentFacts,
        allocation: Decimal,
        units_purchased: Decimal,
    ) -> None:
        price = facts.validate("SYNTH_CASH_PATH")
        require_decimal(allocation, "cash allocation", positive=True)
        require_decimal(units_purchased, "purchased units", positive=True)
        require(allocation <= self.C, "cash allocation exceeds cash")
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
    ) -> None:
        price = facts.validate("SYNTH_DIRECT_RECEIVABLE_PATH")
        require_decimal(allocation, "receivable allocation", positive=True)
        require_decimal(units_purchased, "purchased units", positive=True)
        require(allocation <= self.R, "receivable allocation exceeds receivable")
        require(price == self.P, "reinvestment price lacks compatible NAV basis")
        require(units_purchased * price == allocation, "direct reinvestment units do not reconcile")
        before = self.wealth()
        self.R -= allocation
        self.U += units_purchased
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

    def record_event_without_nav(self, event_datetime: object, apply_event: Callable[[], None]) -> None:
        require_aware_datetime(event_datetime, "event datetime")
        apply_event()

    def index_point(
        self,
        economic_datetime: object,
        nav: Decimal,
        *,
        nav_status: str = "SYNTH_ACTUAL_NAV",
        nav_identity: Optional[str] = "SYNTH_NAV_VERSION",
    ) -> IndexPoint:
        when = require_aware_datetime(economic_datetime, "NAV valuation datetime")
        require(nav_status == "SYNTH_ACTUAL_NAV", "forward-filled or stale NAV cannot create index point")
        require_text(nav_identity, "NAV source/version identity")
        self.state.set_nav(nav)
        point = IndexPoint(when, self.index_base * self.state.wealth() / self.initial_wealth, nav)
        self.points.append(point)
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
    return sorted(materialized, key=lambda event: event.sequence)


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
    return TotalReturnLedger(state, closing)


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

    def validate(self) -> Decimal:
        require_text(self.business_key, "business identity")
        value = require_decimal(self.value, "version value", positive=True)
        require_aware_datetime(self.economic_datetime, "economic datetime")
        require_text(self.source_identity, "source identity")
        require_text(self.source_version_identity, "source/version identity")
        require_text(self.revision_identity, "revision identity")
        require_aware_datetime(self.first_publication_datetime, "first publication datetime")
        require_aware_datetime(self.first_visible_datetime, "first visible datetime")
        require_text(self.snapshot_identity, "snapshot identity")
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
    values: Dict[str, Decimal]
    as_of_cutoff: Optional[datetime] = None
    version_selection_policy: Optional[str] = None
    source_snapshot_identity: Optional[str] = None


class VersionStore:
    def __init__(self, records: Iterable[VersionRecord]) -> None:
        self.records = list(records)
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
                if record.supersedes is None:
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
        selected = sorted(record.source_version_identity or "" for record in records)
        return "SYNTH_SNAPSHOT:" + ",".join(selected or ["SYNTH_EMPTY"])

    def performance_economic_series(self) -> SeriesProduct:
        values: Dict[str, Decimal] = {}
        selected: List[VersionRecord] = []
        for business_key, (root, by_id) in self._lineages().items():
            node = root
            successors = {record.supersedes: record for record in by_id.values() if record.supersedes is not None}
            while (node.source_version_identity or "") in successors:
                node = successors[node.source_version_identity or ""]
            values[business_key] = node.value  # type: ignore[assignment]
            selected.append(node)
        return SeriesProduct(
            "performance_only",
            values,
            version_selection_policy="SYNTH_FINAL_AUTHORITATIVE_SUPERSESSION",
            source_snapshot_identity=self._snapshot(selected),
        )

    def strategy_as_of_series(self, cutoff: object) -> SeriesProduct:
        cutoff_datetime = require_aware_datetime(cutoff, "strategy cutoff")
        values: Dict[str, Decimal] = {}
        selected: List[VersionRecord] = []
        for business_key, (root, by_id) in self._lineages().items():
            if (root.first_visible_datetime or cutoff_datetime) > cutoff_datetime:
                continue
            node = root
            successors = {record.supersedes: record for record in by_id.values() if record.supersedes is not None}
            while (node.source_version_identity or "") in successors:
                successor = successors[node.source_version_identity or ""]
                if (successor.first_visible_datetime or cutoff_datetime) > cutoff_datetime:
                    break
                node = successor
            values[business_key] = node.value  # type: ignore[assignment]
            selected.append(node)
        return SeriesProduct(
            "strategy_as_of",
            values,
            cutoff_datetime,
            "SYNTH_VISIBLE_AUTHORITATIVE_SUPERSESSION",
            self._snapshot(selected),
        )


def validate_strategy_consumer(series: SeriesProduct) -> None:
    require(series.series_purpose == "strategy_as_of", "strategy requires labelled strategy_as_of series")
    require_aware_datetime(series.as_of_cutoff, "strategy as-of cutoff")
    require_text(series.version_selection_policy, "version selection policy")
    require_text(series.source_snapshot_identity, "source snapshot identity")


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


def validate_qdii_observation(
    source_identity: Optional[str],
    economic_datetime: object,
    publication_datetime: object,
    visible_datetime: object,
) -> None:
    require_text(source_identity, "QDII source identity")
    require_aware_datetime(economic_datetime, "QDII economic datetime")
    require_aware_datetime(publication_datetime, "QDII publication datetime")
    require_aware_datetime(visible_datetime, "QDII visible datetime")


def reference_ledger_from_unit_nav(unit_nav: Decimal, acc_nav: Optional[Decimal] = None) -> LedgerState:
    require(acc_nav is None, "acc_nav cannot infer or overwrite reference ledger")
    return LedgerState(D("1"), require_decimal(unit_nav, "unit NAV", positive=True), D("0"), D("0"))


def synth_dividend_facts(**overrides: object) -> DividendFacts:
    fields: Dict[str, object] = {
        "source_identity": "SYNTH_DIVIDEND_SOURCE",
        "version_identity": "SYNTH_DIVIDEND_VERSION_1",
        "snapshot_identity": "SYNTH_DIVIDEND_SNAPSHOT_1",
        "entitlement_cutoff": synth_time(1),
        "receivable_recognition": synth_time(2),
        "payment_datetime": synth_time(72),
        "entitled_units": D("1"),
        "cash_per_entitled_unit": D("1"),
        "native_currency": "SYNTH_LEDGER_CCY",
        "fx_rate": None,
        "fx_entry_id": None,
    }
    fields.update(overrides)
    return DividendFacts(**fields)  # type: ignore[arg-type]


def synth_reinvestment_facts(path: str = "SYNTH_CASH_PATH", **overrides: object) -> ReinvestmentFacts:
    fields: Dict[str, object] = {
        "path": path,
        "price": D("5"),
        "fee_rule": "SYNTH_NO_FEE",
        "tax_rule": "SYNTH_NO_TAX",
        "fractional_rule": "SYNTH_EXACT_UNITS",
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
) -> VersionRecord:
    return VersionRecord(
        business_key,
        value,
        synth_time(0),
        "SYNTH_NAV_PUBLISHER",
        version,
        "SYNTH_REVISION_" + version,
        synth_time(visible_hours - 1),
        synth_time(visible_hours),
        "SYNTH_SNAPSHOT_" + version,
        supersedes,
    )


class TotalReturnTransformToyTests(unittest.TestCase):
    def assertDecimalEqual(self, left: Decimal, right: Decimal, message: str = "") -> None:
        self.assertEqual(left, right, message)

    def test_no_event_index_return_equals_unit_nav_return(self) -> None:
        state = LedgerState(D("10"), D("10"), D("0"), D("0"))
        ledger = TotalReturnLedger(state, synth_time())
        point = ledger.index_point(synth_time(24), D("12"))
        self.assertDecimalEqual(point.total_return_index / ledger.index_base - D("1"), D("12") / D("10") - D("1"))

    def test_multi_day_receivable_keeps_wealth_continuous(self) -> None:
        state = LedgerState(D("1"), D("100"), D("0"), D("0"))
        ledger = TotalReturnLedger(state, synth_time())
        state.set_nav(D("99"))
        state.recognize_dividend(synth_dividend_facts(), FXJournal())
        ex_point = ledger.index_point(synth_time(3), D("99"))
        self.assertDecimalEqual(state.wealth(), D("100"))
        state.receivable_to_cash(D("1"))
        paid_point = ledger.index_point(synth_time(72), D("99"))
        self.assertDecimalEqual(ex_point.total_return_index, paid_point.total_return_index)

    def test_receivable_to_cash_does_not_create_return(self) -> None:
        state = LedgerState(D("1"), D("99"), D("0"), D("1"))
        before = state.wealth()
        state.receivable_to_cash(D("1"))
        self.assertDecimalEqual(state.wealth(), before)
        self.assertDecimalEqual(state.C, D("1"))
        self.assertDecimalEqual(state.R, D("0"))

    def test_cash_reinvestment_does_not_double_count(self) -> None:
        state = LedgerState(D("1"), D("5"), D("0"), D("5"))
        before = state.wealth()
        state.receivable_to_cash(D("5"))
        state.reinvest_from_cash(synth_reinvestment_facts(), D("5"), D("1"))
        self.assertDecimalEqual(state.wealth(), before)
        self.assertDecimalEqual(state.U, D("2"))
        self.assertDecimalEqual(state.C, D("0"))

    def test_direct_receivable_reinvestment_closes_with_proven_path(self) -> None:
        state = LedgerState(D("1"), D("5"), D("0"), D("5"))
        before = state.wealth()
        state.reinvest_from_receivable(
            synth_reinvestment_facts("SYNTH_DIRECT_RECEIVABLE_PATH"),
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
                state.recognize_dividend(
                    synth_dividend_facts(entitled_units=D("10"), cash_per_entitled_unit=D("1")),
                    FXJournal(),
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

        def ex_date_event() -> None:
            state.set_nav(D("99"))
            state.recognize_dividend(synth_dividend_facts(), FXJournal())

        ledger.record_event_without_nav(synth_time(24), ex_date_event)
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
            fx_rate=D("7"),
            fx_entry_id="SYNTH_FX_EVENT_1",
        )
        state.recognize_dividend(facts, journal)
        self.assertDecimalEqual(state.R, D("14"))
        with self.assertRaises(ContractViolation):
            state.recognize_dividend(facts, journal)

    def test_index_is_performance_only_and_unit_nav_is_execution_candidate(self) -> None:
        performance = VersionStore([synth_version("SYNTH_NAV_V1", D("101"), 1)]).performance_economic_series()
        with self.assertRaises(ContractViolation):
            validate_strategy_consumer(performance)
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
        for purpose in (None, "mixed", "performance_only"):
            with self.subTest(purpose=purpose), self.assertRaises(ContractViolation):
                validate_strategy_consumer(SeriesProduct(purpose, {}, synth_time(), "SYNTH_POLICY", "SYNTH_SNAPSHOT"))
        with self.assertRaises(ContractViolation):
            validate_strategy_consumer(SeriesProduct("strategy_as_of", {}, synth_time(), None, None))

    def test_qdii_missing_publication_or_visible_time_rejects(self) -> None:
        for publication, visible in ((None, synth_time(2)), (synth_time(1), None)):
            with self.subTest(publication=publication, visible=visible), self.assertRaises(ContractViolation):
                validate_qdii_observation("SYNTH_QDII_SOURCE", synth_time(), publication, visible)

    def test_acc_nav_cannot_infer_or_overwrite_reference_ledger(self) -> None:
        self.assertDecimalEqual(reference_ledger_from_unit_nav(D("10")).P, D("10"))
        with self.assertRaises(ContractViolation):
            reference_ledger_from_unit_nav(D("10"), acc_nav=D("12"))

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
            state.recognize_dividend(
                synth_dividend_facts(entitled_units=holder_units, cash_per_entitled_unit=cash_per_unit), FXJournal()
            )
            after_receivable = state.wealth()
            state.receivable_to_cash(holder_units * cash_per_unit)
            after_payment = state.wealth()
            state.reinvest_from_cash(synth_reinvestment_facts(price=price), allocation, purchased_units)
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
