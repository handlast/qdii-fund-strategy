"""Retrospective, research-only ETF replay with an external signal filter.

ETF close is an unadjusted exchange price adapted to the existing engines' NAV
interface; it is not fund NAV and excludes distributions. Historical model and
policy extractions were produced retrospectively, so publication-date windows
do not establish point-in-time availability. No Gate state is changed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.config import BacktestConfig, StrategySpec  # noqa: E402
from core.trading import engine  # noqa: E402
from scripts import build_etf_daily_state as source  # noqa: E402
from strategies import daily_strategy  # noqa: E402

OUTPUT = ROOT / "reports/external_filter_v1"
START, END = "2023-01-03", "2026-11-27"
SIMULATIONS = 200
SEED = 20261130
KINDS = ("blocked", "half", "boost")
METRICS = ("total_return", "annual_return", "sharpe", "max_drawdown", "calmar")


def dca_action(state: dict[str, Any] | None) -> str | None:
    if not state:
        return None
    if state.get("laya_risk_flag_005_14d") is True:
        return "blocked"
    trend = state.get("laya_trend_net_14d")
    if trend is not None and trend < 0:
        return "half"
    evidence = state.get("laya_evidence_mean_14d")
    if (
        state.get("policy_ignited_14d") is True
        and evidence is not None
        and evidence >= 3.5
        and trend is not None
        and trend > 0
    ):
        return "boost"
    return None


def filter_t_signal(signal: Any, block: bool) -> Any:
    if block and signal.action == "buy":
        return replace(
            signal, action="hold", amount=0.0, reason="external risk: buy blocked"
        )
    return signal


def signal_available(row: dict[str, Any] | None) -> bool:
    return bool(row) and row.get("laya_risk_prob_max_14d") is not None


def metrics(values: np.ndarray, days: pd.DatetimeIndex) -> dict[str, float | None]:
    values = np.asarray(values, dtype=float)
    if len(values) != len(days) or len(values) < 2 or np.any(values <= 0):
        raise ValueError("invalid portfolio value curve")
    total = float(values[-1] / values[0] - 1.0)
    years = (days[-1] - days[0]).days / 365.25
    annual = float((values[-1] / values[0]) ** (1.0 / years) - 1.0)
    daily = values[1:] / values[:-1] - 1.0
    std = float(np.std(daily, ddof=1))
    sharpe = float(np.mean(daily) / std * math.sqrt(252)) if std > 0 else None
    drawdown = float(np.min(values / np.maximum.accumulate(values) - 1.0))
    calmar = annual / abs(drawdown) if drawdown < 0 else None
    return dict(
        total_return=total,
        annual_return=annual,
        sharpe=sharpe,
        max_drawdown=drawdown,
        calmar=calmar,
    )


def dca_curve(prices: np.ndarray, amounts: np.ndarray) -> np.ndarray:
    shares = np.cumsum(amounts / prices, axis=0)
    values = shares * prices
    portfolio = values.sum(axis=1)
    flows = amounts.sum(axis=1)
    previous = portfolio[:-1]
    if np.any(previous <= 0):
        raise ValueError("DCA portfolio has no prior invested value")
    returns = (portfolio[1:] - flows[1:]) / previous
    if np.any(returns <= 0):
        raise ValueError("invalid DCA time-weighted return")
    return np.concatenate(([1.0], np.cumprod(returns)))


def placebo_actions(
    pool: list[tuple[int, int]], counts: dict[str, int], rng: np.random.Generator
) -> dict[tuple[int, int], str]:
    total = sum(counts.values())
    if total > len(pool):
        raise ValueError("not enough nonempty DCA opportunities for matched placebo")
    chosen = rng.choice(len(pool), size=total, replace=False)
    labels = [kind for kind in KINDS for _ in range(counts.get(kind, 0))]
    rng.shuffle(labels)
    return {pool[int(i)]: kind for i, kind in zip(chosen, labels, strict=True)}


def dca_amounts(base: np.ndarray, actions: dict[tuple[int, int], str]) -> np.ndarray:
    result = base.copy()
    for key, action in actions.items():
        result[key] *= {"blocked": 0.0, "half": 0.5, "boost": 1.5}[action]
    return result


def load_inputs() -> tuple[
    pd.DataFrame, dict[tuple[str, str], dict[str, Any]], dict[str, pd.DataFrame]
]:
    prices = pd.read_csv(source.PRICES, dtype={"etf_code": str}, parse_dates=["date"])
    if prices.duplicated(["date", "etf_code"]).any():
        raise ValueError("duplicate ETF price")
    matrix = prices.pivot(index="date", columns="etf_code", values="close").sort_index()
    matrix = matrix.loc[START:END]
    if (
        len(matrix.columns) != 27
        or matrix.isna().any().any()
        or (matrix <= 0).any().any()
    ):
        raise ValueError("expected a complete 27-ETF close-price panel")
    if (
        matrix.index[0].strftime("%Y-%m-%d") != START
        or matrix.index[-1].strftime("%Y-%m-%d") != END
    ):
        raise ValueError("ETF price panel date range mismatch")
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for row in source.read_jsonl(source.STATE):
        key = (str(row["etf_code"]), str(row["date"]))
        if key in rows:
            raise ValueError(f"duplicate ETF state key: {key}")
        rows[key] = row
    nav = {}
    for code in matrix.columns:
        # The engine's NAV interface is an execution-price adapter, not a NAV claim.
        frame = pd.DataFrame({"date": matrix.index, "nav": matrix[code].to_numpy()})
        frame.attrs["source_metadata"] = {
            "source_id": "sina_unadjusted_etf_market_close",
            "source_version": "2026-11-30",
            "price_basis": "unadjusted_market_close_not_fund_nav",
        }
        nav[str(code)] = frame
    return matrix, rows, nav


def prepare_dca(matrix: pd.DataFrame) -> np.ndarray:
    # CLI defaults in daily_strategy.py are 10/20, dynamic, one-day score lag.
    cfg = BacktestConfig(min_dynamic_amount=10.0, max_dynamic_amount=20.0)
    spec = StrategySpec(name="QDII保守动态10-20", mode="dynamic")
    amounts = []
    for code in matrix.columns:
        frame = pd.DataFrame({"date": matrix.index, "nav": matrix[code].to_numpy()})
        scored = daily_strategy.prepare_scored_for_config(frame, cfg)
        _, trades = daily_strategy.run_strategy(scored, spec, cfg)
        amounts.append(trades["amount"].to_numpy(dtype=float))
    return np.column_stack(amounts)


def build_dca_actions(
    matrix: pd.DataFrame, rows: dict[tuple[str, str], dict[str, Any]], base: np.ndarray
) -> tuple[dict[tuple[int, int], str], list[tuple[int, int]]]:
    actions: dict[tuple[int, int], str] = {}
    pool: list[tuple[int, int]] = []
    # DCA executes at today's close; use the prior trading day's published state.
    for i in range(1, len(matrix.index)):
        day = matrix.index[i - 1].strftime("%Y-%m-%d")
        for j, code in enumerate(matrix.columns):
            row = rows.get((str(code), day))
            if base[i, j] > 0 and signal_available(row):
                pool.append((i, j))
                action = dca_action(row)
                if action:
                    actions[i, j] = action
    return actions, pool


def run_t(
    nav: dict[str, pd.DataFrame],
    rows: dict[tuple[str, str], dict[str, Any]],
    *,
    mode: str,
    selected: set[tuple[str, str]] | None = None,
    target: int | None = None,
) -> tuple[list[Any], list[tuple[str, str]], list[tuple[str, str]]]:
    original = engine.generate_t_signal
    candidates: list[tuple[str, str]] = []
    blocked: list[tuple[str, str]] = []

    def filtered(*args: Any, **kwargs: Any) -> Any:
        signal = original(*args, **kwargs)
        key = (str(signal.code), str(signal.date))
        row = rows.get(key)
        if signal.action == "buy" and signal_available(row):
            candidates.append(key)
            should_block = (
                mode == "C" and row.get("laya_risk_flag_005_14d") is True
            ) or (
                mode == "B"
                and selected is not None
                and key in selected
                and len(blocked) < int(target or 0)
            )
            if should_block:
                blocked.append(key)
                return filter_t_signal(signal, True)
        return signal

    engine.generate_t_signal = filtered
    try:
        result = engine.run_t_trading(sorted(nav), (START, END), nav_data=nav)
    finally:
        engine.generate_t_signal = original
    if not result:
        raise ValueError("T engine returned no daily results")
    return result, candidates, blocked


def t_metrics(results: list[Any]) -> dict[str, float | None]:
    days = pd.DatetimeIndex([pd.Timestamp(row.date) for row in results])
    return metrics(np.array([row.portfolio_value for row in results]), days)


_WORKER_DATA: (
    tuple[
        dict[str, pd.DataFrame],
        dict[tuple[str, str], dict[str, Any]],
        list[tuple[str, str]],
        int,
    ]
    | None
) = None


def init_worker(pool: list[tuple[str, str]], target: int) -> None:
    global _WORKER_DATA
    _, rows, nav = load_inputs()
    _WORKER_DATA = nav, rows, pool, target


def t_placebo(seed: int) -> dict[str, Any]:
    if _WORKER_DATA is None:
        raise RuntimeError("T placebo worker not initialized")
    nav, rows, pool, target = _WORKER_DATA
    rng = np.random.default_rng(seed)
    if target > len(pool):
        raise ValueError("not enough nonempty T opportunities for matched placebo")
    chosen = set(
        pool[int(i)] for i in rng.choice(len(pool), size=target, replace=False)
    )
    for attempt in range(1, 21):
        result, candidates, blocked = run_t(
            nav, rows, mode="B", selected=chosen, target=target
        )
        if len(blocked) == target:
            return {
                "metrics": t_metrics(result),
                "interventions": len(blocked),
                "attempts": attempt,
            }
        extra = sorted(set(candidates) - chosen)
        need = target - len(blocked)
        if not extra:
            raise ValueError(f"cannot match {target} actual T interventions")
        chosen.update(
            extra[int(i)]
            for i in rng.choice(len(extra), size=min(need, len(extra)), replace=False)
        )
    raise ValueError(f"could not match T intervention count after 20 replays: {target}")


def comparison(
    a: dict[str, Any], c: dict[str, Any], simulations: list[dict[str, Any]]
) -> dict[str, Any]:
    result = {
        "A": a,
        "C": c,
        "B": {
            "simulations": len(simulations),
            "summary": {},
            "p_one_sided_C_better": {},
        },
    }
    for name in METRICS:
        values = [s["metrics"][name] for s in simulations]
        if any(v is None for v in values) or c["metrics"][name] is None:
            result["B"]["summary"][name] = None
            result["B"]["p_one_sided_C_better"][name] = None
            continue
        data = np.asarray(values, dtype=float)
        p5, median, p95 = np.quantile(data, [0.05, 0.5, 0.95])
        result["B"]["summary"][name] = {
            "median": float(median),
            "p5": float(p5),
            "p95": float(p95),
        }
        result["B"]["p_one_sided_C_better"][name] = float(
            (1 + np.sum(data >= c["metrics"][name])) / (1 + len(data))
        )
    result["B"]["intervention_counts"] = [s["interventions"] for s in simulations]
    result["B"]["samples"] = simulations
    return result


def sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def render_section(name: str, result: dict[str, Any]) -> list[str]:
    lines = [
        f"## {name}",
        "",
        "| 指标 | A 原策略 | B 中位数 [P5, P95] | C 外挂 | C 相对 B 单尾 p |",
        "|---|---:|---:|---:|---:|",
    ]
    titles = {
        "total_return": "累计收益（时间加权）",
        "annual_return": "年化收益",
        "sharpe": "Sharpe",
        "max_drawdown": "最大回撤",
        "calmar": "Calmar",
    }
    for key in METRICS:

        def fmt(v: float | None) -> str:
            if v is None:
                return "NA"
            return (
                f"{v:.2%}"
                if key in {"total_return", "annual_return", "max_drawdown"}
                else f"{v:.3f}"
            )

        b = result["B"]["summary"][key]
        b_text = (
            "NA"
            if b is None
            else f"{fmt(b['median'])} [{fmt(b['p5'])}, {fmt(b['p95'])}]"
        )
        p = result["B"]["p_one_sided_C_better"][key]
        lines.append(
            f"| {titles[key]} | {fmt(result['A']['metrics'][key])} | {b_text} | {fmt(result['C']['metrics'][key])} | {'NA' if p is None else f'{p:.4f}'} |"
        )
    lines.append(
        f"| 实际干预次数 | 0 | {result['B']['intervention_counts'][0]}（每次均相同） | {result['C']['interventions']} | — |"
    )
    lines.append("")
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=min(4, os.cpu_count() or 1))
    args = parser.parse_args()
    if args.workers < 1:
        raise ValueError("workers must be positive")
    if any(
        (OUTPUT / name).exists()
        for name in ("backtest_summary.json", "backtest_summary.md")
    ):
        raise FileExistsError(f"refusing to overwrite existing output in {OUTPUT}")
    matrix, rows, nav = load_inputs()
    base = prepare_dca(matrix)
    actions, pool = build_dca_actions(matrix, rows, base)
    counts = Counter(actions.values())
    counts = {name: counts[name] for name in KINDS}
    prices = matrix.to_numpy(dtype=float)
    a_dca = {
        "metrics": metrics(dca_curve(prices, base), matrix.index),
        "interventions": 0,
    }
    c_dca = {
        "metrics": metrics(dca_curve(prices, dca_amounts(base, actions)), matrix.index),
        "interventions": len(actions),
        "intervention_types": counts,
    }
    rng = np.random.default_rng(SEED)
    b_dca = []
    for _ in range(SIMULATIONS):
        placebo = placebo_actions(pool, counts, rng)
        assert Counter(placebo.values()) == Counter(
            {k: v for k, v in counts.items() if v}
        )
        b_dca.append(
            {
                "metrics": metrics(
                    dca_curve(prices, dca_amounts(base, placebo)), matrix.index
                ),
                "interventions": len(placebo),
                "intervention_types": counts,
            }
        )
    print(f"DCA complete: C interventions={len(actions)}", flush=True)
    a_t_results, _, _ = run_t(nav, rows, mode="A")
    c_t_results, t_pool, blocked = run_t(nav, rows, mode="C")
    a_t = {"metrics": t_metrics(a_t_results), "interventions": 0}
    c_t = {"metrics": t_metrics(c_t_results), "interventions": len(blocked)}
    print(
        f"T C interventions={len(blocked)}; eligible buy opportunities={len(t_pool)}",
        flush=True,
    )
    t_pool = sorted(set(t_pool))
    b_t = []
    with ProcessPoolExecutor(
        max_workers=args.workers,
        initializer=init_worker,
        initargs=(t_pool, len(blocked)),
    ) as executor:
        futures = {
            executor.submit(t_placebo, SEED + 1 + i): i for i in range(SIMULATIONS)
        }
        ordered: dict[int, dict[str, Any]] = {}
        for future in as_completed(futures):
            ordered[futures[future]] = future.result()
            if len(ordered) % 20 == 0:
                print(f"T placebo completed={len(ordered)}/{SIMULATIONS}", flush=True)
        b_t = [ordered[i] for i in range(SIMULATIONS)]
    if any(item["interventions"] != len(blocked) for item in b_t):
        raise ValueError("T placebo intervention count differs from C")
    summary = {
        "schema": "external-filter-v1",
        "research_only": True,
        "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
        "gate_unlock": False,
        "production_allowed": False,
        "start": START,
        "end": END,
        "etf_count": len(matrix.columns),
        "trading_days": len(matrix),
        "simulations": SIMULATIONS,
        "seed": SEED,
        "price_basis": "unadjusted ETF exchange close, not fund NAV; distributions omitted",
        "retrospective_signal_warning": "V2 predictions and policy claims were created after historical dates; not point-in-time or independent out-of-sample evidence",
        "dca_method": "daily_strategy dynamic CLI defaults 10-20; omitted external market inputs use native neutral defaults; prior trading day state; no added position cap; cash-flow-adjusted basket TWR",
        "t_method": "run_t_trading defaults 35/65, -12%/+8%, 20/50bp, 100000 cash, 10 buy amount; signal date state, execution next available date",
        "placebo_method": "DCA samples asset-days without replacement preserving action counts; T samples eligible C-run buy-intent asset-days, then randomly backfills missed actual buy intents and reruns until the actual intervention count equals C; conditional distribution",
        "p_value_method": "(1 + count(B metric >= C metric)) / (1 + 200); larger signed max drawdown is better",
        "state_sha256": sha256(source.STATE),
        "prices_sha256": sha256(source.PRICES),
        "dca": comparison(a_dca, c_dca, b_dca),
        "t": comparison(a_t, c_t, b_t),
    }
    lines = [
        "# 外挂过滤离线回测",
        "",
        "研究用途；BACKTEST_CREDIBILITY_BLOCKED，未解锁 Gate。",
        "",
        summary["retrospective_signal_warning"],
        "",
        f"行情：{summary['price_basis']}。",
        "",
        summary["dca_method"],
        "",
        summary["t_method"],
        "",
        summary["placebo_method"],
        "",
        summary["p_value_method"],
        "",
    ]
    lines += render_section("DCA", summary["dca"])
    lines += render_section("T 引擎", summary["t"])
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "backtest_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    (OUTPUT / "backtest_summary.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print(f"Outputs: {OUTPUT}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
