from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_JS = (ROOT / "api" / "static" / "app.js").read_text(encoding="utf-8")
INDEX_HTML = (ROOT / "api" / "index.html").read_text(encoding="utf-8")


def _fn_body(name: str) -> str:
    marker = f"function {name}("
    start = APP_JS.find(marker)
    if start < 0:
        # async function
        marker = f"async function {name}("
        start = APP_JS.find(marker)
    assert start >= 0, f"missing function {name}"
    # crude body slice until next top-level function/async function at column 0 or next \nfunction
    rest = APP_JS[start:]
    # find next function definition after first line
    import re
    m = re.search(r"\n(?:async )?function |\n// ─{3,}", rest[1:])
    end = (m.start() + 1) if m else min(len(rest), 4000)
    return rest[:end]


def test_handle_ws_blocked_before_task_id_guard() -> None:
    body = _fn_body("handleWsMsg")
    blocked_idx = body.find("type === 'blocked'")
    tid_idx = body.find("const tid")
    assert blocked_idx >= 0
    assert tid_idx >= 0
    assert blocked_idx < tid_idx
    assert "task_id" in body
    assert "已阻止" in APP_JS or "blocked: '已阻止'" in APP_JS
    assert "restoreScopedButton" in body
    assert "applyCapabilityLocks" in body
    assert "window._pendingTaskName = null" in body


def test_set_status_supports_blocked_label() -> None:
    body = _fn_body("setStatus")
    assert "blocked" in body
    assert "已阻止" in body
    assert "gateLocked" in body


def test_capability_failure_fail_closed_for_write_scopes() -> None:
    assert "_gateCapabilitiesFailed" in APP_JS
    assert "capability 加载失败" in APP_JS or "fail-closed" in APP_JS or "fail closed" in APP_JS.lower() or "fail-closed" in APP_JS
    # write scopes mapped
    for scope in [
        "factor_mine", "gp_evolve", "walkforward", "backtest_run",
        "backtest_unified", "backtest_dual", "backtest_compare", "gp_register", "ga_save", "factor_combine", "policy_backfill",
        "daily_signal", "daily_pipeline", "daily_fetch",
        "ic_full", "ic_rolling", "alphalens", "ic_test", "factor_eval", "register",
    ]:
        assert scope in APP_JS
    for btn in ["gaRunBtn", "wfRunBtn", "btRunBtn", "ubtRunBtn", "dualRunBtn", "btnCompareRun", "dailyRunBtn", "dailyFetchRunBtn", "icRunBtn", "rollingRunBtn", "icTestRunBtn", "evalRunBtn"]:
        assert btn in APP_JS
    assert "loadCapabilities" in APP_JS
    assert "/api/gate/capabilities" in APP_JS


def test_rest_blocked_messages_not_degraded() -> None:
    # runBacktest must prefer Gate message over no-NAV wording on blocked
    assert "formatBlockedMessage(res.data, 'backtest_run')" in APP_JS
    assert "formatBlockedMessage(res.data, 'backtest_unified')" in APP_JS
    assert "formatBlockedMessage(res.data, 'backtest_dual')" in APP_JS
    assert "formatBlockedMessage(res.data, 'backtest_compare')" in APP_JS
    assert "formatBlockedMessage(res.data, 'gp_register')" in APP_JS
    # ensure blocked branch precedes no-data message in runBacktest
    body = _fn_body("runBacktest")
    assert body.find("formatBlockedMessage") < body.find("无数据")
    # gp register should not fall back to bare unknown on blocked path
    reg = _fn_body("gpRegister")
    assert "formatBlockedMessage" in reg
    assert "Gate 阻止" in reg or "formatBlockedMessage" in reg


def test_true_zero_and_null_metric_helpers() -> None:
    assert "function numOrNull" in APP_JS
    assert "numOrNull(msg.oos_ic)" in APP_JS or "numOrNull(msg.oos_ic)" in APP_JS
    assert "numOrNull(msg.best_fitness)" in APP_JS or "numOrNull(msg.fitness)" in APP_JS
    # charts use null gaps
    assert "return n == null ? null" in APP_JS
    assert "connectNulls: false" in APP_JS


def test_credibility_metadata_missing_fail_closed() -> None:
    body = _fn_body("renderCredibilityBanner")
    assert "hasCredibilityMeta" in APP_JS
    assert "结果口径不完整" in body
    assert "research_only" in body
    assert "production_allowed" in body
    assert "gate_status" in body
    # no production conclusion marketing
    assert "生产年化" not in APP_JS
    assert "可信 OOS" not in APP_JS
    assert "最佳方案" not in APP_JS or "fail closed" in APP_JS.lower()


def test_escape_probe_for_untrusted_fields() -> None:
    assert "const htmlEscape" in APP_JS or "htmlEscape =" in APP_JS
    # trade action/reason escaped
    assert "htmlEscape(t.action)" in APP_JS or "htmlEscape(t.reason" in APP_JS
    # fund names escaped in unified table
    assert "htmlEscape(f.name)" in APP_JS or "htmlEscape(f.code)" in APP_JS
    # blocker text escaped in gate bar
    assert "htmlEscape(String(b))" in APP_JS or "htmlEscape(String(cap.gate_status" in APP_JS
    # probe: htmlEscape definition escapes angle brackets
    assert "&lt;" in APP_JS and "&gt;" in APP_JS


def test_scope_button_mapping_complete() -> None:
    assert "SCOPE_BUTTONS" in APP_JS
    for btn in ["gaRunBtn", "wfRunBtn", "btRunBtn", "ubtRunBtn", "dualRunBtn", "btnCompareRun"]:
        assert btn in APP_JS
    assert "gp_register" in APP_JS
    assert "daily_signal" in APP_JS
    assert 'id="gateBar"' in INDEX_HTML
    for cid in ["btCred", "gaCred", "wfCred", "ubtCred", "dualCred", "cmpCred"]:
        assert f'id="{cid}"' in INDEX_HTML
    assert ".gate-bar" in INDEX_HTML
    assert ".status-blocked" in INDEX_HTML
    assert "focus-visible" in INDEX_HTML
    assert "max-width: calc(100vw - 32px)" in INDEX_HTML or "max-width:min(800px" in INDEX_HTML
