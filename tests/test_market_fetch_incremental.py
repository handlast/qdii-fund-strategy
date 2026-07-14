from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import market_fetch


def test_stock_json_klines_merge_by_date_overwrites_and_appends(tmp_path, monkeypatch) -> None:
    stock_dir = tmp_path / "stock"
    stock_dir.mkdir()
    old_file = stock_dir / "000001.json"
    old_file.write_text(
        json.dumps(
            {
                "code": "000001",
                "report_count": 2,
                "fetched_at": "2024-01-03",
                "kline_count": 2,
                "klines": [
                    {"date": "2024-01-02", "open": 10, "close": 10, "high": 11, "low": 9, "volume": 100, "amount": 1000, "pct_chg": 0, "turnover": 1},
                    {"date": "2024-01-03", "open": 11, "close": 11, "high": 12, "low": 10, "volume": 110, "amount": 1100, "pct_chg": 1, "turnover": 1},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(market_fetch, "STOCK_DIR", stock_dir)
    monkeypatch.setattr(market_fetch.time, "sleep", lambda _seconds: None)
    monkeypatch.setattr(
        market_fetch,
        "_fetch_stock_kline_once",
        lambda _code, _start, _end: [
            {"date": "2024-01-03", "open": 99, "close": 99, "high": 99, "low": 99, "volume": 999, "amount": 999, "pct_chg": 9, "turnover": 9},
            {"date": "2024-01-04", "open": 12, "close": 12, "high": 13, "low": 11, "volume": 120, "amount": 1200, "pct_chg": 1, "turnover": 1},
        ],
    )

    written = market_fetch.fetch_all_stocks({"000001": 5}, "20240103", "20240104")

    assert written == 1
    data = json.loads(old_file.read_text(encoding="utf-8"))
    assert data["kline_count"] == 3
    assert [row["date"] for row in data["klines"]] == ["2024-01-02", "2024-01-03", "2024-01-04"]
    assert data["klines"][1]["close"] == 99
    assert data["klines"][2]["close"] == 12
    assert data["report_count"] == 5


def test_index_json_klines_merge_by_date_overwrites_and_appends(tmp_path, monkeypatch) -> None:
    index_dir = tmp_path / "index"
    index_dir.mkdir()
    old_file = index_dir / "sh000300.json"
    old_file.write_text(
        json.dumps(
            {
                "symbol": "sh000300",
                "name": "沪深300",
                "fetched_at": "2024-01-03",
                "kline_count": 1,
                "klines": [
                    {"date": "2024-01-03", "open": 1, "close": 1, "high": 1, "low": 1, "volume": 100},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(market_fetch, "INDEX_DIR", index_dir)
    monkeypatch.setattr(market_fetch, "INDICES", {"sh000300": "沪深300"})
    monkeypatch.setattr(
        market_fetch,
        "_fetch_index_kline_once",
        lambda _symbol, _start, _end: [
            {"date": "2024-01-03", "open": 9, "close": 9, "high": 9, "low": 9, "volume": 900},
            {"date": "2024-01-04", "open": 2, "close": 2, "high": 2, "low": 2, "volume": 200},
        ],
    )

    written = market_fetch.fetch_all_indices("20240103", "20240104")

    assert written == 1
    data = json.loads(old_file.read_text(encoding="utf-8"))
    assert data["kline_count"] == 2
    assert [row["date"] for row in data["klines"]] == ["2024-01-03", "2024-01-04"]
    assert data["klines"][0]["close"] == 9
    assert data["klines"][1]["close"] == 2


def test_merge_kline_stats_reports_added_and_updated() -> None:
    old_rows = [
        {"date": "2024-01-02", "close": 10},
        {"date": "2024-01-03", "close": 11},
    ]
    fetched_rows = [
        {"date": "2024-01-03", "close": 99},
        {"date": "2024-01-04", "close": 12},
    ]
    merged = market_fetch.merge_klines_by_date(old_rows, fetched_rows)

    assert market_fetch.merge_kline_stats(old_rows, fetched_rows, merged) == {
        "added": 1,
        "updated": 1,
        "removed_duplicates": 0,
    }


def test_stock_symbol_with_exchange_maps_bj_920_codes() -> None:
    assert market_fetch.stock_symbol_with_exchange("920394") == "bj920394"
    assert market_fetch.stock_symbol_with_exchange("689009") == "sh689009"
    assert market_fetch.stock_symbol_with_exchange("688001") == "sh688001"
    assert market_fetch.stock_symbol_with_exchange("000001") == "sz000001"
