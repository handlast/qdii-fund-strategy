from __future__ import annotations

import builtins
from datetime import datetime, timezone
from decimal import Decimal
import socket
import sys
import time
import uuid

import pytest

import strategies.self_attested_personal_log as self_attested_log
from strategies.self_attested_personal_log import (
    ALREADY_RECORDED,
    ALLOWED_STATUSES,
    CONSISTENCY_CHECKED,
    NAMESPACE,
    REJECTED,
    REQUIRED_FIELDS,
    SELF_ATTESTED,
    evaluate_self_attested_submission,
)


def _submission(**changes: object) -> dict[str, object]:
    value: dict[str, object] = {
        "event_id": "event-1",
        "fund_code": "999999",
        "confirmed_at": "2026-07-22T10:00:00+08:00",
        "actual_cash_flow_c": Decimal("18.50"),
        "user_receipt_reference": "receipt-1",
        "balance_before": None,
        "balance_after": None,
        "user_attestation_statement": "I attest this is my personal log entry.",
    }
    value.update(changes)
    return value


def test_valid_submission_returns_candidate_without_persistence_count() -> None:
    records: list[object] = []

    result = evaluate_self_attested_submission(_submission(), records)

    assert result.status == SELF_ATTESTED
    assert result.record is not None
    assert result.record.namespace == NAMESPACE
    assert result.record.status == SELF_ATTESTED
    assert result.candidate_record is result.record
    assert not hasattr(result, "new_record_count")
    assert not hasattr(result, "new_record")
    assert records == []
    assert result.record.fund_code == "999999"


def test_valid_balance_pair_is_consistency_checked_with_exact_decimal_arithmetic() -> None:
    result = evaluate_self_attested_submission(
        _submission(
            user_receipt_reference=None,
            balance_before=Decimal("100.00"),
            balance_after=Decimal("81.50"),
        )
    )

    assert result.status == CONSISTENCY_CHECKED
    assert result.record is not None
    assert result.record.balance_before == Decimal("100.00")
    assert result.record.balance_after == Decimal("81.50")
    assert result.record.actual_cash_flow_c == Decimal("18.50")


def test_exact_replay_is_already_recorded_without_persistence_count() -> None:
    first = evaluate_self_attested_submission(_submission())
    assert first.record is not None
    records = [first.record]

    replay = evaluate_self_attested_submission(_submission(), records)

    assert replay.status == ALREADY_RECORDED
    assert replay.record is None
    assert replay.candidate_record is None
    assert not hasattr(replay, "new_record_count")
    assert records == [first.record]


@pytest.mark.parametrize(
    ("status", "changes"),
    [
        (SELF_ATTESTED, {}),
        (
            CONSISTENCY_CHECKED,
            {
                "user_receipt_reference": None,
                "balance_before": Decimal("100.00"),
                "balance_after": Decimal("81.50"),
            },
        ),
    ],
)
def test_existing_mapping_with_explicit_namespace_and_status_is_history(
    status: str, changes: dict[str, object]
) -> None:
    historical = dict(_submission(**changes))
    historical.update(namespace=NAMESPACE, status=status)

    result = evaluate_self_attested_submission(
        _submission(**changes), [historical]
    )

    assert result.status == ALREADY_RECORDED
    assert result.reason is None


def test_mapping_without_namespace_same_payload_is_not_already_recorded() -> None:
    historical = dict(_submission())

    result = evaluate_self_attested_submission(_submission(), [historical])

    assert result.status == REJECTED
    assert result.reason == "EXISTING_RECORD_INVALID"
    assert result.record is None


@pytest.mark.parametrize(
    "changes",
    [
        {"status": SELF_ATTESTED},
        {"namespace": NAMESPACE},
        {"namespace": "OTHER_NAMESPACE", "status": SELF_ATTESTED},
        {"namespace": NAMESPACE, "status": REJECTED},
        {"namespace": NAMESPACE, "status": ALREADY_RECORDED},
        {"namespace": NAMESPACE, "status": "UNKNOWN_STATUS"},
        {
            "namespace": NAMESPACE,
            "status": SELF_ATTESTED,
            "ledger_id": "ledger-row-1",
        },
        {
            "namespace": NAMESPACE,
            "status": SELF_ATTESTED,
            "csv_row": "csv-row-1",
        },
    ],
)
def test_existing_mapping_must_be_an_explicit_self_attested_record(
    changes: dict[str, object],
) -> None:
    historical = dict(_submission())
    historical.update(changes)

    result = evaluate_self_attested_submission(_submission(), [historical])

    assert result.status == REJECTED
    assert result.reason == "EXISTING_RECORD_INVALID"
    assert result.record is None


