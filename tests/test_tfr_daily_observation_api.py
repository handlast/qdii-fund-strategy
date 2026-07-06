from __future__ import annotations

import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import server


def _setup(tmp_path: Path, monkeypatch) -> tuple[TestClient, Path]:
    data_dir = tmp_path / "data"
    results_dir = tmp_path / "results"
    data_dir.mkdir()
    monkeypatch.setattr(server, "DATA", data_dir)
    monkeypatch.setattr(server, "RESULTS_DIR", results_dir)
    server._cache.clear()
    return TestClient(server.app), data_dir


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _write_csv(path: Path, header: list[str], rows: list[list[Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join([",".join(header), *(",".join(str(value) for value in row) for row in rows)]),
        encoding="utf-8",
    )


def _series_rows(column_value: str, start_value: float, step: float, days: int = 65) -> list[list[Any]]:
    start = date(2026, 4, 1)
    return [
        [(start + timedelta(days=i)).isoformat(), round(start_value + step * i, 4)]
        for i in range(days)
    ]


def _write_a_share_sources(data_dir: Path) -> None:
    daily_dir = data_dir / "factor" / "daily"
    daily_dir.mkdir(parents=True)
    _write_json(daily_dir / "dynamic_pool.json", {"codes": ["333333"]})
    _write_json(daily_dir / "_metadata.json", {"date": "2099-01-01", "note": "must be ignored"})
    (daily_dir / "2026-07-05.json").write_text("{bad json", encoding="utf-8")
    _write_json(
        daily_dir / "2026-07-04.json",
        {
            "date": "2026-07-04",
            "active_sectors": "电子,银行",
            "items": [
                {
                    "title": "AI 半导体产业政策观察",
                    "sectors": ["电子"],
                    "direction": "positive",
                    "classification": "confirmed_real",
                    "adjusted_score": 1.2,
                },
                {
                    "title": "央企红利与银行周期观察",
                    "sectors": ["银行"],
                    "direction": "positive",
                    "classification": "confirmed_real",
                    "adjusted_score": 0.8,
                },
            ],
        },
    )
    _write_json(
        daily_dir / "report_heat" / "2026-07-04.json",
        {
            "date": "2026-07-04",
            "top_sectors": {"半导体": 3, "银行": 2},
            "bull_ratio": 0.8,
        },
    )
    _write_json(
        daily_dir / "sector_density" / "2026-07-04.json",
        {
            "date": "2026-07-04",
            "sectors": [
                {"sector": "半导体", "report_count": 3, "heat_7d": 0.2, "momentum": 0.5},
                {"sector": "银行", "report_count": 2, "heat_7d": 0.1, "momentum": 0.2},
            ],
        },
    )
    _write_json(
        daily_dir / "report_momentum" / "2026-07-04.json",
        {
            "date": "2026-07-04",
            "rating_upgrades": 1,
            "rating_downgrades": 0,
            "coverage_count": 5,
        },
    )


def _write_qdii_sources(data_dir: Path) -> None:
    macro_dir = data_dir / "raw" / "market" / "macro"
    etf_dir = data_dir / "raw" / "market" / "etf"
    _write_csv(macro_dir / "dxy.csv", ["date", "value"], _series_rows("value", 100.0, -0.02))
    _write_csv(macro_dir / "usdcny.csv", ["date", "usdcny"], _series_rows("usdcny", 7.20, 0.001))
    _write_csv(macro_dir / "us10y.csv", ["date", "value"], _series_rows("value", 4.0, 0.001))
    _write_csv(macro_dir / "tips10y.csv", ["date", "us10y_real_yield"], _series_rows("tips", -0.8, 0.001))
    _write_csv(macro_dir / "vix.csv", ["date", "value"], _series_rows("value", 18.0, 0.01))
    _write_csv(macro_dir / "credit_spread.csv", ["date", "value"], _series_rows("value", 4.0, 0.001))
    crude_rows = [
        [(date(2026, 4, 1) + timedelta(days=i)).isoformat(), 50 + (i % 5)]
        for i in range(65)
    ]
    _write_csv(macro_dir / "crude_oil.csv", ["date", "value"], crude_rows)
    _write_csv(etf_dir / "qqq.csv", ["date", "qqq_close"], _series_rows("qqq_close", 400.0, 1.0))


def _route(data: dict[str, Any], route_id: str) -> dict[str, Any]:
    return next(route for route in data["routes"] if route["route_id"] == route_id)


def _all_keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        keys = set(value)
        for item in value.values():
            keys.update(_all_keys(item))
        return keys
    if isinstance(value, list):
        keys: set[str] = set()
        for item in value:
            keys.update(_all_keys(item))
        return keys
    return set()


def test_tfr_daily_observation_missing_data_returns_200_unavailable(tmp_path: Path, monkeypatch) -> None:
    client, _data_dir = _setup(tmp_path, monkeypatch)

    response = client.get("/api/tfr/daily_observation")
    data = response.json()

    assert response.status_code == 200
    assert data["available"] is False
    assert data["is_trading_signal"] is False
    assert data["affects_buy_amount"] is False
    assert data["production_allowed"] is False
    assert len(data["routes"]) == 6
    assert all(route["status"] == "unavailable" for route in data["routes"])


def test_tfr_daily_observation_read_only_flags_are_fixed(tmp_path: Path, monkeypatch) -> None:
    client, data_dir = _setup(tmp_path, monkeypatch)
    _write_a_share_sources(data_dir)
    _write_qdii_sources(data_dir)

    data = client.get("/api/tfr/daily_observation").json()

    assert data["production_allowed"] is False
    assert data["is_trading_signal"] is False
    assert data["affects_buy_amount"] is False
    for route in data["routes"]:
        assert route["production_allowed"] is False
        assert route["is_trading_signal"] is False
        assert route["affects_buy_amount"] is False


def test_tfr_daily_observation_reads_only_date_json_and_skips_dynamic_metadata_bad_json(
    tmp_path: Path, monkeypatch
) -> None:
    client, data_dir = _setup(tmp_path, monkeypatch)
    _write_a_share_sources(data_dir)

    data = client.get("/api/tfr/daily_observation").json()
    tech = _route(data, "a_share_tech_growth")

    assert tech["latest_signal_date"] == "2026-07-04"
    assert "policy:2026-07-04" in tech["signal_sources"]
    assert not any("dynamic_pool" in source or "_metadata" in source for source in tech["signal_sources"])
    assert any("跳过坏日期 JSON" in warning for warning in data["warnings"])


def test_tfr_daily_observation_proxy_route_has_caveat_and_is_not_signal(
    tmp_path: Path, monkeypatch
) -> None:
    client, data_dir = _setup(tmp_path, monkeypatch)
    _write_qdii_sources(data_dir)

    data = client.get("/api/tfr/daily_observation").json()
    route = _route(data, "qdii_us_tech_cross_market")

    assert route["status"] != "unavailable"
    assert any("proxy" in caveat.lower() for caveat in route["caveats"])
    assert any("proxy" in evidence.lower() for evidence in route["evidence"])
    assert route["is_trading_signal"] is False
    assert route["affects_buy_amount"] is False
    assert route["production_allowed"] is False


def test_tfr_daily_observation_contains_required_a_share_routes(tmp_path: Path, monkeypatch) -> None:
    client, data_dir = _setup(tmp_path, monkeypatch)
    _write_a_share_sources(data_dir)

    data = client.get("/api/tfr/daily_observation").json()
    route_ids = {route["route_id"] for route in data["routes"]}

    assert "a_share_tech_growth" in route_ids
    assert "a_share_financial_dividend_cycle" in route_ids


def test_tfr_daily_observation_contains_required_qdii_routes(tmp_path: Path, monkeypatch) -> None:
    client, data_dir = _setup(tmp_path, monkeypatch)
    _write_qdii_sources(data_dir)

    data = client.get("/api/tfr/daily_observation").json()
    route_ids = {route["route_id"] for route in data["routes"]}

    assert {
        "qdii_us_tech_cross_market",
        "qdii_global_growth_cross_market",
        "qdii_hk_tech_fx_rate",
        "qdii_commodity_risk",
    }.issubset(route_ids)


def test_tfr_daily_observation_does_not_return_buy_amount_or_trading_action(
    tmp_path: Path, monkeypatch
) -> None:
    client, data_dir = _setup(tmp_path, monkeypatch)
    _write_a_share_sources(data_dir)
    _write_qdii_sources(data_dir)

    data = client.get("/api/tfr/daily_observation").json()
    keys = _all_keys(data)

    assert "buy_amount" not in keys
    assert "trade_action" not in keys
    assert "trading_action" not in keys


def test_tfr_daily_observation_get_does_not_write_snapshot(tmp_path: Path, monkeypatch) -> None:
    client, data_dir = _setup(tmp_path, monkeypatch)
    _write_a_share_sources(data_dir)
    _write_qdii_sources(data_dir)

    response = client.get("/api/tfr/daily_observation")

    assert response.status_code == 200
    assert not (tmp_path / "results" / "research" / "tfr_observation_history").exists()


def test_tfr_daily_observation_record_writes_research_snapshot(tmp_path: Path, monkeypatch) -> None:
    client, data_dir = _setup(tmp_path, monkeypatch)
    _write_a_share_sources(data_dir)
    _write_qdii_sources(data_dir)

    response = client.get("/api/tfr/daily_observation?record=1")
    data = response.json()
    history_dir = tmp_path / "results" / "research" / "tfr_observation_history"
    snapshot_path = history_dir / f"{data['as_of']}.json"

    assert response.status_code == 200
    assert data["recorded"] is True
    assert snapshot_path.exists()
    assert snapshot_path.resolve().is_relative_to(history_dir.resolve())

    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert snapshot["production_allowed"] is False
    assert snapshot["is_trading_signal"] is False
    assert snapshot["affects_buy_amount"] is False
    assert snapshot["pending_outcomes"]["5D"]["status"] == "pending"
    assert snapshot["pending_outcomes"]["20D"]["status"] == "pending"
    assert snapshot["pending_outcomes"]["60D"]["status"] == "pending"
    assert snapshot["routes"]
    route = snapshot["routes"][0]
    assert {
        "route_id",
        "status",
        "status_text",
        "latest_signal_date",
        "evidence",
        "caveats",
    }.issubset(route)
    assert route["production_allowed"] is False
    assert route["is_trading_signal"] is False
    assert route["affects_buy_amount"] is False
    keys = _all_keys(snapshot)
    assert "buy_amount" not in keys
    assert "trade_action" not in keys
    assert "trading_action" not in keys


def test_tfr_daily_observation_history_missing_dir_returns_empty(tmp_path: Path, monkeypatch) -> None:
    client, _data_dir = _setup(tmp_path, monkeypatch)

    response = client.get("/api/tfr/daily_observation/history")
    data = response.json()

    assert response.status_code == 200
    assert data["available"] is False
    assert data["history"] == []
    assert data["production_allowed"] is False
    assert data["is_trading_signal"] is False
    assert data["affects_buy_amount"] is False


def test_tfr_daily_observation_history_flags_and_no_trading_fields(
    tmp_path: Path, monkeypatch
) -> None:
    client, data_dir = _setup(tmp_path, monkeypatch)
    _write_a_share_sources(data_dir)
    _write_qdii_sources(data_dir)
    client.get("/api/tfr/daily_observation?record=1")

    response = client.get("/api/tfr/daily_observation/history")
    data = response.json()

    assert response.status_code == 200
    assert data["production_allowed"] is False
    assert data["is_trading_signal"] is False
    assert data["affects_buy_amount"] is False
    assert len(data["history"]) == 1
    item = data["history"][0]
    assert item["production_allowed"] is False
    assert item["is_trading_signal"] is False
    assert item["affects_buy_amount"] is False
    assert item["routes"]
    assert item["routes"][0]["production_allowed"] is False
    assert item["routes"][0]["is_trading_signal"] is False
    assert item["routes"][0]["affects_buy_amount"] is False
    keys = _all_keys(data)
    assert "buy_amount" not in keys
    assert "trade_action" not in keys
    assert "trading_action" not in keys
