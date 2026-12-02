import json

import pandas as pd
import pytest

from core.backtest.contract import research_contract_fields, validate_result_gate
from scripts import check_backtest_result_artifact as artifact
from scripts import ic_suite


@pytest.fixture
def all_pass():
    return {
        "calculation": {"status": "pass", "ref": "metrics.json"},
        "reproducibility": {"status": "pass", "ref": "replay_comparison.json"},
        "research_credibility": {"status": "pass", "ref": "research_checks.json"},
        "existing_production_authorization": "granted",
    }


@pytest.mark.parametrize("authorization", [None, "", "Granted", "granted ", "denide", True, 1, []])
def test_invalid_authorization_is_denied(all_pass, authorization):
    all_pass["existing_production_authorization"] = authorization
    validated = validate_result_gate(all_pass, trusted_authorization="granted")
    assert validated["existing_production_authorization"] == "denied"
    assert validated["production_allowed"] is False
    all_pass["existing_production_authorization"] = "granted"
    assert validate_result_gate(all_pass, trusted_authorization=authorization)["production_allowed"] is False


@pytest.mark.parametrize("layer", ["calculation", "reproducibility", "research_credibility"])
@pytest.mark.parametrize("status", ["not_run", "blocked", "fail"])
def test_any_non_pass_prevents_promotion(all_pass, layer, status):
    all_pass[layer] = {"status": status, "reason": "fixture"}
    assert validate_result_gate(all_pass, trusted_authorization="granted")["production_allowed"] is False
    with pytest.raises(ValueError, match="production_allowed conflicts"):
        validate_result_gate(
            {**all_pass, "production_allowed": True}, trusted_authorization="granted"
        )


def test_exact_boolean_and_both_directions_of_permission_conflict(all_pass):
    assert validate_result_gate(all_pass)["production_allowed"] is False
    assert validate_result_gate(all_pass, trusted_authorization="granted")["production_allowed"] is True
    for claim in (False, 1, "true", None):
        with pytest.raises(ValueError, match="production_allowed conflicts"):
            validate_result_gate(
                {**all_pass, "production_allowed": claim}, trusted_authorization="granted"
            )
    del all_pass["existing_production_authorization"]
    assert validate_result_gate(all_pass, trusted_authorization="granted")["production_allowed"] is False


def test_manifest_loader_rejects_self_reported_authorization(all_pass, tmp_path):
    path = tmp_path / "external.json"
    path.write_text(json.dumps({**all_pass, "production_allowed": True}), encoding="utf-8")
    with pytest.raises(artifact.ArtifactInputError, match="production_allowed conflicts"):
        artifact.build_result_artifact_summary(path)


def test_manifest_hash_alone_is_not_replay_evidence():
    result = research_contract_fields(
        input_manifest_sha256="a" * 64, return_basis="unit_nav", timing_contract={}
    )
    assert result["reproducibility"]["status"] == "not_run"
    result["reproducibility"] = {"status": "pass", "input_manifest_sha256": "a" * 64}
    with pytest.raises(ValueError, match="missing result Gate evidence: reproducibility"):
        validate_result_gate(result)


def test_full_entry_exposes_calculated_ic_below_formal_threshold(monkeypatch, tmp_path, capsys):
    dates = pd.date_range("2024-01-01", periods=7)
    nav = pd.DataFrame(
        {
            f"f{i:02d}": [1 + i * day * day / 10000 for day in range(len(dates))]
            for i in range(1, 31)
        },
        index=dates,
    )
    values = {code: float(i) for i, code in enumerate(nav.columns)}
    panels = {"f": {dates[0]: values, dates[1]: dict(list(values.items())[:-1]), dates[-1]: values}}
    market = {"market.m": {day: {"_m": float(i)} for i, day in enumerate(dates)}}
    monkeypatch.setattr(ic_suite, "IC_OUT_DIR", tmp_path)
    monkeypatch.setattr(ic_suite, "load_nav_data", lambda *args: ({}, nav))
    monkeypatch.setattr(ic_suite, "build_monthly_dates", lambda *args: list(dates))
    monkeypatch.setattr(ic_suite, "_try_cache_panels", lambda *args: (panels, {"f": 1}))
    monkeypatch.setattr(ic_suite, "load_json_factor_panels", lambda *args: (market, {}))
    monkeypatch.setattr("sys.argv", ["ic_suite.py", "full", "--forward", "1"])

    ic_suite.main()

    report = json.loads(next(tmp_path.glob("ic_full_*.json")).read_text(encoding="utf-8"))
    assert report["results"] == []
    cross_section, time_series = report["exploratory_results"]
    assert cross_section["spearman_ic"] == pytest.approx(1)
    assert cross_section["period_samples"] == {"2024-01-01": 30, "2024-01-02": 29, "2024-01-07": 0}
    assert cross_section["n_periods"] == 1
    assert cross_section["required_periods"] == 12
    assert cross_section["invalid_reason_counts"]["insufficient_cross_section"] == 2
    assert time_series["spearman_ic"] == pytest.approx(1)
    assert time_series["n_periods"] == 6
    assert time_series["required_periods"] == 20
    assert time_series["period_samples"]["2024-01-07"] == 0
    assert report["data_basis"]["horizon_unit"] == "effective_nav_observations"
    assert report["data_basis"]["min_cross_section_samples"] == 30
    assert report["calculation"]["status"] == "pass"
    assert report["reproducibility"]["status"] == "not_run"
    assert report["research_credibility"]["status"] == "blocked"
    assert report["production_allowed"] is False
    assert "有效期数 1/12" in capsys.readouterr().out
