from scripts.research_fund_pool_coverage import classify_membership


def test_positive_exposure_is_in_scope_even_when_classification_is_partial() -> None:
    assert classify_membership(
        "partial",
        False,
        [{"weight_pct": 12.5, "explicit_zero": 0, "evidence_complete": 0}],
    ) == "in_scope"


def test_complete_explicit_zero_is_not_applicable() -> None:
    assert classify_membership(
        "partial",
        False,
        [{"weight_pct": 0, "explicit_zero": 1, "evidence_complete": 1}],
    ) == "not_applicable"


def test_resolved_complete_without_target_exposure_is_not_applicable() -> None:
    assert classify_membership("resolved", True, []) == "not_applicable"


def test_incomplete_missing_exposure_stays_unknown() -> None:
    assert classify_membership("partial", False, []) == "unknown"
    assert classify_membership("unknown", False, []) == "unknown"
