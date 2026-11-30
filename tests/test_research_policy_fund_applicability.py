from __future__ import annotations

import pytest

from scripts.research_policy_fund_applicability import (
    PolicyFundApplicabilityError,
    build_applicability,
)


def _factor(code: str, value: float, event_date: str = "2024-01-03") -> dict:
    return {
        "event_date": event_date,
        "ths_code": code,
        "factor_value": value,
        "event_ids": [f"event-{code}"],
        "doc_ids": [f"doc-{code}"],
        "research_only": True,
    }


def test_static_pool_routes_and_equal_weights_multiple_components() -> None:
    pool = {
        "881101": {"name": "种植业", "funds": ["000001"]},
        "881102": {"name": "养殖业", "funds": ["000001"]},
    }

    relations, funds, summary = build_applicability(
        [_factor("881101", 4.0), _factor("881102", 2.0)],
        pool,
    )

    assert len(relations) == 2
    assert len(funds) == 1
    assert funds[0]["fund_code"] == "000001"
    assert funds[0]["factor_value"] == pytest.approx(3.0)
    assert funds[0]["component_ths_codes"] == ["881101", "881102"]
    assert summary["fund_count"] == 1


def test_empty_static_pool_is_unknown_and_never_broadcast() -> None:
    relations, funds, summary = build_applicability(
        [_factor("881159", 5.0)],
        {"881159": {"name": "贸易", "funds": []}},
    )

    assert relations == []
    assert funds == []
    assert summary["skipped_factor_reasons"] == {
        "industry_pool_missing_or_empty": 1
    }
    assert summary["coverage"][0]["pool_status"] == "unknown"


def test_non_research_factor_is_rejected() -> None:
    with pytest.raises(PolicyFundApplicabilityError, match="research_only"):
        build_applicability(
            [{**_factor("881101", 1.0), "research_only": False}],
            {"881101": {"funds": ["000001"]}},
        )

