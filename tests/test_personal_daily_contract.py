from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from strategies.personal_daily_contract import (
    ALLOWED_FUND_CODES,
    ELIGIBLE_GATES,
    EXPECTED_CONTRACT_ID,
    EXPECTED_CONTRACT_SHA256,
    EXPECTED_CONTRACT_VERSION,
    ConfirmedBuyEvent,
    DailyRecommendationRow,
    DailyRecomputeInput,
    evaluate_daily_recompute,
    evaluate_eligible,
    evaluate_ledger_write_allowed,
)


UTC = timezone.utc
DECISION = datetime(2026, 7, 19, 10, 0, tzinfo=UTC)
CUTOFF = datetime(2026, 7, 19, 12, 0, tzinfo=UTC)
VISIBLE = datetime(2026, 7, 19, 9, 0, tzinfo=UTC)
EFFECTIVE = datetime(2026, 7, 15, 0, 0, tzinfo=UTC)
EXPIRY = datetime(2026, 7, 26, 0, 0, tzinfo=UTC)


def _evidence() -> dict[str, object]:
    return {
        "evidence_status": "complete",
        "source_identity": "fixture-source",
        "effective_datetime": EFFECTIVE,
        "available_datetime": datetime(2026, 7, 18, 1, 0, tzinfo=UTC),
        "expiry_datetime": EXPIRY,
        "visible_datetime": VISIBLE,
        "timezone": "UTC",
        "revision_semantics": "fixture-revision-policy",
        "source_checksum_or_reference": "fixture-reference",
        "source_cycle": {"period_days": 1, "unit": "days"},
    }


def _base_mapping(
    fund_code: str = "012922",
    *,
    nonzero_daily_amount_allowed: bool = False,
) -> dict[str, object]:
    evidence = {name: _evidence() for name in (
        "nav",
        "purchase_status",
        "channel_rule",
        "cn_market",
        "overseas_market",
        "fx",
        "macro",
        "corporate_action",
    )}
    channel = {
        "channel": "fixture-channel",
        "fund_code": fund_code,
        "effective_datetime": EFFECTIVE,
        "available_datetime": datetime(2026, 7, 18, 1, 0, tzinfo=UTC),
        "visible_datetime": VISIBLE,
        "expiry_datetime": EXPIRY,
        "source_identity": "fixture-channel-rule",
        "source_checksum_or_reference": "channel-rule-ref",
        "cutoff_datetime": CUTOFF,
        "confirmation_day": "T+1",
        "settlement_day": "T+2",
        "confirmation_nav_basis": "unit_nav",
        "channel_minimum_amount": Decimal("10"),
        "fee_rate": Decimal("0.01"),
        "fee_evidence_status": "complete",
        "fee_cash_semantics": "additional_cash_outflow",
        "fee_double_counting_checked": True,
        "applicable_limit": Decimal("1000"),
        "rounding_rule": "integer_yuan",
        "limit_sharing_status": "known_independent",
        "limits_evidence_status": "complete",
    }
    return {
        "runtime_state": {
            "contract_ready": True,
            "code_ready": True,
            "nonzero_daily_amount_allowed": nonzero_daily_amount_allowed,
            "contract_id": EXPECTED_CONTRACT_ID,
            "contract_version": EXPECTED_CONTRACT_VERSION,
            "contract_sha256": EXPECTED_CONTRACT_SHA256,
        },
        "fund": {"fund_code": fund_code, "fund_name": f"fixture-{fund_code}"},
        "decision": {
            "decision_datetime": DECISION,
            "decision_cutoff_datetime": CUTOFF,
            "trigger": "recompute",
            "candidate_id_or_checksum": "candidate-20260719-a",
            "evidence_reference": "candidate-evidence-ref",
        },
        "budget": {
            "change_amount": Decimal("1000"),
            "balance": Decimal("1000"),
            "balance_as_of_datetime": VISIBLE,
            "user_confirmed_at": VISIBLE,
            "allocation_duration_calendar_days": 10,
            "allocation_start_datetime": datetime(2026, 7, 15, 0, 0, tzinfo=UTC),
            "remaining_allocation_balance": Decimal("1000"),
        },
        "cash": {
            "confirmed_flow_amount": Decimal("1000"),
            "flow_as_of_datetime": VISIBLE,
            "flow_confirmed_at": VISIBLE,
            "available_cash": Decimal("1000"),
            "authority": "fixture-cash-authority",
            "as_of_datetime": VISIBLE,
            "human_confirmed_at": VISIBLE,
        },
        "contract_candidate": {
            "source": "contract_input",
            "candidate_amount": Decimal("18"),
            "candidate_cash_flow": Decimal("18"),
            "known_cash_fee": Decimal("0.18"),
        },
        "nav": {
            "nav_date": "2026-07-18",
            "visible_datetime": VISIBLE,
            "nav_value": Decimal("1.2345"),
            "nav_basis": "unit_nav",
            "acc_nav_research_only": Decimal("1.4567"),
            "source_identity": "fixture-nav-source",
            "source_checksum_or_reference": "nav-ref",
        },
        "strict_data_evidence": evidence,
        "channel": channel,
        "purchase": {
            "status": "OPEN",
            "channel": "fixture-channel",
            "visible_datetime": VISIBLE,
            "expiry_datetime": EXPIRY,
            "source_identity": "fixture-purchase-source",
            "source_checksum_or_reference": "purchase-ref",
            "trading_day_evidence": {
                "calendar_identity": "fixture-channel-calendar",
                "completed_trading_day_age": 0,
                "last_completed_datetime": VISIBLE,
                "next_expected_datetime": CUTOFF,
            },
        },
        "corporate_action": {
            "semantic_status": "complete",
            "event_type": "none",
            "cash_or_reinvestment": "not_applicable",
            "effective_datetime": EFFECTIVE,
            "visible_datetime": VISIBLE,
            "settlement_semantics": "not_applicable",
            "source_identity": "fixture-corporate-action-source",
            "source_checksum_or_reference": "corporate-action-ref",
        },
        "non_scoring_pause": {"status": "ACTIVE"},
        "diagnostics": {
            "score": 50,
            "execution_score": 50,
            "resonance": 0.5,
            "model_amount": 25,
            "kline": "neutral",
            "policy": "diagnostic",
            "anti_smile_active": False,
            "pause_dynamic_amount": 0,
        },
    }


