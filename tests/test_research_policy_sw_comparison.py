from __future__ import annotations

import json

import pandas as pd
import pytest

from scripts.research_policy_sw_comparison import (
    PolicySWComparisonError,
    SW_CODE_NAMES,
    build_coarse_factor_rows,
    load_close_panel,
)


def test_coarse_mapping_keeps_only_unambiguous_event_declared_sw_name() -> None:
    events = [
        {"event_id": "e1", "sw_industry": ["农林牧渔"], "research_only": True},
        {
            "event_id": "e2",
            "sw_industry": ["农林牧渔", "基础化工"],
            "research_only": True,
        },
    ]
    factors = [
        {
            "event_ids": ["e1"],
            "event_date": "2023-01-03",
            "factor_value": 2.0,
            "research_only": True,
        },
        {
            "event_ids": ["e2"],
            "event_date": "2023-01-04",
            "factor_value": 3.0,
            "research_only": True,
        },
    ]

    rows, excluded = build_coarse_factor_rows(events, factors)

    assert rows == [
        {
            "event_date": "2023-01-03",
            "ths_code": "801010",
            "factor_value": 2.0,
            "event_ids": ["e1"],
            "mapping_basis": "event_declared_sw_first_level_comparison",
            "research_only": True,
        }
    ]
    assert excluded["ambiguous_event_industry"] == 1


def test_coarse_mapping_rejects_non_research_input() -> None:
    with pytest.raises(PolicySWComparisonError, match="event input"):
        build_coarse_factor_rows(
            [{"event_id": "e1", "sw_industry": ["农林牧渔"]}],
            [],
        )


def test_close_panel_loader_preserves_dates_and_rejects_duplicates(tmp_path) -> None:
    path = tmp_path / "panel.jsonl"
    rows = [
        {"date": "2023-01-03", "sw_code": code, "close": 100}
        for code in SW_CODE_NAMES
    ]
    rows.extend(
        [
            {"date": "2023-01-04", "sw_code": code, "close": 101}
            for code in SW_CODE_NAMES
        ]
    )
    path.write_text(
        "".join(
            json.dumps(row, ensure_ascii=False) + "\n"
            for row in rows
        ),
        encoding="utf-8",
    )

    loaded = load_close_panel(path)

    assert set(loaded) == set(SW_CODE_NAMES)
    assert loaded["801010"].index.equals(
        pd.DatetimeIndex(["2023-01-03", "2023-01-04"])
    )
    assert loaded["801010"].iloc[-1] == pytest.approx(101.0)

    path.write_text(
        path.read_text(encoding="utf-8")
        + json.dumps({"date": "2023-01-04", "sw_code": "801010", "close": 102})
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(PolicySWComparisonError, match="duplicate close row"):
        load_close_panel(path)


def test_close_panel_loader_rejects_a_partial_fixed_comparison_universe(tmp_path) -> None:
    path = tmp_path / "partial.jsonl"
    path.write_text(
        json.dumps(
            {"date": "2023-01-03", "sw_code": next(iter(SW_CODE_NAMES)), "close": 100}
        )
        + "\n",
        encoding="utf-8",
    )

    with pytest.raises(PolicySWComparisonError, match="close panel is incomplete"):
        load_close_panel(path)
