from __future__ import annotations

from core.factor_scope import (
    FUND_IN_SCOPE,
    FUND_NOT_APPLICABLE,
    FUND_SCOPE_UNKNOWN,
    SCOPE_PARTIAL,
    SCOPE_RESOLVED,
    SCOPE_UNKNOWN,
    label_funds,
    resolve_industry_scope,
    resolve_classification_industry_scope,
    resolve_classification_policy_scope,
    resolve_policy_matches,
    resolve_policy_scope,
)

from core.fund_classification import ClassificationRepository, ClassificationResult, FundRecord, IndustryExposure


def test_industry_scope_routes_only_to_the_related_pool() -> None:
    pools = {
        "881125": {"funds": ["000001"]},
        "881101": {"funds": ["000002"]},
    }

    scope = resolve_industry_scope(("881125",), pools)

    assert scope.status == SCOPE_RESOLVED
    assert scope.industry_codes == ("881125",)
    assert scope.fund_codes == ("000001",)
    assert label_funds(("000001", "000002"), scope) == {
        "000001": FUND_IN_SCOPE,
        "000002": FUND_NOT_APPLICABLE,
    }


def test_policy_sector_scope_routes_automotive_policy_to_auto_funds() -> None:
    pools = {
        "881125": {"funds": ["000001"]},
        "881126": {"funds": ["000003"]},
        "881128": {"funds": ["000004"]},
        "881101": {"funds": ["000002"]},
    }

    scope = resolve_policy_scope(
        target_names=("汽车行业",),
        industry_pools=pools,
    )

    assert scope.status == SCOPE_RESOLVED
    assert scope.industry_codes == ("881125", "881126", "881128")
    assert scope.fund_codes == ("000001", "000003", "000004")
    assert label_funds(("000001", "000002", "000003"), scope)["000002"] == FUND_NOT_APPLICABLE


def test_policy_normalized_subset_routes_to_related_pool() -> None:
    pools = {
        "881118": {"funds": ["000005"]},
        "881101": {"funds": ["000002"]},
    }

    scope = resolve_policy_matches(
        [{"subset_id": "agri_machinery", "name": "农机"}],
        pools,
    )

    assert scope.status == SCOPE_RESOLVED
    assert scope.industry_codes == ("881118",)
    assert scope.fund_codes == ("000005",)
    assert label_funds(("000002", "000005"), scope)["000002"] == FUND_NOT_APPLICABLE


def test_policy_subset_id_and_display_name_resolve_without_false_partial_status() -> None:
    scope = resolve_policy_scope(
        target_ids=("agri_machinery",),
        target_names=("农机",),
        industry_pools={"881118": {"funds": ["000005"]}},
    )

    assert scope.status == SCOPE_RESOLVED
    assert scope.reason_codes == ()


def test_unknown_policy_target_does_not_broadcast_to_all_funds() -> None:
    scope = resolve_policy_scope(
        target_ids=("unmapped_target",),
        industry_pools={"881101": {"funds": ["000002"]}},
    )

    assert scope.status == SCOPE_UNKNOWN
    assert scope.fund_codes == ()
    assert label_funds(("000001", "000002"), scope) == {
        "000001": FUND_SCOPE_UNKNOWN,
        "000002": FUND_SCOPE_UNKNOWN,
    }


def test_partial_industry_scope_is_explicit_and_keeps_resolved_funds() -> None:
    scope = resolve_industry_scope(
        ("881125", "999999"),
        {"881125": {"funds": ["000001"]}},
    )

    assert scope.status == SCOPE_PARTIAL
    assert scope.industry_codes == ("881125",)
    assert scope.fund_codes == ("000001",)
    assert "industry_pool_missing" in scope.reason_codes


def test_classification_scope_keeps_unknown_separate_from_unrelated_control(tmp_path) -> None:
    repository = ClassificationRepository(tmp_path / "fund_classification.sqlite")
    repository.create_run("run-1", 3)
    for code, name in (("000001", "汽车A"), ("000002", "农业A"), ("000003", "待分类A")):
        repository.write_roster("run-1", FundRecord(code, name, "混合型-偏股"))
    repository.write_classification(
        "run-1",
        ClassificationResult(
            "000001", "resolved", "industry_allocation",
            (IndustryExposure("881125", 30, "2025-12-31", "industry_allocation", "fake", "h1", True),),
            evidence_complete=True,
        ),
    )
    repository.write_classification(
        "run-1",
        ClassificationResult(
            "000002", "resolved", "industry_allocation",
            (IndustryExposure("881101", 30, "2025-12-31", "industry_allocation", "fake", "h2", True),),
            evidence_complete=True,
        ),
    )
    scope = resolve_classification_industry_scope(("881125",), repository, run_id="run-1")
    assert scope.fund_codes == ("000001",)
    assert scope.unknown_fund_codes == ("000003",)
    assert scope.fund_label("000002") == FUND_NOT_APPLICABLE
    assert scope.fund_label("000003") == FUND_SCOPE_UNKNOWN


def test_classification_policy_scope_honors_versioned_mapping_override(tmp_path) -> None:
    repository = ClassificationRepository(tmp_path / "fund_classification.sqlite")
    repository.create_run("run-1", 1)
    repository.write_roster("run-1", FundRecord("000001", "汽车A", "混合型-偏股"))
    repository.write_classification(
        "run-1",
        ClassificationResult(
            "000001", "resolved", "industry_allocation",
            (IndustryExposure("881125", 21, "2025-12-31", "industry_allocation", "fake", "h1", True),),
            evidence_complete=True,
        ),
    )
    repository.append_policy_target_override(
        {
            "policy_id": "p-auto",
            "claim_id": "c-auto",
            "industry_code": "881125",
            "operator": "tester",
            "reason": "explicit target mapping",
        }
    )
    scope = resolve_classification_policy_scope(
        target_ids=("unmapped-target",),
        repository=repository,
        run_id="run-1",
        policy_id="p-auto",
        claim_id="c-auto",
    )
    assert scope.fund_codes == ("000001",)
