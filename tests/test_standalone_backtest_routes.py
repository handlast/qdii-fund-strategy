"""Standalone backtest route inventory and Gate fail-closed contracts.

Does not run real backtests. Engine callables are monkeypatched spies.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest


_ROOT = Path(__file__).resolve().parent.parent
_SERVER_SRC = (_ROOT / "api" / "server.py").read_text(encoding="utf-8")
_INV = _ROOT / "docs" / "standalone_backtest_route_inventory.md"
_ELIG_SRC = (_ROOT / "scripts" / "check_backtest_eligibility.py").read_text(encoding="utf-8")
_NL_APP = chr(10) + "@app."

_LAUNCH_ROUTES = (
    ('@app.post("/api/backtest/run")', "backtest_run", "run_trading"),
    ('@app.post("/api/backtest/unified")', "backtest_unified", "run_backtest"),
    ('@app.post("/api/backtest/dual")', "backtest_dual", "run_backtest"),
    ('@app.post("/api/backtest/compare")', "backtest_compare", "run_trading"),
)


def _blocked_decision(scope: str) -> dict:
    return {
        "allowed": False,
        "status": "blocked",
        "reason": "formal_gate_blocked",
        "scope": scope,
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "permissions": {
            "factor_mining_allowed": False,
            "optimization_allowed": False,
            "shadow_allowed": False,
            "production_allowed": False,
        },
        "adjusted_nav_source_approved": False,
        "gate_unlock": False,
        "blockers": ["formal_gate_blocked"],
    }


def test_inventory_doc_exists_and_classifies_routes() -> None:
    assert _INV.is_file()
    text = _INV.read_text(encoding="utf-8")
    assert "BACKTEST_CREDIBILITY_BLOCKED" in text
    assert "eligible_for_research_backtest" in text
    assert "keep_gate_blocked" in text
    assert "legacy_standalone_backtest_route_inventory_complete" in text
    for path in (
        "/api/backtest/run",
        "/api/backtest/unified",
        "/api/backtest/dual",
        "/api/backtest/compare",
        "/api/daily_backtest/{code}",
    ):
        assert path in text
    # Limited bypass claim — not whole task-system clearance.
    assert "no confirmed gate bypass" in text.lower()
    assert "entire task system" in text.lower() or "whole-task-system" in text.lower() or "does not claim" in text.lower()
    # daily_signal next-round scope-boundary review (no behavior change).
    assert "daily_signal" in text
    assert "FORMAL_GATE_SCOPES" in text
    assert "scope-boundary" in text.lower() or "scope boundary" in text.lower()
    assert "not classified as" in text.lower() or "not assessed as" in text.lower() or "not cleared" in text.lower()


def test_formal_gate_scopes_include_four_backtest_launch_scopes() -> None:
    start = _ELIG_SRC.index("FORMAL_GATE_SCOPES")
    window = _ELIG_SRC[start : start + 500]
    for scope in ("backtest_run", "backtest_unified", "backtest_dual", "backtest_compare"):
        assert f'"{scope}"' in window


def test_launch_handlers_call_gate_before_engine_symbols() -> None:
    for marker, scope, engine_hint in _LAUNCH_ROUTES:
        start = _SERVER_SRC.index(marker)
        next_app = _SERVER_SRC.find(_NL_APP, start + 1)
        block = _SERVER_SRC[start : next_app if next_app > 0 else start + 4000]
        gate_pos = block.find(f'_formal_gate_response("{scope}")')
        assert gate_pos >= 0, scope
        eng_pos = max(
            block.find(engine_hint),
            block.find("run_t_trading"),
            block.find("run_backtest"),
        )
        assert eng_pos > gate_pos, (scope, gate_pos, eng_pos)
        assert "if blocked is not None" in block


def test_daily_backtest_is_read_only_artifact_route() -> None:
    start = _SERVER_SRC.index('@app.get("/api/daily_backtest/{code}")')
    end = _SERVER_SRC.index(_NL_APP, start + 1)
    block = _SERVER_SRC[start:end]
    assert "daily_backtest" in block
    assert "run_backtest" not in block
    assert "run_trading" not in block
    assert "_formal_gate_response" not in block


def test_post_backtest_run_blocked_does_not_call_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    from api import server
    import core.trading.engine as eng

    called: list[str] = []

    def boom(*_a, **_k):
        called.append("engine")
        raise AssertionError("engine must not run while Gate blocked")

    monkeypatch.setattr(server, "evaluate_formal_gate", lambda scope: _blocked_decision(scope))
    monkeypatch.setattr(eng, "run_trading", boom)
    monkeypatch.setattr(eng, "run_t_trading", boom)

    resp = server.api_backtest_run(
        {
            "fund_code": "012922",
            "start": "2025-01-01",
            "end": "2025-06-01",
            "strategy": "factor",
        }
    )
    assert getattr(resp, "status_code", None) == 409
    body = json.loads(resp.body)
    assert body["status"] == "blocked"
    assert body["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert body["scope"] == "backtest_run"
    assert body.get("gate_unlock") is False
    assert called == []


def test_post_backtest_unified_blocked_does_not_call_run_backtest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from api import server
    import core.backtest as bt

    called: list[str] = []

    def boom(*_a, **_k):
        called.append("run_backtest")
        raise AssertionError("run_backtest must not run while Gate blocked")

    monkeypatch.setattr(server, "evaluate_formal_gate", lambda scope: _blocked_decision(scope))
    monkeypatch.setattr(bt, "run_backtest", boom)

    resp = server.api_backtest_unified(
        {"mode": "pipeline", "start": "2025-01-01", "end": "2025-06-01"}
    )
    assert getattr(resp, "status_code", None) == 409
    body = json.loads(resp.body)
    assert body["status"] == "blocked"
    assert body["scope"] == "backtest_unified"
    assert body["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert body.get("gate_unlock") is False
    assert called == []


def test_post_backtest_dual_blocked_does_not_call_run_backtest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from api import server
    import core.backtest as bt

    called: list[str] = []

    def boom(*_a, **_k):
        called.append("run_backtest")
        raise AssertionError("run_backtest must not run while Gate blocked")

    monkeypatch.setattr(server, "evaluate_formal_gate", lambda scope: _blocked_decision(scope))
    monkeypatch.setattr(bt, "run_backtest", boom)

    resp = server.api_backtest_dual(
        {"start": "2025-01-01", "end": "2025-06-01", "top_k": 3}
    )
    assert getattr(resp, "status_code", None) == 409
    body = json.loads(resp.body)
    assert body["status"] == "blocked"
    assert body["scope"] == "backtest_dual"
    assert body["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert body.get("gate_unlock") is False
    assert called == []


def test_post_backtest_compare_blocked_does_not_call_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from api import server
    import core.trading.engine as eng

    called: list[str] = []

    def boom(*_a, **_k):
        called.append("engine")
        raise AssertionError("engine must not run while Gate blocked")

    monkeypatch.setattr(server, "evaluate_formal_gate", lambda scope: _blocked_decision(scope))
    monkeypatch.setattr(eng, "run_trading", boom)
    monkeypatch.setattr(eng, "run_t_trading", boom)

    resp = server.api_backtest_compare(
        {
            "fund_code": "012922",
            "start": "2025-01-01",
            "end": "2025-06-01",
            "strategy_a": {},
            "strategy_b": {},
        }
    )
    assert getattr(resp, "status_code", None) == 409
    body = json.loads(resp.body)
    assert body["status"] == "blocked"
    assert body["scope"] == "backtest_compare"
    assert body["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert body.get("gate_unlock") is False
    assert called == []


def test_single_registration_per_backtest_launch_route() -> None:
    assert _SERVER_SRC.count('@app.post("/api/backtest/run")') == 1
    assert _SERVER_SRC.count('@app.post("/api/backtest/unified")') == 1
    assert _SERVER_SRC.count('@app.post("/api/backtest/dual")') == 1
    assert _SERVER_SRC.count('@app.post("/api/backtest/compare")') == 1
    assert _SERVER_SRC.count('@app.get("/api/daily_backtest/{code}")') == 1


def test_legacy_ic_410_tombstones_untouched() -> None:
    assert '@app.post("/api/ic_test")' in _SERVER_SRC
    assert "api_ic_test_retired_gone" in _SERVER_SRC
    assert '@app.get("/api/ga_ic_test")' in _SERVER_SRC
    assert "retired_gone" in _SERVER_SRC
    assert "_retired_impl_api_ic_test_raw_series" not in _SERVER_SRC


def test_research_eligibility_not_equated_to_unlock_in_inventory() -> None:
    text = _INV.read_text(encoding="utf-8")
    assert "eligible_for_research_backtest" in text
    assert "never be read as" in text.lower()
    assert "gate_unlock" in text
