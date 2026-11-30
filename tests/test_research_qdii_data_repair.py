from __future__ import annotations

import json
import sys
from types import SimpleNamespace
from pathlib import Path

import pandas as pd
import pytest

from scripts.research_qdii_data_repair import (
    _normalize_bar_frame,
    _normalize_holding_rows,
    _normalize_publication_rows,
    _period_key,
    _report_date,
    build_bar_targets,
    build_holding_targets,
    build_manifest,
    merge_publication_dates,
)
import scripts.research_qdii_data_repair as repair


def _record(code: str = "000001", route: str = "equity_qdii") -> dict[str, object]:
    return {
        "fund_code": code,
        "name": "测试 QDII",
        "asset_route": route,
    }


def test_period_parsing_keeps_report_date_separate_from_publication_date() -> None:
    assert _period_key("2024年1季度股票投资明细") == "2024Q1"
    assert _period_key("测试基金2024年第四季度报告") == "2024Q4"
    assert _period_key("测试基金2024年年度报告") == "2024Q4"
    assert _report_date("2024Q2") == "2024-06-30"


def test_holding_normalization_marks_report_date_only() -> None:
    frame = pd.DataFrame(
        [{
            "股票代码": "AAPL",
            "股票名称": "Apple",
            "占净值比例": 12.5,
            "季度": "2024年1季度股票投资明细",
        }]
    )
    rows = _normalize_holding_rows(
        frame,
        {"fund_code": "000001", "fund_name": "测试 QDII", "asset_route": "equity_qdii", "holding_kind": "stock", "source_id": "fixture", "interface": "fund_portfolio_hold_em", "documentation": "fixture"},
        "a" * 64,
        "raw/fixture.json",
    )

    assert rows[0]["report_date"] == "2024-03-31"
    assert rows[0]["publication_date"] is None
    assert rows[0]["available_date"] is None
    assert rows[0]["date_status"] == "report_date_only"


def test_publication_normalization_extracts_explicit_publication_date() -> None:
    frame = pd.DataFrame(
        [{
            "公告标题": "测试基金2024年第一季度报告",
            "公告日期": "2024-04-20",
            "报告ID": "R1",
        }]
    )
    rows = _normalize_publication_rows(
        frame,
        {"fund_code": "000001", "fund_name": "测试 QDII", "source_id": "fixture", "interface": "fund_announcement_report_em", "documentation": "fixture"},
        "b" * 64,
        "raw/publication.json",
    )

    assert rows[0]["report_period_key"] == "2024Q1"
    assert rows[0]["publication_date"] == "2024-04-20"
    assert rows[0]["available_date"] == "2024-04-20"
    assert rows[0]["date_status"] == "explicit_publication_date"


def test_merge_dates_only_on_exact_fund_and_period_key(tmp_path: Path) -> None:
    holdings = tmp_path / "holdings.csv"
    publication = tmp_path / "publication.csv"
    holdings.write_text(
        "fund_code,report_period_key,report_date,publication_date,available_date,security_code\n"
        "000001,2024Q1,2024-03-31,,,AAPL\n"
        "000002,2024Q1,2024-03-31,,,MSFT\n",
        encoding="utf-8",
    )
    publication.write_text(
        "fund_code,report_period_key,publication_date,available_date,response_sha256,raw_response_path\n"
        "000001,2024Q1,2024-04-20,2024-04-20,abc,raw/1.json\n",
        encoding="utf-8",
    )
    output = tmp_path / "out"
    output.mkdir()

    summary = merge_publication_dates(holdings, publication, output)
    enriched = pd.read_csv(output / "holdings_enriched.csv", dtype=str)

    assert summary["explicit_publication_date_rows"] == 1
    assert enriched.loc[0, "available_date"] == "2024-04-20"
    assert pd.isna(enriched.loc[1, "available_date"])
    assert enriched.loc[1, "date_status"] == "report_date_only"


def test_merge_uses_first_publication_for_duplicate_period(tmp_path: Path) -> None:
    holdings = tmp_path / "holdings.csv"
    publication = tmp_path / "publication.csv"
    holdings.write_text(
        "fund_code,report_period_key,report_date,publication_date,available_date,security_code\n"
        "000001,2024Q4,2024-12-31,,,AAPL\n",
        encoding="utf-8",
    )
    publication.write_text(
        "fund_code,report_period_key,publication_date,available_date,response_sha256,raw_response_path\n"
        "000001,2024Q4,2025-01-22,2025-01-22,early,raw/early.json\n"
        "000001,2024Q4,2025-03-31,2025-03-31,late,raw/late.json\n",
        encoding="utf-8",
    )
    output = tmp_path / "out"
    output.mkdir()

    merge_publication_dates(holdings, publication, output)
    enriched = pd.read_csv(output / "holdings_enriched.csv", dtype=str)

    assert enriched.loc[0, "available_date"] == "2025-01-22"
    assert enriched.loc[0, "publication_response_sha256"] == "early"


