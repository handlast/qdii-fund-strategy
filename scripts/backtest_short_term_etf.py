"""Backtest fee-aware short-term ETF breakout and pullback rules.

The input is the manifest-backed clean OHLCV set under data/short_term.
Signals use only information available through the signal-day close. Entries
occur at the next observed trading day's open, and exits use closing prices
from the following trading day onward.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = ROOT / "data" / "short_term" / "manifest.json"
DEFAULT_REPORT_ROOT = ROOT / "reports" / "short_term_etf"
ALLOWED_ETFS = (
    "510300",
    "510500",
    "510050",
    "159915",
    "518880",
    "513100",
    "513050",
)
COST_SCENARIOS = (("base_0.05pct", 0.0005), ("stress_0.10pct", 0.0010))
STRATEGIES = ("breakout", "pullback")
LOOKBACK_HIGH = 10
PULLBACK_DROP = 0.03
REBOUND_MA = 3
STOP_LOSS = 0.018
TAKE_PROFIT = 0.035
MAX_HOLDING_DAYS = 4
EXIT_REASONS = ("STOP_LOSS", "TAKE_PROFIT", "TIME_EXIT")


class BacktestError(RuntimeError):
    """Raised when input evidence or a backtest invariant is invalid."""


@dataclass(frozen=True)
class PriceRow:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float


@dataclass(frozen=True)
class InstrumentData:
    instrument_id: str
    etf_name: str
    rows: tuple[PriceRow, ...]
    source_path: Path
    source_sha256: str


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _float(value: Any, field: str) -> float:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise BacktestError(f"{field} is not numeric: {value!r}") from exc
    if not math.isfinite(number):
        raise BacktestError(f"{field} is not finite: {value!r}")
    return number


def load_market_data(
    manifest_path: Path = DEFAULT_MANIFEST,
) -> tuple[dict[str, InstrumentData], dict[str, Any]]:
    """Load exactly the seven manifested ETFS with complete, verified OHLCV."""

    if not manifest_path.is_file():
        raise BacktestError(f"manifest does not exist: {manifest_path}")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BacktestError(f"manifest is unreadable: {manifest_path}") from exc
    if manifest.get("schema_version") != "short-term-etf-clean-v1":
        raise BacktestError("unexpected short-term manifest schema")
    instruments = manifest.get("instruments")
    if not isinstance(instruments, list):
        raise BacktestError("manifest instruments must be a list")

    by_id: dict[str, Mapping[str, Any]] = {}
    for item in instruments:
        if not isinstance(item, Mapping):
            raise BacktestError("manifest instrument entry must be an object")
        code = str(item.get("instrument_id", ""))
        if code in by_id:
            raise BacktestError(f"duplicate manifest instrument: {code}")
        by_id[code] = item
    missing = sorted(set(ALLOWED_ETFS) - set(by_id))
    if missing:
        raise BacktestError(f"manifest lacks required ETF(s): {', '.join(missing)}")

    short_root = manifest_path.parent.resolve()
    data: dict[str, InstrumentData] = {}
    for code in ALLOWED_ETFS:
        item = by_id[code]
        if item.get("asset_type") != "ETF" or item.get("market") != "CN_EXCHANGE":
            raise BacktestError(f"{code}: manifest does not mark a CN exchange ETF")
        if item.get("liquidity_status") != "pass":
            raise BacktestError(f"{code}: manifest liquidity check did not pass")
        if item.get("missing_standard_fields"):
            raise BacktestError(f"{code}: source does not have complete OHLCV")
        output_path = (short_root / str(item.get("output_path", ""))).resolve()
        if short_root not in output_path.parents:
            raise BacktestError(f"{code}: output path escapes short-term data root")
        if not output_path.is_file():
            raise BacktestError(f"{code}: clean CSV is absent: {output_path}")
        expected_hash = str(item.get("output_sha256", ""))
        if _sha256(output_path) != expected_hash:
            raise BacktestError(f"{code}: clean CSV hash does not match manifest")

        rows: list[PriceRow] = []
        with output_path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            required = {
                "instrument_id",
                "etf_name",
                "date",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "amount",
            }
            if not required.issubset(reader.fieldnames or []):
                raise BacktestError(f"{code}: clean CSV lacks required columns")
            for line_number, raw in enumerate(reader, 2):
                if raw["instrument_id"] != code:
                    raise BacktestError(
                        f"{code}: mixed instrument at line {line_number}"
                    )
                day = str(raw["date"])
                try:
                    parsed_day = date.fromisoformat(day).isoformat()
                except ValueError as exc:
                    raise BacktestError(
                        f"{code}: invalid date at line {line_number}"
                    ) from exc
                if parsed_day != day:
                    raise BacktestError(
                        f"{code}: non-normalized date at line {line_number}"
                    )
                row = PriceRow(
                    date=day,
                    open=_float(raw["open"], f"{code}.open"),
                    high=_float(raw["high"], f"{code}.high"),
                    low=_float(raw["low"], f"{code}.low"),
                    close=_float(raw["close"], f"{code}.close"),
                    volume=_float(raw["volume"], f"{code}.volume"),
                    amount=_float(raw["amount"], f"{code}.amount"),
                )
                if min(row.open, row.high, row.low, row.close) <= 0:
                    raise BacktestError(
                        f"{code}: non-positive price at line {line_number}"
                    )
                if row.high < row.low or not row.low <= row.close <= row.high:
                    raise BacktestError(f"{code}: invalid OHLC at line {line_number}")
                if row.volume < 0 or row.amount < 0:
                    raise BacktestError(
                        f"{code}: negative volume/amount at line {line_number}"
                    )
                rows.append(row)
        if not rows:
            raise BacktestError(f"{code}: clean CSV is empty")
        dates = [row.date for row in rows]
        if dates != sorted(dates) or len(dates) != len(set(dates)):
            raise BacktestError(f"{code}: dates are not sorted and unique")
        data[code] = InstrumentData(
            instrument_id=code,
            etf_name=str(item.get("etf_name", "")),
            rows=tuple(rows),
            source_path=output_path,
            source_sha256=expected_hash,
        )

    manifest_info = {
        "path": str(manifest_path.resolve()),
        "sha256": _sha256(manifest_path),
        "included": list(ALLOWED_ETFS),
        "excluded": sorted(set(by_id) - set(ALLOWED_ETFS)),
    }
    return data, manifest_info


def compute_signals(
    rows: Sequence[PriceRow],
    strategy: str,
    *,
    lookback_high: int = LOOKBACK_HIGH,
    pullback_drop: float = PULLBACK_DROP,
    rebound_ma: int = REBOUND_MA,
) -> list[bool]:
    """Compute signals through each row's close without using future bars."""

    if strategy not in STRATEGIES:
        raise BacktestError(f"unknown strategy: {strategy}")
    if lookback_high <= 0 or rebound_ma <= 0 or not 0 < pullback_drop < 1:
        raise BacktestError("invalid signal parameters")
    signals = [False] * len(rows)
    for index in range(lookback_high, len(rows)):
        prior_high = max(row.high for row in rows[index - lookback_high : index])
        if strategy == "breakout":
            signals[index] = rows[index].close > prior_high
            continue
        if index < rebound_ma:
            continue
        current_ma = (
            sum(row.close for row in rows[index - rebound_ma + 1 : index + 1])
            / rebound_ma
        )
        previous_ma = (
            sum(row.close for row in rows[index - rebound_ma : index]) / rebound_ma
        )
        pulled_back = rows[index].close / prior_high - 1 <= -pullback_drop
        rebound = (
            rows[index - 1].close <= previous_ma and rows[index].close > current_ma
        )
        signals[index] = pulled_back and rebound
    return signals