def _base(code: str = "012922", *, kill_switch: bool = False) -> DailyRecomputeInput:
    return DailyRecomputeInput.from_mapping(
        _base_mapping(code, nonzero_daily_amount_allowed=kill_switch)
    )


def _row(code: str = "012922", *, kill_switch: bool = False):
    return evaluate_daily_recompute(_base(code, kill_switch=kill_switch))


def _blocked_assertions(row, reason: str) -> None:
    assert row.eligible is False
    assert row.recommendation_amount == 0
    assert row.allowed_manual_execution == "否"
    assert row.ledger_write_allowed is False
    assert reason in row.blocking_reasons


def test_allowlist_accepts_exactly_two_funds() -> None:
    assert ALLOWED_FUND_CODES == {"012922", "021842"}
    for code in sorted(ALLOWED_FUND_CODES):
        result = evaluate_eligible(_base(code))
        assert result.gates["code_ready"] is True

    for code in ("017641", "999999", ""):
        row = _row(code)
        _blocked_assertions(row, "FUND_CODE_NOT_ALLOWED")


@pytest.mark.parametrize("gate", ELIGIBLE_GATES)
def test_each_eligible_gate_is_an_and_term(gate: str) -> None:
    payload = _base_mapping()
    if gate == "contract_ready":
        payload["runtime_state"]["contract_ready"] = False  # type: ignore[index]
    elif gate == "code_ready":
        payload["runtime_state"]["code_ready"] = False  # type: ignore[index]
    elif gate == "budget_confirmed":
        payload["budget"]["balance"] = Decimal("0")  # type: ignore[index]
    elif gate == "duration_valid":
        payload["budget"]["allocation_duration_calendar_days"] = 0  # type: ignore[index]
    elif gate == "cash_fresh_and_sufficient":
        payload["cash"]["available_cash"] = Decimal("0")  # type: ignore[index]
    elif gate == "data_fresh_and_visible":
        payload["strict_data_evidence"]["fx"] = {}  # type: ignore[index]
    elif gate == "corporate_action_semantics_valid":
        payload["corporate_action"]["semantic_status"] = "unknown"  # type: ignore[index]
    elif gate == "channel_rules_valid":
        payload["channel"]["source_checksum_or_reference"] = None  # type: ignore[index]
    elif gate == "purchase_open":
        payload["purchase"]["status"] = "UNKNOWN"  # type: ignore[index]
    elif gate == "fee_known":
        payload["channel"]["fee_rate"] = float("nan")  # type: ignore[index]
    elif gate == "limits_known":
        payload["channel"]["limit_sharing_status"] = "unknown"  # type: ignore[index]
    elif gate == "not_paused":
        payload["non_scoring_pause"]["status"] = "PAUSED"  # type: ignore[index]
    else:  # pragma: no cover - protects the test if the formula is changed.
        raise AssertionError(gate)

    result = evaluate_eligible(DailyRecomputeInput.from_mapping(payload))
    assert result.eligible is False
    assert result.gates[gate] is False
    assert result.gates == {
        name: (False if name == gate else True) for name in ELIGIBLE_GATES
    }


