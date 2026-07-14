from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import check_backtest_result_artifact as artifact


def _complete_manifest() -> dict[str, object]:
    return {
        "strategy": {
            "strategy_id": "fixture_strategy",
            "strategy_version": "2026-07-08-test",
        },
        "command": "python scripts/run_fixture_backtest.py --config fixtures/config.json",
        "config": {
            "path": "fixtures/config.json",
            "checksum": "sha256:config",
        },
        "code": {
            "commit": "abcdef123456",
            "dirty_worktree": True,
        },
        "universe": {
            "version": "fixture_universe_v1",
            "inclusion_reasons": {"000001": "fixture"},
            "exclusion_reasons": {"000002": "fixture_excluded"},
        },
        "data_sources": [
            {
                "name": "fixture_nav",
                "identity": "local deterministic fixture",
            }
        ],
        "raw_inputs": [
            {
                "path": "fixtures/raw_nav.csv",
                "checksum": "sha256:raw",
            }
        ],
        "fund_nav_basis": [
            {
                "fund_code": "000001",
                "nav_basis": "adjusted_nav",
            }
        ],
        "return_basis": {
            "basis": "adjusted_nav_research_candidate",
            "research_only": False,
            "degraded": False,
        },
        "timing": {
            "signal_date": "2026-01-02",
            "visible_date": "2026-01-02",
            "valuation_date": "2026-01-01",
            "publication_date": "2026-01-02",
            "execution_date": "2026-01-03",
            "confirmation_date": "2026-01-04",
            "settlement_date": "2026-01-05",
        },
        "calendar": {
            "fund_rule_calendar_evidence": "fixture fund rule calendar",
            "qdii_calendar_evidence": "fixture QDII calendar",
        },
        "assumptions": {
            "fees": "fixture fee schedule",
            "slippage": "fixture slippage",
            "quota": "fixture quota rule",
            "suspension": "fixture suspension rule",
        },
        "ledger": {
            "path": "artifacts/ledger.csv",
            "checksum": "sha256:ledger",
        },
        "trades_orders": {
            "path": "artifacts/trades_orders.csv",
            "checksum": "sha256:trades",
        },
        "benchmark": {
            "benchmark_id": "fixture_benchmark",
            "cash_flow_attribution_basis": "time_weighted_fixture",
        },
        "metrics": {
            "path": "artifacts/metrics.json",
            "checksum": "sha256:metrics",
        },
        "logs": {
            "stdout": {
                "path": "artifacts/stdout.log",
                "checksum": "sha256:stdout",
            },
            "stderr": {
                "path": "artifacts/stderr.log",
                "checksum": "sha256:stderr",
            },
            "log": {
                "path": "artifacts/run.log",
                "checksum": "sha256:log",
            },
        },
        "gate_snapshot": {
            "eligibility_status": "BACKTEST_ELIGIBILITY_BLOCKED",
            "credibility_status": "BACKTEST_CREDIBILITY_BLOCKED",
            "blockers": ["fixture_gate_blocked"],
        },
        "permission_flags": {
            "factor_mining_allowed": False,
            "optimization_allowed": False,
            "shadow_allowed": False,
            "production_allowed": False,
        },
    }


def _write_manifest(path: Path, manifest: dict[str, object]) -> Path:
    manifest_path = path / "artifact_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest_path


def _summary(manifest: dict[str, object]) -> dict[str, object]:
    return artifact.build_result_artifact_summary_from_manifest(manifest)


def _first_json_fenced_block(markdown: str) -> str:
    start_marker = "```json"
    start = markdown.index(start_marker) + len(start_marker)
    end = markdown.index("```", start)
    return markdown[start:end].strip()


def test_complete_contract_manifest_is_contract_only_and_unlocks_nothing() -> None:
    summary = _summary(_complete_manifest())

    assert summary["status"] == artifact.STATUS_CONTRACT_ONLY
    assert summary["blockers"] == []
    assert summary["factor_mining_allowed"] is False
    assert summary["optimization_allowed"] is False
    assert summary["shadow_allowed"] is False
    assert summary["production_allowed"] is False
    assert summary["production_grade_credible"] is False
    assert "does not prove real backtest credibility" in summary["explicit_non_promotion_statement"]


