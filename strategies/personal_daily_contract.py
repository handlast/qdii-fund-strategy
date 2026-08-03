"""Pure contract evaluator for the personal daily buy suggestion boundary.

This module deliberately accepts only in-memory structures.  It does not know
about the strategy, a ledger, files, databases, network clients, or model
outputs.  The evaluator is therefore safe to use as the boundary between a
future recompute adapter and a future explicit confirmed-buy writer.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import math


ALLOWED_FUND_CODES = frozenset({"012922", "021842"})
EXPECTED_CONTRACT_ID = "PDS_PERSONAL_DAILY_BUY_AMOUNT_MANUAL_CONFIRMATION"
EXPECTED_CONTRACT_VERSION = "02d"
EXPECTED_CONTRACT_SHA256 = (
    "3670a10268075ad128245c39aee2ac3913474936c4eafc6abf00867826254ae3"
)
RESEARCH_ONLY_NAV_BASIS = "acc_nav_research_only"
CONTRACT_CANDIDATE_SOURCE = "contract_input"
CHANNEL_RULE_MAX_AGE = timedelta(days=7)
PURCHASE_STATUS_MAX_TRADING_DAY_AGE = 1

ELIGIBLE_GATES = (
    "contract_ready",
    "code_ready",
    "budget_confirmed",
    "duration_valid",
    "cash_fresh_and_sufficient",
    "data_fresh_and_visible",
    "corporate_action_semantics_valid",
    "channel_rules_valid",
    "purchase_open",
    "fee_known",
    "limits_known",
    "not_paused",
)


_MISSING = object()
_KNOWN_CORPORATE_EVENT_TYPES = frozenset(
    {"none", "dividend", "distribution", "split", "merger", "other"}
)
_KNOWN_CORPORATE_TREATMENTS = frozenset(
    {"cash", "reinvestment", "not_applicable"}
)
_KNOWN_LIMIT_SHARING = frozenset({"known_shared", "known_independent"})
_KNOWN_FEE_CASH_SEMANTICS = frozenset(
    {
        "included_in_buy_amount",
        "included_in_nav",
        "additional_cash_outflow",
        "none",
        "no_fee",
    }
)
_KNOWN_ROUNDING_RULES = frozenset(
    {"none", "floor", "ceil", "nearest", "multiple", "integer_yuan"}
)
_SOURCE_CYCLE_UNIT_SECONDS = {
    "s": 1,
    "sec": 1,
    "second": 1,
    "seconds": 1,
    "m": 60,
    "min": 60,
    "minute": 60,
    "minutes": 60,
    "h": 3600,
    "hr": 3600,
    "hour": 3600,
    "hours": 3600,
    "d": 86400,
    "day": 86400,
    "days": 86400,
    "w": 604800,
    "week": 604800,
    "weeks": 604800,
}


def _as_mapping(value: object) -> Mapping[str, object]:
    return value if isinstance(value, Mapping) else {}


def _get(mapping: Mapping[str, object], *names: str, default: object = _MISSING) -> object:
    for name in names:
        if name in mapping:
            return mapping[name]
    return default


def _optional(mapping: Mapping[str, object], *names: str) -> object:
    value = _get(mapping, *names)
    return None if value is _MISSING else value


def _reason_prefix(field_name: str) -> str:
    return field_name.upper().replace(".", "_").replace("-", "_")


@dataclass
class _Issues:
    reasons: list[str] = field(default_factory=list)
    missing_fields: list[str] = field(default_factory=list)

    def add(self, reason: str, field_name: str | None = None) -> None:
        if reason not in self.reasons:
            self.reasons.append(reason)
        if field_name and field_name not in self.missing_fields:
            self.missing_fields.append(field_name)

    def extend(self, other: "_Issues") -> None:
        for reason in other.reasons:
            self.add(reason)
        for field_name in other.missing_fields:
            self.add("FIELD_MISSING_OR_INVALID", field_name)


@dataclass(frozen=True)
class DailyRecomputeInput:
    """In-memory recompute input matching the frozen contract sections."""

    runtime_state: Mapping[str, object] = field(default_factory=dict)
    fund: Mapping[str, object] = field(default_factory=dict)
    decision: Mapping[str, object] = field(default_factory=dict)
    budget: Mapping[str, object] = field(default_factory=dict)
    cash: Mapping[str, object] = field(default_factory=dict)
    contract_candidate: Mapping[str, object] = field(default_factory=dict)
    nav: Mapping[str, object] = field(default_factory=dict)
    strict_data_evidence: Mapping[str, object] = field(default_factory=dict)
    channel: Mapping[str, object] = field(default_factory=dict)
    purchase: Mapping[str, object] = field(default_factory=dict)
    corporate_action: Mapping[str, object] = field(default_factory=dict)
    non_scoring_pause: Mapping[str, object] = field(default_factory=dict)
    diagnostics: Mapping[str, object] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, value: Mapping[str, object]) -> "DailyRecomputeInput":
        return cls(
            runtime_state=_as_mapping(value.get("runtime_state", {})),
            fund=_as_mapping(value.get("fund", {})),
            decision=_as_mapping(value.get("decision", {})),
            budget=_as_mapping(value.get("budget", {})),
            cash=_as_mapping(value.get("cash", {})),
            contract_candidate=_as_mapping(value.get("contract_candidate", {})),
            nav=_as_mapping(value.get("nav", {})),
            strict_data_evidence=_as_mapping(
                value.get("strict_data_evidence", {})
            ),
            channel=_as_mapping(value.get("channel", {})),
            purchase=_as_mapping(value.get("purchase", {})),
            corporate_action=_as_mapping(value.get("corporate_action", {})),
            non_scoring_pause=_as_mapping(
                value.get("non_scoring_pause", {})
            ),
            diagnostics=_as_mapping(value.get("diagnostics", {})),
        )


@dataclass(frozen=True)
class ConfirmedBuyEvent:
    """User event candidate; this object never performs a ledger write."""

    event_id: object = None
    fund_code: object = None
    decision_date: object = None
    confirmation_status: object = None
    confirmed_amount: object = None
    confirmed_at: object = None
    user_declared_manual_order_success: object = None
    channel: object = None
    nav_basis: object = None
    candidate_id_or_checksum: object = None
    evidence_reference: object = None

    @classmethod
    def from_mapping(cls, value: Mapping[str, object]) -> "ConfirmedBuyEvent":
        return cls(
            event_id=value.get("event_id"),
            fund_code=value.get("fund_code"),
            decision_date=value.get("decision_date"),
            confirmation_status=value.get("confirmation_status"),
            confirmed_amount=value.get("confirmed_amount"),
            confirmed_at=value.get("confirmed_at"),
            user_declared_manual_order_success=value.get(
                "user_declared_manual_order_success"
            ),
            channel=value.get("channel"),
            nav_basis=value.get("nav_basis"),
            candidate_id_or_checksum=value.get("candidate_id_or_checksum"),
            evidence_reference=value.get("evidence_reference"),
        )


@dataclass(frozen=True)
class EligibilityResult:
    eligible: bool
    gates: Mapping[str, bool]
    gate_blockers: Mapping[str, tuple[str, ...]]
    blocking_reasons: tuple[str, ...]
    missing_fields: tuple[str, ...]


@dataclass(frozen=True)
class LedgerWriteDecision:
    allowed: bool
    conditions: Mapping[str, bool]
    candidate_schema_valid: bool
    blocking_reasons: tuple[str, ...]

    @property
    def ledger_write_allowed(self) -> bool:
        return self.allowed


@dataclass(frozen=True)
class DailyRecommendationRow:
    date: date | None
    fund_code: str | None
    fund_name: str | None
    recommendation_amount: int | Decimal = 0
    allowed_manual_execution: str = "否"
    eligible: bool = False
    ledger_write_allowed: bool = False
    nonzero_daily_amount_allowed: bool = False
    contract_candidate_cash_flow: object = None
    known_cash_fee: object = None
    user_confirmation_status: str = "未确认"
    confirmed_amount: object = None
    confirmed_at: datetime | None = None
    user_declared_manual_order_success: bool = False
    blocking_reasons: tuple[str, ...] = ()
    data_status: str = "blocked"
    missing_fields: tuple[str, ...] = ()
    gates: Mapping[str, bool] = field(default_factory=dict)
    gate_blockers: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    nav_basis: str | None = None
    acc_nav_research_only: object = None
    channel: str | None = None
    candidate_id_or_checksum: str | None = None
    evidence_reference: str | None = None
    contract_fields: Mapping[str, object] = field(default_factory=dict)
    diagnostics: Mapping[str, object] = field(default_factory=dict)
    diagnostic_missing_reasons: tuple[str, ...] = ()

    @property
    def suggested_amount_yuan(self) -> int | Decimal:
        return self.recommendation_amount

    @property
    def allowed_manual(self) -> str:
        return self.allowed_manual_execution

    @property
    def diagnostic_model_amount(self) -> object:
        return self.diagnostics.get("model_amount")

    def as_dict(self) -> dict[str, object]:
        """Return stable contract names without performing any I/O."""

        date_value = self.date.isoformat() if self.date else None
        result: dict[str, object] = {
            "date": date_value,
            "fund_code": self.fund_code,
            "fund_name": self.fund_name,
            "recommendation_amount": self.recommendation_amount,
            "allowed_manual_execution": self.allowed_manual_execution,
            "eligible": self.eligible,
            "ledger_write_allowed": self.ledger_write_allowed,
            "nonzero_daily_amount_allowed": self.nonzero_daily_amount_allowed,
            "contract_candidate_cash_flow": self.contract_candidate_cash_flow,
            "known_cash_fee": self.known_cash_fee,
            "user_confirmation_status": self.user_confirmation_status,
            "confirmed_amount": self.confirmed_amount,
            "confirmed_at": self.confirmed_at,
            "user_declared_manual_order_success": self.user_declared_manual_order_success,
            "blocking_reasons": list(self.blocking_reasons),
            "data_status": self.data_status,
            "missing_fields": list(self.missing_fields),
            "gates": dict(self.gates),
            "gate_blockers": {
                name: list(reasons) for name, reasons in self.gate_blockers.items()
            },
            "nav_basis": self.nav_basis,
            "acc_nav_research_only": self.acc_nav_research_only,
            "channel": self.channel,
            "candidate_id_or_checksum": self.candidate_id_or_checksum,
            "evidence_reference": self.evidence_reference,
            "contract_fields": dict(self.contract_fields),
            "diagnostics": dict(self.diagnostics),
            "diagnostic_missing_reasons": list(self.diagnostic_missing_reasons),
        }
        result.update(self.contract_fields)
        result.update(
            {
                "日期": date_value,
                "基金代码": self.fund_code,
                "基金名称": self.fund_name,
                "建议买入金额_元": self.recommendation_amount,
                "允许人工执行": self.allowed_manual_execution,
                "nonzero_daily_amount_allowed": self.nonzero_daily_amount_allowed,
                "contract_candidate_cash_flow": self.contract_candidate_cash_flow,
                "known_cash_fee": self.known_cash_fee,
                "用户确认状态": self.user_confirmation_status,
                "人工确认买入金额_元": self.confirmed_amount,
                "确认时间": self.confirmed_at,
                "用户声明手工下单成功": self.user_declared_manual_order_success,
                "阻断原因": list(self.blocking_reasons),
                "数据状态": self.data_status,
                "数据缺失字段": list(self.missing_fields),
                "净值口径": self.nav_basis,
                "acc_nav_research_only": self.acc_nav_research_only,
                "申购平台/销售渠道": self.channel,
            }
        )
        return result

    def __getitem__(self, key: str) -> object:
        return self.as_dict()[key]


def _coerce_input(value: DailyRecomputeInput | Mapping[str, object]) -> DailyRecomputeInput:
    if isinstance(value, DailyRecomputeInput):
        return value
    if isinstance(value, Mapping):
        return DailyRecomputeInput.from_mapping(value)
    return DailyRecomputeInput()


def _finite_number(value: object) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        number = Decimal(str(value).strip())
    except (AttributeError, InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _non_empty_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def _parse_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    else:
        return None
    try:
        offset = parsed.utcoffset()
    except (AttributeError, ValueError, TypeError):
        return None
    return parsed if parsed.tzinfo is not None and offset is not None else None


def _parse_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return None
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def _aware_datetime(
    value: object,
    field_name: str,
    issues: _Issues,
    cutoff: datetime | None = None,
    *,
    required: bool = True,
) -> datetime | None:
    if value is _MISSING or value is None or value == "":
        if required:
            issues.add(
                f"{_reason_prefix(field_name)}_MISSING_OR_INVALID_TIME", field_name
            )
        return None
    parsed = _parse_datetime(value)
    if parsed is None:
        if isinstance(value, datetime) and value.tzinfo is None:
            issues.add(f"{_reason_prefix(field_name)}_TIMEZONE_MISSING", field_name)
        else:
            issues.add(f"{_reason_prefix(field_name)}_INVALID_TIME", field_name)
        return None
    if cutoff is not None and parsed > cutoff:
        issues.add(f"{_reason_prefix(field_name)}_AFTER_CUTOFF", field_name)
        return None
    return parsed


def _optional_aware_datetime(
    value: object,
    field_name: str,
    issues: _Issues,
    cutoff: datetime | None = None,
) -> tuple[datetime | None, bool]:
    if value is _MISSING:
        return None, True
    parsed = _aware_datetime(value, field_name, issues, cutoff)
    return parsed, parsed is not None


def _source_cycle_delta(
    category: str,
    value: object,
    field_name: str,
    issues: _Issues,
) -> timedelta | None:
    source_cycle = _as_mapping(value)
    period = _finite_number(_get(source_cycle, "period_days", "days", "period"))
    unit = _non_empty_text(_get(source_cycle, "unit", "period_unit"))
    seconds_per_unit = (
        _SOURCE_CYCLE_UNIT_SECONDS.get(unit.lower()) if unit is not None else None
    )
    if period is None or period <= 0 or seconds_per_unit is None:
        issues.add(
            f"EVIDENCE_{category.upper()}_SOURCE_CYCLE_NOT_CALCULABLE",
            field_name,
        )
        return None
    try:
        seconds = float(period * Decimal(seconds_per_unit))
        if not math.isfinite(seconds):
            raise OverflowError
        return timedelta(seconds=seconds)
    except (OverflowError, ValueError):
        issues.add(
            f"EVIDENCE_{category.upper()}_SOURCE_CYCLE_NOT_CALCULABLE",
            field_name,
        )
        return None


def _required_number(
    mapping: Mapping[str, object],
    names: tuple[str, ...],
    field_name: str,
    issues: _Issues,
    *,
    nonnegative: bool = False,
    positive: bool = False,
) -> Decimal | None:
    value = _get(mapping, *names)
    number = _finite_number(value)
    if number is None:
        issues.add(
            f"{_reason_prefix(field_name)}_NON_FINITE_OR_INVALID_NUMBER", field_name
        )
        return None
    if nonnegative and number < 0:
        issues.add(f"{_reason_prefix(field_name)}_NEGATIVE", field_name)
        return None
    if positive and number <= 0:
        issues.add(f"{_reason_prefix(field_name)}_NOT_POSITIVE", field_name)
        return None
    return number


def _required_text(
    mapping: Mapping[str, object],
    names: tuple[str, ...],
    field_name: str,
    issues: _Issues,
) -> str | None:
    value = _non_empty_text(_get(mapping, *names))
    if value is None:
        issues.add(f"{_reason_prefix(field_name)}_MISSING_OR_INVALID_TEXT", field_name)
    return value


def _valid_day_marker(
    value: object,
    field_name: str,
    issues: _Issues,
) -> bool:
    if _non_empty_text(value) is not None or _parse_date(value) is not None:
        return True
    if isinstance(value, datetime):
        return _aware_datetime(value, field_name, issues) is not None
    issues.add(f"{_reason_prefix(field_name)}_MISSING_OR_INVALID", field_name)
    return False


def _required_bool(
    mapping: Mapping[str, object],
    names: tuple[str, ...],
    field_name: str,
    issues: _Issues,
) -> bool:
    value = _get(mapping, *names)
    if type(value) is not bool:
        issues.add(f"{_reason_prefix(field_name)}_UNKNOWN", field_name)
        return False
    if not value:
        issues.add(f"{_reason_prefix(field_name)}_FALSE", field_name)
    return value


def _decision_times(inp: DailyRecomputeInput, issues: _Issues) -> tuple[datetime | None, datetime | None]:
    decision = _as_mapping(inp.decision)
    decision_dt = _aware_datetime(
        _get(decision, "decision_datetime"),
        "decision.decision_datetime",
        issues,
    )
    cutoff = _aware_datetime(
        _get(decision, "decision_cutoff_datetime"),
        "decision.decision_cutoff_datetime",
        issues,
    )
    if decision_dt is not None and cutoff is not None and cutoff < decision_dt:
        issues.add("DECISION_CUTOFF_BEFORE_DECISION", "decision.decision_cutoff_datetime")
    trigger = _get(decision, "trigger")
    if trigger != "recompute":
        issues.add("DECISION_TRIGGER_NOT_RECOMPUTE", "decision.trigger")
    return decision_dt, cutoff


def _validate_nav(
    inp: DailyRecomputeInput,
    cutoff: datetime | None,
    issues: _Issues,
) -> bool:
    nav = _as_mapping(inp.nav)
    ok = True
    if _parse_date(_get(nav, "nav_date")) is None:
        issues.add("NAV_DATE_MISSING_OR_INVALID", "nav.nav_date")
        ok = False
    if _aware_datetime(
        _get(nav, "visible_datetime"), "nav.visible_datetime", issues, cutoff
    ) is None:
        ok = False
    if (
        _required_number(
            nav, ("nav_value", "unit_nav", "nav"), "nav.nav_value", issues, positive=True
        )
        is None
    ):
        ok = False
    basis = _required_text(nav, ("nav_basis",), "nav.nav_basis", issues)
    if basis == RESEARCH_ONLY_NAV_BASIS or basis in {
        "acc_nav",
        "adjusted_nav_research_only",
    }:
        issues.add("NAV_RESEARCH_ONLY_BASIS_NOT_EXECUTION", "nav.nav_basis")
        ok = False
    elif basis != "unit_nav":
        evidenced = _get(nav, "execution_basis_evidenced")
        reference = _non_empty_text(
            _get(nav, "execution_basis_reference", "source_checksum_or_reference")
        )
        if evidenced is not True or reference is None:
            issues.add("NAV_EXECUTION_BASIS_NOT_EVIDENCED", "nav.nav_basis")
            ok = False
    if _required_text(
        nav, ("source_identity",), "nav.source_identity", issues
    ) is None:
        ok = False
    if _required_text(
        nav,
        ("source_checksum_or_reference", "checksum", "reference"),
        "nav.source_checksum_or_reference",
        issues,
    ) is None:
        ok = False
    acc_nav = _get(nav, "acc_nav_research_only")
    if acc_nav is not _MISSING and acc_nav is not None and _finite_number(acc_nav) is None:
        # This is diagnostic-only, but an explicitly malformed value is kept visible.
        issues.add("NAV_ACC_NAV_RESEARCH_ONLY_INVALID_DIAGNOSTIC", "nav.acc_nav_research_only")
    return ok


def _validate_evidence_record(
    category: str,
    value: object,
    cutoff: datetime | None,
    issues: _Issues,
) -> bool:
    prefix = f"strict_data_evidence.{category}"
    record = _as_mapping(value)
    if not record:
        issues.add(f"EVIDENCE_{category.upper()}_MISSING", prefix)
        return False
    ok = True
    status = _get(record, "evidence_status", "status", "complete")
    if status is not _MISSING and status != "complete":
        issues.add(f"EVIDENCE_{category.upper()}_NOT_COMPLETE", prefix)
        ok = False
    for names, field_name in (
        (("source_identity", "source_id"), "source_identity"),
        (("timezone", "timezone_name"), "timezone"),
        (("revision_semantics", "revision_policy"), "revision_semantics"),
        (("source_checksum_or_reference", "checksum", "reference"), "source_checksum_or_reference"),
    ):
        if _non_empty_text(_get(record, *names)) is None:
            issues.add(
                f"EVIDENCE_{category.upper()}_{_reason_prefix(field_name)}_MISSING",
                f"{prefix}.{field_name}",
            )
            ok = False
    visible = _aware_datetime(
        _get(record, "visible_datetime"), f"{prefix}.visible_datetime", issues, cutoff
    )
    if visible is None:
        ok = False
    effective, effective_valid = _optional_aware_datetime(
        _get(record, "effective_datetime", "effective"),
        f"{prefix}.effective_datetime",
        issues,
    )
    available, available_valid = _optional_aware_datetime(
        _get(record, "available_datetime", "available"),
        f"{prefix}.available_datetime",
        issues,
        cutoff,
    )
    expiry, expiry_valid = _optional_aware_datetime(
        _get(record, "expiry_datetime", "expiry"),
        f"{prefix}.expiry_datetime",
        issues,
    )
    if not (effective_valid and available_valid and expiry_valid):
        ok = False
    has_refresh_evidence = False
    source_cycle_delta: timedelta | None = None
    source_cycle = _get(record, "source_cycle")
    if isinstance(source_cycle, Mapping):
        source_cycle_delta = _source_cycle_delta(
            category, source_cycle, f"{prefix}.source_cycle", issues
        )
        if source_cycle_delta is not None:
            has_refresh_evidence = True
        else:
            ok = False
    elif source_cycle is not _MISSING:
        issues.add(
            f"EVIDENCE_{category.upper()}_SOURCE_CYCLE_NOT_STRUCTURED",
            f"{prefix}.source_cycle",
        )
        ok = False

    expected_update = _get(
        record, "expected_update_datetime", "next_expected_update_datetime"
    )
    expected_update_datetime: datetime | None = None
    if expected_update is not _MISSING:
        expected_update_datetime = _aware_datetime(
            expected_update,
            f"{prefix}.expected_update_datetime",
            issues,
        )
        if expected_update_datetime is not None:
            has_refresh_evidence = True

    trading_day = _as_mapping(_get(record, "trading_day_evidence"))
    if trading_day:
        calendar_identity = _non_empty_text(
            _get(trading_day, "calendar_identity", "calendar")
        )
        last_completed = _aware_datetime(
            _get(trading_day, "last_completed_datetime"),
            f"{prefix}.trading_day_evidence.last_completed_datetime",
            issues,
            cutoff,
        )
        next_expected = _aware_datetime(
            _get(trading_day, "next_expected_datetime"),
            f"{prefix}.trading_day_evidence.next_expected_datetime",
            issues,
            cutoff,
        )
        if calendar_identity is None or last_completed is None or next_expected is None:
            issues.add(
                f"EVIDENCE_{category.upper()}_TRADING_DAY_NOT_CALCULABLE",
                f"{prefix}.trading_day_evidence",
            )
            ok = False
        else:
            has_refresh_evidence = True

    if not has_refresh_evidence:
        issues.add(
            f"EVIDENCE_{category.upper()}_REFRESH_RULE_MISSING_OR_NOT_CALCULABLE",
            prefix,
        )
        ok = False
    if effective is not None and available is not None and effective > available:
        issues.add(f"EVIDENCE_{category.upper()}_EFFECTIVE_AFTER_AVAILABLE", prefix)
        ok = False
    if visible is not None and available is not None and visible < available:
        issues.add(f"EVIDENCE_{category.upper()}_VISIBLE_BEFORE_AVAILABLE", prefix)
        ok = False
    if expiry is not None and cutoff is not None and expiry <= cutoff:
        issues.add(f"EVIDENCE_{category.upper()}_EXPIRED", prefix)
        ok = False
    freshness_boundary = expiry or expected_update_datetime
    if freshness_boundary is None and source_cycle_delta is not None:
        anchor = available or visible
        if anchor is None:
            issues.add(
                f"EVIDENCE_{category.upper()}_FRESHNESS_BOUNDARY_MISSING_OR_NOT_CALCULABLE",
                prefix,
            )
            ok = False
        else:
            freshness_boundary = anchor + source_cycle_delta
    if freshness_boundary is None:
        issues.add(
            f"EVIDENCE_{category.upper()}_FRESHNESS_BOUNDARY_MISSING_OR_NOT_CALCULABLE",
            prefix,
        )
        ok = False
    elif cutoff is not None and freshness_boundary <= cutoff:
        issues.add(
            f"EVIDENCE_{category.upper()}_FRESHNESS_BOUNDARY_EXPIRED",
            prefix,
        )
        ok = False
    return ok


def _channel_rule_freshness(
    inp: DailyRecomputeInput,
    cutoff: datetime | None,
    issues: _Issues,
) -> bool:
    """Require independently usable, seven-day channel-rule timing evidence."""

    channel = _as_mapping(inp.channel)
    evidence = _as_mapping(inp.strict_data_evidence)
    channel_evidence = _as_mapping(evidence.get("channel_rule"))
    if cutoff is None:
        issues.add("CHANNEL_RULE_CUTOFF_MISSING", "decision.decision_cutoff_datetime")
        return False

    ok = True
    parsed: dict[str, datetime | None] = {}
    for label, names in (
        ("EFFECTIVE", ("effective_datetime", "effective")),
        ("AVAILABLE", ("available_datetime", "available")),
        ("VISIBLE", ("visible_datetime",)),
    ):
        value = _get(channel, *names)
        if value is _MISSING:
            value = _get(channel_evidence, *names)
        parsed[label] = _aware_datetime(
            value,
            f"channel.{names[0]}",
            issues,
            cutoff,
        )
        if parsed[label] is None:
            issues.add(
                f"CHANNEL_RULE_{label}_TIME_MISSING_OR_INVALID",
                f"channel.{names[0]}",
            )
            ok = False
            continue
        if cutoff - parsed[label] > CHANNEL_RULE_MAX_AGE:
            issues.add(
                f"CHANNEL_RULE_{label}_OLDER_THAN_7_DAYS",
                f"channel.{names[0]}",
            )
            ok = False

    effective = parsed["EFFECTIVE"]
    available = parsed["AVAILABLE"]
    if effective is not None and available is not None and effective > available:
        issues.add("CHANNEL_RULE_EFFECTIVE_AFTER_AVAILABLE", "channel.effective_datetime")
        ok = False
    return ok


def _purchase_trading_day_freshness(
    inp: DailyRecomputeInput,
    cutoff: datetime | None,
    issues: _Issues,
) -> bool:
    """Require a calculable age against the verified channel trading calendar."""

    purchase = _as_mapping(inp.purchase)
    trading = _as_mapping(_get(purchase, "trading_day_evidence"))
    ok = True
    calendar_identity = _non_empty_text(
        _get(trading, "calendar_identity", "calendar")
    )
    if calendar_identity is None:
        issues.add(
            "PURCHASE_STATUS_TRADING_CALENDAR_MISSING",
            "purchase.trading_day_evidence.calendar_identity",
        )
        ok = False
    age = _get(
        trading,
        "completed_trading_day_age",
        "verified_channel_trading_day_age",
        "trading_day_age",
    )
    if type(age) is not int or isinstance(age, bool) or age < 0:
        issues.add(
            "PURCHASE_STATUS_TRADING_DAY_AGE_MISSING_OR_INVALID",
            "purchase.trading_day_evidence.completed_trading_day_age",
        )
        ok = False
    elif age > PURCHASE_STATUS_MAX_TRADING_DAY_AGE:
        issues.add(
            "PURCHASE_STATUS_OLDER_THAN_ONE_VERIFIED_TRADING_DAY",
            "purchase.trading_day_evidence.completed_trading_day_age",
        )
        ok = False
    if (
        _aware_datetime(
            _get(trading, "last_completed_datetime"),
            "purchase.trading_day_evidence.last_completed_datetime",
            issues,
            cutoff,
        )
        is None
    ):
        ok = False
    next_expected = _get(trading, "next_expected_datetime")
    if (
        _aware_datetime(
            next_expected,
            "purchase.trading_day_evidence.next_expected_datetime",
            issues,
        )
        is None
    ):
        ok = False
    return ok


def _gate_contract_ready(inp: DailyRecomputeInput, issues: _Issues) -> bool:
    runtime = _as_mapping(inp.runtime_state)
    ok = _required_bool(runtime, ("contract_ready",), "runtime.contract_ready", issues)
    if _get(runtime, "contract_id") != EXPECTED_CONTRACT_ID:
        issues.add("CONTRACT_ID_MISMATCH_OR_MISSING", "runtime.contract_id")
        ok = False
    if _get(runtime, "contract_version") != EXPECTED_CONTRACT_VERSION:
        issues.add("CONTRACT_VERSION_MISMATCH_OR_MISSING", "runtime.contract_version")
        ok = False
    contract_hash = _get(runtime, "contract_sha256")
    if not isinstance(contract_hash, str) or contract_hash.lower() != EXPECTED_CONTRACT_SHA256:
        issues.add("CONTRACT_SHA256_MISMATCH_OR_MISSING", "runtime.contract_sha256")
        ok = False
    return ok


def _gate_code_ready(inp: DailyRecomputeInput, issues: _Issues) -> bool:
    runtime = _as_mapping(inp.runtime_state)
    fund = _as_mapping(inp.fund)
    ok = _required_bool(runtime, ("code_ready",), "runtime.code_ready", issues)
    fund_code = _get(fund, "fund_code")
    if not isinstance(fund_code, str) or fund_code not in ALLOWED_FUND_CODES:
        issues.add("FUND_CODE_NOT_ALLOWED", "fund.fund_code")
        ok = False
    if _required_text(fund, ("fund_name",), "fund.fund_name", issues) is None:
        ok = False
    return ok


def _gate_budget_confirmed(inp: DailyRecomputeInput, issues: _Issues) -> bool:
    budget = _as_mapping(inp.budget)
    ok = True
    explicit = _get(budget, "budget_confirmed")
    if explicit is not _MISSING:
        if type(explicit) is not bool:
            issues.add("BUDGET_CONFIRMED_UNKNOWN", "budget.budget_confirmed")
            ok = False
        elif not explicit:
            issues.add("BUDGET_CONFIRMED_FALSE", "budget.budget_confirmed")
            ok = False
    if _required_number(
        budget, ("change_amount",), "budget.change_amount", issues
    ) is None:
        ok = False
    balance = _required_number(
        budget, ("balance",), "budget.balance", issues, nonnegative=True
    )
    remaining = _required_number(
        budget,
        ("remaining_allocation_balance",),
        "budget.remaining_allocation_balance",
        issues,
        nonnegative=True,
    )
    if balance is not None and balance <= 0:
        issues.add("BUDGET_BALANCE_ZERO", "budget.balance")
        ok = False
    if remaining is not None and remaining <= 0:
        issues.add("BUDGET_REMAINING_BALANCE_ZERO", "budget.remaining_allocation_balance")
        ok = False
    if balance is not None and remaining is not None and remaining > balance:
        issues.add("BUDGET_REMAINING_EXCEEDS_BALANCE", "budget.remaining_allocation_balance")
        ok = False
    decision_issues = _Issues()
    _, cutoff = _decision_times(inp, decision_issues)
    if decision_issues.reasons:
        issues.extend(decision_issues)
        ok = False
    for names, field_name in (
        (("balance_as_of_datetime",), "budget.balance_as_of_datetime"),
        (("user_confirmed_at",), "budget.user_confirmed_at"),
    ):
        if _aware_datetime(_get(budget, *names), field_name, issues, cutoff) is None:
            ok = False
    return ok


def _gate_duration_valid(inp: DailyRecomputeInput, issues: _Issues) -> bool:
    budget = _as_mapping(inp.budget)
    ok = True
    explicit = _get(budget, "duration_valid")
    if explicit is not _MISSING:
        if type(explicit) is not bool:
            issues.add("DURATION_VALID_UNKNOWN", "budget.duration_valid")
            ok = False
        elif not explicit:
            issues.add("DURATION_VALID_FALSE", "budget.duration_valid")
            ok = False
    duration = _get(budget, "allocation_duration_calendar_days")
    if type(duration) is not int or isinstance(duration, bool) or duration <= 0:
        issues.add(
            "BUDGET_ALLOCATION_DURATION_INVALID", "budget.allocation_duration_calendar_days"
        )
        ok = False
    start_issues = _Issues()
    start = _aware_datetime(
        _get(budget, "allocation_start_datetime"),
        "budget.allocation_start_datetime",
        start_issues,
    )
    if start is None:
        issues.extend(start_issues)
        ok = False
    decision_issues = _Issues()
    decision_dt, cutoff = _decision_times(inp, decision_issues)
    if decision_issues.reasons:
        issues.extend(decision_issues)
        ok = False
    if start is not None and decision_dt is not None and isinstance(duration, int):
        end = start + timedelta(days=duration)
        if decision_dt < start or decision_dt >= end:
            issues.add("BUDGET_ALLOCATION_DURATION_EXPIRED", "budget.allocation_duration_calendar_days")
            ok = False
    if cutoff is not None and decision_dt is not None and cutoff < decision_dt:
        ok = False
    return ok


def _gate_cash_fresh_and_sufficient(inp: DailyRecomputeInput, issues: _Issues) -> bool:
    cash = _as_mapping(inp.cash)
    candidate = _as_mapping(inp.contract_candidate)
    ok = True
    for key, path in (
        ("cash_fresh_and_sufficient", "cash.cash_fresh_and_sufficient"),
        ("fresh", "cash.fresh"),
        ("sufficient", "cash.sufficient"),
    ):
        if key in cash:
            if type(cash[key]) is not bool:
                issues.add(f"{_reason_prefix(path)}_UNKNOWN", path)
                ok = False
            elif not cash[key]:
                issues.add(f"{_reason_prefix(path)}_FALSE", path)
                ok = False
    if (
        _required_number(
            cash, ("confirmed_flow_amount",), "cash.confirmed_flow_amount", issues
        )
        is None
    ):
        ok = False
    available = _required_number(
        cash,
        ("available_cash",),
        "cash.available_cash",
        issues,
        nonnegative=True,
    )
    if available is None:
        ok = False
    elif available <= 0:
        issues.add("CASH_AVAILABLE_ZERO", "cash.available_cash")
        ok = False
    candidate_amount = _required_number(
        candidate,
        ("candidate_amount", "recommendation_amount"),
        "contract_candidate.candidate_amount",
        issues,
        nonnegative=True,
    )
    candidate_cash_flow = _required_number(
        candidate,
        ("candidate_cash_flow", "cash_flow"),
        "contract_candidate.candidate_cash_flow",
        issues,
        nonnegative=True,
    )
    known_cash_fee = _required_number(
        candidate,
        ("known_cash_fee", "cash_fee"),
        "contract_candidate.known_cash_fee",
        issues,
        nonnegative=True,
    )
    source = _get(candidate, "source")
    if source != CONTRACT_CANDIDATE_SOURCE:
        issues.add(
            "CONTRACT_CANDIDATE_SOURCE_INVALID",
            "contract_candidate.source",
        )
        ok = False
    if (
        candidate_amount is None
        or candidate_cash_flow is None
        or known_cash_fee is None
        or available is None
    ):
        ok = False
    elif candidate_cash_flow < candidate_amount:
        issues.add(
            "CONTRACT_CANDIDATE_CASH_FLOW_BELOW_CANDIDATE_AMOUNT",
            "contract_candidate.candidate_cash_flow",
        )
        ok = False
    elif available < candidate_cash_flow + known_cash_fee:
        issues.add(
            "CASH_BELOW_CANDIDATE_FLOW_PLUS_KNOWN_FEE",
            "cash.available_cash",
        )
        ok = False
    authority = _required_text(cash, ("authority",), "cash.authority", issues)
    if authority is None:
        ok = False
    decision_issues = _Issues()
    _, cutoff = _decision_times(inp, decision_issues)
    if decision_issues.reasons:
        issues.extend(decision_issues)
        ok = False
    cash_expiry, cash_expiry_valid = _optional_aware_datetime(
        _get(cash, "expiry_datetime", "valid_until_datetime", "cash_expiry_datetime"),
        "cash.expiry_datetime",
        issues,
    )
    if not cash_expiry_valid:
        ok = False
    if cash_expiry is not None and cutoff is not None and cash_expiry <= cutoff:
        issues.add("CASH_FRESHNESS_BOUNDARY_EXPIRED", "cash.expiry_datetime")
        ok = False
    decision_day_start = (
        cutoff.replace(hour=0, minute=0, second=0, microsecond=0)
        if cutoff is not None
        else None
    )
    for names, field_name in (
        (("flow_as_of_datetime",), "cash.flow_as_of_datetime"),
        (("flow_confirmed_at",), "cash.flow_confirmed_at"),
        (("as_of_datetime",), "cash.as_of_datetime"),
        (("human_confirmed_at",), "cash.human_confirmed_at"),
    ):
        timestamp = _aware_datetime(_get(cash, *names), field_name, issues, cutoff)
        if timestamp is None:
            ok = False
        elif decision_day_start is not None and timestamp < decision_day_start:
            issues.add("CASH_FRESHNESS_BOUNDARY_EXPIRED", field_name)
            ok = False
    return ok


def _gate_data_fresh_and_visible(inp: DailyRecomputeInput, issues: _Issues) -> bool:
    ok = True
    decision_issues = _Issues()
    _, cutoff = _decision_times(inp, decision_issues)
    if decision_issues.reasons:
        issues.extend(decision_issues)
        ok = False
    if not _validate_nav(inp, cutoff, issues):
        ok = False
    evidence = _as_mapping(inp.strict_data_evidence)
    categories = (
        "nav",
        "purchase_status",
        "channel_rule",
        "cn_market",
        "overseas_market",
        "fx",
        "macro",
        "corporate_action",
    )
    for category in categories:
        if not _validate_evidence_record(
            category, evidence.get(category), cutoff, issues
        ):
            ok = False
    if not _channel_rule_freshness(inp, cutoff, issues):
        ok = False
    if not _purchase_trading_day_freshness(inp, cutoff, issues):
        ok = False
    direct = _get(evidence, "data_fresh_and_visible")
    if direct is not _MISSING and type(direct) is not bool:
        issues.add("DATA_FRESH_AND_VISIBLE_UNKNOWN", "strict_data_evidence.data_fresh_and_visible")
        ok = False
    elif direct is False:
        issues.add("DATA_FRESH_AND_VISIBLE_FALSE", "strict_data_evidence.data_fresh_and_visible")
        ok = False
    return ok


def _gate_corporate_action_valid(inp: DailyRecomputeInput, issues: _Issues) -> bool:
    action = _as_mapping(inp.corporate_action)
    ok = True
    direct = _get(action, "corporate_action_semantics_valid", "valid")
    if direct is not _MISSING and type(direct) is not bool:
        issues.add("CORPORATE_ACTION_VALID_UNKNOWN", "corporate_action.valid")
        ok = False
    elif direct is False:
        issues.add("CORPORATE_ACTION_VALID_FALSE", "corporate_action.valid")
        ok = False
    status = _get(action, "semantic_status", "status")
    if status != "complete":
        issues.add("CORPORATE_ACTION_SEMANTICS_NOT_COMPLETE", "corporate_action.status")
        ok = False
    event_type = _get(action, "event_type")
    if event_type not in _KNOWN_CORPORATE_EVENT_TYPES:
        issues.add("CORPORATE_ACTION_EVENT_TYPE_UNKNOWN", "corporate_action.event_type")
        ok = False
    treatment = _get(action, "cash_or_reinvestment", "treatment")
    if treatment not in _KNOWN_CORPORATE_TREATMENTS:
        issues.add("CORPORATE_ACTION_TREATMENT_UNKNOWN", "corporate_action.treatment")
        ok = False
    decision_issues = _Issues()
    _, cutoff = _decision_times(inp, decision_issues)
    if decision_issues.reasons:
        issues.extend(decision_issues)
        ok = False
    for names, field_name in (
        (("effective_datetime", "effective_date"), "corporate_action.effective_datetime"),
        (("visible_datetime",), "corporate_action.visible_datetime"),
    ):
        if _aware_datetime(_get(action, *names), field_name, issues, cutoff) is None:
            ok = False
    settlement = _get(action, "settlement_datetime", "cash_arrival_datetime")
    settlement_semantics = _non_empty_text(
        _get(action, "settlement_semantics")
    )
    if settlement is _MISSING and settlement_semantics is None:
        issues.add(
            "CORPORATE_ACTION_SETTLEMENT_SEMANTICS_MISSING",
            "corporate_action.settlement_datetime",
        )
        ok = False
    elif settlement is None:
        issues.add(
            "CORPORATE_ACTION_SETTLEMENT_TIME_MISSING_OR_INVALID",
            "corporate_action.settlement_datetime",
        )
        ok = False
    elif settlement is not _MISSING:
        if _aware_datetime(
            settlement, "corporate_action.settlement_datetime", issues, cutoff
        ) is None:
            ok = False
    if _required_text(
        action, ("source_identity",), "corporate_action.source_identity", issues
    ) is None:
        ok = False
    if _required_text(
        action,
        ("source_checksum_or_reference", "checksum", "reference"),
        "corporate_action.source_checksum_or_reference",
        issues,
    ) is None:
        ok = False
    return ok


def _channel_identity(channel: Mapping[str, object]) -> str | None:
    return _non_empty_text(_get(channel, "channel", "channel_id", "platform", "sales_channel"))


def _gate_channel_rules_valid(inp: DailyRecomputeInput, issues: _Issues) -> bool:
    channel = _as_mapping(inp.channel)
    ok = True
    direct = _get(channel, "channel_rules_valid", "valid")
    if direct is not _MISSING and type(direct) is not bool:
        issues.add("CHANNEL_RULES_VALID_UNKNOWN", "channel.valid")
        ok = False
    elif direct is False:
        issues.add("CHANNEL_RULES_VALID_FALSE", "channel.valid")
        ok = False
    identity = _channel_identity(channel)
    if identity is None:
        issues.add("CHANNEL_IDENTITY_MISSING", "channel.channel")
        ok = False
    fund_code = _get(channel, "fund_code")
    input_code = _get(_as_mapping(inp.fund), "fund_code")
    if fund_code is not _MISSING and fund_code != input_code:
        issues.add("CHANNEL_FUND_BINDING_MISMATCH", "channel.fund_code")
        ok = False
    decision_issues = _Issues()
    _, cutoff = _decision_times(inp, decision_issues)
    if decision_issues.reasons:
        issues.extend(decision_issues)
        ok = False
    if not _channel_rule_freshness(inp, cutoff, issues):
        ok = False
    effective = _aware_datetime(
        _get(channel, "effective_datetime", "effective"),
        "channel.effective_datetime",
        issues,
    )
    available = _aware_datetime(
        _get(channel, "available_datetime", "available"),
        "channel.available_datetime",
        issues,
        cutoff,
    )
    expiry = _aware_datetime(
        _get(channel, "expiry_datetime", "expiry"),
        "channel.expiry_datetime",
        issues,
    )
    if effective is None or available is None or expiry is None:
        ok = False
    else:
        if effective > available:
            issues.add("CHANNEL_EFFECTIVE_AFTER_AVAILABLE", "channel.effective_datetime")
            ok = False
        if cutoff is not None and expiry <= cutoff:
            issues.add("CHANNEL_RULE_EXPIRED", "channel.expiry_datetime")
            ok = False
    if _required_text(
        channel,
        ("source_identity", "channel_rule_source_identity"),
        "channel.source_identity",
        issues,
    ) is None:
        ok = False
    if _required_text(
        channel,
        ("source_checksum_or_reference", "checksum", "reference"),
        "channel.source_checksum_or_reference",
        issues,
    ) is None:
        ok = False
    for names, field_name in (
        (("cutoff_datetime", "cutoff"), "channel.cutoff_datetime"),
        (("confirmation_datetime", "confirmation_day"), "channel.confirmation_day"),
        (("settlement_datetime", "settlement_day"), "channel.settlement_day"),
    ):
        value = _get(channel, *names)
        if field_name.endswith("confirmation_day") or field_name.endswith("settlement_day"):
            if not _valid_day_marker(value, field_name, issues):
                ok = False
        elif _aware_datetime(value, field_name, issues, required=True) is None:
            ok = False
    nav_basis = _get(_as_mapping(inp.nav), "nav_basis")
    confirmation_basis = _required_text(
        channel,
        ("confirmation_nav_basis", "nav_basis"),
        "channel.confirmation_nav_basis",
        issues,
    )
    if confirmation_basis == RESEARCH_ONLY_NAV_BASIS:
        issues.add("CHANNEL_CONFIRMATION_NAV_RESEARCH_ONLY", "channel.confirmation_nav_basis")
        ok = False
    if confirmation_basis is not None and nav_basis is not _MISSING and confirmation_basis != nav_basis:
        issues.add("CHANNEL_NAV_BASIS_MISMATCH", "channel.confirmation_nav_basis")
        ok = False
    return ok


def _gate_purchase_open(inp: DailyRecomputeInput, issues: _Issues) -> bool:
    purchase = _as_mapping(inp.purchase)
    channel = _as_mapping(inp.channel)
    ok = True
    direct = _get(purchase, "purchase_open")
    if direct is not _MISSING and type(direct) is not bool:
        issues.add("PURCHASE_OPEN_UNKNOWN", "purchase.purchase_open")
        ok = False
    elif direct is False:
        issues.add("PURCHASE_OPEN_FALSE", "purchase.purchase_open")
        ok = False
    status = _get(purchase, "status", "canonical_status")
    if status != "OPEN":
        issues.add("PURCHASE_STATUS_NOT_OPEN", "purchase.status")
        ok = False
    identity = _channel_identity(channel)
    purchase_channel = _non_empty_text(
        _get(purchase, "channel", "channel_id", "platform")
    )
    if purchase_channel is None:
        issues.add("PURCHASE_CHANNEL_MISSING", "purchase.channel")
        ok = False
    elif identity is not None and purchase_channel != identity:
        issues.add("PURCHASE_CHANNEL_BINDING_MISMATCH", "purchase.channel")
        ok = False
    decision_issues = _Issues()
    _, cutoff = _decision_times(inp, decision_issues)
    if decision_issues.reasons:
        issues.extend(decision_issues)
        ok = False
    if not _purchase_trading_day_freshness(inp, cutoff, issues):
        ok = False
    visible = _aware_datetime(
        _get(purchase, "visible_datetime"),
        "purchase.visible_datetime",
        issues,
        cutoff,
    )
    expiry = _aware_datetime(
        _get(purchase, "expiry_datetime", "valid_until_datetime", "expiry"),
        "purchase.expiry_datetime",
        issues,
    )
    if visible is None or expiry is None:
        ok = False
    elif cutoff is not None and expiry <= cutoff:
        issues.add("PURCHASE_STATUS_EXPIRED", "purchase.expiry_datetime")
        ok = False
    if _required_text(
        purchase, ("source_identity", "source_id"), "purchase.source_identity", issues
    ) is None:
        ok = False
    if _required_text(
        purchase,
        ("source_checksum_or_reference", "checksum", "reference"),
        "purchase.source_checksum_or_reference",
        issues,
    ) is None:
        ok = False
    return ok


def _gate_fee_known(inp: DailyRecomputeInput, issues: _Issues) -> bool:
    channel = _as_mapping(inp.channel)
    ok = True
    direct = _get(channel, "fee_known")
    if direct is not _MISSING:
        if type(direct) is not bool:
            issues.add("FEE_KNOWN_UNKNOWN", "channel.fee_known")
            ok = False
        elif not direct:
            issues.add("FEE_KNOWN_FALSE", "channel.fee_known")
            ok = False
    if (
        _required_number(
            channel, ("fee_rate",), "channel.fee_rate", issues, nonnegative=True
        )
        is None
    ):
        ok = False
    status = _get(channel, "fee_evidence_status", "fee_status")
    if status != "complete":
        issues.add("FEE_EVIDENCE_NOT_COMPLETE", "channel.fee_evidence_status")
        ok = False
    semantics = _get(channel, "fee_cash_semantics", "cash_cost_semantics")
    if semantics not in _KNOWN_FEE_CASH_SEMANTICS:
        issues.add("FEE_CASH_SEMANTICS_UNKNOWN", "channel.fee_cash_semantics")
        ok = False
    duplicate_checked = _get(channel, "fee_double_counting_checked")
    if duplicate_checked is not True:
        issues.add("FEE_DOUBLE_COUNTING_NOT_VERIFIED", "channel.fee_double_counting_checked")
        ok = False
    return ok


def _gate_limits_known(inp: DailyRecomputeInput, issues: _Issues) -> bool:
    channel = _as_mapping(inp.channel)
    ok = True
    direct = _get(channel, "limits_known")
    if direct is not _MISSING:
        if type(direct) is not bool:
            issues.add("LIMITS_KNOWN_UNKNOWN", "channel.limits_known")
            ok = False
        elif not direct:
            issues.add("LIMITS_KNOWN_FALSE", "channel.limits_known")
            ok = False
    if (
        _required_number(
            channel,
            ("channel_minimum_amount", "minimum_amount", "purchase_minimum"),
            "channel.channel_minimum_amount",
            issues,
            nonnegative=True,
        )
        is None
    ):
        ok = False
    if (
        _required_number(
            channel,
            ("applicable_limit", "limit"),
            "channel.applicable_limit",
            issues,
            nonnegative=True,
        )
        is None
    ):
        ok = False
    rounding = _get(channel, "rounding_rule", "rounding")
    if rounding not in _KNOWN_ROUNDING_RULES:
        issues.add("LIMITS_ROUNDING_RULE_UNKNOWN", "channel.rounding_rule")
        ok = False
    sharing = _get(channel, "limit_sharing_status", "limits_shared_status")
    if sharing not in _KNOWN_LIMIT_SHARING:
        issues.add("LIMITS_SHARING_STATUS_UNKNOWN", "channel.limit_sharing_status")
        ok = False
    evidence = _get(channel, "limits_evidence_status", "limit_evidence_status")
    if evidence != "complete":
        issues.add("LIMITS_EVIDENCE_NOT_COMPLETE", "channel.limits_evidence_status")
        ok = False
    return ok


def _gate_not_paused(inp: DailyRecomputeInput, issues: _Issues) -> bool:
    pause = _as_mapping(inp.non_scoring_pause)
    direct = _get(pause, "not_paused")
    status = _get(pause, "status", "pause_status")
    if direct is not _MISSING:
        if type(direct) is not bool:
            issues.add("NOT_PAUSED_UNKNOWN", "non_scoring_pause.not_paused")
            return False
        if not direct:
            issues.add("CONTRACT_PAUSED", "non_scoring_pause.not_paused")
            return False
        if status is _MISSING:
            return True
    if status == "ACTIVE":
        return True
    if status == "PAUSED":
        issues.add("CONTRACT_PAUSED", "non_scoring_pause.status")
    else:
        issues.add("NOT_PAUSED_UNKNOWN", "non_scoring_pause.status")
    return False


def evaluate_eligible(
    value: DailyRecomputeInput | Mapping[str, object],
) -> EligibilityResult:
    """Evaluate all twelve eligible gates without short-circuiting."""

    inp = _coerce_input(value)
    gate_functions = {
        "contract_ready": _gate_contract_ready,
        "code_ready": _gate_code_ready,
        "budget_confirmed": _gate_budget_confirmed,
        "duration_valid": _gate_duration_valid,
        "cash_fresh_and_sufficient": _gate_cash_fresh_and_sufficient,
        "data_fresh_and_visible": _gate_data_fresh_and_visible,
        "corporate_action_semantics_valid": _gate_corporate_action_valid,
        "channel_rules_valid": _gate_channel_rules_valid,
        "purchase_open": _gate_purchase_open,
        "fee_known": _gate_fee_known,
        "limits_known": _gate_limits_known,
        "not_paused": _gate_not_paused,
    }
    gates: dict[str, bool] = {}
    gate_blockers: dict[str, tuple[str, ...]] = {}
    all_reasons = _Issues()
    for gate_name in ELIGIBLE_GATES:
        local = _Issues()
        gates[gate_name] = bool(gate_functions[gate_name](inp, local))
        gate_blockers[gate_name] = tuple(local.reasons)
        all_reasons.extend(local)
    return EligibilityResult(
        eligible=all(gates.values()),
        gates=gates,
        gate_blockers=gate_blockers,
        blocking_reasons=tuple(all_reasons.reasons),
        missing_fields=tuple(all_reasons.missing_fields),
    )


def _diagnostic_snapshot(
    diagnostics: Mapping[str, object],
) -> tuple[dict[str, object], tuple[str, ...]]:
    snapshot = dict(diagnostics)
    missing: list[str] = []
    for name in ("score", "execution_score", "resonance", "model_amount"):
        if name not in snapshot:
            missing.append(f"DIAGNOSTIC_{name.upper()}_MISSING")
        elif _finite_number(snapshot[name]) is None:
            missing.append(f"DIAGNOSTIC_{name.upper()}_MISSING_OR_NON_FINITE")
    snapshot["diagnostic_only"] = True
    snapshot["missing_reasons"] = tuple(missing)
    return snapshot, tuple(missing)


def _recommendation_contract_fields(
    inp: DailyRecomputeInput,
    diagnostics: Mapping[str, object],
) -> dict[str, object]:
    """Keep the frozen row's display fields without turning them into gates."""

    budget = _as_mapping(inp.budget)
    cash = _as_mapping(inp.cash)
    nav = _as_mapping(inp.nav)
    channel = _as_mapping(inp.channel)
    purchase = _as_mapping(inp.purchase)
    action = _as_mapping(inp.corporate_action)
    pause = _as_mapping(inp.non_scoring_pause)
    evidence = _as_mapping(inp.strict_data_evidence)
    evidence_refs = {
        name: _optional(
            _as_mapping(evidence.get(name)),
            "source_checksum_or_reference",
            "checksum",
            "reference",
        )
        for name in (
            "nav",
            "purchase_status",
            "channel_rule",
            "cn_market",
            "overseas_market",
            "fx",
            "macro",
            "corporate_action",
        )
    }
    return {
        "净值日期": _optional(nav, "nav_date"),
        "净值可见时间 (visible_datetime)": _optional(nav, "visible_datetime"),
        "分红/公司行为语义状态": _optional(
            action, "semantic_status", "status"
        ),
        "渠道特定起购额_元": _optional(
            channel, "channel_minimum_amount", "minimum_amount", "purchase_minimum"
        ),
        "渠道特定费率": _optional(channel, "fee_rate"),
        "适用渠道限额": _optional(channel, "applicable_limit", "limit"),
        "渠道截止时间": _optional(channel, "cutoff_datetime", "cutoff"),
        "渠道确认日": _optional(
            channel, "confirmation_datetime", "confirmation_day"
        ),
        "渠道结算日": _optional(channel, "settlement_datetime", "settlement_day"),
        "确认 NAV 口径": _optional(
            channel, "confirmation_nav_basis", "nav_basis"
        ),
        "channel_rule_source_identity": _optional(
            channel, "source_identity", "channel_rule_source_identity"
        ),
        "channel_rule_effective_datetime": _optional(
            channel, "effective_datetime", "effective"
        ),
        "channel_rule_available_datetime": _optional(
            channel, "available_datetime", "available"
        ),
        "channel_rule_expiry_datetime": _optional(
            channel, "expiry_datetime", "expiry"
        ),
        "source_checksum_or_reference": _optional(
            channel, "source_checksum_or_reference", "checksum", "reference"
        ),
        "申购状态": _optional(purchase, "status", "canonical_status"),
        "申购状态有效时间": _optional(
            purchase, "expiry_datetime", "valid_until_datetime", "expiry"
        ),
        "购买起点_元": _optional(
            channel, "channel_minimum_amount", "minimum_amount", "purchase_minimum"
        ),
        "申购费率及现金口径": {
            "fee_rate": _optional(channel, "fee_rate"),
            "cash_semantics": _optional(
                channel, "fee_cash_semantics", "cash_cost_semantics"
            ),
        },
        "市场输入最新日期": diagnostics.get("market_latest_date"),
        "各输入陈旧天数": diagnostics.get("staleness_days"),
        "总资金池变更金额": _optional(budget, "change_amount"),
        "总资金池余额": _optional(budget, "balance"),
        "总资金池余额 as_of_datetime": _optional(
            budget, "balance_as_of_datetime"
        ),
        "总资金池确认时间": _optional(budget, "user_confirmed_at"),
        "本次资金分配自然日天数": _optional(
            budget, "allocation_duration_calendar_days"
        ),
        "本次资金分配剩余余额": _optional(
            budget, "remaining_allocation_balance"
        ),
        "现金流确认金额": _optional(cash, "confirmed_flow_amount"),
        "现金流 as_of_datetime": _optional(cash, "flow_as_of_datetime"),
        "现金流确认时间": _optional(cash, "flow_confirmed_at"),
        "实际可用现金": _optional(cash, "available_cash"),
        "现金 authority": _optional(cash, "authority"),
        "现金 as_of_datetime": _optional(cash, "as_of_datetime"),
        "现金人工确认时间": _optional(cash, "human_confirmed_at"),
        "限额共享状态": _optional(
            channel, "limit_sharing_status", "limits_shared_status"
        ),
        "限额证据状态": _optional(
            channel, "limits_evidence_status", "limit_evidence_status"
        ),
        "暂停状态": _optional(pause, "status", "pause_status"),
        "暂停/恢复原因": _optional(pause, "reason", "pause_reason"),
        "持仓/成本/现金确认截至时间": _optional(
            cash, "human_confirmed_at"
        ),
        "数据来源和校验标识": evidence_refs,
    }


