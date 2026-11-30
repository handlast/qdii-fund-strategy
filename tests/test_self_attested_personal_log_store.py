from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import FrozenInstanceError
from decimal import Decimal
from pathlib import Path

import pytest

import strategies.self_attested_personal_log_store as store
from strategies.self_attested_personal_log import (
    ALREADY_RECORDED,
    CONSISTENCY_CHECKED,
    NAMESPACE,
    REJECTED,
    SELF_ATTESTED,
)

ROOT = Path(__file__).resolve().parents[1]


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


def _read(path: Path) -> bytes:
    return path.read_bytes()


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def _valid_envelope(*records: dict[str, object]) -> dict[str, object]:
    return {
        "format_id": store.FORMAT_ID,
        "format_version": store.FORMAT_VERSION,
        "namespace": NAMESPACE,
        "records": list(records),
    }


def _stored_record(**changes: object) -> dict[str, object]:
    value: dict[str, object] = {
        "namespace": NAMESPACE,
        "status": SELF_ATTESTED,
        "event_id": "event-1",
        "fund_code": "999999",
        "confirmed_at": "2026-07-22T10:00:00+08:00",
        "actual_cash_flow_c": "18.50",
        "user_receipt_reference": "receipt-1",
        "balance_before": None,
        "balance_after": None,
        "user_attestation_statement": "I attest this is my personal log entry.",
    }
    value.update(changes)
    return value


def test_initial_append_without_balance_is_self_attested(tmp_path: Path) -> None:
    path = tmp_path / "personal-log.json"

    result = store.append_self_attested_submission(path, _submission())

    assert result.validation.status == SELF_ATTESTED
    assert result.validation.record is not None
    assert result.appended is True
    assert path.exists()


def test_initial_append_with_exact_balance_is_consistency_checked(
    tmp_path: Path,
) -> None:
    path = tmp_path / "personal-log.json"

    result = store.append_self_attested_submission(
        path,
        _submission(
            user_receipt_reference=None,
            balance_before=Decimal("100.00"),
            balance_after=Decimal("81.50"),
        ),
    )

    assert result.validation.status == CONSISTENCY_CHECKED
    assert result.appended is True


def test_json_envelope_and_decimal_strings_are_exact(tmp_path: Path) -> None:
    path = tmp_path / "personal-log.json"
    store.append_self_attested_submission(
        path,
        _submission(
            actual_cash_flow_c=Decimal("1E+2"),
            user_receipt_reference=None,
            balance_before=Decimal("1E+3"),
            balance_after=Decimal("9E+2"),
        ),
    )

    document = json.loads(path.read_text(encoding="utf-8"))
    assert list(document) == ["format_id", "format_version", "namespace", "records"]
    assert document["format_id"] == "PDS_USER_SELF_ATTESTED_PERSONAL_LOG_STORE"
    assert document["format_version"] == 1
    assert document["namespace"] == NAMESPACE
    record = document["records"][0]
    assert set(record) == {
        "namespace",
        "status",
        "event_id",
        "fund_code",
        "confirmed_at",
        "actual_cash_flow_c",
        "user_receipt_reference",
        "balance_before",
        "balance_after",
        "user_attestation_statement",
    }
    assert record["actual_cash_flow_c"] == "100"
    assert record["balance_before"] == "1000"
    assert record["balance_after"] == "900"
    assert all(
        "e" not in record[field].lower()
        for field in ("actual_cash_flow_c", "balance_before", "balance_after")
        if record[field] is not None
    )


def test_result_is_immutable_and_appended_is_local_only(tmp_path: Path) -> None:
    result = store.append_self_attested_submission(
        tmp_path / "personal-log.json", _submission()
    )

    with pytest.raises(FrozenInstanceError):
        result.appended = False  # type: ignore[misc]


