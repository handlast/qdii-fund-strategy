"""Diagnose the frozen A-group DCA and T baselines without gate changes."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import backtest_external_filter_v1 as external  # noqa: E402

OUTPUT = external.OUTPUT
SUMMARY = OUTPUT / "backtest_summary.json"
REPORT = OUTPUT / "baseline_diagnosis.md"
CHECKSUMS = OUTPUT / "SHA256SUMS"
REGISTRY = ROOT / "data/research/unified_etf_registry.json"
INITIAL_CASH = 100_000.0


def _pct(value: float | None, digits: int = 2) -> str:
    return "NA" if value is None else f"{value:.{digits}%}"


def _num(value: float | None, digits: int = 2) -> str:
    return "NA" if value is None else f"{value:.{digits}f}"


def _drawdown(values: np.ndarray) -> float:
    values = np.asarray(values, dtype=float)
    return float(np.min(values / np.maximum.accumulate(values) - 1.0))


def _registry_names() -> dict[str, str]:
    payload = json.loads(REGISTRY.read_text(encoding="utf-8"))
    names = {str(item["etf_code"]): str(item["etf_name"]) for item in payload["etfs"]}
    if len(names) != 27:
        raise ValueError("expected 27 names in the ETF registry")
    return names


def _assert_close(actual: float | None, expected: float | None, label: str) -> None:
    if actual is None or expected is None:
        if actual is not expected:
            raise AssertionError(f"{label} mismatch: {actual!r} != {expected!r}")
        return
    if not math.isclose(actual, expected, rel_tol=0.0, abs_tol=1e-10):
        raise AssertionError(f"{label} mismatch: {actual!r} != {expected!r}")


def _trade_diagnostics(
    results: list[Any],
    codes: list[str],
    names: dict[str, str],
) -> dict[str, Any]:
    lots: dict[str, deque[list[float]]] = defaultdict(deque)
    buy_cash = Counter()
    sell_net = Counter()
    trade_counts = Counter()
    action_counts = Counter()
    closed: list[dict[str, Any]] = []

    for day in results:
        for trade in day.trades:
            code = str(trade.code)
            trade_counts[code] += 1
            action_counts[trade.action] += 1
            if trade.action == "buy":
                buy_cash[code] += float(trade.amount)
                if trade.shares > 0:
                    lots[code].append(
                        [
                            float(trade.shares),
                            float(trade.amount) / float(trade.shares),
                            pd.Timestamp(trade.date),
                        ]
                    )
                continue
            if trade.action != "sell":
                continue

            sell_net[code] += float(trade.amount)
            remaining = float(trade.shares)
            consumed_cost = 0.0
            weighted_holding_days = 0.0
            sale_date = pd.Timestamp(trade.date)
            while remaining > 1e-12:
                if not lots[code]:
                    raise AssertionError(f"sell without FIFO lot: {code} {trade.date}")
                lot = lots[code][0]
                used = min(remaining, lot[0])
                consumed_cost += used * lot[1]
                weighted_holding_days += used * (sale_date - lot[2]).days
                lot[0] -= used
                remaining -= used
                if lot[0] <= 1e-12:
                    lots[code].popleft()

            pnl = float(trade.amount) - consumed_cost
            closed.append(
                {
                    "code": code,
                    "date": str(trade.date),
                    "shares": float(trade.shares),
                    "pnl": pnl,
                    "holding_days": (
                        weighted_holding_days / float(trade.shares)
                        if trade.shares > 0
                        else 0.0
                    ),
                }
            )

    final_positions = results[-1].positions
    for code in codes:
        open_shares = sum(lot[0] for lot in lots[code])
        final_position = final_positions.get(code)
        expected_shares = 0.0 if final_position is None else final_position.shares
        if not math.isclose(open_shares, expected_shares, rel_tol=0.0, abs_tol=1e-6):
            raise AssertionError(
                f"FIFO lot mismatch for {code}: {open_shares} != {expected_shares}"
            )

    etf_rows = []
    for code in codes:
        final_position = final_positions.get(code)
        final_market_value = (
            0.0 if final_position is None else final_position.market_value
        )
        invested = float(buy_cash[code])
        pnl = float(sell_net[code] + final_market_value - invested)
        etf_rows.append(
            {
                "code": code,
                "name": names[code],
                "trades": int(trade_counts[code]),
                "buys": sum(
                    1
                    for day in results
                    for trade in day.trades
                    if trade.code == code and trade.action == "buy"
                ),
                "sells": sum(
                    1
                    for day in results
                    for trade in day.trades
                    if trade.code == code and trade.action == "sell"
                ),
                "invested": invested,
                "pnl": pnl,
                "roi": pnl / invested if invested > 0 else None,
            }
        )

    total_pnl = sum(row["pnl"] for row in etf_rows)
    expected_total_pnl = float(results[-1].portfolio_value) - INITIAL_CASH
    if not math.isclose(total_pnl, expected_total_pnl, rel_tol=0.0, abs_tol=0.02):
        raise AssertionError(
            f"per-ETF P&L does not reconcile: {total_pnl} != {expected_total_pnl}"
        )

    nonflat = [item for item in closed if abs(item["pnl"]) > 1e-9]
    wins = [item["pnl"] for item in nonflat if item["pnl"] > 0]
    losses = [item["pnl"] for item in nonflat if item["pnl"] < 0]
    sold_shares = sum(item["shares"] for item in closed)
    weighted_days = sum(item["holding_days"] * item["shares"] for item in closed)
    utilization = np.asarray(
        [
            sum(position.market_value for position in day.positions.values())
            / float(day.portfolio_value)
            for day in results
        ],
        dtype=float,
    )
    return {
        "trade_count": sum(action_counts.values()),
        "buy_count": int(action_counts["buy"]),
        "sell_count": int(action_counts["sell"]),
        "win_count": len(wins),
        "loss_count": len(losses),
        "win_rate": len(wins) / len(nonflat) if nonflat else None,
        "profit_loss_ratio": (
            float(np.mean(wins)) / abs(float(np.mean(losses)))
            if wins and losses
            else None
        ),
        "avg_win": float(np.mean(wins)) if wins else None,
        "avg_loss": float(np.mean(losses)) if losses else None,
        "average_holding_days": weighted_days / sold_shares if sold_shares else None,
        "average_position_ratio": float(np.mean(utilization)),
        "max_position_ratio": float(np.max(utilization)),
        "etf_rows": etf_rows,
        "realized_pnl": sum(item["pnl"] for item in closed),
    }


def _dca_year_rows(
    values: np.ndarray,
    days: pd.DatetimeIndex,
) -> list[dict[str, float | int]]:
    rows: list[dict[str, float | int]] = []
    for year in range(2023, 2027):
        positions = np.flatnonzero(days.year == year)
        if not len(positions):
            continue
        first = int(positions[0])
        last = int(positions[-1])
        base = first if year == 2023 else first - 1
        segment = values[base : last + 1]
        rows.append(
            {
                "year": year,
                "days": len(positions),
                "return": float(values[last] / values[base] - 1.0),
                "max_drawdown": _drawdown(segment),
            }
        )
    return rows


def _dca_etf_rows(
    matrix: pd.DataFrame,
    amounts: np.ndarray,
    names: dict[str, str],
) -> list[dict[str, Any]]:
    prices = matrix.to_numpy(dtype=float)
    invested = amounts.sum(axis=0)
    shares = (amounts / prices).sum(axis=0)
    final_values = shares * prices[-1]
    net_pnl = final_values - invested
    rows = []
    for column, code in enumerate(matrix.columns):
        rows.append(
            {
                "code": str(code),
                "name": names[str(code)],
                "invested": float(invested[column]),
                "pnl": float(net_pnl[column]),
                "dca_return": (
                    float(net_pnl[column] / invested[column])
                    if invested[column] > 0
                    else None
                ),
                "price_return": float(prices[-1, column] / prices[0, column] - 1.0),
                "max_drawdown": _drawdown(prices[:, column]),
            }
        )
    return rows


def _render_report(
    summary: dict[str, Any],
    t_result: dict[str, Any],
    dca_years: list[dict[str, float | int]],
    dca_etfs: list[dict[str, Any]],
) -> str:
    years = (
        pd.Timestamp(summary["end"]) - pd.Timestamp(summary["start"])
    ).days / 365.25
    annual_triggers = t_result["trade_count"] / years
    best = sorted(
        t_result["etf_rows"],
        key=lambda row: (
            row["roi"] is not None,
            row["roi"] if row["roi"] is not None else -math.inf,
            row["code"],
        ),
        reverse=True,
    )[:5]
    worst = sorted(
        t_result["etf_rows"],
        key=lambda row: (
            row["roi"] is None,
            row["roi"] if row["roi"] is not None else math.inf,
            row["code"],
        ),
    )[:5]
    most_triggered = sorted(
        t_result["etf_rows"], key=lambda row: (-row["trades"], row["code"])
    )[:5]
    least_triggered = sorted(
        t_result["etf_rows"], key=lambda row: (row["trades"], row["code"])
    )[:5]
    industry_drag = sorted(dca_etfs, key=lambda row: (row["pnl"], row["code"]))[:5]
    negative_years = [str(row["year"]) for row in dca_years if float(row["return"]) < 0]

    lines = [
        "# A 组基线只读诊断",
        "",
        "研究用途；未改变 `BACKTEST_CREDIBILITY_BLOCKED`、Gate、生产状态、"
        "冻结权重、人工金标或 `positions.db`。",
        "",
        f"区间：`{summary['start']}` 至 `{summary['end']}`；"
        f"27 只 ETF，{summary['trading_days']} 个交易日。",
        "价格：新浪未复权 ETF 收盘价，不含分红；V2/policy 数据为回溯产物，"
        "本报告只诊断原 A 组，不评价外挂过滤。",
        "",
        "## T 引擎（A 组）",
        "",
        "| 指标 | 数值 | 口径 |",
        "|---|---:|---|",
        f"| 区间总收益 | {_pct(summary['t']['A']['metrics']['total_return'])} | "
        "组合时间加权 |",
        f"| 年化收益 | {_pct(summary['t']['A']['metrics']['annual_return'])} | "
        "组合时间加权 |",
        f"| 总交易次数 | {t_result['trade_count']:,} 次 | "
        f"买入 {t_result['buy_count']:,}、卖出 {t_result['sell_count']:,} |",
        f"| 年均触发频率 | {annual_triggers:.2f} 次/年 | "
        f"{t_result['trade_count']:,} 次 ÷ {years:.4f} 年，27 只合计 |",
        f"| 胜率 | {_pct(t_result['win_rate'])} | "
        f"已实现卖出事件，盈利 {t_result['win_count']} / "
        f"亏损 {t_result['loss_count']} |",
        f"| 盈亏比 | {_num(t_result['profit_loss_ratio'])} | "
        "平均盈利卖出 P&L ÷ 平均亏损卖出 P&L 绝对值；含买卖费用 |",
        f"| 平均持仓天数 | {_num(t_result['average_holding_days'], 1)} 天 | "
        "FIFO 已售份额加权自然日 |",
        f"| 平均仓位占比 | {_pct(t_result['average_position_ratio'])} | "
        "每日持仓市值 ÷ 组合资产，全样本平均 |",
        "",
        "单只 ETF 收益按 `(卖出净额 + 期末持仓市值 - 累计买入现金) ÷ "
        "累计买入现金` 计算。",
        "",
        "### 触发次数最多 Top-5",
        "",
        "| 排名 | ETF | 交易次数 | 买入 / 卖出 |",
        "|---:|---|---:|---:|",
    ]
    for rank, row in enumerate(most_triggered, 1):
        lines.append(
            f"| {rank} | {row['name']} (`{row['code']}`) | {row['trades']} | "
            f"{row['buys']} / {row['sells']} |"
        )
    lines += [
        "",
        "### 触发次数最少 Top-5",
        "",
        "| 排名 | ETF | 交易次数 | 买入 / 卖出 |",
        "|---:|---|---:|---:|",
    ]
    for rank, row in enumerate(least_triggered, 1):
        lines.append(
            f"| {rank} | {row['name']} (`{row['code']}`) | {row['trades']} | "
            f"{row['buys']} / {row['sells']} |"
        )
    lines += [
        "",
        "### 单只收益最好 Top-5",
        "",
        "| 排名 | ETF | 净盈亏 | 累计买入 | 投入口径收益 | 交易次数 |",
        "|---:|---|---:|---:|---:|---:|",
    ]
    for rank, row in enumerate(best, 1):
        lines.append(
            f"| {rank} | {row['name']} (`{row['code']}`) | "
            f"{row['pnl']:,.2f} | {row['invested']:,.2f} | "
            f"{_pct(row['roi'])} | {row['trades']} |"
        )
    lines += [
        "",
        "### 单只收益最差 Top-5",
        "",
        "| 排名 | ETF | 净盈亏 | 累计买入 | 投入口径收益 | 交易次数 |",
        "|---:|---|---:|---:|---:|---:|",
    ]
    for rank, row in enumerate(worst, 1):
        lines.append(
            f"| {rank} | {row['name']} (`{row['code']}`) | "
            f"{row['pnl']:,.2f} | {row['invested']:,.2f} | "
            f"{_pct(row['roi'])} | {row['trades']} |"
        )
    lines += [
        "",
        "## DCA 基线（A 组）",
        "",
        f"冻结摘要：区间收益 {_pct(summary['dca']['A']['metrics']['total_return'])}，"
        f"年化 {_pct(summary['dca']['A']['metrics']['annual_return'])}，"
        f"最大回撤 {_pct(summary['dca']['A']['metrics']['max_drawdown'])}。",
        "",
        "| 年份 | 交易日数 | 组合收益 | 年内最大回撤 |",
        "|---|---:|---:|---:|",
    ]
    for row in dca_years:
        suffix = "（截至 11-27）" if row["year"] == 2026 else ""
        lines.append(
            f"| {row['year']}{suffix} | {row['days']} | "
            f"{_pct(float(row['return']))} | {_pct(float(row['max_drawdown']))} |"
        )
    lines += [
        "",
        "年度收益以每年最后一个交易日对上年末时间加权指数计算；2026 为不完整年度。"
        "年内回撤包含上年末起点。",
        "",
        "### 拖累最大的 Top-5 行业 ETF",
        "",
        "| 排名 | 行业 ETF | 净盈亏贡献 | 累计投入 | 投入口径收益 | "
        "价格区间收益 | 区间最大回撤 |",
        "|---:|---|---:|---:|---:|---:|---:|",
    ]
    for rank, row in enumerate(industry_drag, 1):
        lines.append(
            f"| {rank} | {row['name']} (`{row['code']}`) | "
            f"{row['pnl']:,.2f} | {row['invested']:,.2f} | "
            f"{_pct(row['dca_return'])} | {_pct(row['price_return'])} | "
            f"{_pct(row['max_drawdown'])} |"
        )
    lines += [
        "",
        "拖累按各 ETF `期末持仓市值 - 累计投入` 的净盈亏贡献从低到高排序；"
        "区间最大回撤使用未复权 ETF 收盘价，不含分红。",
        "",
        "## 诊断结论",
        "",
        f"- T 引擎在 {years:.2f} 年内只取得 "
        f"{_pct(summary['t']['A']['metrics']['total_return'])}；"
        f"平均仓位仅 {_pct(t_result['average_position_ratio'])}，"
        f"执行 {t_result['trade_count']:,} 次交易。",
        f"- T 的卖出事件胜率为 {_pct(t_result['win_rate'])}，"
        f"盈亏比为 {_num(t_result['profit_loss_ratio'])}；"
        f"平均持仓 {_num(t_result['average_holding_days'], 1)} 个自然日。",
        f"- DCA 的累计亏损主要发生在 {'、'.join(negative_years)} 年；"
        f"{', '.join(str(row['year']) for row in dca_years)} 年组合收益分别为 "
        + "、".join(_pct(float(row["return"])) for row in dca_years)
        + "。",
        f"- DCA 拖累最大的行业 ETF 为 {industry_drag[0]['name']}，"
        f"净盈亏贡献 {industry_drag[0]['pnl']:,.2f}。",
        "",
    ]
    return "\n".join(lines)


def _write_checksums() -> list[Path]:
    files = sorted(
        path
        for path in OUTPUT.iterdir()
        if path.is_file() and path.name != CHECKSUMS.name
    )
    lines = [
        "# SHA-256 for report artifacts; this manifest excludes itself.",
        *[f"{external.sha256(path)}  {path.name}" for path in files],
    ]
    CHECKSUMS.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=REPORT,
        help=f"diagnostic Markdown path (default: {REPORT})",
    )
    args = parser.parse_args()

    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    names = _registry_names()
    matrix, rows, nav = external.load_inputs()
    codes = [str(code) for code in matrix.columns]
    if set(codes) != set(names):
        raise AssertionError("ETF matrix and registry membership differ")

    base_amounts = external.prepare_dca(matrix)
    dca_values = external.dca_curve(matrix.to_numpy(dtype=float), base_amounts)
    dca_metrics = external.metrics(dca_values, matrix.index)
    dca_years = _dca_year_rows(dca_values, matrix.index)
    if not math.isclose(
        math.prod(1.0 + float(row["return"]) for row in dca_years) - 1.0,
        dca_metrics["total_return"],
        rel_tol=0.0,
        abs_tol=1e-10,
    ):
        raise AssertionError("annual DCA returns do not reconcile to total return")

    t_results, _, _ = external.run_t(nav, rows, mode="A")
    t_metrics = external.t_metrics(t_results)
    if len(t_results) != int(summary["trading_days"]):
        raise AssertionError("T baseline trading-day count changed")
    for name in external.METRICS:
        _assert_close(
            t_metrics[name],
            summary["t"]["A"]["metrics"][name],
            f"T {name}",
        )
        _assert_close(
            dca_metrics[name],
            summary["dca"]["A"]["metrics"][name],
            f"DCA {name}",
        )

    t_result = _trade_diagnostics(t_results, codes, names)
    dca_etfs = _dca_etf_rows(matrix, base_amounts, names)
    report = _render_report(summary, t_result, dca_years, dca_etfs)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report + "\n", encoding="utf-8")
    files = _write_checksums()
    print(f"Report: {args.output}")
    print(f"Checksums: {CHECKSUMS}")
    print(f"Artifacts: {len(files)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
