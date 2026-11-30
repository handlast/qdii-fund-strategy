from __future__ import annotations

from copy import deepcopy

import pandas as pd

from core.report_signal_policy import (
    DEFAULT_CONFIG_PATH,
    build_etf_metrics,
    evaluate_signal_state,
    load_signal_policy,
)


def _market_history(*, hot: bool = False) -> tuple[list[dict], list[str]]:
    dates = pd.bdate_range(end="2026-11-27", periods=300)
    rows = []
    for index, day in enumerate(dates):
        turnover = 10.0 if index < 250 else 1.0
        pct = 1.5 if hot else 0.4
        rows.append(
            {
                "date": day.date().isoformat(),
                "pct_change_pct": pct,
                "turnover_pct": turnover,
            }
        )
    return rows, [day.date().isoformat() for day in dates]


def _state(*, sw_name: str = "电池", hot: bool = False) -> dict:
    history, trading_dates = _market_history(hot=hot)
    current = trading_dates[-5:]
    prior = trading_dates[-65:-5]
    counts = {day: 1 for day in prior}
    reports = [
        {
            "report_id": f"r-{index}",
            "published_at": current[index],
            "broker": broker,
            "title": f"验证研报{index}",
            "evidence_score": 4,
            "trend_direction": "改善",
            "hit_policy_signal": True,
            "risk_alert": False,
        }
        for index, broker in enumerate(("券商甲", "券商乙", "券商丙"))
    ]
    counts.update(
        {day: sum(row["published_at"] == day for row in reports) for day in current}
    )
    return {
        "as_of": "2026-11-27",
        "industry": {
            "sw_level": "l2",
            "sw_code": "801737.SI",
            "sw_name": sw_name,
            "sw_parent": "电力设备",
            "etf_code": "159755",
        },
        "policy": {
            "published_at": "2026-09-01",
            "valid_months": 6,
        },
        "reports": reports,
        "report_counts_by_date": counts,
        "report_audit_complete": True,
        "etf_history": history,
        "fund_risk": {
            "top_holdings": [],
            "holding_reports": [],
            "nav_comparison": [
                {
                    "date": day,
                    "actual_return_pct": 0.0,
                    "estimated_return_pct": 0.0,
                }
                for day in current
            ],
            "position_return_pct": 0.0,
        },
    }


def test_v1_config_keeps_execution_disabled() -> None:
    config = load_signal_policy(DEFAULT_CONFIG_PATH)

    assert config["research_only"] is True
    assert config["trade_execution"] is False
    assert config["confirmation"]["report_window_trading_days"] == 5
    assert config["confirmation"]["min_independent_brokers"] == 3
    assert config["confirmation"]["max_etf_return_pct"] == 12.0
    assert config["confirmation"]["max_turnover_percentile"] == 80.0
    assert config["overheat"]["baseline_window_trading_days"] == 60
    assert config["overheat"]["multiple"] == 2.0
    assert config["overheat"]["etf_return_threshold_pct"] == 15.0
    assert config["overheat"]["turnover_percentile_threshold"] == 90.0
    assert config["risk"]["nav_deviation_days"] == 5
    assert config["risk"]["daily_nav_error_pct"] == 1.5
    assert config["risk"]["cumulative_nav_error_pct"] == 3.0
    assert config["risk"]["stop_loss_pct"] == -20.0


def test_confirmation_requires_three_brokers_and_non_hot_etf() -> None:
    state = _state()

    result = evaluate_signal_state(state)

    assert result["status"] == "confirmed"
    assert result["confirmation"]["independent_qualifying_brokers"] == [
        "券商丙",
        "券商乙",
        "券商甲",
    ]
    assert result["confirmation"]["etf_10d_return_pct"] < 12.0
    assert result["confirmation"]["turnover_5d_percentile"] < 80.0
    assert result["trade_execution"] is False


