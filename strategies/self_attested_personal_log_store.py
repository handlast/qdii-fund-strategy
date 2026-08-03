"""Atomic local JSON storage for self-attested personal log submissions."""

from __future__ import annotations

import json
import os
import stat
import tempfile
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from strategies.self_attested_personal_log import (
    ALREADY_RECORDED,
    CONSISTENCY_CHECKED,
    INPUT_FIELDS,
    NAMESPACE,
    REJECTED,
    SELF_ATTESTED,
    SelfAttestedValidationResult,
    evaluate_self_attested_submission,
)


FORMAT_ID = "PDS_USER_SELF_ATTESTED_PERSONAL_LOG_STORE"
FORMAT_VERSION = 1
STORE_NAMESPACE = NAMESPACE

_ROOT_FIELDS = frozenset(
    {"format_id", "format_version", "namespace", "records"}
)
_RECORD_FIELDS = frozenset({"namespace", "status", *INPUT_FIELDS})
_ACCEPTED_STATUSES = frozenset({SELF_ATTESTED, CONSISTENCY_CHECKED})
_PLAIN_DECIMAL_CHARS = frozenset("0123456789+-.")


@dataclass(frozen=True)
class SelfAttestedStoreAppendResult:
    """Immutable result for one local append attempt."""

    validation: SelfAttestedValidationResult
    appended: bool


class _DuplicateJsonKeyError(ValueError):
    pass


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateJsonKeyError(key)
        result[key] = value
    return result


def _store_rejection(
    reason: str,
    *,
    missing_fields: tuple[str, ...] = (),
) -> SelfAttestedStoreAppendResult:
    validation = SelfAttestedValidationResult(
        status=REJECTED,
        reason=reason,
        reasons=(reason,),
        missing_fields=missing_fields,
    )
    return SelfAttestedStoreAppendResult(validation=validation, appended=False)


def _path_for_storage(store_path: object) -> str | None:
    try:
        value = os.fspath(store_path)
    except (TypeError, ValueError):
        return None
    if not isinstance(value, str) or not value:
        return None
    try:
        return os.path.abspath(value)
    except (OSError, TypeError, ValueError):
        return None


def _validate_store_path(store_path: object) -> tuple[str | None, str | None]:
    path = _path_for_storage(store_path)
    if path is None:
        return None, "STORE_PATH_INVALID"

    try:
        parent = os.path.dirname(path)
        parent_stat = os.stat(parent, follow_symlinks=True)
        if not stat.S_ISDIR(parent_stat.st_mode):
            return None, "STORE_PARENT_INVALID"

        if os.path.lexists(path):
            path_stat = os.lstat(path)
            if stat.S_ISLNK(path_stat.st_mode):
                return None, "STORE_PATH_SYMLINK"
            if stat.S_ISDIR(path_stat.st_mode):
                return None, "STORE_PATH_DIRECTORY"
            if not stat.S_ISREG(path_stat.st_mode):
                return None, "STORE_PATH_INVALID"
    except (OSError, ValueError, TypeError):
        return None, "STORE_PATH_INVALID"

    return path, None


def _plain_decimal(value: object) -> Decimal | None:
    if not isinstance(value, str) or not value:
        return None
    if any(character not in _PLAIN_DECIMAL_CHARS for character in value):
        return None
    if value.count(".") > 1:
        return None
    signless = value[1:] if value[:1] in "+-" else value
    if not signless or signless == "." or not any(
        character.isdigit() for character in signless
    ):
        return None
    try:
        decimal_value = Decimal(value)
    except (InvalidOperation, ValueError):
        return None
    if not decimal_value.is_finite():
        return None
    if format(decimal_value, "f") != value:
        return None
    return decimal_value


def _decimal_text(value: Decimal) -> str:
    return format(value, "f")


