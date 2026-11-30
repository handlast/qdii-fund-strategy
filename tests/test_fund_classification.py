from __future__ import annotations

from pathlib import Path

from core.fund_classification import (
    ClassificationBatchRunner,
    ClassificationRepository,
    ClassificationResult,
    FundRecord,
    IndustryExposure,
    classify_fund_evidence,
    classify_policy_claim_funds,
    filter_mixed_equity_funds,
    aggregate_policy_theme,
    freeze_official_policy_claims,
    OfficialPolicyLaneConfig,
    policy_relationship,
    claim_target_industries,
)


def _fund(code: str, name: str = "测试混合A") -> FundRecord:
    return FundRecord(code, name, "混合型-偏股")


def test_freeze_keeps_a_and_c_shares_as_independent_codes() -> None:
    records = filter_mixed_equity_funds(
        [
            {"基金代码": "000001", "基金简称": "示例混合A", "基金类型": "混合型-偏股"},
            {"基金代码": "000002", "基金简称": "示例混合C", "基金类型": "混合型-偏股"},
            {"基金代码": "000003", "基金简称": "示例债券A", "基金类型": "债券型"},
        ]
    )
    assert [record.code for record in records] == ["000001", "000002"]
    assert [record.share_class for record in records] == ["A", "C"]


def test_evidence_priority_and_unknown_contract() -> None:
    result = classify_fund_evidence(
        "000001",
        "汽车混合A",
        industry_allocation=[{"industry_code": "881125", "weight_pct": 21, "report_date": "2025-12-31"}],
        holdings=[{"industry_code": "881101", "weight_pct": 80}],
    )
    assert result.status == "resolved"
    assert result.evidence_type == "industry_allocation"
    assert result.exposures[0].industry_code == "881125"

    lookthrough = classify_fund_evidence(
        "000002",
        "普通混合A",
        holdings=[{"industry_code": "881125", "weight_pct": 6, "报告日期": "2025-09-30"}],
        holdings_complete=True,
    )
    assert lookthrough.status == "resolved"
    assert lookthrough.evidence_type == "holdings_lookthrough"

    weak = classify_fund_evidence("000003", "汽车主题混合A")
    assert weak.status == "partial"
    assert weak.evidence_type == "name_weak_label"
    assert weak.exposures[0].weight_pct is None

    unknown = classify_fund_evidence("000004", "平衡混合A")
    assert unknown.status == "unknown"
    assert unknown.evidence_type == "no_evidence"


def test_policy_thresholds_and_unknown_are_distinct() -> None:
    assert policy_relationship(20) == "direct"
    assert policy_relationship(5) == "related"
    assert policy_relationship(0.1) == "weak"
    assert policy_relationship(0, explicit_zero=True, complete_evidence=True) == "none"
    assert policy_relationship(0, evidence_status="partial") == "unknown"
    assert policy_relationship(None, evidence_status="resolved") == "unknown"

    claim = {"policy_id": "p-auto", "claim_id": "c-auto", "target_id": "automotive"}
    results = [
        classify_fund_evidence("000001", "汽车A", industry_allocation=[{"industry_code": "881125", "weight_pct": 25}]),
        classify_fund_evidence("000002", "农业A", industry_allocation=[{"industry_code": "881101", "weight_pct": 40}]),
        classify_fund_evidence("000003", "普通A"),
    ]
    rows = classify_policy_claim_funds(claim, results)
    by_code = {row["fund_code"]: row for row in rows}
    assert by_code["000001"]["relationship"] == "direct"
    assert by_code["000002"]["relationship"] == "unknown"
    assert by_code["000003"]["relationship"] == "unknown"
    assert claim_target_industries({"target_type": "actor", "target_raw": "汽车主管部门"}) == ()


class _FakeSource:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.last_snapshots: list[dict[str, object]] = []
        self.last_roster_response_hash = "roster-hash"
        self.fail_once = True

    def fetch_fund_roster(self) -> list[FundRecord]:
        return [_fund("000001", "汽车混合A"), _fund("000002", "农业混合A")]

    def classify_fund(self, fund: FundRecord) -> ClassificationResult:
        self.calls.append(fund.code)
        if fund.code == "000002" and self.fail_once:
            self.fail_once = False
            raise RuntimeError("temporary source failure")
        code = "881125" if fund.code == "000001" else "881101"
        return ClassificationResult(
            fund_code=fund.code,
            status="resolved",
            evidence_type="industry_allocation",
            exposures=(IndustryExposure(code, 25, "2025-12-31", "industry_allocation", "fake", "hash", True),),
            source="fake",
            response_hash="hash",
            evidence_complete=True,
        )


def test_batch_is_resumable_and_incomplete_runs_do_not_look_complete(tmp_path: Path) -> None:
    repository = ClassificationRepository(tmp_path / "fund_classification.sqlite")
    source = _FakeSource()
    runner = ClassificationBatchRunner(repository, source, manifest_root=tmp_path / "manifests")

    first = runner.run(run_id="run-1")
    assert first.status == "incomplete"
    assert first.failed_count == 1
    assert first.manifest["complete"] is False

    second = runner.run(run_id="run-1", resume=True)
    assert second.status == "completed"
    assert second.processed_count == 2
    assert second.failed_count == 0
    assert repository.list_runs()[0]["complete"] is True

    calls_after_resume = len(source.calls)
    third = runner.run(run_id="run-1", resume=True)
    assert third.status == "completed"
    assert len(source.calls) == calls_after_resume