def test_schema_document_inline_json_sample_is_contract_only_and_unlocks_nothing() -> None:
    schema_path = Path(__file__).resolve().parents[1] / "docs" / "backtest_result_artifact_manifest_schema.md"
    sample = json.loads(_first_json_fenced_block(schema_path.read_text(encoding="utf-8")))

    summary = artifact.build_result_artifact_summary_from_manifest(sample)

    assert summary["status"] == artifact.STATUS_CONTRACT_ONLY
    assert summary["production_grade_credible"] is False
    assert summary["factor_mining_allowed"] is False
    assert summary["optimization_allowed"] is False
    assert summary["shadow_allowed"] is False
    assert summary["production_allowed"] is False
    assert summary["gate_status_snapshot"]["eligibility_status"] == artifact.ELIGIBILITY_BLOCKED
    assert summary["gate_status_snapshot"]["credibility_status"] == artifact.CREDIBILITY_BLOCKED
    assert summary["blockers"] == []


def test_summary_metrics_only_is_rejected() -> None:
    summary = _summary({"summary_metrics": {"total_return": 0.12, "sharpe": 1.1}})

    assert summary["status"] == artifact.STATUS_REJECTED
    assert "summary_metrics_only_not_credible" in summary["blockers"]
    assert "missing_required_fields" in summary["blockers"]


def test_missing_ledger_or_input_checksums_is_rejected() -> None:
    manifest = _complete_manifest()
    manifest.pop("ledger")
    manifest["raw_inputs"] = [{"path": "fixtures/raw_nav.csv"}]

    summary = _summary(manifest)

    assert summary["status"] == artifact.STATUS_REJECTED
    assert "missing_ledger" in summary["blockers"]
    assert "missing_input_checksums" in summary["blockers"]
    assert "raw_inputs[0].checksum" in summary["missing_fields"]


def test_unknown_nav_basis_is_rejected() -> None:
    manifest = _complete_manifest()
    manifest["fund_nav_basis"] = [{"fund_code": "000001", "nav_basis": "unknown"}]

    summary = _summary(manifest)

    assert summary["status"] == artifact.STATUS_REJECTED
    assert "unknown_nav_basis" in summary["blockers"]


def test_missing_timing_basis_is_rejected() -> None:
    manifest = _complete_manifest()
    timing = dict(manifest["timing"])  # type: ignore[arg-type]
    timing.pop("visible_date")
    manifest["timing"] = timing

    summary = _summary(manifest)

    assert summary["status"] == artifact.STATUS_REJECTED
    assert "missing_timing_basis" in summary["blockers"]
    assert "timing.visible_date" in summary["missing_fields"]


def test_permission_flag_true_is_rejected() -> None:
    manifest = _complete_manifest()
    flags = dict(manifest["permission_flags"])  # type: ignore[arg-type]
    flags["production_allowed"] = True
    manifest["permission_flags"] = flags

    summary = _summary(manifest)

    assert summary["status"] == artifact.STATUS_REJECTED
    assert "permission_flags_not_all_false" in summary["blockers"]
    assert summary["production_allowed"] is False


def test_research_only_or_degraded_basis_is_not_production_grade_credible() -> None:
    manifest = _complete_manifest()
    manifest["return_basis"] = {
        "basis": "acc_nav_research_only",
        "research_only": True,
        "degraded": True,
    }

    summary = _summary(manifest)

    assert summary["status"] == artifact.STATUS_CONTRACT_ONLY
    assert summary["production_grade_credible"] is False
    assert summary["production_allowed"] is False


def test_cli_json_output_is_parseable_and_table_contains_status_and_blockers(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    manifest_path = _write_manifest(tmp_path, _complete_manifest())

    rc_json = artifact.main([str(manifest_path), "--format", "json"])
    json_output = capsys.readouterr().out
    parsed = json.loads(json_output)

    rc_table = artifact.main([str(manifest_path), "--format", "table"])
    table_output = capsys.readouterr().out

    assert rc_json == 0
    assert parsed["status"] == artifact.STATUS_CONTRACT_ONLY
    assert parsed["factor_mining_allowed"] is False
    assert parsed["optimization_allowed"] is False
    assert parsed["shadow_allowed"] is False
    assert parsed["production_allowed"] is False
    assert rc_table == 0
    assert "status" in table_output
    assert "blockers" in table_output
    assert not (tmp_path / "data").exists()
    assert not (tmp_path / "results").exists()
