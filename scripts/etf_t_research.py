#!/usr/bin/env python3
"""Research-only replay of the fixed v1-v4 T strategies on ETF closes.

This is a separate ETF entry point.  It accepts an explicit ``etf_close``
column, adapts it to the frozen strategy input contract at one boundary, and
publishes ETF-specific names in all artifacts.  It never treats ETF prices as
fund NAVs or as permission to trade.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.candidate_t_strategy import (  # noqa: E402
    CANDIDATE_STRATEGY_ID,
    CANDIDATE_V2_STRATEGY_ID,
    CANDIDATE_V3_STRATEGY_ID,
    CANDIDATE_V4_STRATEGY_ID,
    CANDIDATE_V5_STRATEGY_ID,
    generate_candidate_v2_signals,
    generate_candidate_v3_signals,
    generate_candidate_v4_signals,
    generate_candidate_v5_signals,
)
from core.pure_indicator import (  # noqa: E402
    buy_and_hold_portfolio,
    compute_pure_indicators,
    execute_accumulate_next_real_nav,
    execute_next_real_nav,
    generate_signals,
    summarize_periods,
)


ETF_UNIVERSE: dict[str, str] = {
    "510300": "沪深300ETF",
    "510500": "中证500ETF",
    "512100": "中证1000ETF",
    "159915": "创业板ETF",
    "510050": "上证50ETF",
}

ETF_SOURCE_SYMBOLS: dict[str, str] = {
    "510300": "sh510300",
    "510500": "sh510500",
    "512100": "sh512100",
    "159915": "sz159915",
    "510050": "sh510050",
}

# These are research assumptions, not a brokerage quotation.  The fixed core
# executor accepts one proportional bps drag, so commission and slippage are
# reported separately and their sum is passed as the effective execution drag.
ETF_COST_SCENARIOS: dict[str, dict[str, float]] = {
    "zero_cost": {
        "buy_broker_fee_bps": 0.0,
        "sell_broker_fee_bps": 0.0,
        "buy_slippage_bps": 0.0,
        "sell_slippage_bps": 0.0,
    },
    "base_cost": {
        "buy_broker_fee_bps": 2.0,
        "sell_broker_fee_bps": 2.0,
        "buy_slippage_bps": 3.0,
        "sell_slippage_bps": 3.0,
    },
    "stress_cost": {
        "buy_broker_fee_bps": 5.0,
        "sell_broker_fee_bps": 5.0,
        "buy_slippage_bps": 10.0,
        "sell_slippage_bps": 10.0,
    },
}

PERFORMANCE_PERIODS: dict[str, tuple[str | None, str | None]] = {
    "full": (None, None),
    "validation": ("2016-01-01", "2020-12-31"),
    "holdout": ("2021-01-01", None),
}

STRATEGY_IDS = {
    "v1": CANDIDATE_STRATEGY_ID,
    "v2": CANDIDATE_V2_STRATEGY_ID,
    "v3": CANDIDATE_V3_STRATEGY_ID,
    "v4": CANDIDATE_V4_STRATEGY_ID,
    "v5": CANDIDATE_V5_STRATEGY_ID,
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, value: Any) -> str:
    payload = (
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


def _write_frame(frame: pd.DataFrame, path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False, encoding="utf-8-sig")
    return _sha256(path)


def load_etf_close(path: Path, *, symbol: str | None = None) -> pd.DataFrame:
    """Load observed ETF closes without filling, resampling, or adjustment."""

    frame = pd.read_csv(path)
    required = {"date", "etf_close"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"{path}: missing required columns {sorted(missing)}")

    out = frame[["date", "etf_close"]].copy()
    out["date"] = pd.to_datetime(out["date"], errors="coerce").dt.normalize()
    out["etf_close"] = pd.to_numeric(out["etf_close"], errors="coerce")
    if out["date"].isna().any():
        raise ValueError(f"{path}: date contains null or unparseable values")
    values = out["etf_close"].to_numpy(dtype=float)
    if (~np.isfinite(values)).any() or (values <= 0).any():
        raise ValueError(f"{path}: etf_close must be finite and strictly positive")
    if out["date"].duplicated().any():
        duplicates = out.loc[out["date"].duplicated(keep=False), "date"]
        raise ValueError(
            f"{path}: duplicate dates: "
            f"{sorted(duplicates.dt.strftime('%Y-%m-%d').unique())[:5]}"
        )

    out = out.sort_values("date").reset_index(drop=True)
    out.attrs.update(
        {
            "instrument_type": "etf",
            "input_price_basis": "etf_close",
            "price_adjustment": "unadjusted_close",
            "distributions_included": False,
            "symbol": symbol or path.stem,
            "source_path": str(path),
            "source_sha256": _sha256(path),
            "research_only": True,
            "gate_unlock": False,
            "production_allowed": False,
        }
    )
    return out


def _strategy_frame(etf_close: pd.DataFrame) -> pd.DataFrame:
    """Adapt explicit etf_close data to the frozen strategy boundary."""

    out = etf_close[["date", "etf_close"]].rename(columns={"etf_close": "unit_nav"})
    out.attrs.update(etf_close.attrs)
    out.attrs.update(
        {
            "input_columns": ["date", "etf_close"],
            "adapted_strategy_column": "unit_nav",
            "nav_basis": "etf_close_adapter_for_fixed_strategy_only",
            "etf_close_is_not_fund_nav": True,
        }
    )
    return out


def _strategy_signals(indicators: pd.DataFrame, strategy: str) -> pd.DataFrame:
    if strategy == "v1":
        signals = generate_signals(indicators)
    elif strategy == "v2":
        signals = generate_candidate_v2_signals(indicators)
    elif strategy == "v3":
        signals = generate_candidate_v3_signals(indicators)
    elif strategy == "v4":
        signals = generate_candidate_v4_signals(indicators)
    elif strategy == "v5":
        signals = generate_candidate_v5_signals(indicators)
    else:
        raise ValueError("strategy must be one of: v1, v2, v3, v4, v5")

    strategy_rule = dict(
        signals.attrs.get("strategy_rule")
        or signals.attrs.get("signal_rule")
        or {}
    )
    strategy_rule["strategy_id"] = STRATEGY_IDS[strategy]
    signals.attrs["strategy_id"] = STRATEGY_IDS[strategy]
    signals.attrs["strategy_rule"] = strategy_rule
    return signals


def _public_frame(frame: pd.DataFrame, *, ledger: bool = False) -> pd.DataFrame:
    """Use ETF-specific price labels in persisted artifacts."""

    out = frame.copy()
    if "unit_nav" in out.columns:
        out = out.rename(columns={"unit_nav": "etf_close"})
    if ledger and "execution_nav" in out.columns:
        out = out.rename(columns={"execution_nav": "execution_etf_close"})
    return out


def _public_metadata(value: Any) -> Any:
    """Translate frozen core labels when persisting ETF-facing metadata."""

    if isinstance(value, str):
        return value.replace("unit_nav", "etf_close").replace(
            "real_nav", "observed_etf_close"
        )
    if isinstance(value, dict):
        return {key: _public_metadata(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_public_metadata(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_public_metadata(item) for item in value)
    return value


def _action_counts(signals: pd.DataFrame) -> dict[str, int]:
    actions = signals["action"].astype(str)
    return {
        "buy_signal_count": int((actions == "buy").sum()),
        "sell_signal_count": int((actions == "sell").sum()),
        "hold_signal_count": int((actions == "hold").sum()),
    }


def run_one(
    etf_close: pd.DataFrame,
    *,
    strategy: str,
    initial_cash: float = 100_000.0,
    buy_cost_bps: float = 0.0,
    sell_cost_bps: float = 0.0,
) -> dict[str, Any]:
    """Replay one fixed strategy on one observed ETF-close series."""

    prices = _strategy_frame(etf_close)
    indicators = compute_pure_indicators(prices)
    signals = _strategy_signals(indicators, strategy)
    executor = execute_accumulate_next_real_nav if strategy == "v3" else execute_next_real_nav
    result = executor(
        prices,
        signals,
        initial_cash=initial_cash,
        buy_cost_bps=buy_cost_bps,
        sell_cost_bps=sell_cost_bps,
    )
    return {
        "prices": prices,
        "indicators": indicators,
        "signals": signals,
        "result": result,
        "strategy_id": STRATEGY_IDS[strategy],
        "strategy_rule": signals.attrs["strategy_rule"],
    }


def _benchmark_report(prices: pd.DataFrame) -> dict[str, Any]:
    portfolio = buy_and_hold_portfolio(prices, initial_cash=100_000.0)
    return {
        "periods": summarize_periods(portfolio, [], PERFORMANCE_PERIODS),
        "portfolio": portfolio,
    }


def _source_report(etf_close: pd.DataFrame) -> dict[str, Any]:
    attrs = dict(etf_close.attrs)
    return {
        "symbol": attrs.get("symbol"),
        "source_symbol": ETF_SOURCE_SYMBOLS.get(str(attrs.get("symbol"))),
        "instrument_type": "etf",
        "price_basis": "etf_close",
        "price_adjustment": "unadjusted_close",
        "distributions_included": False,
        "source_path": attrs.get("source_path"),
        "source_sha256": attrs.get("source_sha256"),
        "row_count": int(len(etf_close)),
        "coverage_start": etf_close["date"].iloc[0].strftime("%Y-%m-%d"),
        "coverage_end": etf_close["date"].iloc[-1].strftime("%Y-%m-%d"),
    }


def _effective_costs(scenario: dict[str, float]) -> tuple[float, float]:
    return (
        scenario["buy_broker_fee_bps"] + scenario["buy_slippage_bps"],
        scenario["sell_broker_fee_bps"] + scenario["sell_slippage_bps"],
    )


def _cost_record(name: str) -> dict[str, Any]:
    scenario = dict(ETF_COST_SCENARIOS[name])
    buy_effective, sell_effective = _effective_costs(scenario)
    return {
        **scenario,
        "effective_buy_drag_bps": buy_effective,
        "effective_sell_drag_bps": sell_effective,
        "application": (
            "broker fee and slippage are modeled as one proportional execution "
            "drag in the frozen executor; no minimum fee, stamp duty, or market "
            "impact curve is modeled"
        ),
    }


def run_research(
    *,
    input_dir: Path,
    output_root: Path,
    run_id: str,
    symbols: list[str],
    strategies: list[str],
    initial_cash: float = 100_000.0,
) -> dict[str, Any]:
    """Run the bounded ETF replay and write only to the selected output root."""

    if not symbols:
        raise ValueError("at least one ETF symbol is required")
    if not strategies:
        raise ValueError("at least one strategy is required")
    unknown = set(strategies) - set(STRATEGY_IDS)
    if unknown:
        raise ValueError(f"unsupported strategies: {sorted(unknown)}")

    output_dir = output_root / run_id
    output_dir.mkdir(parents=True, exist_ok=False)
    comparison: list[dict[str, Any]] = []
    instruments: dict[str, Any] = {}

    for symbol in symbols:
        path = input_dir / f"{symbol}.csv"
        if not path.exists():
            raise FileNotFoundError(path)
        etf_close = load_etf_close(path, symbol=symbol)
        source = _source_report(etf_close)
        instrument_dir = output_dir / symbol
        _write_frame(etf_close, instrument_dir / "etf_close.csv")
        benchmark = _benchmark_report(_strategy_frame(etf_close))
        benchmark_portfolio_hash = _write_frame(
            _public_frame(benchmark["portfolio"]),
            instrument_dir / "buy_and_hold_portfolio.csv",
        )
        source["artifact_etf_close_sha256"] = _sha256(instrument_dir / "etf_close.csv")
        source["buy_and_hold_portfolio_sha256"] = benchmark_portfolio_hash
        instruments[symbol] = {
            "name": ETF_UNIVERSE.get(symbol, symbol),
            "source": source,
        }

        for strategy in strategies:
            strategy_dir = instrument_dir / strategy
            base = run_one(etf_close, strategy=strategy, initial_cash=initial_cash)
            strategy_record: dict[str, Any] = {
                "strategy_id": base["strategy_id"],
                "strategy_rule": _public_metadata(base["strategy_rule"]),
                "signal_counts": _action_counts(base["signals"]),
                "cost_scenarios": {},
            }
            _write_frame(_public_frame(base["indicators"]), strategy_dir / "indicators.csv")
            _write_frame(_public_frame(base["signals"]), strategy_dir / "signals.csv")

            for scenario_name in ETF_COST_SCENARIOS:
                cost = _cost_record(scenario_name)
                buy_drag = cost["effective_buy_drag_bps"]
                sell_drag = cost["effective_sell_drag_bps"]
                replay = run_one(
                    etf_close,
                    strategy=strategy,
                    initial_cash=initial_cash,
                    buy_cost_bps=buy_drag,
                    sell_cost_bps=sell_drag,
                )
                result = replay["result"]
                portfolio = result["portfolio"]
                ledger = pd.DataFrame(result["ledger"])
                portfolio_hash = _write_frame(
                    _public_frame(portfolio),
                    strategy_dir / f"{scenario_name}_portfolio.csv",
                )
                ledger_hash = _write_frame(
                    _public_frame(ledger, ledger=True),
                    strategy_dir / f"{scenario_name}_ledger.csv",
                )
                strategy_record["cost_scenarios"][scenario_name] = {
                    "cost_model": cost,
                    "metrics": result["metrics"],
                    "periods": summarize_periods(
                        portfolio, result["ledger"], PERFORMANCE_PERIODS
                    ),
                    "assumptions": _public_metadata(result["assumptions"]),
                    "portfolio_sha256": portfolio_hash,
                    "ledger_sha256": ledger_hash,
                }

            strategy_record["buy_and_hold_periods"] = benchmark["periods"]
            instruments[symbol].setdefault("strategies", {})[strategy] = strategy_record
            base_period = strategy_record["cost_scenarios"]["base_cost"]["periods"]
            full_metrics = base_period["full"]["metrics"]
            hold_metrics = base_period["holdout"]["metrics"]
            bh_full = benchmark["periods"]["full"]["metrics"]
            comparison.append(
                {
                    "symbol": symbol,
                    "name": ETF_UNIVERSE.get(symbol, symbol),
                    "strategy": strategy,
                    "strategy_id": base["strategy_id"],
                    "base_full_return": (
                        full_metrics["total_return"] if full_metrics else None
                    ),
                    "buy_and_hold_full_return": (
                        bh_full["total_return"] if bh_full else None
                    ),
                    "base_full_excess_return": (
                        full_metrics["total_return"] - bh_full["total_return"]
                        if full_metrics and bh_full
                        else None
                    ),
                    "base_full_max_drawdown": (
                        full_metrics["max_drawdown"] if full_metrics else None
                    ),
                    "base_holdout_return": (
                        hold_metrics["total_return"] if hold_metrics else None
                    ),
                    "base_trade_count": (
                        full_metrics["trade_count"] if full_metrics else None
                    ),
                    "base_sell_trade_count": (
                        full_metrics["sell_trade_count"] if full_metrics else None
                    ),
                }
            )

    report = {
        "schema": "etf_t_research/1",
        "run_id": run_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "input_dir": str(input_dir),
        "symbols": symbols,
        "strategies": strategies,
        "initial_cash": initial_cash,
        "price_basis": "etf_close",
        "price_adjustment": "unadjusted_close",
        "distributions_included": False,
        "instrument_type": "etf",
        "execution_rule": "signal_date_then_first_observed_etf_close_strictly_later",
        "cost_scenarios": {
            name: _cost_record(name) for name in ETF_COST_SCENARIOS
        },
        "performance_periods": {
            name: {"start": start, "end": end}
            for name, (start, end) in PERFORMANCE_PERIODS.items()
        },
        "data_source": {
            "provider": "AKShare",
            "interface": "fund_etf_hist_sina",
            "source_type": "supplier_aggregator_comparison_data",
            "documentation_snapshot_sha256": (
                "cb7470dcdc4f27b34f69e06ee1f6d719aacc692b82d9d28c270f76fbc6c51ad7"
            ),
            "adjusted_nav_or_total_return_evidence": False,
        },
        "etf_close_is_not_fund_nav": True,
        "unadjusted_close_does_not_include_distributions": True,
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "instruments": instruments,
        "comparison": comparison,
    }
    report_hash = _write_json(output_dir / "research_report.json", report)
    report["report_sha256"] = report_hash
    _write_json(output_dir / "research_report.with_hash.json", report)
    pd.DataFrame(comparison).to_csv(
        output_dir / "comparison.csv", index=False, encoding="utf-8-sig"
    )
    return report


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input-dir",
        type=Path,
        default=Path(r"D:\tmp\etf_v1234_data_20260824"),
    )
    parser.add_argument("--output-root", type=Path, default=Path(r"D:\tmp"))
    parser.add_argument(
        "--run-id",
        default=f"etf_t_v1234_{datetime.now().strftime('%Y%m%d_%H%M%S')}",
    )
    parser.add_argument("--symbols", nargs="+", default=list(ETF_UNIVERSE))
    parser.add_argument(
        "--strategies",
        nargs="+",
        choices=sorted(STRATEGY_IDS),
        default=["v1", "v2", "v3", "v4", "v5"],
    )
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    report = run_research(
        input_dir=args.input_dir,
        output_root=args.output_root,
        run_id=args.run_id,
        symbols=args.symbols,
        strategies=args.strategies,
    )
    print(
        json.dumps(
            {
                "run_id": report["run_id"],
                "report": str(
                    args.output_root / args.run_id / "research_report.with_hash.json"
                ),
                "comparison_rows": len(report["comparison"]),
                "research_only": report["research_only"],
                "gate_unlock": report["gate_unlock"],
                "production_allowed": report["production_allowed"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
