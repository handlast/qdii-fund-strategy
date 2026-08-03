from __future__ import annotations

from datetime import date

from core.research_candidates import (
    build_candidates,
    dividend_match,
    load_holdings_sector_map,
    load_purchase_status_csv,
    load_us_qdii_pool,
    us_qdii_match,
)


def _fund(code: str, name: str, *, sectors: list[str] | None = None) -> dict[str, object]:
    return {
        "fund_code": code,
        "fund_name": name,
        "share_class": "A",
        "sectors": sectors or [],
    }


def test_us_qdii_classifier_requires_qdii_and_us_keyword() -> None:
    assert us_qdii_match(_fund("000001", "美国科技 QDII A"))[0] is True
    assert us_qdii_match(_fund("000002", "全球配置 QDII A"))[0] is False
    assert us_qdii_match(_fund("000003", "纳斯达克 ETF"))[0] is False


def test_dividend_classifier_is_deterministic() -> None:
    assert dividend_match(_fund("000001", "红利低波指数 A"))[0] is True
    assert dividend_match(_fund("000002", "普通混合 A"))[0] is False


def test_candidates_are_research_only_and_show_purchase_state() -> None:
    payload = build_candidates(
        target_date=date(2026, 7, 30),
        factor_snapshot={
            "date": "2026-07-30",
            "sector_density": [
                {"sector": "科技", "heat_7d": 3.0, "momentum": 1.0, "bull_ratio": 0.8}
            ],
        },
        funds=[
            _fund("000001", "红利科技 A", sectors=["科技"]),
            _fund("000002", "美国科技 QDII A"),
            _fund("000003", "美国科技 QDII B"),
        ],
        purchase_status={
            "000001": {"purchase_status": "开放申购", "daily_purchase_limit": 100.0, "date": "2026-07-30"},
            "000002": {"purchase_status": "开放申购", "daily_purchase_limit": 50.0, "date": "2026-07-30"},
            "000003": {"purchase_status": "暂停申购", "daily_purchase_limit": 100.0, "date": "2026-07-30"},
        },
    )

    policy = payload["policy_candidates"][0]
    assert policy["research_candidate_allowed"] is True
    assert policy["execution_allowed"] is False
    assert policy["candidate_amount"] == "0"
    assert payload["us_qdii_candidates"][0]["purchase_status"] == "LIMITED"
    paused = next(row for row in payload["us_qdii_candidates"] if row["fund_code"] == "000003")
    assert paused["research_candidate_allowed"] is False
    assert paused["purchase_status"] == "PAUSED"


def test_missing_factor_snapshot_is_visible_and_blocks_adoption() -> None:
    payload = build_candidates(
        target_date=date(2026, 7, 30),
        factor_snapshot={"date": "2026-07-30", "missing": ["factor file"]},
        funds=[_fund("000001", "美国科技 QDII A")],
    )
    assert payload["status"] == "degraded"
    assert "factor file" in payload["issues"]
    assert {row["code"] for row in payload["issue_records"]} >= {
        "SOURCE_MISSING",
        "PURCHASE_STATUS_UNKNOWN",
    }
    assert payload["us_qdii_candidates"][0]["freshness"]["status"] == "unknown"
    assert payload["us_qdii_candidates"][0]["warnings"] == ["factor file", "申购状态缺失"]


def test_fixed_qdii_pool_is_the_only_qdii_source() -> None:
    payload = build_candidates(
        target_date=date(2026, 7, 30),
        factor_snapshot={"date": "2026-07-30"},
        funds=[
            _fund("000001", "美国科技 QDII A"),
            _fund("000002", "美国科技 QDII A"),
        ],
        qdii_pool={"000002": {"category": "nasdaq"}},
        purchase_status={
            "000002": {"purchase_status": "开放申购", "date": "2026-07-30"},
        },
    )

    assert [row["fund_code"] for row in payload["us_qdii_candidates"]] == ["000002"]
    assert payload["us_qdii_pool_count"] == 1
    assert "池类别: nasdaq" in payload["us_qdii_candidates"][0]["reasons"]


def test_purchase_status_csv_and_stale_status_are_visible(tmp_path) -> None:
    status_path = tmp_path / "purchase.csv"
    status_path.write_text(
        "基金代码,申购状态,日累计限定金额,净值日期\n1,开放申购,100,2026-07-20\n",
        encoding="utf-8",
    )
    purchase_status = load_purchase_status_csv(status_path)
    assert purchase_status["000001"]["daily_purchase_limit"] == "100"

    payload = build_candidates(
        target_date=date(2026, 7, 30),
        factor_snapshot={"date": "2026-07-30"},
        funds=[_fund("000001", "美国科技 QDII A")],
        qdii_pool={"000001": {}},
        purchase_status=purchase_status,
    )
    candidate = payload["us_qdii_candidates"][0]
    assert candidate["purchase_status"] == "UNKNOWN"
    assert candidate["research_candidate_allowed"] is False
    assert any(row["code"] == "STALE_DATA" for row in payload["issue_records"])


def test_holdings_mapping_enables_policy_candidate_and_missing_mapping_is_logged(tmp_path) -> None:
    holdings_path = tmp_path / "holdings.csv"
    holdings_path.write_text(
        "fund_code,stock_code,stock_name,weight_pct\n1,000001,半导体设备,12.5\n",
        encoding="utf-8",
    )
    holdings = load_holdings_sector_map(holdings_path)
    payload = build_candidates(
        target_date=date(2026, 7, 30),
        factor_snapshot={
            "date": "2026-07-30",
            "sector_density": [{"sector": "电子", "report_count": 10}],
        },
        funds=[
            _fund("000001", "红利低波 A"),
            _fund("000002", "红利低波 B"),
        ],
        holdings_sector_map=holdings,
        purchase_status={
            "000001": {"purchase_status": "开放申购", "date": "2026-07-30"},
        },
    )

    assert [row["fund_code"] for row in payload["policy_candidates"]] == ["000001"]
    assert "行业热度命中: 电子" in payload["policy_candidates"][0]["reasons"]
    missing = [row for row in payload["issue_records"] if row["code"] == "FUND_MAPPING_MISSING"]
    assert missing[0]["fund_code"] == "000002"


def test_qdii_pool_loader_uses_active_rows_only(tmp_path) -> None:
    pool_path = tmp_path / "pool.csv"
    pool_path.write_text(
        "fund_code,fund_name,active,reviewed_at,category,note\n1,基金A,1,2026-07-30,nasdaq,test\n2,基金B,0,2026-07-30,sp500,test\n",
        encoding="utf-8",
    )
    pool = load_us_qdii_pool(pool_path)
    assert set(pool) == {"000001"}
    assert pool["000001"]["category"] == "nasdaq"