@pytest.mark.parametrize(
    ("gate", "mutate"),
    [
        ("contract_ready", lambda p: p["runtime_state"].update(contract_ready=None)),
        ("code_ready", lambda p: p["runtime_state"].update(code_ready="unknown")),
        ("budget_confirmed", lambda p: p["budget"].update(change_amount="unknown")),
        (
            "duration_valid",
            lambda p: p["budget"].update(allocation_duration_calendar_days="unknown"),
        ),
        ("cash_fresh_and_sufficient", lambda p: p["cash"].update(authority="")),
        (
            "data_fresh_and_visible",
            lambda p: p["strict_data_evidence"]["nav"].update(source_identity=None),
        ),
        (
            "corporate_action_semantics_valid",
            lambda p: p["corporate_action"].update(event_type="UNKNOWN"),
        ),
        (
            "channel_rules_valid",
            lambda p: p["channel"].update(confirmation_nav_basis="unknown"),
        ),
        ("purchase_open", lambda p: p["purchase"].update(status="unknown")),
        ("fee_known", lambda p: p["channel"].update(fee_cash_semantics="unknown")),
        ("limits_known", lambda p: p["channel"].update(rounding_rule="unknown")),
        ("not_paused", lambda p: p["non_scoring_pause"].update(status="unknown")),
    ],
)
def test_each_eligible_gate_rejects_unknown(gate: str, mutate) -> None:
    payload = _base_mapping()
    mutate(payload)
    result = evaluate_eligible(DailyRecomputeInput.from_mapping(payload))
    assert result.eligible is False
    assert result.gates[gate] is False


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        ("effective_datetime", "CHANNEL_RULE_EFFECTIVE_OLDER_THAN_7_DAYS"),
        ("available_datetime", "CHANNEL_RULE_AVAILABLE_OLDER_THAN_7_DAYS"),
        ("visible_datetime", "CHANNEL_RULE_VISIBLE_OLDER_THAN_7_DAYS"),
    ],
)
def test_stale_channel_rule_time_blocks_data_and_channel_gates(
    field: str, reason: str
) -> None:
    payload = _base_mapping()
    payload["channel"][field] = CUTOFF - timedelta(days=8)  # type: ignore[index]

    result = evaluate_eligible(DailyRecomputeInput.from_mapping(payload))

    assert result.gates["data_fresh_and_visible"] is False
    assert result.gates["channel_rules_valid"] is False
    assert result.eligible is False
    assert reason in result.blocking_reasons


def test_purchase_status_older_than_one_verified_trading_day_is_closed() -> None:
    payload = _base_mapping()
    payload["purchase"]["trading_day_evidence"]["completed_trading_day_age"] = 2  # type: ignore[index]

    result = evaluate_eligible(DailyRecomputeInput.from_mapping(payload))

    assert result.gates["purchase_open"] is False
    assert result.eligible is False
    assert "PURCHASE_STATUS_OLDER_THAN_ONE_VERIFIED_TRADING_DAY" in result.blocking_reasons


@pytest.mark.parametrize(
    ("mode", "reason"),
    [
        ("missing", "EVIDENCE_NAV_REFRESH_RULE_MISSING_OR_NOT_CALCULABLE"),
        ("string", "EVIDENCE_NAV_SOURCE_CYCLE_NOT_STRUCTURED"),
    ],
)
def test_refresh_evidence_must_be_calculable(mode: str, reason: str) -> None:
    payload = _base_mapping()
    evidence = payload["strict_data_evidence"]["nav"]  # type: ignore[index]
    if mode == "missing":
        del evidence["source_cycle"]  # type: ignore[index]
    else:
        evidence["source_cycle"] = "daily"  # type: ignore[index]

    result = evaluate_eligible(DailyRecomputeInput.from_mapping(payload))

    assert result.gates["data_fresh_and_visible"] is False
    assert result.eligible is False
    assert reason in result.blocking_reasons