def test_exact_replay_returns_already_recorded_without_byte_change(
    tmp_path: Path,
) -> None:
    path = tmp_path / "personal-log.json"
    first = store.append_self_attested_submission(path, _submission())
    before = _read(path)

    replay = store.append_self_attested_submission(path, _submission())

    assert first.appended is True
    assert replay.validation.status == ALREADY_RECORDED
    assert replay.validation.reason is None
    assert replay.appended is False
    assert _read(path) == before


@pytest.mark.parametrize(
    "changes",
    [
        {"actual_cash_flow_c": Decimal("19.00")},
        {"confirmed_at": "2026-07-22T10:01:00+08:00"},
        {"user_attestation_statement": "Changed."},
        {"user_receipt_reference": "receipt-2"},
    ],
)
def test_same_event_changed_field_is_rejected_without_change(
    tmp_path: Path, changes: dict[str, object]
) -> None:
    path = tmp_path / "personal-log.json"
    store.append_self_attested_submission(path, _submission())
    before = _read(path)

    result = store.append_self_attested_submission(path, _submission(**changes))

    assert result.validation.status == REJECTED
    assert result.validation.reason == "STORE_EVENT_ID_CONFLICT"
    assert result.appended is False
    assert _read(path) == before


def test_cross_event_receipt_reuse_is_rejected_without_change(tmp_path: Path) -> None:
    path = tmp_path / "personal-log.json"
    store.append_self_attested_submission(path, _submission())
    before = _read(path)

    result = store.append_self_attested_submission(
        path, _submission(event_id="event-2")
    )

    assert result.validation.status == REJECTED
    assert result.validation.reason == "STORE_RECEIPT_REFERENCE_CONFLICT"
    assert result.appended is False
    assert _read(path) == before


@pytest.mark.parametrize(
    "content, reason",
    [
        ("{", "STORE_JSON_INVALID"),
        (
            '{"format_id":"PDS_USER_SELF_ATTESTED_PERSONAL_LOG_STORE",'
            '"format_id":"PDS_USER_SELF_ATTESTED_PERSONAL_LOG_STORE",'
            '"format_version":1,"namespace":"USER_SELF_ATTESTED_PERSONAL_LOG",'
            '"records":[]}',
            "STORE_DUPLICATE_KEY",
        ),
    ],
)
def test_corrupt_json_is_rejected_without_change(
    tmp_path: Path, content: str, reason: str
) -> None:
    path = tmp_path / "personal-log.json"
    path.write_bytes(content.encode("utf-8"))
    before = _read(path)

    result = store.append_self_attested_submission(path, _submission())

    assert result.validation.status == REJECTED
    assert result.validation.reason == reason
    assert result.appended is False
    assert _read(path) == before


@pytest.mark.parametrize(
    "envelope, reason",
    [
        (
            {
                "format_id": "OTHER",
                "format_version": 1,
                "namespace": NAMESPACE,
                "records": [],
            },
            "STORE_FORMAT_ID_INVALID",
        ),
        (
            {
                "format_id": store.FORMAT_ID,
                "format_version": 2,
                "namespace": NAMESPACE,
                "records": [],
            },
            "STORE_FORMAT_VERSION_INVALID",
        ),
        (
            {
                "format_id": store.FORMAT_ID,
                "format_version": 1,
                "namespace": "OTHER",
                "records": [],
            },
            "STORE_NAMESPACE_INVALID",
        ),
        (
            {
                "format_id": store.FORMAT_ID,
                "format_version": 1,
                "namespace": NAMESPACE,
                "records": [],
                "extra": 1,
            },
            "STORE_ROOT_FIELDS_INVALID",
        ),
        (
            {
                "format_id": store.FORMAT_ID,
                "format_version": 1,
                "namespace": NAMESPACE,
                "records": {},
            },
            "STORE_RECORDS_INVALID",
        ),
    ],
)
def test_wrong_root_is_rejected_without_change(
    tmp_path: Path, envelope: dict[str, object], reason: str
) -> None:
    path = tmp_path / "personal-log.json"
    _write_json(path, envelope)
    before = _read(path)

    result = store.append_self_attested_submission(path, _submission())

    assert result.validation.status == REJECTED
    assert result.validation.reason == reason
    assert result.appended is False
    assert _read(path) == before


