from __future__ import annotations

import json

from scripts.factor_closure_audit import build_closure_audit


def _write(path, payload) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def test_factor_closure_audit_is_fail_closed(tmp_path) -> None:
    catalog = tmp_path / "catalog.json"
    fund = tmp_path / "fund.json"
    industry = tmp_path / "industry.json"
    gp = tmp_path / "gp.json"
    ga = tmp_path / "ga.json"
    _write(catalog, {
        "factors": [
            {"name": "policy.p", "domain": "policy", "entity_level": "market"},
            {"name": "industry.i", "domain": "report", "entity_level": "industry"},
        ],
    })
    _write(fund, {"factors": {"fund.f": {"entity_level": "fund"}}})
    _write(industry, {"factors": {
        "industry.i": {
            "entity_level": "industry",
            "oos_validation_status": "validated",
            "selection_eligible": False,
        },
    }})
    _write(gp, {
        "params": {"pop": 100, "gen": 3, "seeds": [7, 42, 2024]},
        "result": {"n_windows": 43, "avg_oos_ic": 0.0},
    })
    _write(ga, {"result": {"n_windows": 43}})

    result = build_closure_audit(
        catalog_path=catalog,
        fund_registry_path=fund,
        industry_registry_path=industry,
        gp_path=gp,
        ga_path=ga,
        formal_eligible_names=set(),
    )

    assert result["status"] == "blocked"
    assert "gp_fixed_official_artifact_incomplete" in result["blockers"]
    assert "no_formal_selection_eligible_factors" in result["blockers"]
    assert "formal_gate_blocked" in result["blockers"]
    assert result["layers"]["policy"]["route"] == "market_layer_only"
    assert result["layers"]["industry"]["oos_status"] == {"validated": 1}
