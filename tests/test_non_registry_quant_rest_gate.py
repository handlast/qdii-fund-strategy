"""Non-registry quant REST gate contracts (no real IC/cache/mine/backtest)."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_SERVER = (_ROOT / "api" / "server.py").read_text(encoding="utf-8")
_ELIG = (_ROOT / "scripts" / "check_backtest_eligibility.py").read_text(encoding="utf-8")
_APP = (_ROOT / "api" / "static" / "app.js").read_text(encoding="utf-8")
_INV = (_ROOT / "docs" / "non_registry_quant_rest_gate_inventory.md").read_text(encoding="utf-8")


def _formal_scopes() -> set[str]:
    m = re.search(r"FORMAL_GATE_SCOPES = frozenset\(\{([^}]+)\}", _ELIG, re.S)
    assert m
    return set(re.findall(r'"([a-z0-9_]+)"', m.group(1)))


def _cap_scopes() -> set[str]:
    m = re.search(r"GATE_CAPABILITY_SCOPES = \(([^)]+)\)", _SERVER, re.S)
    assert m
    return set(re.findall(r'"([a-z0-9_]+)"', m.group(1)))


def _fe_scopes() -> set[str]:
    m = re.search(r"const GATE_SCOPES = \[([^\]]+)\]", _APP, re.S)
    assert m
    return set(re.findall(r"'([a-z0-9_]+)'", m.group(1)))


def _handler_block(decorator: str) -> str:
    start = _SERVER.index(decorator)
    rest = _SERVER[start + 1 :]
    ends: list[int] = []
    for marker in ("\n@app.", "\ndef _", "\n# ──"):
        i = rest.find(marker)
        if i != -1:
            ends.append(i + 1)
    assert ends, f"no end found for {decorator}"
    return _SERVER[start : start + min(ends)]


def test_inventory_doc_lists_candidates() -> None:
    for token in (
        "/api/gp_ic_test",
        "/api/batch_ic_significance",
        "/api/ic/full_eval",
        "/api/factor/combine",
        "/api/factor_cache/build",
        "ga_save",
        "research_only_allowed",
        "operational_only_allowed",
        "keep_gate_blocked",
        "factor_combine",
        "policy_backfill",
    ):
        assert token in _INV


def test_new_scopes_in_formal_capability_and_fe() -> None:
    for scope in ("factor_combine", "policy_backfill", "ga_save"):
        assert scope in _formal_scopes()
        assert scope in _cap_scopes()
        assert scope in _fe_scopes()


def test_combine_and_policy_gate_before_expensive_work() -> None:
    comb = _handler_block('@app.post("/api/factor/combine")')
    assert '_formal_gate_response("factor_combine")' in comb
    gate_i = comb.index('_formal_gate_response("factor_combine")')
    assert gate_i < comb.index("cache = get_cache()")
    # Gate must precede the call site (import may appear earlier in the function).
    assert gate_i < comb.index("compute_panel_ic_multi(")

    pol = _handler_block('@app.post("/api/policy/backfill_today")')
    assert '_formal_gate_response("policy_backfill")' in pol
    assert pol.index('_formal_gate_response("policy_backfill")') < pol.index("run_in_executor")
    assert "policy_mine" in pol


def test_ga_save_and_gp_register_remain_gated() -> None:
    ga = _handler_block('@app.post("/api/ga_save")')
    assert '_formal_gate_response("ga_save")' in ga
    assert ga.index('_formal_gate_response("ga_save")') < ga.index("write_text")
    gp = _handler_block('@app.post("/api/gp_register")')
    assert '_formal_gate_response("gp_register")' in gp
    gate_i = gp.index('_formal_gate_response("gp_register")')
    # Call sites only (imports of save_gp_factor may appear earlier).
    assert gate_i < gp.index("save_gp_factor(")
    assert gate_i < gp.index("np.save(")
    assert gate_i < gp.index("write_text(")
    assert gate_i < gp.index("_compute_gp_factor_array(")


def test_research_routes_have_no_persist_calls_in_handler() -> None:
    for dec in (
        '@app.post("/api/gp_ic_test")',
        '@app.post("/api/batch_ic_significance")',
        '@app.post("/api/ic/multi_period")',
        '@app.post("/api/ic/quantile")',
        '@app.post("/api/ic/group")',
        '@app.post("/api/ic/full_eval")',
    ):
        block = _handler_block(dec)
        assert "write_text" not in block
        assert "Path(" not in block or "write" not in block
        assert "save_gp_factor" not in block
        assert "start_task" not in block


def test_ic_duals_keep_secondary_disposition() -> None:
    for path in ("/api/ic/multi_period", "/api/ic/quantile", "/api/ic/group", "/api/ic/full_eval"):
        block = _handler_block(f'@app.post("{path}")')
        assert 'disposition="keep_secondary"' in block


def test_cache_build_is_operational_persist_without_formal_scope() -> None:
    assert "factor_cache_build" not in _formal_scopes()
    build = _handler_block('@app.post("/api/factor_cache/build")')
    assert "cache.save()" in build or "cache.build" in build
    assert "_formal_gate_response" not in build


def _blocked_decision(scope: str) -> dict[str, Any]:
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


def test_factor_combine_blocked_compute_and_write_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    from api import server

    compute_calls: list[str] = []
    writes: list[str] = []

    def boom_eval(scope: str) -> dict[str, Any]:
        return _blocked_decision(scope)

    def boom_compute(*_a, **_k):
        compute_calls.append("compute")
        raise AssertionError("compute must not run when blocked")

    def boom_write(*_a, **_k):
        writes.append("write")
        raise AssertionError("write must not run when blocked")

    monkeypatch.setattr(server, "evaluate_formal_gate", boom_eval)
    monkeypatch.setattr(server, "compute_panel_ic_multi", boom_compute, raising=False)
    monkeypatch.setattr(Path, "write_text", boom_write, raising=False)

    resp = server.api_factor_combine({"factor_names": ["a", "b"], "method": "equal"})
    assert getattr(resp, "status_code", None) == 409
    body = json.loads(resp.body)
    assert body["status"] == "blocked"
    assert body.get("scope") == "factor_combine" or body.get("task_name") == "factor_combine"
    assert compute_calls == []
    assert writes == []


def test_policy_backfill_blocked_mine_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    from api import server

    mine_calls: list[str] = []

    def boom_eval(scope: str) -> dict[str, Any]:
        return _blocked_decision(scope)

    monkeypatch.setattr(server, "evaluate_formal_gate", boom_eval)

    async def boom_executor(fn, *a, **k):
        mine_calls.append("executor")
        raise AssertionError("mine executor must not run when blocked")

    class FakeLoop:
        async def run_in_executor(self, executor, fn, *args):
            return await boom_executor(fn, *args)

    monkeypatch.setattr(asyncio, "get_event_loop", lambda: FakeLoop())

    resp = asyncio.run(server.api_policy_backfill_today())
    assert getattr(resp, "status_code", None) == 409
    body = json.loads(resp.body)
    assert body["status"] == "blocked"
    assert mine_calls == []


def test_research_gp_ic_test_returns_without_persist(monkeypatch: pytest.MonkeyPatch) -> None:
    """Allowed research path: core compute may run under monkeypatch; no write."""
    from api import server

    writes: list[str] = []

    def boom_write(*_a, **_k):
        writes.append("write")
        raise AssertionError("research route must not persist")

    monkeypatch.setattr(Path, "write_text", boom_write, raising=False)

    # Force early validation failure without heavy NAV: empty expression
    resp = asyncio.run(server.api_gp_ic_test({}))
    # 400 path still proves no write
    if hasattr(resp, "status_code"):
        assert resp.status_code in (400, 409)
    else:
        assert resp.get("ok") is not True or "error" in str(resp).lower()
    assert writes == []


def test_ga_save_blocked_before_write(monkeypatch: pytest.MonkeyPatch) -> None:
    from api import server

    writes: list[str] = []

    monkeypatch.setattr(server, "evaluate_formal_gate", lambda scope: _blocked_decision(scope))

    def boom_write(*_a, **_k):
        writes.append("write")
        raise AssertionError("ga_save must not write when blocked")

    monkeypatch.setattr(Path, "write_text", boom_write, raising=False)

    resp = asyncio.run(server.api_ga_save({"mode": "ga", "result": {"n_windows": 1}}))
    assert getattr(resp, "status_code", None) == 409
    assert writes == []


def test_gp_register_blocked_write_and_register_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    from api import server

    writes: list[str] = []
    registers: list[str] = []
    compute: list[str] = []

    monkeypatch.setattr(server, "evaluate_formal_gate", lambda scope: _blocked_decision(scope))

    def boom_write(*_a, **_k):
        writes.append("write")
        raise AssertionError("gp_register must not write when blocked")

    def boom_save(*_a, **_k):
        registers.append("register")
        raise AssertionError("gp_register must not save registry when blocked")

    def boom_compute(*_a, **_k):
        compute.append("compute")
        raise AssertionError("gp_register must not compute when blocked")

    monkeypatch.setattr(Path, "write_text", boom_write, raising=False)
    monkeypatch.setattr(server, "_compute_gp_factor_array", boom_compute)
    # save_gp_factor is imported inside handler; patch module used after import via core
    import core.factor_registry as fr

    monkeypatch.setattr(fr, "save_gp_factor", boom_save)

    resp = asyncio.run(
        server.api_gp_register({"expression": "add(a,b)", "name": "test_gp_factor", "direction": 1})
    )
    assert getattr(resp, "status_code", None) == 409
    body = json.loads(resp.body)
    assert body["status"] == "blocked"
    assert writes == []
    assert registers == []
    assert compute == []