@pytest.mark.parametrize(
    ("field", "changed_value"),
    [
        ("actual_cash_flow_c", Decimal("19.00")),
        ("confirmed_at", "2026-07-22T10:01:00+08:00"),
        ("user_attestation_statement", "I changed my attestation."),
        ("user_receipt_reference", "receipt-2"),
    ],
)
def test_same_event_id_with_changed_content_is_an_event_conflict(
    field: str, changed_value: object
) -> None:
    accepted = evaluate_self_attested_submission(_submission())
    assert accepted.record is not None

    changed = _submission(**{field: changed_value})
    result = evaluate_self_attested_submission(changed, (accepted.record,))

    assert result.status == REJECTED
    assert result.reason == "EVENT_ID_CONFLICT"
    assert result.record is None


def test_same_event_id_with_changed_balance_pair_is_an_event_conflict() -> None:
    accepted = evaluate_self_attested_submission(
        _submission(
            user_receipt_reference=None,
            balance_before=Decimal("100.00"),
            balance_after=Decimal("81.50"),
        )
    )
    assert accepted.record is not None

    result = evaluate_self_attested_submission(
        _submission(
            user_receipt_reference=None,
            balance_before=Decimal("101.00"),
            balance_after=Decimal("82.50"),
        ),
        (accepted.record,),
    )

    assert result.status == REJECTED
    assert result.reason == "EVENT_ID_CONFLICT"
    assert result.record is None


def test_exact_replay_precedes_receipt_reference_conflict() -> None:
    first = evaluate_self_attested_submission(_submission(event_id="event-1"))
    second = evaluate_self_attested_submission(_submission(event_id="event-2"))
    assert first.record is not None
    assert second.record is not None

    replay = evaluate_self_attested_submission(
        _submission(event_id="event-1"),
        (first.record, second.record),
    )

    assert replay.status == ALREADY_RECORDED


def test_receipt_reference_reuse_across_events_is_rejected() -> None:
    first = evaluate_self_attested_submission(_submission(event_id="event-1"))
    assert first.record is not None

    result = evaluate_self_attested_submission(
        _submission(event_id="event-2"), (first.record,)
    )

    assert result.status == REJECTED
    assert result.reason == "RECEIPT_REFERENCE_CONFLICT"
    assert result.record is None


@pytest.mark.parametrize(
    "field",
    ["balance_before", "balance_after"],
)
def test_single_balance_field_is_rejected_without_old_balance_backfill(field: str) -> None:
    result = evaluate_self_attested_submission(
        _submission(**{field: Decimal("100.00")})
    )

    assert result.status == REJECTED
    assert result.reason == "BALANCE_PAIR_INCOMPLETE"
    assert result.record is None


def test_balance_arithmetic_mismatch_is_rejected_without_repair() -> None:
    result = evaluate_self_attested_submission(
        _submission(
            balance_before=Decimal("100.00"),
            balance_after=Decimal("81.49"),
        )
    )

    assert result.status == REJECTED
    assert result.reason == "BALANCE_ARITHMETIC_MISMATCH"
    assert result.record is None


@pytest.mark.parametrize(
    "amount",
    [0, -1, 18.5, float("inf"), Decimal("NaN"), Decimal("Infinity")],
)
def test_cash_flow_must_be_a_finite_positive_decimal(amount: object) -> None:
    result = evaluate_self_attested_submission(
        _submission(actual_cash_flow_c=amount)
    )

    assert result.status == REJECTED
    assert result.record is None
    assert any(
        reason in result.reasons
        for reason in ("ACTUAL_CASH_FLOW_C_INVALID", "ACTUAL_CASH_FLOW_C_NOT_POSITIVE")
    )


def test_float_balance_is_rejected_even_when_displayed_arithmetic_would_match() -> None:
    result = evaluate_self_attested_submission(
        _submission(
            balance_before=100.0,
            balance_after=81.5,
        )
    )

    assert result.status == REJECTED
    assert result.reason == "BALANCE_VALUE_INVALID"
    assert result.record is None


