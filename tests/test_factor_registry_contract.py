from __future__ import annotations

import json


def test_policy_and_report_catalog_are_separate_and_extensible() -> None:
    from core.factor_registry import (
        _register_catalog_factors,
        factors_by_domain,
        factor_to_dict,
        selectable_factors,
    )

    registry = _register_catalog_factors()
    policy = factors_by_domain(registry, "policy")
    report = factors_by_domain(registry, "report")

    assert policy
    assert report
    assert all(item.domain == "policy" for item in policy.values())
    assert all(item.domain == "report" for item in report.values())
    assert registry["sector.report_attention_surge"].entity_level == "sector"
    assert registry["sector.report_attention_surge"].family == "attention"

    diagnostic = registry["policy.policy_report_count"]
    assert diagnostic.kind == "diagnostic"
    assert "policy.policy_report_count" not in selectable_factors(registry)

    metadata = factor_to_dict(registry["sector.report_attention_surge"])
    assert metadata["parameters"] == {
        "lookback": 60,
        "min_count": 5,
        "multiple": 2.0,
    }
    assert metadata["lifecycle"] == "candidate"
    assert metadata["timing_status"] == "not_established"


def test_catalog_is_authoritative_for_configured_sources(tmp_path, monkeypatch) -> None:
    from core import factor_registry as fr

    catalog_path = tmp_path / "factor_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "factors": [
                    {
                        "name": "policy.explicit_candidate",
                        "source": "policy",
                        "domain": "policy",
                        "family": "event",
                        "entity_level": "market",
                        "kind": "derived",
                        "producer": "test",
                        "direction": 0,
                        "computation": "explicit test factor",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    data_dir = tmp_path / "data"
    policy_dir = data_dir / "factor" / "daily"
    policy_dir.mkdir(parents=True)
    (policy_dir / "2026-01-01.json").write_text(
        json.dumps(
            {
                "date": "2026-01-01",
                "accidental_numeric_column": 123.0,
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(fr, "FACTOR_CATALOG_PATH", catalog_path)
    monkeypatch.setattr(fr, "DATA_DIR", data_dir)
    registry = fr.build_registry()

    assert "policy.explicit_candidate" in registry
    assert "policy.accidental_numeric_column" not in registry


def test_retired_factor_is_not_selectable() -> None:
    from core.factor_registry import FactorDef, selectable_factors

    factor = FactorDef(
        name="report.retired_example",
        source="sector",
        direction=1,
        computation="old definition",
        domain="report",
        lifecycle="retired",
    )

    assert selectable_factors({factor.name: factor}) == {}


def test_market_catalog_is_authoritative_and_market_level(tmp_path, monkeypatch) -> None:
    """market.* 显式进 catalog 后不再被 JSON 自动发现误标基金级。"""
    from core import factor_registry as fr

    catalog_path = tmp_path / "factor_catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "factors": [
                    {
                        "name": "market.momentum_5d",
                        "source": "market",
                        "domain": "market",
                        "family": "momentum",
                        "entity_level": "market",
                        "kind": "base",
                        "producer": "scripts.market_mine.build_market_factors",
                        "direction": 1,
                        "expected_direction": 1,
                        "computation": "沪深300 5日收益率",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    data_dir = tmp_path / "data"
    market_dir = data_dir / "factor" / "daily" / "market"
    market_dir.mkdir(parents=True)
    (market_dir / "2026-01-01.json").write_text(
        json.dumps(
            {
                "date": "2026-01-01",
                "momentum_5d": 0.01,
                "accidental_numeric_column": 42.0,
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(fr, "FACTOR_CATALOG_PATH", catalog_path)
    monkeypatch.setattr(fr, "DATA_DIR", data_dir)
    registry = fr.build_registry()

    factor = registry["market.momentum_5d"]
    assert factor.entity_level == "market"
    assert factor.source == "market"
    assert factor.producer == "scripts.market_mine.build_market_factors"
    assert factor.computation == "沪深300 5日收益率"
    # catalog 权威：自动发现路径被关闭，非法数字列不再混入
    assert "market.accidental_numeric_column" not in registry