def test_akshare_empty_shape_is_unknown_with_error_snapshot(monkeypatch) -> None:
    from core.fund_classification import AKShareClassificationSource

    class FakeAK:
        @staticmethod
        def fund_portfolio_industry_allocation_em(**kwargs):
            raise ValueError("Length mismatch: Expected axis has 1 elements, new values have 17 elements")

        @staticmethod
        def fund_portfolio_hold_em(**kwargs):
            return []

    monkeypatch.setattr(AKShareClassificationSource, "_akshare", staticmethod(lambda: FakeAK))
    source = AKShareClassificationSource(lookback_years=1)
    result = source.classify_fund(_fund("027760", "普通混合D"))
    assert result.status == "unknown"
    assert result.evidence_type == "no_evidence"
    assert result.response_hash
    assert source.last_snapshots[0]["payload"]["response_available"] is False


def test_manual_overrides_are_append_only_and_latest_value_is_used(tmp_path: Path) -> None:
    repository = ClassificationRepository(tmp_path / "fund_classification.sqlite")
    repository.create_run("run-1", 1)
    repository.write_roster("run-1", _fund("000001"))
    override1 = repository.append_classification_override(
        {
            "override_id": "override-1",
            "run_id": "run-1",
            "fund_code": "000001",
            "industry_code": "881125",
            "weight_pct": 1,
            "operator": "tester",
            "reason": "first review",
        }
    )
    override2 = repository.append_classification_override(
        {
            "override_id": "override-2",
            "run_id": "run-1",
            "fund_code": "000001",
            "industry_code": "881125",
            "weight_pct": 22,
            "operator": "tester",
            "reason": "corrected review",
        }
    )
    assert override1["version"] == 1
    assert override2["version"] == 2
    detail = repository.get_fund("000001", run_id="run-1")
    assert detail is not None
    assert [row["weight_pct"] for row in detail["industries"] if row["industry_code"] == "881125"] == [22.0]


def test_policy_claim_and_theme_outputs_keep_claim_refs_without_broadcasting_targets(tmp_path: Path) -> None:
    repository = ClassificationRepository(tmp_path / "fund_classification.sqlite")
    repository.create_run("run-1", 2)
    roster = [_fund("000001", "汽车混合A"), _fund("000002", "农业混合A")]
    for fund in roster:
        repository.write_roster("run-1", fund)
    results = [
        classify_fund_evidence("000001", "汽车混合A", industry_allocation=[{"industry_code": "881125", "weight_pct": 25}], allocation_complete=True),
        classify_fund_evidence("000002", "农业混合A", industry_allocation=[{"industry_code": "881101", "weight_pct": 35}], allocation_complete=True),
    ]
    for result in results:
        repository.write_classification("run-1", result)
    _, fund_items = repository.list_funds(run_id="run-1", limit=10)
    fund_results = [
        {
            "fund_code": item["fund_code"],
            "status": item["classification_status"],
            "evidence_complete": item["classification"]["evidence_complete"],
            "exposures": item["industries"],
        }
        for item in fund_items
    ]
    claim = {"policy_id": "policy-auto", "claim_id": "claim-auto", "target_id": "automotive"}
    rows = classify_policy_claim_funds(claim, fund_results)
    repository.write_policy_claim("run-1", claim)
    repository.write_policy_outputs("run-1", rows)
    theme = {"theme_id": "automotive", "name": "汽车", "target_ids": ["automotive"]}
    theme_rows = aggregate_policy_theme(theme, [claim], fund_results)
    repository.write_policy_outputs("run-1", (), theme=theme, theme_rows=theme_rows)
    policy_rows = repository.funds_for_policy("policy-auto", run_id="run-1")
    assert {row["fund_code"] for row in policy_rows} == {"000001", "000002"}
    assert all(row["claim_ref"] == "claim-auto" for row in policy_rows)
    assert any(row["relationship"] == "direct" for row in policy_rows)
    assert any(row["relationship"] == "unknown" for row in policy_rows)
    with repository._connect() as connection:
        refs = connection.execute(
            "SELECT claim_refs_json FROM policy_themes WHERE theme_id = ?",
            ("automotive",),
        ).fetchone()[0]
    assert "claim-auto" in refs


def test_official_policy_lane_requires_exact_500_and_has_no_siliconflow_fallback() -> None:
    records = [{"claim_id": f"claim-{index:03d}"} for index in range(500)]
    frozen = freeze_official_policy_claims(records)
    assert len(frozen) == 500
    config = OfficialPolicyLaneConfig()
    assert config.base_url == "https://ai-pixel.online/v1"
    assert config.model == "gpt-5.6-luna"
    assert config.reasoning_effort == "high"


def test_official_policy_reextract_resumes_success_and_appends_failed_retry(tmp_path: Path) -> None:
    from core.fund_classification import run_official_policy_reextract

    records = [{"claim_id": f"claim-{index:03d}"} for index in range(500)]
    output = tmp_path / "official.jsonl"
    calls: list[str] = []

    def extractor(claim, config):
        calls.append(claim["claim_id"])
        if claim["claim_id"] == "claim-000" and calls.count("claim-000") == 1:
            raise RuntimeError("transient")
        return {"status": "completed"}

    first = run_official_policy_reextract(records, extractor=extractor, output_path=output)
    assert first.processed_count == 500
    assert first.failed_count == 1
    assert first.complete is False
    first_lines = len(output.read_text(encoding="utf-8").splitlines())

    second = run_official_policy_reextract(records, extractor=extractor, output_path=output)
    assert second.complete is True
    assert second.failed_count == 0
    assert len(output.read_text(encoding="utf-8").splitlines()) == first_lines + 1
    assert calls.count("claim-001") == 1
    assert calls.count("claim-000") == 2