def test_cash_timestamps_365_days_old_are_not_fresh() -> None:
    payload = _base_mapping()
    stale = CUTOFF - timedelta(days=365)
    payload["cash"].update(  # type: ignore[index]
        {
            "flow_as_of_datetime": stale,
            "flow_confirmed_at": stale,
            "as_of_datetime": stale,
            "human_confirmed_at": stale,
        }
    )

    row = evaluate_daily_recompute(DailyRecomputeInput.from_mapping(payload))

    _blocked_assertions(row, "CASH_FRESHNESS_BOUNDARY_EXPIRED")
    assert row.gates["cash_fresh_and_sufficient"] is False


def test_strict_a_old_source_cycle_without_expiry_is_not_fresh() -> None:
    payload = _base_mapping()
    stale = CUTOFF - timedelta(days=365)
    evidence = payload["strict_data_evidence"]["nav"]  # type: ignore[index]
    evidence.update(  # type: ignore[union-attr]
        {
            "effective_datetime": stale,
            "available_datetime": stale,
            "visible_datetime": stale,
        }
    )
    del evidence["expiry_datetime"]  # type: ignore[index]

    row = evaluate_daily_recompute(DailyRecomputeInput.from_mapping(payload))

    _blocked_assertions(row, "EVIDENCE_NAV_FRESHNESS_BOUNDARY_EXPIRED")
    assert row.gates["data_fresh_and_visible"] is False


def test_missing_purchase_trading_day_evidence_fails_closed() -> None:
    payload = _base_mapping()
    del payload["purchase"]["trading_day_evidence"]  # type: ignore[index]

    result = evaluate_eligible(DailyRecomputeInput.from_mapping(payload))

    assert result.gates["purchase_open"] is False
    assert result.eligible is False
    assert "PURCHASE_STATUS_TRADING_CALENDAR_MISSING" in result.blocking_reasons


def test_all_gates_true_does_not_bypass_current_kill_switch() -> None:
    result = evaluate_eligible(_base())
    assert result.eligible is True
    row = _row()
    assert row.eligible is True
    assert row.recommendation_amount == 0
    assert row.allowed_manual_execution == "否"
    assert row.nonzero_daily_amount_allowed is False
    assert row.ledger_write_allowed is False
    assert "NONZERO_DAILY_AMOUNT_DISABLED" in row.blocking_reasons


@pytest.mark.parametrize(
    ("path", "bad_value", "reason"),
    [
        ("nav.nav_value", None, "NAV_NAV_VALUE_NON_FINITE_OR_INVALID_NUMBER"),
        ("nav.nav_value", "", "NAV_NAV_VALUE_NON_FINITE_OR_INVALID_NUMBER"),
        ("nav.nav_value", float("nan"), "NAV_NAV_VALUE_NON_FINITE_OR_INVALID_NUMBER"),
        ("nav.nav_value", float("inf"), "NAV_NAV_VALUE_NON_FINITE_OR_INVALID_NUMBER"),
        ("nav.nav_value", float("-inf"), "NAV_NAV_VALUE_NON_FINITE_OR_INVALID_NUMBER"),
        ("nav.nav_value", "invalid", "NAV_NAV_VALUE_NON_FINITE_OR_INVALID_NUMBER"),
        ("cash.available_cash", None, "CASH_AVAILABLE_CASH_NON_FINITE_OR_INVALID_NUMBER"),
        ("channel.fee_rate", float("nan"), "CHANNEL_FEE_RATE_NON_FINITE_OR_INVALID_NUMBER"),
        ("channel.applicable_limit", float("inf"), "CHANNEL_APPLICABLE_LIMIT_NON_FINITE_OR_INVALID_NUMBER"),
    ],
)
def test_invalid_execution_numbers_fail_closed(path: str, bad_value: object, reason: str) -> None:
    payload = _base_mapping()
    section, key = path.split(".")
    payload[section][key] = bad_value  # type: ignore[index]
    row = evaluate_daily_recompute(DailyRecomputeInput.from_mapping(payload))
    _blocked_assertions(row, reason)


