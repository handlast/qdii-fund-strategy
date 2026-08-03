from __future__ import annotations

import json
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from decimal import Decimal

import pytest

import strategies.self_attested_personal_log_cli as cli
import strategies.self_attested_personal_log_store as store


ROOT = Path(__file__).resolve().parents[1]
MODULE = "strategies.self_attested_personal_log_cli"
STORE_FILENAME = "self_attested_personal_log.json"
RESULT_FIELDS = [
    "schema",
    "namespace",
    "fact_source",
    "assurance",
    "status",
    "appended",
    "external_verification",
    "financial_effect",
    "reasons",
    "missing_fields",
    "message_zh",
]
EXPECTED_MESSAGES = {
    "SELF_ATTESTED": "\u5df2\u4fdd\u5b58\u4f60\u7684\u4e2a\u4eba\u81ea\u8ff0\u8bb0\u5f55\uff1b\u672a\u6838\u5b9e\u771f\u5b9e\u4ea4\u6613\uff0c\u4e5f\u672a\u53d1\u751f\u4efb\u4f55\u91d1\u878d\u64cd\u4f5c\u3002",
    "CONSISTENCY_CHECKED": "\u5df2\u4fdd\u5b58\u4f60\u7684\u4e2a\u4eba\u81ea\u8ff0\u8bb0\u5f55\uff0c\u6240\u586b\u91d1\u989d\u5173\u7cfb\u8ba1\u7b97\u4e00\u81f4\uff1b\u672a\u6838\u5b9e\u771f\u5b9e\u4ea4\u6613\uff0c\u4e5f\u672a\u53d1\u751f\u4efb\u4f55\u91d1\u878d\u64cd\u4f5c\u3002",
    "ALREADY_RECORDED": "\u76f8\u540c\u7684\u4e2a\u4eba\u81ea\u8ff0\u8bb0\u5f55\u5df2\u5b58\u5728\uff0c\u672c\u6b21\u672a\u91cd\u590d\u5199\u5165\uff1b\u672a\u6838\u5b9e\u771f\u5b9e\u4ea4\u6613\uff0c\u4e5f\u672a\u53d1\u751f\u4efb\u4f55\u91d1\u878d\u64cd\u4f5c\u3002",
    "REJECTED": "\u672a\u4fdd\u5b58\u4e2a\u4eba\u81ea\u8ff0\u8bb0\u5f55\uff1b\u8bf7\u6839\u636e\u539f\u56e0\u4ee3\u7801\u68c0\u67e5\u8f93\u5165\u6216\u672c\u5730\u5b58\u50a8\uff0c\u672a\u53d1\u751f\u4efb\u4f55\u91d1\u878d\u64cd\u4f5c\u3002",
}
_FROZEN_RESULT_BYTES = {
    "SELF_ATTESTED": (
        b'{"schema":"PDS_USER_SELF_ATTESTED_PERSONAL_LOG_CLI_RESULT_V1","namespace":"USER_SELF_ATTESTED_PERSONAL_LOG","fact_source":"USER_SELF_ATTESTED","assurance":"PERSONAL_ATTESTATION_PLUS_LOGICAL_CONSISTENCY","status":"SELF_ATTESTED","appended":true,"external_verification":false,"financial_effect":"NONE","reasons":[],"missing_fields":[],"message_zh":"'
        b'\xe5\xb7\xb2\xe4\xbf\x9d\xe5\xad\x98\xe4\xbd\xa0\xe7\x9a\x84\xe4\xb8\xaa\xe4\xba\xba\xe8\x87\xaa\xe8\xbf\xb0\xe8\xae\xb0\xe5\xbd\x95\xef\xbc\x9b\xe6\x9c\xaa\xe6\xa0\xb8\xe5\xae\x9e\xe7\x9c\x9f\xe5\xae\x9e\xe4\xba\xa4\xe6\x98\x93\xef\xbc\x8c\xe4\xb9\x9f\xe6\x9c\xaa\xe5\x8f\x91\xe7\x94\x9f\xe4\xbb\xbb\xe4\xbd\x95\xe9\x87\x91\xe8\x9e\x8d\xe6\x93\x8d\xe4\xbd\x9c\xe3\x80\x82"}\n'
    ),
    "CONSISTENCY_CHECKED": (
        b'{"schema":"PDS_USER_SELF_ATTESTED_PERSONAL_LOG_CLI_RESULT_V1","namespace":"USER_SELF_ATTESTED_PERSONAL_LOG","fact_source":"USER_SELF_ATTESTED","assurance":"PERSONAL_ATTESTATION_PLUS_LOGICAL_CONSISTENCY","status":"CONSISTENCY_CHECKED","appended":true,"external_verification":false,"financial_effect":"NONE","reasons":[],"missing_fields":[],"message_zh":"'
        b'\xe5\xb7\xb2\xe4\xbf\x9d\xe5\xad\x98\xe4\xbd\xa0\xe7\x9a\x84\xe4\xb8\xaa\xe4\xba\xba\xe8\x87\xaa\xe8\xbf\xb0\xe8\xae\xb0\xe5\xbd\x95\xef\xbc\x8c\xe6\x89\x80\xe5\xa1\xab\xe9\x87\x91\xe9\xa2\x9d\xe5\x85\xb3\xe7\xb3\xbb\xe8\xae\xa1\xe7\xae\x97\xe4\xb8\x80\xe8\x87\xb4\xef\xbc\x9b\xe6\x9c\xaa\xe6\xa0\xb8\xe5\xae\x9e\xe7\x9c\x9f\xe5\xae\x9e\xe4\xba\xa4\xe6\x98\x93\xef\xbc\x8c\xe4\xb9\x9f\xe6\x9c\xaa\xe5\x8f\x91\xe7\x94\x9f\xe4\xbb\xbb\xe4\xbd\x95\xe9\x87\x91\xe8\x9e\x8d\xe6\x93\x8d\xe4\xbd\x9c\xe3\x80\x82"}\n'
    ),
    "ALREADY_RECORDED": (
        b'{"schema":"PDS_USER_SELF_ATTESTED_PERSONAL_LOG_CLI_RESULT_V1","namespace":"USER_SELF_ATTESTED_PERSONAL_LOG","fact_source":"USER_SELF_ATTESTED","assurance":"PERSONAL_ATTESTATION_PLUS_LOGICAL_CONSISTENCY","status":"ALREADY_RECORDED","appended":false,"external_verification":false,"financial_effect":"NONE","reasons":[],"missing_fields":[],"message_zh":"'
        b'\xe7\x9b\xb8\xe5\x90\x8c\xe7\x9a\x84\xe4\xb8\xaa\xe4\xba\xba\xe8\x87\xaa\xe8\xbf\xb0\xe8\xae\xb0\xe5\xbd\x95\xe5\xb7\xb2\xe5\xad\x98\xe5\x9c\xa8\xef\xbc\x8c\xe6\x9c\xac\xe6\xac\xa1\xe6\x9c\xaa\xe9\x87\x8d\xe5\xa4\x8d\xe5\x86\x99\xe5\x85\xa5\xef\xbc\x9b\xe6\x9c\xaa\xe6\xa0\xb8\xe5\xae\x9e\xe7\x9c\x9f\xe5\xae\x9e\xe4\xba\xa4\xe6\x98\x93\xef\xbc\x8c\xe4\xb9\x9f\xe6\x9c\xaa\xe5\x8f\x91\xe7\x94\x9f\xe4\xbb\xbb\xe4\xbd\x95\xe9\x87\x91\xe8\x9e\x8d\xe6\x93\x8d\xe4\xbd\x9c\xe3\x80\x82"}\n'
    ),
    "REJECTED": (
        b'{"schema":"PDS_USER_SELF_ATTESTED_PERSONAL_LOG_CLI_RESULT_V1","namespace":"USER_SELF_ATTESTED_PERSONAL_LOG","fact_source":"USER_SELF_ATTESTED","assurance":"PERSONAL_ATTESTATION_PLUS_LOGICAL_CONSISTENCY","status":"REJECTED","appended":false,"external_verification":false,"financial_effect":"NONE","reasons":["CLI_ARGUMENTS_INVALID"],"missing_fields":["event_id"],"message_zh":"'
        b'\xe6\x9c\xaa\xe4\xbf\x9d\xe5\xad\x98\xe4\xb8\xaa\xe4\xba\xba\xe8\x87\xaa\xe8\xbf\xb0\xe8\xae\xb0\xe5\xbd\x95\xef\xbc\x9b\xe8\xaf\xb7\xe6\xa0\xb9\xe6\x8d\xae\xe5\x8e\x9f\xe5\x9b\xa0\xe4\xbb\xa3\xe7\xa0\x81\xe6\xa3\x80\xe6\x9f\xa5\xe8\xbe\x93\xe5\x85\xa5\xe6\x88\x96\xe6\x9c\xac\xe5\x9c\xb0\xe5\xad\x98\xe5\x82\xa8\xef\xbc\x8c\xe6\x9c\xaa\xe5\x8f\x91\xe7\x94\x9f\xe4\xbb\xbb\xe4\xbd\x95\xe9\x87\x91\xe8\x9e\x8d\xe6\x93\x8d\xe4\xbd\x9c\xe3\x80\x82"}\n'
    ),
}