def evaluate_daily_recompute(
    value: DailyRecomputeInput | Mapping[str, object],
) -> DailyRecommendationRow:
    """Produce a pure recommendation row; it never creates a ledger event."""

    inp = _coerce_input(value)
    eligibility = evaluate_eligible(inp)
    decision = _as_mapping(inp.decision)
    fund = _as_mapping(inp.fund)
    runtime = _as_mapping(inp.runtime_state)
    nav = _as_mapping(inp.nav)
    channel = _as_mapping(inp.channel)
    contract_candidate = _as_mapping(inp.contract_candidate)
    decision_dt = _parse_datetime(_get(decision, "decision_datetime"))
    row_date = (
        decision_dt.astimezone(timezone(timedelta(hours=8))).date()
        if decision_dt is not None
        else _parse_date(_get(decision, "decision_date"))
    )
    candidate_id = _non_empty_text(
        _get(decision, "candidate_id_or_checksum", "candidate_id", "candidate_checksum")
    )
    evidence_reference = _non_empty_text(
        _get(decision, "evidence_reference")
    ) or _non_empty_text(
        _get(channel, "source_checksum_or_reference", "checksum", "reference")
    )
    diagnostics, diagnostic_missing = _diagnostic_snapshot(_as_mapping(inp.diagnostics))
    contract_fields = _recommendation_contract_fields(inp, diagnostics)
    blocking = list(eligibility.blocking_reasons)
    nonzero_allowed = _get(runtime, "nonzero_daily_amount_allowed")
    if nonzero_allowed is not True:
        if type(nonzero_allowed) is not bool:
            blocking.append("NONZERO_DAILY_AMOUNT_ALLOWED_UNKNOWN")
        else:
            blocking.append("NONZERO_DAILY_AMOUNT_DISABLED")
    # This unit intentionally has no allocator, so it can never emit a positive amount.
    amount: int | Decimal = 0
    allowed = "是" if eligibility.eligible and nonzero_allowed is True and amount > 0 else "否"
    if eligibility.eligible and nonzero_allowed is True:
        blocking.append("CONTRACT_AMOUNT_ALLOCATOR_NOT_IMPLEMENTED")
    if eligibility.eligible:
        data_status = "diagnostic_only"
    else:
        data_status = "blocked"
    return DailyRecommendationRow(
        date=row_date,
        fund_code=fund.get("fund_code") if isinstance(fund.get("fund_code"), str) else None,
        fund_name=fund.get("fund_name") if isinstance(fund.get("fund_name"), str) else None,
        recommendation_amount=amount,
        allowed_manual_execution=allowed,
        eligible=eligibility.eligible,
        ledger_write_allowed=False,
        nonzero_daily_amount_allowed=nonzero_allowed is True,
        contract_candidate_cash_flow=_optional(
            contract_candidate, "candidate_cash_flow", "cash_flow"
        ),
        known_cash_fee=_optional(contract_candidate, "known_cash_fee", "cash_fee"),
        user_confirmation_status="未确认",
        confirmed_amount=None,
        confirmed_at=None,
        user_declared_manual_order_success=False,
        blocking_reasons=tuple(dict.fromkeys(blocking)),
        data_status=data_status,
        missing_fields=eligibility.missing_fields,
        gates=eligibility.gates,
        gate_blockers=eligibility.gate_blockers,
        nav_basis=nav.get("nav_basis") if isinstance(nav.get("nav_basis"), str) else None,
        acc_nav_research_only=nav.get("acc_nav_research_only"),
        channel=_channel_identity(channel),
        candidate_id_or_checksum=candidate_id,
        evidence_reference=evidence_reference,
        contract_fields=contract_fields,
        diagnostics=diagnostics,
        diagnostic_missing_reasons=diagnostic_missing,
    )


