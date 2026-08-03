"""选基回测：按 synthesis 权重打分选 Top-K，walk-forward 验证实际收益（消除存活偏差版）。

用法：
    python scripts/selection_backtest.py                  # 默认全部本地基金, Top5, 月度换仓
    python scripts/selection_backtest.py --top 10 --rebal 21
    python scripts/selection_backtest.py --min-nav 252    # 最少252天NAV历史
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.utils import calc_risk_metrics
from scripts._backtest_common import (
    DEFAULT_RETURN_BASIS,
    NAV_DIR,
    get_period_return,
    load_nav_frames_strict,
    select_return_nav_frame,
    build_research_run_manifest,
    versioned_research_output_dir,
    write_research_run_manifest,
)

# ── 因子体系（与 optimize_weights.py 一致）────────────────────────────────

SCREEN_FACTORS = [
    "sharpe", "calmar", "max_drawdown", "annualized_return",
    "volatility", "return_consistency", "momentum_1m", "momentum_3m",
    "risk_reward",
]

FACTOR_DIRECTION = {
    "sharpe": 1, "calmar": 1, "max_drawdown": -1, "annualized_return": 1,
    "volatility": -1, "return_consistency": -1,
    "momentum_1m": 1, "momentum_3m": 1, "risk_reward": 1,
}

# 综合权重（来自跨年 IC 优化的 synthesis）
SYNTHESIS_WEIGHTS = {
    "return_consistency": 0.1715,
    "volatility": 0.1614,
    "momentum_1m": 0.1614,
    "max_drawdown": 0.1445,
    "sharpe": 0.0980,
    "risk_reward": 0.0915,
    "annualized_return": 0.0885,
    "calmar": 0.0832,
    "momentum_3m": 0.0000,  # 排除，与其他因子共线性高
}

BACKTEST_METADATA = {
    "backtest_credibility": "blocked",
    "source_approval_status": "not_approved",
    "gate_unlock": False,
    "production_allowed": False,
    "research_only": True,
}
LAST_NAV_REJECTIONS: dict[str, dict[str, object]] = {}


# ── 数据加载（本地NAV，消除存活偏差）──────────────────────────────────────────


def load_local_universe(
    min_nav_days: int = 252,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict[str, pd.DataFrame]:
    """从本地NAV目录加载基金数据（消除存活偏差）。

    不依赖在线API，不随机抽样。所有有足够历史数据的基金都参与回测。

    Args:
        min_nav_days: 最少NAV天数。

    Returns:
        {code: DataFrame(date, nav)} 字典。
    """
    print(f"[1/3] 加载本地NAV数据 (min_days={min_nav_days})...")
    data, rejected = load_nav_frames_strict(
        nav_dir=NAV_DIR,
        min_days=min_nav_days,
        return_basis=return_basis,
    )
    LAST_NAV_REJECTIONS.clear()
    LAST_NAV_REJECTIONS.update(rejected)
    if rejected:
        print(f"  nav_contract_rejected: {len(rejected)} 只")
    print(f"  有效基金: {len(data)}")
    return data


# ── 因子计算 ──────────────────────────────────────────────────────────────

def compute_factors(
    nav_df: pd.DataFrame,
    as_of: pd.Timestamp,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict[str, float]:
    """计算单只基金在 as_of 日期的因子值。"""
    basis_frame = select_return_nav_frame(
        nav_df,
        return_basis=return_basis,
        context="selection_backtest.compute_factors",
    )
    sub = basis_frame[basis_frame["date"] <= as_of]
    if len(sub) < 60:
        return {}

    metrics = calc_risk_metrics(sub, risk_free_rate=0.02)
    if not metrics:
        return {}

    nav = sub["nav"].values
    n = len(nav)

    recent = nav[-252:] if n >= 252 else nav
    daily_rets = np.diff(recent) / recent[:-1]
    metrics["return_consistency"] = float(np.std(daily_rets) * 100)
    metrics["volatility"] = metrics.get("annualized_vol", 0.0)

    if n >= 20:
        metrics["momentum_1m"] = float((nav[-1] / nav[-20] - 1) * 100)
    else:
        metrics["momentum_1m"] = 0.0
    if n >= 60:
        metrics["momentum_3m"] = float((nav[-1] / nav[-60] - 1) * 100)
    else:
        metrics["momentum_3m"] = 0.0

    ann_ret = metrics.get("annualized_return", 0)
    max_dd = abs(metrics.get("max_drawdown", -0.01))
    metrics["risk_reward"] = ann_ret / max_dd if max_dd > 1e-8 else 0.0

    return metrics


def zscore_normalize(fund_factors: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    """跨截面 Z-Score。"""
    if len(fund_factors) < 3:
        return fund_factors

    factor_vals: dict[str, list[float]] = {f: [] for f in SCREEN_FACTORS}
    for fdict in fund_factors.values():
        for f in SCREEN_FACTORS:
            if f in fdict:
                factor_vals[f].append(fdict[f])

    stats_map: dict[str, tuple[float, float]] = {}
    for f in SCREEN_FACTORS:
        vals = np.array(factor_vals[f], dtype=float)
        if len(vals) > 1 and np.std(vals) > 1e-10:
            stats_map[f] = (float(np.mean(vals)), float(np.std(vals)))
        else:
            stats_map[f] = (0.0, 1.0)

    result: dict[str, dict[str, float]] = {}
    for code, fdict in fund_factors.items():
        normed: dict[str, float] = {}
        for f in SCREEN_FACTORS:
            if f in fdict:
                mean, std = stats_map[f]
                direction = FACTOR_DIRECTION.get(f, 1)
                normed[f] = direction * (fdict[f] - mean) / std
            else:
                normed[f] = 0.0
        result[code] = normed
    return result


def score_fund(factors: dict[str, float], weights: dict[str, float]) -> float:
    """计算单只基金的加权得分。"""
    return sum(factors.get(f, 0.0) * w for f, w in weights.items())


# ── 选基回测 ──────────────────────────────────────────────────────────────

def run_selection_backtest(
    funds_data: dict[str, pd.DataFrame],
    top_k: int = 5,
    rebal_days: int = 21,
    lookback_days: int = 252,
    cost_bps: float = 20.0,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> pd.DataFrame:
    """Walk-forward 选基回测。

    每 rebal_days 天：
    1. 用过去 lookback_days 天的数据计算因子
    2. Z-Score 归一化
    3. 按 synthesis 权重打分
    4. 选 Top-K，等权持有
    5. 扣除交易成本（换仓部分）
    6. 记录未来 rebal_days 天的组合收益

    Args:
        cost_bps: 每次换仓的单边交易成本（基点），默认20bps=0.2%。
                  包含申购费+赎回费，网上申购通常0.1-0.15%，赎回0-0.5%。
    """
    # 找所有基金的公共日期范围
    all_dates: set[pd.Timestamp] = set()
    for df in funds_data.values():
        all_dates.update(df["date"].tolist())
    common_dates = sorted(all_dates)

    if len(common_dates) < lookback_days + rebal_days:
        print("数据不足，无法回测")
        return pd.DataFrame()

    # 换仓日期：从 lookback_days 开始，每隔 rebal_days 天
    start_idx = lookback_days
    rebal_indices = list(range(start_idx, len(common_dates) - rebal_days, rebal_days))

    print(f"[3/4] 选基回测: {len(rebal_indices)} 个换仓日, Top-{top_k}, {rebal_days}天换仓, 成本={cost_bps}bps")

    cost_rate = cost_bps / 10000  # 基点转比例
    records: list[dict] = []
    prev_selected: set[str] = set()

    for rebal_idx in rebal_indices:
        eval_date = common_dates[rebal_idx]
        future_date = common_dates[min(rebal_idx + rebal_days, len(common_dates) - 1)]

        # 计算所有基金的因子
        raw_factors: dict[str, dict[str, float]] = {}
        forward_returns: dict[str, float] = {}
        for code, nav_df in funds_data.items():
            factors = compute_factors(nav_df, eval_date, return_basis=return_basis)
            if factors:
                # 信号在 eval_date 收盘后形成；收益从下一条真实 NAV 开始。
                ret = get_period_return(
                    nav_df,
                    eval_date + pd.Timedelta(days=1),
                    future_date,
                    return_basis=return_basis,
                )
                if ret is not None:
                    raw_factors[code] = factors
                    forward_returns[code] = ret * 100

        if len(raw_factors) < top_k + 2:
            continue

        # Z-Score 归一化
        normed = zscore_normalize(raw_factors)

        # 打分排序
        scores = {code: score_fund(f, SYNTHESIS_WEIGHTS) for code, f in normed.items()}
        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)

        # Top-K 选基
        selected = [code for code, _ in ranked[:top_k]]
        selected_set = set(selected)
        selected_returns = [forward_returns.get(code, 0.0) for code in selected]
        portfolio_return = np.mean(selected_returns) if selected_returns else 0.0

        # 交易成本：新买入的基金扣申购费，卖出的基金扣赎回费
        new_buys = selected_set - prev_selected
        sells = prev_selected - selected_set
        n_trades = len(new_buys) + len(sells)
        # 成本按组合比例分摊（等权，每只1/top_k）
        trade_cost = n_trades * (1.0 / top_k) * cost_rate * 100  # 转为百分比
        portfolio_return -= trade_cost

        # 基准：全部基金等权（无交易成本）
        all_returns = list(forward_returns.values())
        benchmark_return = np.mean(all_returns) if all_returns else 0.0

        # Bottom-K（最差选基）
        bottom = [code for code, _ in ranked[-top_k:]]
        bottom_returns = [forward_returns.get(code, 0.0) for code in bottom]
        bottom_return = np.mean(bottom_returns) if bottom_returns else 0.0

        records.append({
            "date": eval_date,
            "portfolio_return": portfolio_return,
            "benchmark_return": benchmark_return,
            "bottom_return": bottom_return,
            "excess_return": portfolio_return - benchmark_return,
            "n_funds": len(raw_factors),
            "n_trades": n_trades,
            "trade_cost": round(trade_cost, 3),
            "selected": ",".join(selected),
            "return_basis": return_basis,
            **BACKTEST_METADATA,
        })

        prev_selected = selected_set

    return pd.DataFrame(records)


# ── 随机基线 ──────────────────────────────────────────────────────────────

def run_random_baseline(
    funds_data: dict[str, pd.DataFrame],
    top_k: int = 5,
    rebal_days: int = 21,
    lookback_days: int = 252,
    n_trials: int = 100,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> pd.DataFrame:
    """随机选基基线：随机选 Top-K，重复 n_trials 次。"""
    all_dates: set[pd.Timestamp] = set()
    for df in funds_data.values():
        all_dates.update(df["date"].tolist())
    common_dates = sorted(all_dates)

    start_idx = lookback_days
    rebal_indices = list(range(start_idx, len(common_dates) - rebal_days, rebal_days))

    print(f"[4/4] 随机基线: {n_trials} 次随机试验...")

    rng = np.random.RandomState(42)
    trial_returns: list[list[float]] = [[] for _ in range(n_trials)]

    for rebal_idx in rebal_indices:
        eval_date = common_dates[rebal_idx]
        future_date = common_dates[min(rebal_idx + rebal_days, len(common_dates) - 1)]

        forward_returns: dict[str, float] = {}
        valid_codes: list[str] = []
        for code, nav_df in funds_data.items():
            ret = get_period_return(
                nav_df,
                eval_date + pd.Timedelta(days=1),
                future_date,
                return_basis=return_basis,
            )
            if ret is not None:
                forward_returns[code] = ret * 100
                valid_codes.append(code)

        if len(valid_codes) < top_k:
            continue

        for trial in range(n_trials):
            chosen = rng.choice(valid_codes, size=top_k, replace=False)
            avg_ret = np.mean([forward_returns.get(c, 0.0) for c in chosen])
            trial_returns[trial].append(avg_ret)

    # 汇总每个 trial 的累计收益
    results = []
    for trial in range(n_trials):
        cum = np.prod([1 + r / 100 for r in trial_returns[trial]]) - 1
        results.append({
            "trial": trial,
            "cumulative_return": cum * 100,
            "return_basis": return_basis,
            **BACKTEST_METADATA,
        })
    return pd.DataFrame(results)


# ── 报告 ──────────────────────────────────────────────────────────────────

def print_report(bt: pd.DataFrame, random_df: pd.DataFrame) -> None:
    if bt.empty:
        print("无回测数据")
        return

    # 累计收益
    port_cum = np.prod([1 + r / 100 for r in bt["portfolio_return"]]) - 1
    bench_cum = np.prod([1 + r / 100 for r in bt["benchmark_return"]]) - 1
    bottom_cum = np.prod([1 + r / 100 for r in bt["bottom_return"]]) - 1

    # 随机基线统计
    random_mean = random_df["cumulative_return"].mean()
    random_std = random_df["cumulative_return"].std()
    random_p5 = random_df["cumulative_return"].quantile(0.05)
    random_p95 = random_df["cumulative_return"].quantile(0.95)

    # 统计显著性
    port_vs_random_z = (port_cum * 100 - random_mean) / random_std if random_std > 0 else 0

    # 月度胜率
    win_rate = (bt["excess_return"] > 0).mean() * 100

    # 最大连续跑输
    underperform = (bt["excess_return"] < 0).astype(int)
    max_streak = 0
    current = 0
    for v in underperform:
        if v:
            current += 1
            max_streak = max(max_streak, current)
        else:
            current = 0

    print()
    print("=" * 60)
    print("选基回测结果")
    print("=" * 60)
    print("BACKTEST_CREDIBILITY_BLOCKED")
    print(f"backtest_credibility={BACKTEST_METADATA['backtest_credibility']}")
    print(f"source_approval_status={BACKTEST_METADATA['source_approval_status']}")
    print(f"gate_unlock={BACKTEST_METADATA['gate_unlock']}")
    print(f"production_allowed={BACKTEST_METADATA['production_allowed']}")
    print(f"research_only={BACKTEST_METADATA['research_only']}")
    print()
    print(f"回测期: {bt['date'].iloc[0].strftime('%Y-%m-%d')} ~ {bt['date'].iloc[-1].strftime('%Y-%m-%d')}")
    print(f"换仓次数: {len(bt)} 次")
    print(f"基金宇宙: {bt['n_funds'].iloc[0]} ~ {bt['n_funds'].iloc[-1]} 只")
    print()
    print(f"{'':>20} {'累计收益':>10} {'月均超额':>10}")
    print(f"  策略 (Top-K)      {port_cum*100:>9.1f}% {bt['excess_return'].mean():>9.2f}%")
    print(f"  基准 (等权)       {bench_cum*100:>9.1f}%")
    print(f"  反选 (Bottom-K)   {bottom_cum*100:>9.1f}%")
    print()
    print(f"月度胜率: {win_rate:.0f}%")
    print(f"最大连续跑输: {max_streak} 个月")
    print()
    print(f"随机基线 ({len(random_df)} 次试验):")
    print(f"  均值: {random_mean:.1f}%  标准差: {random_std:.1f}%")
    print(f"  5%~95%分位: [{random_p5:.1f}%, {random_p95:.1f}%]")
    print(f"  策略 vs 随机: {port_vs_random_z:.1f}σ {'(显著)' if abs(port_vs_random_z) > 2 else '(不显著)'}")
    print()

    # 如果策略跑赢基准，说明权重有效
    if port_cum > bench_cum:
        excess = (port_cum - bench_cum) * 100
        print(f"结论: 策略跑赢基准 {excess:.1f}%，权重有选基能力")
    else:
        shortfall = (bench_cum - port_cum) * 100
        print(f"结论: 策略跑输基准 {shortfall:.1f}%，权重可能失效")

    if bottom_cum > port_cum:
        print(f"警告: Bottom-K 跑赢 Top-K，因子可能反转")


# ── 主入口 ────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="选基回测（消除存活偏差版）")
    parser.add_argument("--top", type=int, default=5, help="每期选几只")
    parser.add_argument("--rebal", type=int, default=21, help="换仓间隔天数")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--random-trials", type=int, default=100, help="随机基线次数")
    args = parser.parse_args()

    # 1. 加载本地NAV数据（消除存活偏差）
    funds_data = load_local_universe(
        args.min_nav,
        return_basis=DEFAULT_RETURN_BASIS,
    )
    if len(funds_data) < args.top + 5:
        print(f"有效基金太少 ({len(funds_data)})，无法回测")
        return

    # 2. 选基回测
    bt = run_selection_backtest(
        funds_data,
        args.top,
        args.rebal,
        return_basis=DEFAULT_RETURN_BASIS,
    )

    # 3. 随机基线
    random_df = run_random_baseline(
        funds_data,
        args.top,
        args.rebal,
        n_trials=args.random_trials,
        return_basis=DEFAULT_RETURN_BASIS,
    )

    # 4. 报告
    print_report(bt, random_df)

    # 保存
    run_id, out_dir = versioned_research_output_dir("selection_backtest")
    input_paths = [
        Path(str(frame.attrs["source_path"]))
        for frame in funds_data.values()
        if frame.attrs.get("source_path")
    ]
    sidecar_paths = [path.with_suffix(".metadata.json") for path in input_paths]
    manifest = build_research_run_manifest(
        run_id=run_id,
        return_basis=DEFAULT_RETURN_BASIS,
        input_paths=input_paths,
        sidecar_paths=sidecar_paths,
        fee_bps=20.0,
        exclusions=LAST_NAV_REJECTIONS,
    )
    write_research_run_manifest(out_dir, manifest)
    bt.to_csv(out_dir / "selection_backtest.csv", index=False)
    random_df.to_csv(out_dir / "random_baseline.csv", index=False)
    print(f"\n结果已保存到 {out_dir}/")


if __name__ == "__main__":
    main()