def _store_path(tmp_path: Path) -> Path:
    return tmp_path / STORE_FILENAME


def _args(path: object, **changes: str) -> list[str]:
    values = {
        "store": str(path),
        "event_id": "event-1",
        "fund_code": "999999",
        "confirmed_at": "2026-07-22T10:00:00+08:00",
        "actual_cash_flow_c": "18.50",
        "user_attestation_statement": "I attest this is my personal log entry.",
    }
    values.update(changes)
    options = [
        ("--store", "store"),
        ("--event-id", "event_id"),
        ("--fund-code", "fund_code"),
        ("--confirmed-at", "confirmed_at"),
        ("--actual-cash-flow-c", "actual_cash_flow_c"),
        ("--user-attestation-statement", "user_attestation_statement"),
    ]
    optional = [
        ("--user-receipt-reference", "user_receipt_reference"),
        ("--balance-before", "balance_before"),
        ("--balance-after", "balance_after"),
    ]
    result = ["append"]
    for option, key in options + optional:
        if key in values:
            result.extend((option, values[key]))
    return result


def _without_option(arguments: list[str], option: str) -> list[str]:
    index = arguments.index(option)
    return arguments[:index] + arguments[index + 2 :]


def _run(arguments: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-B", "-m", MODULE, *arguments],
        cwd=ROOT,
        capture_output=True,
        check=False,
        **kwargs,
    )


