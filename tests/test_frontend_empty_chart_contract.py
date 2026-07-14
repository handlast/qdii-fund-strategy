"""Frontend empty-chart and gate-scope contract tests (source-level)."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_JS = (ROOT / "api" / "static" / "app.js").read_text(encoding="utf-8")
ELIG = (ROOT / "scripts" / "check_backtest_eligibility.py").read_text(encoding="utf-8")


def test_empty_chart_helpers_exist() -> None:
    for name in [
        "function seriesHasPlottableData",
        "function isEmptyChartOption",
        "function emptyChartOption",
        "function showEmptyChart",
        "function ensureTabEmptyCharts",
        "const TAB_EMPTY_CHARTS",
        "chartEmptyState",
    ]:
        assert name in APP_JS, name
    assert "暂无数据" in APP_JS
    # empty option keeps layout stable via echarts title, no axis noise
    assert "left: 'center'" in APP_JS or 'left: "center"' in APP_JS
    assert "top: 'middle'" in APP_JS or 'top: "middle"' in APP_JS


def test_update_chart_routes_empty_options() -> None:
    # updateChart must branch on isEmptyChartOption before setOption of real data
    start = APP_JS.find("function updateChart(id, option")
    assert start >= 0
    body = APP_JS[start : start + 600]
    assert "isEmptyChartOption" in body
    assert "emptyChartOption" in body
    assert "chartEmptyState[id] = true" in body
    assert "chartEmptyState[id] = false" in body


def test_tab_empty_chart_coverage_for_qa_pages() -> None:
    required = {
        "overview": ["chartIcTop", "chartIcDist"],
        "backtest": ["chartBtNav"],
        "ga": ["chart-ga-fitness", "chart-ga-weights", "chart-ga-oos"],
        "wf": ["chart-wf-equity2", "chart-wf-periods", "chart-wf-heatmap", "chart-wf-window-cmp"],
        "unified": ["chartUbtNav", "chartUbtExcess"],
        "ic": ["chart-ic-top", "chart-ic-dist", "chart-ic-test-result"],
        "daily": ["chart-daily-history"],
    }
    start = APP_JS.find("const TAB_EMPTY_CHARTS")
    assert start >= 0
    block = APP_JS[start : start + 1800]
    for tab, ids in required.items():
        assert f"{tab}:" in block or f"'{tab}'" in block or f'"{tab}"' in block
        for cid in ids:
            assert cid in block, cid


def test_early_return_paths_seed_empty_charts() -> None:
    # loaders must not leave blank chart containers on empty data
    assert "showEmptyChart('chartIcTop'" in APP_JS
    assert "showEmptyChart('chart-ga-fitness'" in APP_JS
    assert "ensureTabEmptyCharts('wf')" in APP_JS
    assert "showEmptyChart('chart-ic-top'" in APP_JS
    assert "showEmptyChart('chart-daily-history'" in APP_JS
    assert "ensureTabEmptyCharts('unified')" in APP_JS
    assert "ensureTabEmptyCharts('backtest')" in APP_JS


def test_formal_gate_scopes_not_expanded_in_frontend() -> None:
    # Frontend must keep core scopes locked mapping; IC/register scopes are restricted.
    assert "FORMAL_GATE_SCOPES = frozenset" in ELIG
    for scope in [
        "factor_mine",
        "gp_evolve",
        "walkforward",
        "ga_save",
        "gp_register",
        "factor_combine",
        "policy_backfill",
        "backtest_compare",
        "backtest_run",
        "backtest_unified",
        "backtest_dual",
        "daily_signal",
        "daily_pipeline",
        "daily_fetch",
        "ic_full",
        "ic_rolling",
        "alphalens",
        "ic_test",
        "factor_eval",
        "register",
    ]:
        assert f'"{scope}"' in ELIG or f"'{scope}'" in ELIG
    scope_block_start = APP_JS.find("const SCOPE_BUTTONS")
    scope_block = APP_JS[scope_block_start : scope_block_start + 1200]
    # Operational/misc buttons remain out of formal scope button map.
    for btn in ["btnBackfill"]:
        assert btn not in scope_block
    for btn in [
        "gaRunBtn", "wfRunBtn", "btRunBtn", "ubtRunBtn", "dualRunBtn", "btnCompareRun",
        "dailyFetchRunBtn", "icRunBtn", "icTestRunBtn", "rollingRunBtn", "evalRunBtn",
    ]:
        assert btn in scope_block
