from __future__ import annotations

import json
import sys

import pandas as pd
import pytest


def test_factor_walkforward_rejection_writes_manifest(monkeypatch, tmp_path) -> None:
    from scripts import factor_walkforward as walkforward

    def reject_all(*_args, rejections=None, **_kwargs):
        rejections["BAD001"] = "nav_contract_rejected: missing source metadata"
        return {}

    monkeypatch.setattr(walkforward, "OUT_DIR", tmp_path)
    monkeypatch.setattr(walkforward, "load_all_nav", reject_all)
    monkeypatch.setattr(sys, "argv", ["factor_walkforward.py", "--min-nav", "1"])

    with pytest.raises(SystemExit) as exc_info:
        walkforward.main()

    assert exc_info.value.code == 1
    result_path = next(tmp_path.glob("factor_walkforward_*.json"))
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    assert payload["nav_contract_rejected"] is True
    assert payload["results"] == []
    assert payload["nav_exclusion_reasons"]["nav_contract_rejected"]["BAD001"]

    manifest_path = next((tmp_path / "research_runs").glob("*/run_manifest.json"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert manifest["exclusions"]["nav_contract_rejected"]["BAD001"]


def test_ic_all_sources_rejection_writes_manifest_without_ic(monkeypatch, tmp_path) -> None:
    from scripts import ic_all_sources

    frame = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=3),
            "nav": [1.0, 1.1, 1.2],
        }
    )
    monkeypatch.setattr(ic_all_sources, "IC_OUT_DIR", tmp_path)
    monkeypatch.setattr(ic_all_sources, "load_nav_data", lambda *_args, **_kwargs: {"BAD001": frame})
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "ic_all_sources.py",
            "--min-nav",
            "1",
            "--min-funds",
            "1",
            "--max-funds",
            "1",
        ],
    )

    ic_all_sources.main()

    result_path = next(tmp_path.glob("ic_all_sources_*.json"))
    payload = json.loads(result_path.read_text(encoding="utf-8"))
    assert payload["nav_contract_rejected"] is True
    assert payload["results"] == {}
    assert "BAD001" in payload["nav_exclusion_reasons"]["nav_contract_rejected"]

    manifest_path = next((tmp_path / "research_runs").glob("*/run_manifest.json"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["status"] == "BACKTEST_CREDIBILITY_BLOCKED"
