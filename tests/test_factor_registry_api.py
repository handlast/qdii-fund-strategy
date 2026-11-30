"""因子注册表 + IC 只读 API（供前端消费）。"""

from __future__ import annotations

import json


def _write_artifacts(root):
    reg_dir = root / "factor"
    reg_dir.mkdir(parents=True)
    tsf_name = 'value__fft_coefficient__attr_"real"__coeff_31'
    (reg_dir / "registered_factors.json").write_text(
        json.dumps(
            {
                "date": "2026-08-17",
                "ic_source": "ic_all_sources_latest.json",
                "oos_source": "factor_oos_ic_latest.json",
                "count": 2,
                "factors": {
                    "mom_1m": {
                        "name": "mom_1m",
                        "source": "nav",
                        "direction": 1,
                        "computation": "近1月动量",
                        "category": "momentum",
                        "domain": "nav",
                        "family": "momentum",
                        "entity_level": "fund",
                        "kind": "derived",
                        "producer": "core.factor_utils.compute_nav_factors",
                        "lifecycle": "active",
                        "oos_validation_status": "candidate",
                        "oos_months": 229,
                        "mean_ic": 0.112282,
                        "icir": 0.319,
                        "positive_pct": 0.6471,
                        "wf_oos_ic": 0.034561,
                        "wf_oos_icir": 0.1189,
                        "wf_oos_decay": 0.0125,
                    },
                    tsf_name: {
                        "name": tsf_name,
                        "source": "tsfresh",
                        "direction": 1,
                        "computation": "tsfresh.asof(...)",
                        "category": "tsfresh",
                        "domain": "tsfresh",
                        "family": "tsfresh",
                        "entity_level": "fund",
                        "kind": "derived",
                        "producer": "scripts.tsfresh_asof_snapshots.py",
                        "lifecycle": "candidate",
                        "oos_validation_status": "pending",
                        "oos_months": 5,
                        "mean_ic": 0.168573,
                        "icir": 0.7544,
                        "positive_pct": 0.7059,
                        "wf_oos_ic": 0.214615,
                        "wf_oos_icir": 0.5,
                        "wf_oos_decay": 0.01,
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    ic_dir = reg_dir / "ic"
    ic_dir.mkdir()
    (ic_dir / "ic_all_sources_latest.json").write_text(
        json.dumps(
            {
                "results": {
                    "mom_1m": {"spearman_ic": 0.112282, "source": "nav", "direction": "+"}
                }
            }
        ),
        encoding="utf-8",
    )
    tsfresh_dir = reg_dir / "tsfresh"
    tsfresh_dir.mkdir()
    (tsfresh_dir / "tsfresh_ic_asof_latest.json").write_text(
        json.dumps(
            {
                "results": {
                    tsf_name: {"spearman_ic": 0.168573, "source": "tsfresh", "direction": "+"}
                }
            }
        ),
        encoding="utf-8",
    )
    oos_dir = reg_dir / "oos"
    oos_dir.mkdir()
    (oos_dir / "factor_oos_ic_latest.json").write_text(
        json.dumps(
            {
                "results": {
                    "mom_1m": {"wf_oos_ic": 0.034561, "oos_n_periods": 229},
                    tsf_name: {"wf_oos_ic": 0.214615, "oos_n_periods": 5},
                }
            }
        ),
        encoding="utf-8",
    )
    return tsf_name


def test_factors_default_payload(monkeypatch, tmp_path) -> None:
    from api import server

    _write_artifacts(tmp_path)
    monkeypatch.setattr(server, "DATA", tmp_path)
    payload = server.api_factors()
    assert payload["schema_version"] == 1
    assert payload["count"] == 2
    assert payload["factors"]["mom_1m"]["wf_oos_ic"] == 0.034561
    assert payload["factors"]["mom_1m"]["lifecycle"] == "active"


def _fake_registry():
    from core.factor_registry import FactorDef

    return {
        "mom_1m": FactorDef(
            name="mom_1m", source="nav", direction=1,
            computation="近1月动量", category="momentum", domain="nav",
            family="momentum", entity_level="fund",
        ),
        "max_dd_duration": FactorDef(
            name="max_dd_duration", source="nav", direction=-1,
            computation="最大回撤持续天数", category="risk", domain="nav",
            family="risk", entity_level="fund",
        ),
    }


def test_factors_filtered_by_source_and_sort(monkeypatch, tmp_path) -> None:
    from api import server

    _write_artifacts(tmp_path)
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "_api_factor_registry", _fake_registry)
    payload = server.api_factors(source="nav", sort="oos_ic", limit=5)
    assert payload["filters"]["source"] == "nav"
    assert payload["total"] == 2
    # mom_1m 有 OOS IC，max_dd_duration 无 → mom_1m 排前
    assert list(payload["factors"]) == ["mom_1m", "max_dd_duration"]
    assert payload["count"] == 2
    assert payload["factors"]["mom_1m"]["wf_oos_ic"] == 0.034561


def test_factors_filter_has_wf_oos_and_min_ic(monkeypatch, tmp_path) -> None:
    from api import server

    _write_artifacts(tmp_path)
    monkeypatch.setattr(server, "DATA", tmp_path)
    monkeypatch.setattr(server, "_api_factor_registry", _fake_registry)
    payload = server.api_factors(has_wf_oos=True, min_abs_ic=0.1, sort="ic")
    names = list(payload["factors"])
    # tsfresh（IC 0.169）与 mom_1m（IC 0.112）都过阈值且有 OOS 证据；
    # max_dd_duration 无 OOS 证据被剔除
    assert names == ['value__fft_coefficient__attr_"real"__coeff_31', "mom_1m"]
    assert payload["total"] == 2


def test_factors_entity_level_uses_catalog(monkeypatch, tmp_path) -> None:
    """entity_level=market 过滤走 catalog/内存注册表，而非基金级注册表。"""
    from core.factor_registry import FactorDef
    from api import server

    _write_artifacts(tmp_path)
    monkeypatch.setattr(server, "DATA", tmp_path)
    fake_registry = {
        "market.momentum_5d": FactorDef(
            name="market.momentum_5d",
            source="market",
            direction=1,
            computation="沪深300 5日收益率",
            domain="market",
            family="momentum",
            entity_level="market",
        ),
        "sector.report_attention_surge": FactorDef(
            name="sector.report_attention_surge",
            source="sector",
            direction=1,
            computation="attention surge",
            domain="report",
            family="attention",
            entity_level="sector",
        ),
    }
    monkeypatch.setattr(server, "_api_factor_registry", lambda: fake_registry)
    payload = server.api_factors(entity_level="market")
    assert list(payload["factors"]) == ["market.momentum_5d"]
    assert payload["factors"]["market.momentum_5d"]["entity_level"] == "market"


def test_factor_detail_merges_registry_ic_oos_audit(monkeypatch, tmp_path) -> None:
    from api import server

    tsf_name = _write_artifacts(tmp_path)
    monkeypatch.setattr(server, "DATA", tmp_path)

    detail = server.api_factor_detail("mom_1m")
    assert detail["registered"]["lifecycle"] == "active"
    assert detail["ic"]["spearman_ic"] == 0.112282
    assert detail["oos"]["wf_oos_ic"] == 0.034561
    assert detail["audit"]["registered_at"] == "2026-08-17"

    # tsfresh 因子 IC 走 as-of 兜底
    detail = server.api_factor_detail(tsf_name)
    assert detail["ic"]["spearman_ic"] == 0.168573
    assert detail["registered"]["lifecycle"] == "candidate"
    assert detail["oos"]["oos_n_periods"] == 5

    missing = server.api_factor_detail("not_a_factor")
    assert missing.status_code == 404


def test_ic_sources_and_detail_fallback(monkeypatch, tmp_path) -> None:
    from api import server

    tsf_name = _write_artifacts(tmp_path)
    monkeypatch.setattr(server, "DATA", tmp_path)

    tsfresh = server.api_ic(source="tsfresh")
    assert tsfresh["results"][tsf_name]["spearman_ic"] == 0.168573
    assert tsfresh["research_only"] is True

    oos = server.api_ic(source="oos")
    assert oos["results"]["mom_1m"]["oos_n_periods"] == 229

    bad = server.api_ic(source="bad")
    assert bad.status_code == 400

    detail = server.api_ic_detail(tsf_name)
    assert detail["spearman_ic"] == 0.168573
    assert detail["ic_source"] == "tsfresh_ic_asof_latest.json"
    assert detail["wf_oos_ic"] == 0.214615
    assert detail["oos_months"] == 5
