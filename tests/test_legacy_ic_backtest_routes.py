"""Legacy IC/backtest route inventory and 410-retirement contracts."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


_ROOT = Path(__file__).resolve().parent.parent
_SERVER_SRC = (_ROOT / "api" / "server.py").read_text(encoding="utf-8")
_DOC = _ROOT / "docs" / "legacy_ic_backtest_route_inventory.md"
_READY = _ROOT / "docs" / "legacy_ic_backtest_route_retirement_readiness.md"
_MEMORY = _ROOT / "docs" / "project_memory.md"

_IC_SUCCESSOR = "POST /api/ic/test + GET /api/ic/test_results"
_GA_SUCCESSOR = "POST /api/gp_ic_test"


def _json_body(resp) -> dict:
    if isinstance(resp, dict):
        return resp
    body = getattr(resp, "body", None)
    if body is not None:
        return json.loads(body)
    return dict(resp)


def _assert_gone_payload(data: dict, *, route: str, successor: str) -> None:
    assert data["error"]
    assert data["legacy_route"] == route
    assert data["legacy_successor"] == successor
    assert data["legacy_disposition"] == "retired_gone"
    assert data.get("production_allowed") is False
    assert data.get("research_only") is True


def test_legacy_route_helper_exists_in_server() -> None:
    assert "def _legacy_route_fields(" in _SERVER_SRC
    assert "def _with_legacy_route_fields(" in _SERVER_SRC
    assert "def _legacy_route_gone_response(" in _SERVER_SRC
    assert "def _log_legacy_route_call(" in _SERVER_SRC
    assert '"production_allowed": False' in _SERVER_SRC


def test_single_public_registration_and_unbound_impl() -> None:
    assert _SERVER_SRC.count('@app.post("/api/ic_test")') == 1
    assert _SERVER_SRC.count('@app.get("/api/ga_ic_test")') == 1
    assert "async def api_ic_test_retired_gone(" in _SERVER_SRC
    assert "async def _retired_impl_api_ic_test_raw_series(" in _SERVER_SRC
    assert "def _retired_impl_api_ga_ic_test(" in _SERVER_SRC
    # No decorator on retired implementations.
    ic_impl = _SERVER_SRC[
        _SERVER_SRC.index("async def _retired_impl_api_ic_test_raw_series(") : _SERVER_SRC.index(
            '@app.get("/api/ga_ic_test")'
        )
    ]
    ga_impl = _SERVER_SRC[
        _SERVER_SRC.index("def _retired_impl_api_ga_ic_test(") : _SERVER_SRC.index(
            '@app.post("/api/gp_ic_test")'
        )
    ]
    assert "@app." not in ic_impl
    assert "@app." not in ga_impl


def test_public_handlers_skip_old_request_models() -> None:
    # No body/query typed models on public 410 handlers (avoids FastAPI 422).
    ic_pub = _SERVER_SRC[
        _SERVER_SRC.index('@app.post("/api/ic_test")') : _SERVER_SRC.index(
            "async def _retired_impl_api_ic_test_raw_series("
        )
    ]
    ga_pub = _SERVER_SRC[
        _SERVER_SRC.index('@app.get("/api/ga_ic_test")') : _SERVER_SRC.index(
            "def _retired_impl_api_ga_ic_test("
        )
    ]
    assert "body:" not in ic_pub
    assert "batch_test_factors" not in ic_pub
    assert "batch_test_factors" not in ga_pub
    assert "mode:" not in ga_pub
    assert "alpha:" not in ga_pub
    assert 'successor="POST /api/ic/test + GET /api/ic/test_results"' in ic_pub
    assert 'successor="POST /api/gp_ic_test"' in ga_pub


def test_canonical_ic_test_task_route_not_marked_retire() -> None:
    start = _SERVER_SRC.index('@app.post("/api/ic/test")')
    end = _SERVER_SRC.index('@app.get("/api/ic/test_results")', start)
    block = _SERVER_SRC[start:end]
    assert "start_task" in block
    assert "retire_candidate" not in block
    assert "retired_gone" not in block
    assert "_with_legacy_route_fields" not in block
    assert "_log_legacy_route_call" not in block
    assert "_legacy_route_gone_response" not in block


def test_secondary_eval_routes_still_keep_secondary() -> None:
    assert _SERVER_SRC.count('disposition="keep_secondary"') >= 4
    for path in ("/api/ic/multi_period", "/api/ic/quantile", "/api/ic/group", "/api/ic/full_eval"):
        marker = f'@app.post("{path}")'
        s = _SERVER_SRC.index(marker)
        window = _SERVER_SRC[s : s + 1800]
        assert "status_code=410" not in window
        assert "retired_gone" not in window
        assert 'disposition="keep_secondary"' in window


def test_legacy_inventory_doc_records_410_retirement() -> None:
    text = _DOC.read_text(encoding="utf-8")
    assert "/api/ic_test" in text
    assert "/api/ga_ic_test" in text
    assert "BACKTEST_CREDIBILITY_BLOCKED" in text
    assert "410" in text
    assert "retired_gone" in text
    assert "POST /api/ic/test" in text and "GET /api/ic/test_results" in text
    assert "POST /api/gp_ic_test" in text
    assert "legacy_ic_backtest_route_410_retirement_implemented" in text


def test_log_helper_has_no_process_local_counter() -> None:
    assert "def _log_legacy_route_call(" in _SERVER_SRC
    assert "_LEGACY_ROUTE_CALL_COUNTS" not in _SERVER_SRC
    start = _SERVER_SRC.index("def _log_legacy_route_call(")
    end = _SERVER_SRC.index("\ndef ", start + 1)
    helper = _SERVER_SRC[start:end]
    assert "legacy_route_call event=invoke" in helper
    assert "count=" not in helper
    log_call = re.search(r"log\.info\(\s*([\s\S]*?)\)\s*\n", helper)
    assert log_call is not None
    log_src = log_call.group(1).lower()
    for banned in ("body", "expressions", "authorization", "cookie", "password", "token="):
        assert banned not in log_src


def test_handlers_return_410_without_running_calc(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from api import server

    called = {"batch": 0}

    def _boom(*_a, **_k):
        called["batch"] += 1
        raise AssertionError("retired calculation must not run")

    monkeypatch.setattr("core.ic_significance.batch_test_factors", _boom)
    caplog.set_level(logging.INFO, logger="api")
    caplog.clear()

    resp_ic = asyncio.run(server.api_ic_test_retired_gone())
    assert getattr(resp_ic, "status_code", None) == 410
    _assert_gone_payload(_json_body(resp_ic), route="/api/ic_test", successor=_IC_SUCCESSOR)

    resp_ga = server.api_ga_ic_test()
    assert getattr(resp_ga, "status_code", None) == 410
    _assert_gone_payload(_json_body(resp_ga), route="/api/ga_ic_test", successor=_GA_SUCCESSOR)
    assert called["batch"] == 0

    records = [
        r.getMessage()
        for r in caplog.records
        if r.name == "api" and "legacy_route_call event=invoke" in r.getMessage()
    ]
    assert any(
        "route=/api/ic_test" in msg and "method=POST" in msg and "disposition=retired_gone" in msg
        for msg in records
    )
    assert any(
        "route=/api/ga_ic_test" in msg and "method=GET" in msg and "disposition=retired_gone" in msg
        for msg in records
    )
    assert sum(1 for msg in records if "route=/api/ic_test" in msg) == 1
    assert sum(1 for msg in records if "route=/api/ga_ic_test" in msg) == 1
    joined = "\n".join(records).lower()
    for banned in ("expressions", "authorization", "cookie", "password", "token="):
        assert banned not in joined


def test_http_post_ic_test_always_410_for_bad_bodies(monkeypatch: pytest.MonkeyPatch) -> None:
    """Empty body, invalid JSON, and missing fields must not become 422."""
    from api import server

    called = {"batch": 0}

    def _boom(*_a, **_k):
        called["batch"] += 1
        raise AssertionError("retired calculation must not run")

    monkeypatch.setattr("core.ic_significance.batch_test_factors", _boom)
    client = TestClient(server.app)

    cases = [
        client.post("/api/ic_test"),  # empty body
        client.post(
            "/api/ic_test",
            content=b"not-json{",
            headers={"Content-Type": "application/json"},
        ),
        client.post("/api/ic_test", json={}),  # missing fields
        client.post("/api/ic_test", json={"expressions": []}),
        client.post(
            "/api/ic_test",
            json={"expressions": [{"name": "f1", "ics": [0.1, 0.2, 0.3]}]},
        ),
    ]
    for resp in cases:
        assert resp.status_code == 410, resp.text
        _assert_gone_payload(resp.json(), route="/api/ic_test", successor=_IC_SUCCESSOR)
    assert called["batch"] == 0


def test_http_get_ga_ic_test_always_410(monkeypatch: pytest.MonkeyPatch) -> None:
    from api import server

    called = {"batch": 0}

    def _boom(*_a, **_k):
        called["batch"] += 1
        raise AssertionError("retired calculation must not run")

    monkeypatch.setattr("core.ic_significance.batch_test_factors", _boom)
    client = TestClient(server.app)
    for resp in (
        client.get("/api/ga_ic_test"),
        client.get("/api/ga_ic_test", params={"mode": "gp", "alpha": "not-a-float"}),
        client.get("/api/ga_ic_test", params={"method": "newey_west"}),
    ):
        assert resp.status_code == 410, resp.text
        _assert_gone_payload(resp.json(), route="/api/ga_ic_test", successor=_GA_SUCCESSOR)
    assert called["batch"] == 0


def test_retired_impl_remains_callable_but_unbound(monkeypatch: pytest.MonkeyPatch) -> None:
    from api import server

    monkeypatch.setattr(
        "core.ic_significance.batch_test_factors",
        lambda factor_ics, method="newey_west", alpha=0.05: {
            "f1": {"significant": False, "p_value": 1.0}
        },
    )
    body = {
        "expressions": [{"name": "f1", "ics": [0.01, -0.02, 0.03, 0.04]}],
        "method": "newey_west",
        "alpha": 0.05,
    }
    result = asyncio.run(server._retired_impl_api_ic_test_raw_series(body))
    assert isinstance(result, dict)
    assert result["ok"] is True
    assert result.get("retired_implementation") is True
    public = asyncio.run(server.api_ic_test_retired_gone())
    assert getattr(public, "status_code", None) == 410


def test_successor_routes_not_instrumented_as_410() -> None:
    start = _SERVER_SRC.index('@app.post("/api/ic/test")')
    end = _SERVER_SRC.index('@app.get("/api/ic/test_results")', start)
    assert "_legacy_route_gone_response" not in _SERVER_SRC[start:end]
    gp_start = _SERVER_SRC.index('@app.post("/api/gp_ic_test")')
    gp_window = _SERVER_SRC[gp_start : gp_start + 2500]
    assert "_legacy_route_gone_response" not in gp_window
    assert "_log_legacy_route_call" not in gp_window


def test_readiness_and_memory_mainline() -> None:
    ready = _READY.read_text(encoding="utf-8")
    mem = _MEMORY.read_text(encoding="utf-8")
    assert "legacy_ic_backtest_route_410_retirement_implemented" in ready
    assert "BACKTEST_CREDIBILITY_BLOCKED" in ready
    assert "waiv" in ready.lower() or "WAIVED" in ready
    assert "owner" in ready.lower()
    assert "POST /api/ic/test" in ready and "POST /api/gp_ic_test" in ready
    head = mem[:4500]
    assert "legacy_ic_backtest_route_410_retirement_implemented" in head
    assert "uncommitted" not in head.lower()
    assert "BACKTEST_CREDIBILITY_BLOCKED" in head
    assert "Do not push" in head or "not authorized" in head.lower()
