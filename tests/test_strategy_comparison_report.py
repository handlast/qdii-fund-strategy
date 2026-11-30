from __future__ import annotations

from types import SimpleNamespace

import pandas as pd

from core.trading import engine as trading_engine
from scripts import strategy_comparison_report as report
from scripts import research_factor_t_bridge as bridge


def _row(
    *,
    strategy: str,
    total_return: float,
    score: float,
    action: str,
    holdout: bool = False,
) -> dict[str, object]:
    return {
        "fold_id": "oos_01" if not holdout else "holdout",
        "holdout": holdout,
        "code": "000001",
        "strategy": strategy,
        "cost_scenario": "base",
        "metrics": {
            "total_return": total_return,
            "annualized_return": total_return,
            "sharpe": total_return,
            "max_drawdown": -0.01,
            "mean_exposure": 1.0,
            "turnover": 0.1,
            "trade_count": 1,
            "total_cost": 2.0,
        },
        "daily": [
            {
                "date": "2024-01-02",
                "factor_scores": {"000001": score},
                "diagnostics": {"signal_date": "2024-01-01"},
                "trades": [
                    {
                        "date": "2024-01-02",
                        "code": "000001",
                        "action": action,
                        "amount": 10.0,
                        "shares": 1.0,
                        "nav": 1.0,
                        "cost": 2.0,
                        "reason": "test",
                    }
                ],
            }
        ],
    }


def test_oos_comparison_distinguishes_signal_trade_and_result() -> None:
    rows = [
        _row(strategy="factor_t", total_return=0.10, score=20.0, action="buy"),
        _row(strategy="momentum_120d_t", total_return=0.08, score=50.0, action="sell"),
    ]
    indexed = report._comparison_index(rows)
    compared = report._compare_scope(
        indexed,
        code="000001",
        left_strategy="factor_t",
        right_strategy="momentum_120d_t",
        holdout=False,
    )

    assert compared["n_windows"] == 1
    assert compared["distinct_result_windows"] == 1
    assert compared["distinct_trade_path_windows"] == 1
    assert compared["distinct_signal_path_windows"] == 1
    assert compared["evidence"][0]["left_locator"] == "/comparisons/0"
    assert compared["evidence"][0]["right_locator"] == "/comparisons/1"


def test_identical_rows_are_not_reported_as_different() -> None:
    rows = [
        _row(strategy="factor_t", total_return=0.10, score=20.0, action="buy"),
        _row(strategy="momentum_120d_t", total_return=0.10, score=20.0, action="buy"),
    ]
    indexed = report._comparison_index(rows)
    compared = report._compare_scope(
        indexed,
        code="000001",
        left_strategy="factor_t",
        right_strategy="momentum_120d_t",
        holdout=False,
    )

    assert compared["distinct_result_windows"] == 0
    assert compared["distinct_trade_path_windows"] == 0
    assert compared["distinct_signal_path_windows"] == 0


def test_report_hash_is_stable_for_same_content() -> None:
    payload = {
        "artifact_type": "RESEARCH_ONLY_STRATEGY_COMPARISON",
        "status": "RESEARCH_DIFFERENCE_OBSERVED",
        "funds": ["000001", "000002"],
    }
    first = report.canonical_json_sha256(payload)
    second = report.canonical_json_sha256(dict(payload))
    assert first == second


def test_compact_daily_artifact_keeps_hash_when_payload_is_omitted() -> None:
    day = SimpleNamespace(
        date="2024-01-02",
        portfolio_value=100.0,
        cash=100.0,
        daily_return=0.0,
        factor_scores={},
        trades=[],
        diagnostics={},
    )
    retained, retained_hash = bridge._daily_artifact([day], retain=True)
    omitted, omitted_hash = bridge._daily_artifact([day], retain=False)

    assert retained
    assert omitted == []
    assert retained_hash == omitted_hash


def test_trading_nav_resolution_is_cached_for_same_frame(monkeypatch) -> None:
    frame = pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=3, freq="D"),
            "unit_nav": [1.0, 0.99, 1.01],
            "adjusted_nav": [1.0, 1.01, 1.02],
        }
    )
    frame.attrs.update(
        {
            "return_nav_selection": {"return_basis": "unit_nav_unadjusted_research_only"},
            "source_metadata": {
                "source_id": "synthetic-provider",
                "source_version": "fixture-v1",
            },
            "gate_snapshot": {
                "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
                "gate_unlock": False,
                "production_allowed": False,
            },
        }
    )
    original = trading_engine.resolve_nav_basis
    calls = 0

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(trading_engine, "resolve_nav_basis", counted)
    first = trading_engine._resolve_return_and_execution_nav(frame, "SYN001")
    second = trading_engine._resolve_return_and_execution_nav(frame, "SYN001")

    assert calls == 2
    assert first[0].equals(second[0])
    assert first[1].equals(second[1])
    assert first[2] == second[2]
    assert first[3] == second[3]
