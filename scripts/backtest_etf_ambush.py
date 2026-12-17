"""Backtest a frozen low-volatility ETF ambush strategy.

Signals use only closes through T. Entries occur at the next observed bar's
open, and all exits are evaluated at closes from the following bar onward.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.backtest_short_term_etf import (  # noqa: E402
    BacktestError,
    PriceRow,
    buy_and_hold,
    combine_equities,
    load_market_data,
)

DEFAULT_MANIFEST = ROOT / "data" / "short_term" / "manifest.json"
DEFAULT_REPORT_ROOT = ROOT / "reports" / "short_term_etf"
COST_SCENARIOS = (("base_0.05pct", 0.0005), ("stress_0.10pct", 0.0010))
EXIT_REASONS = ("STOP_LOSS", "TRAILING_STOP", "TIME_EXIT")

ATR_WINDOW = 14
VOLATILITY_PERCENTILE_WINDOW = 60
VOLATILITY_PERCENTILE = 0.20
VOLUME_FAST = 5
VOLUME_SLOW = 20
TREND_MA = 60
BOX_LOW_WINDOW = 10
ATR_MULTIPLIER = 2.0
MAX_HOLDING_DAYS = 15
SIGNAL_WARMUP_INDEX = ATR_WINDOW - 1 + VOLATILITY_PERCENTILE_WINDOW - 1
BENCHMARK_ENTRY_INDEX = SIGNAL_WARMUP_INDEX + 1


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _rolling_mean(
    values: Sequence[float | None], index: int, window: int
) -> float | None:
    if index + 1 < window:
        return None
    selected = values[index - window + 1 : index + 1]
    if any(value is None for value in selected):
        return None
    return sum(float(value) for value in selected) / window


def _linear_quantile(values: Sequence[float], probability: float) -> float:
    if not values:
        raise BacktestError("quantile input is empty")
    if not 0 <= probability <= 1:
        raise BacktestError("quantile probability must be in [0, 1]")
    ordered = sorted(float(value) for value in values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def compute_ambush_indicators(
    rows: Sequence[PriceRow],
) -> dict[str, list[float | None]]:
    """Compute every frozen indicator using no observations beyond each index."""

    count = len(rows)
    true_ranges: list[float | None] = [None] * count
    for index, row in enumerate(rows):
        if index == 0:
            true_ranges[index] = row.high - row.low
            continue
        previous_close = rows[index - 1].close
        true_ranges[index] = max(
            row.high - row.low,
            abs(row.high - previous_close),
            abs(row.low - previous_close),
        )

    atr14 = [_rolling_mean(true_ranges, index, ATR_WINDOW) for index in range(count)]
    atr_ratio = [
        None if atr is None else atr / rows[index].close
        for index, atr in enumerate(atr14)
    ]
    closes = [row.close for row in rows]
    volumes = [row.volume for row in rows]
    volume_ma5 = [_rolling_mean(volumes, index, VOLUME_FAST) for index in range(count)]
    volume_ma20 = [_rolling_mean(volumes, index, VOLUME_SLOW) for index in range(count)]
    close_ma60 = [_rolling_mean(closes, index, TREND_MA) for index in range(count)]
    ratio_q20: list[float | None] = [None] * count
    for index in range(VOLATILITY_PERCENTILE_WINDOW - 1, count):
        window = atr_ratio[index - VOLATILITY_PERCENTILE_WINDOW + 1 : index + 1]
        if all(value is not None for value in window):
            ratio_q20[index] = _linear_quantile(
                [float(value) for value in window],
                VOLATILITY_PERCENTILE,
            )
    box_low10 = [
        min(row.low for row in rows[index - BOX_LOW_WINDOW + 1 : index + 1])
        if index + 1 >= BOX_LOW_WINDOW
        else None
        for index in range(count)
    ]
    return {
        "atr14": atr14,
        "atr_ratio": atr_ratio,
        "volume_ma5": volume_ma5,
        "volume_ma20": volume_ma20,
        "close_ma60": close_ma60,
        "ratio_q20": ratio_q20,
        "box_low10": box_low10,
    }


def ambush_entry_condition(
    *,
    close: float,
    close_ma60: float,
    volume_ma5: float,
    volume_ma20: float,
    atr_ratio: float,
    ratio_q20: float,
) -> bool:
    """Evaluate the three frozen entry conditions at one completed bar."""

    return atr_ratio <= ratio_q20 and volume_ma5 < volume_ma20 and close > close_ma60


def compute_ambush_signals(
    rows: Sequence[PriceRow],
) -> tuple[list[bool], dict[str, list[float | None]]]:
    indicators = compute_ambush_indicators(rows)
    signals = [False] * len(rows)
    for index, row in enumerate(rows):
        values = [
            indicators["close_ma60"][index],
            indicators["volume_ma5"][index],
            indicators["volume_ma20"][index],
            indicators["atr_ratio"][index],
            indicators["ratio_q20"][index],
        ]
        if any(value is None for value in values):
            continue
        signals[index] = ambush_entry_condition(
            close=row.close,
            close_ma60=float(values[0]),
            volume_ma5=float(values[1]),
            volume_ma20=float(values[2]),
            atr_ratio=float(values[3]),
            ratio_q20=float(values[4]),
        )
    return signals, indicators


def simulate_ambush(
    rows: Sequence[PriceRow],
    signals: Sequence[bool],
    *,
    atr14: Sequence[float | None],
    box_low10: Sequence[float | None],
    cost_per_side: float,
) -> dict[str, Any]:
    """Replay one ETF with T+1 entries, T+1 earliest exits, and close exits."""

    if not len(rows) == len(signals) == len(atr14) == len(box_low10):
        raise BacktestError("ambush inputs have inconsistent lengths")
    if not 0 <= cost_per_side < 0.1:
        raise BacktestError("cost per side must be in [0, 0.1)")

    cash = 1.0
    position: dict[str, Any] | None = None
    pending_entry_index: int | None = None
    trades: list[dict[str, Any]] = []
    equity: dict[str, float] = {}
    signal_count = 0
    skipped_for_end = 0

    for index, row in enumerate(rows):
        if pending_entry_index is not None:
            if pending_entry_index != index:
                raise BacktestError("entry did not use the next observed bar")
            if position is not None:
                raise BacktestError("attempted overlapping ambush trade")
            signal_index = index - 1
            signal_atr = atr14[signal_index]
            signal_box_low = box_low10[signal_index]
            if signal_atr is None or signal_box_low is None:
                raise BacktestError("entry signal lacks frozen ATR/box context")
            effective_entry = row.open * (1.0 + cost_per_side)
            position = {
                "signal_date": rows[signal_index].date,
                "entry_index": index,
                "entry_date": row.date,
                "entry_open": row.open,
                "effective_entry": effective_entry,
                "capital_before": cash,
                "shares": cash / effective_entry,
                "atr14_at_entry": float(signal_atr),
                "box_low_10d_at_entry": float(signal_box_low),
                "peak_close": effective_entry,
            }
            cash = 0.0
            pending_entry_index = None

        if position is not None:
            holding_days = index - int(position["entry_index"]) + 1
            entry_effective = float(position["effective_entry"])
            atr_at_entry = float(position["atr14_at_entry"])
            box_low = float(position["box_low_10d_at_entry"])
            peak_close = max(float(position["peak_close"]), row.close)
            position["peak_close"] = peak_close

            exit_reason = None
            atr_stop_price = entry_effective - ATR_MULTIPLIER * atr_at_entry
            if holding_days > 1:
                if row.close < box_low or row.close < atr_stop_price:
                    exit_reason = "STOP_LOSS"
                elif (
                    peak_close > entry_effective
                    and peak_close - row.close >= ATR_MULTIPLIER * atr_at_entry
                ):
                    exit_reason = "TRAILING_STOP"
                elif holding_days >= MAX_HOLDING_DAYS:
                    exit_reason = "TIME_EXIT"

            if exit_reason is not None:
                exit_effective = row.close * (1.0 - cost_per_side)
                exit_value = float(position["shares"]) * exit_effective
                trades.append(
                    {
                        "signal_date": position["signal_date"],
                        "entry_date": position["entry_date"],
                        "exit_date": row.date,
                        "entry_open": position["entry_open"],
                        "exit_close": row.close,
                        "effective_entry": entry_effective,
                        "exit_effective_price": exit_effective,
                        "gross_return": row.close / float(position["entry_open"]) - 1.0,
                        "net_return": exit_value / float(position["capital_before"])
                        - 1.0,
                        "holding_days": holding_days,
                        "exit_reason": exit_reason,
                        "cost_per_side": cost_per_side,
                        "atr14_at_entry": atr_at_entry,
                        "box_low_10d_at_entry": box_low,
                        "atr_stop_price": atr_stop_price,
                        "peak_close": peak_close,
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
            if index + MAX_HOLDING_DAYS < len(rows):
                pending_entry_index = index + 1
            else:
                skipped_for_end += 1

    if position is not None:
        raise BacktestError("ambush position remained open after the fixed horizon")
    return {
        "trades": trades,
        "equity": equity,
        "signal_count": signal_count,
        "skipped_for_end": skipped_for_end,
    }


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
    days = sorted(equity)
    start = date.fromisoformat(days[0])
    end = date.fromisoformat(days[-1])
    elapsed = (end - start).days
    total = equity[days[-1]] / equity[days[0]] - 1.0
    if elapsed <= 0 or total <= -1.0:
        return None
    return (1.0 + total) ** (365.25 / elapsed) - 1.0


def _curve_metrics(equity: Mapping[str, float]) -> dict[str, Any]:
    days = sorted(equity)
    return {
        "start_date": days[0] if days else None,
        "end_date": days[-1] if days else None,
        "cumulative_return": equity[days[-1]] - 1.0 if days else None,
        "annualized_return": _annualized(equity),
        "max_drawdown": _max_drawdown(equity),
    }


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
    without_top_two = sorted(returns, reverse=True)[2:]
    trimmed_expectancy = (
        sum(without_top_two) / len(without_top_two) if without_top_two else None
    )
    gross_mean = (
        sum(float(trade["gross_return"]) for trade in trades) / len(trades)
        if trades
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
    loss_drivers = {
        "total_friction_drag": (
            (gross_mean - expectancy) * len(trades)
            if gross_mean is not None and expectancy is not None
            else None
        ),
        "stop_loss_negative_contribution": -sum(
            min(value, 0.0) for value in by_reason["STOP_LOSS"]
        ),
        "trailing_stop_negative_contribution": -sum(
            min(value, 0.0) for value in by_reason["TRAILING_STOP"]
        ),
        "time_exit_negative_contribution": -sum(
            min(value, 0.0) for value in by_reason["TIME_EXIT"]
        ),
    }
    numeric_drivers = {
        key: value for key, value in loss_drivers.items() if value is not None
    }
    return {
        "trade_count": len(trades),
        "win_count": len(wins),
        "loss_count": len(losses),
        "win_rate": len(wins) / len(trades) if trades else None,
        "average_net_profit": average_win,
        "average_net_loss": average_loss,
        "profit_loss_ratio": ratio,
        "net_expectancy": expectancy,
        "net_expectancy_excluding_top_two": trimmed_expectancy,
        "gross_expectancy": gross_mean,
        "exit_breakdown": exit_breakdown,
        "loss_drivers": loss_drivers,
        "dominant_loss_driver": (
            max(numeric_drivers, key=numeric_drivers.get) if numeric_drivers else None
        ),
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
    if len(data) != 7:
        raise BacktestError("ambush strategy requires exactly seven manifested ETFs")
    if any(len(instrument.rows) <= SIGNAL_WARMUP_INDEX for instrument in data.values()):
        raise BacktestError("ETF data lacks the frozen signal warm-up")

    all_signals: dict[str, list[bool]] = {}
    all_indicators: dict[str, dict[str, list[float | None]]] = {}
    for code, instrument in data.items():
        signals, indicators = compute_ambush_signals(instrument.rows)
        all_signals[code] = signals
        all_indicators[code] = indicators

    data_horizon = {
        "start_date": min(row.date for item in data.values() for row in item.rows),
        "end_date": max(row.date for item in data.values() for row in item.rows),
        "per_instrument": {
            code: {
                "start_date": item.rows[0].date,
                "end_date": item.rows[-1].date,
                "rows": len(item.rows),
            }
            for code, item in data.items()
        },
    }

    scenarios: dict[str, Any] = {}
    for label, cost_per_side in COST_SCENARIOS:
        benchmarks = {
            code: buy_and_hold(
                instrument.rows,
                start_index=BENCHMARK_ENTRY_INDEX,
                cost_per_side=cost_per_side,
            )
            for code, instrument in data.items()
        }
        benchmark_portfolio = combine_equities(benchmarks)
        instrument_details: dict[str, Any] = {}
        strategy_curves: dict[str, dict[str, float]] = {}
        all_trades: list[dict[str, Any]] = []
        for code, instrument in data.items():
            replay = simulate_ambush(
                instrument.rows,
                all_signals[code],
                atr14=all_indicators[code]["atr14"],
                box_low10=all_indicators[code]["box_low10"],
                cost_per_side=cost_per_side,
            )
            comparison_start = instrument.rows[BENCHMARK_ENTRY_INDEX].date
            strategy_equity = {
                day: value
                for day, value in replay["equity"].items()
                if day >= comparison_start
            }
            trades = []
            for trade in replay["trades"]:
                enriched = {
                    **trade,
                    "instrument_id": code,
                    "etf_name": instrument.etf_name,
                }
                trades.append(enriched)
                all_trades.append(enriched)
            outcome = _attach_outcome_metrics(
                trades,
                strategy_equity,
                benchmarks[code],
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
            instrument_details[code] = outcome
            strategy_curves[code] = strategy_equity

        strategy_portfolio = combine_equities(strategy_curves)
        aggregate = _attach_outcome_metrics(
            all_trades,
            strategy_portfolio,
            benchmark_portfolio,
        )
        aggregate.update(
            {
                "instrument_count": len(instrument_details),
                "trade_count": len(all_trades),
                "instrument_details": instrument_details,
            }
        )
        scenarios[label] = {
            "cost_per_side": cost_per_side,
            "round_trip_cost_estimate": 1.0 - (1.0 - cost_per_side) ** 2,
            "aggregate": aggregate,
            "trades": sorted(
                all_trades,
                key=lambda trade: (trade["entry_date"], trade["instrument_id"]),
            ),
            "portfolio_equity": {
                day: strategy_portfolio[day] for day in sorted(strategy_portfolio)
            },
            "portfolio_buy_and_hold_equity": benchmark_portfolio,
        }

    return {
        "schema_version": "etf-ambush-backtest-v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "research_only": True,
        "manifest": manifest_info,
        "universe": {
            "included": list(data),
            "excluded_close_only_count": len(manifest_info["excluded"]),
            "excluded_close_only": manifest_info["excluded"],
        },
        "data_horizon": data_horizon,
        "rules": {
            "signal_observation": "close[T] and earlier observations only",
            "atr14_method": "simple mean of 14 true ranges including T",
            "volatility_quantile_method": (
                "linear-interpolated inclusive rolling 60-bar 20th percentile of ATR14/close"
            ),
            "entry": {
                "volatility_compression": (
                    "ATR14/close <= inclusive rolling_quantile_60[0.20]"
                ),
                "volume_compression": "MA(volume,5) < MA(volume,20)",
                "long_bias": "close > MA(close,60)",
            },
            "execution": {
                "signal_close_to_next_open": True,
                "earliest_exit_trading_day_after_entry": 1,
                "exit_price": "close",
            },
            "exits": {
                "box_low_window": BOX_LOW_WINDOW,
                "box_low_basis": "signal bar and prior nine observed bars",
                "atr_multiplier": ATR_MULTIPLIER,
                "atr_stop_price": "effective_entry - 2*ATR14_at_entry",
                "trailing_stop_price_distance": "2*ATR14_at_entry from peak close",
                "max_holding_days": MAX_HOLDING_DAYS,
                "holding_day_count": "entry day is day 1",
                "same_day_exit_allowed": False,
                "same_close_exit_precedence": (
                    "STOP_LOSS before TRAILING_STOP before TIME_EXIT"
                ),
            },
            "portfolio_model": "seven independent equal-capital sleeves",
            "buy_and_hold_start": (
                "first executable entry bar after ATR14 and its 60-bar "
                "percentile window are complete"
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
        "# 场内 ETF 低波埋伏波段回测",
        "",
        "## 冻结口径",
        "",
        "- T 日收盘计算 `ATR14/Close` 在含当日 60 日窗口的 20% 分位；分位采用线性插值。",
        "- 同时要求 5 日均量低于 20 日均量，且收盘价高于 60 日均线。",
        "- T+1 下一实际行情行开盘买入；买入当日不可卖，最早从下一实际行情行收盘判定退出。",
        "- ATR14 为 14 日真实波幅简单均值；结构止损箱底取信号日及之前 9 个实际交易行。",
        "- 硬止损、追踪止盈、15 日时间退出均按收盘价；同日多项触发时按 STOP、TRAILING、TIME 顺序。",
        "- 买卖两端均计成本：买入 `open×(1+c)`，卖出 `close×(1-c)`。",
        f"- 数据区间：{result['data_horizon']['start_date']} 至 "
        f"{result['data_horizon']['end_date']}。",
        "",
        "## 总池汇总",
        "",
        "| 单边费率 | 笔数 | 胜率 | 平均盈利 | 平均亏损 | 盈亏比 | 单笔净期望 | 剔除最大2笔盈利 | 累计净收益 | 最大回撤 | 买入持有 | 超额 | 判决 |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for label, _ in COST_SCENARIOS:
        scenario = result["scenarios"][label]
        aggregate = scenario["aggregate"]
        lines.append(
            "| "
            + " | ".join(
                [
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

    base = result["scenarios"][COST_SCENARIOS[0][0]]["aggregate"]
    stress = result["scenarios"][COST_SCENARIOS[1][0]]["aggregate"]
    if (
        base["net_expectancy"] is not None
        and stress["net_expectancy"] is not None
        and base["net_expectancy"] > 0
        and stress["net_expectancy"] > 0
    ):
        verdict = "两档扣费后单笔净期望均为正。"
    elif (
        base["net_expectancy"] is not None
        and stress["net_expectancy"] is not None
        and base["net_expectancy"] <= 0
        and stress["net_expectancy"] <= 0
    ):
        verdict = "两档扣费后单笔净期望均不为正，策略判为负期望。"
    else:
        verdict = "两档费率下判决不一致，存在费率脆弱性。"
    lines.extend(
        [
            "",
            "### 显式判决",
            "",
            f"- {verdict}",
            f"- 两档累计收益分别为 {_pct(base['strategy']['cumulative_return'])}、"
            f"{_pct(stress['strategy']['cumulative_return'])}；同期买入持有分别为 "
            f"{_pct(base['buy_and_hold']['cumulative_return'])}、"
            f"{_pct(stress['buy_and_hold']['cumulative_return'])}。",
            "",
            "## 退出拆解",
            "",
            "| 单边费率 | 退出原因 | 笔数 | 占比 | 平均净收益 | 各笔净收益率求和 |",
            "| ---: | --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for label, _ in COST_SCENARIOS:
        scenario = result["scenarios"][label]
        aggregate = scenario["aggregate"]
        for reason in EXIT_REASONS:
            exit_data = aggregate["exit_breakdown"][reason]
            lines.append(
                f"| {_pct(scenario['cost_per_side'], 3)} | {reason} | "
                f"{exit_data['count']} | {_pct(exit_data['share'])} | "
                f"{_pct(exit_data['mean_net_return'], 3)} | "
                f"{_pct(exit_data['sum_net_return'], 3)} |"
            )

    lines.extend(
        [
            "",
            "### 损耗诊断",
            "",
        ]
    )
    for label, _ in COST_SCENARIOS:
        scenario = result["scenarios"][label]
        aggregate = scenario["aggregate"]
        drivers = aggregate["loss_drivers"]
        lines.append(
            f"- `{_pct(scenario['cost_per_side'], 3)}`："
            f"摩擦拖累 {_pct(drivers['total_friction_drag'], 3)}，"
            f"硬止损负贡献 {_pct(drivers['stop_loss_negative_contribution'], 3)}，"
            f"追踪止损负贡献 "
            f"{_pct(drivers['trailing_stop_negative_contribution'], 3)}，"
            f"时间退出负贡献 {_pct(drivers['time_exit_negative_contribution'], 3)}；"
            f"最大损耗项 `{aggregate['dominant_loss_driver']}`。"
        )

    lines.extend(
        [
            "",
            "## 分标的明细",
            "",
        ]
    )
    for label, _ in COST_SCENARIOS:
        scenario = result["scenarios"][label]
        lines.extend(
            [
                f"### 单边 {_pct(scenario['cost_per_side'], 3)}",
                "",
                "| ETF | 笔数 | 胜率 | 盈亏比 | 单笔净期望 | 剔除前2盈利 | 累计净收益 | 最大回撤 | 买入持有 | 超额 | STOP/TRAIL/TIME |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
            ]
        )
        details = scenario["aggregate"]["instrument_details"]
        for code, item in details.items():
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
            "- 513100 缺失日不补齐，成交与持仓日序均按文件中的真实行情行推进。",
            "- 运行：`python scripts/backtest_etf_ambush.py`",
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
    markdown_path = report_root / "ambush_summary.md"
    json_path = report_root / "ambush_summary.json"
    markdown_path.write_text(
        build_markdown_report(result),
        encoding="utf-8",
        newline="\n",
    )
    json_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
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
        print(f"ETF ambush backtest blocked: {exc}")
        return 2
    for label, _ in COST_SCENARIOS:
        aggregate = result["scenarios"][label]["aggregate"]
        print(
            f"{label}: trades={aggregate['trade_count']}, "
            f"net_expectancy={_pct(aggregate['net_expectancy'], 3)}, "
            f"cumulative={_pct(aggregate['strategy']['cumulative_return'], 3)}, "
            f"verdict={_verdict(aggregate['net_expectancy'])}"
        )
    print(f"report_md={markdown_path.resolve()}")
    print(f"report_json={json_path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