def _record_to_json(record: object) -> dict[str, object] | None:
    if not hasattr(record, "namespace") or not hasattr(record, "status"):
        return None
    try:
        values = {
            "namespace": record.namespace,
            "status": record.status,
            "event_id": record.event_id,
            "fund_code": record.fund_code,
            "confirmed_at": record.confirmed_at,
            "actual_cash_flow_c": record.actual_cash_flow_c,
            "user_receipt_reference": record.user_receipt_reference,
            "balance_before": record.balance_before,
            "balance_after": record.balance_after,
            "user_attestation_statement": record.user_attestation_statement,
        }
    except AttributeError:
        return None

    if not isinstance(values["actual_cash_flow_c"], Decimal):
        return None
    for field_name in ("balance_before", "balance_after"):
        value = values[field_name]
        if value is not None and not isinstance(value, Decimal):
            return None
    values["actual_cash_flow_c"] = _decimal_text(values["actual_cash_flow_c"])
    values["balance_before"] = (
        None
        if values["balance_before"] is None
        else _decimal_text(values["balance_before"])
    )
    values["balance_after"] = (
        None
        if values["balance_after"] is None
        else _decimal_text(values["balance_after"])
    )
    return values


def _record_from_json(value: object) -> tuple[dict[str, object] | None, str | None]:
    if not isinstance(value, dict) or set(value) != _RECORD_FIELDS:
        return None, "STORE_RECORD_FIELDS_INVALID"
    if value.get("namespace") != NAMESPACE:
        return None, "STORE_RECORD_NAMESPACE_INVALID"
    if not isinstance(value.get("status"), str):
        return None, "STORE_RECORD_STATUS_INVALID"
    if value["status"] not in _ACCEPTED_STATUSES:
        return None, "STORE_RECORD_STATUS_INVALID"
    if not all(isinstance(value[field], str) for field in ("event_id", "fund_code")):
        return None, "STORE_RECORD_FIELD_INVALID"
    if not isinstance(value["confirmed_at"], str):
        return None, "STORE_TIME_INVALID"
    if not isinstance(value["user_attestation_statement"], str):
        return None, "STORE_RECORD_FIELD_INVALID"

    converted: dict[str, object] = {
        field_name: value[field_name] for field_name in INPUT_FIELDS
    }
    for field_name in ("actual_cash_flow_c", "balance_before", "balance_after"):
        raw_value = value[field_name]
        if raw_value is None and field_name != "actual_cash_flow_c":
            converted[field_name] = None
            continue
        decimal_value = _plain_decimal(raw_value)
        if decimal_value is None:
            return None, "STORE_DECIMAL_INVALID"
        converted[field_name] = decimal_value
    return {
        "namespace": value["namespace"],
        "status": value["status"],
        **converted,
    }, None


def _load_store(path: str) -> tuple[list[dict[str, object]] | None, str | None]:
    if not os.path.lexists(path):
        return [], None
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
        decoded = raw.decode("utf-8")
        envelope = json.loads(decoded, object_pairs_hook=_reject_duplicate_keys)
    except _DuplicateJsonKeyError:
        return None, "STORE_DUPLICATE_KEY"
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        return None, "STORE_JSON_INVALID"

    if not isinstance(envelope, dict) or set(envelope) != _ROOT_FIELDS:
        return None, "STORE_ROOT_FIELDS_INVALID"
    if envelope.get("format_id") != FORMAT_ID:
        return None, "STORE_FORMAT_ID_INVALID"
    if type(envelope.get("format_version")) is not int or envelope["format_version"] != FORMAT_VERSION:
        return None, "STORE_FORMAT_VERSION_INVALID"
    if envelope.get("namespace") != NAMESPACE:
        return None, "STORE_NAMESPACE_INVALID"
    if not isinstance(envelope.get("records"), list):
        return None, "STORE_RECORDS_INVALID"

    records: list[dict[str, object]] = []
    event_ids: set[str] = set()
    receipt_references: set[str] = set()
    for raw_record in envelope["records"]:
        record, reason = _record_from_json(raw_record)
        if record is None:
            return None, reason or "STORE_RECORD_INVALID"
        event_id = record["event_id"]
        if event_id in event_ids:
            return None, "STORE_EVENT_ID_CONFLICT"
        event_ids.add(event_id)
        receipt = record["user_receipt_reference"]
        if receipt is not None:
            if not isinstance(receipt, str) or not receipt:
                return None, "STORE_RECEIPT_REFERENCE_CONFLICT"
            if receipt in receipt_references:
                return None, "STORE_RECEIPT_REFERENCE_CONFLICT"
            receipt_references.add(receipt)
        records.append(record)

    for record in records:
        submission = {
            field_name: record[field_name] for field_name in INPUT_FIELDS
        }
        validation = evaluate_self_attested_submission(submission)
        if validation.status == REJECTED:
            if any(reason.startswith("CONFIRMED_AT_") for reason in validation.reasons):
                return None, "STORE_TIME_INVALID"
            return None, "STORE_RECORD_INVALID"
        if validation.status != record["status"]:
            return None, "STORE_RECORD_STATUS_INVALID"
        if validation.record is None:
            return None, "STORE_RECORD_INVALID"

    return records, None