def _max_drawdown(equity: Mapping[str, float]) -> float | None:
    if not equity:
        return None
    peak = -math.inf
    worst = 0.0
    for value in equity.values():
        peak = max(peak, value)
        if peak > 0:
            worst = min(worst, value / peak - 1.0)
    return worst


def _annualized(equity: Mapping[str, float]) -> float | None:
    if len(equity) < 2:
        return None
    dates = sorted(equity)
    first, last = date.fromisoformat(dates[0]), date.fromisoformat(dates[-1])
    days = (last - first).days
    cumulative = equity[dates[-1]] / equity[dates[0]] - 1.0
    if days <= 0 or cumulative <= -1.0:
        return None
    return (1.0 + cumulative) ** (365.25 / days) - 1.0


def _trade_statistics(trades: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    returns = [float(trade["net_return"]) for trade in trades]
    wins = [value for value in returns if value > 0]
    losses = [value for value in returns if value < 0]
    average_win = sum(wins) / len(wins) if wins else None
    average_loss = sum(losses) / len(losses) if losses else None
    ratio = (
        average_win / abs(average_loss)
        if average_win is not None and average_loss not in (None, 0.0)
        else None
    )
    expectancy = sum(returns) / len(returns) if returns else None
    returns_without_top_two = sorted(returns, reverse=True)[2:]
    expectancy_without_top_two = (
        sum(returns_without_top_two) / len(returns_without_top_two)
        if returns_without_top_two
        else None
    )
    gross_mean = (
        sum(float(trade["gross_return"]) for trade in trades) / len(trades)
        if trades
        else None
    )
    friction_total = (
        (gross_mean - expectancy) * len(trades)
        if gross_mean is not None and expectancy is not None
        else None
    )

    by_reason: dict[str, list[float]] = {reason: [] for reason in EXIT_REASONS}
    for trade in trades:
        by_reason[str(trade["exit_reason"])].append(float(trade["net_return"]))
    exit_breakdown = {}
    for reason in EXIT_REASONS:
        values = by_reason[reason]
        exit_breakdown[reason] = {
            "count": len(values),
            "share": len(values) / len(trades) if trades else 0.0,
            "sum_net_return": sum(values) if values else 0.0,
            "mean_net_return": sum(values) / len(values) if values else None,
        }

    stop_loss_drag = -sum(min(value, 0.0) for value in by_reason["STOP_LOSS"])
    time_exit_drag = -sum(min(value, 0.0) for value in by_reason["TIME_EXIT"])
    loss_drivers = {
        "total_friction_drag": friction_total,
        "stop_loss_negative_contribution": stop_loss_drag,
        "time_exit_negative_contribution": time_exit_drag,
    }
    numeric_drivers = {
        key: value for key, value in loss_drivers.items() if value is not None
    }
    dominant_driver = (
        max(numeric_drivers, key=numeric_drivers.get) if numeric_drivers else None
    )
    return {
        "trade_count": len(trades),
        "win_count": len(wins),
        "loss_count": len(losses),
        "win_rate": len(wins) / len(trades) if trades else None,
        "average_net_profit": average_win,
        "average_net_loss": average_loss,
        "profit_loss_ratio": ratio,
        "net_expectancy": expectancy,
        "net_expectancy_excluding_top_two": expectancy_without_top_two,
        "gross_expectancy": gross_mean,
        "exit_breakdown": exit_breakdown,
        "loss_drivers": loss_drivers,
        "dominant_loss_driver": dominant_driver,
    }


def simulate_strategy(
    rows: Sequence[PriceRow],
    signals: Sequence[bool],
    *,
    strategy: str,
    cost_per_side: float,
    stop_loss: float = STOP_LOSS,
    take_profit: float = TAKE_PROFIT,
    max_holding_days: int = MAX_HOLDING_DAYS,
) -> dict[str, Any]:
    """Replay one strategy with one position at a time and explicit T+1."""

    if len(rows) != len(signals):
        raise BacktestError("rows and signals lengths differ")
    if not 0 <= cost_per_side < 0.1:
        raise BacktestError("cost per side must be in [0, 0.1)")
    if stop_loss <= 0 or take_profit <= 0 or max_holding_days < 2:
        raise BacktestError("invalid exit parameters")

    cash = 1.0
    position: dict[str, Any] | None = None
    pending_entry_index: int | None = None
    trades: list[dict[str, Any]] = []
    equity: dict[str, float] = {}
    skipped_for_end = 0
    signal_count = 0

    for index, row in enumerate(rows):
        if pending_entry_index is not None:
            if pending_entry_index != index:
                raise BacktestError(
                    "pending entry did not execute on next observed bar"
                )
            if position is not None:
                raise BacktestError("attempted overlapping position")
            entry_effective = row.open * (1.0 + cost_per_side)
            position = {
                "signal_date": rows[index - 1].date,
                "entry_index": index,
                "entry_date": row.date,
                "entry_open": row.open,
                "entry_effective_price": entry_effective,
                "capital_before": cash,
                "shares": cash / entry_effective,
            }
            cash = 0.0
            pending_entry_index = None

        if position is not None:
            holding_days = index - int(position["entry_index"]) + 1
            exit_value = float(position["shares"]) * row.close * (1.0 - cost_per_side)
            net_return = exit_value / float(position["capital_before"]) - 1.0
            exit_reason = None
            if holding_days > 1:
                if net_return <= -stop_loss:
                    exit_reason = "STOP_LOSS"
                elif net_return >= take_profit:
                    exit_reason = "TAKE_PROFIT"
                elif holding_days >= max_holding_days:
                    exit_reason = "TIME_EXIT"
            if exit_reason is not None:
                trades.append(
                    {
                        "strategy": strategy,
                        "instrument_id": None,
                        "signal_date": position["signal_date"],
                        "entry_date": position["entry_date"],
                        "exit_date": row.date,
                        "entry_open": position["entry_open"],
                        "exit_close": row.close,
                        "entry_effective_price": position["entry_effective_price"],
                        "exit_effective_price": row.close * (1.0 - cost_per_side),
                        "gross_return": row.close / float(position["entry_open"]) - 1.0,
                        "net_return": net_return,
                        "holding_days": holding_days,
                        "exit_reason": exit_reason,
                        "cost_per_side": cost_per_side,
                    }
                )
                cash = exit_value
                position = None
            else:
                equity[row.date] = float(position["shares"]) * row.close

        if position is None:
            equity[row.date] = cash
        if signals[index]:
            signal_count += 1
        if position is None and signals[index]:
            if index + max_holding_days < len(rows):
                pending_entry_index = index + 1
            else:
                skipped_for_end += 1

    if position is not None:
        raise BacktestError(
            "position remained open because exit horizon was incomplete"
        )
    return {
        "trades": trades,
        "equity": equity,
        "signal_count": signal_count,
        "skipped_for_end": skipped_for_end,
    }


def buy_and_hold(
    rows: Sequence[PriceRow],
    *,
    start_index: int,
    cost_per_side: float,
) -> dict[str, float]:
    """Buy at one open, hold through observed closes, and sell at the last close."""

    if not 0 < start_index < len(rows):
        raise BacktestError("invalid buy-and-hold start index")
    units = 1.0 / (rows[start_index].open * (1.0 + cost_per_side))
    equity = {row.date: units * row.close for row in rows[start_index:]}
    last_date = rows[-1].date
    equity[last_date] = units * rows[-1].close * (1.0 - cost_per_side)
    return equity


def combine_equities(
    series_by_instrument: Mapping[str, Mapping[str, float]],
) -> dict[str, float]:
    """Equal-weight sleeves whose unavailable dates carry their last valuation."""

    if not series_by_instrument:
        raise BacktestError("cannot combine empty equity series")
    all_dates = sorted(
        {day for series in series_by_instrument.values() for day in series}
    )
    current = {code: 1.0 for code in series_by_instrument}
    combined: dict[str, float] = {}
    for day in all_dates:
        for code, series in series_by_instrument.items():
            if day in series:
                current[code] = series[day]
        combined[day] = sum(current.values()) / len(current)
    return combined


def _curve_metrics(equity: Mapping[str, float]) -> dict[str, Any]:
    days = sorted(equity)
    cumulative = equity[days[-1]] - 1.0 if days else None
    return {
        "start_date": days[0] if days else None,
        "end_date": days[-1] if days else None,
        "cumulative_return": cumulative,
        "annualized_return": _annualized(equity),
        "max_drawdown": _max_drawdown(equity),
    }


def _attach_outcome_metrics(
    trades: Sequence[Mapping[str, Any]],
    strategy_equity: Mapping[str, float],
    benchmark_equity: Mapping[str, float],
) -> dict[str, Any]:
    result = _trade_statistics(trades)
    strategy_curve = _curve_metrics(strategy_equity)
    benchmark_curve = _curve_metrics(benchmark_equity)
    result.update(
        {
            "strategy": strategy_curve,
            "buy_and_hold": benchmark_curve,
            "excess_return": (
                strategy_curve["cumulative_return"]
                - benchmark_curve["cumulative_return"]
                if strategy_curve["cumulative_return"] is not None
                and benchmark_curve["cumulative_return"] is not None
                else None
            ),
        }
    )
    return result


def run_backtests(
    *,
    manifest_path: Path = DEFAULT_MANIFEST,
) -> dict[str, Any]:
    data, manifest_info = load_market_data(manifest_path)
    data_horizon = {
        "start_date": min(instrument.rows[0].date for instrument in data.values()),
        "end_date": max(instrument.rows[-1].date for instrument in data.values()),
        "per_instrument": {
            code: {
                "start_date": instrument.rows[0].date,
                "end_date": instrument.rows[-1].date,
                "rows": len(instrument.rows),
            }
            for code, instrument in data.items()
        },
    }
    max_signal_index = max(LOOKBACK_HIGH, REBOUND_MA)
    benchmark_start_index = max_signal_index + 1
    scenarios: dict[str, Any] = {}

    for cost_label, cost_per_side in COST_SCENARIOS:
        benchmark_by_instrument = {
            code: buy_and_hold(
                instrument.rows,
                start_index=benchmark_start_index,
                cost_per_side=cost_per_side,
            )
            for code, instrument in data.items()
        }
        benchmark_portfolio_equity = combine_equities(benchmark_by_instrument)
        scenario: dict[str, Any] = {
            "cost_per_side": cost_per_side,
            "round_trip_cost_estimate": 1.0 - (1.0 - cost_per_side) ** 2,
            "strategies": {},
        }
        for strategy in STRATEGIES:
            instrument_results: dict[str, Any] = {}
            strategy_equities: dict[str, dict[str, float]] = {}
            all_trades: list[dict[str, Any]] = []
            for code, instrument in data.items():
                signals = compute_signals(instrument.rows, strategy)
                replay = simulate_strategy(
                    instrument.rows,
                    signals,
                    strategy=strategy,
                    cost_per_side=cost_per_side,
                )
                comparison_start = instrument.rows[benchmark_start_index].date
                strategy_equity = {
                    day: value
                    for day, value in replay["equity"].items()
                    if day >= comparison_start
                }
                trades = []
                for trade in replay["trades"]:
                    enriched = dict(trade)
                    enriched["instrument_id"] = code
                    enriched["etf_name"] = instrument.etf_name
                    trades.append(enriched)
                    all_trades.append(enriched)
                outcome = _attach_outcome_metrics(
                    trades,
                    strategy_equity,
                    benchmark_by_instrument[code],
                )
                outcome.update(
                    {
                        "instrument_id": code,
                        "etf_name": instrument.etf_name,
                        "source_sha256": instrument.source_sha256,
                        "signal_count": replay["signal_count"],
                        "skipped_for_end": replay["skipped_for_end"],
                    }
                )
                instrument_results[code] = outcome
                strategy_equities[code] = strategy_equity

            strategy_portfolio_equity = combine_equities(strategy_equities)
            aggregate = _attach_outcome_metrics(
                all_trades,
                strategy_portfolio_equity,
                benchmark_portfolio_equity,
            )
            aggregate.update(
                {
                    "instrument_count": len(instrument_results),
                    "trade_count": len(all_trades),
                    "instrument_details": instrument_results,
                }
            )
            scenario["strategies"][strategy] = {
                "aggregate": aggregate,
                "trades": sorted(
                    all_trades,
                    key=lambda trade: (
                        trade["entry_date"],
                        trade["instrument_id"],
                    ),
                ),
                "portfolio_equity": {
                    day: strategy_portfolio_equity[day]
                    for day in sorted(strategy_portfolio_equity)
                },
            }
        scenario["portfolio_buy_and_hold_equity"] = benchmark_portfolio_equity
        scenarios[cost_label] = scenario

    scanner_candidates = (
        ROOT / "short_term_scanner.py",
        ROOT / "scripts" / "short_term_scanner.py",
    )
    scanner_source = next((path for path in scanner_candidates if path.is_file()), None)
    return {
        "schema_version": "short-term-etf-backtest-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "research_only": True,
        "manifest": manifest_info,
        "scanner_source": {
            "available": scanner_source is not None,
            "path": str(scanner_source) if scanner_source else None,
            "fallback_rule_note": (
                "short_term_scanner.py was absent; the explicit parameters supplied "
                "with the task were implemented without modifying any scanner CLI."
                if scanner_source is None
                else None
            ),
        },
        "universe": {
            "included": list(ALLOWED_ETFS),
            "excluded_close_only_count": len(manifest_info["excluded"]),
            "excluded_close_only": manifest_info["excluded"],
        },
        "data_horizon": data_horizon,
        "rules": {
            "signal_close_to_next_open": True,
            "earliest_exit_trading_day_after_entry": 1,
            "breakout": {
                "lookback_high": LOOKBACK_HIGH,
                "signal": (
                    "close[T] > max(high[T-lookback_high:T]) using prior bars only"
                ),
            },
            "pullback": {
                "lookback_high": LOOKBACK_HIGH,
                "pullback_drop": PULLBACK_DROP,
                "rebound_ma": REBOUND_MA,
                "signal": (
                    "close[T] at least pullback_drop below prior lookback high and "
                    "crosses above its rebound MA while prior close was at/below "
                    "the preceding same-length MA"
                ),
            },
            "stop_loss": STOP_LOSS,
            "take_profit": TAKE_PROFIT,
            "max_holding_days": MAX_HOLDING_DAYS,
            "exit_price": "close",
            "exit_threshold_basis": "net return after both buy and sell costs",
            "holding_day_count": "entry day is day 1",
            "one_position_per_etf": True,
            "portfolio_model": "seven independent equal-capital sleeves",
            "buy_and_hold_start": (
                "first executable entry bar after the signal warm-up"
            ),
        },
        "cost_scenarios": {label: cost for label, cost in COST_SCENARIOS},
        "scenarios": scenarios,
    }


def _pct(value: Any, digits: int = 2) -> str:
    if value is None:
        return "N/A"
    return f"{float(value) * 100:.{digits}f}%"


def _ratio(value: Any) -> str:
    return "N/A" if value is None else f"{float(value):.2f}"


def _verdict(expectancy: Any) -> str:
    if expectancy is None:
        return "无交易"
    if float(expectancy) > 0:
        return "正期望"
    if float(expectancy) < 0:
        return "负期望"
    return "零期望"


def build_markdown_report(result: Mapping[str, Any]) -> str:
    lines = [
        "# 场内 ETF 短线扣费回测",
        "",
        "## 结论口径",
        "",
        "- T 日收盘形成信号，下一实际交易行情的开盘买入。",
        "- 买入后第一个完整后续交易日才允许卖出；止损、止盈和时间退出均按收盘价判定。",
        "- 买卖两端均按有效成本价成交：买入 `open × (1+c)`，卖出 `close × (1-c)`。",
        "- 每只 ETF 同时最多持有一笔；总池为 7 个等资金独立 sleeve，不对重叠信号加杠杆。",
        "- 单边成本变化会改变以净收益定义的止损/止盈触发时点，因此两档费率的成交笔数可能略有不同。",
        f"- 数据区间：{result['data_horizon']['start_date']} 至 "
        f"{result['data_horizon']['end_date']}；信号预热 10 个交易日。",
        "- `short_term_scanner.py` 不在当前工作树或 Git 历史中；本报告使用任务给定的默认参数实现规则，未修改任何扫描器 CLI。",
        "",
        "## 总池汇总",
        "",
        "| 策略 | 单边费率 | 笔数 | 胜率 | 平均盈利 | 平均亏损 | 盈亏比 | 单笔净期望 | 剔除最大2笔盈利 | 累计净收益 | 最大回撤 | 买入持有 | 超额 | 判决 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for label, _ in COST_SCENARIOS:
        scenario = result["scenarios"][label]
        for strategy in STRATEGIES:
            aggregate = scenario["strategies"][strategy]["aggregate"]
            lines.append(
                "| "
                + " | ".join(
                    [
                        strategy,
                        _pct(scenario["cost_per_side"], 3),
                        str(aggregate["trade_count"]),
                        _pct(aggregate["win_rate"]),
                        _pct(aggregate["average_net_profit"]),
                        _pct(aggregate["average_net_loss"]),
                        _ratio(aggregate["profit_loss_ratio"]),
                        _pct(aggregate["net_expectancy"], 3),
                        _pct(aggregate["net_expectancy_excluding_top_two"], 3),
                        _pct(aggregate["strategy"]["cumulative_return"]),
                        _pct(aggregate["strategy"]["max_drawdown"]),
                        _pct(aggregate["buy_and_hold"]["cumulative_return"]),
                        _pct(aggregate["excess_return"]),
                        _verdict(aggregate["net_expectancy"]),
                    ]
                )
                + " |"
            )

    lines.extend(["", "### 显式判决", ""])
    for strategy in STRATEGIES:
        base = result["scenarios"][COST_SCENARIOS[0][0]]["strategies"][strategy][
            "aggregate"
        ]
        stress = result["scenarios"][COST_SCENARIOS[1][0]]["strategies"][strategy][
            "aggregate"
        ]
        if (
            base["net_expectancy"] is not None
            and stress["net_expectancy"] is not None
            and base["net_expectancy"] > 0
            and stress["net_expectancy"] > 0
        ):
            if (
                stress["net_expectancy_excluding_top_two"] is not None
                and stress["net_expectancy_excluding_top_two"] <= 0
            ):
                verdict = (
                    "两档单笔净期望为正，但压力费率剔除最大 2 笔盈利后转负，"
                    "只能判为脆弱的弱正期望。"
                )
            else:
                verdict = "两档单笔净期望均为正，且压力档剔除最大 2 笔盈利后仍为正。"
        elif (
            base["net_expectancy"] is not None
            and stress["net_expectancy"] is not None
            and base["net_expectancy"] <= 0
            and stress["net_expectancy"] <= 0
        ):
            verdict = "两档单笔净期望均不为正，判为负期望。"
        else:
            verdict = "两档费率下判决不一致，存在费率脆弱性。"
        lines.append(
            f"- `{strategy}`：{verdict} 两档累计收益分别为 "
            f"{_pct(base['strategy']['cumulative_return'])}、"
            f"{_pct(stress['strategy']['cumulative_return'])}；"
            f"同期买入持有分别为 "
            f"{_pct(base['buy_and_hold']['cumulative_return'])}、"
            f"{_pct(stress['buy_and_hold']['cumulative_return'])}。"
        )

    lines.extend(
        [
            "",
            "## 退出原因与损耗",
            "",
            "| 策略 | 单边费率 | 退出原因 | 笔数 | 占比 | 各笔净收益率求和 | 平均净收益 |",
            "| --- | ---: | --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for label, _ in COST_SCENARIOS:
        scenario = result["scenarios"][label]
        for strategy in STRATEGIES:
            aggregate = scenario["strategies"][strategy]["aggregate"]
            for reason in EXIT_REASONS:
                exit_data = aggregate["exit_breakdown"][reason]
                lines.append(
                    f"| {strategy} | {_pct(scenario['cost_per_side'], 3)} | "
                    f"{reason} | {exit_data['count']} | {_pct(exit_data['share'])} | "
                    f"{_pct(exit_data['sum_net_return'], 3)} | "
                    f"{_pct(exit_data['mean_net_return'], 3)} |"
                )

    lines.extend(["", "### 损耗诊断", ""])
    for label, _ in COST_SCENARIOS:
        scenario = result["scenarios"][label]
        for strategy in STRATEGIES:
            aggregate = scenario["strategies"][strategy]["aggregate"]
            drivers = aggregate["loss_drivers"]
            lines.append(
                f"- `{strategy}` / `{_pct(scenario['cost_per_side'], 3)}`："
                f"全部样本摩擦拖累（毛净收益率差求和）"
                f" {_pct(drivers['total_friction_drag'], 3)}，"
                f"止损负贡献 {_pct(drivers['stop_loss_negative_contribution'], 3)}，"
                f"时间退出负贡献 {_pct(drivers['time_exit_negative_contribution'], 3)}；"
                f"最大损耗项 `{aggregate['dominant_loss_driver']}`。"
            )

    lines.extend(["", "## 分标的明细", ""])
    for label, _ in COST_SCENARIOS:
        scenario = result["scenarios"][label]
        for strategy in STRATEGIES:
            lines.extend(
                [
                    f"### {strategy} / 单边 {_pct(scenario['cost_per_side'], 3)}",
                    "",
                    "| ETF | 笔数 | 胜率 | 盈亏比 | 单笔净期望 | 剔除前2盈利 | 累计净收益 | 最大回撤 | 买入持有 | 超额 | SL/TP/TIME |",
                    "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
                ]
            )
            details = scenario["strategies"][strategy]["aggregate"][
                "instrument_details"
            ]
            for code in ALLOWED_ETFS:
                item = details[code]
                exits = item["exit_breakdown"]
                exit_counts = "/".join(
                    str(exits[reason]["count"]) for reason in EXIT_REASONS
                )
                lines.append(
                    f"| {code} {item['etf_name']} | {item['trade_count']} | "
                    f"{_pct(item['win_rate'])} | {_ratio(item['profit_loss_ratio'])} | "
                    f"{_pct(item['net_expectancy'], 3)} | "
                    f"{_pct(item['net_expectancy_excluding_top_two'], 3)} | "
                    f"{_pct(item['strategy']['cumulative_return'])} | "
                    f"{_pct(item['strategy']['max_drawdown'])} | "
                    f"{_pct(item['buy_and_hold']['cumulative_return'])} | "
                    f"{_pct(item['excess_return'])} | {exit_counts} |"
                )
            lines.append("")

    lines.extend(
        [
            "## 数据与复现",
            "",
            f"- manifest SHA-256：`{result['manifest']['sha256']}`",
            f"- 入池：{', '.join(result['universe']['included'])}",
            f"- 显式排除仅收盘价标的：{result['universe']['excluded_close_only_count']} 只",
            "- 缺失交易日期不补齐；513100 的 2022-01-13 缺口直接顺延到下一真实行情行。",
            "- 运行：`python scripts/backtest_short_term_etf.py`",
            "",
        ]
    )
    return "\n".join(lines)


def write_outputs(
    result: Mapping[str, Any],
    *,
    report_root: Path = DEFAULT_REPORT_ROOT,
) -> tuple[Path, Path]:
    report_root.mkdir(parents=True, exist_ok=True)
    json_path = report_root / "backtest_summary.json"
    markdown_path = report_root / "backtest_summary.md"
    json_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    markdown_path.write_text(
        build_markdown_report(result),
        encoding="utf-8",
        newline="\n",
    )
    return markdown_path, json_path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--report-root", type=Path, default=DEFAULT_REPORT_ROOT)
    args = parser.parse_args(argv)
    try:
        result = run_backtests(manifest_path=args.manifest)
        markdown_path, json_path = write_outputs(result, report_root=args.report_root)
    except (OSError, ValueError, BacktestError) as exc:
        print(f"short-term ETF backtest blocked: {exc}")
        return 2
    for label, _ in COST_SCENARIOS:
        for strategy in STRATEGIES:
            aggregate = result["scenarios"][label]["strategies"][strategy]["aggregate"]
            print(
                f"{label} {strategy}: trades={aggregate['trade_count']}, "
                f"net_expectancy={_pct(aggregate['net_expectancy'], 3)}, "
                f"cumulative={_pct(aggregate['strategy']['cumulative_return'], 3)}, "
                f"verdict={_verdict(aggregate['net_expectancy'])}"
            )
    print(f"report_md={markdown_path.resolve()}")
    print(f"report_json={json_path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
