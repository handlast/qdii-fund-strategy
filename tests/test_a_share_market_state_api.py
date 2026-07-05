from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from api import server


def test_a_share_market_state_latest_returns_read_only_flags(tmp_path: Path, monkeypatch) -> None:
    state_dir = tmp_path / "a_share_market_state"
    state_dir.mkdir()
    (state_dir / "2026-07-03.json").write_text(
        json.dumps(
            {
                "date": "2026-07-03",
                "a_share_score": 66.12,
                "a_share_regime": "strong",
                "top_style": "中证500",
                "trend_score": 53.64,
                "breadth_score": 77.78,
                "liquidity_score": 73.31,
                "style_score": 76.41,
                "risk_score": 53.74,
                "raw_csv_status": "partially_backfilled",
                "data_freshness": {"raw_csv_status": "partially_backfilled"},
                "stale_symbols": [{"symbol": "000524", "last_date": "2026-06-23"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "A_SHARE_MARKET_STATE_DIR", state_dir)

    data = TestClient(server.app).get("/api/a_share_market_state/latest").json()

    assert data["date"] == "2026-07-03"
    assert data["a_share_regime"] == "strong"
    assert data["a_share_score"] == 66.12
    assert data["is_trading_signal"] is False
    assert data["affects_buy_amount"] is False
    assert data["raw_csv_status"] == "partially_backfilled"
    assert "旁路观察" in data["display_text"]
    assert "不改变买入金额" in data["display_text"]
    assert "不是完整市场绿灯" in data["data_scope_text"]


def test_a_share_market_state_latest_missing_is_graceful(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(server, "A_SHARE_MARKET_STATE_DIR", tmp_path / "missing")

    response = TestClient(server.app).get("/api/a_share_market_state/latest")
    data = response.json()

    assert response.status_code == 200
    assert data["available"] is False
    assert data["a_share_regime"] == "未使用"
    assert data["is_trading_signal"] is False
    assert data["affects_buy_amount"] is False


def test_a_share_market_state_gp_research_disallows_production_shadow_and_ga(
    tmp_path: Path, monkeypatch
) -> None:
    report_path = tmp_path / "a_share_market_state_gp_report.json"
    report_path.write_text(
        json.dumps({"acceptance": {"passed": False, "reason": "no_gp_rule"}}, ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setattr(server, "A_SHARE_GP_REPORT_JSON", report_path)
    monkeypatch.setattr(server, "A_SHARE_GP_REPORT_MD", tmp_path / "missing.md")
    monkeypatch.setattr(server, "PROJECT_MEMORY_MD", tmp_path / "missing_project_memory.md")

    data = TestClient(server.app).get("/api/research/a_share_market_state_gp").json()

    assert data["status"] == "failed"
    assert data["reason"] == "no_gp_rule"
    assert data["production_allowed"] is False
    assert data["shadow_mode_allowed"] is False
    assert data["ga_allowed_now"] is False
    assert data["cash_cushion_risk"] is True
