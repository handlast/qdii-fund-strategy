import json
from decimal import Decimal as D

import pytest

from scripts import laya_daily_digest as digest
from scripts import run_b2_rebalance_v1 as b2


def fixture_registry():
    return {f"51{i:04d}": f"行业ETF{i}" for i in range(27)}


def fixture_prices(value="1"):
    prices = {code: D(value) for code in fixture_registry()}
    prices[b2.BOND_CODE] = D(value)
    return prices


def test_equity_target_rounds_down_to_100_share_lots():
    registry = fixture_registry()
    prices = fixture_prices()
    prices[next(iter(registry))] = D("7")

    plan = b2.build_plan(
        registry,
        D("100000"),
        {},
        prices,
        "2026-11-27",
    )

    first = plan["rows"][0]
    assert first["target_amount"] == D("60000") / D("27")
    assert first["target_shares"] == 300
    assert first["trade_shares"] % 100 == 0


def test_empty_portfolio_allocates_100000_and_keeps_paper_metadata():
    plan = b2.build_plan(
        fixture_registry(),
        D("100000"),
        {},
        fixture_prices(),
        "2026-11-27",
    )

    industry_rows = plan["rows"][:-1]
    bond_row = plan["rows"][-1]
    assert plan["mode"] == "paper_only"
    assert plan["trade_execution"] is False
    assert {row["current_shares"] for row in plan["rows"]} == {0}
    assert {row["target_shares"] for row in industry_rows} == {2200}
    assert bond_row["target_shares"] == 40000
    assert plan["estimated_friction_cost"] == D("49.7000")
    assert plan["reserved_cash_balance"] == D("550.3000")


def test_laya_thresholds_and_exact_risk_label():
    reports = [
        {
            "report_id": "at-threshold",
            "title": "边界入选",
            "published_at": "2026-08-26",
            "predicted": {
                "evidence_raw_score": 3.5,
                "risk_true_probability": 0.05,
                "trend_direction": "改善",
            },
        },
        {
            "report_id": "below-threshold",
            "title": "分数不足",
            "published_at": "2026-08-26",
            "predicted": {
                "evidence_raw_score": 3.4999,
                "risk_true_probability": 1.0,
                "trend_direction": "恶化",
            },
        },
        {
            "report_id": "below-risk",
            "title": "低风险",
            "published_at": "2026-08-26",
            "predicted": {
                "evidence_raw_score": 4.0,
                "risk_true_probability": 0.0499,
                "trend_direction": "中性",
            },
        },
    ]
    loaded = [
        {
            **digest._flatten(row),
            "_published_date": digest.date.fromisoformat(row["published_at"]),
            "_evidence_score": D(str(digest._flatten(row)["evidence_raw_score"])),
            "_risk_probability": D(str(digest._flatten(row)["risk_true_probability"])),
            "_trend_direction": digest._flatten(row)["trend_direction"],
        }
        for row in reports
    ]

    selected = digest.select_high_evidence(loaded)
    assert [row["report_id"] for row in selected] == [
        "below-risk",
        "at-threshold",
    ]
    text = digest.render_digest(loaded, "2026-08-26", digest.DEFAULT_INPUT)
    assert text.count("[风险预警] **") == 1
    assert "[风险预警] **边界入选**" in text
    assert "分数不足" not in text
    assert "## 改善" in text and "## 中性" in text


def test_laya_defaults_to_latest_date_and_writes_selected_date(tmp_path):
    input_path = tmp_path / "predictions.jsonl"
    output_path = tmp_path / "digest.md"
    rows = [
        {
            "report_id": "old",
            "title": "旧报告",
            "published_at": "2026-08-25",
            "predicted": {
                "evidence_raw_score": 4.0,
                "risk_true_probability": 0.01,
                "trend_direction": "改善",
            },
        },
        {
            "report_id": "latest",
            "title": "最新报告",
            "published_at": "2026-08-26",
            "predicted": {
                "evidence_raw_score": 3.6,
                "risk_true_probability": 0.01,
                "trend_direction": "恶化",
            },
        },
    ]
    input_path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )

    _, selected_date, total, selected = digest.generate_digest(input_path, output_path)
    text = output_path.read_text(encoding="utf-8")
    assert (selected_date, total, selected) == ("2026-08-26", 1, 1)
    assert "最新报告" in text and "旧报告" not in text
    assert "总研报数：1" in text and "过滤后精选数：1" in text

    _, requested_date, total, selected = digest.generate_digest(
        input_path,
        output_path,
        "2026-08-25",
    )
    assert (requested_date, total, selected) == ("2026-08-25", 1, 1)


def test_price_loader_and_holdings_are_read_only(tmp_path):
    registry = fixture_registry()
    header = ["date", *registry, b2.BOND_CODE]
    price_path = tmp_path / "prices.csv"
    price_path.write_text(
        ",".join(header)
        + "\n2026-11-26,"
        + ",".join(["1.0"] * len(header[1:]))
        + "\n2026-11-27,"
        + ",".join(["2.0"] * len(header[1:]))
        + "\n",
        encoding="utf-8",
    )
    holdings_path = tmp_path / "holdings.json"
    holdings_path.write_text('{"511010": 300}', encoding="utf-8")

    as_of, prices = b2.load_latest_prices(price_path, list(registry))
    holdings = b2.load_holdings(holdings_path)
    assert as_of == "2026-11-27"
    assert set(prices.values()) == {D("2.0")}
    assert holdings == {"511010": 300}
    assert holdings_path.read_text(encoding="utf-8") == '{"511010": 300}'


def test_unknown_holdings_fail_closed():
    with pytest.raises(ValueError, match="unsupported"):
        b2.build_plan(
            fixture_registry(),
            D("100000"),
            {"999999": 100},
            fixture_prices(),
            "2026-11-27",
        )
