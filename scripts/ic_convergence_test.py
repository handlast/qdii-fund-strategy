"""IC收敛性测试 — bootstrap法找到IC稳定的基金数。

用滚动窗口向量化计算因子，不循环日期。

用法: python scripts/ic_convergence_test.py [--max-funds 500] [--boot 50] [--step 10]
"""

from __future__ import annotations

import argparse
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

warnings.filterwarnings("ignore", category=RuntimeWarning)


def compute_ic_series(
    factor_vals: np.ndarray,
    fwd_returns: np.ndarray,
    min_obs: int = 30,
) -> np.ndarray:
    """计算每个日期截面IC。"""
    n_dates = factor_vals.shape[1]
    ics = np.full(n_dates, np.nan)
    for j in range(n_dates):
        fcol = factor_vals[:, j]
        rcol = fwd_returns[:, j]
        mask = ~(np.isnan(fcol) | np.isnan(rcol))
        if mask.sum() < min_obs:
            continue
        rho, _ = spearmanr(fcol[mask], rcol[mask])
        if np.isfinite(rho):
            ics[j] = rho
    return ics


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--forward", type=int, default=20, help="前瞻交易日")
    parser.add_argument("--step", type=int, default=10, help="基金数步长")
    parser.add_argument("--boot", type=int, default=50, help="bootstrap次数")
    parser.add_argument("--max-funds", type=int, default=500, help="最大基金数(0=全部)")
    parser.add_argument("--seed", type=int, default=42, help="随机种子")
    args = parser.parse_args()

    print("加载NAV数据...")
    from core.factor_utils import load_nav_data
    from core.ic_engine import build_monthly_dates
    max_funds = args.max_funds if args.max_funds > 0 else 0
    nav_data = load_nav_data(min_len=252, max_funds=max_funds)
    fund_codes = sorted(nav_data.keys())
    n_funds = len(fund_codes)
    print(f"基金: {n_funds}")

    frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()
    monthly_dates = build_monthly_dates(nav_wide, min_nav=252)
    n_dates = len(monthly_dates)
    print(f"月截面: {n_dates}")

    # 向量化计算：滚动窗口，然后采样月末
    print("向量化计算因子（滚动窗口）...")
    daily_ret = nav_wide.pct_change()

    # 月末日期在daily index中的位置
    month_end_idx = []
    for dt in monthly_dates:
        pos = nav_wide.index.get_indexer([dt], method='ffill')[0]
        if pos >= 0:
            month_end_idx.append(pos)
    month_end_idx = np.array(month_end_idx)

    # 滚动计算 (252日窗口)
    W = 252
    roll_mean = daily_ret.rolling(W, min_periods=120).mean()
    roll_std = daily_ret.rolling(W, min_periods=120).std()
    roll_sum = daily_ret.rolling(W, min_periods=120).sum()

    # 因子: (n_funds, n_dates)
    factors = {}

    # mom_1m: 近22日收益
    mom_1m = nav_wide / nav_wide.shift(22) - 1
    factors["mom_1m"] = mom_1m.values[month_end_idx].T

    # mom_3m
    mom_3m = nav_wide / nav_wide.shift(66) - 1
    factors["mom_3m"] = mom_3m.values[month_end_idx].T

    # mom_6m
    mom_6m = nav_wide / nav_wide.shift(132) - 1
    factors["mom_6m"] = mom_6m.values[month_end_idx].T

    # mom_12m
    mom_12m = nav_wide / nav_wide.shift(252) - 1
    factors["mom_12m"] = mom_12m.values[month_end_idx].T

    # ann_ret: 年化收益
    total_ret = nav_wide / nav_wide.shift(W) - 1
    ann_ret = (1 + total_ret) ** (252 / W) - 1
    factors["ann_ret"] = ann_ret.values[month_end_idx].T

    # volatility: 年化波动率
    vol = roll_std * np.sqrt(252)
    factors["volatility"] = vol.values[month_end_idx].T

    # sharpe
    mean_ann = roll_mean * 252
    sharpe = mean_ann / vol.replace(0, np.nan)
    factors["sharpe"] = sharpe.values[month_end_idx].T

    # max_dd: 近252日最大回撤（向量化）
    print("  计算最大回撤...")
    cummax = nav_wide.cummax()
    drawdown = nav_wide / cummax - 1  # 每日回撤
    max_dd = drawdown.rolling(W, min_periods=120).min()  # 近252日最大回撤
    factors["max_dd"] = max_dd.values[month_end_idx].T

    # sortino: 年化收益/下行波动
    down_ret = daily_ret.clip(upper=0)
    down_std = down_ret.rolling(W, min_periods=120).std() * np.sqrt(252)
    sortino = mean_ann / down_std.replace(0, np.nan)
    factors["sortino"] = sortino.values[month_end_idx].T

    # avg_monthly_ret
    monthly_rets = daily_ret.resample('ME').apply(lambda x: (1+x).prod()-1)
    avg_m = monthly_rets.rolling(12, min_periods=3).mean()
    # 对齐到monthly_dates
    avg_m_aligned = avg_m.reindex(monthly_dates)
    factors["avg_monthly_ret"] = avg_m_aligned.values.T

    # consistency: 月度正收益占比
    pos_m = (monthly_rets > 0).rolling(12, min_periods=3).mean()
    pos_m_aligned = pos_m.reindex(monthly_dates)
    factors["consistency"] = pos_m_aligned.values.T

    factor_names = sorted(factors.keys())
    n_factors = len(factor_names)
    print(f"因子: {n_factors} — {factor_names}")

    # 3D数组
    data = np.stack([factors[fn] for fn in factor_names], axis=2)
    print(f"数据矩阵: {data.shape}")

    # 前瞻收益
    print("计算前瞻收益...")
    fwd_returns = np.full((n_funds, n_dates), np.nan)
    for j, dt in enumerate(monthly_dates):
        future_mask = nav_wide.index > dt
        future_dates = nav_wide.index[future_mask]
        if len(future_dates) < args.forward:
            continue
        fwd_dt = future_dates[args.forward - 1]
        cur_row = nav_wide.loc[dt].values
        fwd_row = nav_wide.loc[fwd_dt].values
        mask = (pd.notna(cur_row) & pd.notna(fwd_row) & (cur_row > 0))
        fwd_returns[mask, j] = fwd_row[mask] / cur_row[mask] - 1

    # 全量排序
    print(f"\n用全量{n_funds}个基金排序因子 (按|IC|)...")
    all_idx = np.arange(n_funds)
    full_ics = {}
    for k in range(n_factors):
        ics = compute_ic_series(data[all_idx, :, k], fwd_returns[all_idx, :])
        valid = ics[~np.isnan(ics)]
        if len(valid) > 0:
            full_ics[factor_names[k]] = float(np.mean(valid))

    sorted_factors = sorted(full_ics.items(), key=lambda x: abs(x[1]), reverse=True)
    print("因子排序:")
    for i, (name, ic) in enumerate(sorted_factors):
        print(f"  {i+1:>2d}. {name:<20s} IC={ic:+.4f}")

    top_names = [f[0] for f in sorted_factors]
    top_indices = [factor_names.index(n) for n in top_names]
    n_top = len(top_names)

    # Bootstrap
    rng = np.random.default_rng(args.seed)
    counts = list(range(20, n_funds + 1, args.step))
    if n_funds not in counts:
        counts.append(n_funds)

    print(f"\n每个基金数bootstrap {args.boot}次，{n_top}个因子...\n")
    header = f"{'基金数':>6s} {'平均std':>10s} {'最大std':>10s} {'P95_std':>10s} {'收敛?':>6s}"
    print(header)
    print("-" * 50)

    convergence_at = None
    THRESHOLD = 0.005

    for n in counts:
        boot_means = []
        for _ in range(args.boot):
            indices = rng.choice(n_funds, size=n, replace=False)
            means = []
            for fidx in top_indices:
                ics = compute_ic_series(data[indices, :, fidx], fwd_returns[indices, :])
                valid = ics[~np.isnan(ics)]
                means.append(float(np.mean(valid)) if len(valid) > 0 else 0.0)
            boot_means.append(means)

        boot_arr = np.array(boot_means)
        factor_stds = boot_arr.std(axis=0)
        avg_std = float(factor_stds.mean())
        max_std = float(factor_stds.max())
        p95_std = float(np.percentile(factor_stds, 95))

        converged = avg_std < THRESHOLD and n >= 30
        mark = "  *" if converged and convergence_at is None else ""
        if converged and convergence_at is None:
            convergence_at = n

        print(f"{n:>6d} {avg_std:>10.4f} {max_std:>10.4f} {p95_std:>10.4f} {'是' if converged else '否':>6s}{mark}")

    print()
    if convergence_at:
        print(f"结论: IC在 {convergence_at} 个基金时收敛 (avg bootstrap std < {THRESHOLD})。")
        print(f"建议缓存构建用至少 {convergence_at} 个基金。")
    else:
        print(f"结论: IC在测试范围内未收敛。")


if __name__ == "__main__":
    main()