@pytest.mark.parametrize("field", REQUIRED_FIELDS)
def test_missing_required_input_is_rejected_without_defaults(field: str) -> None:
    payload = _submission()
    payload.pop(field)

    result = evaluate_self_attested_submission(payload)

    assert result.status == REJECTED
    assert "REQUIRED_FIELD_MISSING" in result.reasons
    assert field in result.missing_fields
    assert result.record is None


@pytest.mark.parametrize(
    "confirmed_at",
    [
        "2026-07-22T10:00:00",
        "not-an-iso-time",
        "2026-07-22",
        datetime(2026, 7, 22, 10, 0),
    ],
)
def test_confirmed_at_requires_an_explicit_timezone(
    confirmed_at: object,
) -> None:
    result = evaluate_self_attested_submission(
        _submission(confirmed_at=confirmed_at)
    )

    assert result.status == REJECTED
    assert any(
        reason in result.reasons
        for reason in ("CONFIRMED_AT_INVALID", "CONFIRMED_AT_TIMEZONE_MISSING")
    )
    assert result.record is None


def test_z_timezone_is_accepted_without_using_process_time() -> None:
    result = evaluate_self_attested_submission(
        _submission(confirmed_at="2026-07-22T02:00:00Z")
    )

    assert result.status == SELF_ATTESTED
    assert result.record is not None


def test_aware_datetime_is_rejected_but_same_moment_string_is_accepted() -> None:
    aware_datetime = datetime(2026, 7, 22, 2, 0, tzinfo=timezone.utc)

    rejected = evaluate_self_attested_submission(
        _submission(confirmed_at=aware_datetime)
    )
    assert rejected.status == REJECTED
    assert rejected.reason == "CONFIRMED_AT_INVALID"
    assert rejected.record is None

    accepted = evaluate_self_attested_submission(
        _submission(confirmed_at="2026-07-22T10:00:00+08:00")
    )
    assert accepted.status == SELF_ATTESTED
    assert accepted.record is not None


def test_unknown_fields_are_rejected() -> None:
    result = evaluate_self_attested_submission(
        _submission(recommendation_amount=Decimal("18"))
    )

    assert result.status == REJECTED
    assert result.reason == "UNKNOWN_INPUT_FIELD"
    assert result.record is None


def test_missing_submission_cannot_use_old_record_or_generate_successor() -> None:
    old = evaluate_self_attested_submission(
        _submission(
            event_id="old-event",
            balance_before=Decimal("100.00"),
            balance_after=Decimal("81.50"),
        )
    )
    assert old.record is not None
    records = [old.record]
    before = list(records)

    result = evaluate_self_attested_submission(
        {"event_id": "successor-event"}, records
    )

    assert result.status == REJECTED
    assert result.record is None
    assert records == before


@pytest.mark.parametrize(
    "forbidden_source_field",
    ["csv", "ledger", "holding", "recommendation", "timestamp", "uuid"],
)
def test_forbidden_sources_cannot_fill_missing_event_fields(
    forbidden_source_field: str,
) -> None:
    payload = {"event_id": "successor-event", forbidden_source_field: "old-value"}

    result = evaluate_self_attested_submission(payload)

    assert result.status == REJECTED
    assert result.record is None


def test_function_does_not_touch_files_time_uuid_network_database_or_gate_surfaces(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_if_called(*args: object, **kwargs: object) -> None:
        raise AssertionError("unexpected external side effect")

    monkeypatch.setattr(builtins, "open", fail_if_called)
    monkeypatch.setattr(time, "time", fail_if_called)
    monkeypatch.setattr(uuid, "uuid4", fail_if_called)
    monkeypatch.setattr(socket, "socket", fail_if_called)

    result = evaluate_self_attested_submission(_submission())

    assert result.status == SELF_ATTESTED
    assert result.candidate_record is result.record
    assert not hasattr(result, "new_record_count")
    assert "strategies.ledger" not in self_attested_log.__dict__
    assert "strategies.personal_daily_contract" not in self_attested_log.__dict__
    assert not any(
        name in self_attested_log.__dict__
        for name in ("sqlite3", "requests", "urllib", "ledger", "database")
    )
    assert sys.modules.get("strategies.self_attested_personal_log") is self_attested_log


def test_status_surface_is_exactly_the_four_contract_statuses() -> None:
    assert ALLOWED_STATUSES == frozenset(
        {
            SELF_ATTESTED,
            CONSISTENCY_CHECKED,
            REJECTED,
            ALREADY_RECORDED,
        }
    )
