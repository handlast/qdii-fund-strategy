from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from core.fund_classification import ClassificationRepository, ClassificationResult, FundRecord, IndustryExposure


def _seed(path: Path) -> None:
    repository = ClassificationRepository(path)
    repository.create_run("run-1", 2)
    repository.write_roster("run-1", FundRecord("000001", "汽车混合A", "混合型-偏股"))
    repository.write_roster("run-1", FundRecord("000002", "农业混合A", "混合型-偏股"))
    repository.write_classification(
        "run-1",
        ClassificationResult(
            "000001",
            "resolved",
            "industry_allocation",
            (IndustryExposure("881125", 25, "2025-12-31", "industry_allocation", "fake", "h1", True),),
            source="fake",
            response_hash="h1",
            evidence_complete=True,
        ),
    )
    repository.write_classification(
        "run-1",
        ClassificationResult(
            "000002",
            "resolved",
            "industry_allocation",
            (IndustryExposure("881101", 40, "2025-12-31", "industry_allocation", "fake", "h2", True),),
            source="fake",
            response_hash="h2",
            evidence_complete=True,
        ),
    )
    repository.finalize_run("run-1", manifest_root=path.parent / "manifests")


def test_classification_api_paginates_and_keeps_auto_control_separate(monkeypatch, tmp_path: Path) -> None:
    from api import server

    db_path = tmp_path / "fund_classification.sqlite"
    _seed(db_path)
    monkeypatch.setattr(server, "FUND_CLASSIFICATION_DB_PATH", db_path)
    client = TestClient(server.app)

    runs = client.get("/api/research/fund-classification/runs", params={"limit": 1}).json()
    assert runs["count"] == 1
    assert runs["items"][0]["complete"] is True
    assert runs["research_only"] is True
    assert runs["gate_unlock"] is False
    assert runs["production_allowed"] is False

    page = client.get("/api/research/fund-classification/funds", params={"limit": 1, "offset": 1}).json()
    assert page["total"] == 2
    assert page["count"] == 1

    auto = client.get("/api/research/fund-classification/industries/881125/funds").json()
    assert [item["fund_code"] for item in auto["items"]] == ["000001"]
    assert all(item["fund_code"] != "000002" for item in auto["items"])

    detail = client.get("/api/research/fund-classification/funds/000001").json()
    assert detail["item"]["classification_status"] == "resolved"


def test_classification_admin_requires_token_and_returns_conflict(monkeypatch, tmp_path: Path) -> None:
    from api import server

    db_path = tmp_path / "fund_classification.sqlite"
    _seed(db_path)
    monkeypatch.setattr(server, "FUND_CLASSIFICATION_DB_PATH", db_path)
    client = TestClient(server.app)
    body = {
        "override_id": "override-1",
        "run_id": "run-1",
        "fund_code": "000001",
        "industry_code": "881125",
        "weight_pct": 22,
        "operator": "tester",
        "reason": "review",
    }

    assert client.post("/api/research/fund-classification/admin/fund-overrides", json=body).status_code == 403
    monkeypatch.setenv("FUND_CLASSIFICATION_ADMIN_TOKEN", "secret")
    created = client.post(
        "/api/research/fund-classification/admin/fund-overrides",
        json=body,
        headers={"X-Fund-Classification-Admin-Token": "secret"},
    )
    assert created.status_code == 200
    assert created.json()["override"]["version"] == 1

    conflict = client.post(
        "/api/research/fund-classification/admin/fund-overrides",
        json={**body, "weight_pct": 23},
        headers={"Authorization": "Bearer secret"},
    )
    assert conflict.status_code == 409

    mapping = client.post(
        "/api/research/fund-classification/policies/p-auto/target-overrides",
        json={"claim_id": "claim-auto", "industry_code": "881125", "operator": "tester", "reason": "mapping review"},
        headers={"X-Admin-Token": "secret"},
    )
    assert mapping.status_code == 200
    assert mapping.json()["override"]["policy_id"] == "p-auto"
