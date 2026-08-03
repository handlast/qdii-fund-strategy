"""Local-only adapter for the personal research/manual-confirmation flow.

This module deliberately stops at a research snapshot, a process-local
adoption decision, and the existing self-attested personal-log boundary.  It
does not read recommendation files, start tasks, or connect to any financial
or external service.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import secrets
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from strategies.self_attested_personal_log import (
    ALREADY_RECORDED,
    ALLOWED_STATUSES,
    CONSISTENCY_CHECKED,
    INPUT_FIELDS,
    REJECTED,
    REQUIRED_FIELDS,
    SELF_ATTESTED,
    SelfAttestedValidationResult,
    evaluate_self_attested_submission,
)
from strategies.self_attested_personal_log_store import (
    SelfAttestedStoreAppendResult,
    append_self_attested_submission,
)


SCHEMA = "PDS_PERSONAL_RESEARCH_MANUAL_CONFIRMATION_V1"
SNAPSHOT_SCHEMA = "PDS_RESEARCH_RECOMMENDATION_V1"
SNAPSHOT_ID_PREFIX = "rps_"
SNAPSHOT_DOMAIN = "PDS_RESEARCH_RECOMMENDATION_V1\0"
PERSONAL_RESEARCH_WARNING = "仅供个人研究、未经外部成交验证"
FINANCIAL_EFFECT = "NONE"
MANUAL_ADOPTION_REQUIRED = "MANUAL_ADOPTION_REQUIRED"

RESEARCH_CANDIDATE_ALLOWED = True
EXECUTION_ALLOWED = False
AUTOMATIC_ORDER_ALLOWED = False
GATE_UNLOCK = False

HARD_FLAGS = {
    "research_candidate_allowed": RESEARCH_CANDIDATE_ALLOWED,
    "execution_allowed": EXECUTION_ALLOWED,
    "automatic_order_allowed": AUTOMATIC_ORDER_ALLOWED,
    "gate_unlock": GATE_UNLOCK,
}

SNAPSHOT_BODY_FIELDS = (
    "fund_code",
    "fund_name",
    "share_class",
    "candidate_amount",
    "generated_at",
    "data_as_of",
    "source_summary",
    "freshness",
    "missing_fields",
    "reasons",
    "producer",
    "producer_version",
    "research_candidate_allowed",
    "execution_allowed",
    "automatic_order_allowed",
    "gate_unlock",
)
SNAPSHOT_METADATA_FIELDS = (
    "snapshot_schema",
    "snapshot_digest",
    "recommendation_id",
)
_SNAPSHOT_ALLOWED_FIELDS = frozenset(
    {*SNAPSHOT_BODY_FIELDS, *SNAPSHOT_METADATA_FIELDS}
)
_ADOPTION_REQUEST_FIELDS = frozenset(
    {"confirmation_request_id", "recommendation_id", "snapshot_digest", "snapshot"}
)
_RECORD_REQUEST_FIELDS = frozenset(
    {"recommendation_id", "snapshot_digest", "adoption_token", "manual_purchase"}
)
_FIELD_SET = frozenset(INPUT_FIELDS)
_REQUIRED_FIELD_SET = frozenset(REQUIRED_FIELDS)
_DECIMAL_PATTERN = re.compile(r"(?:0|[1-9][0-9]*)(?:\.[0-9]+)?\Z")
_MISSING = object()


class SnapshotContractError(ValueError):
    """Raised when a caller asks for a canonical form of an invalid snapshot."""


@dataclass(frozen=True)
class SnapshotValidation:
    """Validation and identity information for one research snapshot."""

    valid: bool
    adoptable: bool
    snapshot: dict[str, object] | None = None
    body: dict[str, object] | None = None
    snapshot_digest: str | None = None
    recommendation_id: str | None = None
    reasons: tuple[str, ...] = ()
    missing_fields: tuple[str, ...] = ()
    freshness_status: str | None = None
    freshness_policy_result: str | None = None

    @property
    def ok(self) -> bool:
        """Alias for callers that use an ``ok`` validation convention."""

        return self.valid

    def __bool__(self) -> bool:
        return self.valid

    def as_dict(self) -> dict[str, object]:
        """Return a JSON-safe diagnostic copy without exposing internal state."""

        return {
            "valid": self.valid,
            "adoptable": self.adoptable,
            "snapshot": copy.deepcopy(self.snapshot),
            "snapshot_digest": self.snapshot_digest,
            "recommendation_id": self.recommendation_id,
            "reasons": list(self.reasons),
            "missing_fields": list(self.missing_fields),
            "freshness_status": self.freshness_status,
            "freshness_policy_result": self.freshness_policy_result,
        }


@dataclass(frozen=True)
class _Adoption:
    recommendation_id: str
    snapshot_digest: str
    snapshot: dict[str, object]
    adoption_token: str
    confirmation_request_id: str


def _unique(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))


def _copy_json_value(value: object) -> object:
    """Copy JSON-compatible values while fixing nested object key order."""

    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, Mapping):
        normalized: dict[str, object] = {}
        keys = list(value)
        if not all(isinstance(key, str) for key in keys):
            raise SnapshotContractError("SNAPSHOT_NESTED_KEY_INVALID")
        for key in sorted(keys):
            normalized[key] = _copy_json_value(value[key])
        return normalized
    if isinstance(value, (list, tuple)):
        return [_copy_json_value(item) for item in value]
    raise SnapshotContractError("SNAPSHOT_NESTED_VALUE_INVALID")


def _canonical_json(value: Mapping[str, object]) -> str:
    try:
        return json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as exc:
        raise SnapshotContractError("SNAPSHOT_SERIALIZATION_INVALID") from exc


def _plain_non_negative_decimal(value: object) -> bool:
    if not isinstance(value, str) or not _DECIMAL_PATTERN.fullmatch(value):
        return False
    try:
        decimal_value = Decimal(value)
    except (InvalidOperation, ValueError):
        return False
    return (
        decimal_value.is_finite()
        and decimal_value >= 0
        and format(decimal_value, "f") == value
    )


def _required_text(
    source: Mapping[str, object],
    field_name: str,
    reasons: list[str],
    missing_fields: list[str],
) -> str | None:
    if field_name not in source or source[field_name] is None:
        reasons.append("SNAPSHOT_FIELD_MISSING")
        missing_fields.append(field_name)
        return None
    value = source[field_name]
    if not isinstance(value, str) or not value or value.strip() != value:
        reasons.append("SNAPSHOT_FIELD_INVALID")
        missing_fields.append(field_name)
        return None
    return value


def _text_list(
    value: object,
    field_name: str,
    reasons: list[str],
) -> list[str] | None:
    if not isinstance(value, (list, tuple)):
        reasons.append(f"{field_name.upper()}_INVALID")
        return None
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item or item.strip() != item:
            reasons.append(f"{field_name.upper()}_INVALID")
            return None
        result.append(item)
    return result


def _timestamp_is_aware(value: object) -> bool:
    if not isinstance(value, str) or not value or value.strip() != value:
        return False
    parsed_value = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(parsed_value)
        return parsed.tzinfo is not None and parsed.utcoffset() is not None
    except (TypeError, ValueError, OverflowError):
        return False


def _data_as_of_endpoint(value: object) -> tuple[str, object] | None:
    """Parse one explicit ISO date or timezone-aware ISO datetime endpoint."""

    if not isinstance(value, str) or not value or value.strip() != value:
        return None
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return "date", date.fromisoformat(value)
        except ValueError:
            return None
    if "T" not in value or not _timestamp_is_aware(value):
        return None
    parsed_value = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        return "datetime", datetime.fromisoformat(parsed_value)
    except (TypeError, ValueError, OverflowError):
        return None


def _data_as_of_is_explicit(value: object) -> bool:
    """Accept one ISO date/time or an ordered ISO date/time range only."""

    if not isinstance(value, str) or not value or value.strip() != value:
        return False
    separator: str | None = None
    if "/" in value:
        separator = "/"
    elif ".." in value:
        separator = ".."
    if separator is None:
        return _data_as_of_endpoint(value) is not None

    endpoints = value.split(separator)
    if len(endpoints) != 2:
        return False
    start = _data_as_of_endpoint(endpoints[0])
    end = _data_as_of_endpoint(endpoints[1])
    if start is None or end is None or start[0] != end[0]:
        return False
    return start[1] <= end[1]


def _invalid_snapshot(
    reasons: Iterable[str],
    missing_fields: Iterable[str] = (),
    *,
    freshness_status: str | None = None,
    freshness_policy_result: str | None = None,
) -> SnapshotValidation:
    return SnapshotValidation(
        valid=False,
        adoptable=False,
        reasons=_unique(reasons),
        missing_fields=_unique(missing_fields),
        freshness_status=freshness_status,
        freshness_policy_result=freshness_policy_result,
    )


def _validate_snapshot(
    snapshot: object,
    *,
    check_bound_ids: bool,
) -> SnapshotValidation:
    if not isinstance(snapshot, Mapping):
        return _invalid_snapshot(("SNAPSHOT_NOT_MAPPING",))

    reasons: list[str] = []
    missing_fields: list[str] = []
    unknown_fields = [field for field in snapshot if field not in _SNAPSHOT_ALLOWED_FIELDS]
    if unknown_fields:
        reasons.append("SNAPSHOT_UNKNOWN_FIELD")

    body: dict[str, object] = {}
    text_values: dict[str, str | None] = {}
    for field_name in (
        "fund_code",
        "fund_name",
        "share_class",
        "generated_at",
        "data_as_of",
        "producer",
        "producer_version",
    ):
        text_values[field_name] = _required_text(
            snapshot, field_name, reasons, missing_fields
        )

    candidate_amount = snapshot.get("candidate_amount", _MISSING)
    if candidate_amount is _MISSING or candidate_amount is None:
        reasons.append("CANDIDATE_AMOUNT_MISSING")
        missing_fields.append("candidate_amount")
    elif not _plain_non_negative_decimal(candidate_amount):
        reasons.append("CANDIDATE_AMOUNT_INVALID")

    generated_at = text_values["generated_at"]
    if generated_at is not None and not _timestamp_is_aware(generated_at):
        reasons.append("GENERATED_AT_TIMEZONE_INVALID")

    data_as_of = text_values["data_as_of"]
    if data_as_of is not None and not _data_as_of_is_explicit(data_as_of):
        reasons.append("DATA_AS_OF_INVALID")

    source_summary: object = snapshot.get("source_summary", _MISSING)
    if source_summary is _MISSING or source_summary is None:
        reasons.append("SOURCE_SUMMARY_MISSING")
        missing_fields.append("source_summary")
    elif isinstance(source_summary, str):
        if not source_summary or source_summary.strip() != source_summary:
            reasons.append("SOURCE_SUMMARY_INVALID")
        else:
            source_summary = source_summary
    elif isinstance(source_summary, Mapping):
        try:
            source_summary = _copy_json_value(source_summary)
        except SnapshotContractError as exc:
            reasons.append(str(exc))
    else:
        reasons.append("SOURCE_SUMMARY_INVALID")

    freshness_status: str | None = None
    freshness_policy_result: str | None = None
    freshness = snapshot.get("freshness", _MISSING)
    if freshness is _MISSING or freshness is None:
        reasons.append("FRESHNESS_MISSING")
        missing_fields.append("freshness")
    elif not isinstance(freshness, Mapping):
        reasons.append("FRESHNESS_INVALID")
    else:
        try:
            freshness = _copy_json_value(freshness)
        except SnapshotContractError as exc:
            reasons.append(str(exc))
            freshness = None
        if isinstance(freshness, dict):
            freshness_status = freshness.get("status")
            freshness_policy_result = freshness.get("policy_result")
            if freshness_status not in {"fresh", "stale", "unknown"}:
                reasons.append("FRESHNESS_STATUS_INVALID")
            if (
                not isinstance(freshness_policy_result, str)
                or not freshness_policy_result
            ):
                reasons.append("FRESHNESS_POLICY_INVALID")

    raw_missing = snapshot.get("missing_fields", _MISSING)
    if raw_missing is _MISSING:
        reasons.append("MISSING_FIELDS_INVALID")
        missing_fields.append("missing_fields")
        normalized_missing: list[str] | None = None
    else:
        normalized_missing = _text_list(raw_missing, "missing_fields", reasons)

    raw_reasons = snapshot.get("reasons", _MISSING)
    if raw_reasons is _MISSING:
        reasons.append("REASONS_INVALID")
        missing_fields.append("reasons")
        normalized_reasons: list[str] | None = None
    else:
        normalized_reasons = _text_list(raw_reasons, "reasons", reasons)

    normalized_flags: dict[str, bool] = {}
    for flag_name, expected in HARD_FLAGS.items():
        value = snapshot.get(flag_name, _MISSING)
        if type(value) is not bool:
            reasons.append("HARD_FLAG_INVALID")
        else:
            normalized_flags[flag_name] = value
            if value is not expected:
                reasons.append("HARD_FLAG_VIOLATION")

    snapshot_schema = snapshot.get("snapshot_schema", SNAPSHOT_SCHEMA)
    if snapshot_schema != SNAPSHOT_SCHEMA:
        reasons.append("SNAPSHOT_SCHEMA_INVALID")

    if any(value is None for value in text_values.values()):
        pass

    if not reasons:
        assert all(value is not None for value in text_values.values())
        assert _plain_non_negative_decimal(candidate_amount)
        assert isinstance(source_summary, (str, dict))
        assert isinstance(freshness, dict)
        assert normalized_missing is not None
        assert normalized_reasons is not None
        body = {
            "fund_code": text_values["fund_code"],
            "fund_name": text_values["fund_name"],
            "share_class": text_values["share_class"],
            "candidate_amount": candidate_amount,
            "generated_at": text_values["generated_at"],
            "data_as_of": text_values["data_as_of"],
            "source_summary": source_summary,
            "freshness": freshness,
            "missing_fields": normalized_missing,
            "reasons": normalized_reasons,
            "producer": text_values["producer"],
            "producer_version": text_values["producer_version"],
            **normalized_flags,
        }
        canonical_body = _canonical_json(body)
        digest = hashlib.sha256(canonical_body.encode("utf-8")).hexdigest()
        recommendation_id = SNAPSHOT_ID_PREFIX + hashlib.sha256(
            (SNAPSHOT_DOMAIN + canonical_body).encode("utf-8")
        ).hexdigest()

        if check_bound_ids:
            supplied_digest = snapshot.get("snapshot_digest", _MISSING)
            if supplied_digest is not _MISSING and supplied_digest != digest:
                reasons.append("RECOMMENDATION_ID_CONTENT_MISMATCH")
            supplied_id = snapshot.get("recommendation_id", _MISSING)
            if supplied_id is not _MISSING and supplied_id != recommendation_id:
                reasons.append("RECOMMENDATION_ID_CONTENT_MISMATCH")

        if not reasons:
            normalized_snapshot = {
                "recommendation_id": recommendation_id,
                "snapshot_digest": digest,
                "snapshot_schema": SNAPSHOT_SCHEMA,
                **copy.deepcopy(body),
            }
            adoptable = (
                body["research_candidate_allowed"] is True
                and body["execution_allowed"] is False
                and body["automatic_order_allowed"] is False
                and body["gate_unlock"] is False
                and not normalized_missing
                and freshness_status == "fresh"
                and freshness_policy_result == "adoptable"
            )
            return SnapshotValidation(
                valid=True,
                adoptable=adoptable,
                snapshot=normalized_snapshot,
                body=copy.deepcopy(body),
                snapshot_digest=digest,
                recommendation_id=recommendation_id,
                reasons=(),
                missing_fields=_unique(
                    [*missing_fields, *normalized_missing]
                ),
                freshness_status=freshness_status,
                freshness_policy_result=freshness_policy_result,
            )

    return _invalid_snapshot(
        reasons,
        [*missing_fields, *(normalized_missing or ())],
        freshness_status=freshness_status,
        freshness_policy_result=freshness_policy_result,
    )


def validate_snapshot(snapshot: object) -> SnapshotValidation:
    """Validate a snapshot and recompute its server-bound identity."""

    return _validate_snapshot(snapshot, check_bound_ids=True)


def canonicalize_snapshot(snapshot: object) -> dict[str, object]:
    """Return the canonical immutable snapshot representation.

    ``ValueError`` is intentional here: callers that need a fail-closed API
    response should use :func:`validate_snapshot` and preserve its reasons.
    """

    validation = _validate_snapshot(snapshot, check_bound_ids=False)
    if not validation.valid or validation.snapshot is None:
        reason = validation.reasons[0] if validation.reasons else "SNAPSHOT_INVALID"
        raise SnapshotContractError(reason)
    return copy.deepcopy(validation.snapshot)


def canonical_snapshot_body(snapshot: object) -> dict[str, object]:
    """Return only the ID-bound body, excluding metadata and supplied IDs."""

    validation = _validate_snapshot(snapshot, check_bound_ids=False)
    if not validation.valid or validation.body is None:
        reason = validation.reasons[0] if validation.reasons else "SNAPSHOT_INVALID"
        raise SnapshotContractError(reason)
    return copy.deepcopy(validation.body)


def compute_snapshot_digest(snapshot: object) -> str:
    """Compute the SHA-256 digest of the canonical snapshot body."""

    body = canonical_snapshot_body(snapshot)
    return hashlib.sha256(_canonical_json(body).encode("utf-8")).hexdigest()


def compute_recommendation_id(snapshot: object) -> str:
    """Compute the immutable ``rps_`` identity for one snapshot body."""

    body = canonical_snapshot_body(snapshot)
    canonical_body = _canonical_json(body)
    return SNAPSHOT_ID_PREFIX + hashlib.sha256(
        (SNAPSHOT_DOMAIN + canonical_body).encode("utf-8")
    ).hexdigest()


snapshot_digest_for = compute_snapshot_digest
recommendation_id_for = compute_recommendation_id
freeze_snapshot = canonicalize_snapshot


def _item_from_validation(validation: SnapshotValidation) -> dict[str, object]:
    assert validation.snapshot is not None
    return copy.deepcopy(validation.snapshot)


def _warning_for_validation(validation: SnapshotValidation) -> str:
    if not validation.valid:
        if "HARD_FLAG_VIOLATION" in validation.reasons:
            return "RESEARCH_CANDIDATE_DISABLED"
        if "RECOMMENDATION_ID_CONTENT_MISMATCH" in validation.reasons:
            return "RECOMMENDATION_ID_CONTENT_MISMATCH"
        return "RECOMMENDATION_SOURCE_INVALID"
    if validation.missing_fields:
        return "RECOMMENDATION_SOURCE_MISSING"
    if validation.freshness_status == "unknown":
        return "RECOMMENDATION_FRESHNESS_UNKNOWN"
    if validation.freshness_status == "stale":
        return "RECOMMENDATION_EXPIRED"
    if validation.freshness_policy_result != "adoptable":
        return "RECOMMENDATION_EXPIRED"
    return "RESEARCH_CANDIDATE_DISABLED"


def build_recommendations_response(
    candidates: Iterable[object] | Mapping[str, object],
) -> dict[str, object]:
    """Build the read-only candidate response without reading any source."""

    if isinstance(candidates, Mapping):
        candidate_values: Iterable[object] = (candidates,)
    else:
        try:
            candidate_values = iter(candidates)
        except TypeError:
            candidate_values = ()

    items: list[dict[str, object]] = []
    warnings: list[str] = [PERSONAL_RESEARCH_WARNING]
    seen_ids: set[str] = set()
    for candidate in candidate_values:
        validation = validate_snapshot(candidate)
        if not validation.valid or validation.snapshot is None:
            warning = _warning_for_validation(validation)
            if warning not in warnings:
                warnings.append(warning)
            continue
        recommendation_id = validation.recommendation_id
        assert recommendation_id is not None
        if recommendation_id in seen_ids:
            continue
        seen_ids.add(recommendation_id)
        items.append(_item_from_validation(validation))
        if not validation.adoptable:
            warning = _warning_for_validation(validation)
            if warning not in warnings:
                warnings.append(warning)

    if not items and len(warnings) == 1:
        warnings.append("RECOMMENDATION_SOURCE_MISSING")

    return {
        "schema": SCHEMA,
        "research_only": True,
        **copy.deepcopy(HARD_FLAGS),
        "items": items,
        "warnings": warnings,
    }


read_candidate_snapshots = build_recommendations_response
build_candidate_response = build_recommendations_response


_MESSAGE_BY_ERROR = {
    "RECOMMENDATION_NOT_FOUND": "当前本地研究候选中没有这个不可变方案。",
    "RECOMMENDATION_ID_CONTENT_MISMATCH": "研究候选身份、摘要或冻结内容不一致，未采用方案。",
    "RECOMMENDATION_SOURCE_MISSING": "研究候选缺少必需来源或字段，未采用方案。",
    "RECOMMENDATION_SOURCE_INVALID": "研究候选无法形成完整的固定结构，未采用方案。",
    "RECOMMENDATION_FRESHNESS_UNKNOWN": "研究候选的新鲜度无法确认，未采用方案。",
    "RECOMMENDATION_EXPIRED": "研究候选不满足当前新鲜度策略，未采用方案。",
    "RESEARCH_CANDIDATE_DISABLED": "该内容不允许作为个人研究候选展示或采用。",
    "RESEARCH_CONFIRMATION_IN_PROGRESS": "该研究候选正在采用处理中，未产生第二个结果。",
    "RESEARCH_CONFIRMATION_CONFLICT": "研究候选采用请求存在冲突，未改变已冻结内容。",
    "LOCAL_CONFIRMATION_STATE_UNAVAILABLE": "当前本地采用状态不可用，未声明采用成功。",
    "MANUAL_ADOPTION_REQUIRED": "记录个人自述前必须先采用同一个研究候选。",
    "MANUAL_RECORD_FUND_MISMATCH": "手工输入的基金代码与已采用研究候选不一致。",
    "MANUAL_RECORD_AMOUNT_REQUIRED": "实际买入金额必须由用户明确填写，未使用研究候选金额。",
    "MANUAL_RECORD_INPUT_INVALID": "个人自述输入未通过 04b 校验，未写入记录。",
    "STORE_PATH_UNAVAILABLE": "未提供可用的显式本地个人自述存储路径。",
    "STORE_LOCKED": "本地个人自述存储正在被占用，未移除锁或重试写入。",
    "STORE_EVENT_ID_CONFLICT": "本地存储中已有相同事件 ID 的不同内容，未写入。",
    "STORE_RECEIPT_REFERENCE_CONFLICT": "本地存储中已有冲突的用户收据引用，未写入。",
    "STORE_INTEGRITY_INVALID": "本地个人自述存储完整性校验失败，原内容未修复或覆盖。",
    "STORE_WRITE_FAILED": "本地个人自述写入未报告成功，未声明记录已保存。",
    "INTEGRATION_DISABLED": "该路径会触及外部交易、任务、账本、数据库或 Gate，已禁用。",
}


def _error_response(
    error_code: str,
    *,
    state: str,
    reasons: Iterable[str] = (),
    missing_fields: Iterable[str] = (),
    recommendation_id: str | None = None,
    snapshot_digest: str | None = None,
    retryable: bool = False,
) -> dict[str, object]:
    stable_reasons = list(_unique(reasons))
    if not stable_reasons:
        stable_reasons = [error_code]
    return {
        "schema": SCHEMA,
        "error_code": error_code,
        "message": _MESSAGE_BY_ERROR.get(error_code, "请求未通过本地契约校验。"),
        "retryable": retryable,
        "status": state,
        "state": state,
        "recommendation_id": recommendation_id,
        "snapshot_digest": snapshot_digest,
        "external_verification": False,
        "financial_effect": FINANCIAL_EFFECT,
        **copy.deepcopy(HARD_FLAGS),
        "reasons": stable_reasons,
        "missing_fields": list(_unique(missing_fields)),
    }


def _adoption_failure(
    validation: SnapshotValidation,
    *,
    recommendation_id: str | None = None,
    snapshot_digest: str | None = None,
) -> dict[str, object]:
    if "RECOMMENDATION_ID_CONTENT_MISMATCH" in validation.reasons:
        return _error_response(
            "RECOMMENDATION_ID_CONTENT_MISMATCH",
            state="CONFIRMATION_CONFLICT",
            reasons=validation.reasons,
            missing_fields=validation.missing_fields,
            recommendation_id=recommendation_id,
            snapshot_digest=snapshot_digest,
        )
    if "HARD_FLAG_VIOLATION" in validation.reasons:
        return _error_response(
            "RESEARCH_CANDIDATE_DISABLED",
            state="BLOCKED",
            reasons=validation.reasons,
            missing_fields=validation.missing_fields,
            recommendation_id=recommendation_id,
            snapshot_digest=snapshot_digest,
        )
    if validation.freshness_status == "unknown":
        error_code = "RECOMMENDATION_FRESHNESS_UNKNOWN"
        state = "SOURCE_UNAVAILABLE"
    elif validation.freshness_status == "stale":
        error_code = "RECOMMENDATION_EXPIRED"
        state = "EXPIRED"
    elif validation.missing_fields:
        error_code = "RECOMMENDATION_SOURCE_MISSING"
        state = "SOURCE_UNAVAILABLE"
    elif validation.valid and not validation.adoptable:
        error_code = "RECOMMENDATION_EXPIRED"
        state = "SOURCE_UNAVAILABLE"
    else:
        error_code = "RECOMMENDATION_SOURCE_INVALID"
        state = "SOURCE_UNAVAILABLE"
    return _error_response(
        error_code,
        state=state,
        reasons=validation.reasons,
        missing_fields=validation.missing_fields,
        recommendation_id=recommendation_id,
        snapshot_digest=snapshot_digest,
    )


class ResearchCandidateRegistry:
    """Immutable-in-use candidate registry for one local process/session."""

    def __init__(self, candidates: Iterable[object] | Mapping[str, object] = ()) -> None:
        self._lock = threading.RLock()
        self._items: dict[str, dict[str, object]] = {}
        self.warnings: list[str] = []
        if isinstance(candidates, Mapping):
            candidates = (candidates,)
        try:
            values = iter(candidates)
        except TypeError:
            values = iter(())
        for candidate in values:
            validation = self.register_candidate(candidate)
            if not validation.valid:
                warning = _warning_for_validation(validation)
                if warning not in self.warnings:
                    self.warnings.append(warning)

    def register_candidate(self, candidate: object) -> SnapshotValidation:
        validation = validate_snapshot(candidate)
        if not validation.valid or validation.snapshot is None:
            return validation
        recommendation_id = validation.recommendation_id
        assert recommendation_id is not None
        snapshot = copy.deepcopy(validation.snapshot)
        with self._lock:
            existing = self._items.get(recommendation_id)
            if existing is not None and existing != snapshot:
                return _invalid_snapshot(("RECOMMENDATION_ID_CONTENT_MISMATCH",))
            self._items.setdefault(recommendation_id, snapshot)
        return validation

    def get(self, recommendation_id: object) -> dict[str, object] | None:
        if not isinstance(recommendation_id, str):
            return None
        with self._lock:
            value = self._items.get(recommendation_id)
            return None if value is None else copy.deepcopy(value)

    def snapshots(self) -> list[dict[str, object]]:
        with self._lock:
            return [copy.deepcopy(value) for value in self._items.values()]


CandidateRegistry = ResearchCandidateRegistry


class ManualConfirmationSession:
    """Process-local adoption state and the direct 04b/04c adapter."""

    def __init__(
        self,
        candidates: Iterable[object] | Mapping[str, object] = (),
        *,
        store_path: object = _MISSING,
    ) -> None:
        self.registry = ResearchCandidateRegistry(candidates)
        self._lock = threading.RLock()
        self._adoptions: dict[str, _Adoption] = {}
        self._request_bindings: dict[str, tuple[str, str]] = {}
        self._in_flight: set[str] = set()
        self._store_path = store_path

    def recommendations(self) -> dict[str, object]:
        """Return the read-only current registry response."""

        return build_recommendations_response(self.registry.snapshots())

    def freeze(self, recommendation_id: object) -> dict[str, object] | None:
        """Return a defensive copy of one registered frozen snapshot."""

        return self.registry.get(recommendation_id)

    def adoption_for(self, recommendation_id: object) -> dict[str, object] | None:
        if not isinstance(recommendation_id, str):
            return None
        with self._lock:
            adoption = self._adoptions.get(recommendation_id)
            if adoption is None:
                return None
            return {
                "recommendation_id": adoption.recommendation_id,
                "snapshot_digest": adoption.snapshot_digest,
                "snapshot": copy.deepcopy(adoption.snapshot),
                "adoption_token": adoption.adoption_token,
                "confirmation_request_id": adoption.confirmation_request_id,
            }

    def adopt(self, request: object) -> dict[str, object]:
        """Adopt a research plan without invoking the personal-log store."""

        if not isinstance(request, Mapping) or set(request) != _ADOPTION_REQUEST_FIELDS:
            return _error_response(
                "RESEARCH_CONFIRMATION_CONFLICT",
                state="CONFIRMATION_CONFLICT",
                reasons=("CONFIRMATION_REQUEST_INVALID",),
            )

        request_id = request["confirmation_request_id"]
        declared_id = request["recommendation_id"]
        declared_digest = request["snapshot_digest"]
        supplied_snapshot = request["snapshot"]
        if not all(
            isinstance(value, str) and value
            for value in (request_id, declared_id, declared_digest)
        ):
            return _error_response(
                "RESEARCH_CONFIRMATION_CONFLICT",
                state="CONFIRMATION_CONFLICT",
                reasons=("CONFIRMATION_REQUEST_INVALID",),
            )

        validation = validate_snapshot(supplied_snapshot)
        if not validation.valid or validation.snapshot is None:
            return _adoption_failure(
                validation,
                recommendation_id=declared_id,
                snapshot_digest=declared_digest,
            )
        computed_id = validation.recommendation_id
        computed_digest = validation.snapshot_digest
        assert computed_id is not None and computed_digest is not None
        if declared_id != computed_id or declared_digest != computed_digest:
            return _error_response(
                "RECOMMENDATION_ID_CONTENT_MISMATCH",
                state="CONFIRMATION_CONFLICT",
                reasons=("RECOMMENDATION_ID_CONTENT_MISMATCH",),
                recommendation_id=declared_id,
                snapshot_digest=declared_digest,
            )

        registered = self.registry.get(computed_id)
        if registered is None:
            return _error_response(
                "RECOMMENDATION_NOT_FOUND",
                state="SOURCE_UNAVAILABLE",
                recommendation_id=computed_id,
                snapshot_digest=computed_digest,
            )
        if registered != validation.snapshot:
            return _error_response(
                "RECOMMENDATION_ID_CONTENT_MISMATCH",
                state="CONFIRMATION_CONFLICT",
                reasons=("RECOMMENDATION_ID_CONTENT_MISMATCH",),
                recommendation_id=computed_id,
                snapshot_digest=computed_digest,
            )
        if not validation.adoptable:
            return _adoption_failure(
                validation,
                recommendation_id=computed_id,
                snapshot_digest=computed_digest,
            )

        fingerprint = (computed_id, computed_digest)
        with self._lock:
            bound = self._request_bindings.get(request_id)
            if bound is not None and bound != fingerprint:
                return _error_response(
                    "RESEARCH_CONFIRMATION_CONFLICT",
                    state="CONFIRMATION_CONFLICT",
                    reasons=("CONFIRMATION_REQUEST_REUSED",),
                    recommendation_id=computed_id,
                    snapshot_digest=computed_digest,
                )
            existing = self._adoptions.get(computed_id)
            if existing is not None:
                self._request_bindings.setdefault(request_id, fingerprint)
                return self._adoption_response(existing, "ALREADY_ADOPTED")
            if computed_id in self._in_flight:
                return _error_response(
                    "RESEARCH_CONFIRMATION_IN_PROGRESS",
                    state="CONFIRMATION_CONFLICT",
                    recommendation_id=computed_id,
                    snapshot_digest=computed_digest,
                )
            self._in_flight.add(computed_id)
            self._request_bindings[request_id] = fingerprint

        try:
            adoption_token = secrets.token_urlsafe(24)
            adoption = _Adoption(
                recommendation_id=computed_id,
                snapshot_digest=computed_digest,
                snapshot=copy.deepcopy(validation.snapshot),
                adoption_token=adoption_token,
                confirmation_request_id=request_id,
            )
            with self._lock:
                self._adoptions[computed_id] = adoption
            return self._adoption_response(adoption, "ADOPTED")
        except Exception:
            with self._lock:
                self._request_bindings.pop(request_id, None)
            return _error_response(
                "LOCAL_CONFIRMATION_STATE_UNAVAILABLE",
                state="CONFIRMATION_CONFLICT",
                recommendation_id=computed_id,
                snapshot_digest=computed_digest,
                retryable=True,
            )
        finally:
            with self._lock:
                self._in_flight.discard(computed_id)

    @staticmethod
    def _adoption_response(adoption: _Adoption, status: str) -> dict[str, object]:
        return {
            "schema": SCHEMA,
            "action": "RESEARCH_PLAN_ADOPTION",
            "status": status,
            "state": status,
            "recommendation_id": adoption.recommendation_id,
            "snapshot_digest": adoption.snapshot_digest,
            "adoption_token": adoption.adoption_token,
            "external_purchase": False,
            "research_candidate_allowed": True,
            "execution_allowed": False,
            "automatic_order_allowed": False,
            "gate_unlock": False,
            "financial_effect": FINANCIAL_EFFECT,
        }

    @staticmethod
    def _path_is_explicit_local(store_path: object) -> bool:
        if store_path is _MISSING or store_path is None:
            return False
        try:
            path = os.fspath(store_path)
        except (TypeError, ValueError):
            return False
        if not isinstance(path, str) or not path or not os.path.isabs(path):
            return False
        if path.startswith(("\\\\", "//", "\\\\?\\", "\\\\.\\")):
            return False
        return True

    def _configured_store_path(self, store_path: object) -> object:
        if store_path is _MISSING:
            return self._store_path
        return store_path

    @staticmethod
    def _submission_from_request(
        manual_purchase: Mapping[str, object],
    ) -> tuple[dict[str, object] | None, tuple[str, ...], tuple[str, ...]]:
        unknown_fields = [field for field in manual_purchase if field not in _FIELD_SET]
        missing_fields = [
            field for field in REQUIRED_FIELDS if field not in manual_purchase
        ]
        if unknown_fields:
            return None, ("UNKNOWN_INPUT_FIELD",), tuple(missing_fields)
        if missing_fields:
            return None, ("REQUIRED_FIELD_MISSING",), tuple(missing_fields)

        actual_amount = manual_purchase["actual_cash_flow_c"]
        if actual_amount is None or (
            isinstance(actual_amount, str) and not actual_amount.strip()
        ):
            return None, ("MANUAL_RECORD_AMOUNT_REQUIRED",), (
                "actual_cash_flow_c",
            )

        submission: dict[str, object] = {}
        for field_name in INPUT_FIELDS:
            if field_name not in manual_purchase:
                continue
            value = manual_purchase[field_name]
            if field_name in {
                "actual_cash_flow_c",
                "balance_before",
                "balance_after",
            } and isinstance(value, str) and value.strip():
                try:
                    value = Decimal(value)
                except (InvalidOperation, ValueError):
                    pass
            submission[field_name] = value
        return submission, (), ()

    @staticmethod
    def _record_response(
        recommendation_id: str,
        snapshot_digest: str,
        status: str,
        appended: bool,
        *,
        reasons: Iterable[str] = (),
        missing_fields: Iterable[str] = (),
        error_code: str | None = None,
    ) -> dict[str, object]:
        response: dict[str, object] = {
            "schema": SCHEMA,
            "action": "USER_SELF_ATTESTED_PERSONAL_RECORD",
            "recommendation_id": recommendation_id,
            "snapshot_digest": snapshot_digest,
            "status": status,
            "state": status,
            "appended": appended,
            "external_verification": False,
            "financial_effect": FINANCIAL_EFFECT,
            **copy.deepcopy(HARD_FLAGS),
            "reasons": list(_unique(reasons)),
            "missing_fields": list(_unique(missing_fields)),
        }
        if error_code is not None:
            response["error_code"] = error_code
            response["message"] = _MESSAGE_BY_ERROR.get(
                error_code, "个人自述记录未写入。"
            )
            response["retryable"] = error_code == "STORE_WRITE_FAILED"
        return response

    @staticmethod
    def _map_store_rejection(
        append_result: SelfAttestedStoreAppendResult,
        recommendation_id: str,
        snapshot_digest: str,
    ) -> dict[str, object]:
        validation = append_result.validation
        reasons = tuple(validation.reasons) or (
            validation.reason or "STORE_INVALID",
        )
        reason = reasons[0]
        if reason in {"STORE_EVENT_ID_CONFLICT", "STORE_RECEIPT_REFERENCE_CONFLICT"}:
            error_code = reason
        elif reason == "STORE_LOCKED":
            error_code = "STORE_LOCKED"
        elif reason == "STORE_WRITE_FAILED":
            error_code = "STORE_WRITE_FAILED"
        elif reason == "STORE_LOCK_FAILED":
            error_code = "LOCAL_CONFIRMATION_STATE_UNAVAILABLE"
        elif reason.startswith("STORE_PATH_"):
            error_code = "STORE_PATH_UNAVAILABLE"
        elif reason == "STORE_SUBMISSION_INVALID":
            error_code = "MANUAL_RECORD_INPUT_INVALID"
        elif reason.startswith("STORE_"):
            error_code = "STORE_INTEGRITY_INVALID"
        else:
            error_code = "STORE_INTEGRITY_INVALID"
        return ManualConfirmationSession._record_response(
            recommendation_id,
            snapshot_digest,
            REJECTED,
            False,
            reasons=reasons,
            missing_fields=validation.missing_fields,
            error_code=error_code,
        )

    def record_manual_purchase(
        self,
        request: object,
        *,
        store_path: object = _MISSING,
    ) -> dict[str, object]:
        """Append only explicit post-adoption user facts through 04b/04c."""

        if not isinstance(request, Mapping) or set(request) != _RECORD_REQUEST_FIELDS:
            return _error_response(
                "MANUAL_RECORD_INPUT_INVALID",
                state="REJECTED",
                reasons=("RECORD_REQUEST_INVALID",),
            )

        recommendation_id = request["recommendation_id"]
        snapshot_digest = request["snapshot_digest"]
        adoption_token = request["adoption_token"]
        manual_purchase = request["manual_purchase"]
        if not all(
            isinstance(value, str) and value
            for value in (recommendation_id, snapshot_digest, adoption_token)
        ):
            return _error_response(
                "MANUAL_RECORD_INPUT_INVALID",
                state="REJECTED",
                reasons=("RECORD_REQUEST_INVALID",),
            )

        with self._lock:
            adoption = self._adoptions.get(recommendation_id)
            if adoption is None or adoption.adoption_token != adoption_token:
                return _error_response(
                    "MANUAL_ADOPTION_REQUIRED",
                    state="MANUAL_ENTRY",
                    recommendation_id=recommendation_id,
                    snapshot_digest=snapshot_digest,
                )
            if adoption.snapshot_digest != snapshot_digest:
                return _error_response(
                    "RECOMMENDATION_ID_CONTENT_MISMATCH",
                    state="CONFIRMATION_CONFLICT",
                    recommendation_id=recommendation_id,
                    snapshot_digest=snapshot_digest,
                )
            selected_snapshot = copy.deepcopy(adoption.snapshot)

        if not isinstance(manual_purchase, Mapping):
            return _error_response(
                "MANUAL_RECORD_INPUT_INVALID",
                state="REJECTED",
                recommendation_id=recommendation_id,
                snapshot_digest=snapshot_digest,
                reasons=("MANUAL_PURCHASE_NOT_MAPPING",),
            )

        submission, input_reasons, missing_fields = self._submission_from_request(
            manual_purchase
        )
        if submission is None:
            error_code = (
                "MANUAL_RECORD_AMOUNT_REQUIRED"
                if input_reasons == ("MANUAL_RECORD_AMOUNT_REQUIRED",)
                else "MANUAL_RECORD_INPUT_INVALID"
            )
            return self._record_response(
                recommendation_id,
                snapshot_digest,
                REJECTED,
                False,
                reasons=input_reasons,
                missing_fields=missing_fields,
                error_code=error_code,
            )

        selected_fund_code = selected_snapshot["fund_code"]
        if submission.get("fund_code") != selected_fund_code:
            return self._record_response(
                recommendation_id,
                snapshot_digest,
                REJECTED,
                False,
                reasons=("MANUAL_RECORD_FUND_MISMATCH",),
                error_code="MANUAL_RECORD_FUND_MISMATCH",
            )

        configured_path = self._configured_store_path(store_path)
        if not self._path_is_explicit_local(configured_path):
            return _error_response(
                "STORE_PATH_UNAVAILABLE",
                state="REJECTED",
                recommendation_id=recommendation_id,
                snapshot_digest=snapshot_digest,
            )

        validation = evaluate_self_attested_submission(submission)
        if validation.status == REJECTED:
            return self._record_response(
                recommendation_id,
                snapshot_digest,
                REJECTED,
                False,
                reasons=validation.reasons or (validation.reason or REJECTED,),
                missing_fields=validation.missing_fields,
                error_code="MANUAL_RECORD_INPUT_INVALID",
            )
        if validation.status == ALREADY_RECORDED:
            return self._record_response(
                recommendation_id,
                snapshot_digest,
                ALREADY_RECORDED,
                False,
            )
        if validation.status not in {SELF_ATTESTED, CONSISTENCY_CHECKED}:
            return _error_response(
                "LOCAL_CONFIRMATION_STATE_UNAVAILABLE",
                state="REJECTED",
                recommendation_id=recommendation_id,
                snapshot_digest=snapshot_digest,
                reasons=("UNEXPECTED_04B_STATUS",),
            )

        try:
            append_result = append_self_attested_submission(
                configured_path,
                submission,
            )
        except Exception:
            return _error_response(
                "STORE_WRITE_FAILED",
                state="WRITE_FAILED",
                recommendation_id=recommendation_id,
                snapshot_digest=snapshot_digest,
                retryable=True,
            )

        append_validation = append_result.validation
        if append_validation.status == REJECTED:
            return self._map_store_rejection(
                append_result,
                recommendation_id,
                snapshot_digest,
            )
        if append_validation.status == ALREADY_RECORDED:
            return self._record_response(
                recommendation_id,
                snapshot_digest,
                ALREADY_RECORDED,
                False,
                reasons=append_validation.reasons,
                missing_fields=append_validation.missing_fields,
            )
        if append_validation.status not in {SELF_ATTESTED, CONSISTENCY_CHECKED}:
            return _error_response(
                "STORE_WRITE_FAILED",
                state="WRITE_FAILED",
                recommendation_id=recommendation_id,
                snapshot_digest=snapshot_digest,
                retryable=True,
            )
        if append_result.appended is not True:
            return _error_response(
                "STORE_WRITE_FAILED",
                state="WRITE_FAILED",
                recommendation_id=recommendation_id,
                snapshot_digest=snapshot_digest,
                retryable=True,
            )
        return self._record_response(
            recommendation_id,
            snapshot_digest,
            append_validation.status,
            True,
            reasons=append_validation.reasons,
            missing_fields=append_validation.missing_fields,
        )


ManualConfirmationAdapter = ManualConfirmationSession
AdoptionStateMachine = ManualConfirmationSession


def adopt_research_plan(
    session: ManualConfirmationSession,
    request: object,
) -> dict[str, object]:
    """Functional wrapper for the process-local adoption operation."""

    return session.adopt(request)


def record_personal_purchase(
    session: ManualConfirmationSession,
    request: object,
    *,
    store_path: object = _MISSING,
) -> dict[str, object]:
    """Functional wrapper for the post-adoption 04b/04c operation."""

    return session.record_manual_purchase(request, store_path=store_path)


def confirm_adoption(
    session: ManualConfirmationSession,
    request: object,
) -> dict[str, object]:
    """Compatibility alias for API adapters naming the adoption action."""

    return session.adopt(request)


__all__ = [
    "ALREADY_RECORDED",
    "ALLOWED_STATUSES",
    "AUTOMATIC_ORDER_ALLOWED",
    "AdoptionStateMachine",
    "CandidateRegistry",
    "CONSISTENCY_CHECKED",
    "EXECUTION_ALLOWED",
    "FINANCIAL_EFFECT",
    "GATE_UNLOCK",
    "HARD_FLAGS",
    "INPUT_FIELDS",
    "MANUAL_ADOPTION_REQUIRED",
    "ManualConfirmationAdapter",
    "ManualConfirmationSession",
    "PERSONAL_RESEARCH_WARNING",
    "REJECTED",
    "REQUIRED_FIELDS",
    "RESEARCH_CANDIDATE_ALLOWED",
    "ResearchCandidateRegistry",
    "SCHEMA",
    "SELF_ATTESTED",
    "SNAPSHOT_BODY_FIELDS",
    "SNAPSHOT_DOMAIN",
    "SNAPSHOT_ID_PREFIX",
    "SNAPSHOT_SCHEMA",
    "SnapshotContractError",
    "SnapshotValidation",
    "adopt_research_plan",
    "build_candidate_response",
    "build_recommendations_response",
    "canonical_snapshot_body",
    "canonicalize_snapshot",
    "compute_recommendation_id",
    "compute_snapshot_digest",
    "confirm_adoption",
    "freeze_snapshot",
    "read_candidate_snapshots",
    "record_personal_purchase",
    "recommendation_id_for",
    "snapshot_digest_for",
    "validate_snapshot",
]