def _snapshot_tree(relative_root: str) -> dict[str, object]:
    root = ROOT / relative_root
    fingerprint = hashlib.sha256()
    database_sha256: dict[str, str] = {}
    file_count = 0
    total_bytes = 0
    for directory, directories, filenames in os.walk(root):
        directories.sort()
        filenames.sort()
        for filename in filenames:
            path = Path(directory) / filename
            file_digest = hashlib.sha256()
            file_size = 0
            with path.open("rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    file_size += len(chunk)
                    file_digest.update(chunk)

            relative_path = path.relative_to(ROOT).as_posix()
            relative_bytes = relative_path.encode("utf-8")
            fingerprint.update(len(relative_bytes).to_bytes(8, "big"))
            fingerprint.update(relative_bytes)
            fingerprint.update(file_size.to_bytes(8, "big"))
            fingerprint.update(file_digest.digest())
            file_count += 1
            total_bytes += file_size
            if relative_path in {"data/positions.db", "data/trading.db"}:
                database_sha256[relative_path] = file_digest.hexdigest()

    return {
        "file_count": file_count,
        "total_bytes": total_bytes,
        "fingerprint": fingerprint.hexdigest(),
        "database_sha256": database_sha256,
    }


def _snapshot_scope() -> dict[str, dict[str, object]]:
    return {name: _snapshot_tree(name) for name in ("data", "results")}


def _payload(result: subprocess.CompletedProcess[bytes]) -> dict[str, object]:
    assert result.stderr == b""
    assert b"\r" not in result.stdout
    assert result.stdout.endswith(b"\n")
    assert result.stdout.count(b"\n") == 1
    value = json.loads(result.stdout.decode("utf-8"))
    assert list(value) == RESULT_FIELDS
    return value


def _assert_result(
    result: subprocess.CompletedProcess[bytes],
    *,
    code: int,
    status: str,
    appended: bool,
    reasons: list[str],
    missing_fields: list[str] | None = None,
) -> dict[str, object]:
    assert result.returncode == code
    value = _payload(result)
    assert value == {
        "schema": "PDS_USER_SELF_ATTESTED_PERSONAL_LOG_CLI_RESULT_V1",
        "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
        "fact_source": "USER_SELF_ATTESTED",
        "assurance": "PERSONAL_ATTESTATION_PLUS_LOGICAL_CONSISTENCY",
        "status": status,
        "appended": appended,
        "external_verification": False,
        "financial_effect": "NONE",
        "reasons": reasons,
        "missing_fields": missing_fields or [],
        "message_zh": EXPECTED_MESSAGES[status],
    }
    assert isinstance(value["appended"], bool)
    assert isinstance(value["reasons"], list)
    assert isinstance(value["missing_fields"], list)
    return value


def test_help_text_is_the_frozen_byte_sequence() -> None:
    assert len(cli.HELP_TEXT.encode("utf-8")) == 615
    assert cli.HELP_TEXT.count("\n") == 25
    assert cli.HELP_TEXT.endswith("\n")
    assert "\r" not in cli.HELP_TEXT
    assert not cli.HELP_TEXT.startswith("\ufeff")


@pytest.mark.parametrize(
    "arguments",
    [
        ["--help"],
        ["-h"],
        ["append", "--help"],
        ["append", "-h"],
    ],
)
def test_four_help_invocations_are_identical_and_have_no_json(
    arguments: list[str],
) -> None:
    result = _run(arguments)
    assert result.returncode == 0
    assert result.stdout == cli.HELP_TEXT.encode("utf-8")
    assert result.stdout.count(b"\n") == 25
    assert result.stdout.endswith(b"\n")
    assert b"{" not in result.stdout
    assert result.stderr == b""


def test_help_has_no_file_side_effect_and_help_mixing_is_rejected(
    tmp_path: Path,
) -> None:
    target = _store_path(tmp_path)
    before = set(tmp_path.iterdir())
    for arguments in (
        ["--help", "--store", str(target)],
        ["append", "help"],
        ["help"],
        ["append", "--help", "--event-id", "event-1"],
    ):
        result = _run(arguments)
        _assert_result(
            result,
            code=2,
            status="REJECTED",
            appended=False,
            reasons=["CLI_ARGUMENTS_INVALID"],
        )
    assert set(tmp_path.iterdir()) == before


def test_minimal_append_persists_null_optional_values(tmp_path: Path) -> None:
    path = _store_path(tmp_path)
    result = _run(_args(path))
    _assert_result(
        result,
        code=0,
        status="SELF_ATTESTED",
        appended=True,
        reasons=[],
    )
    record = json.loads(path.read_text(encoding="utf-8"))["records"][0]
    assert record["user_receipt_reference"] is None
    assert record["balance_before"] is None
    assert record["balance_after"] is None


def test_complete_append_is_consistency_checked(tmp_path: Path) -> None:
    path = _store_path(tmp_path)
    result = _run(
        _args(
            path,
            user_receipt_reference="receipt-1",
            balance_before="100.00",
            balance_after="81.50",
        )
    )
    _assert_result(
        result,
        code=0,
        status="CONSISTENCY_CHECKED",
        appended=True,
        reasons=[],
    )
    record = json.loads(path.read_text(encoding="utf-8"))["records"][0]
    assert record["user_receipt_reference"] == "receipt-1"
    assert record["balance_before"] == "100.00"
    assert record["balance_after"] == "81.50"


def test_exact_replay_is_already_recorded_and_bytes_remain_unchanged(
    tmp_path: Path,
) -> None:
    path = _store_path(tmp_path)
    first = _run(_args(path))
    before = path.read_bytes()
    replay = _run(_args(path))
    _assert_result(
        first,
        code=0,
        status="SELF_ATTESTED",
        appended=True,
        reasons=[],
    )
    _assert_result(
        replay,
        code=0,
        status="ALREADY_RECORDED",
        appended=False,
        reasons=[],
    )
    assert path.read_bytes() == before


def test_normal_result_statuses_match_independent_frozen_utf8_bytes(
    tmp_path: Path,
) -> None:
    consistency_parent = tmp_path / "consistency"
    consistency_parent.mkdir()
    rejected_parent = tmp_path / "rejected"
    rejected_parent.mkdir()

    self_attested_path = _store_path(tmp_path)
    consistency_path = _store_path(consistency_parent)
    rejected_path = _store_path(rejected_parent)
    cases = [
        (
            "SELF_ATTESTED",
            _run(_args(self_attested_path)),
            0,
            True,
            [],
            [],
        ),
        (
            "CONSISTENCY_CHECKED",
            _run(
                _args(
                    consistency_path,
                    user_receipt_reference="receipt-1",
                    balance_before="100.00",
                    balance_after="81.50",
                )
            ),
            0,
            True,
            [],
            [],
        ),
        (
            "ALREADY_RECORDED",
            _run(_args(self_attested_path)),
            0,
            False,
            [],
            [],
        ),
        (
            "REJECTED",
            _run(_without_option(_args(rejected_path), "--event-id")),
            2,
            False,
            ["CLI_ARGUMENTS_INVALID"],
            ["event_id"],
        ),
    ]
    for status, result, code, appended, reasons, missing_fields in cases:
        assert result.stdout == _FROZEN_RESULT_BYTES[status]
        _assert_result(
            result,
            code=code,
            status=status,
            appended=appended,
            reasons=reasons,
            missing_fields=missing_fields,
        )


@pytest.mark.parametrize(
    ("option", "field"),
    [
        ("--store", "store"),
        ("--event-id", "event_id"),
        ("--fund-code", "fund_code"),
        ("--confirmed-at", "confirmed_at"),
        ("--actual-cash-flow-c", "actual_cash_flow_c"),
        ("--user-attestation-statement", "user_attestation_statement"),
    ],
)
def test_missing_required_option_reports_only_that_field(
    tmp_path: Path,
    option: str,
    field: str,
) -> None:
    path = _store_path(tmp_path)
    result = _run(_without_option(_args(path), option))
    _assert_result(
        result,
        code=2,
        status="REJECTED",
        appended=False,
        reasons=["CLI_ARGUMENTS_INVALID"],
        missing_fields=[field],
    )
    assert not path.exists()


def test_missing_append_reports_parser_rejection() -> None:
    result = _run([])
    _assert_result(
        result,
        code=2,
        status="REJECTED",
        appended=False,
        reasons=["CLI_ARGUMENTS_INVALID"],
    )


@pytest.mark.parametrize(
    "arguments",
    [
        ["append", "--store"],
        ["append", "--event-id"],
        ["append", "--fund-code"],
        ["append", "--confirmed-at"],
        ["append", "--actual-cash-flow-c"],
        ["append", "--user-attestation-statement"],
        ["append", "--balance-before"],
        ["append", "--balance-after"],
    ],
)
def test_option_without_value_is_parser_rejection(
    arguments: list[str],
) -> None:
    result = _run(arguments)
    _assert_result(
        result,
        code=2,
        status="REJECTED",
        appended=False,
        reasons=["CLI_ARGUMENTS_INVALID"],
    )


@pytest.mark.parametrize(
    "extra",
    [
        ["--unknown", "value"],
        ["--sto", "value"],
        ["extra-positional"],
    ],
)
def test_unknown_abbreviated_and_positional_input_is_rejected(
    tmp_path: Path,
    extra: list[str],
) -> None:
    path = _store_path(tmp_path)
    result = _run(_args(path) + extra)
    _assert_result(
        result,
        code=2,
        status="REJECTED",
        appended=False,
        reasons=["CLI_ARGUMENTS_INVALID"],
    )
    assert not path.exists()


def test_repeated_option_never_overwrites_the_first_value(tmp_path: Path) -> None:
    path = _store_path(tmp_path)
    result = _run(_args(path) + ["--event-id", "second-event"])
    _assert_result(
        result,
        code=2,
        status="REJECTED",
        appended=False,
        reasons=["CLI_ARGUMENTS_INVALID"],
    )
    assert not path.exists()


@pytest.mark.parametrize(
    ("field", "raw", "missing"),
    [
        ("event_id", "", ["event_id"]),
        ("event_id", " \t", ["event_id"]),
        ("fund_code", "", ["fund_code"]),
        ("fund_code", "  ", ["fund_code"]),
        ("confirmed_at", "", []),
        ("confirmed_at", " \t", []),
        ("user_attestation_statement", "", ["user_attestation_statement"]),
        ("user_attestation_statement", " \t", ["user_attestation_statement"]),
    ],
)
def test_required_text_is_present_raw_and_04b_04c_decide_empty_semantics(
    tmp_path: Path,
    field: str,
    raw: str,
    missing: list[str],
) -> None:
    option = {
        "event_id": "--event-id",
        "fund_code": "--fund-code",
        "confirmed_at": "--confirmed-at",
        "user_attestation_statement": "--user-attestation-statement",
    }[field]
    result = _run(_args(_store_path(tmp_path), **{field: raw}))
    value = _assert_result(
        result,
        code=2,
        status="REJECTED",
        appended=False,
        reasons=["STORE_SUBMISSION_INVALID"],
        missing_fields=missing,
    )
    assert option.encode() not in result.stdout
    if raw:
        assert raw.encode() not in result.stdout
    assert value["missing_fields"] == missing


def test_empty_receipt_is_present_and_normalizes_only_inside_04b_04c(
    tmp_path: Path,
) -> None:
    path = _store_path(tmp_path)
    result = _run(_args(path, user_receipt_reference=""))
    _assert_result(
        result,
        code=0,
        status="SELF_ATTESTED",
        appended=True,
        reasons=[],
    )
    assert json.loads(path.read_text(encoding="utf-8"))["records"][0][
        "user_receipt_reference"
    ] is None


@pytest.mark.parametrize(
    ("field", "missing"),
    [("balance_before", ["balance_after"]), ("balance_after", ["balance_before"])],
)
def test_single_balance_is_passed_to_04c_and_rejected_without_backfill(
    tmp_path: Path,
    field: str,
    missing: list[str],
) -> None:
    result = _run(_args(_store_path(tmp_path), **{field: "100.00"}))
    _assert_result(
        result,
        code=2,
        status="REJECTED",
        appended=False,
        reasons=["STORE_SUBMISSION_INVALID"],
        missing_fields=missing,
    )


def test_balance_mismatch_is_store_submission_invalid_without_a_record(
    tmp_path: Path,
) -> None:
    path = _store_path(tmp_path)
    result = _run(
        _args(path, balance_before="100.00", balance_after="81.49")
    )
    _assert_result(
        result,
        code=2,
        status="REJECTED",
        appended=False,
        reasons=["STORE_SUBMISSION_INVALID"],
    )
    assert not path.exists()


def test_unconstructible_decimal_is_cli_rejection_without_store_call(
    tmp_path: Path,
) -> None:
    result = _run(_args(_store_path(tmp_path), actual_cash_flow_c="not-a-decimal"))
    _assert_result(
        result,
        code=2,
        status="REJECTED",
        appended=False,
        reasons=["CLI_ARGUMENTS_INVALID"],
    )


def test_stdin_environment_configuration_and_default_path_do_not_supply_values(
    tmp_path: Path,
) -> None:
    env = os.environ.copy()
    env.update(
        {
            "SELF_ATTESTED_PERSONAL_LOG_STORE": str(_store_path(tmp_path)),
            "EVENT_ID": "environment-event",
        }
    )
    result = _run(
        ["append", "--event-id", "event-1"],
        input=b"--store\nfrom-stdin\n",
        env=env,
    )
    _assert_result(
        result,
        code=2,
        status="REJECTED",
        appended=False,
        reasons=["CLI_ARGUMENTS_INVALID"],
        missing_fields=[
            "store",
            "fund_code",
            "confirmed_at",
            "actual_cash_flow_c",
            "user_attestation_statement",
        ],
    )
    assert not _store_path(tmp_path).exists()


def test_submission_mapping_preserves_presence_and_raw_boundaries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[object, dict[str, object]]] = []

    def fake_append(path: object, submission: object) -> object:
        assert isinstance(submission, dict)
        calls.append((path, submission))
        validation = SimpleNamespace(
            status="SELF_ATTESTED",
            reason=None,
            reasons=(),
            missing_fields=(),
        )
        return SimpleNamespace(validation=validation, appended=True)

    monkeypatch.setattr(cli, "append_self_attested_submission", fake_append)
    path = "d:/personal/SELF_ATTESTED_PERSONAL_LOG.JSON"
    assert cli.main(
        _args(
            path,
            event_id=" event-1 ",
            confirmed_at="2026-07-22T10:00:00+08:00 ",
            actual_cash_flow_c="1E+2",
            user_attestation_statement=" statement ",
        )
    ) == 0
    assert cli.main(_args(path, user_receipt_reference="")) == 0
    assert cli.main(_args(path, balance_before="100.00")) == 0
    assert cli.main(_args(path, balance_before="100.00", balance_after="81.50")) == 0

    first_path, first = calls[0]
    assert first_path == path
    assert list(first) == [
        "event_id",
        "fund_code",
        "confirmed_at",
        "actual_cash_flow_c",
        "user_attestation_statement",
    ]
    assert first["event_id"] == " event-1 "
    assert first["confirmed_at"] == "2026-07-22T10:00:00+08:00 "
    assert first["actual_cash_flow_c"] == Decimal("1E+2")
    assert not isinstance(first["actual_cash_flow_c"], float)
    assert first["user_attestation_statement"] == " statement "
    assert "user_receipt_reference" not in first
    assert "balance_before" not in first
    assert "balance_after" not in first

    assert "user_receipt_reference" in calls[1][1]
    assert calls[1][1]["user_receipt_reference"] == ""
    assert set(calls[2][1]) == {
        "event_id",
        "fund_code",
        "confirmed_at",
        "actual_cash_flow_c",
        "balance_before",
        "user_attestation_statement",
    }
    assert set(calls[3][1]) >= {"balance_before", "balance_after"}
    assert calls[3][1]["balance_before"] == Decimal("100.00")
    assert calls[3][1]["balance_after"] == Decimal("81.50")