def test_confirmation_fails_closed_when_risk_data_is_missing() -> None:
    state = _state()
    state["fund_risk"] = {}

    result = evaluate_signal_state(state)

    assert result["status"] == "insufficient_data"
    assert "risk_data_incomplete" in result["reason_codes"]


def test_overheat_takes_priority_over_waiting_confirmation() -> None:
    state = _state(hot=True)
    trading_dates = [row["date"] for row in state["etf_history"]]
    current = trading_dates[-5:]
    reports = []
    for index in range(12):
        reports.append(
            {
                "report_id": f"h-{index}",
                "published_at": current[index % len(current)],
                "broker": f"券商{index}",
                "title": f"情绪研报{index}",
                "evidence_score": 4,
                "trend_direction": "改善",
                "hit_policy_signal": True,
                "risk_alert": False,
            }
        )
    state["reports"] = reports
    state["report_counts_by_date"].update({day: 0 for day in current})
    for row in reports:
        state["report_counts_by_date"][row["published_at"]] += 1

    result = evaluate_signal_state(state)

    assert result["status"] == "overheated"
    assert result["action"] == "暂停定投 / 分批卖出"
    assert result["overheat"]["count_multiple"] >= 2.0
    assert result["overheat"]["etf_hot"] is True


def test_industry_risk_reports_trigger_immediate_alert() -> None:
    state = _state()
    first = [row["date"] for row in state["etf_history"]][-5]
    risk_rows = []
    for index in range(2):
        risk_rows.append(
            {
                "report_id": f"risk-{index}",
                "published_at": first,
                "broker": f"风险券商{index}",
                "title": f"风险提示{index}",
                "evidence_score": 4,
                "trend_direction": "恶化",
                "hit_policy_signal": False,
                "risk_alert": True,
            }
        )
    state["reports"] = risk_rows
    for day in state["report_counts_by_date"]:
        if day >= first:
            state["report_counts_by_date"][day] = 0
    state["report_counts_by_date"][first] = 2

    result = evaluate_signal_state(state)

    assert result["status"] == "risk_alert"
    assert result["risk"]["checks"]["industry_single_day_risk_reports"] is True
    assert result["risk"]["industry_risk_trigger_dates"] == [first]
    assert result["trade_execution"] is False


def test_nav_deviation_requires_five_trading_days() -> None:
    state = _state()
    trading_dates = [row["date"] for row in state["etf_history"]][-5:]
    state["fund_risk"] = {
        "nav_comparison": [
            {
                "date": day,
                "actual_return_pct": 2.0,
                "estimated_return_pct": 0.0,
            }
            for day in trading_dates
        ]
    }

    result = evaluate_signal_state(state)

    assert result["status"] == "risk_alert"
    assert result["risk"]["checks"]["nav_deviation"] is True
    assert len(result["risk"]["nav_daily_errors_pct"]) == 5


def test_policy_expiry_without_confirmation_is_risk() -> None:
    state = _state()
    state["policy"]["published_at"] = "2026-03-01"
    state["policy"]["valid_months"] = 3

    result = evaluate_signal_state(state)

    assert result["status"] == "risk_alert"
    assert result["risk"]["checks"]["policy_expired_without_confirmation"] is True


def test_future_report_is_excluded_before_scoring() -> None:
    state = _state()
    future = deepcopy(state["reports"][0])
    future["report_id"] = "future"
    future["published_at"] = "2026-11-30"
    future["broker"] = "未来券商"
    state["reports"].append(future)

    result = evaluate_signal_state(state)

    assert result["future_rows_excluded"] == 1
    assert "未来券商" not in result["confirmation"]["independent_qualifying_brokers"]


def test_etf_metrics_use_ten_daily_returns_and_one_year_turnover_percentile() -> None:
    rows, _ = _market_history()

    metrics = build_etf_metrics(rows, as_of="2026-11-27")

    expected_return = ((1.004**10) - 1) * 100
    assert abs(metrics["return_pct"] - expected_return) < 1e-9
    assert metrics["turnover_avg_pct"] == 1.0
    assert metrics["turnover_percentile"] < 80.0