def _map_validation(
    validation: SelfAttestedValidationResult,
) -> SelfAttestedStoreAppendResult:
    if validation.status == ALREADY_RECORDED:
        return SelfAttestedStoreAppendResult(validation=validation, appended=False)
    if validation.status != REJECTED:
        return SelfAttestedStoreAppendResult(validation=validation, appended=False)
    reason_map = {
        "EVENT_ID_CONFLICT": "STORE_EVENT_ID_CONFLICT",
        "RECEIPT_REFERENCE_CONFLICT": "STORE_RECEIPT_REFERENCE_CONFLICT",
    }
    if validation.reason in reason_map:
        return _store_rejection(reason_map[validation.reason])
    if validation.reason in {"EXISTING_RECORD_INVALID", "EXISTING_RECORDS_INVALID"}:
        return _store_rejection("STORE_RECORD_INVALID")
    return _store_rejection(
        "STORE_SUBMISSION_INVALID",
        missing_fields=validation.missing_fields,
    )


def _write_store(path: str, records: list[dict[str, object]]) -> None:
    envelope = {
        "format_id": FORMAT_ID,
        "format_version": FORMAT_VERSION,
        "namespace": NAMESPACE,
        "records": records,
    }
    parent = os.path.dirname(path)
    temp_fd, temp_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(path)}.",
        suffix=".tmp",
        dir=parent,
    )
    try:
        with os.fdopen(temp_fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(
                envelope,
                handle,
                ensure_ascii=True,
                indent=2,
                separators=(",", ": "),
            )
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = ""
    finally:
        if temp_path:
            try:
                os.unlink(temp_path)
            except FileNotFoundError:
                pass


def append_self_attested_submission(
    store_path: object,
    submission: object,
) -> SelfAttestedStoreAppendResult:
    """Atomically append one validated submission to an explicit local path."""

    path, path_reason = _validate_store_path(store_path)
    if path is None:
        return _store_rejection(path_reason or "STORE_PATH_INVALID")

    lock_path = f"{path}.lock"
    lock_created = False
    try:
        try:
            os.mkdir(lock_path)
            lock_created = True
        except FileExistsError:
            return _store_rejection("STORE_LOCKED")
        except OSError:
            return _store_rejection("STORE_LOCK_FAILED")

        records, load_reason = _load_store(path)
        if records is None:
            return _store_rejection(load_reason or "STORE_INVALID")

        validation = evaluate_self_attested_submission(submission, records)
        if validation.status == REJECTED:
            return _map_validation(validation)
        if validation.status == ALREADY_RECORDED:
            return SelfAttestedStoreAppendResult(
                validation=validation,
                appended=False,
            )
        if validation.record is None:
            return _store_rejection("STORE_SUBMISSION_INVALID")

        record = _record_to_json(validation.record)
        if record is None:
            return _store_rejection("STORE_RECORD_INVALID")
        _write_store(path, [*records, record])
        return SelfAttestedStoreAppendResult(validation=validation, appended=True)
    except (OSError, TypeError, ValueError, OverflowError):
        return _store_rejection("STORE_WRITE_FAILED")
    finally:
        if lock_created:
            try:
                os.rmdir(lock_path)
            except OSError:
                pass


__all__ = [
    "FORMAT_ID",
    "FORMAT_VERSION",
    "STORE_NAMESPACE",
    "SelfAttestedStoreAppendResult",
    "append_self_attested_submission",
]
