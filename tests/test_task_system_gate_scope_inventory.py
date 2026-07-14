"""Registry-to-formal-gate scope inventory contracts (no real task execution)."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_TASKS_SRC = (_ROOT / "api" / "tasks.py").read_text(encoding="utf-8")
_SERVER_SRC = (_ROOT / "api" / "server.py").read_text(encoding="utf-8")
_ELIG_SRC = (_ROOT / "scripts" / "check_backtest_eligibility.py").read_text(encoding="utf-8")
_APP_JS = (_ROOT / "api" / "static" / "app.js").read_text(encoding="utf-8")
_INV = (_ROOT / "docs" / "task_system_gate_scope_inventory.md").read_text(encoding="utf-8")

# Confirmed high-impact TASK_REGISTRY names (see inventory doc).
HIGH_IMPACT_TASKS = frozenset({
    "daily_signal",
    "daily_pipeline",
    "daily_fetch",
    "factor_mine",
    "gp_evolve",
    "walkforward",
    "ic_full",
    "ic_rolling",
    "alphalens",
    "ic_test",
    "factor_eval",
    "register",
})

# No TASK_REGISTRY name remains intentionally unscoped under current Gate.
RESIDUAL_UNSCOPED_TASKS = frozenset()


def _registry_names() -> set[str]:
    # Keys of TASK_REGISTRY dict literals: "name": {
    block_start = _TASKS_SRC.index("TASK_REGISTRY")
    block = _TASKS_SRC[block_start : _TASKS_SRC.index("\n\n\n# ── 任务状态", block_start)]
    return set(re.findall(r'^\s+"([a-z0-9_]+)":\s*\{', block, flags=re.M))


def _formal_scopes() -> set[str]:
    m = re.search(r"FORMAL_GATE_SCOPES = frozenset\(\{([^}]+)\}", _ELIG_SRC, re.S)
    assert m, "FORMAL_GATE_SCOPES not found"
    return set(re.findall(r'"([a-z0-9_]+)"', m.group(1)))


def _capability_scopes() -> set[str]:
    m = re.search(r"GATE_CAPABILITY_SCOPES = \(([^)]+)\)", _SERVER_SRC, re.S)
    assert m, "GATE_CAPABILITY_SCOPES not found"
    return set(re.findall(r'"([a-z0-9_]+)"', m.group(1)))


def _fe_gate_scopes() -> set[str]:
    m = re.search(r"const GATE_SCOPES = \[([^\]]+)\]", _APP_JS, re.S)
    assert m, "GATE_SCOPES not found"
    return set(re.findall(r"'([a-z0-9_]+)'", m.group(1)))


def test_inventory_doc_exists_and_lists_registry() -> None:
    assert "TASK_REGISTRY" in _INV
    assert "Classification table" in _INV
    for name in sorted(_registry_names()):
        assert name in _INV


def test_registry_names_match_expected_universe() -> None:
    names = _registry_names()
    assert names == HIGH_IMPACT_TASKS
    assert len(names) == 12
    assert not RESIDUAL_UNSCOPED_TASKS


def test_high_impact_tasks_are_in_formal_gate_scopes() -> None:
    formal = _formal_scopes()
    missing = HIGH_IMPACT_TASKS - formal
    assert not missing, f"high-impact tasks missing from FORMAL_GATE_SCOPES: {sorted(missing)}"
    # Full TASK_REGISTRY closed under formal scopes for HTTP/task launch.
    assert _registry_names().issubset(formal)


def test_capability_and_fe_include_registry_high_impact_scopes() -> None:
    for scope in (
        "ic_full", "ic_rolling", "alphalens", "ic_test", "factor_eval", "register",
        "daily_fetch", "daily_signal", "daily_pipeline",
    ):
        assert scope in _capability_scopes()
        assert scope in _fe_gate_scopes()


def test_ic_test_wrapper_handles_task_blocked() -> None:
    start = _SERVER_SRC.index('@app.post("/api/ic/test")')
    end = _SERVER_SRC.index("\n@app.", start + 1)
    block = _SERVER_SRC[start:end]
    assert "start_task(\"ic_test\"" in block or "start_task('ic_test'" in block
    assert "TaskBlockedError" in block
    assert "_formal_gate_blocked_response" in block


def _blocked_decision(scope: str) -> dict:
    return {
        "allowed": False,
        "status": "blocked",
        "reason": "formal_gate_blocked",
        "scope": scope,
        "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
        "gate_unlock": False,
        "blockers": ["formal_gate_blocked"],
        "permissions": {
            "factor_mining_allowed": False,
            "optimization_allowed": False,
            "shadow_allowed": False,
            "production_allowed": False,
        },
        "adjusted_nav_source_approved": False,
    }


@pytest.mark.parametrize("task_name", sorted(HIGH_IMPACT_TASKS))
def test_rest_task_start_blocked_no_side_effects(task_name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from api import server, tasks

    called: list[str] = []

    def boom(*_a, **_k):
        called.append("popen")
        raise AssertionError("Popen must not run when Gate blocked")

    monkeypatch.setattr(tasks, "_evaluate_task_gate", lambda name: _blocked_decision(name))
    monkeypatch.setattr(tasks.subprocess, "Popen", boom)
    before = set(tasks._tasks)

    response = asyncio.run(server.api_start_task(task_name))
    assert getattr(response, "status_code", None) == 409
    body = json.loads(response.body)
    assert body["status"] == "blocked"
    assert body["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert called == []
    assert set(tasks._tasks) == before


@pytest.mark.parametrize("task_name", ["ic_full", "register", "factor_eval"])
def test_ws_task_start_blocked_no_side_effects(task_name: str, monkeypatch: pytest.MonkeyPatch) -> None:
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
    assert called == []
    assert set(tasks._tasks) == before


def test_api_ic_test_wrapper_blocked_no_subprocess(monkeypatch: pytest.MonkeyPatch) -> None:
    from api import server, tasks

    called: list[str] = []

    def boom(*_a, **_k):
        called.append("popen")
        raise AssertionError("Popen must not run when Gate blocked")

    monkeypatch.setattr(tasks, "_evaluate_task_gate", lambda name: _blocked_decision(name))
    monkeypatch.setattr(tasks.subprocess, "Popen", boom)
    before = set(tasks._tasks)

    response = asyncio.run(server.api_ic_test({"factor_names": ["sharpe"], "method": "spearman"}))
    assert getattr(response, "status_code", None) == 409
    body = json.loads(response.body)
    assert body["status"] == "blocked"
    assert body.get("task_name") == "ic_test" or body.get("scope") == "ic_test"
    assert called == []
    assert set(tasks._tasks) == before


def test_daily_fetch_in_formal_gate_scopes() -> None:
    # Membership only: full evaluate_formal_gate may load heavy credibility fixtures.
    # Blocked runtime behavior is covered by REST/WS/wrapper side-effect tests below.
    from scripts.check_backtest_eligibility import FORMAL_GATE_SCOPES

    assert "daily_fetch" in FORMAL_GATE_SCOPES
    assert "daily_pipeline" in FORMAL_GATE_SCOPES


@pytest.mark.parametrize(
    "body,expected_scope",
    [
        ({"profile": "daily", "run_signal": False, "days": 1}, "daily_fetch"),
        ({"profile": "daily", "run_signal": True, "days": 1}, "daily_pipeline"),
    ],
)
def test_daily_fetch_start_wrapper_blocked_no_side_effects(
    body: dict,
    expected_scope: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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
    monkeypatch.setattr(Path, "write_text", boom_write, raising=False)
    before = set(tasks._tasks)

    response = asyncio.run(server.api_daily_fetch_start(body))
    assert getattr(response, "status_code", None) == 409
    payload = json.loads(response.body)
    assert payload["status"] == "blocked"
    assert payload["gate_status"] == "BACKTEST_CREDIBILITY_BLOCKED"
    assert payload.get("task_name") == expected_scope or payload.get("scope") == expected_scope
    assert called == []
    assert writes == []
    assert set(tasks._tasks) == before


def test_ws_daily_fetch_blocked_no_side_effects(monkeypatch: pytest.MonkeyPatch) -> None:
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
            return {"action": "start", "task": "daily_fetch", "args": []}

        async def send_json(self, payload: dict) -> None:
            self.sent.append(payload)

    before = set(tasks._tasks)
    websocket = FakeWebSocket()
    asyncio.run(server.ws_task(websocket))
    assert websocket.sent[0]["type"] == "blocked"
    assert websocket.sent[0]["status"] == "blocked"
    assert called == []
    assert set(tasks._tasks) == before
