#!/usr/bin/env python3
"""Run the research-only pure unit-NAV indicator T chain (v1-v4.2).

The default path performs one bounded Eastmoney transport round through the
repository NAV harvester.  Raw bodies and the transport manifest stay below
``D:\\tmp``; only standardized unit NAV, indicators, signals, results, and
hashes are written below the selected strategy's research directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.candidate_t_strategy import (  # noqa: E402
    BudgetPolicy,
    CANDIDATE_STRATEGY_ID,
    CANDIDATE_V2_STRATEGY_ID,
    CANDIDATE_V3_STRATEGY_ID,
    CANDIDATE_V4_STRATEGY_ID,
    CANDIDATE_V41_STRATEGY_ID,
    CANDIDATE_V42_STRATEGY_ID,
    generate_candidate_v2_signals,
    generate_candidate_v3_signals,
    generate_candidate_v4_signals,
    generate_candidate_v41_signals,
    generate_candidate_v42_signals,
)
from core.pure_indicator import (  # noqa: E402
    CORE_INDICATORS,
    RISK_INDICATORS,
    UNAVAILABLE_INDICATORS,
    compute_pure_indicators,
    execute_accumulate_next_real_nav,
    buy_and_hold_portfolio,
    cash_portfolio,
    execute_next_real_nav,
    generate_signals,
    normalize_unit_nav,
    summarize_nav_quality,
    summarize_periods,
)


DEFAULT_CODES = ("121002", "162201")
PERFORMANCE_PERIODS = {
    "diagnostic": (None, "2015-12-31"),
    "validation": ("2016-01-01", "2020-12-31"),
    "holdout": ("2021-01-01", None),
}
COST_SCENARIOS = {
    "zero_cost": (0.0, 0.0),
    "base_cost": (20.0, 50.0),
    "stress_cost": (40.0, 100.0),
}
LEDGER_COLUMNS = [
    "signal_date",
    "action",
    "signal_score",
    "execution_date",
    "execution_nav",
    "status",
    "pnl",
    "shares",
    "fee",
    "trade_fraction",
]
HARVESTER = ROOT / ".agents" / "skills" / "nav-source-harvester" / "scripts" / "batch_fetch.py"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_json(path: Path, value: Any) -> str:
    data = (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    path.write_bytes(data)
    return _sha256_bytes(data)


def _manifest(run_id: str, codes: list[str]) -> dict[str, Any]:
    return {
        "run_id": f"{run_id}_transport",
        "scope": "discovery_only",
        "return_basis_requested": "unit_nav_unadjusted_research_only",
        "max_targets": 50,
        "targets": [
            {
                "target_id": f"{code}:eastmoney_unit_nav",
                "fund_code": code,
                "share_class": "UNKNOWN",
                "source_kind": "vendor_public_interface",
                "source_id": "eastmoney_pingzhongdata_javascript",
                "url": f"https://fund.eastmoney.com/pingzhongdata/{code}.js",
                "allowed_hosts": ["fund.eastmoney.com"],
                "requested_fields": ["date", "unit_nav"],
                "interface_parser": {
                    "format": "javascript_assignments",
                    "fund_code_assignment": "fS_code",
                    "array_field_map": {
                        "Data_netWorthTrend": {
                            "nav_field": "unit_nav",
                            "date_field": "x",
                            "value_field": "y",
                        }
                    },
                },
            }
            for code in sorted(codes)
        ],
    }


def _run_transport_round(codes: list[str], temp_root: Path, run_id: str) -> tuple[Path, dict[str, Any]]:
    temp_root.mkdir(parents=True, exist_ok=False)
    manifest_path = temp_root / "target_manifest.json"
    manifest = _manifest(run_id, codes)
    _write_json(manifest_path, manifest)
    fetch_root = temp_root / "fetch"
    command = [
        sys.executable,
        str(HARVESTER),
        str(manifest_path),
        "--output-root",
        str(fetch_root),
        "--max-targets",
        "50",
        "--retries",
        "2",
        "--timeout",
        "45",
        "--retry-delay",
        "1",
    ]
    completed = subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True)
    summary = json.loads(completed.stdout.strip().splitlines()[-1])
    return fetch_root, summary


def _observations_to_nav(fetch_root: Path, code: str) -> tuple[pd.DataFrame, dict[str, Any]]:
    records = json.loads((fetch_root / "fetch_records.json").read_text(encoding="utf-8"))
    record = next((item for item in records if item.get("fund_code") == code), None)
    if record is None:
        raise ValueError(f"transport round has no target {code}")
    if record.get("interface_observation_status") != "INTERFACE_EXPLICIT_OBSERVED":
        raise ValueError(f"{code}: unit NAV observations not explicit: {record.get('interface_observation_status')}")
    observations = []
    for line in (fetch_root / "interface_observations.jsonl").read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        if item.get("fund_code") == code and item.get("nav_field") == "unit_nav":
            observations.append({"date": item.get("date"), "unit_nav": item.get("value")})
    frame = normalize_unit_nav(pd.DataFrame(observations), context=f"transport:{code}")
    if frame.empty:
        raise ValueError(f"{code}: empty unit NAV observations")
    source = {
        "source_id": record.get("source_id"),
        "source_kind": record.get("source_kind"),
        "selected_url": record.get("selected_url"),
        "final_host": record.get("final_host"),
        "body_sha256": record.get("body_sha256"),
        "interface_response_sha256": record.get("interface_response_sha256"),
        "interface_response_hash_status": record.get("interface_response_hash_status"),
        "interface_observation_status": record.get("interface_observation_status"),
        "interface_date_start": record.get("interface_date_start"),
        "interface_date_end": record.get("interface_date_end"),
        "observation_count": len(frame),
        "latest_unit_nav_date": frame["date"].iloc[-1].strftime("%Y-%m-%d"),
        "latest_unit_nav": float(frame["unit_nav"].iloc[-1]),
    }
    return frame, source


def _load_input_nav(input_dir: Path, code: str) -> tuple[pd.DataFrame, dict[str, Any]]:
    path = input_dir / f"{code}.csv"
    if not path.is_file():
        raise FileNotFoundError(path)
    raw = pd.read_csv(path)
    if "unit_nav" not in raw.columns:
        if "nav" in raw.columns and not {"acc_nav", "adjusted_nav"}.intersection(raw.columns):
            raw = raw.rename(columns={"nav": "unit_nav"})
        else:
            raise ValueError(f"{path}: explicit unit_nav column is required")
    frame = normalize_unit_nav(raw, context=f"input:{code}")
    data_hash = _sha256_bytes(path.read_bytes())
    return frame, {"source_id": "explicit_local_input", "input_path": str(path), "input_sha256": data_hash, "latest_unit_nav_date": frame["date"].iloc[-1].strftime("%Y-%m-%d"), "latest_unit_nav": float(frame["unit_nav"].iloc[-1])}


def _write_frame(frame: pd.DataFrame, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = frame.to_csv(index=False, date_format="%Y-%m-%d").encode("utf-8")
    path.write_bytes(data)
    return _sha256_bytes(data)


def _load_code_list(path: Path) -> list[str]:
    """Read a reproducible aggregation cohort from JSON or one code per line."""

    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        raise ValueError(f"aggregation code file is empty: {path}")
    try:
        value: Any = json.loads(raw)
    except json.JSONDecodeError:
        value = [line.strip() for line in raw.splitlines() if line.strip()]
    if isinstance(value, dict):
        value = value.get("fund_codes")
    if not isinstance(value, list) or not all(str(item).strip() for item in value):
        raise ValueError(f"aggregation code file must contain a code list: {path}")
    return [str(item).zfill(6) for item in value]


def _cash_history(dates: pd.Series, initial_cash: float) -> pd.DataFrame:
    return pd.DataFrame({
        "date": pd.to_datetime(dates).dt.strftime("%Y-%m-%d"),
        "portfolio_value": float(initial_cash),
    })


def _portfolio_value_series(history: pd.DataFrame) -> pd.Series:
    """Return one portfolio history in a compact, mergeable form."""

    dates = pd.to_datetime(history["date"], errors="coerce").dt.normalize()
    if dates.isna().any():
        raise ValueError("portfolio history contains an invalid date")
    index = pd.DatetimeIndex(dates)
    if index.has_duplicates:
        raise ValueError("portfolio history contains duplicate dates")
    values = pd.to_numeric(history["portfolio_value"], errors="raise").to_numpy(dtype=float)
    return pd.Series(values, index=index, name="portfolio_value").sort_index()


def select_stable_cohort(
    nav_dates_by_code: Mapping[str, Iterable[object]],
    *,
    minimum_date_coverage: float = 0.95,
) -> dict[str, Any]:
    """Select the latest real-NAV date observed by a minimum fund fraction.

    The returned cohort contains only funds that actually observed the selected
    date.  This deliberately does not fill missing NAV values.  It is used to
    keep a stale tail in a small number of source files from collapsing the
    equal-weight evaluation window for the entire research universe.
    """

    if not 0.0 < minimum_date_coverage <= 1.0:
        raise ValueError("minimum_date_coverage must be in (0, 1]")
    normalized: dict[str, set[pd.Timestamp]] = {}
    for raw_code, raw_dates in nav_dates_by_code.items():
        code = str(raw_code).zfill(6)
        dates = pd.to_datetime(list(raw_dates), errors="raise").normalize()
        date_set = set(pd.DatetimeIndex(dates))
        if not date_set:
            raise ValueError(f"{code}: NAV date set is empty")
        if code in normalized:
            raise ValueError(f"duplicate fund code: {code}")
        normalized[code] = date_set
    if not normalized:
        raise ValueError("at least one fund date set is required")

    coverage_counts: dict[pd.Timestamp, int] = {}
    for dates in normalized.values():
        for date in dates:
            coverage_counts[date] = coverage_counts.get(date, 0) + 1
    fund_count = len(normalized)
    eligible_dates = [
        date
        for date, count in coverage_counts.items()
        if count / fund_count >= minimum_date_coverage
    ]
    if not eligible_dates:
        raise ValueError("no real NAV date meets minimum_date_coverage")
    selected_date = max(eligible_dates)
    selected_codes = sorted(
        code for code, dates in normalized.items() if selected_date in dates
    )
    common_dates: set[pd.Timestamp] | None = None
    for code in selected_codes:
        dates = normalized[code]
        common_dates = dates if common_dates is None else common_dates.intersection(dates)
    return {
        "minimum_date_coverage": float(minimum_date_coverage),
        "selected_date": selected_date.strftime("%Y-%m-%d"),
        "observed_fund_count": int(coverage_counts[selected_date]),
        "observed_fund_fraction": float(coverage_counts[selected_date] / fund_count),
        "total_fund_count": fund_count,
        "fund_codes": selected_codes,
        "excluded_fund_codes": sorted(set(normalized) - set(selected_codes)),
        "strict_common_real_nav_date_count": int(len(common_dates or set())),
        "strict_common_start": (
            min(common_dates).strftime("%Y-%m-%d") if common_dates else None
        ),
        "strict_common_end": (
            max(common_dates).strftime("%Y-%m-%d") if common_dates else None
        ),
    }


def _merge_equal_weight_series(
    current: pd.Series | None,
    fund_history: pd.Series,
) -> pd.Series:
    """Add one fund while retaining only the dates common to all funds."""

    fund_history = fund_history.sort_index()
    if current is None:
        return fund_history.copy()
    common_dates = current.index.intersection(fund_history.index).sort_values()
    return current.reindex(common_dates).add(fund_history.reindex(common_dates)).rename("portfolio_value")


def _series_to_portfolio(series: pd.Series | None) -> pd.DataFrame:
    if series is None:
        return pd.DataFrame(columns=["date", "portfolio_value"])
    series = series.sort_index()
    return pd.DataFrame({
        "date": series.index.strftime("%Y-%m-%d"),
        "portfolio_value": series.to_numpy(dtype=float),
    })


def _equal_weight_benchmark_from_files(
    output_dir: Path,
    codes: list[str],
    common_dates: pd.DatetimeIndex | None,
    *,
    initial_cash: float,
) -> pd.Series:
    """Build the benchmark in a second disk-backed pass over unit-NAV files."""

    if common_dates is None:
        raise ValueError("equal-weight benchmark requires at least one fund")
    common_dates = common_dates.sort_values()
    if common_dates.empty:
        return pd.Series(dtype=float, name="portfolio_value")
    per_fund_cash = float(initial_cash) / len(codes)
    values = pd.Series(0.0, index=common_dates, name="portfolio_value")
    for code in codes:
        nav = normalize_unit_nav(pd.read_csv(output_dir / code / "unit_nav.csv"))
        lookup = nav.set_index("date")["unit_nav"]
        first_price = float(lookup.loc[common_dates[0]])
        fund_values = per_fund_cash * lookup.reindex(common_dates).to_numpy(dtype=float) / first_price
        values = values.add(pd.Series(fund_values, index=common_dates), fill_value=0.0)
    return values


def _equal_weight_metrics(
    history: pd.DataFrame,
    *,
    initial_cash: float,
    fund_count: int,
    trade_count: int,
    sell_trade_count: int,
    wins: float,
) -> dict[str, Any]:
    """Calculate equal-weight metrics without retaining individual results."""

    if history.empty:
        raise ValueError("equal-weight replay has no common real NAV dates")
    report = summarize_periods(history, [], {"all": (None, None)})["all"]
    metrics = dict(report["metrics"] or {})
    metrics.pop("period_start_value", None)
    metrics["initial_cash"] = float(initial_cash)
    metrics["portfolio_start_value"] = float(history["portfolio_value"].iloc[0])
    metrics["trade_count"] = int(trade_count)
    metrics["sell_trade_count"] = int(sell_trade_count)
    metrics["win_rate"] = float(wins / sell_trade_count) if sell_trade_count else None
    metrics["common_real_nav_date_count"] = int(len(history))
    metrics["per_fund_initial_cash"] = float(initial_cash) / fund_count
    return metrics


def _streamed_period_performance(
    history: pd.DataFrame,
    ledger_paths: list[Path],
    periods: dict[str, tuple[str | None, str | None]],
) -> dict[str, dict[str, Any]]:
    """Summarize periods by reading one ledger at a time after replay."""

    reports = summarize_periods(history, [], periods)
    counters = {
        name: {"trade_count": 0, "sell_trade_count": 0, "wins": 0}
        for name in periods
    }
    for ledger_path in ledger_paths:
        ledger = pd.read_csv(
            ledger_path,
            usecols=["status", "action", "execution_date", "pnl"],
        )
        if ledger.empty:
            continue
        execution_dates = pd.to_datetime(ledger["execution_date"], errors="coerce").dt.normalize()
        executed = ledger["status"].eq("executed") & execution_dates.notna()
        pnl = pd.to_numeric(ledger["pnl"], errors="coerce")
        for name, (start, end) in periods.items():
            period = reports[name]
            if period["status"] != "observed":
                continue
            lower = pd.Timestamp(start).normalize() if start is not None else pd.Timestamp(period["observed_start"])
            upper = pd.Timestamp(end).normalize() if end is not None else pd.Timestamp(period["observed_end"])
            in_period = executed & (execution_dates >= lower) & (execution_dates <= upper)
            sells = in_period & ledger["action"].eq("sell")
            counters[name]["trade_count"] += int(in_period.sum())
            counters[name]["sell_trade_count"] += int(sells.sum())
            counters[name]["wins"] += int((sells & (pnl > 0)).sum())

    for name, period in reports.items():
        if period["status"] != "observed":
            continue
        metrics = period["metrics"]
        counts = counters[name]
        metrics["trade_count"] = counts["trade_count"]
        metrics["sell_trade_count"] = counts["sell_trade_count"]
        metrics["win_rate"] = (
            float(counts["wins"] / counts["sell_trade_count"])
            if counts["sell_trade_count"]
            else None
        )
    return reports


def _equal_weight_benchmark(nav_by_code: dict[str, pd.DataFrame], *, initial_cash: float) -> pd.DataFrame:
    """Build equal-weight buy-and-hold values on common observed NAV dates."""

    if not nav_by_code:
        raise ValueError("equal-weight benchmark requires at least one fund")
    common_dates = None
    normalized: dict[str, pd.DataFrame] = {}
    for code, frame in sorted(nav_by_code.items()):
        nav = normalize_unit_nav(frame)
        normalized[code] = nav
        dates = set(nav["date"])
        common_dates = dates if common_dates is None else common_dates.intersection(dates)
    dates = pd.Series(sorted(common_dates or []), name="date")
    if dates.empty:
        return pd.DataFrame(columns=["date", "portfolio_value"])
    per_fund_cash = initial_cash / len(normalized)
    values = {"date": dates.dt.strftime("%Y-%m-%d")}
    for code, nav in normalized.items():
        lookup = nav.set_index("date")["unit_nav"]
        first = float(lookup.loc[dates.iloc[0]])
        values[code] = per_fund_cash * lookup.reindex(dates).to_numpy(dtype=float) / first
    out = pd.DataFrame(values)
    out["portfolio_value"] = out[sorted(normalized)].sum(axis=1)
    return out[["date", *sorted(normalized), "portfolio_value"]]


def _performance_report(
    history: pd.DataFrame,
    trades: list[dict[str, Any]],
    nav: pd.DataFrame,
    *,
    initial_cash: float,
) -> dict[str, Any]:
    """Return strategy and fixed baselines for every frozen period."""

    return {
        "strategy": summarize_periods(history, trades, PERFORMANCE_PERIODS),
        "buy_and_hold": summarize_periods(
            buy_and_hold_portfolio(nav, initial_cash=initial_cash),
            [],
            PERFORMANCE_PERIODS,
        ),
        "cash": summarize_periods(
            cash_portfolio(nav, initial_cash=initial_cash),
            [],
            PERFORMANCE_PERIODS,
        ),
    }


def run_pipeline(
    codes: list[str],
    *,
    output_root: Path,
    run_id: str,
    input_dir: Path | None = None,
    fetch_root: Path | None = None,
    temp_root: Path | None = None,
    initial_cash: float = 100_000.0,
    strategy: str = "v1",
    budget_policy: BudgetPolicy | None = None,
    aggregation_codes: list[str] | None = None,
    aggregation_policy: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if strategy not in {"v1", "v2", "v3", "v4", "v4.1", "v4.2"}:
        raise ValueError("strategy must be 'v1', 'v2', 'v3', 'v4', 'v4.1', or 'v4.2'")
    if strategy in {"v1", "v3", "v4", "v4.1", "v4.2"} and budget_policy is not None:
        raise ValueError("budget_policy is only supported by strategy='v2'")
    codes = sorted({str(code).zfill(6) for code in codes})
    if not codes:
        raise ValueError("at least one fund code is required")
    aggregation_codes = (
        codes
        if aggregation_codes is None
        else sorted({str(code).zfill(6) for code in aggregation_codes})
    )
    if not aggregation_codes:
        raise ValueError("aggregation_codes must contain at least one fund code")
    unknown_aggregation_codes = set(aggregation_codes) - set(codes)
    if unknown_aggregation_codes:
        raise ValueError(
            "aggregation_codes contain codes outside codes: "
            f"{sorted(unknown_aggregation_codes)}"
        )
    aggregation_code_set = set(aggregation_codes)
    aggregation_policy = dict(aggregation_policy or {})
    if input_dir is not None and fetch_root is not None:
        raise ValueError("input_dir and fetch_root are mutually exclusive")
    if fetch_root is not None and temp_root is not None:
        raise ValueError("fetch_root and temp_root are mutually exclusive")
    output_dir = output_root / run_id
    output_dir.mkdir(parents=True, exist_ok=False)
    harvest_root = None
    transport_summary = None
    if input_dir is None and fetch_root is None:
        base_tmp = temp_root or Path(r"D:\tmp")
        harvest_root, transport_summary = _run_transport_round(codes, base_tmp / run_id, run_id)
    elif fetch_root is not None:
        harvest_root = fetch_root

    funds_manifest: dict[str, Any] = {}
    equal_weight_histories: dict[str, pd.Series | None] = {
        scenario: None for scenario in COST_SCENARIOS
    }
    strict_common_nav_dates: pd.DatetimeIndex | None = None
    aggregation_common_nav_dates: pd.DatetimeIndex | None = None
    aggregation_scale = len(codes) / len(aggregation_codes)
    equal_weight_trade_totals = {
        scenario: {"trade_count": 0, "sell_trade_count": 0, "wins": 0.0}
        for scenario in COST_SCENARIOS
    }
    signal_rule: dict[str, Any] | None = None
    for code in codes:
        nav, source = (_observations_to_nav(harvest_root, code) if harvest_root else _load_input_nav(input_dir, code))
        fund_nav_dates = pd.DatetimeIndex(nav["date"])
        strict_common_nav_dates = (
            fund_nav_dates
            if strict_common_nav_dates is None
            else strict_common_nav_dates.intersection(fund_nav_dates).sort_values()
        )
        if code in aggregation_code_set:
            aggregation_common_nav_dates = (
                fund_nav_dates
                if aggregation_common_nav_dates is None
                else aggregation_common_nav_dates.intersection(fund_nav_dates).sort_values()
            )
        quality = summarize_nav_quality(nav)
        indicators = compute_pure_indicators(nav)
        if strategy == "v1":
            signals = generate_signals(indicators)
        elif strategy == "v2":
            signals = generate_candidate_v2_signals(
                indicators,
                budget_policy=budget_policy,
            )
        elif strategy == "v3":
            signals = generate_candidate_v3_signals(indicators)
        elif strategy == "v4":
            signals = generate_candidate_v4_signals(indicators)
        elif strategy == "v4.1":
            signals = generate_candidate_v41_signals(indicators)
        else:
            signals = generate_candidate_v42_signals(indicators)
        if signal_rule is None:
            signal_rule = signals.attrs.get(
                "strategy_rule",
                {
                    "strategy_id": (
                        CANDIDATE_V2_STRATEGY_ID
                        if strategy == "v2"
                        else CANDIDATE_V3_STRATEGY_ID
                        if strategy == "v3"
                        else CANDIDATE_V4_STRATEGY_ID
                        if strategy == "v4"
                        else CANDIDATE_V41_STRATEGY_ID
                        if strategy == "v4.1"
                        else CANDIDATE_V42_STRATEGY_ID
                        if strategy == "v4.2"
                        else CANDIDATE_STRATEGY_ID
                    )
                },
            )
        fund_dir = output_dir / code
        nav_hash = _write_frame(nav, fund_dir / "unit_nav.csv")
        indicator_hash = _write_frame(indicators, fund_dir / "indicators.csv")
        signal_hash = _write_frame(signals, fund_dir / "signals.csv")
        scenario_results: dict[str, Any] = {}
        fund_performance: dict[str, Any] = {}
        fund_initial_cash = initial_cash / len(codes)
        for scenario, (buy_bps, sell_bps) in COST_SCENARIOS.items():
            executor = execute_accumulate_next_real_nav if strategy == "v3" else execute_next_real_nav
            result = executor(nav, signals, initial_cash=fund_initial_cash, buy_cost_bps=buy_bps, sell_cost_bps=sell_bps)
            ledger = pd.DataFrame(result["ledger"], columns=LEDGER_COLUMNS)
            ledger_hash = _write_frame(ledger, fund_dir / f"{scenario}_ledger.csv")
            portfolio_hash = _write_frame(result["portfolio"], fund_dir / f"{scenario}_portfolio.csv")
            scenario_results[scenario] = {"metrics": result["metrics"], "assumptions": result["assumptions"], "ledger_sha256": ledger_hash, "portfolio_sha256": portfolio_hash}
            fund_performance[scenario] = _performance_report(
                result["portfolio"],
                result["ledger"],
                nav,
                initial_cash=fund_initial_cash,
            )
            if code in aggregation_code_set:
                # Individual replay keeps its original per-universe cash
                # allocation.  Rescale only the selected cohort's streamed
                # aggregate so its initial value remains ``initial_cash``.
                aggregate_history = _portfolio_value_series(result["portfolio"]) * aggregation_scale
                equal_weight_histories[scenario] = _merge_equal_weight_series(
                    equal_weight_histories[scenario],
                    aggregate_history,
                )
                metrics = result["metrics"]
                sell_trade_count = int(metrics.get("sell_trade_count", 0))
                equal_weight_trade_totals[scenario]["trade_count"] += int(metrics.get("trade_count", 0))
                equal_weight_trade_totals[scenario]["sell_trade_count"] += sell_trade_count
                equal_weight_trade_totals[scenario]["wins"] += float(metrics.get("win_rate") or 0.0) * sell_trade_count

        funds_manifest[code] = {
            "quality": quality.as_dict(),
            "source": source,
            "sha256": {"unit_nav": nav_hash, "indicators": indicator_hash, "signals": signal_hash},
            "indicator_non_null_counts": {name: int(indicators[name].notna().sum()) for name in CORE_INDICATORS + RISK_INDICATORS},
            "scenario_results": scenario_results,
            "performance": fund_performance,
            "risk_indicators_diagnostic_only": True,
        }

    equal_weight_scenarios: dict[str, dict[str, Any]] = {}
    equal_weight_benchmark_series = _equal_weight_benchmark_from_files(
        output_dir,
        aggregation_codes,
        aggregation_common_nav_dates,
        initial_cash=initial_cash,
    )
    equal_weight_benchmark = _series_to_portfolio(equal_weight_benchmark_series)
    equal_weight_cash = _cash_history(equal_weight_benchmark["date"], initial_cash)
    equal_weight_benchmarks = {
        "buy_and_hold": {
            "definition": "buy at the first common real NAV date and hold without further T trades",
            "portfolio_sha256": _write_frame(
                equal_weight_benchmark,
                output_dir / "equal_weight_buy_and_hold_portfolio.csv",
            ),
            "performance": summarize_periods(equal_weight_benchmark, [], PERFORMANCE_PERIODS),
        },
        "cash": {
            "definition": "hold cash throughout the common real NAV dates without any position",
            "portfolio_sha256": _write_frame(
                equal_weight_cash,
                output_dir / "equal_weight_cash_portfolio.csv",
            ),
            "performance": summarize_periods(equal_weight_cash, [], PERFORMANCE_PERIODS),
        },
    }
    equal_weight_performance: dict[str, Any] = {}
    for scenario in COST_SCENARIOS:
        equal_weight_portfolio = _series_to_portfolio(equal_weight_histories[scenario])
        totals = equal_weight_trade_totals[scenario]
        equal_weight_metrics = _equal_weight_metrics(
            equal_weight_portfolio,
            initial_cash=initial_cash,
            fund_count=len(aggregation_codes),
            trade_count=totals["trade_count"],
            sell_trade_count=totals["sell_trade_count"],
            wins=totals["wins"],
        )
        portfolio_hash = _write_frame(equal_weight_portfolio, output_dir / f"equal_weight_{scenario}_portfolio.csv")
        equal_weight_scenarios[scenario] = {
            "metrics": equal_weight_metrics,
            "assumptions": {"equal_weight": True, "common_real_nav_dates_only": True},
            "portfolio_sha256": portfolio_hash,
        }
        ledger_paths = [output_dir / code / f"{scenario}_ledger.csv" for code in aggregation_codes]
        equal_weight_performance[scenario] = {
            "strategy": _streamed_period_performance(equal_weight_portfolio, ledger_paths, PERFORMANCE_PERIODS),
            "buy_and_hold": equal_weight_benchmarks["buy_and_hold"]["performance"],
            "cash": equal_weight_benchmarks["cash"]["performance"],
        }
    equal_weight = equal_weight_scenarios["base_cost"]
    aggregation_codes_hash = _sha256_bytes(",".join(aggregation_codes).encode("utf-8"))
    strict_common_date_count = (
        int(len(strict_common_nav_dates)) if strict_common_nav_dates is not None else 0
    )
    aggregation_common_date_count = (
        int(len(aggregation_common_nav_dates))
        if aggregation_common_nav_dates is not None
        else 0
    )
    aggregation = {
        "mode": (
            "all_funds_strict_intersection"
            if aggregation_codes == codes
            else "explicit_stable_cohort"
        ),
        "total_fund_count": len(codes),
        "fund_count": len(aggregation_codes),
        "coverage_fraction": float(len(aggregation_codes) / len(codes)),
        "fund_codes_sha256": aggregation_codes_hash,
        "excluded_fund_count": len(codes) - len(aggregation_codes),
        "excluded_fund_codes": sorted(set(codes) - set(aggregation_codes)),
        "policy": aggregation_policy,
        "strict_all_funds_common_real_nav_date_count": strict_common_date_count,
        "common_real_nav_date_count": aggregation_common_date_count,
    }
    manifest = {
        "schema": f"pure_indicator_t_{strategy}/1",
        "chain_id": (
            CANDIDATE_V2_STRATEGY_ID
            if strategy == "v2"
            else CANDIDATE_V3_STRATEGY_ID
            if strategy == "v3"
            else CANDIDATE_V4_STRATEGY_ID
            if strategy == "v4"
            else CANDIDATE_V41_STRATEGY_ID
            if strategy == "v4.1"
            else CANDIDATE_V42_STRATEGY_ID
            if strategy == "v4.2"
            else CANDIDATE_STRATEGY_ID
        ),
        "run_id": run_id,
        "fund_codes": codes,
        "initial_cash": initial_cash,
        "input_columns": ["date", "unit_nav"],
        "forbidden_input_columns": ["acc_nav", "adjusted_nav"],
        "indicator_set": {"core": list(CORE_INDICATORS), "risk_diagnostic_only": list(RISK_INDICATORS), "unavailable": UNAVAILABLE_INDICATORS},
        "warmup_observations": 252,
        "signal_rule": signal_rule or {"strategy_id": CANDIDATE_STRATEGY_ID},
        "execution_rule": "t_close_signal_then_first_real_nav_strictly_later",
        "cost_scenarios_bps": {scenario: {"buy": buy, "sell": sell} for scenario, (buy, sell) in COST_SCENARIOS.items()},
        "replay_mode": "per_fund_streaming_aggregate",
        "aggregation": aggregation,
        "equal_weight_portfolio_columns": ["date", "portfolio_value"],
        "funds": funds_manifest,
        "performance_periods": {
            name: {"start": start, "end": end}
            for name, (start, end) in PERFORMANCE_PERIODS.items()
        },
        "equal_weight_scenarios": equal_weight_scenarios,
        "equal_weight_base_cost": equal_weight,
        "equal_weight_benchmarks": equal_weight_benchmarks,
        "equal_weight_performance": equal_weight_performance,
        "transport_root": str(harvest_root) if harvest_root else None,
        "transport_summary": transport_summary,
        "research_only": True,
        "gate_unlock": False,
        "optimization_allowed": False,
        "shadow_allowed": False,
        "production_allowed": False,
        "data_historical_nav_modified": False,
        "factor_cache_modified": False,
    }
    manifest_hash = _write_json(output_dir / "run_manifest.json", manifest)
    manifest["run_manifest_sha256"] = manifest_hash
    _write_json(output_dir / "run_manifest.with_hash.json", manifest)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codes", nargs="+", default=list(DEFAULT_CODES))
    parser.add_argument("--output-root", type=Path, default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--input-dir", type=Path, help="explicit unit-NAV CSV directory; skips network harvest")
    parser.add_argument("--fetch-root", type=Path, help="completed immutable harvester fetch directory; skips network harvest")
    parser.add_argument("--temp-root", type=Path, default=Path(r"D:\tmp"))
    parser.add_argument("--initial-cash", type=float, default=100_000.0)
    parser.add_argument("--strategy", choices=("v1", "v2", "v3", "v4", "v4.1", "v4.2"), default="v1")
    parser.add_argument(
        "--aggregation-codes-file",
        type=Path,
        help="optional JSON/list file selecting the equal-weight aggregation cohort",
    )
    parser.add_argument("--budget", action="store_true", help="v2 only: scale buy budget down when volatility exceeds target")
    parser.add_argument("--budget-min-fraction", type=float, default=0.05)
    parser.add_argument("--budget-target-volatility", type=float, default=0.08)
    args = parser.parse_args()
    output_root = args.output_root or ROOT / "data" / "research" / f"pure_indicator_t_{args.strategy}"
    budget_policy = (
        BudgetPolicy(
            min_buy_fraction=args.budget_min_fraction,
            target_annualized_volatility=args.budget_target_volatility,
        )
        if args.budget
        else None
    )
    run_id = args.run_id or datetime.now(timezone.utc).strftime("run_%Y%m%dT%H%M%SZ")
    manifest = run_pipeline(
        args.codes,
        output_root=output_root,
        run_id=run_id,
        input_dir=args.input_dir,
        fetch_root=args.fetch_root,
        temp_root=None if args.input_dir is not None or args.fetch_root is not None else args.temp_root,
        initial_cash=args.initial_cash,
        strategy=args.strategy,
        budget_policy=budget_policy,
        aggregation_codes=(
            _load_code_list(args.aggregation_codes_file)
            if args.aggregation_codes_file is not None
            else None
        ),
    )
    print(json.dumps({"run_id": manifest["run_id"], "output_root": str(output_root / run_id), "fund_codes": manifest["fund_codes"], "strategy": args.strategy, "budget": bool(budget_policy), "research_only": True, "gate_unlock": False}, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
