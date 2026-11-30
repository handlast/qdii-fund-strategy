from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.factor_scope import (
    FUND_IN_SCOPE,
    FUND_NOT_APPLICABLE,
    FUND_SCOPE_UNKNOWN,
    resolve_historical_industry_scope,
)
from core.fund_classification import (
    ClassificationRepository,
    ClassificationResult,
    FundRecord,
    IndustryExposure,
)
from core.historical_fund_pool import (
    HistoricalMembershipStore,
    HistoricalPoolError,
    build_asof_artifacts,
    select_pilot_funds,
    validate_asof_artifacts,
    write_asof_artifacts,
)


def _report(
    fund_code: str,
    *,
    share_class: str = "A",
    period: str = "2023Q1",
    report_date: str = "2023-03-31",
    publication: str = "2023-04-20T09:00:00",
    available: str = "2023-04-21T09:00:00",
    holdings: list[dict] | None = None,
    complete: bool = False,
    top_n: bool = False,
    source: str = "manager",
    **extra,
) -> dict:
    payload = {
        "fund_code": fund_code,
        "share_class": share_class,
        "report_period": period,
        "report_date": report_date,
        "publication_datetime": publication,
        "available_datetime": available,
        "official_url": f"https://manager.example/{fund_code}/{period}",
        "crawled_at": "2026-08-30T00:00:00+08:00",
        "source_tier": source,
        "holdings": holdings or [],
        "holdings_complete": complete,
        "top_n": top_n,
        "raw_payload": {
            "fund_code": fund_code,
            "period": period,
            "holdings": holdings or [],
        },
    }
    payload.update(extra)
    return payload


def _mapping(stock_code: str, industry_code: str, **extra) -> dict:
    payload = {
        "stock_code": stock_code,
        "industry_code": industry_code,
        "mapping_effective_from": "2022-01-01",
        "mapping_effective_to": "2024-01-01",
        "mapping_version": "ths-history-fixture-v1",
        "source": "official_regulator",
        "source_url": "https://regulator.example/industry-map-v1",
        "raw_payload": {"stock_code": stock_code, "industry_code": industry_code},
    }
    payload.update(extra)
    return payload


def _base_store() -> HistoricalMembershipStore:
    store = HistoricalMembershipStore(mapping_version="ths-history-fixture-v1")
    store.register_fund("000001", "A", effective_from="2023-01-01", name="A share")
    store.register_fund("000001", "C", effective_from="2023-01-01", name="C share")
    store.register_fund("000002", "A", effective_from="2024-01-01", name="new fund")
    store.register_fund(
        "000003",
        "A",
        effective_from="2023-01-01",
        effective_to="2024-07-01",
        name="liquidated",
    )
    store.register_fund("000004", "A", effective_from="2023-01-01", name="top n")
    store.register_fund("000005", "A", effective_from="2023-01-01", name="missing date")
    store.register_fund("000006", "A", effective_from="2023-01-01", name="bad order")
    store.register_fund("000007", "A", effective_from="2023-01-01", name="akshare only")
    store.register_fund(
        "000008", "A", effective_from="2023-01-01", name="mapping missing"
    )
    store.add_mapping(_mapping("600000", "881125"))
    store.add_mapping(_mapping("600001", "881101"))
    store.add_disclosure(
        _report(
            "000001",
            holdings=[{"stock_code": "600000", "stock_name": "auto", "weight_pct": 10}],
            top_n=True,
        )
    )
    # The same immutable report arriving in another evidence round is a
    # duplicate, not a second membership observation.
    store.add_disclosure(
        _report(
            "000001",
            holdings=[{"stock_code": "600000", "stock_name": "auto", "weight_pct": 10}],
            top_n=True,
            round_id="round-2",
        )
    )
    store.add_disclosure(
        _report(
            "000001",
            period="2023Q2",
            report_date="2023-06-30",
            publication="2023-07-20T09:00:00",
            available="2023-07-21T09:00:00",
            holdings=[
                {"stock_code": "600001", "stock_name": "other", "weight_pct": 20}
            ],
            complete=True,
        )
    )
    store.add_disclosure(
        _report(
            "000004",
            holdings=[
                {"stock_code": "600001", "stock_name": "other", "weight_pct": 20}
            ],
            top_n=True,
        )
    )
    store.add_disclosure(_report("000005", available=None))
    store.add_disclosure(
        _report(
            "000006", publication="2023-04-21T09:00:00", available="2023-04-20T09:00:00"
        )
    )
    store.add_disclosure(
        _report(
            "000007",
            holdings=[{"stock_code": "600000", "stock_name": "auto", "weight_pct": 10}],
            source="akshare",
        )
    )
    store.add_disclosure(
        _report(
            "000008",
            holdings=[
                {"stock_code": "600099", "stock_name": "unmapped", "weight_pct": 10}
            ],
            complete=True,
        )
    )
    return store


