"""daily_signal / daily_pipeline scope-boundary fail-closed contracts.

Does not run strategies/daily_strategy.py, daily_pipeline, or real backtests.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_ELIG_SRC = (_ROOT / "scripts" / "check_backtest_eligibility.py").read_text(encoding="utf-8")
_DS_SRC = (_ROOT / "strategies" / "daily_strategy.py").read_text(encoding="utf-8")
_PIPE_SRC = (_ROOT / "scripts" / "daily_pipeline.py").read_text(encoding="utf-8")
_SERVER_SRC = (_ROOT / "api" / "server.py").read_text(encoding="utf-8")
_APP_JS = (_ROOT / "api" / "static" / "app.js").read_text(encoding="utf-8")
_REVIEW = _ROOT / "docs" / "daily_signal_scope_boundary_review.md"
_NL_APP = chr(10) + "@app."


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


def test_review_doc_classifies_mixed_and_aliases() -> None:
    text = _REVIEW.read_text(encoding="utf-8")
    assert "mixed_signal_and_backtest" in text
    assert "daily_pipeline" in text
    assert "Homologous task alias" in text or "homologous" in text.lower()
    assert "trusted operator" in text.lower() or "trust boundary" in text.lower() or "CLI" in text


def test_formal_scopes_include_daily_signal_and_pipeline() -> None:
    start = _ELIG_SRC.index("FORMAL_GATE_SCOPES")
    window = _ELIG_SRC[start : start + 700]
    assert '"daily_signal"' in window
    assert '"daily_pipeline"' in window
    from scripts.check_backtest_eligibility import FORMAL_GATE_SCOPES, evaluate_formal_gate
    import scripts.check_backtest_eligibility as el

    assert "daily_signal" in FORMAL_GATE_SCOPES
    assert "daily_pipeline" in FORMAL_GATE_SCOPES
    el.build_eligibility_summary = lambda: {
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "factor_mining_allowed": False,
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
        "credibility_blockers": ["x"],
        "blockers": ["x"],
        "adjusted_nav_complete_count": 0,
    }
    for name in ("daily_signal", "daily_pipeline"):
        d = evaluate_formal_gate(name)
        assert d["allowed"] is False, name
        assert d["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
        assert d.get("gate_unlock") is False


def test_pipeline_source_nests_daily_strategy_subprocess() -> None:
    assert "daily_strategy.py" in _PIPE_SRC
    assert "subprocess.Popen" in _PIPE_SRC or "Popen(" in _PIPE_SRC
    assert "_run_daily_signals" in _PIPE_SRC
    assert "_signal_command" in _PIPE_SRC
    # nested strategy is historical backtest writer
    assert "run_backtest" in _DS_SRC
    assert "daily_backtest.csv" in _DS_SRC


def test_capability_and_frontend_lists_include_pipeline() -> None:
    cap = _SERVER_SRC[_SERVER_SRC.index("GATE_CAPABILITY_SCOPES") : _SERVER_SRC.index("GATE_CAPABILITY_SCOPES") + 400]
    assert '"daily_pipeline"' in cap
    assert "daily_pipeline" in _APP_JS
    assert "daily_signal" in _APP_JS


def test_daily_fetch_start_handles_pipeline_gate_block() -> None:
    # Source contract: TaskBlockedError path on daily_fetch/start
    start = _SERVER_SRC.index('@app.post("/api/daily_fetch/start")')
    end = _SERVER_SRC.index(_NL_APP, start + 1)
    block = _SERVER_SRC[start:end]
    assert "TaskBlockedError" in block
    assert "_formal_gate_blocked_response" in block
    assert 'task_name = "daily_pipeline" if body.get("run_signal")' in block


@pytest.mark.parametrize("task_name", ["daily_signal", "daily_pipeline"])
def test_rest_task_start_blocked_no_subprocess(task_name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from api import server, tasks

    called: list[str] = []
    writes: list[str] = []

    def boom_popen(*_a, **_k):
        called.append("popen")
        raise AssertionError("Popen must not run when Gate blocked")

    def boom_write(*_a, **_k):
        writes.append("write")
        raise AssertionError("file write must not run when Gate blocked")

    monkeypatch.setattr(tasks, "_evaluate_task_gate", lambda name: _blocked_decision(name))
    monkeypatch.setattr(tasks.subprocess, "Popen", boom_popen)
    # defense in depth: if any Path.write_text were reached (should not)
    monkeypatch.setattr(Path, "write_text", boom_write, raising=False)
    before = set(tasks._tasks)

    response = asyncio.run(server.api_start_task(task_name))
    assert getattr(response, "status_code", None) == 409
    body = json.loads(response.body)
    assert body["status"] == "blocked"
    assert body["reason"] == "formal_gate_blocked"
    assert body["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert body.get("gate_unlock") is False
    assert body.get("task_name") == task_name or body.get("scope") == task_name
    assert called == []
    assert writes == []
    assert set(tasks._tasks) == before


@pytest.mark.parametrize("task_name", ["daily_signal", "daily_pipeline"])
def test_ws_task_start_blocked_no_subprocess(task_name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import WebSocketDisconnect

    from api import server, tasks

    called: list[str] = []

    def boom(*_a, **_k):
        called.append("popen")
        raise AssertionError("Popen must not run when Gate blocked")

    monkeypatch.setattr(tasks, "_evaluate_task_gate", lambda name: _blocked_decision(name))
    monkeypatch.setattr(tasks.subprocess, "Popen", boom)

    class FakeWebSocket:
        def __init__(self) -> None:
            self.sent: list[dict] = []
            self.received = False

        async def accept(self) -> None:
            return None

        async def receive_json(self) -> dict:
            if self.received:
                raise WebSocketDisconnect()
            self.received = True
            return {"action": "start", "task": task_name, "args": []}

        async def send_json(self, payload: dict) -> None:
            self.sent.append(payload)

    before = set(tasks._tasks)
    websocket = FakeWebSocket()
    asyncio.run(server.ws_task(websocket))
    assert websocket.sent[0]["type"] == "blocked"
    assert websocket.sent[0]["status"] == "blocked"
    assert websocket.sent[0]["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert called == []
    assert set(tasks._tasks) == before


def test_daily_fetch_start_run_signal_blocked_no_subprocess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from api import server, tasks

    called: list[str] = []

    def boom(*_a, **_k):
        called.append("popen")
        raise AssertionError("Popen must not run when Gate blocked")

    monkeypatch.setattr(tasks, "_evaluate_task_gate", lambda name: _blocked_decision(name))
    monkeypatch.setattr(tasks.subprocess, "Popen", boom)
    before = set(tasks._tasks)

    response = asyncio.run(
        server.api_daily_fetch_start({"profile": "daily", "run_signal": True, "days": 1})
    )
    assert getattr(response, "status_code", None) == 409
    body = json.loads(response.body)
    assert body["status"] == "blocked"
    assert body["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert body.get("task_name") == "daily_pipeline" or body.get("scope") == "daily_pipeline"
    assert called == []
    assert set(tasks._tasks) == before


def test_daily_fetch_without_signal_not_forced_through_pipeline_scope_in_source() -> None:
    start = _SERVER_SRC.index('@app.post("/api/daily_fetch/start")')
    end = _SERVER_SRC.index(_NL_APP, start + 1)
    block = _SERVER_SRC[start:end]
    assert 'task_name = "daily_pipeline" if body.get("run_signal") else "daily_fetch"' in block

def test_daily_fetch_run_signal_false_operational_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """run_signal=false stays on unscoped daily_fetch; Gate must not block it."""
    from api import server, tasks

    called: list[str] = []

    class FakePopen:
        def __init__(self, *a, **k):
            called.append("popen")
            self.pid = 4242
            self.stdout = type("S", (), {"readline": lambda self: b"", "close": lambda self: None})()
            self.returncode = 0

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

    # Keep real evaluate_formal_gate; only mock process spawn.
    monkeypatch.setattr(tasks.subprocess, "Popen", FakePopen)
    before = set(tasks._tasks)

    response = asyncio.run(
        server.api_daily_fetch_start({"profile": "daily", "run_signal": False, "days": 1})
    )
    assert isinstance(response, dict), response
    assert response.get("ok") is True
    assert response.get("task_name") == "daily_fetch"
    assert response.get("task_id")
    assert called == ["popen"]
    assert response["task_id"] in tasks._tasks
    # cleanup task record created by operational path
    tasks._tasks.pop(response["task_id"], None)
    assert set(tasks._tasks) == before


def test_formal_gate_scopes_only_add_daily_signal_and_pipeline() -> None:
    from scripts.check_backtest_eligibility import FORMAL_GATE_SCOPES, evaluate_formal_gate

    assert "daily_signal" in FORMAL_GATE_SCOPES
    assert "daily_pipeline" in FORMAL_GATE_SCOPES
    assert "daily_fetch" not in FORMAL_GATE_SCOPES
    assert evaluate_formal_gate("daily_fetch")["allowed"] is True
    assert evaluate_formal_gate("daily_signal")["allowed"] is False
    assert evaluate_formal_gate("daily_pipeline")["allowed"] is False
