"""Legacy IC/backtest route inventory and retirement-readiness contracts."""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path

import pytest


_ROOT = Path(__file__).resolve().parent.parent
_SERVER_SRC = (_ROOT / "api" / "server.py").read_text(encoding="utf-8")
_DOC = _ROOT / "docs" / "legacy_ic_backtest_route_inventory.md"
_READY = _ROOT / "docs" / "legacy_ic_backtest_route_retirement_readiness.md"


def test_legacy_route_helper_exists_in_server() -> None:
    assert "def _legacy_route_fields(" in _SERVER_SRC
    assert "def _with_legacy_route_fields(" in _SERVER_SRC
    assert '"legacy_route": True' in _SERVER_SRC
    assert '"production_allowed": False' in _SERVER_SRC


def test_legacy_raw_ic_test_handler_renamed_and_marked() -> None:
    assert "async def api_ic_test_raw_series(body: dict):" in _SERVER_SRC
    assert 'route="/api/ic_test"' in _SERVER_SRC
    assert 'disposition="retire_candidate"' in _SERVER_SRC
    assert _SERVER_SRC.count("async def api_ic_test(body: dict):") == 1
    assert _SERVER_SRC.count("async def api_ic_test_raw_series(body: dict):") == 1


def test_canonical_ic_test_task_route_not_marked_retire() -> None:
    start = _SERVER_SRC.index('@app.post("/api/ic/test")')
    end = _SERVER_SRC.index('@app.get("/api/ic/test_results")', start)
    block = _SERVER_SRC[start:end]
    assert "start_task" in block
    assert "retire_candidate" not in block
    assert "_with_legacy_route_fields" not in block
    assert "_log_legacy_route_call" not in block


def test_ga_and_secondary_eval_routes_marked() -> None:
    assert 'route="/api/ga_ic_test"' in _SERVER_SRC
    assert 'route="/api/ic/multi_period"' in _SERVER_SRC
    assert 'route="/api/ic/quantile"' in _SERVER_SRC
    assert 'route="/api/ic/group"' in _SERVER_SRC
    assert 'route="/api/ic/full_eval"' in _SERVER_SRC
    assert _SERVER_SRC.count('disposition="keep_secondary"') >= 4
    assert _SERVER_SRC.count('disposition="retire_candidate"') >= 2


def test_legacy_inventory_doc_exists() -> None:
    assert _DOC.is_file()
    text = _DOC.read_text(encoding="utf-8")
    assert "retire-candidate" in text or "retire_candidate" in text
    assert "/api/ic_test" in text
    assert "/api/ga_ic_test" in text
    assert "BACKTEST_CREDIBILITY_BLOCKED" in text
    assert "Do **not** delete any route in this pass" in text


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


def test_candidate_handlers_emit_one_invoke_log_each(caplog: pytest.LogCaptureFixture) -> None:
    from api import server

    caplog.set_level(logging.INFO, logger="api")
    caplog.clear()

    # Invalid body still hits entry logging; business response stays error contract.
    resp_ic = asyncio.run(server.api_ic_test_raw_series({}))
    assert getattr(resp_ic, "status_code", None) == 400

    # Missing IC data is an expected early error path after logging.
    resp_ga = server.api_ga_ic_test()
    assert getattr(resp_ga, "status_code", None) in {404, 500} or (
        isinstance(resp_ga, dict) and resp_ga.get("ok") is True
    )

    records = [
        r.getMessage()
        for r in caplog.records
        if r.name == "api" and "legacy_route_call event=invoke" in r.getMessage()
    ]
    assert any(
        "route=/api/ic_test" in msg and "method=POST" in msg and "disposition=retire_candidate" in msg
        for msg in records
    )
    assert any(
        "route=/api/ga_ic_test" in msg and "method=GET" in msg and "disposition=retire_candidate" in msg
        for msg in records
    )
    # exactly one invoke per entry call in this test
    assert sum(1 for msg in records if "route=/api/ic_test" in msg) == 1
    assert sum(1 for msg in records if "route=/api/ga_ic_test" in msg) == 1
    joined = "\n".join(records).lower()
    for banned in ("expressions", "authorization", "cookie", "password", "token="):
        assert banned not in joined


def test_success_response_contract_keeps_legacy_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    from api import server

    monkeypatch.setattr(
        "core.ic_significance.batch_test_factors",
        lambda factor_ics, method="newey_west", alpha=0.05: {
            "f1": {"significant": False, "p_value": 1.0}
        },
    )

    body = {
        "expressions": [
            {"name": "f1", "ics": [0.01, -0.02, 0.03, 0.04]},
        ],
        "method": "newey_west",
        "alpha": 0.05,
    }
    result = asyncio.run(server.api_ic_test_raw_series(body))
    assert isinstance(result, dict)
    assert result["ok"] is True
    assert result["method"] == "newey_west"
    assert result["alpha"] == 0.05
    assert "results" in result
    assert result["legacy_route"] is True
    assert result["legacy_route_path"] == "/api/ic_test"
    assert result["legacy_disposition"] == "retire_candidate"
    assert result["research_only"] is True
    assert result["production_allowed"] is False


def test_successor_task_route_not_instrumented_as_retire_candidate() -> None:
    # Source-level guard: successor POST /api/ic/test must not call legacy logger.
    start = _SERVER_SRC.index('@app.post("/api/ic/test")')
    end = _SERVER_SRC.index('@app.get("/api/ic/test_results")', start)
    assert "_log_legacy_route_call" not in _SERVER_SRC[start:end]
    gp_start = _SERVER_SRC.index('@app.post("/api/gp_ic_test")')
    # next route after gp is later; scan a bounded window
    gp_window = _SERVER_SRC[gp_start : gp_start + 2500]
    assert "_log_legacy_route_call" not in gp_window


def test_retirement_readiness_doc_is_not_ready_and_policy_is_proposed() -> None:
    assert _READY.is_file()
    text = _READY.read_text(encoding="utf-8")
    assert "EVIDENCE_UNAVAILABLE" in text
    assert "NOT_READY" in text
    assert "NOT_STARTED" in text or "UNVERIFIABLE" in text
    assert "dbe451c756a50028763cf73b4d91ac17ea6716fc" in text
    assert "POST /api/ic_test" in text
    assert "GET /api/ga_ic_test" in text
    assert "Proposed" in text or "proposed" in text
    assert "no prior formal policy" in text.lower() or "not a pre-existing formal" in text.lower()
    assert "process-local" in text.lower() or "process memory" in text.lower() or "in-memory" in text.lower()
    assert "silent window complete" not in text.lower()