def test_historical_route_uses_latest_visible_report_and_keeps_a_c_independent() -> (
    None
):
    store = _base_store()

    before_q2 = resolve_historical_industry_scope(
        ("881125",), "2023-07-20", membership_store=store
    )
    assert before_q2.fund_label(("000001", "A")) == FUND_IN_SCOPE
    assert before_q2.as_of_status == "partial"
    assert before_q2.report_date == "2023-03-31"

    after_q2 = resolve_historical_industry_scope(
        ("881125",), "2023-07-22", membership_store=store
    )
    assert after_q2.as_of_details
    a_detail = [
        item for item in after_q2.as_of_details if item["fund_code"] == "000001"
    ][0]
    assert a_detail["report_date"] == "2023-06-30"
    assert a_detail["industry_mapping_version"] == "ths-history-fixture-v1"

    # A and C are not merged.  A has an observed positive report, C has no
    # report and therefore remains unknown.  An unqualified code is ambiguous
    # and is conservatively unknown.
    assert after_q2.fund_label("000001") == FUND_SCOPE_UNKNOWN
    assert after_q2.fund_label(("000001", "A")) == FUND_NOT_APPLICABLE
    c_detail = [item for item in after_q2.as_of_details if item["share_class"] == "C"]
    assert c_detail[0]["membership_status"] == FUND_SCOPE_UNKNOWN


def test_top_n_missing_dates_order_and_non_official_sources_fail_closed() -> None:
    store = _base_store()

    top_n = store.resolve_fund_membership("000004", "A", "881125", "2023-08-01")
    assert top_n.membership_status == FUND_SCOPE_UNKNOWN
    assert top_n.as_of_status == "top_n_incomplete"
    assert "top_n_cannot_prove_absence" in top_n.reason_codes

    missing_date = store.resolve_fund_membership("000005", "A", "881125", "2023-08-01")
    bad_order = store.resolve_fund_membership("000006", "A", "881125", "2023-08-01")
    akshare = store.resolve_fund_membership("000007", "A", "881125", "2023-08-01")
    missing_mapping = store.resolve_fund_membership(
        "000008", "A", "881125", "2023-08-01"
    )
    assert missing_date.membership_status == FUND_SCOPE_UNKNOWN
    assert bad_order.membership_status == FUND_SCOPE_UNKNOWN
    assert akshare.membership_status == FUND_SCOPE_UNKNOWN
    assert missing_mapping.membership_status == FUND_SCOPE_UNKNOWN
    assert missing_mapping.as_of_status == "industry_mapping_unknown"


def test_manager_source_has_priority_over_regulator_for_same_report() -> None:
    store = HistoricalMembershipStore()
    store.register_fund("000010", "A", name="priority")
    store.add_mapping(_mapping("600000", "881125"))
    store.add_mapping(_mapping("600001", "881101"))
    store.add_disclosure(
        _report(
            "000010",
            source="official_regulator",
            holdings=[{"stock_code": "600001", "weight_pct": 20}],
            complete=True,
            original_hash="regulator-hash",
        )
    )
    store.add_disclosure(
        _report(
            "000010",
            source="manager_official",
            holdings=[{"stock_code": "600000", "weight_pct": 20}],
            complete=True,
            original_hash="manager-hash",
        )
    )
    result = store.resolve_fund_membership("000010", "A", "881125", "2023-05-01")
    assert result.membership_status == FUND_IN_SCOPE
    assert result.official_url.endswith("000010/2023Q1")


def test_current_static_mapping_is_a_candidate_not_historical_evidence() -> None:
    store = HistoricalMembershipStore()
    store.register_fund("000011", "A")
    store.add_mapping(
        _mapping(
            "600000",
            "881125",
            source="current_static",
            is_historical_verified=True,
        )
    )
    store.add_disclosure(
        _report(
            "000011",
            holdings=[{"stock_code": "600000", "weight_pct": 20}],
            complete=True,
        )
    )
    result = store.resolve_fund_membership("000011", "A", "881125", "2023-05-01")
    assert result.membership_status == FUND_SCOPE_UNKNOWN
    assert result.as_of_status == "industry_mapping_unknown"


