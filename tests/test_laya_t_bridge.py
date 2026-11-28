from __future__ import annotations

import pandas as pd
import pytest

from core.trading.position import Position
from core.trading.signal import generate_t_signal, laya_action_to_t_score
from scripts.research_laya_t_bridge import build_laya_t_plan, run_laya_t_bridge


def _row(
    signal_date: str,
    action: str,
    probabilities: dict[str, float],
    *,
    fund_code: str = "TEST",
    filtered_action: str | None = None,
) -> dict[str, object]:
    return {
        "id": f"{fund_code}:{signal_date}",
        "date": signal_date,
        "fund_code": fund_code,
        "baseline_action": action,
        "filtered_action": filtered_action or action,
        "model_truncated": False,
        "answers": {
            "action": {
                "choice": action,
                "probabilities": probabilities,
            }
        },
    }


def _report(rows: list[dict[str, object]]) -> dict[str, object]:
    return {
        "schema": "laya-research-v1",
        "mode": "t-signals",
        "rows": rows,
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
    }


def test_laya_action_mapping_fails_closed_on_uncertainty() -> None:
    assert laya_action_to_t_score("buy", 0.10) == 0.0
    assert laya_action_to_t_score("sell", 0.10) == 100.0
    assert laya_action_to_t_score("hold", 0.10) == 50.0
    assert laya_action_to_t_score("buy", 0.80, max_uncertainty=0.55) == 50.0
    with pytest.raises(ValueError, match="in \\[0, 1\\]"):
        laya_action_to_t_score("buy", 1.01)


def test_base_position_only_blocks_repeated_low_score_buy() -> None:
    position = Position(
        code="TEST",
        name="TEST",
        shares=200.0,
        cost_basis=1.0,
        current_nav=1.0,
        max_nav=1.0,
    )

    signal = generate_t_signal(
        position=position,
        nav=1.0,
        nav_change_pct=0.0,
        t_score=0.0,
        date="2026-07-02",
        code="TEST",
        portfolio_value=1000.0,
        base_position_only=True,
    )

    assert signal.action == "hold"
    assert "已有底仓" in signal.reason


def test_build_laya_t_plan_keeps_fund_dates_and_gates_uncertainty() -> None:
    report = _report(
        [
            _row("2026-07-01", "buy", {"buy": 0.80, "sell": 0.10, "hold": 0.10}),
            _row("2026-07-02", "sell", {"buy": 0.10, "sell": 0.80, "hold": 0.10}),
            _row("2026-07-03", "buy", {"buy": 0.34, "sell": 0.33, "hold": 0.33}),
        ]
    )

    plan = build_laya_t_plan(
        report,
        base_buy_pct=0.20,
        sell_pct=0.35,
        max_uncertainty=0.55,
    )

    assert plan["fund_codes"] == ["TEST"]
    assert plan["scores"]["TEST"] == {
        "2026-07-01": 0.0,
        "2026-07-02": 100.0,
        "2026-07-03": 50.0,
    }
    assert plan["decisions"][0]["buy_pct"] == 0.20
    assert plan["decisions"][1]["sell_pct"] == 0.35
    assert plan["decisions"][2]["effective_action"] == "hold"


def test_baseline_action_source_bypasses_laya_filter() -> None:
    report = _report(
        [
            _row(
                "2026-07-01",
                "buy",
                {"buy": 0.80, "sell": 0.10, "hold": 0.10},
                filtered_action="hold",
            )
        ]
    )

    filtered = build_laya_t_plan(report)
    baseline = build_laya_t_plan(report, action_source="baseline")

    assert filtered["decisions"][0]["effective_action"] == "hold"
    assert baseline["decisions"][0]["effective_action"] == "buy"
    assert baseline["policy"]["action_source"] == "baseline"


def test_bridge_buys_one_base_position_and_sells_configured_fraction() -> None:
    report = _report(
        [
            _row("2026-07-01", "buy", {"buy": 0.80, "sell": 0.10, "hold": 0.10}),
            _row("2026-07-02", "buy", {"buy": 0.80, "sell": 0.10, "hold": 0.10}),
            _row("2026-07-03", "sell", {"buy": 0.10, "sell": 0.80, "hold": 0.10}),
        ]
    )
    nav_data = {
        "TEST": pd.DataFrame(
            {
                "date": pd.to_datetime(
                    [
                        "2026-07-01",
                        "2026-07-02",
                        "2026-07-03",
                        "2026-07-04",
                        "2026-07-05",
                    ]
                ),
                "nav": [1.0, 1.0, 1.0, 1.0, 1.0],
            }
        )
    }

    result = run_laya_t_bridge(
        report,
        initial_cash=1000.0,
        base_buy_pct=0.20,
        sell_pct=0.30,
        start="2026-07-01",
        end="2026-07-05",
        cost_bps=0.0,
        redeem_cost_bps=0.0,
        nav_data=nav_data,
    )

    trades = result["trades"]
    assert [(trade["date"], trade["action"]) for trade in trades] == [
        ("2026-07-02", "buy"),
        ("2026-07-04", "sell"),
    ]
    assert trades[0]["amount"] == 200.0
    assert abs(trades[1]["shares"] - 60.0) < 1e-9
    assert result["policy"]["base_position_only"] is True
    assert result["summary"]["total_return"] == 0.0
    assert result["summary"]["max_drawdown"] == 0.0
    assert result["summary"]["average_exposure"] is not None
    assert result["production_allowed"] is False
    assert result["gate_unlock"] is False
