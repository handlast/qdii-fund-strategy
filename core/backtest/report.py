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
    print(f"  期间: {results[0].month} ~ {results[-1].month}")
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

    # 月度汇总
    print(f"\n  {'月份':<10} {'策略':>8} {'基准':>8} {'超额':>8} {'状态':>8} {'候选':>6}")
    print(f"  {'-'*55}")

    strategy_rets = []
    benchmark_rets = []

    for r in results:
        s_ret = r.strategy_return * 100
        b_ret = r.benchmark_return * 100
        excess = s_ret - b_ret
        strategy_rets.append(r.strategy_return)
        benchmark_rets.append(r.benchmark_return)

        print(f"  {r.month:<10} {s_ret:>+7.2f}% {b_ret:>+7.2f}% {excess:>+7.2f}% {r.regime:>8} {r.n_candidates:>5}")

    # 统计
    s_arr = np.array(strategy_rets)
    b_arr = np.array(benchmark_rets)
    excess_arr = s_arr - b_arr

    print(f"\n  {'统计':<10} {'策略':>8} {'基准':>8} {'超额':>8}")
    print(f"  {'-'*40}")

    # 累计收益
    s_cum = (1 + s_arr).prod() - 1
    b_cum = (1 + b_arr).prod() - 1
    print(f"  {'累计收益':<10} {s_cum*100:>+7.2f}% {b_cum*100:>+7.2f}% {(s_cum-b_cum)*100:>+7.2f}%")

    # 年化收益
    n_months = len(results)
    s_ann = (1 + s_cum) ** (12 / max(n_months, 1)) - 1
    b_ann = (1 + b_cum) ** (12 / max(n_months, 1)) - 1
    print(f"  {'年化收益':<10} {s_ann*100:>+7.2f}% {b_ann*100:>+7.2f}% {(s_ann-b_ann)*100:>+7.2f}%")

    # 月度胜率
    win_rate = (excess_arr > 0).mean()
    print(f"  {'月度胜率':<10} {win_rate*100:>7.1f}%")

    # 最大超额回撤
    excess_cum = np.cumprod(1 + excess_arr)
    peak = np.maximum.accumulate(excess_cum)
    dd = (excess_cum - peak) / peak
    max_dd = float(np.min(dd))
    print(f"  {'超额最大回撤':<10} {max_dd*100:>+7.2f}%")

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
        print(f"\n  {r.month} → {return_month} (信号行业: {', '.join(sorted(sectors)) if sectors else 'N/A'})")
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
        summary_rows.append({
            "month": r.month,
            "strategy_return": r.strategy_return,
            "benchmark_return": r.benchmark_return,
            "excess_return": r.strategy_return - r.benchmark_return,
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
        s_rets = [r.strategy_return for r in results]
        b_rets = [r.benchmark_return for r in results]
        excess = [s - b for s, b in zip(s_rets, b_rets)]

        s_cum = np.prod([1 + r for r in s_rets]) - 1
        b_cum = np.prod([1 + r for r in b_rets]) - 1
        n_months = len(results)
        s_ann = (1 + s_cum) ** (12 / max(n_months, 1)) - 1

        rows.append({
            "strategy": name,
            "months": n_months,
            "cum_return": round(s_cum * 100, 2),
            "ann_return": round(s_ann * 100, 2),
            "excess_cum": round((s_cum - b_cum) * 100, 2),
            "win_rate": round(sum(1 for e in excess if e > 0) / max(len(excess), 1) * 100, 1),
            "max_excess_dd": round(_max_drawdown(excess) * 100, 2),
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
