from __future__ import annotations

from pathlib import Path

from scripts.audit_policy_factor_research import audit_dataset


def test_audit_missing_store_does_not_create_catalog(tmp_path: Path) -> None:
    root = tmp_path / "missing-store"

    report = audit_dataset(root)

    assert report["status"] == "blocked"
    assert report["blockers"] == ["persistent_store_catalog_missing"]
    assert not root.exists()


def test_audit_existing_empty_store_reports_missing_views(tmp_path: Path) -> None:
    root = tmp_path / "store"
    root.mkdir()
    (root / "catalog.sqlite3").touch()

    report = audit_dataset(root)

    assert report["status"] == "blocked"
    assert report["errors"]
    assert any("policy_inputs" in error for error in report["errors"])
    assert any("policy_input::" in error for error in report["errors"])