@pytest.mark.parametrize(
    "changes, reason",
    [
        ({"extra": "ledger-row"}, "STORE_RECORD_FIELDS_INVALID"),
        ({"namespace": "OTHER"}, "STORE_RECORD_NAMESPACE_INVALID"),
        ({"status": REJECTED}, "STORE_RECORD_STATUS_INVALID"),
        ({"status": "UNKNOWN"}, "STORE_RECORD_STATUS_INVALID"),
        ({"status": []}, "STORE_RECORD_STATUS_INVALID"),
        ({"actual_cash_flow_c": "1e1"}, "STORE_DECIMAL_INVALID"),
        ({"actual_cash_flow_c": 18.5}, "STORE_DECIMAL_INVALID"),
        ({"confirmed_at": "2026-07-22T10:00:00"}, "STORE_TIME_INVALID"),
    ],
)
def test_wrong_existing_record_fails_closed(
    tmp_path: Path, changes: dict[str, object], reason: str
) -> None:
    path = tmp_path / "personal-log.json"
    _write_json(path, _valid_envelope(_stored_record(**changes)))
    before = _read(path)

    result = store.append_self_attested_submission(
        path, _submission(event_id="event-2")
    )

    assert result.validation.status == REJECTED
    assert result.validation.reason == reason
    assert result.appended is False
    assert _read(path) == before


def test_duplicate_existing_event_is_rejected_without_change(tmp_path: Path) -> None:
    path = tmp_path / "personal-log.json"
    _write_json(path, _valid_envelope(_stored_record(), _stored_record()))
    before = _read(path)

    result = store.append_self_attested_submission(
        path, _submission(event_id="event-2")
    )

    assert result.validation.status == REJECTED
    assert result.validation.reason == "STORE_EVENT_ID_CONFLICT"
    assert result.appended is False
    assert _read(path) == before


def test_duplicate_existing_receipt_is_rejected_without_change(tmp_path: Path) -> None:
    path = tmp_path / "personal-log.json"
    _write_json(
        path,
        _valid_envelope(
            _stored_record(),
            _stored_record(event_id="event-2"),
        ),
    )
    before = _read(path)

    result = store.append_self_attested_submission(
        path, _submission(event_id="event-3")
    )

    assert result.validation.status == REJECTED
    assert result.validation.reason == "STORE_RECEIPT_REFERENCE_CONFLICT"
    assert result.appended is False
    assert _read(path) == before


def test_csv_or_ledger_like_records_are_not_history(tmp_path: Path) -> None:
    path = tmp_path / "personal-log.json"
    _write_json(
        path,
        {
            "format_id": store.FORMAT_ID,
            "format_version": 1,
            "namespace": NAMESPACE,
            "records": [{"ledger_id": "row-1", "csv_row": "1,2,3"}],
        },
    )
    before = _read(path)

    result = store.append_self_attested_submission(path, _submission())

    assert result.validation.status == REJECTED
    assert result.validation.reason == "STORE_RECORD_FIELDS_INVALID"
    assert result.appended is False
    assert _read(path) == before


def test_existing_lock_returns_store_locked_and_preserves_file(tmp_path: Path) -> None:
    path = tmp_path / "personal-log.json"
    store.append_self_attested_submission(path, _submission())
    before = _read(path)
    lock_path = Path(f"{path}.lock")
    lock_path.mkdir()

    result = store.append_self_attested_submission(
        path, _submission(event_id="event-2")
    )

    assert result.validation.status == REJECTED
    assert result.validation.reason == "STORE_LOCKED"
    assert result.appended is False
    assert _read(path) == before
    assert lock_path.is_dir()


