from __future__ import annotations

import json
import sqlite3
import sys
from datetime import date as dt_date
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import server
from core import config


def _fund(code: str, name: str = "测试基金") -> dict[str, object]:
    return {
        "priority": 1,
        "code": code,
        "name": name,
        "signal_args": ["--fixed", "10"],
    }


def _setup(tmp_path: Path, monkeypatch, funds: list[dict[str, object]]) -> tuple[TestClient, Path, Path]:
    results_dir = tmp_path / "results"
    data_dir = tmp_path / "data"
    results_dir.mkdir()
    data_dir.mkdir()
    (data_dir / "fund_names.json").write_text(
        json.dumps(
            {
                "111111": "配置基金",
                "222222": "缺输出基金",
                "333333": "观察基金",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "FUNDS", funds)
    monkeypatch.setattr(server, "RESULTS_DIR", results_dir)
    monkeypatch.setattr(server, "DATA", data_dir)
    monkeypatch.setattr(server, "A_SHARE_MARKET_STATE_DIR", tmp_path / "missing_state")
    monkeypatch.setattr(server, "A_SHARE_GP_REPORT_JSON", tmp_path / "missing_gp.json")
    monkeypatch.setattr(server, "A_SHARE_GP_REPORT_MD", tmp_path / "missing_gp.md")
    monkeypatch.setattr(server, "PROJECT_MEMORY_MD", tmp_path / "missing_memory.md")
    server._cache.clear()
    return TestClient(server.app), results_dir, data_dir


def _write_today(results_dir: Path, code: str, amount: float, day: str | None = None) -> None:
    day = day or dt_date.today().isoformat()
    action = f"买入 {amount:.0f} 元" if amount > 0 else "持有"
    (results_dir / f"test_{code}_today_buy_amount.csv").write_text(
        "\n".join(
            [
                "date,fund_code,fund_name,action,buy_amount,model_amount,strategy,pause_state,reason,nav,score,execution_score",
                f"{day},{code},测试基金,{action},{amount},{amount},test,正常,最新可得净值下的信号刷新,1.0,50,50",
            ]
        ),
        encoding="utf-8",
    )


def _write_a_share_state(state_dir: Path, regime: str) -> None:
    state_dir.mkdir()
    (state_dir / f"{dt_date.today().isoformat()}.json").write_text(
        json.dumps(
            {
                "date": dt_date.today().isoformat(),
                "a_share_score": 66.12,
                "a_share_regime": regime,
                "raw_csv_status": "ok",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_daily_signal_simple_configured_output_returns_execute(tmp_path: Path, monkeypatch) -> None:
    client, results_dir, _data_dir = _setup(tmp_path, monkeypatch, [_fund("111111", "配置基金")])
    _write_today(results_dir, "111111", 10)

    response = client.get("/api/daily_signal/simple")
    data = response.json()

    assert response.status_code == 200
    assert data["available"] is True
    assert data["signal"] == "execute"
    assert data["scope"] == "configured_or_held_funds"
    assert data["actionable_funds"]
    fund = data["actionable_funds"][0]
    assert fund["code"] == "111111"
    assert fund["source"] == "configured"
    assert fund["action"] == "buy"
    assert fund["buy_amount"] == 10
    assert data["context"]["a_share_market_state"]["affects_buy_amount"] is False


def test_daily_signal_simple_held_fund_can_be_actionable_without_config(tmp_path: Path, monkeypatch) -> None:
    client, results_dir, data_dir = _setup(tmp_path, monkeypatch, [])
    conn = sqlite3.connect(data_dir / "positions.db")
    try:
        conn.execute(
            """
            CREATE TABLE daily_snapshots (
                id INTEGER PRIMARY KEY,
                fund_code TEXT,
                snapshot_date TEXT,
                total_shares REAL,
                market_value REAL
            )
            """
        )
        conn.execute(
            "INSERT INTO daily_snapshots (fund_code, snapshot_date, total_shares, market_value) VALUES (?, ?, ?, ?)",
            ("111111", dt_date.today().isoformat(), 2.0, 20.0),
        )
        conn.commit()
    finally:
        conn.close()
    _write_today(results_dir, "111111", 10)

    data = client.get("/api/daily_signal/simple").json()

    assert data["signal"] == "execute"
    assert data["actionable_funds"][0]["code"] == "111111"
    assert data["actionable_funds"][0]["source"] == "held"
    assert data["actionable_funds"][0]["buy_amount"] == 10


def test_daily_signal_simple_missing_outputs_returns_unavailable(tmp_path: Path, monkeypatch) -> None:
    client, _results_dir, _data_dir = _setup(tmp_path, monkeypatch, [_fund("222222", "缺输出基金")])

    response = client.get("/api/daily_signal/simple")
    data = response.json()

    assert response.status_code == 200
    assert data["signal"] in {"cautious", "unavailable"}
    assert data["actionable_funds"][0]["action"] == "unavailable"
    assert data["actionable_funds"][0]["buy_amount"] is None
    assert any("缺少信号输出" in warning for warning in data["warnings"])


def test_daily_signal_simple_watchlist_only_does_not_generate_buy_amount(tmp_path: Path, monkeypatch) -> None:
    client, results_dir, data_dir = _setup(tmp_path, monkeypatch, [])
    pool_dir = data_dir / "factor" / "daily"
    pool_dir.mkdir(parents=True)
    (pool_dir / "dynamic_pool.json").write_text(
        json.dumps({"codes": ["333333"]}, ensure_ascii=False),
        encoding="utf-8",
    )
    _write_today(results_dir, "333333", 999)

    response = client.get("/api/daily_signal/simple")
    data = response.json()

    assert response.status_code == 200
    assert data["signal"] == "no_action"
    assert data["actionable_funds"] == []
    assert data["watchlist_funds"][0]["code"] == "333333"
    assert data["watchlist_funds"][0]["action"] == "observe"
    assert "buy_amount" not in data["watchlist_funds"][0]


def test_daily_signal_simple_a_share_state_does_not_change_signal_or_amount(
    tmp_path: Path, monkeypatch
) -> None:
    client, results_dir, _data_dir = _setup(tmp_path, monkeypatch, [_fund("111111", "配置基金")])
    _write_today(results_dir, "111111", 10)

    baseline_amounts = None
    for regime in ("strong", "weak", "panic"):
        state_dir = tmp_path / f"state_{regime}"
        _write_a_share_state(state_dir, regime)
        monkeypatch.setattr(server, "A_SHARE_MARKET_STATE_DIR", state_dir)

        data = client.get("/api/daily_signal/simple").json()
        amounts = {fund["code"]: fund["buy_amount"] for fund in data["actionable_funds"]}

        if baseline_amounts is None:
            baseline_amounts = amounts
        assert data["signal"] == "execute"
        assert amounts == baseline_amounts
        assert data["context"]["a_share_market_state"]["regime"] == regime
        assert data["context"]["a_share_market_state"]["affects_buy_amount"] is False


def test_daily_signal_simple_gp_research_failed_is_context_only(tmp_path: Path, monkeypatch) -> None:
    client, results_dir, _data_dir = _setup(tmp_path, monkeypatch, [_fund("111111", "配置基金")])
    _write_today(results_dir, "111111", 10)
    gp_path = tmp_path / "gp_failed.json"
    gp_path.write_text(
        json.dumps({"acceptance": {"reason": "no_gp_rule"}}, ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "A_SHARE_GP_REPORT_JSON", gp_path)

    data = client.get("/api/daily_signal/simple").json()

    assert data["signal"] == "execute"
    assert len(data["actionable_funds"]) == 1
    assert data["context"]["gp_research"]["status"] == "failed"
    assert data["context"]["gp_research"]["reason"] == "no_gp_rule"
    assert data["context"]["gp_research"]["production_allowed"] is False
    assert any("GP/GA 验证未通过" in warning for warning in data["warnings"])
