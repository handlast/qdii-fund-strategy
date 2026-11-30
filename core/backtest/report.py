"""报告模块：汇总表、基金明细、CSV输出、策略对比。"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from core.backtest.engine import BacktestConfig, MonthResult

log = logging.getLogger(__name__)


def _result_metadata(result: MonthResult) -> dict[str, object]:
    metadata = getattr(result, "metadata", {})
    return metadata if isinstance(metadata, dict) else {}


def _text_state(result: MonthResult, key: str, default: str) -> str:
    value = getattr(result, key, None)
    if value is None:
        value = _result_metadata(result).get(key)
    return str(value) if value not in (None, "") else default


def _bool_state(result: MonthResult, key: str, default: bool) -> bool:
    value = getattr(result, key, None)
    if value is None:
        value = _result_metadata(result).get(key)
    return value if isinstance(value, bool) else default


def _report_state(result: MonthResult) -> dict[str, object]:
    return {
        "backtest_credibility": _text_state(result, "backtest_credibility", "blocked"),
        "source_approval_status": _text_state(result, "source_approval_status", "not_approved"),
        "gate_unlock": _bool_state(result, "gate_unlock", False),
        "production_allowed": _bool_state(result, "production_allowed", False),
        "research_only": _bool_state(result, "research_only", True),
    }


def _format_bool(value: bool) -> str:
    return "true" if value else "false"


def _state_values(results: list[MonthResult], key: str) -> str:
    values = {_report_state(r)[key] for r in results}
    return ", ".join(
        _format_bool(value) if isinstance(value, bool) else str(value)
        for value in sorted(values, key=str)
    )


def _selected_nav_basis_rows(result: MonthResult) -> list[dict[str, object]]:
    rows = getattr(result, "selected_fund_nav_basis", None)
    if rows is None:
        rows = _result_metadata(result).get("selected_fund_nav_basis")
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def _basis_counts(result: MonthResult, count_key: str, row_key: str) -> dict[str, int]:
    metadata = _result_metadata(result)
    raw_counts = metadata.get(count_key)
    counts: dict[str, int] = {}
    if isinstance(raw_counts, dict):
        for key, value in raw_counts.items():
            label = str(key or "")
            if not label:
                continue
            try:
                count = int(value)
            except (TypeError, ValueError):
                count = 1
            counts[label] = counts.get(label, 0) + count
        return counts

    for row in _selected_nav_basis_rows(result):
        label = str(row.get(row_key) or "")
        if label:
            counts[label] = counts.get(label, 0) + 1
    return counts


def _merged_basis_counts(results: list[MonthResult], count_key: str, row_key: str) -> dict[str, int]:
    merged: dict[str, int] = {}
    for result in results:
        for key, count in _basis_counts(result, count_key, row_key).items():
            merged[key] = merged.get(key, 0) + count
    return merged


def _format_counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{key}:{counts[key]}" for key in sorted(counts))


def _finite_float(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def _format_pct(value: object) -> str:
    number = _finite_float(value)
    return "N/A" if number is None else f"{number * 100:+.2f}%"


def _csv_number(value: object) -> float | str:
    number = _finite_float(value)
    return "N/A" if number is None else number


def _result_return_month(result: MonthResult) -> str:
    if result.selected_funds:
        return str(result.selected_funds[0].return_month)
    holding_month = _result_metadata(result).get("holding_month")
    return str(holding_month) if holding_month not in (None, "") else "N/A"


def _compound_return(values: list[object]) -> float | None:
    numbers = [_finite_float(value) for value in values]
    if not numbers or any(value is None for value in numbers):
        return None
    return float(np.prod(1 + np.asarray(numbers, dtype=float)) - 1)


def _annualized_return(cumulative: float | None, periods: int) -> float | None:
    if cumulative is None or periods <= 0 or 1 + cumulative < 0:
        return None
    return float((1 + cumulative) ** (12 / periods) - 1)


def _nav_basis_summary(results: list[MonthResult]) -> str:
    parts = []
    for label, count_key, row_key in (
        ("return_basis", "return_basis_counts", "return_basis"),
        ("nav_basis_used", "nav_basis_used_counts", "nav_basis_used"),
        ("degraded_reason", "degraded_reason_counts", "degraded_reason"),
    ):
        counts = _merged_basis_counts(results, count_key, row_key)
        if counts:
            parts.append(f"{label}={_format_counts(counts)}")
    return "; ".join(parts)


def _nav_basis_by_code(result: MonthResult) -> dict[str, dict[str, object]]:
    rows_by_code: dict[str, dict[str, object]] = {}
    for row in _selected_nav_basis_rows(result):
        code = str(row.get("code") or "")
        if code:
            rows_by_code[code] = row
    return rows_by_code


def print_summary(results: list[MonthResult], config: BacktestConfig) -> None:
    """打印回测汇总表。"""
    if not results:
        print("无回测结果")
        return

    print(f"\n{'='*70}")
    print(f"  {config.name} — 回测汇总")
    print(f"{'='*70}")
    print(
        f"  信号月: {results[0].month} ~ {results[-1].month} | "
        f"收益月: {_result_return_month(results[0])} ~ {_result_return_month(results[-1])}"
    )
    print(f"  选基: Top-{config.top_k}, 成本: {config.cost_bps}bps")
    print(
        "  Credibility: "
        f"backtest_credibility={_state_values(results, 'backtest_credibility')}, "
        f"source_approval_status={_state_values(results, 'source_approval_status')}"
    )
    print(
        "  Gate: "
        f"gate_unlock={_state_values(results, 'gate_unlock')}, "
        f"production_allowed={_state_values(results, 'production_allowed')}, "
        f"research_only={_state_values(results, 'research_only')}"
    )
    nav_summary = _nav_basis_summary(results)
    if nav_summary:
        print(f"  NAV basis: {nav_summary}")
    print(f"{'='*70}")

    # 月度汇总：决策发生在信号月，收益属于下一个持有月。
    print(f"\n  {'信号月':<10} {'收益月':<10} {'策略':>8} {'基准':>8} {'超额':>8} {'状态':>8} {'候选':>6}")
    print(f"  {'-'*67}")

    strategy_rets: list[object] = []
    benchmark_rets: list[object] = []

    for r in results:
        strategy = _finite_float(r.strategy_return)
        benchmark = _finite_float(r.benchmark_return)
        excess = strategy - benchmark if strategy is not None and benchmark is not None else None
        strategy_rets.append(r.strategy_return)
        benchmark_rets.append(r.benchmark_return)

        print(
            f"  {r.month:<10} {_result_return_month(r):<10} "
            f"{_format_pct(strategy):>8} {_format_pct(benchmark):>8} "
            f"{_format_pct(excess):>8} {r.regime:>8} {r.n_candidates:>5}"
        )

    # 统计
    s_cum = _compound_return(strategy_rets)
    b_cum = _compound_return(benchmark_rets)
    excess_cum = (
        s_cum - b_cum
        if s_cum is not None and b_cum is not None
        else None
    )

    print(f"\n  {'统计':<10} {'策略':>8} {'基准':>8} {'超额':>8}")
    print(f"  {'-'*40}")

    # 累计收益
    print(
        f"  {'累计收益':<10} {_format_pct(s_cum):>8} {_format_pct(b_cum):>8} "
        f"{_format_pct(excess_cum):>8}"
    )

    # 年化收益
    n_months = len(results)
    s_ann = _annualized_return(s_cum, n_months)
    b_ann = _annualized_return(b_cum, n_months)
    excess_ann = s_ann - b_ann if s_ann is not None and b_ann is not None else None
    print(
        f"  {'年化收益':<10} {_format_pct(s_ann):>8} {_format_pct(b_ann):>8} "
        f"{_format_pct(excess_ann):>8}"
    )

    # 月度胜率
    finite_pairs = all(
        _finite_float(s) is not None and _finite_float(b) is not None
        for s, b in zip(strategy_rets, benchmark_rets)
    )
    if finite_pairs:
        excess_arr = np.asarray(strategy_rets, dtype=float) - np.asarray(benchmark_rets, dtype=float)
        win_rate = float((excess_arr > 0).mean())
    else:
        excess_arr = np.asarray([], dtype=float)
        win_rate = None
    win_text = "N/A" if win_rate is None else f"{win_rate * 100:>7.1f}%"
    print(f"  {'月度胜率':<10} {win_text}")

    # 最大超额回撤
    if finite_pairs and len(excess_arr):
        excess_curve = np.cumprod(1 + excess_arr)
        peak = np.maximum.accumulate(excess_curve)
        max_dd = float(np.min((excess_curve - peak) / peak))
    else:
        max_dd = None
    print(f"  {'超额最大回撤':<10} {_format_pct(max_dd):>8}")

    print(f"{'='*70}\n")


def print_fund_details(results: list[MonthResult]) -> None:
    """打印每只基金的明细。"""
    if not results:
        return

    print(f"\n  ── 基金明细 ─────────────────────────────────")

    for r in results:
        if not r.selected_funds:
            continue

        sectors = set()
        for f in r.selected_funds:
            if f.sector:
                sectors.add(f.sector)

        # 从 fund_detail 获取 return_month
        return_month = r.selected_funds[0].return_month if r.selected_funds else "?"
        print(
            f"\n  信号月: {r.month} | 收益月: {return_month} "
            f"(信号行业: {', '.join(sorted(sectors)) if sectors else 'N/A'})"
        )
        print(f"  {'#':<3} {'代码':<8} {'名称':<30} {'行业':<8} {'质量分':>6} {'仓位':>5} {'涨幅':>8} {'重仓股'}")
        print(f"  {'-'*100}")

        for i, f in enumerate(r.selected_funds, 1):
            name = f.name[:28] if len(f.name) > 28 else f.name
            sector = f.sector or ""
            print(f"  {i:<3} {f.code:<8} {name:<30} {sector:<8} {f.quality_score:>6.3f} {f.position_pct*100:>4.0f}% {f.forward_return:>+7.2f}% {f.top_holdings[:40]}")


def save_csv(results: list[MonthResult], out_dir: Path | str) -> None:
    """保存回测结果到CSV。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 月度汇总
    summary_rows = []
    for r in results:
        state = _report_state(r)
        strategy_return = _csv_number(r.strategy_return)
        benchmark_return = _csv_number(r.benchmark_return)
        strategy_number = _finite_float(r.strategy_return)
        benchmark_number = _finite_float(r.benchmark_return)
        excess_return = (
            _csv_number(strategy_number - benchmark_number)
            if strategy_number is not None and benchmark_number is not None
            else "N/A"
        )
        summary_rows.append({
            "month": r.month,
            "signal_month": r.month,
            "return_month": _result_return_month(r),
            "strategy_return": strategy_return,
            "benchmark_return": benchmark_return,
            "excess_return": excess_return,
            "regime": r.regime,
            "n_candidates": r.n_candidates,
            "n_selected": len(r.selected_funds),
            "backtest_credibility": state["backtest_credibility"],
            "source_approval_status": state["source_approval_status"],
            "gate_unlock": state["gate_unlock"],
            "production_allowed": state["production_allowed"],
            "research_only": state["research_only"],
            "return_basis": _format_counts(_basis_counts(r, "return_basis_counts", "return_basis")),
            "nav_basis_used": _format_counts(_basis_counts(r, "nav_basis_used_counts", "nav_basis_used")),
            "degraded_reason": _format_counts(_basis_counts(r, "degraded_reason_counts", "degraded_reason")),
        })

    if summary_rows:
        df = pd.DataFrame(summary_rows)
        path = out_dir / "summary.csv"
        df.to_csv(path, index=False, encoding="utf-8-sig")
        log.info("保存: %s", path)

    # 基金明细
    detail_rows = []
    for r in results:
        basis_by_code = _nav_basis_by_code(r)
        for f in r.selected_funds:
            row = {
                "signal_month": f.signal_month,
                "return_month": f.return_month,
                "code": f.code,
                "name": f.name,
                "sector": f.sector,
                "quality_score": f.quality_score,
                "position_pct": f.position_pct,
                "forward_return": f.forward_return,
                "top_holdings": f.top_holdings,
                "score_status": f.score_status,
                "route": f.route,
                "model_id": f.model_id,
                "reason_codes": ",".join(f.reason_codes),
                "valid_factors": ",".join(f.valid_factors),
                "not_applicable_factors": ",".join(f.not_applicable_factors),
                "missing_factors": ",".join(f.missing_factors),
            }
            basis = basis_by_code.get(str(f.code))
            if basis:
                for key in ("return_basis", "nav_basis_used", "degraded_reason"):
                    value = basis.get(key)
                    if value not in (None, ""):
                        row[key] = value
                if isinstance(basis.get("research_only"), bool):
                    row["basis_research_only"] = basis["research_only"]
                if isinstance(basis.get("production_allowed"), bool):
                    row["basis_production_allowed"] = basis["production_allowed"]
            detail_rows.append(row)

    if detail_rows:
        df = pd.DataFrame(detail_rows)
        path = out_dir / "fund_details.csv"
        df.to_csv(path, index=False, encoding="utf-8-sig")
        log.info("保存: %s", path)