@pytest.mark.parametrize(
    ("status", "appended", "expected_code"),
    [
        ("SELF_ATTESTED", True, 0),
        ("CONSISTENCY_CHECKED", True, 0),
        ("ALREADY_RECORDED", False, 0),
        ("REJECTED", False, 3),
        ("ALREADY_RECORDED", True, 1),
        ("SELF_ATTESTED", False, 1),
        ("CONSISTENCY_CHECKED", False, 1),
        ("REJECTED", True, 1),
    ],
)
def test_04c_status_appended_combinations_are_closed(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status: str,
    appended: bool,
    expected_code: int,
) -> None:
    reason = "STORE_UNKNOWN_FUTURE" if status == "REJECTED" else None

    def fake_append(path: object, submission: object) -> object:
        del path, submission
        validation = SimpleNamespace(
            status=status,
            reason=reason,
            reasons=() if reason is None else (reason,),
            missing_fields=(),
        )
        return SimpleNamespace(validation=validation, appended=appended)

    monkeypatch.setattr(cli, "append_self_attested_submission", fake_append)
    assert cli.main(_args("d:/personal/SELF_ATTESTED_PERSONAL_LOG.JSON")) == expected_code
    output = capsys.readouterr()
    if expected_code == 1:
        assert output.out == ""
        assert output.err == "SELF_ATTESTED_PERSONAL_LOG_CLI_INTERNAL_ERROR\n"
        return

    assert output.err == ""
    value = json.loads(output.out)
    assert list(value) == RESULT_FIELDS
    assert value["status"] == status
    assert value["appended"] is appended