@pytest.mark.parametrize(
    ("field", "bad_value", "reason"),
    [
        ("decision_datetime", "not-a-time", "DECISION_DECISION_DATETIME_INVALID_TIME"),
        ("decision_datetime", DECISION.replace(tzinfo=None), "DECISION_DECISION_DATETIME_TIMEZONE_MISSING"),
        ("decision_cutoff_datetime", DECISION - timedelta(hours=1), "DECISION_CUTOFF_BEFORE_DECISION"),
        ("nav_visible", None, "NAV_VISIBLE_DATETIME_MISSING_OR_INVALID_TIME"),
        ("nav_visible", DECISION.replace(tzinfo=None), "NAV_VISIBLE_DATETIME_TIMEZONE_MISSING"),
        ("nav_visible", CUTOFF + timedelta(minutes=1), "NAV_VISIBLE_DATETIME_AFTER_CUTOFF"),
    ],
)
def test_invalid_times_fail_closed(field: str, bad_value: object, reason: str) -> None:
    payload = _base_mapping()
    if field == "nav_visible":
        payload["nav"]["visible_datetime"] = bad_value  # type: ignore[index]
    else:
        payload["decision"][field] = bad_value  # type: ignore[index]
    row = evaluate_daily_recompute(DailyRecomputeInput.from_mapping(payload))
    _blocked_assertions(row, reason)


def test_acc_nav_is_research_only_and_never_execution_basis() -> None:
    payload = _base_mapping()
    payload["nav"]["nav_basis"] = "acc_nav_research_only"  # type: ignore[index]
    row = evaluate_daily_recompute(DailyRecomputeInput.from_mapping(payload))
    _blocked_assertions(row, "NAV_RESEARCH_ONLY_BASIS_NOT_EXECUTION")
    assert row.acc_nav_research_only == Decimal("1.4567")
    assert row.nav_basis != "adjusted_nav"

    payload = _base_mapping()
    payload["nav"]["nav_basis"] = "adjusted_nav"  # type: ignore[index]
    row = evaluate_daily_recompute(DailyRecomputeInput.from_mapping(payload))
    _blocked_assertions(row, "NAV_EXECUTION_BASIS_NOT_EVIDENCED")


def test_recommendation_row_retains_frozen_contract_fields() -> None:
    fields = _row().as_dict()
    required = {
        "日期",
        "基金代码",
        "基金名称",
        "建议买入金额_元",
        "允许人工执行",
        "eligible",
        "ledger_write_allowed",
        "用户确认状态",
        "人工确认买入金额_元",
        "确认时间",
        "用户声明手工下单成功",
        "阻断原因",
        "数据状态",
        "净值日期",
        "净值可见时间 (visible_datetime)",
        "净值口径",
        "分红/公司行为语义状态",
        "申购平台/销售渠道",
        "申购状态",
        "总资金池余额",
        "实际可用现金",
        "限额共享状态",
        "数据来源和校验标识",
    }
    assert required <= fields.keys()
    assert fields["净值口径"] == "unit_nav"
    assert fields["acc_nav_research_only"] == Decimal("1.4567")


def test_missing_strict_evidence_is_a_data_blocker() -> None:
    payload = _base_mapping()
    del payload["strict_data_evidence"]["overseas_market"]  # type: ignore[index]
    row = evaluate_daily_recompute(DailyRecomputeInput.from_mapping(payload))
    _blocked_assertions(row, "EVIDENCE_OVERSEAS_MARKET_MISSING")
    assert "strict_data_evidence.overseas_market" in row.missing_fields


@pytest.mark.parametrize(
    ("field", "reason"),
    [
        (
            "candidate_amount",
            "CONTRACT_CANDIDATE_CANDIDATE_AMOUNT_NON_FINITE_OR_INVALID_NUMBER",
        ),
        (
            "candidate_cash_flow",
            "CONTRACT_CANDIDATE_CANDIDATE_CASH_FLOW_NON_FINITE_OR_INVALID_NUMBER",
        ),
        (
            "known_cash_fee",
            "CONTRACT_CANDIDATE_KNOWN_CASH_FEE_NON_FINITE_OR_INVALID_NUMBER",
        ),
        ("available_cash", "CASH_AVAILABLE_CASH_NON_FINITE_OR_INVALID_NUMBER"),
    ],
)
def test_cash_sufficiency_requires_explicit_candidate_and_comparison_fields(
    field: str, reason: str
) -> None:
    payload = _base_mapping()
    payload["diagnostics"]["model_amount"] = Decimal("999")  # type: ignore[index]
    if field == "available_cash":
        del payload["cash"][field]  # type: ignore[index]
    else:
        del payload["contract_candidate"][field]  # type: ignore[index]

    result = evaluate_eligible(DailyRecomputeInput.from_mapping(payload))

    assert result.gates["cash_fresh_and_sufficient"] is False
    assert result.eligible is False
    assert reason in result.blocking_reasons


