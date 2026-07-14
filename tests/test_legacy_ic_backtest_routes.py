"""Legacy IC/backtest route inventory contracts."""

from __future__ import annotations

from pathlib import Path


_ROOT = Path(__file__).resolve().parent.parent
_SERVER = (_ROOT / "api" / "server.py").read_text(encoding="utf-8")
_DOC = _ROOT / "docs" / "legacy_ic_backtest_route_inventory.md"


def test_legacy_route_helper_exists_in_server() -> None:
    assert "def _legacy_route_fields(" in _SERVER
    assert "def _with_legacy_route_fields(" in _SERVER
    assert '"legacy_route": True' in _SERVER
    assert '"production_allowed": False' in _SERVER


def test_legacy_raw_ic_test_handler_renamed_and_marked() -> None:
    assert "async def api_ic_test_raw_series(body: dict):" in _SERVER
    assert 'route="/api/ic_test"' in _SERVER
    assert 'disposition="retire_candidate"' in _SERVER
    # only one canonical task starter should keep the original name for /api/ic/test
    assert _SERVER.count("async def api_ic_test(body: dict):") == 1
    assert _SERVER.count("async def api_ic_test_raw_series(body: dict):") == 1


def test_canonical_ic_test_task_route_not_marked_retire() -> None:
    start = _SERVER.index('@app.post("/api/ic/test")')
    end = _SERVER.index('@app.get("/api/ic/test_results")', start)
    block = _SERVER[start:end]
    assert "start_task" in block
    assert "retire_candidate" not in block
    assert "_with_legacy_route_fields" not in block


def test_ga_and_secondary_eval_routes_marked() -> None:
    assert 'route="/api/ga_ic_test"' in _SERVER
    assert 'route="/api/ic/multi_period"' in _SERVER
    assert 'route="/api/ic/quantile"' in _SERVER
    assert 'route="/api/ic/group"' in _SERVER
    assert 'route="/api/ic/full_eval"' in _SERVER
    assert _SERVER.count('disposition="keep_secondary"') >= 4
    assert _SERVER.count('disposition="retire_candidate"') >= 2


def test_legacy_inventory_doc_exists() -> None:
    assert _DOC.is_file()
    text = _DOC.read_text(encoding="utf-8")
    assert "retire-candidate" in text or "retire_candidate" in text
    assert "/api/ic_test" in text
    assert "/api/ga_ic_test" in text
    assert "BACKTEST_CREDIBILITY_BLOCKED" in text
    assert "Do **not** delete any route in this pass" in text