@pytest.mark.parametrize(
    "path",
    [
        r"D:\personal\self_attested_personal_log.json",
        "d:/personal/SELF_ATTESTED_PERSONAL_LOG.JSON",
    ],
)
def test_windows_path_preflight_accepts_the_two_frozen_forms(path: str) -> None:
    assert cli._validate_store_syntax(path)


@pytest.mark.parametrize(
    "path",
    [
        "self_attested_personal_log.json",
        r".\self_attested_personal_log.json",
        r"D:\personal\..\self_attested_personal_log.json",
        r"\\server\share\self_attested_personal_log.json",
        r"\\?\D:\personal\self_attested_personal_log.json",
        r"\\.\D:\personal\self_attested_personal_log.json",
        r"D:\personal\file:stream",
        r"D:\personal\positions.db",
        r"D:\personal\self_attested_personal_log.json.",
        "D:\\personal\\self_attested_personal_log.json ",
        r"D:\personal\\self_attested_personal_log.json",
        r"D:\personal\.\self_attested_personal_log.json",
        r"D:personal\self_attested_personal_log.json",
    ],
)
def test_windows_path_preflight_rejects_all_frozen_invalid_forms(path: str) -> None:
    assert not cli._validate_store_syntax(path)


def test_invalid_path_preflight_does_not_call_store_or_create_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(*args: object, **kwargs: object) -> object:
        raise AssertionError("store must not be called")

    monkeypatch.setattr(cli, "append_self_attested_submission", fail)
    path = str(tmp_path / "wrong-name.json")
    result = cli.main(_args(path))
    assert result == 2
    output = capsys.readouterr()
    assert output.err == ""
    assert json.loads(output.out)["reasons"] == ["CLI_STORE_PATH_INVALID"]
    assert not (tmp_path / "wrong-name.json").exists()