def test_cash_below_candidate_flow_plus_known_fee_blocks_eligibility() -> None:
    payload = _base_mapping()
    payload["cash"]["available_cash"] = Decimal("18.17")  # type: ignore[index]

    result = evaluate_daily_recompute(DailyRecomputeInput.from_mapping(payload))

    assert result.gates["cash_fresh_and_sufficient"] is False
    assert result.eligible is False
    assert result.recommendation_amount == 0
    assert "CASH_BELOW_CANDIDATE_FLOW_PLUS_KNOWN_FEE" in result.blocking_reasons
    assert result.contract_candidate_cash_flow == Decimal("18")
    assert result.known_cash_fee == Decimal("0.18")


def test_diagnostics_are_11_a_sidecar_only() -> None:
    first = _row()
    changed_payload = _base_mapping()
    changed_payload["diagnostics"] = {
        "score": 100,
        "execution_score": float("inf"),
        "resonance": None,
        "model_amount": 999,
        "anti_smile_active": True,
        "pause_dynamic_amount": 20,
        "kline": "extreme",
        "policy": "risk-off",
    }
    second = evaluate_daily_recompute(DailyRecomputeInput.from_mapping(changed_payload))
    assert (first.eligible, first.recommendation_amount, first.allowed_manual_execution) == (
        second.eligible,
        second.recommendation_amount,
        second.allowed_manual_execution,
    )
    assert first.gates == second.gates
    assert first.diagnostics["diagnostic_only"] is True
    assert second.diagnostics["diagnostic_only"] is True
    assert "DIAGNOSTIC_EXECUTION_SCORE_MISSING_OR_NON_FINITE" in second.diagnostic_missing_reasons
    assert "DIAGNOSTIC_RESONANCE_MISSING_OR_NON_FINITE" in second.diagnostic_missing_reasons


def _valid_event(row) -> ConfirmedBuyEvent:
    return ConfirmedBuyEvent(
        event_id="event-1",
        fund_code=row.fund_code,
        decision_date=row.date,
        confirmation_status="已确认",
        confirmed_amount=Decimal("18"),
        confirmed_at=datetime(2026, 7, 19, 13, 0, tzinfo=UTC),
        user_declared_manual_order_success=True,
        channel=row.channel,
        nav_basis=row.nav_basis,
        candidate_id_or_checksum=row.candidate_id_or_checksum,
        evidence_reference=row.evidence_reference,
    )


def _executable_row():
    row = _row(kill_switch=True)
    return replace(
        row,
        recommendation_amount=Decimal("18"),
        allowed_manual_execution="是",
        nonzero_daily_amount_allowed=True,
    )


def test_ledger_formula_requires_all_five_terms_and_no_write_side_effect() -> None:
    blocked_row = _row(kill_switch=True)
    assert blocked_row.eligible is True
    blocked_decision = evaluate_ledger_write_allowed(
        blocked_row, _valid_event(blocked_row)
    )
    assert blocked_decision.allowed is False
    assert blocked_decision.candidate_schema_valid is False

    row = _executable_row()
    decision = evaluate_ledger_write_allowed(row, _valid_event(row))
    assert decision.allowed is True
    assert decision.candidate_schema_valid is True
    assert all(decision.conditions.values())
    assert evaluate_ledger_write_allowed(row.as_dict(), _valid_event(row)).allowed is True

    for field, bad_value, reason in (
        ("eligible", False, "ELIGIBLE_FALSE"),
        ("confirmation_status", "未确认", "CONFIRMATION_STATUS_NOT_CONFIRMED"),
        ("confirmed_amount", float("nan"), "CONFIRMED_AMOUNT_NOT_FINITE_POSITIVE"),
        ("confirmed_at", datetime(2026, 7, 19, 13, 0), "CONFIRMED_AT_TIMEZONE_MISSING"),
        ("user_declared_manual_order_success", False, "MANUAL_ORDER_SUCCESS_NOT_TRUE"),
    ):
        event = _valid_event(row)
        if field == "eligible":
            bad_row = deepcopy(row)
            object.__setattr__(bad_row, "eligible", bad_value)
            result = evaluate_ledger_write_allowed(bad_row, event)
        else:
            object.__setattr__(event, field, bad_value)
            result = evaluate_ledger_write_allowed(row, event)
        assert result.allowed is False
        assert reason in result.blocking_reasons


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        (
            "recommendation_amount",
            Decimal("0"),
            "CANDIDATE_RECOMMENDATION_AMOUNT_NOT_FINITE_POSITIVE",
        ),
        (
            "allowed_manual_execution",
            "否",
            "CANDIDATE_MANUAL_EXECUTION_NOT_ALLOWED",
        ),
        (
            "nonzero_daily_amount_allowed",
            False,
            "CANDIDATE_NONZERO_DAILY_AMOUNT_DISABLED",
        ),
    ],
)
def test_ledger_candidate_schema_requires_executable_recompute_row(
    field: str, value: object, reason: str
) -> None:
    row = _executable_row()
    bad_row = replace(row, **{field: value})

    result = evaluate_ledger_write_allowed(bad_row, _valid_event(bad_row))

    assert all(result.conditions.values())
    assert result.candidate_schema_valid is False
    assert result.allowed is False
    assert reason in result.blocking_reasons


