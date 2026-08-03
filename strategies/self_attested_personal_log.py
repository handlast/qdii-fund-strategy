"""Pure in-memory validation for the personal self-attested log namespace."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal


NAMESPACE = "USER_SELF_ATTESTED_PERSONAL_LOG"
USER_SELF_ATTESTED_PERSONAL_LOG = NAMESPACE

SELF_ATTESTED = "SELF_ATTESTED"
CONSISTENCY_CHECKED = "CONSISTENCY_CHECKED"
REJECTED = "REJECTED"
ALREADY_RECORDED = "ALREADY_RECORDED"

ALLOWED_STATUSES = frozenset(
    {SELF_ATTESTED, CONSISTENCY_CHECKED, REJECTED, ALREADY_RECORDED}
)
_ACCEPTED_RECORD_STATUSES = frozenset({SELF_ATTESTED, CONSISTENCY_CHECKED})

INPUT_FIELDS = (
    "event_id",
    "fund_code",
    "confirmed_at",
    "actual_cash_flow_c",
    "user_receipt_reference",
    "balance_before",
    "balance_after",
    "user_attestation_statement",
)
_INPUT_FIELD_SET = frozenset(INPUT_FIELDS)
REQUIRED_FIELDS = (
    "event_id",
    "fund_code",
    "confirmed_at",
    "actual_cash_flow_c",
    "user_attestation_statement",
)


@dataclass(frozen=True)
class SelfAttestedRecord:
    """A validated candidate that remains owned by the caller."""

    namespace: str
    status: str
    event_id: str
    fund_code: str
    confirmed_at: object
    actual_cash_flow_c: Decimal
    user_receipt_reference: str | None
    balance_before: Decimal | None
    balance_after: Decimal | None
    user_attestation_statement: str

    def as_submission(self) -> dict[str, object]:
        """Return only the fields accepted by the submission interface."""

        return {
            "event_id": self.event_id,
            "fund_code": self.fund_code,
            "confirmed_at": self.confirmed_at,
            "actual_cash_flow_c": self.actual_cash_flow_c,
            "user_receipt_reference": self.user_receipt_reference,
            "balance_before": self.balance_before,
            "balance_after": self.balance_after,
            "user_attestation_statement": self.user_attestation_statement,
        }

    @property
    def canonical_payload(self) -> tuple[object, ...]:
        """Return the deterministic payload used for local replay checks."""

        normalized, reasons, _ = _normalize_submission(self.as_submission())
        if normalized is None or reasons:
            raise ValueError("record is not a valid self-attested record")
        return normalized.canonical_payload


@dataclass(frozen=True)
class SelfAttestedValidationResult:
    """Validation outcome with no persistence side effect."""

    status: str
    reason: str | None = None
    reasons: tuple[str, ...] = ()
    missing_fields: tuple[str, ...] = ()
    record: SelfAttestedRecord | None = None
    namespace: str = NAMESPACE

    @property
    def candidate_record(self) -> SelfAttestedRecord | None:
        return self.record


@dataclass(frozen=True)
class _NormalizedSubmission:
    event_id: str
    fund_code: str
    confirmed_at: object
    canonical_confirmed_at: datetime
    actual_cash_flow_c: Decimal
    user_receipt_reference: str | None
    balance_before: Decimal | None
    balance_after: Decimal | None
    user_attestation_statement: str
    canonical_payload: tuple[object, ...]


def _append_reason(reasons: list[str], reason: str) -> None:
    if reason not in reasons:
        reasons.append(reason)


def _rejected(
    reasons: Iterable[str], missing_fields: Iterable[str] = ()
) -> SelfAttestedValidationResult:
    stable_reasons = tuple(dict.fromkeys(reasons))
    stable_missing = tuple(dict.fromkeys(missing_fields))
    return SelfAttestedValidationResult(
        status=REJECTED,
        reason=stable_reasons[0] if stable_reasons else "REJECTED",
        reasons=stable_reasons,
        missing_fields=stable_missing,
    )


def _required_text(
    submission: Mapping[str, object],
    field_name: str,
    reasons: list[str],
    missing_fields: list[str],
) -> str | None:
    if field_name not in submission or submission[field_name] is None:
        _append_reason(reasons, "REQUIRED_FIELD_MISSING")
        missing_fields.append(field_name)
        return None
    value = submission[field_name]
    if not isinstance(value, str) or not value.strip():
        _append_reason(reasons, "REQUIRED_FIELD_INVALID")
        missing_fields.append(field_name)
        return None
    return value


def _parse_confirmed_at(value: object) -> tuple[object | None, datetime | None, str | None]:
    if not isinstance(value, str) or not value:
        return None, None, "CONFIRMED_AT_INVALID"

    parse_value = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(parse_value)
    except (TypeError, ValueError):
        return None, None, "CONFIRMED_AT_INVALID"

    try:
        offset = parsed.utcoffset()
    except (TypeError, ValueError):
        offset = None
    if parsed.tzinfo is None or offset is None:
        return None, None, "CONFIRMED_AT_TIMEZONE_MISSING"

    return value, parsed.astimezone(timezone.utc), None


def _finite_decimal(value: object) -> Decimal | None:
    if not isinstance(value, Decimal) or not value.is_finite():
        return None
    return value


def _decimal_difference_is_exact(
    balance_before: Decimal,
    cash_flow: Decimal,
    balance_after: Decimal,
) -> bool:
    """Compare three finite Decimals without context rounding."""

    terms = []
    for value, sign in (
        (balance_before, 1),
        (cash_flow, -1),
        (balance_after, -1),
    ):
        sign_bit, digits, exponent = value.as_tuple()
        coefficient = int("".join(str(digit) for digit in digits)) if digits else 0
        terms.append((sign * (-coefficient if sign_bit else coefficient), exponent))

    common_exponent = min(exponent for _, exponent in terms)
    return sum(
        coefficient * (10 ** (exponent - common_exponent))
        for coefficient, exponent in terms
    ) == 0


def _canonical_payload(
    event_id: str,
    fund_code: str,
    canonical_confirmed_at: datetime,
    actual_cash_flow_c: Decimal,
    user_receipt_reference: str | None,
    balance_before: Decimal | None,
    balance_after: Decimal | None,
    user_attestation_statement: str,
) -> tuple[object, ...]:
    return (
        event_id,
        fund_code,
        canonical_confirmed_at,
        actual_cash_flow_c,
        user_receipt_reference,
        balance_before,
        balance_after,
        user_attestation_statement,
    )


def _normalize_submission(
    submission: object,
) -> tuple[_NormalizedSubmission | None, tuple[str, ...], tuple[str, ...]]:
    if not isinstance(submission, Mapping):
        return None, ("SUBMISSION_NOT_MAPPING",), ()

    reasons: list[str] = []
    missing_fields: list[str] = []
    unknown_fields = [key for key in submission if key not in _INPUT_FIELD_SET]
    if unknown_fields:
        _append_reason(reasons, "UNKNOWN_INPUT_FIELD")

    event_id = _required_text(submission, "event_id", reasons, missing_fields)
    fund_code = _required_text(submission, "fund_code", reasons, missing_fields)
    user_attestation_statement = _required_text(
        submission, "user_attestation_statement", reasons, missing_fields
    )

    canonical_confirmed_at: datetime | None = None
    confirmed_at = submission.get("confirmed_at")
    if "confirmed_at" not in submission or confirmed_at is None:
        _append_reason(reasons, "REQUIRED_FIELD_MISSING")
        missing_fields.append("confirmed_at")
    else:
        _, canonical_confirmed_at, time_reason = _parse_confirmed_at(confirmed_at)
        if time_reason:
            _append_reason(reasons, time_reason)

    actual_cash_flow_c: Decimal | None = None
    if "actual_cash_flow_c" not in submission or submission["actual_cash_flow_c"] is None:
        _append_reason(reasons, "REQUIRED_FIELD_MISSING")
        missing_fields.append("actual_cash_flow_c")
    else:
        actual_cash_flow_c = _finite_decimal(submission["actual_cash_flow_c"])
        if actual_cash_flow_c is None:
            _append_reason(reasons, "ACTUAL_CASH_FLOW_C_INVALID")
        elif actual_cash_flow_c <= 0:
            _append_reason(reasons, "ACTUAL_CASH_FLOW_C_NOT_POSITIVE")

    user_receipt_reference: str | None = None
    if "user_receipt_reference" in submission:
        receipt = submission["user_receipt_reference"]
        if receipt is not None:
            if not isinstance(receipt, str):
                _append_reason(reasons, "RECEIPT_REFERENCE_INVALID")
            elif receipt.strip():
                user_receipt_reference = receipt

    before_supplied = "balance_before" in submission and submission["balance_before"] is not None
    after_supplied = "balance_after" in submission and submission["balance_after"] is not None
    if before_supplied != after_supplied:
        _append_reason(reasons, "BALANCE_PAIR_INCOMPLETE")
        if not before_supplied:
            missing_fields.append("balance_before")
        if not after_supplied:
            missing_fields.append("balance_after")

    balance_before: Decimal | None = None
    balance_after: Decimal | None = None
    if before_supplied and after_supplied:
        balance_before = _finite_decimal(submission["balance_before"])
        balance_after = _finite_decimal(submission["balance_after"])
        if balance_before is None or balance_after is None:
            _append_reason(reasons, "BALANCE_VALUE_INVALID")
        elif actual_cash_flow_c is not None and actual_cash_flow_c > 0:
            if not _decimal_difference_is_exact(
                balance_before, actual_cash_flow_c, balance_after
            ):
                _append_reason(reasons, "BALANCE_ARITHMETIC_MISMATCH")

    if reasons:
        return None, tuple(reasons), tuple(dict.fromkeys(missing_fields))

    assert event_id is not None
    assert fund_code is not None
    assert user_attestation_statement is not None
    assert canonical_confirmed_at is not None
    assert actual_cash_flow_c is not None
    normalized = _NormalizedSubmission(
        event_id=event_id,
        fund_code=fund_code,
        confirmed_at=confirmed_at,
        canonical_confirmed_at=canonical_confirmed_at,
        actual_cash_flow_c=actual_cash_flow_c,
        user_receipt_reference=user_receipt_reference,
        balance_before=balance_before,
        balance_after=balance_after,
        user_attestation_statement=user_attestation_statement,
        canonical_payload=_canonical_payload(
            event_id,
            fund_code,
            canonical_confirmed_at,
            actual_cash_flow_c,
            user_receipt_reference,
            balance_before,
            balance_after,
            user_attestation_statement,
        ),
    )
    return normalized, (), ()


def _record_from_normalized(normalized: _NormalizedSubmission) -> SelfAttestedRecord:
    status = (
        CONSISTENCY_CHECKED
        if normalized.balance_before is not None
        else SELF_ATTESTED
    )
    return SelfAttestedRecord(
        namespace=NAMESPACE,
        status=status,
        event_id=normalized.event_id,
        fund_code=normalized.fund_code,
        confirmed_at=normalized.confirmed_at,
        actual_cash_flow_c=normalized.actual_cash_flow_c,
        user_receipt_reference=normalized.user_receipt_reference,
        balance_before=normalized.balance_before,
        balance_after=normalized.balance_after,
        user_attestation_statement=normalized.user_attestation_statement,
    )


def _normalize_existing_record(
    existing: object,
) -> _NormalizedSubmission | None:
    if isinstance(existing, SelfAttestedRecord):
        if existing.namespace != NAMESPACE or existing.status not in _ACCEPTED_RECORD_STATUSES:
            return None
        submission = existing.as_submission()
    elif isinstance(existing, Mapping):
        if "namespace" not in existing or existing["namespace"] != NAMESPACE:
            return None
        if "status" not in existing:
            return None
        status = existing["status"]
        if not isinstance(status, str) or status not in _ACCEPTED_RECORD_STATUSES:
            return None
        if any(
            key not in _INPUT_FIELD_SET | {"namespace", "status"}
            for key in existing
        ):
            return None
        submission = {
            field_name: existing[field_name]
            for field_name in INPUT_FIELDS
            if field_name in existing
        }
    else:
        return None

    normalized, reasons, _ = _normalize_submission(submission)
    if normalized is None or reasons:
        return None
    expected_status = (
        CONSISTENCY_CHECKED
        if normalized.balance_before is not None
        else SELF_ATTESTED
    )
    if isinstance(existing, SelfAttestedRecord) and existing.status != expected_status:
        return None
    if isinstance(existing, Mapping) and status != expected_status:
        return None
    return normalized


def evaluate_self_attested_submission(
    submission: object,
    existing_records: Iterable[object] = (),
) -> SelfAttestedValidationResult:
    """Validate one explicit submission using only caller-owned memory."""

    normalized, reasons, missing_fields = _normalize_submission(submission)
    if normalized is None:
        return _rejected(reasons, missing_fields)

    existing: list[_NormalizedSubmission] = []
    try:
        iterator = iter(existing_records)
    except TypeError:
        return _rejected(("EXISTING_RECORDS_INVALID",))

    for item in iterator:
        normalized_existing = _normalize_existing_record(item)
        if normalized_existing is None:
            return _rejected(("EXISTING_RECORD_INVALID",))
        existing.append(normalized_existing)

    same_event_replay = any(
        item.event_id == normalized.event_id
        and item.canonical_payload == normalized.canonical_payload
        for item in existing
    )
    if same_event_replay:
        return SelfAttestedValidationResult(status=ALREADY_RECORDED)

    same_event_conflict = any(
        item.event_id == normalized.event_id
        and item.canonical_payload != normalized.canonical_payload
        for item in existing
    )
    if same_event_conflict:
        return _rejected(("EVENT_ID_CONFLICT",))

    if normalized.user_receipt_reference is not None:
        receipt_conflict = any(
            item.event_id != normalized.event_id
            and item.user_receipt_reference == normalized.user_receipt_reference
            for item in existing
        )
        if receipt_conflict:
            return _rejected(("RECEIPT_REFERENCE_CONFLICT",))

    record = _record_from_normalized(normalized)
    return SelfAttestedValidationResult(
        status=record.status,
        record=record,
    )


__all__ = [
    "ALREADY_RECORDED",
    "ALLOWED_STATUSES",
    "CONSISTENCY_CHECKED",
    "INPUT_FIELDS",
    "NAMESPACE",
    "REJECTED",
    "REQUIRED_FIELDS",
    "SELF_ATTESTED",
    "SelfAttestedRecord",
    "SelfAttestedValidationResult",
    "USER_SELF_ATTESTED_PERSONAL_LOG",
    "evaluate_self_attested_submission",
]
