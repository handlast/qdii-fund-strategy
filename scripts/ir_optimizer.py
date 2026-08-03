"""IR优化器：遍历因子组合 × Top-K × 评分方法，最大化 IR = IC × √N。

IR = IC × √N
  IC = Rank IC（因子排名 vs 下月收益的相关性）
  N  = 有效独立持仓数（考虑持仓相关性）

策略：
  1. 单因子遍历 — 找每个因子最优Top-K
  2. 多因子组合 — 按ICIR加权，测试不同权重
  3. 混合评分 — quality_w × 质量分 + factor_w × 因子分
  4. 滚动IC — 每月重算IC，动态调权
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_utils import ALL_FACTOR_DIRECTION, compute_nav_factors
from scripts._backtest_common import (
    DEFAULT_RETURN_BASIS,
    QDII_KEYWORDS,
    classify_fund_sector,
    get_monthly_return as shared_get_monthly_return,
    load_nav_strict,
    load_universe,
    build_research_run_manifest,
    versioned_research_output_dir,
    write_research_run_manifest,
)

NAV_DIR = DATA_DIR / "historical" / "nav"


# ── 数据结构 ─────────────────────────────────────────────────────────────────


@dataclass
class IRResult:
    """单次回测的IR结果。"""
    label: str
    ic: float
    n_effective: float
    ir: float
    cum_return: float
    sharpe: float
    max_dd: float
    win_rate: float
    top_k: int
    factor_weights: dict[str, float]
    monthly_returns: list[float]


# ── 核心计算 ─────────────────────────────────────────────────────────────────


def get_monthly_return(
    nav: pd.Series,
    year: int,
    month: int,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> float | None:
    return shared_get_monthly_return(
        nav,
        year,
        month,
        return_basis=return_basis,
    )


def compute_effective_n(weights: list[float]) -> float:
    """有效独立持仓数 = 1 / Σ(w_i²)，类似HHI的倒数。

    等权N只基金时 = N。集中持有时 < N。
    """
    if not weights:
        return 0.0
    w = np.array(weights)
    w = w / max(w.sum(), 1e-10)
    hhi = float(np.sum(w ** 2))
    return 1.0 / max(hhi, 1e-10)


def compute_independent_bets(
    monthly_holdings: list[set[str]],
    monthly_weights: list[list[float]],
) -> float:
    """计算独立下注次数 N。

    N = 月均有效持仓数 × 时间独立性系数
    - 月均有效持仓：每月 1/HHI 的平均
    - 时间独立性：持仓重叠度越低，独立性越高
      - 每月换全新基金 → 独立性 = 1.0（每月都是新下注）
      - 每月持相同基金 → 独立性 = 1/T（只有一次下注）

    Returns:
        独立下注次数 N。用于 IR = IC × √N。
    """
    T = len(monthly_holdings)
    if T == 0:
        return 0.0

    # 月均有效持仓数
    monthly_eff = []
    for weights in monthly_weights:
        if not weights:
            continue
        w = np.array(weights)
        w = w / max(w.sum(), 1e-10)
        hhi = float(np.sum(w ** 2))
        monthly_eff.append(1.0 / max(hhi, 1e-10))

    avg_eff_n = float(np.mean(monthly_eff)) if monthly_eff else 0.0

    # 时间独立性：1 - 平均月间持仓重叠度
    overlaps: list[float] = []
    for i in range(1, T):
        prev = monthly_holdings[i - 1]
        curr = monthly_holdings[i]
        if not prev or not curr:
            continue
        overlap = len(prev & curr) / max(len(prev | curr), 1)
        overlaps.append(overlap)

    if overlaps:
        avg_overlap = float(np.mean(overlaps))
        temporal_independence = 1.0 - avg_overlap
    else:
        temporal_independence = 1.0

    # 独立下注数 = 月均有效持仓 × 时间独立性 × 月数
    # 但 IC 已经是月度 IC，所以 N 只取单月的独立下注数
    # IR = IC_monthly × √N_monthly_independent
    # 其中 N_monthly_independent = avg_eff_n × temporal_independence
    n = avg_eff_n * max(temporal_independence, 0.1)

    return n


def compute_drawdown(returns: list[float]) -> float:
    """计算最大回撤。"""
    cum = 1.0
    peak = 1.0
    max_dd = 0.0
    for r in returns:
        cum *= (1 + r)
        peak = max(peak, cum)
        dd = (cum - peak) / peak
        max_dd = min(max_dd, dd)
    return max_dd


def rank_ic(predicted: list[float], actual: list[float]) -> float:
    """Spearman Rank IC。"""
    if len(predicted) < 5:
        return 0.0
    rp = pd.Series(predicted).rank().values
    ra = pd.Series(actual).rank().values
    return float(np.corrcoef(rp, ra)[0, 1])


# ── 选基+评分 ────────────────────────────────────────────────────────────────


def score_and_select(
    nav_cache: dict[str, pd.Series],
    universe: dict[str, str],
    as_of: pd.Timestamp,
    factor_weights: dict[str, float],
    top_k: int,
    quality_w: float = 0.0,
) -> list[tuple[str, float, float]]:
    """对全池基金评分并选出Top-K。

    Returns:
        [(code, score, weight), ...] — 选中的基金、评分、权重。
    """
    raw_scores: dict[str, float] = {}

    for code in universe:
        if any(kw in universe[code] for kw in QDII_KEYWORDS):
            continue
        nav = nav_cache.get(code)
        if nav is None:
            continue
        sub = nav[nav.index <= as_of]
        if len(sub) < 252:
            continue

        factors = compute_nav_factors(sub.values)
        if not factors:
            continue

        # 因子分
        factor_score = sum(
            factors.get(f, 0) * w for f, w in factor_weights.items()
        )

        # 质量分（简化版：sharpe + calmar - max_dd）
        if quality_w > 0:
            q = factors.get("sharpe", 0) * 0.25 + factors.get("calmar", 0) * 0.20 + factors.get("ann_ret", 0) * 0.15
            q -= factors.get("max_dd", 0) * 0.15 + factors.get("volatility", 0) * 0.10
            q += factors.get("consistency", 0) * 0.15
            score = quality_w * q + (1 - quality_w) * factor_score
        else:
            score = factor_score

        raw_scores[code] = score

    if not raw_scores:
        return []

    sorted_codes = sorted(raw_scores, key=lambda c: raw_scores[c], reverse=True)
    top_codes = sorted_codes[:top_k]

    # 评分加权：分数越高仓位越大
    # 先平移到正数范围，再按比例分配
    scores = [raw_scores[c] for c in top_codes]
    min_score = min(scores)
    shifted = [s - min_score + 1e-6 for s in scores]
    total = sum(shifted)
    return [(c, raw_scores[c], s / total) for c, s in zip(top_codes, shifted)]


# ── 单次回测 ─────────────────────────────────────────────────────────────────


def run_single_backtest(
    nav_cache: dict[str, pd.Series],
    universe: dict[str, str],
    months: list[str],
    factor_weights: dict[str, float],
    top_k: int,
    quality_w: float = 0.0,
    cost_bps: float = 20,
    label: str = "",
) -> IRResult:
    """单次回测，返回IR结果。"""
    monthly_returns: list[float] = []
    monthly_ics: list[float] = []
    monthly_holdings: list[set[str]] = []
    monthly_weights_list: list[list[float]] = []
    prev_pool: set[str] = set()

    cost_rate = cost_bps / 10000

    for month_str in months:
        parts = month_str.split("-")
        year, month = int(parts[0]), int(parts[1])
        as_of = pd.Timestamp(f"{month_str}-01") + pd.offsets.MonthEnd(0)

        # 选基
        selected = score_and_select(nav_cache, universe, as_of, factor_weights, top_k, quality_w)
        if not selected:
            continue

        # 下月收益
        next_month = month + 1
        next_year = year
        if next_month > 12:
            next_month = 1
            next_year += 1

        returns: list[float] = []
        predicted: list[float] = []
        actual: list[float] = []
        weights: list[float] = []

        for code, score, weight in selected:
            nav = nav_cache.get(code)
            if nav is None:
                continue
            ret = get_monthly_return(
                nav,
                next_year,
                next_month,
                return_basis=DEFAULT_RETURN_BASIS,
            )
            if ret is None:
                continue
            returns.append(ret * weight)
            predicted.append(score)
            actual.append(ret)
            weights.append(weight)

        if not returns:
            continue

        # 交易成本
        current_pool = {c for c, _, _ in selected}
        turnover = len(current_pool.symmetric_difference(prev_pool)) / max(len(current_pool), 1)
        cost = turnover * cost_rate

        strategy_ret = sum(returns) - cost
        monthly_returns.append(strategy_ret)
        monthly_holdings.append(current_pool)
        monthly_weights_list.append(weights)

        # 单月IC
        if len(predicted) >= 5:
            monthly_ics.append(rank_ic(predicted, actual))

        prev_pool = current_pool

    if not monthly_returns:
        return IRResult(
            label=label, ic=0, n_effective=0, ir=0,
            cum_return=0, sharpe=0, max_dd=0, win_rate=0,
            top_k=top_k, factor_weights=factor_weights,
            monthly_returns=[],
        )

    # 汇总 — N = 独立下注次数
    ic = float(np.mean(monthly_ics)) if monthly_ics else 0.0
    n_eff = compute_independent_bets(monthly_holdings, monthly_weights_list)
    ir = ic * np.sqrt(n_eff)

    cum = 1.0
    for r in monthly_returns:
        cum *= (1 + r)

    ret_arr = np.array(monthly_returns)
    sharpe = float(np.mean(ret_arr) / max(np.std(ret_arr), 1e-8) * np.sqrt(12))
    max_dd = compute_drawdown(monthly_returns)
    win_rate = float(np.mean(ret_arr > 0))

    return IRResult(
        label=label,
        ic=round(ic, 4),
        n_effective=round(n_eff, 2),
        ir=round(ir, 4),
        cum_return=round(cum - 1, 4),
        sharpe=round(sharpe, 2),
        max_dd=round(max_dd, 4),
        win_rate=round(win_rate, 2),
        top_k=top_k,
        factor_weights=factor_weights,
        monthly_returns=monthly_returns,
    )


# ── 遍历策略 ─────────────────────────────────────────────────────────────────


SINGLE_FACTORS = [
    "recovery_speed", "tail_ratio", "skewness", "gain_loss_ratio",
    "max_dd_duration", "mom_12m", "ann_ret", "consistency",
    "calmar", "sortino", "sharpe", "omega_ratio",
    "mom_6m", "vol_adj_mom", "hurst", "positive_month_pct",
]

# 预定义的多因子组合
MULTI_FACTOR_PRESETS = {
    "top5_icir": {
        "recovery_speed": 1.70, "tail_ratio": 1.24, "skewness": 1.04,
        "gain_loss_ratio": 0.91, "max_dd_duration": 0.90,
    },
    "top10_icir": {
        "recovery_speed": 1.70, "tail_ratio": 1.24, "skewness": 1.04,
        "gain_loss_ratio": 0.91, "max_dd_duration": 0.90,
        "mom_12m": 0.89, "ann_ret": 0.84, "consistency": 0.82,
        "calmar": 0.78, "sortino": 0.77,
    },
    "risk_adjusted": {
        "sharpe": 1.0, "calmar": 0.8, "sortino": 0.7,
        "max_dd_duration": -0.5, "volatility": -0.5,
    },
    "momentum_risk": {
        "mom_12m": 1.0, "mom_6m": 0.8, "vol_adj_mom": 0.7,
        "sharpe": 0.5, "max_dd": -0.3,
    },
    "stability": {
        "consistency": 1.0, "positive_month_pct": 0.8,
        "recovery_speed": 0.7, "max_dd_duration": -0.5,
        "hurst": 0.3,
    },
}

TOP_K_GRID = [3, 5, 8, 10, 15, 20]
QUALITY_W_GRID = [0.0, 0.3, 0.5, 0.7]


def grid_search(
    nav_cache: dict[str, pd.Series],
    universe: dict[str, str],
    months: list[str],
) -> list[IRResult]:
    """网格搜索：单因子 × 多因子 × Top-K × 混合比例。"""
    results: list[IRResult] = []
    total = 0

    # 1. 单因子遍历
    print("\n--- 单因子遍历 ---")
    for fname in SINGLE_FACTORS:
        direction = ALL_FACTOR_DIRECTION.get(fname, 1)
        weights = {fname: direction}
        for top_k in [5, 10, 15]:
            r = run_single_backtest(
                nav_cache, universe, months, weights, top_k,
                label=f"single:{fname}",
            )
            results.append(r)
            total += 1

    # 2. 多因子组合
    print("--- 多因子组合 ---")
    for preset_name, weights in MULTI_FACTOR_PRESETS.items():
        for top_k in TOP_K_GRID:
            r = run_single_backtest(
                nav_cache, universe, months, weights, top_k,
                label=f"multi:{preset_name}",
            )
            results.append(r)
            total += 1

    # 3. 混合评分（质量分 + 因子分）
    print("--- 混合评分 ---")
    best_multi = max(
        [r for r in results if r.ir > 0],
        key=lambda r: r.ir,
        default=None,
    )
    if best_multi:
        for qw in QUALITY_W_GRID:
            for top_k in [5, 10, 15]:
                r = run_single_backtest(
                    nav_cache, universe, months,
                    best_multi.factor_weights, top_k,
                    quality_w=qw,
                    label=f"blend:q{qw:.0%}_{best_multi.label}",
                )
                results.append(r)
                total += 1

    # 4. 滚动IC动态调权
    print("--- 滚动IC ---")
    for window in [3, 6]:
        for top_k in [5, 10]:
            r = run_rolling_ic_backtest(
                nav_cache, universe, months, top_k, window,
                label=f"rolling:{window}m",
            )
            results.append(r)
            total += 1

    print(f"\n共测试 {total} 种组合")
    return results


def run_rolling_ic_backtest(
    nav_cache: dict[str, pd.Series],
    universe: dict[str, str],
    months: list[str],
    top_k: int,
    ic_window: int = 6,
    label: str = "",
) -> IRResult:
    """滚动IC动态调权回测：每ic_window个月重算ICIR权重。"""
    monthly_returns: list[float] = []
    monthly_ics: list[float] = []
    monthly_holdings: list[set[str]] = []
    monthly_weights_list: list[list[float]] = []
    prev_pool: set[str] = set()
    cost_rate = 20 / 10000

    # 初始权重
    current_weights = {f: ALL_FACTOR_DIRECTION.get(f, 1) for f in SINGLE_FACTORS}

    for i, month_str in enumerate(months):
        parts = month_str.split("-")
        year, month = int(parts[0]), int(parts[1])
        as_of = pd.Timestamp(f"{month_str}-01") + pd.offsets.MonthEnd(0)

        # 每ic_window个月重算IC
        if i > 0 and i % ic_window == 0:
            lookback = months[max(0, i - ic_window):i]
            current_weights = compute_rolling_ic_weights(nav_cache, universe, lookback)

        # 选基
        selected = score_and_select(nav_cache, universe, as_of, current_weights, top_k)
        if not selected:
            continue

        # 下月收益
        next_month = month + 1
        next_year = year
        if next_month > 12:
            next_month = 1
            next_year += 1

        returns: list[float] = []
        predicted: list[float] = []
        actual: list[float] = []
        weights: list[float] = []

        for code, score, weight in selected:
            nav = nav_cache.get(code)
            if nav is None:
                continue
            ret = get_monthly_return(
                nav,
                next_year,
                next_month,
                return_basis=DEFAULT_RETURN_BASIS,
            )
            if ret is None:
                continue
            returns.append(ret * weight)
            predicted.append(score)
            actual.append(ret)
            weights.append(weight)

        if not returns:
            continue

        current_pool = {c for c, _, _ in selected}
        turnover = len(current_pool.symmetric_difference(prev_pool)) / max(len(current_pool), 1)
        cost = turnover * cost_rate

        strategy_ret = sum(returns) - cost
        monthly_returns.append(strategy_ret)
        monthly_holdings.append(current_pool)
        monthly_weights_list.append(weights)

        if len(predicted) >= 5:
            monthly_ics.append(rank_ic(predicted, actual))

        prev_pool = current_pool

    if not monthly_returns:
        return IRResult(
            label=label, ic=0, n_effective=0, ir=0,
            cum_return=0, sharpe=0, max_dd=0, win_rate=0,
            top_k=top_k, factor_weights={},
            monthly_returns=[],
        )

    ic = float(np.mean(monthly_ics)) if monthly_ics else 0.0
    n_eff = compute_independent_bets(monthly_holdings, monthly_weights_list)
    ir = ic * np.sqrt(n_eff)

    cum = 1.0
    for r in monthly_returns:
        cum *= (1 + r)

    ret_arr = np.array(monthly_returns)
    sharpe = float(np.mean(ret_arr) / max(np.std(ret_arr), 1e-8) * np.sqrt(12))
    max_dd = compute_drawdown(monthly_returns)
    win_rate = float(np.mean(ret_arr > 0))

    return IRResult(
        label=label,
        ic=round(ic, 4),
        n_effective=round(n_eff, 2),
        ir=round(ir, 4),
        cum_return=round(cum - 1, 4),
        sharpe=round(sharpe, 2),
        max_dd=round(max_dd, 4),
        win_rate=round(win_rate, 2),
        top_k=top_k,
        factor_weights=current_weights,
        monthly_returns=monthly_returns,
    )


def compute_rolling_ic_weights(
    nav_cache: dict[str, pd.Series],
    universe: dict[str, str],
    months: list[str],
) -> dict[str, float]:
    """用最近N个月数据计算ICIR权重。"""
    factor_ics: dict[str, list[float]] = {}

    for month_str in months:
        parts = month_str.split("-")
        year, month = int(parts[0]), int(parts[1])
        as_of = pd.Timestamp(f"{month_str}-01") + pd.offsets.MonthEnd(0)

        next_month = month + 1
        next_year = year
        if next_month > 12:
            next_month = 1
            next_year += 1

        factor_vals: dict[str, list[float]] = {}
        actual_rets: list[float] = []

        for code, name in universe.items():
            if any(kw in name for kw in QDII_KEYWORDS):
                continue
            nav = nav_cache.get(code)
            if nav is None:
                continue
            sub = nav[nav.index <= as_of]
            if len(sub) < 252:
                continue
            factors = compute_nav_factors(sub.values)
            if not factors:
                continue
            ret = get_monthly_return(
                nav,
                next_year,
                next_month,
                return_basis=DEFAULT_RETURN_BASIS,
            )
            if ret is None:
                continue

            actual_rets.append(ret)
            for fname, fval in factors.items():
                factor_vals.setdefault(fname, []).append(fval)

        if len(actual_rets) < 10:
            continue

        ret_arr = np.array(actual_rets)
        for fname, fvals in factor_vals.items():
            farr = np.array(fvals)
            if np.std(farr) < 1e-10:
                continue
            ic = rank_ic(list(farr), list(ret_arr))
            factor_ics.setdefault(fname, []).append(ic)

    # 计算ICIR作为权重
    weights: dict[str, float] = {}
    for fname, ic_list in factor_ics.items():
        if len(ic_list) < 2:
            continue
        ic_mean = np.mean(ic_list)
        ic_std = np.std(ic_list)
        icir = ic_mean / max(ic_std, 1e-8)
        direction = ALL_FACTOR_DIRECTION.get(fname, 1)
        weights[fname] = icir * direction

    return weights


# ── 主入口 ───────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="IR优化器")
    parser.add_argument("--start", type=str, default="2025-12")
    parser.add_argument("--end", type=str, default="2026-05")
    parser.add_argument("--top", type=int, default=20, help="显示Top-N结果")
    args = parser.parse_args()

    # 加载数据
    universe_df = load_universe()
    if universe_df.empty:
        print("[ERROR] 无基金池")
        return

    universe = dict(zip(universe_df["code6"], universe_df.get("pool", universe_df.get("name", "unknown"))))
    nav_cache: dict[str, pd.Series] = {}
    for code in universe:
        try:
            nav = load_nav_strict(code, return_basis=DEFAULT_RETURN_BASIS)
        except Exception as exc:
            print(f"nav_contract_rejected {code}: {exc}")
            continue
        if nav is not None:
            nav_cache[code] = nav

    # 月份范围
    all_dates: set[str] = set()
    for nav in nav_cache.values():
        for dt in nav.index:
            all_dates.add(dt.strftime("%Y-%m"))
    months = sorted(d for d in all_dates if args.start <= d <= args.end)
    # 去掉最后一个月（没有下月收益）
    months = months[:-1]

    print(f"基金池: {len(universe)} 只, 有NAV: {len(nav_cache)} 只")
    print(f"回测月份: {months[0]} ~ {months[-1]} ({len(months)} 个月)")

    # 网格搜索
    results = grid_search(nav_cache, universe, months)

    # 排序输出
    results.sort(key=lambda r: r.ir, reverse=True)

    print(f"\n{'=' * 90}")
    print(f"  IR排名 (Top-{args.top})")
    print(f"{'=' * 90}")
    print(f"  {'策略':<35} {'IC':>7} {'√N':>6} {'IR':>7} {'累计':>8} {'Sharpe':>7} {'回撤':>8} {'胜率':>5} {'K':>3}")
    print(f"  {'-' * 82}")

    for r in results[:args.top]:
        sqrt_n = np.sqrt(r.n_effective) if r.n_effective > 0 else 0
        print(f"  {r.label:<35} {r.ic:>+7.4f} {sqrt_n:>6.2f} {r.ir:>+7.4f} "
              f"{r.cum_return:>+7.1%} {r.sharpe:>+7.2f} {r.max_dd:>+7.1%} {r.win_rate:>4.0%} {r.top_k:>3}")

    # 最优策略详情
    best = results[0]
    print(f"\n{'=' * 90}")
    print(f"  最优策略: {best.label}")
    print(f"  IR={best.ir:.4f}, IC={best.ic:.4f}, N={best.n_effective:.2f}, √N={np.sqrt(best.n_effective):.2f}")
    print(f"  累计={best.cum_return:+.1%}, Sharpe={best.sharpe:.2f}, 最大回撤={best.max_dd:+.1%}")
    print(f"  因子权重: {best.factor_weights}")
    print(f"{'=' * 90}")

    # IR 分解
    print(f"\n  IR分解:")
    print(f"    IC（预测力）= Rank IC 的月均值")
    print(f"    N（独立下注）= 月均有效持仓 × 时间独立性")
    print(f"    √N（广度）   = N 的平方根")
    print(f"    IR = IC × √N")

    # 保存CSV
    run_id, out_dir = versioned_research_output_dir(
        "ir_optimizer",
        root=DATA_DIR.parent / "results",
    )
    input_paths = [
        Path(str(nav.attrs["source_path"]))
        for nav in nav_cache.values()
        if nav.attrs.get("source_path")
    ]
    write_research_run_manifest(
        out_dir,
        build_research_run_manifest(
            run_id=run_id,
            return_basis=DEFAULT_RETURN_BASIS,
            input_paths=input_paths,
            sidecar_paths=[path.with_suffix(".metadata.json") for path in input_paths],
            fee_bps=20.0,
            exclusions={},
        ),
    )

    rows = []
    for r in results:
        rows.append({
            "label": r.label,
            "ic": r.ic,
            "n_effective": r.n_effective,
            "ir": r.ir,
            "cum_return": r.cum_return,
            "sharpe": r.sharpe,
            "max_dd": r.max_dd,
            "win_rate": r.win_rate,
            "top_k": r.top_k,
            "factor_weights": str(r.factor_weights),
        })
    df = pd.DataFrame(rows)
    df.to_csv(out_dir / "ir_grid_search.csv", index=False)
    print(f"\n  保存: {out_dir / 'ir_grid_search.csv'}")


if __name__ == "__main__":
    main()