def compare_strategies(
    results_list: list[list[MonthResult]],
    names: list[str],
) -> pd.DataFrame:
    """对比多个策略。"""
    rows = []
    for results, name in zip(results_list, names):
        if not results:
            continue
        s_rets: list[object] = [r.strategy_return for r in results]
        b_rets: list[object] = [r.benchmark_return for r in results]
        pairs_complete = all(
            _finite_float(s) is not None and _finite_float(b) is not None
            for s, b in zip(s_rets, b_rets)
        )
        excess = [
            float(s) - float(b)
            for s, b in zip(s_rets, b_rets)
            if _finite_float(s) is not None and _finite_float(b) is not None
        ]

        s_cum = _compound_return(s_rets)
        b_cum = _compound_return(b_rets) if pairs_complete else None
        n_months = len(results)
        s_ann = _annualized_return(s_cum, n_months)

        rows.append({
            "strategy": name,
            "months": n_months,
            "cum_return": round(s_cum * 100, 2) if s_cum is not None else np.nan,
            "ann_return": round(s_ann * 100, 2) if s_ann is not None else np.nan,
            "excess_cum": (
                round((s_cum - b_cum) * 100, 2)
                if s_cum is not None and b_cum is not None
                else np.nan
            ),
            "win_rate": (
                round(sum(1 for e in excess if e > 0) / len(excess) * 100, 1)
                if pairs_complete and excess
                else np.nan
            ),
            "max_excess_dd": round(_max_drawdown(excess) * 100, 2) if pairs_complete and excess else np.nan,
        })

    return pd.DataFrame(rows)


def _max_drawdown(returns: list[float]) -> float:
    """计算最大回撤。"""
    if not returns:
        return 0.0
    cum = np.cumprod([1 + r for r in returns])
    peak = np.maximum.accumulate(cum)
    dd = (cum - peak) / peak
    return float(np.min(dd))