@pytest.mark.parametrize(
    "path_kind",
    ["missing_parent", "directory", "symlink"],
)
def test_invalid_path_has_zero_writes(tmp_path: Path, path_kind: str) -> None:
    if path_kind == "missing_parent":
        path = tmp_path / "missing" / "personal-log.json"
        before_paths = set(tmp_path.rglob("*"))
    elif path_kind == "directory":
        path = tmp_path / "personal-log.json"
        path.mkdir()
        before_paths = set(tmp_path.rglob("*"))
    else:
        target = tmp_path / "target.json"
        target.write_text("target", encoding="utf-8")
        path = tmp_path / "personal-log.json"
        try:
            path.symlink_to(target)
        except (OSError, NotImplementedError):
            pytest.skip("symlink creation is unavailable")
        before_paths = set(tmp_path.rglob("*"))

    result = store.append_self_attested_submission(path, _submission())

    assert result.validation.status == REJECTED
    assert result.validation.reason.startswith("STORE_")
    assert result.appended is False
    assert set(tmp_path.rglob("*")) == before_paths


@pytest.mark.parametrize("invalid_path", [None, "", b"bytes-path", object()])
def test_empty_or_invalid_path_has_zero_writes(
    tmp_path: Path, invalid_path: object
) -> None:
    before_paths = set(tmp_path.rglob("*"))

    result = store.append_self_attested_submission(invalid_path, _submission())

    assert result.validation.status == REJECTED
    assert result.validation.reason == "STORE_PATH_INVALID"
    assert result.appended is False
    assert set(tmp_path.rglob("*")) == before_paths


def test_invalid_submission_does_not_create_new_store(tmp_path: Path) -> None:
    path = tmp_path / "personal-log.json"
    invalid = _submission(actual_cash_flow_c=18.5)

    result = store.append_self_attested_submission(path, invalid)

    assert result.validation.status == REJECTED
    assert result.validation.reason == "STORE_SUBMISSION_INVALID"
    assert result.appended is False
    assert not path.exists()
    assert not Path(f"{path}.lock").exists()


def test_write_failure_cleans_temp_and_lock_and_preserves_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "personal-log.json"
    store.append_self_attested_submission(path, _submission())
    before = _read(path)

    def fail_replace(source: str, destination: str) -> None:
        raise OSError("simulated replace failure")

    monkeypatch.setattr(store.os, "replace", fail_replace)
    result = store.append_self_attested_submission(
        path, _submission(event_id="event-2", user_receipt_reference=None)
    )

    assert result.validation.status == REJECTED
    assert result.validation.reason == "STORE_WRITE_FAILED"
    assert result.appended is False
    assert _read(path) == before
    assert not Path(f"{path}.lock").exists()
    assert list(tmp_path.glob("*.tmp")) == []
    assert list(tmp_path.glob(".*.tmp")) == []


def test_store_module_imports_only_allowed_dependency_surfaces() -> None:
    isolated = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "import strategies.self_attested_personal_log_store as store; "
                "assert 'strategies.ledger' not in sys.modules; "
                "assert not ({'sqlite3','requests','urllib','subprocess','socket',"
                "'network','database','ledger','daily_strategy','Gate'} "
                "& set(store.__dict__)); "
                "assert store.append_self_attested_submission.__module__ == store.__name__"
            ),
        ],
        cwd=ROOT,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert isolated.returncode == 0, isolated.stderr
    imported = set(store.__dict__)
    assert not any(
        name in imported
        for name in (
            "sqlite3",
            "requests",
            "urllib",
            "subprocess",
            "socket",
            "network",
            "database",
            "ledger",
            "daily_strategy",
            "Gate",
        )
    )
    assert store.append_self_attested_submission.__module__ == store.__name__


def test_store_does_not_use_float_in_source() -> None:
    source = Path(store.__file__).read_text(encoding="utf-8")
    assert "float" not in source
    assert "mkdir" in source
    assert "fsync" in source
    assert "os.replace" in source
