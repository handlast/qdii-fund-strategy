import json
from datetime import date, timedelta

import pandas as pd

from scripts import report_mine
from scripts.research_report_attention_surge import _independent_event_dates


def _item(dt: str, sector: str, index: int) -> dict[str, object]:
    return {
        "stock_code": f"600{index:03d}",
        "title": f"研究报告 {dt} {sector} {index}",
        "rating": "买入",
        "broker": "测试券商",
        "date": dt,
        "pdf_url": f"https://example.test/{dt}/{sector}/{index}",
        "eps": 1.0,
        "pe": 10.0,
        "eps_next": 1.1,
        "pe_next": 9.0,
        "eps_2y": 1.2,
        "pe_2y": 8.0,
        "industry": sector,
    }


def test_load_all_raw_filters_replayed_and_duplicate_rows(tmp_path, monkeypatch):
    raw_dir = tmp_path / "raw_json"
    raw_dir.mkdir()
    valid = _item("2026-01-01", "电子", 1)
    payload = {
        "date": "2026-01-01",
        "items": [
            valid,
            dict(valid),
            {**valid, "industry": ""},
            {**valid, "date": "2017-01-01", "pdf_url": "replayed"},
        ],
    }
    (raw_dir / "2026-01-01.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    monkeypatch.setattr(report_mine, "RAW_DIR", raw_dir)

    items = report_mine.load_all_raw()

    assert len(items) == 1
    assert items[0]["date"] == "2026-01-01"
    assert items[0]["industry"] == "电子"


def test_report_attention_surge_requires_history_and_threshold():
    start = date(2025, 1, 1)
    items = []
    for offset in range(61):
        dt = (start + timedelta(days=offset)).isoformat()
        count_a = 10 if offset == 60 else 4
        count_b = 7 if offset == 60 else 4
        items.extend(_item(dt, "电子", offset * 100 + i) for i in range(count_a))
        items.extend(_item(dt, "银行", offset * 1000 + i) for i in range(count_b))

    density = report_mine.build_sector_density(items)
    latest = {row["sector"]: row for row in density[(start + timedelta(days=60)).isoformat()]}

    assert latest["电子"]["report_attention_surge"] == 1
    assert latest["银行"]["report_attention_surge"] == 0
    assert all(
        row["report_attention_surge"] == 0
        for day_rows in list(density.values())[:-1]
        for row in day_rows
    )


def test_momentum_counts_missing_sector_days_as_zero():
    start = date(2025, 1, 1)
    items = []
    sector_counts = [1, 0, 0, 0, 0, 0, 5]
    for offset, count in enumerate(sector_counts):
        dt = (start + timedelta(days=offset)).isoformat()
        items.extend(_item(dt, "电子", offset * 100 + i) for i in range(count))
        items.append(_item(dt, "银行", 10_000 + offset))

    density = report_mine.build_sector_density(items)
    latest = {row["sector"]: row for row in density[(start + timedelta(days=6)).isoformat()]}

    # [1, 0, 0, 0, 0, 0, 5] 的7日斜率为 12 / 28，而不是只对[1, 5]拟合。
    assert latest["电子"]["momentum"] == 0.4286


def test_breadth_does_not_use_future_sample_maximum():
    start = date(2025, 1, 1)
    prefix_items = []
    for offset in range(61):
        dt = (start + timedelta(days=offset)).isoformat()
        prefix_items.append(_item(dt, "电子", offset))

    prefix_density = report_mine.build_sector_density(prefix_items)
    full_items = list(prefix_items)
    future_dt = (start + timedelta(days=61)).isoformat()
    full_items.extend(_item(future_dt, "电子", 10_000 + i) for i in range(100))
    full_density = report_mine.build_sector_density(full_items)

    check_dt = (start + timedelta(days=60)).isoformat()
    prefix_row = prefix_density[check_dt][0]
    full_row = full_density[check_dt][0]
    assert full_row["breadth"] == prefix_row["breadth"] == 1.0


def test_attention_continuous_metrics_confirm_broad_attention():
    start = date(2025, 1, 1)
    items = []
    for offset in range(61):
        dt = (start + timedelta(days=offset)).isoformat()
        if offset < 60:
            items.extend(_item(dt, "电子", offset * 100 + i) for i in range(4))
            items.extend(_item(dt, "银行", 20_000 + offset * 100 + i) for i in range(16))
        else:
            for i in range(10):
                item = _item(dt, "电子", 30_000 + i)
                item["broker"] = f"券商{i % 4}"
                items.append(item)
            items.extend(_item(dt, "银行", 40_000 + i) for i in range(10))

    density = report_mine.build_sector_density(items)
    latest = {row["sector"]: row for row in density[(start + timedelta(days=60)).isoformat()]}
    row = latest["电子"]

    assert row["report_attention_surprise"] > 0
    assert row["report_attention_breadth"] == 2.5
    assert row["report_attention_confirmation"] == 1.0


def test_independent_event_dates_collapse_consecutive_days():
    dates = pd.date_range("2025-01-01", periods=5, freq="D")
    frame = pd.DataFrame({"date": dates, "event": [False, True, True, False, True]})

    assert _independent_event_dates(frame, "event") == {dates[1], dates[4]}
