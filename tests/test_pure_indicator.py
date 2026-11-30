from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from core.pure_indicator import (
    CORE_INDICATORS,
    RISK_INDICATORS,
    buy_and_hold_portfolio,
    cash_portfolio,
    compute_pure_indicators,
    equal_weight_summary,
    execute_accumulate_next_real_nav,
    execute_next_real_nav,
    generate_signals,
    normalize_unit_nav,
    summarize_nav_quality,
    summarize_periods,
)
from core.candidate_t_strategy import (
    BudgetPolicy,
    CANDIDATE_V2_STRATEGY_ID,
    CANDIDATE_V3_STRATEGY_ID,
    CANDIDATE_V4_STRATEGY_ID,
    CANDIDATE_V41_STRATEGY_ID,
    CANDIDATE_V42_STRATEGY_ID,
)
from scripts.pure_indicator_t import run_pipeline, select_stable_cohort


def nav(values: list[float], start: str = "2020-01-01") -> pd.DataFrame:
    return pd.DataFrame({"date": pd.date_range(start, periods=len(values), freq="D"), "unit_nav": values})


def test_formula_outputs_have_expected_boundaries() -> None:
    values = np.linspace(1.0, 2.0, 320)
    indicators = compute_pure_indicators(nav(values))
    assert indicators["ema_12"].notna().sum() == 309
    assert indicators["ema_26"].notna().sum() == 295
    assert indicators["roc_12"].notna().sum() == 308
    assert indicators["bollinger_z_20"].notna().sum() == 301
    assert indicators["volatility_60"].notna().sum() == 260
    assert indicators["rsi_14"].iloc[-1] > 99
    assert set(CORE_INDICATORS).issubset(indicators.columns)
    assert set(RISK_INDICATORS).issubset(indicators.columns)


def test_rsi_and_bollinger_are_explainable() -> None:
    values = [1.0] * 20 + list(np.linspace(1.0, 2.0, 30)) + list(np.linspace(2.0, 1.5, 30))
    indicators = compute_pure_indicators(nav(values))
    assert 0 <= indicators["rsi_14"].dropna().iloc[-1] <= 100
    assert indicators["bollinger_width_20"].dropna().ge(0).all()


def test_missing_handling_rejects_duplicates_and_forbidden_bases() -> None:
    duplicate = pd.DataFrame({"date": ["2024-01-01", "2024-01-01"], "unit_nav": [1, 1.1]})
    with pytest.raises(ValueError, match="duplicate"):
        normalize_unit_nav(duplicate)
    with pytest.raises(ValueError, match="forbidden"):
        normalize_unit_nav(pd.DataFrame({"date": ["2024-01-01"], "unit_nav": [1], "acc_nav": [1]}))


def test_weekends_and_internal_gaps_are_preserved() -> None:
    frame = pd.DataFrame({"date": ["2024-01-05", "2024-01-08", "2024-03-20"], "unit_nav": [1, 1.1, 1.2]})
    normalized = normalize_unit_nav(frame)
    assert normalized["date"].dt.strftime("%Y-%m-%d").tolist() == ["2024-01-05", "2024-01-08", "2024-03-20"]
    quality = summarize_nav_quality(normalized)
    assert quality.internal_gap_count == 1
    assert quality.full_history_quality == "blocked_internal_gap"


def test_stable_cohort_uses_real_date_coverage_without_filling() -> None:
    dates = pd.date_range("2025-01-01", periods=5, freq="D")
    selected = select_stable_cohort(
        {
            "000001": dates,
            "000002": dates.delete(3),
            "000003": dates,
            "000004": dates[:-1],
        },
        minimum_date_coverage=0.75,
    )

    assert selected["selected_date"] == "2025-01-05"
    assert selected["fund_codes"] == ["000001", "000002", "000003"]
    assert selected["observed_fund_count"] == 3
    assert selected["strict_common_real_nav_date_count"] == 4
    assert selected["excluded_fund_codes"] == ["000004"]