def test_missing_parent_is_a_store_path_error_without_parent_creation(
    tmp_path: Path,
) -> None:
    parent = tmp_path / "missing-parent"
    path = parent / STORE_FILENAME
    result = _run(_args(path))
    _assert_result(
        result,
        code=3,
        status="REJECTED",
        appended=False,
        reasons=["STORE_PATH_INVALID"],
    )
    assert not parent.exists()
    assert not Path(str(path) + ".lock").exists()


def test_parent_file_is_store_parent_error_and_remains_unchanged(tmp_path: Path) -> None:
    parent = tmp_path / "parent-file"
    parent.write_bytes(b"keep")
    path = parent / STORE_FILENAME
    result = _run(_args(path))
    _assert_result(
        result,
        code=3,
        status="REJECTED",
        appended=False,
        reasons=["STORE_PARENT_INVALID"],
    )
    assert parent.read_bytes() == b"keep"


def test_existing_symlink_is_delegated_to_store_when_platform_allows_it(
    tmp_path: Path,
) -> None:
    target = tmp_path / "target.json"
    target.write_text("target", encoding="utf-8")
    path = _store_path(tmp_path)
    try:
        path.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is unavailable")
    before = target.read_bytes()
    result = _run(_args(path))
    _assert_result(
        result,
        code=3,
        status="REJECTED",
        appended=False,
        reasons=["STORE_PATH_SYMLINK"],
    )
    assert target.read_bytes() == before


def test_original_path_string_reaches_public_store_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[object] = []

    def fake_append(path: object, submission: object) -> object:
        captured.append(path)
        validation = SimpleNamespace(
            status="SELF_ATTESTED",
            reason=None,
            reasons=(),
            missing_fields=(),
        )
        return SimpleNamespace(validation=validation, appended=True)

    monkeypatch.setattr(cli, "append_self_attested_submission", fake_append)
    original = "d:/personal/SELF_ATTESTED_PERSONAL_LOG.JSON"
    assert cli.main(_args(original)) == 0
    assert captured == [original]


def test_conflicts_both_use_exit_three_and_preserve_bytes(tmp_path: Path) -> None:
    path = _store_path(tmp_path)
    _run(_args(path, user_receipt_reference="receipt-1"))
    before = path.read_bytes()
    event_conflict = _run(
        _args(path, actual_cash_flow_c="19.00", user_receipt_reference="receipt-2")
    )
    _assert_result(
        event_conflict,
        code=3,
        status="REJECTED",
        appended=False,
        reasons=["STORE_EVENT_ID_CONFLICT"],
    )
    assert path.read_bytes() == before
    receipt_conflict = _run(
        _args(path, event_id="event-2", user_receipt_reference="receipt-1")
    )
    _assert_result(
        receipt_conflict,
        code=3,
        status="REJECTED",
        appended=False,
        reasons=["STORE_RECEIPT_REFERENCE_CONFLICT"],
    )
    assert path.read_bytes() == before