def test_bar_mapping_is_explicit_and_bonds_stay_unresolved() -> None:
    holdings = pd.DataFrame(
        [
            {"security_code": "600000", "security_name": "A", "asset_type": "stock"},
            {"security_code": "00700", "security_name": "HK", "asset_type": "stock"},
            {"security_code": "MSFT", "security_name": "US", "asset_type": "stock"},
            {"security_code": "159707", "security_name": "测试 ETF", "asset_type": "stock"},
            {"security_code": "010107", "security_name": "Bond", "asset_type": "bond", "exchange": "SSE"},
            {"security_code": "123456", "security_name": "Bond", "asset_type": "bond"},
        ]
    )
    targets, unresolved = build_bar_targets(holdings)

    assert [target["interface"] for target in targets] == ["stock_hk_hist", "bond_zh_hs_daily", "fund_etf_hist_em", "stock_zh_a_hist", "stock_us_hist"]
    assert next(target for target in targets if target["security_code"] == "MSFT")["params"]["symbol"] == "105.MSFT"
    assert next(target for target in targets if target["security_code"] == "010107")["params"]["symbol"] == "sh010107"
    assert next(target for target in targets if target["security_code"] == "159707")["interface"] == "fund_etf_hist_em"
    assert unresolved[0]["security_code"] == "123456"


def test_domestic_bond_suffix_is_normalized_for_bar_mapping() -> None:
    target = build_bar_targets(
        pd.DataFrame([{"security_code": "019740.SH", "security_name": "Bond", "asset_type": "bond"}])
    )[0][0]

    assert target["interface"] == "bond_zh_hs_daily"
    assert target["params"]["symbol"] == "sh019740"


def test_network_normalization_error_keeps_raw_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_akshare = SimpleNamespace(
        fund_portfolio_hold_em=lambda **_: pd.DataFrame([{"证券代码": "AAA"}])
    )
    monkeypatch.setitem(sys.modules, "akshare", fake_akshare)

    def fail_normalization(*args: object, **kwargs: object) -> list[dict[str, object]]:
        raise ValueError("fixture normalization failure")

    monkeypatch.setattr(repair, "_normalize_holding_rows", fail_normalization)
    target = build_holding_targets([_record()], years=(2024,), kinds=("stock",))[0]
    summary = repair._run_network_round(
        "holdings",
        {"targets": [target]},
        tmp_path,
    )
    result = json.loads((tmp_path / "results.jsonl").read_text(encoding="utf-8").splitlines()[0])

    assert summary["target_count"] == 1
    assert summary["pass_count"] == 0
    assert summary["normalization_error_count"] == 1
    assert summary["error_count"] == 0
    assert summary["raw_response_count"] == 1
    assert result["status"] == "NORMALIZATION_ERROR"


def test_bar_normalization_requires_date_and_positive_close() -> None:
    frame = pd.DataFrame(
        [
            {"日期": "2024-01-02", "开盘": 1, "最高": 2, "最低": 1, "收盘": 1.5, "成交量": 10},
            {"日期": "2024-01-03", "开盘": 1, "最高": 2, "最低": 1, "收盘": 0, "成交量": 10},
        ]
    )
    normalized = _normalize_bar_frame(frame)

    assert list(normalized["date"]) == ["2024-01-02"]
    assert list(normalized["close"]) == [1.5]


def test_manifest_is_bounded_and_research_only() -> None:
    targets = build_holding_targets([_record()], years=(2024, 2025))
    manifest = build_manifest("holdings", targets, batch_index=0, batch_size=4, inputs={"fixture": True})

    assert manifest["target_count"] == 4
    assert manifest["inventory_count"] == 4
    assert manifest["repository_writes"] == []
    assert manifest["research_only"] is True
    assert manifest["production_allowed"] is False
    assert manifest["gate_unlock"] is False
    with pytest.raises(ValueError):
        build_manifest("holdings", targets, batch_index=0, batch_size=51, inputs={})