def test_leading_gap_is_excluded_but_remains_blocked() -> None:
    frame = pd.DataFrame({"date": ["2024-01-01", "2024-02-17"] + list(pd.date_range("2024-02-18", periods=260, freq="D").strftime("%Y-%m-%d")), "unit_nav": np.linspace(1, 2, 262)})
    quality = summarize_nav_quality(frame)
    assert quality.leading_gap_days == 47
    assert quality.excluded_leading_gap is True
    assert quality.usable_start == "2024-02-17"
    assert quality.full_history_quality == "blocked_leading_gap"
    indicators = compute_pure_indicators(frame)
    assert pd.isna(indicators.loc[0, "ema_12"])
    assert indicators["baseline_ready"].any()


def test_efi_adx_jdx_boundary_is_explicitly_unavailable() -> None:
    indicators = compute_pure_indicators(nav(list(np.linspace(1, 2, 300))))
    assert "efi" not in indicators.columns
    assert "adx" not in indicators.columns
    assert indicators.attrs["unavailable_indicators"]["efi"].startswith("unavailable")
    assert indicators.attrs["unavailable_indicators"]["adx"].startswith("unavailable")


def test_future_nav_cannot_change_prior_indicator_or_signal() -> None:
    base = nav(list(np.linspace(1, 2, 320)))
    changed = base.copy()
    changed.loc[300:, "unit_nav"] = np.linspace(8, 1, len(changed.loc[300:]))
    left_indicators = compute_pure_indicators(base)
    right_indicators = compute_pure_indicators(changed)
    left = generate_signals(left_indicators)
    right = generate_signals(right_indicators)
    cols = ["rsi_14", "macd", "ema_12", "roc_12", "signal_score", "action"]
    pd.testing.assert_frame_equal(left_indicators.loc[:299, cols[:4]], right_indicators.loc[:299, cols[:4]])
    pd.testing.assert_frame_equal(left.loc[:299, cols[4:]], right.loc[:299, cols[4:]])


def test_execution_is_strictly_next_real_nav_and_never_same_day() -> None:
    prices = nav([1.0, 1.2, 1.1])
    signals = pd.DataFrame({"date": prices["date"], "unit_nav": prices["unit_nav"], "action": ["buy", "sell", "hold"], "signal_score": [3, -3, 0]})
    result = execute_next_real_nav(prices, signals, initial_cash=1000, trade_fraction=1.0)
    executed = [trade for trade in result["ledger"] if trade["status"] == "executed"]
    assert [(trade["signal_date"], trade["execution_date"]) for trade in executed] == [("2020-01-01", "2020-01-02"), ("2020-01-02", "2020-01-03")]
    assert all(pd.Timestamp(t["execution_date"]) > pd.Timestamp(t["signal_date"]) for t in executed)


def test_execution_history_accumulates_sparse_trade_deltas() -> None:
    prices = nav([1.0, 1.2, 1.1])
    signals = pd.DataFrame(
        {
            "date": prices["date"][:2],
            "action": ["buy", "sell"],
            "signal_score": [3, -3],
        }
    )

    result = execute_next_real_nav(
        prices,
        signals,
        initial_cash=1_000.0,
        trade_fraction=0.5,
    )
    shares = 500.0 / 1.2
    expected_cash = 500.0 + shares * 1.1

    assert result["portfolio"]["shares"].tolist() == pytest.approx([0.0, shares, 0.0])
    assert result["portfolio"]["cash"].tolist() == pytest.approx(
        [1_000.0, 500.0, expected_cash]
    )
    assert result["portfolio"]["portfolio_value"].tolist() == pytest.approx(
        [1_000.0, 1_000.0, expected_cash]
    )


def test_execution_does_not_fill_missing_nav() -> None:
    prices = pd.DataFrame({"date": ["2020-01-01", "2020-01-05"], "unit_nav": [1.0, 1.2]})
    signals = pd.DataFrame({"date": ["2020-01-01"], "action": ["buy"], "signal_score": [3]})
    result = execute_next_real_nav(prices, signals, initial_cash=1000, trade_fraction=1.0)
    assert result["ledger"][0]["execution_date"] == "2020-01-05"
    assert len(result["portfolio"]) == 2


