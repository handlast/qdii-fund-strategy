"""Explicit command-line adapter for the self-attested personal log."""

from __future__ import annotations

import json
import sys
from decimal import Decimal, InvalidOperation

from strategies.self_attested_personal_log import (
    ALREADY_RECORDED,
    ALLOWED_STATUSES,
    CONSISTENCY_CHECKED,
    REJECTED,
    SELF_ATTESTED,
)
from strategies.self_attested_personal_log_store import (
    append_self_attested_submission,
)


SCHEMA = "PDS_USER_SELF_ATTESTED_PERSONAL_LOG_CLI_RESULT_V1"
NAMESPACE = "USER_SELF_ATTESTED_PERSONAL_LOG"
FACT_SOURCE = "USER_SELF_ATTESTED"
ASSURANCE = "PERSONAL_ATTESTATION_PLUS_LOGICAL_CONSISTENCY"
FINANCIAL_EFFECT = "NONE"

HELP_TEXT = (
    "Usage: python -m strategies.self_attested_personal_log_cli append [OPTIONS]\n"
    "Command: append\n"
    "\n"
    "Options:\n"
    "--store PATH\n"
    "--event-id VALUE\n"
    "--fund-code VALUE\n"
    "--confirmed-at VALUE\n"
    "--actual-cash-flow-c VALUE\n"
    "--user-attestation-statement VALUE\n"
    "--user-receipt-reference VALUE\n"
    "--balance-before VALUE\n"
    "--balance-after VALUE\n"
    "--help\n"
    "-h\n"
    "\n"
    "Input:\n"
    "All event values are explicit command arguments.\n"
    "No stdin, environment, configuration, or default path is used.\n"
    "\n"
    "Scope:\n"
    "A personal self-attested record is not transaction verification.\n"
    "It does not produce investment advice.\n"
    "It does not execute buys or sells.\n"
    "It does not change any Gate.\n"
)

_OPTION_TO_FIELD = {
    "--store": "store",
    "--event-id": "event_id",
    "--fund-code": "fund_code",
    "--confirmed-at": "confirmed_at",
    "--actual-cash-flow-c": "actual_cash_flow_c",
    "--user-attestation-statement": "user_attestation_statement",
    "--user-receipt-reference": "user_receipt_reference",
    "--balance-before": "balance_before",
    "--balance-after": "balance_after",
}
_REQUIRED_FIELDS = (
    "store",
    "event_id",
    "fund_code",
    "confirmed_at",
    "actual_cash_flow_c",
    "user_attestation_statement",
)
_HELP_INVOCATIONS = {
    ("--help",),
    ("-h",),
    ("append", "--help"),
    ("append", "-h"),
}
_MESSAGE_BY_STATUS = {
    "SELF_ATTESTED": "已保存你的个人自述记录；未核实真实交易，也未发生任何金融操作。",
    "CONSISTENCY_CHECKED": "已保存你的个人自述记录，所填金额关系计算一致；未核实真实交易，也未发生任何金融操作。",
    "ALREADY_RECORDED": "相同的个人自述记录已存在，本次未重复写入；未核实真实交易，也未发生任何金融操作。",
    "REJECTED": "未保存个人自述记录；请根据原因代码检查输入或本地存储，未发生任何金融操作。",
}
_EXPECTED_APPENDED_BY_STATUS = {
    SELF_ATTESTED: True,
    CONSISTENCY_CHECKED: True,
    ALREADY_RECORDED: False,
    REJECTED: False,
}
_INTERNAL_ERROR = "SELF_ATTESTED_PERSONAL_LOG_CLI_INTERNAL_ERROR\n"


class _ArgumentsInvalid(Exception):
    def __init__(self, missing_fields: tuple[str, ...] = ()) -> None:
        super().__init__()
        self.missing_fields = missing_fields


class _StorePathInvalid(Exception):
    """The explicit store path fails the CLI syntax contract."""


def _result(
    status: str,
    appended: bool,
    reasons: tuple[str, ...] | list[str],
    missing_fields: tuple[str, ...] | list[str],
) -> dict[str, object]:
    if status not in ALLOWED_STATUSES:
        raise ValueError("unexpected status")
    if not isinstance(appended, bool):
        raise ValueError("appended must be bool")
    if appended is not _EXPECTED_APPENDED_BY_STATUS[status]:
        raise ValueError("unexpected status/appended combination")
    return {
        "schema": SCHEMA,
        "namespace": NAMESPACE,
        "fact_source": FACT_SOURCE,
        "assurance": ASSURANCE,
        "status": status,
        "appended": appended,
        "external_verification": False,
        "financial_effect": FINANCIAL_EFFECT,
        "reasons": list(reasons),
        "missing_fields": list(missing_fields),
        "message_zh": _MESSAGE_BY_STATUS[status],
    }


def _write_stdout(value: str) -> None:
    encoded = value.encode("utf-8")
    stream = getattr(sys.stdout, "buffer", None)
    if stream is None:
        sys.stdout.write(value)
    else:
        stream.write(encoded)
        stream.flush()


