"""Read-only research result APIs for future frontend consumers."""

from __future__ import annotations

import json


def _write_walkforward_artifact(root):
    run_dir = root / "qdii_factor_t_walkforward_test"
    run_dir.mkdir()
    manifest = {
        "status": "BACKTEST_CREDIBILITY_BLOCKED",
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "fund_codes": ["000001"],
        "config": {"train_days": 5, "test_days": 2},
        "date_range": {"start": "2020-01-01", "end": "2020-01-10"},
        "manifest_sha256": "manifest-hash",
    }
    result = {
        "status": "BACKTEST_CREDIBILITY_BLOCKED",
        "artifact_type": "RESEARCH_QDII_FACTOR_T_WALK_FORWARD",
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "config": {"train_days": 5, "test_days": 2},
        "summaries": [{"scope": "oos", "n_oos_windows": 1}],
        "holdout_summaries": [{"scope": "holdout", "n_holdout_windows": 1}],
        "acceptance": {"passed": False},
        "folds": [{"fold_id": "oos_01", "holdout": False}],
        "final_holdout": {"fold_id": "holdout"},
        "comparisons": [
            {
                "code": "000001",
                "fold_id": "oos_01",
                "daily": [{"date": "2020-01-03"}],
            }
        ],
        "canonical_result_hash": "result-hash",
        "manifest_sha256": "manifest-hash",
    }
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    (run_dir / "result.json").write_text(json.dumps(result), encoding="utf-8")
    return run_dir


def test_walkforward_latest_is_compact_and_fail_closed(monkeypatch, tmp_path) -> None:
    from api import server

    run_dir = _write_walkforward_artifact(tmp_path)
    (tmp_path / "incomplete").mkdir()
    monkeypatch.setattr(server, "RESEARCH_WALKFORWARD_ROOT", tmp_path)

    payload = server.api_research_walkforward()
    assert payload["availability"] == "available"
    assert payload["run"]["run_id"] == run_dir.name
    assert payload["summary"]["oos"][0]["scope"] == "oos"
    assert payload["folds"] == [{"fold_id": "oos_01", "holdout": False}]
    assert payload["comparison_count"] == 1
    assert payload["comparisons"] == []
    assert payload["research_only"] is True
    assert payload["gate_unlock"] is False
    assert payload["production_allowed"] is False

    detailed = server.api_research_walkforward(
        include_comparisons=True, include_daily=False
    )
    assert detailed["comparisons"][0]["code"] == "000001"
    assert "daily" not in detailed["comparisons"][0]

    with_daily = server.api_research_walkforward(
        include_comparisons=True, include_daily=True
    )
    assert with_daily["comparisons"][0]["daily"] == [{"date": "2020-01-03"}]


def test_walkforward_run_listing_and_path_validation(monkeypatch, tmp_path) -> None:
    from api import server

    run_dir = _write_walkforward_artifact(tmp_path)
    monkeypatch.setattr(server, "RESEARCH_WALKFORWARD_ROOT", tmp_path)

    listing = server.api_research_walkforward_runs(limit=10)
    assert listing["count"] == 1
    assert listing["items"][0]["run_id"] == run_dir.name

    invalid = server.api_research_walkforward_run("../escape")
    assert invalid.status_code == 400


def test_backtest_result_api_reads_whitelisted_csv_only(monkeypatch, tmp_path) -> None:
    from api import server

    (tmp_path / "unified_backtest.csv").write_text(
        "month,strategy_return\n2020-01,0.01\n2020-02,0.02\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "RESULTS_DIR", tmp_path)

    listing = server.api_research_backtests()
    assert listing["count"] == 1
    assert listing["items"][0]["id"] == "unified"

    page = server.api_research_backtest_result("unified", limit=1, offset=1)
    assert page["summary"]["row_count"] == 2
    assert page["data"] == [{"month": "2020-02", "strategy_return": "0.02"}]
    assert page["months"] == page["data"]
    assert page["research_only"] is True
    assert page["gate_unlock"] is False
    assert page["production_allowed"] is False

    invalid = server.api_research_backtest_result("../../unified")
    assert invalid.status_code == 400