@pytest.mark.parametrize("amount", [0, -1, float("inf"), float("-inf"), "invalid"])
def test_confirmed_amount_must_be_finite_and_positive(amount: object) -> None:
    row = _row(kill_switch=True)
    event = _valid_event(row)
    object.__setattr__(event, "confirmed_amount", amount)
    result = evaluate_ledger_write_allowed(row, event)
    assert result.allowed is False
    assert "CONFIRMED_AMOUNT_NOT_FINITE_POSITIVE" in result.blocking_reasons


@pytest.mark.parametrize(
    ("field", "bad_value", "reason"),
    [
        ("fund_code", "017641", "EVENT_FUND_CODE_NOT_ALLOWED"),
        ("decision_date", "2026-07-18", "EVENT_DECISION_DATE_BINDING_MISMATCH"),
        ("channel", "other-channel", "EVENT_CHANNEL_BINDING_MISMATCH"),
        ("nav_basis", "acc_nav_research_only", "EVENT_NAV_RESEARCH_ONLY_NOT_EXECUTION"),
        ("candidate_id_or_checksum", "other-candidate", "EVENT_CANDIDATE_BINDING_MISMATCH"),
        ("evidence_reference", "other-reference", "EVENT_EVIDENCE_BINDING_MISMATCH"),
    ],
)
def test_confirmed_event_binding_must_match_candidate(
    field: str, bad_value: object, reason: str
) -> None:
    row = _row(kill_switch=True)
    event = _valid_event(row)
    object.__setattr__(event, field, bad_value)
    result = evaluate_ledger_write_allowed(row, event)
    assert result.allowed is False
    assert reason in result.blocking_reasons


def test_multiple_blockers_are_retained_in_stable_output() -> None:
    payload = _base_mapping()
    payload["fund"]["fund_code"] = "017641"  # type: ignore[index]
    payload["budget"]["balance"] = float("nan")  # type: ignore[index]
    payload["cash"]["available_cash"] = None  # type: ignore[index]
    payload["purchase"]["status"] = "UNKNOWN"  # type: ignore[index]
    row = evaluate_daily_recompute(DailyRecomputeInput.from_mapping(payload))
    assert row.eligible is False
    assert row.recommendation_amount == 0
    assert row.allowed_manual_execution == "否"
    assert "FUND_CODE_NOT_ALLOWED" in row.blocking_reasons
    assert "BUDGET_BALANCE_NON_FINITE_OR_INVALID_NUMBER" in row.blocking_reasons
    assert "CASH_AVAILABLE_CASH_NON_FINITE_OR_INVALID_NUMBER" in row.blocking_reasons
    assert "PURCHASE_STATUS_NOT_OPEN" in row.blocking_reasons
    assert len(row.blocking_reasons) >= 4


def test_recompute_row_is_deterministic_and_has_no_file_or_ledger_api() -> None:
    first = _row()
    second = _row()
    assert first.as_dict() == second.as_dict()
    assert first.ledger_write_allowed is False
    assert first.user_confirmation_status == "未确认"
    assert first.confirmed_amount is None
    assert first.confirmed_at is None
    assert first.user_declared_manual_order_success is False