def _write_stderr(value: str) -> None:
    encoded = value.encode("ascii")
    stream = getattr(sys.stderr, "buffer", None)
    if stream is None:
        sys.stderr.write(value)
    else:
        stream.write(encoded)
        stream.flush()


def _write_result(payload: dict[str, object]) -> None:
    _write_stdout(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")


def _write_rejection(reason: str, missing_fields: tuple[str, ...] = ()) -> int:
    _write_result(_result(REJECTED, False, (reason,), missing_fields))
    return 2


def _parse_arguments(argv: list[str]) -> dict[str, str]:
    if not argv or argv[0] != "append":
        raise _ArgumentsInvalid

    values: dict[str, str] = {}
    index = 1
    while index < len(argv):
        option = argv[index]
        field_name = _OPTION_TO_FIELD.get(option)
        if field_name is None:
            raise _ArgumentsInvalid
        if field_name in values:
            raise _ArgumentsInvalid
        if index + 1 >= len(argv):
            raise _ArgumentsInvalid
        value = argv[index + 1]
        if value in _OPTION_TO_FIELD or value in {"--help", "-h"}:
            raise _ArgumentsInvalid
        values[field_name] = value
        index += 2

    missing = tuple(field for field in _REQUIRED_FIELDS if field not in values)
    if missing:
        raise _ArgumentsInvalid(missing)
    return values


def _validate_store_syntax(store_path: object) -> bool:
    if not isinstance(store_path, str) or not store_path:
        return False
    if len(store_path) < 3:
        return False
    drive_letter, drive_colon, root_separator = store_path[:3]
    if not (
        ("A" <= drive_letter <= "Z" or "a" <= drive_letter <= "z")
        and drive_colon == ":"
        and root_separator in "\\/"
    ):
        return False
    remainder = store_path[3:]
    if ":" in remainder:
        return False
    components = remainder.replace("\\", "/").split("/")
    if not components or any(component in {"", ".", ".."} for component in components):
        return False
    return components[-1].lower() == "self_attested_personal_log.json"


def _decimal_argument(raw_value: str) -> Decimal:
    try:
        return Decimal(raw_value)
    except (InvalidOperation, OverflowError, ValueError):
        raise _ArgumentsInvalid from None


def _build_submission(values: dict[str, str]) -> tuple[str, dict[str, object]]:
    store_path = values["store"]
    if not _validate_store_syntax(store_path):
        raise _StorePathInvalid

    submission: dict[str, object] = {
        "event_id": values["event_id"],
        "fund_code": values["fund_code"],
        "confirmed_at": values["confirmed_at"],
        "actual_cash_flow_c": _decimal_argument(values["actual_cash_flow_c"]),
    }
    if "user_receipt_reference" in values:
        submission["user_receipt_reference"] = values["user_receipt_reference"]
    if "balance_before" in values:
        submission["balance_before"] = _decimal_argument(values["balance_before"])
    if "balance_after" in values:
        submission["balance_after"] = _decimal_argument(values["balance_after"])
    submission["user_attestation_statement"] = values[
        "user_attestation_statement"
    ]
    return store_path, submission


def _exit_for_store_reason(reason: str) -> int:
    if reason == "STORE_SUBMISSION_INVALID":
        return 2
    return 3


def _append(values: dict[str, str]) -> int:
    store_path, submission = _build_submission(values)
    append_result = append_self_attested_submission(store_path, submission)
    validation = append_result.validation
    status = validation.status
    if status not in ALLOWED_STATUSES:
        raise ValueError("unexpected status")
    if not isinstance(append_result.appended, bool):
        raise ValueError("unexpected appended value")
    if append_result.appended is not _EXPECTED_APPENDED_BY_STATUS[status]:
        raise ValueError("unexpected status/appended combination")

    if status == REJECTED:
        reasons = tuple(validation.reasons)
        if not reasons:
            if validation.reason is None:
                raise ValueError("rejected result has no reason")
            reasons = (validation.reason,)
        _write_result(
            _result(
                REJECTED,
                False,
                reasons,
                tuple(validation.missing_fields),
            )
        )
        return _exit_for_store_reason(reasons[0])

    _write_result(_result(status, append_result.appended, (), ()))
    return 0


def _run(argv: list[str]) -> int:
    invocation = tuple(argv)
    if invocation in _HELP_INVOCATIONS:
        _write_stdout(HELP_TEXT)
        return 0

    if not argv or argv[0] != "append":
        return _write_rejection("CLI_ARGUMENTS_INVALID")

    try:
        values = _parse_arguments(argv)
    except _ArgumentsInvalid as error:
        return _write_rejection("CLI_ARGUMENTS_INVALID", error.missing_fields)

    try:
        return _append(values)
    except _ArgumentsInvalid:
        return _write_rejection("CLI_ARGUMENTS_INVALID")
    except _StorePathInvalid:
        return _write_rejection("CLI_STORE_PATH_INVALID")


def main(argv: list[str] | None = None) -> int:
    try:
        arguments = list(sys.argv[1:] if argv is None else argv)
        return _run(arguments)
    except Exception:
        _write_stderr(_INTERNAL_ERROR)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