def test_execution_keeps_only_one_pending_signal() -> None:
    prices = pd.DataFrame({
        "date": pd.to_datetime(["2020-01-01", "2020-01-05", "2020-01-10"]),
        "unit_nav": [1.0, 1.2, 1.1],
    })
    signals = pd.DataFrame({
        "date": pd.to_datetime(["2020-01-01", "2020-01-02"]),
        "action": ["buy", "sell"],
        "signal_score": [3, -3],
    })
    result = execute_next_real_nav(prices, signals, initial_cash=1000, trade_fraction=1.0)
    assert [trade["status"] for trade in result["ledger"]] == [
        "executed",
        "skipped_pending_signal",
    ]


def test_accumulation_executor_rebuys_and_disables_sells() -> None:
    prices = nav([10.0, 8.0, 6.0, 5.0])
    signals = pd.DataFrame({
        "date": prices["date"][:3],
        "action": ["buy", "buy", "sell"],
        "signal_score": [1, 1, 0],
        "trade_fraction": [0.5, 0.5, 0.5],
    })

    result = execute_accumulate_next_real_nav(prices, signals, initial_cash=1000.0)

    assert [trade["status"] for trade in result["ledger"]] == [
        "executed",
        "executed",
        "skipped_sell_disabled",
    ]
    assert result["metrics"]["trade_count"] == 2
    assert result["metrics"]["sell_trade_count"] == 0
    assert result["portfolio"]["cash"].iloc[-1] == pytest.approx(250.0)
    assert result["portfolio"]["shares"].iloc[-1] == pytest.approx(500.0 / 8.0 + 250.0 / 6.0)
    assert all(
        pd.Timestamp(trade["execution_date"]) > pd.Timestamp(trade["signal_date"])
        for trade in result["ledger"]
    )
    assert result["assumptions"]["sell_actions_disabled"] is True


def test_higher_cost_scenario_cannot_beat_zero_cost_on_same_signals() -> None:
    prices = nav([1.0, 1.1, 1.2, 1.3])
    signals = pd.DataFrame({
        "date": pd.to_datetime(["2020-01-01", "2020-01-02"]),
        "action": ["buy", "sell"],
        "signal_score": [3, -3],
    })
    zero = execute_next_real_nav(prices, signals, initial_cash=1000, trade_fraction=1.0)
    stress = execute_next_real_nav(
        prices,
        signals,
        initial_cash=1000,
        buy_cost_bps=40,
        sell_cost_bps=100,
        trade_fraction=1.0,
    )
    assert stress["metrics"]["final_value"] <= zero["metrics"]["final_value"]


def test_periods_and_baselines_use_observed_rows_only() -> None:
    prices = nav([1.0, 1.1, 1.2, 1.3], start="2015-12-30")
    periods = {
        "diagnostic": (None, "2015-12-31"),
        "validation": ("2016-01-01", "2016-01-01"),
    }
    strategy = execute_next_real_nav(
        prices,
        pd.DataFrame({"date": prices["date"], "action": "hold", "signal_score": 0}),
        initial_cash=1000,
    )
    report = summarize_periods(strategy["portfolio"], strategy["ledger"], periods)
    assert report["diagnostic"]["observed_start"] == "2015-12-30"
    assert report["diagnostic"]["observed_end"] == "2015-12-31"
    assert report["validation"]["observed_start"] == "2016-01-01"
    assert report["validation"]["metrics"]["total_return"] == 0.0
    assert buy_and_hold_portfolio(prices, initial_cash=1000)["portfolio_value"].iloc[-1] == 1300
    assert cash_portfolio(prices, initial_cash=1000)["portfolio_value"].iloc[-1] == 1000