def _valid_store_record(event_id: str, receipt: str) -> dict[str, object]:
    return {
        "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
        "status": "SELF_ATTESTED",
        "event_id": event_id,
        "fund_code": "999999",
        "confirmed_at": "2026-07-22T10:00:00+08:00",
        "actual_cash_flow_c": "18.50",
        "user_receipt_reference": receipt,
        "balance_before": None,
        "balance_after": None,
        "user_attestation_statement": "I attest this is my personal log entry.",
    }


@pytest.mark.parametrize(
    ("records", "reason"),
    [
        (
            [
                _valid_store_record("event-1", "receipt-1"),
                _valid_store_record("event-1", "receipt-2"),
            ],
            "STORE_EVENT_ID_CONFLICT",
        ),
        (
            [
                _valid_store_record("event-1", "receipt-1"),
                _valid_store_record("event-2", "receipt-1"),
            ],
            "STORE_RECEIPT_REFERENCE_CONFLICT",
        ),
    ],
)
def test_corrupt_store_duplicate_conflicts_use_real_cli_and_preserve_bytes(
    tmp_path: Path,
    records: list[dict[str, object]],
    reason: str,
) -> None:
    path = _store_path(tmp_path)
    envelope = {
        "format_id": store.FORMAT_ID,
        "format_version": store.FORMAT_VERSION,
        "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
        "records": records,
    }
    path.write_bytes((json.dumps(envelope, indent=2) + "\n").encode("utf-8"))
    before = path.read_bytes()

    result = _run(
        _args(
            path,
            event_id="event-new",
            user_receipt_reference="receipt-new",
        )
    )
    _assert_result(
        result,
        code=3,
        status="REJECTED",
        appended=False,
        reasons=[reason],
    )
    assert path.read_bytes() == before
    assert not Path(str(path) + ".lock").exists()
    assert not list(tmp_path.glob("*.tmp"))
    assert not list(tmp_path.glob(".*.tmp"))


def test_store_integrity_reasons_are_projected_without_rewriting_bytes(
    tmp_path: Path,
) -> None:
    record = {
        "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
        "status": "SELF_ATTESTED",
        "event_id": "event-1",
        "fund_code": "999999",
        "confirmed_at": "2026-07-22T10:00:00+08:00",
        "actual_cash_flow_c": "18.50",
        "user_receipt_reference": None,
        "balance_before": None,
        "balance_after": None,
        "user_attestation_statement": "I attest this is my personal log entry.",
    }
    cases = [
        (
            {
                "format_id": store.FORMAT_ID,
                "format_version": 2,
                "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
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
                "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
                "records": {},
            },
            "STORE_RECORDS_INVALID",
        ),
        (
            {
                "format_id": store.FORMAT_ID,
                "format_version": 1,
                "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
                "records": [{**record, "extra": "value"}],
            },
            "STORE_RECORD_FIELDS_INVALID",
        ),
        (
            {
                "format_id": store.FORMAT_ID,
                "format_version": 1,
                "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
                "records": [{**record, "namespace": "OTHER"}],
            },
            "STORE_RECORD_NAMESPACE_INVALID",
        ),
        (
            {
                "format_id": store.FORMAT_ID,
                "format_version": 1,
                "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
                "records": [{**record, "status": "REJECTED"}],
            },
            "STORE_RECORD_STATUS_INVALID",
        ),
        (
            {
                "format_id": store.FORMAT_ID,
                "format_version": 1,
                "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
                "records": [{**record, "event_id": 1}],
            },
            "STORE_RECORD_FIELD_INVALID",
        ),
        (
            {
                "format_id": store.FORMAT_ID,
                "format_version": 1,
                "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
                "records": [{**record, "actual_cash_flow_c": "1e1"}],
            },
            "STORE_DECIMAL_INVALID",
        ),
        (
            {
                "format_id": store.FORMAT_ID,
                "format_version": 1,
                "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
                "records": [{**record, "confirmed_at": "2026-07-22T10:00:00"}],
            },
            "STORE_TIME_INVALID",
        ),
        (
            {
                "format_id": store.FORMAT_ID,
                "format_version": 1,
                "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
                "records": [{**record, "actual_cash_flow_c": "-1"}],
            },
            "STORE_RECORD_INVALID",
        ),
    ]
    for index, (envelope, reason) in enumerate(cases):
        case_dir = tmp_path / str(index)
        case_dir.mkdir()
        path = _store_path(case_dir)
        path.write_text(json.dumps(envelope), encoding="utf-8")
        before = path.read_bytes()
        result = _run(_args(path))
        _assert_result(
            result,
            code=3,
            status="REJECTED",
            appended=False,
            reasons=[reason],
        )
        assert path.read_bytes() == before


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ("{", "STORE_JSON_INVALID"),
        (
            '{"format_id":"PDS_USER_SELF_ATTESTED_PERSONAL_LOG_STORE",'
            '"format_id":"PDS_USER_SELF_ATTESTED_PERSONAL_LOG_STORE",'
            '"format_version":1,"namespace":"USER_SELF_ATTESTED_PERSONAL_LOG",'
            '"records":[]}',
            "STORE_DUPLICATE_KEY",
        ),
        (
            json.dumps(
                {
                    "format_id": "OTHER",
                    "format_version": 1,
                    "namespace": "USER_SELF_ATTESTED_PERSONAL_LOG",
                    "records": [],
                }
            ),
            "STORE_FORMAT_ID_INVALID",
        ),
    ],
)
def test_corrupt_store_reasons_preserve_original_bytes(
    tmp_path: Path,
    content: str,
    reason: str,
) -> None:
    path = _store_path(tmp_path)
    path.write_text(content, encoding="utf-8")
    before = path.read_bytes()
    result = _run(_args(path))
    _assert_result(
        result,
        code=3,
        status="REJECTED",
        appended=False,
        reasons=[reason],
    )
    assert path.read_bytes() == before
    assert not Path(str(path) + ".lock").exists()
    assert not list(tmp_path.glob("*.tmp"))
    assert not list(tmp_path.glob(".*.tmp"))