def test_lifecycle_and_as_of_range_are_applied_before_membership() -> None:
    store = _base_store()

    new_fund = store.resolve_fund_membership("000002", "A", "881125", "2023-12-31")
    assert new_fund.membership_status == FUND_NOT_APPLICABLE
    assert new_fund.as_of_status == "outside_universe"
    before_liquidation = store.resolve_fund_membership(
        "000003", "A", "881125", "2024-06-30"
    )
    after_liquidation = store.resolve_fund_membership(
        "000003", "A", "881125", "2024-07-01"
    )
    assert before_liquidation.membership_status == FUND_SCOPE_UNKNOWN
    assert after_liquidation.membership_status == FUND_NOT_APPLICABLE
    outside = resolve_historical_industry_scope(
        ("881125",), "2022-12-31", membership_store=store
    )
    assert outside.status == "unknown"
    assert outside.as_of_status == "as_of_out_of_range"


def test_asof_artifacts_partition_every_active_ledger_identity(tmp_path: Path) -> None:
    store = _base_store()
    store.add_evidence_round(
        {
            "round_id": "round-1",
            "captured_at": "2026-08-30T00:00:00+08:00",
            "source": "manager_official",
            "records": [{"document_id": "fixture"}],
        }
    )
    bundle = build_asof_artifacts(
        store,
        ("2023-07-22", "2024-07-01"),
        industry_codes=("881125", "881101"),
    )
    assert not validate_asof_artifacts(bundle)
    assert all(
        row["in_scope_count"] + row["not_applicable_count"] + row["unknown_count"]
        == row["ledger_universe_count"]
        for row in bundle["coverage_rows"]
    )
    assert bundle["manifest"]["research_only"] is True
    assert bundle["manifest"]["gate_unlock"] is False
    paths = write_asof_artifacts(tmp_path, bundle)
    assert paths["evidence"].exists()
    assert paths["membership"].name == "fund_pool_membership_asof.csv"
    assert paths["coverage"].name == "industry_pool_coverage_asof.csv"
    manifest = json.loads(paths["manifest"].read_text(encoding="utf-8"))
    assert manifest["historical_membership_proven"] is False
    assert manifest["outputs"]["membership"]["rows"] == len(bundle["membership_rows"])


def _seed_pilot_db(path: Path) -> None:
    repository = ClassificationRepository(path)
    repository.create_run("current-r02", 6)
    for code in range(1, 7):
        repository.write_roster(
            "current-r02",
            FundRecord(f"{code:06d}", f"fund-{code}", "mixed-equity", "A"),
        )
    for code, industry in ((1, "881101"), (2, "881125"), (3, "881101"), (4, None)):
        exposures = (
            (
                IndustryExposure(
                    industry, 10, "2026-06-30", "fixture", "fixture", f"h{code}", True
                ),
            )
            if industry
            else ()
        )
        repository.write_classification(
            "current-r02",
            ClassificationResult(
                f"{code:06d}",
                "resolved" if code != 4 else "partial",
                "fixture",
                exposures,
                evidence_complete=code != 4,
            ),
        )
    repository.write_classification(
        "current-r02", ClassificationResult("000005", "unknown", "fixture")
    )
    repository.write_classification(
        "current-r02", ClassificationResult("000006", "unknown", "fixture")
    )


def test_pilot_selection_is_deterministic_and_covers_observed_industries(
    tmp_path: Path,
) -> None:
    path = tmp_path / "current.sqlite"
    _seed_pilot_db(path)
    selection = select_pilot_funds(
        path,
        "current-r02",
        positive_count=3,
        unknown_count=2,
        no_positive_count=1,
        expected_roster_count=6,
    )
    assert selection.fund_count == 6
    assert set(selection.codes) == {
        "000001",
        "000002",
        "000003",
        "000004",
        "000005",
        "000006",
    }
    assert [row["selection_category"] for row in selection.rows[:3]] == [
        "positive_exposure",
        "positive_exposure",
        "positive_exposure",
    ]
    assert set(selection.observed_industry_codes) == {"881101", "881125"}


def test_invalid_asof_artifact_is_rejected() -> None:
    with pytest.raises(HistoricalPoolError):
        build_asof_artifacts(
            _base_store(),
            ("2023-08-01",),
            industry_codes=("not-an-industry",),
        )
