from __future__ import annotations

import pandas as pd

from scripts.research_policy_cluster_control import (
    _guard_output_lineage,
    build_cluster_periods,
    build_clusters,
)


def test_cluster_control_equal_weights_industries_before_ic() -> None:
    dates = pd.date_range("2023-01-03", periods=3, freq="B")
    nav = {
        "f1": pd.Series([1.0, 1.1, 1.2], index=dates),
        "f2": pd.Series([1.0, 1.1, 1.2], index=dates),
        "f3": pd.Series([1.0, 0.9, 0.8], index=dates),
        "f4": pd.Series([1.0, 0.9, 0.8], index=dates),
        "f5": pd.Series([1.0, 1.0, 1.0], index=dates),
        "f6": pd.Series([1.0, 1.0, 1.0], index=dates),
    }
    benchmark = pd.Series([1.0, 1.0, 1.0], index=dates)
    relations = [
        {"event_date": "2023-01-03", "ths_code": "a", "fund_code": "f1", "factor_value": 1.0, "research_only": True, "candidate_status": "candidate_only"},
        {"event_date": "2023-01-03", "ths_code": "a", "fund_code": "f2", "factor_value": 1.0, "research_only": True, "candidate_status": "candidate_only"},
        {"event_date": "2023-01-03", "ths_code": "b", "fund_code": "f3", "factor_value": 2.0, "research_only": True, "candidate_status": "candidate_only"},
        {"event_date": "2023-01-03", "ths_code": "b", "fund_code": "f4", "factor_value": 2.0, "research_only": True, "candidate_status": "candidate_only"},
        {"event_date": "2023-01-03", "ths_code": "c", "fund_code": "f5", "factor_value": 3.0, "research_only": True, "candidate_status": "candidate_only"},
        {"event_date": "2023-01-03", "ths_code": "c", "fund_code": "f6", "factor_value": 3.0, "research_only": True, "candidate_status": "candidate_only"},
    ]

    periods = build_cluster_periods(
        build_clusters(relations),
        nav,
        benchmark,
        horizon=1,
        min_clusters=3,
        min_funds_per_cluster=2,
    )

    assert periods[0]["n_clusters"] == 3
    assert periods[0]["n_funds"] == 6
    assert periods[0]["ic"] is not None


def test_cluster_control_refuses_lineage_overwrite(tmp_path) -> None:
    relations = tmp_path / "relations.jsonl"
    nav = tmp_path / "000001.csv"
    relations.write_text("{}\n", encoding="utf-8")
    nav.write_text("date,nav\n2023-01-03,1\n", encoding="utf-8")
    output = tmp_path / "output"
    output.mkdir()
    (output / "manifest.json").write_text(
        __import__("json").dumps(
            {
                "inputs": {
                    "relations": {"sha256": "0" * 64},
                    "nav_files": [{"code": "000001", "sha256": "0" * 64}],
                },
                "research_config": {"min_clusters": 5},
            }
        ),
        encoding="utf-8",
    )

    import pytest

    with pytest.raises(RuntimeError, match="different input lineage"):
        _guard_output_lineage(
            output,
            relations_path=relations,
            nav_paths={"000001": nav},
            research_config={"min_clusters": 5},
        )