def test_existing_lock_is_preserved_and_not_retried(tmp_path: Path) -> None:
    path = _store_path(tmp_path)
    _run(_args(path))
    before = path.read_bytes()
    lock = Path(str(path) + ".lock")
    lock.mkdir()
    result = _run(_args(path, event_id="event-2"))
    _assert_result(
        result,
        code=3,
        status="REJECTED",
        appended=False,
        reasons=["STORE_LOCKED"],
    )
    assert path.read_bytes() == before
    assert lock.is_dir()


def test_write_failure_is_projected_and_owned_artifacts_are_cleaned(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = _store_path(tmp_path)
    first = _run(_args(path))
    assert first.returncode == 0
    before = path.read_bytes()

    def fail_replace(source: str, destination: str) -> None:
        raise OSError("simulated replace failure")

    monkeypatch.setattr(store.os, "replace", fail_replace)
    result = cli.main(_args(path, event_id="event-2"))
    assert result == 3
    assert path.read_bytes() == before
    assert not Path(str(path) + ".lock").exists()
    assert not list(tmp_path.glob("*.tmp"))
    assert not list(tmp_path.glob(".*.tmp"))


def test_unknown_store_reason_fails_closed_to_exit_three(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fake_append(path: object, submission: object) -> object:
        del path, submission
        validation = SimpleNamespace(
            status="REJECTED",
            reason="STORE_UNKNOWN_FUTURE",
            reasons=("STORE_UNKNOWN_FUTURE",),
            missing_fields=(),
        )
        return SimpleNamespace(validation=validation, appended=False)

    monkeypatch.setattr(cli, "append_self_attested_submission", fake_append)
    assert cli.main(_args("d:/personal/SELF_ATTESTED_PERSONAL_LOG.JSON")) == 3
    output = capsys.readouterr()
    value = json.loads(output.out)
    assert value["reasons"] == ["STORE_UNKNOWN_FUTURE"]
    assert output.err == ""


def test_internal_exception_has_only_the_fixed_stderr_line(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail(*args: object, **kwargs: object) -> object:
        raise RuntimeError("sensitive path and input")

    monkeypatch.setattr(cli, "append_self_attested_submission", fail)
    assert cli.main(_args("d:/personal/SELF_ATTESTED_PERSONAL_LOG.JSON")) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == "SELF_ATTESTED_PERSONAL_LOG_CLI_INTERNAL_ERROR\n"


def test_help_and_parser_paths_do_not_call_public_store_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*args: object, **kwargs: object) -> object:
        raise AssertionError("public store API must not be called")

    monkeypatch.setattr(cli, "append_self_attested_submission", fail)
    for arguments in (
        ["--help"],
        ["-h"],
        ["append", "--help"],
        ["append", "-h"],
        [],
        ["append", "--store"],
        ["append", "--sto", "x"],
        ["append", "--store", "d:/personal/wrong.json"],
    ):
        assert cli.main(arguments) in {0, 2}


def test_cli_preserves_data_results_and_database_snapshots(
    tmp_path: Path,
) -> None:
    before = _snapshot_scope()
    assert set(before["data"]["database_sha256"]) == {
        "data/positions.db",
        "data/trading.db",
    }

    store_parent = Path(tempfile.mkdtemp(prefix="snapshot-store-", dir=tmp_path))
    path = _store_path(store_parent)
    first = _run(_args(path))
    replay = _run(_args(path))
    _assert_result(
        first,
        code=0,
        status="SELF_ATTESTED",
        appended=True,
        reasons=[],
    )
    _assert_result(
        replay,
        code=0,
        status="ALREADY_RECORDED",
        appended=False,
        reasons=[],
    )

    after = _snapshot_scope()
    for scope in ("data", "results"):
        assert before[scope]["file_count"] == after[scope]["file_count"]
        assert before[scope]["total_bytes"] == after[scope]["total_bytes"]
        assert before[scope]["fingerprint"] == after[scope]["fingerprint"]
    assert before["data"]["database_sha256"] == after["data"]["database_sha256"]


def test_import_is_side_effect_free_and_cli_source_has_no_forbidden_surfaces(
    tmp_path: Path,
) -> None:
    before = set(tmp_path.iterdir())
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            "import strategies.self_attested_personal_log_cli; import sys; sys.stdout.buffer.write(b'ok\\n')",
        ],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout == b"ok\n"
    assert result.stderr == b""
    assert set(tmp_path.iterdir()) == before

    source = Path(cli.__file__).read_text(encoding="utf-8")
    for forbidden in (
        "database",
        "ledger",
        "recommendation",
        "dashboard",
        "network",
        "uuid",
        "time",
        "positions.db",
        "trading.db",
        "record-dca",
        "--execute",
        "data/",
        "results/",
    ):
        assert forbidden not in source
    assert "float(" not in source
    assert "evaluate_self_attested_submission" not in source


def test_same_parser_result_is_byte_identical() -> None:
    first = _run(["append", "--event-id", "event-1"])
    second = _run(["append", "--event-id", "event-1"])
    assert first.returncode == second.returncode == 2
    assert first.stdout == second.stdout
    assert first.stderr == second.stderr == b""