def test_equal_weight_uses_common_real_dates_and_aggregates_trade_counts() -> None:
    prices = nav([1.0, 1.1, 1.2])
    signals = pd.DataFrame({"date": prices["date"], "action": ["buy", "sell", "hold"], "signal_score": [3, -3, 0]})
    one = execute_next_real_nav(prices, signals, initial_cash=500)
    two = execute_next_real_nav(prices, signals, initial_cash=500)
    combined = equal_weight_summary({"a": one, "b": two}, initial_cash=1000)
    assert combined["metrics"]["initial_cash"] == 1000
    assert combined["metrics"]["trade_count"] == 4
    assert combined["metrics"]["common_real_nav_date_count"] == 3


def test_phase_one_cli_artifact_contract_is_reproducible(tmp_path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    dates = pd.date_range("2020-01-01", periods=320, freq="D")
    for code, scale in [("121002", 1.0), ("162201", 1.2)]:
        pd.DataFrame({"date": dates, "unit_nav": np.linspace(scale, scale * 1.5, len(dates))}).to_csv(input_dir / f"{code}.csv", index=False)
    manifest = run_pipeline(["121002", "162201"], output_root=output_dir, run_id="fixture", input_dir=input_dir)
    assert manifest["fund_codes"] == ["121002", "162201"]
    assert manifest["research_only"] is True
    assert manifest["gate_unlock"] is False
    assert manifest["funds"]["121002"]["source"]["input_sha256"]
    assert (output_dir / "fixture" / "equal_weight_base_cost_portfolio.csv").is_file()
    assert (output_dir / "fixture" / "equal_weight_zero_cost_portfolio.csv").is_file()
    assert (output_dir / "fixture" / "equal_weight_buy_and_hold_portfolio.csv").is_file()
    assert (output_dir / "fixture" / "equal_weight_cash_portfolio.csv").is_file()
    assert set(manifest["equal_weight_scenarios"]) == {"zero_cost", "base_cost", "stress_cost"}
    assert set(manifest["equal_weight_benchmarks"]) == {"buy_and_hold", "cash"}
    assert set(manifest["equal_weight_performance"]["base_cost"]) == {"strategy", "buy_and_hold", "cash"}
    assert set(manifest["performance_periods"]) == {"diagnostic", "validation", "holdout"}


def test_pipeline_keeps_all_fund_results_when_aggregating_a_stable_cohort(tmp_path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    dates = pd.date_range("2020-01-01", periods=320, freq="D")
    for code, scale in [("121002", 1.0), ("162201", 1.2)]:
        pd.DataFrame(
            {"date": dates, "unit_nav": np.linspace(scale, scale * 1.5, len(dates))}
        ).to_csv(input_dir / f"{code}.csv", index=False)

    manifest = run_pipeline(
        ["121002", "162201"],
        output_root=output_dir,
        run_id="stable_cohort",
        input_dir=input_dir,
        aggregation_codes=["121002"],
        aggregation_policy={"minimum_date_coverage": 0.95},
    )

    assert manifest["fund_codes"] == ["121002", "162201"]
    assert set(manifest["funds"]) == {"121002", "162201"}
    assert manifest["aggregation"]["fund_count"] == 1
    assert manifest["aggregation"]["excluded_fund_codes"] == ["162201"]
    metrics = manifest["equal_weight_scenarios"]["base_cost"]["metrics"]
    assert metrics["initial_cash"] == 100_000.0
    assert metrics["per_fund_initial_cash"] == 100_000.0
    assert metrics["portfolio_start_value"] == pytest.approx(100_000.0)


def test_streaming_equal_weight_matches_legacy_summary(tmp_path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    for code, start, scale in [
        ("121002", "2020-01-01", 1.0),
        ("162201", "2020-01-05", 1.2),
    ]:
        dates = pd.date_range(start, periods=320, freq="D")
        pd.DataFrame({"date": dates, "unit_nav": np.linspace(scale, scale * 1.5, len(dates))}).to_csv(
            input_dir / f"{code}.csv", index=False
        )

    manifest = run_pipeline(
        ["121002", "162201"],
        output_root=output_dir,
        run_id="streaming_equivalence",
        input_dir=input_dir,
    )
    run_dir = output_dir / "streaming_equivalence"
    legacy_results = {}
    for code in manifest["fund_codes"]:
        legacy_results[code] = {
            "portfolio": pd.read_csv(run_dir / code / "base_cost_portfolio.csv"),
            "metrics": manifest["funds"][code]["scenario_results"]["base_cost"]["metrics"],
        }
    legacy = equal_weight_summary(legacy_results, initial_cash=100_000.0)
    streamed = pd.read_csv(run_dir / "equal_weight_base_cost_portfolio.csv")

    assert manifest["replay_mode"] == "per_fund_streaming_aggregate"
    assert list(streamed.columns) == ["date", "portfolio_value"]
    assert streamed["date"].tolist() == legacy["portfolio"]["date"].tolist()
    assert streamed["portfolio_value"].to_numpy() == pytest.approx(
        legacy["portfolio"]["portfolio_value"].to_numpy()
    )
    assert manifest["equal_weight_scenarios"]["base_cost"]["metrics"]["final_value"] == pytest.approx(
        legacy["metrics"]["final_value"]
    )


def test_v2_budget_pipeline_records_budget_rule_and_ledger_field(tmp_path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    dates = pd.date_range("2020-01-01", periods=320, freq="D")
    pd.DataFrame({"date": dates, "unit_nav": np.linspace(1.0, 1.5, len(dates))}).to_csv(
        input_dir / "121002.csv", index=False
    )
    manifest = run_pipeline(
        ["121002"],
        output_root=output_dir,
        run_id="v2_budget",
        input_dir=input_dir,
        strategy="v2",
        budget_policy=BudgetPolicy(),
    )
    assert manifest["chain_id"] == CANDIDATE_V2_STRATEGY_ID
    assert manifest["signal_rule"]["budget_policy"]["research_only"] is True
    signals = pd.read_csv(output_dir / "v2_budget" / "121002" / "signals.csv")
    assert signals["trade_fraction"].between(0.05, 0.25).all()


def test_v3_pipeline_records_accumulation_rule_and_no_sell(tmp_path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    values = np.concatenate([np.linspace(1.0, 2.0, 260), np.linspace(2.0, 1.5, 60)])
    dates = pd.date_range("2020-01-01", periods=len(values), freq="D")
    pd.DataFrame({"date": dates, "unit_nav": values}).to_csv(
        input_dir / "121002.csv", index=False
    )

    manifest = run_pipeline(
        ["121002"],
        output_root=output_dir,
        run_id="v3_accumulation",
        input_dir=input_dir,
        strategy="v3",
    )

    assert manifest["chain_id"] == CANDIDATE_V3_STRATEGY_ID
    assert manifest["signal_rule"]["sell_rule"] == "never sell"
    signals = pd.read_csv(output_dir / "v3_accumulation" / "121002" / "signals.csv")
    ledger = pd.read_csv(output_dir / "v3_accumulation" / "121002" / "base_cost_ledger.csv")
    assert not signals["action"].eq("sell").any()
    assert not ledger.loc[ledger["status"] == "executed", "action"].eq("sell").any()
    assert (ledger["status"] == "executed").sum() >= 2
    assert manifest["funds"]["121002"]["scenario_results"]["base_cost"]["metrics"]["sell_trade_count"] == 0


def test_v4_pipeline_records_reversal_entry_and_exit_rule(tmp_path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    values = np.concatenate([np.linspace(1.0, 2.0, 260), np.linspace(2.0, 1.5, 60)])
    dates = pd.date_range("2020-01-01", periods=len(values), freq="D")
    pd.DataFrame({"date": dates, "unit_nav": values}).to_csv(
        input_dir / "121002.csv", index=False
    )

    manifest = run_pipeline(
        ["121002"],
        output_root=output_dir,
        run_id="v4_reversal",
        input_dir=input_dir,
        strategy="v4",
    )

    assert manifest["chain_id"] == CANDIDATE_V4_STRATEGY_ID
    assert manifest["signal_rule"]["entry"]["reversal_confirmation"]
    assert manifest["signal_rule"]["sell_rule"] == "sell full position on exit trigger"
    signals = pd.read_csv(output_dir / "v4_reversal" / "121002" / "signals.csv")
    assert {"reversal_up_confirmation", "reversal_down_confirmation"}.issubset(signals.columns)


def test_v41_pipeline_records_optimized_reversal_rule(tmp_path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    values = np.concatenate([np.linspace(1.0, 2.0, 260), np.linspace(2.0, 1.5, 60)])
    dates = pd.date_range("2020-01-01", periods=len(values), freq="D")
    pd.DataFrame({"date": dates, "unit_nav": values}).to_csv(
        input_dir / "121002.csv", index=False
    )

    manifest = run_pipeline(
        ["121002"],
        output_root=output_dir,
        run_id="v41_reversal",
        input_dir=input_dir,
        strategy="v4.1",
    )

    assert manifest["chain_id"] == CANDIDATE_V41_STRATEGY_ID
    assert manifest["signal_rule"]["buy_budget"] == "50% of remaining cash per trigger"
    assert manifest["signal_rule"]["exit"]["weakening_confirmation"]
    signals = pd.read_csv(output_dir / "v41_reversal" / "121002" / "signals.csv")
    assert {"macd_histogram", "histogram_improving", "histogram_weakening_two_days"}.issubset(
        signals.columns
    )


def test_v42_pipeline_records_confirmed_swing_rule(tmp_path) -> None:
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    input_dir.mkdir()
    values = np.concatenate([np.linspace(1.0, 2.0, 260), np.linspace(2.0, 1.5, 60)])
    dates = pd.date_range("2020-01-01", periods=len(values), freq="D")
    pd.DataFrame({"date": dates, "unit_nav": values}).to_csv(
        input_dir / "121002.csv", index=False
    )

    manifest = run_pipeline(
        ["121002"],
        output_root=output_dir,
        run_id="v42_confirmed_swing",
        input_dir=input_dir,
        strategy="v4.2",
    )

    assert manifest["chain_id"] == CANDIDATE_V42_STRATEGY_ID
    assert manifest["signal_rule"]["confirmation"]["confirmation_delay"] == (
        "three subsequent real NAV observations"
    )
    assert manifest["signal_rule"]["buy_budget"] == (
        "100% of remaining cash per confirmed valley"
    )
    signals = pd.read_csv(output_dir / "v42_confirmed_swing" / "121002" / "signals.csv")
    assert {"candidate_valley", "candidate_peak", "confirmed_valley", "confirmed_peak"}.issubset(
        signals.columns
    )


def test_pipeline_can_replay_completed_fetch_root_without_network(tmp_path) -> None:
    fetch_root = tmp_path / "fetch"
    output_dir = tmp_path / "output"
    fetch_root.mkdir()
    dates = pd.date_range("2020-01-01", periods=320, freq="D")
    observations = [
        {"fund_code": "121002", "nav_field": "unit_nav", "date": date.strftime("%Y-%m-%d"), "value": float(value)}
        for date, value in zip(dates, np.linspace(1.0, 1.5, len(dates)))
    ]
    (fetch_root / "fetch_records.json").write_text(
        json.dumps([{
            "fund_code": "121002",
            "interface_observation_status": "INTERFACE_EXPLICIT_OBSERVED",
            "source_id": "fixture_source",
            "source_kind": "vendor_public_interface",
            "selected_url": "https://example.invalid/121002.js",
            "final_host": "example.invalid",
            "body_sha256": "body-hash",
            "interface_response_sha256": "response-hash",
            "interface_response_hash_status": "VERIFIED",
            "interface_date_start": "2020-01-01",
            "interface_date_end": "2020-11-15",
        }]),
        encoding="utf-8",
    )
    (fetch_root / "interface_observations.jsonl").write_text(
        "\n".join(json.dumps(item) for item in observations) + "\n",
        encoding="utf-8",
    )
    manifest = run_pipeline(
        ["121002"],
        output_root=output_dir,
        run_id="fetch_replay",
        fetch_root=fetch_root,
    )
    assert manifest["transport_root"] == str(fetch_root)
    assert (output_dir / "fetch_replay" / "121002" / "unit_nav.csv").is_file()