def _coerce_event(value: ConfirmedBuyEvent | Mapping[str, object]) -> ConfirmedBuyEvent:
    if isinstance(value, ConfirmedBuyEvent):
        return value
    if isinstance(value, Mapping):
        return ConfirmedBuyEvent.from_mapping(value)
    return ConfirmedBuyEvent()


def _row_field(row: DailyRecommendationRow | Mapping[str, object], *names: str) -> object:
    if isinstance(row, DailyRecommendationRow):
        for name in names:
            if hasattr(row, name):
                return getattr(row, name)
        return _MISSING
    if isinstance(row, Mapping):
        return _get(row, *names)
    return _MISSING


def evaluate_ledger_write_allowed(
    row: DailyRecommendationRow | Mapping[str, object],
    event: ConfirmedBuyEvent | Mapping[str, object],
) -> LedgerWriteDecision:
    """Evaluate the five-term write formula plus event binding/schema checks."""

    candidate = _coerce_event(event)
    issues = _Issues()
    eligible = _row_field(row, "eligible") is True
    if not eligible:
        issues.add("ELIGIBLE_FALSE", "eligible")
    status_ok = candidate.confirmation_status == "已确认"
    if not status_ok:
        issues.add("CONFIRMATION_STATUS_NOT_CONFIRMED", "confirmation_status")
    amount = _finite_number(candidate.confirmed_amount)
    amount_ok = amount is not None and amount > 0
    if not amount_ok:
        issues.add("CONFIRMED_AMOUNT_NOT_FINITE_POSITIVE", "confirmed_amount")
    confirmed_at = _parse_datetime(candidate.confirmed_at)
    time_ok = confirmed_at is not None
    if not time_ok:
        if isinstance(candidate.confirmed_at, datetime) and candidate.confirmed_at.tzinfo is None:
            issues.add("CONFIRMED_AT_TIMEZONE_MISSING", "confirmed_at")
        else:
            issues.add("CONFIRMED_AT_MISSING_OR_INVALID_TIME", "confirmed_at")
    success_ok = candidate.user_declared_manual_order_success is True
    if not success_ok:
        issues.add("MANUAL_ORDER_SUCCESS_NOT_TRUE", "user_declared_manual_order_success")

    formula_reason_count = len(issues.reasons)

    expected_code = _row_field(row, "fund_code")
    if not isinstance(candidate.event_id, str) or not candidate.event_id.strip():
        issues.add("EVENT_ID_MISSING_OR_INVALID", "event_id")
    if candidate.fund_code not in ALLOWED_FUND_CODES:
        issues.add("EVENT_FUND_CODE_NOT_ALLOWED", "fund_code")
    if candidate.fund_code != expected_code:
        issues.add("EVENT_FUND_BINDING_MISMATCH", "fund_code")
    expected_date = _parse_date(_row_field(row, "date"))
    event_date = _parse_date(candidate.decision_date)
    if event_date is None:
        issues.add("EVENT_DECISION_DATE_MISSING_OR_INVALID", "decision_date")
    elif event_date != expected_date:
        issues.add("EVENT_DECISION_DATE_BINDING_MISMATCH", "decision_date")
    expected_channel = _row_field(row, "channel")
    if not isinstance(candidate.channel, str) or not candidate.channel.strip():
        issues.add("EVENT_CHANNEL_MISSING_OR_INVALID", "channel")
    elif candidate.channel != expected_channel:
        issues.add("EVENT_CHANNEL_BINDING_MISMATCH", "channel")
    expected_basis = _row_field(row, "nav_basis")
    if not isinstance(candidate.nav_basis, str) or not candidate.nav_basis.strip():
        issues.add("EVENT_NAV_BASIS_MISSING_OR_INVALID", "nav_basis")
    elif candidate.nav_basis == RESEARCH_ONLY_NAV_BASIS:
        issues.add("EVENT_NAV_RESEARCH_ONLY_NOT_EXECUTION", "nav_basis")
    elif candidate.nav_basis != expected_basis:
        issues.add("EVENT_NAV_BASIS_BINDING_MISMATCH", "nav_basis")
    expected_candidate = _row_field(row, "candidate_id_or_checksum")
    if not isinstance(candidate.candidate_id_or_checksum, str) or not candidate.candidate_id_or_checksum.strip():
        issues.add("EVENT_CANDIDATE_REFERENCE_MISSING", "candidate_id_or_checksum")
    elif candidate.candidate_id_or_checksum != expected_candidate:
        issues.add("EVENT_CANDIDATE_BINDING_MISMATCH", "candidate_id_or_checksum")
    if not isinstance(candidate.evidence_reference, str) or not candidate.evidence_reference.strip():
        issues.add("EVENT_EVIDENCE_REFERENCE_MISSING", "evidence_reference")
    elif candidate.evidence_reference != _row_field(row, "evidence_reference"):
        issues.add("EVENT_EVIDENCE_BINDING_MISMATCH", "evidence_reference")

    candidate_schema_valid = True
    recommendation_amount = _finite_number(
        _row_field(row, "recommendation_amount", "建议买入金额_元")
    )
    if recommendation_amount is None or recommendation_amount <= 0:
        issues.add(
            "CANDIDATE_RECOMMENDATION_AMOUNT_NOT_FINITE_POSITIVE",
            "recommendation_amount",
        )
        candidate_schema_valid = False
    if _row_field(row, "allowed_manual_execution", "允许人工执行") != "是":
        issues.add("CANDIDATE_MANUAL_EXECUTION_NOT_ALLOWED", "allowed_manual_execution")
        candidate_schema_valid = False
    if _row_field(row, "nonzero_daily_amount_allowed") is not True:
        issues.add(
            "CANDIDATE_NONZERO_DAILY_AMOUNT_DISABLED",
            "nonzero_daily_amount_allowed",
        )
        candidate_schema_valid = False

    conditions = {
        "eligible": eligible,
        "confirmation_status_is_confirmed": status_ok,
        "confirmed_amount_is_finite_positive": amount_ok,
        "confirmed_at_exists_and_is_timezone_aware": time_ok,
        "manual_order_success_is_true": success_ok,
    }
    return LedgerWriteDecision(
        allowed=(
            all(conditions.values())
            and candidate_schema_valid
            and len(issues.reasons) == formula_reason_count
        ),
        conditions=conditions,
        candidate_schema_valid=candidate_schema_valid,
        blocking_reasons=tuple(issues.reasons),
    )


# Short aliases make the pure boundary easy to discover without adding a second API.
evaluate_recompute = evaluate_daily_recompute
check_ledger_write_allowed = evaluate_ledger_write_allowed


__all__ = [
    "ALLOWED_FUND_CODES",
    "ELIGIBLE_GATES",
    "EXPECTED_CONTRACT_ID",
    "EXPECTED_CONTRACT_SHA256",
    "EXPECTED_CONTRACT_VERSION",
    "ConfirmedBuyEvent",
    "DailyRecommendationRow",
    "DailyRecomputeInput",
    "EligibilityResult",
    "LedgerWriteDecision",
    "check_ledger_write_allowed",
    "evaluate_daily_recompute",
    "evaluate_eligible",
    "evaluate_ledger_write_allowed",
    "evaluate_recompute",
]
