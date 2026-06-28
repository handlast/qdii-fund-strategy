"""alphalens标准IC测试：对20个因子做逐月截面IC分析。"""

import io
import pickle
import sys
import time
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

DATA_DIR = _ROOT / "data" / "historical"
NAV_DIR = DATA_DIR / "nav"

# 因子计算参数
LOOKBACK_DAYS = 252  # 用于计算因子的历史窗口
FORWARD_DAYS = 20    # 前向收益天数（约1个月）
MIN_FUNCS_PER_DATE = 50  # 每个截面最少基金数

# NAV因子列表
NAV_FACTORS = [
    "sharpe", "sortino", "calmar", "max_drawdown", "volatility",
    "annualized_return", "total_return", "return_consistency",
    "momentum_1m", "momentum_3m", "risk_reward", "years",
]


def load_all_nav(min_days: int = 504) -> dict[str, pd.DataFrame]:
    """加载所有NAV数据。"""
    data = {}
    for f in NAV_DIR.glob("*.csv"):
        code = f.stem
        df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
        if len(df) >= min_days:
            data[code] = df
    return data


def build_nav_wide(nav_data: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """构建宽表：date index × fund_code columns → NAV。"""
    frames = {}
    for code, df in nav_data.items():
        s = df.set_index("date")["nav"]
        frames[code] = s
    wide = pd.DataFrame(frames)
    wide = wide.sort_index()
    # 前向填充（基金净值每个交易日都有，但日期可能不完全对齐）
    wide = wide.ffill()
    return wide


def compute_nav_factors(nav_df: pd.DataFrame, as_of_idx: int) -> dict[str, float]:
    """在指定位置计算NAV因子。"""
    if as_of_idx < LOOKBACK_DAYS:
        return {}
    nav = nav_df["nav"].values[:as_of_idx + 1]
    n = len(nav)
    if n < 60:
        return {}

    dr = np.diff(nav) / nav[:-1]
    years = n / 252
    ann_ret = (nav[-1] / nav[0]) ** (1 / years) - 1 if years > 0 else 0
    ann_vol = float(np.std(dr, ddof=1) * np.sqrt(252))
    sharpe = (ann_ret - 0.02) / ann_vol if ann_vol > 0 else 0

    cm = np.maximum.accumulate(nav)
    dd = (nav - cm) / cm
    max_dd = float(np.min(dd))
    calmar = ann_ret / abs(max_dd) if abs(max_dd) > 1e-8 else 0

    ds = dr[dr < 0]
    ds_std = float(np.std(ds, ddof=1) * np.sqrt(252)) if len(ds) > 10 else ann_vol
    sortino = (ann_ret - 0.02) / ds_std if ds_std > 0 else 0

    mom1 = float(nav[-1] / nav[-20] - 1) if n >= 20 else 0
    mom3 = float(nav[-1] / nav[-60] - 1) if n >= 60 else 0
    rr = ann_ret / abs(max_dd) if abs(max_dd) > 1e-8 else 0

    return {
        "sharpe": sharpe, "sortino": sortino, "calmar": calmar,
        "max_drawdown": max_dd, "volatility": ann_vol,
        "annualized_return": ann_ret, "total_return": nav[-1] / nav[0] - 1,
        "return_consistency": float(np.std(dr)),
        "momentum_1m": mom1, "momentum_3m": mom3,
        "risk_reward": rr, "years": years,
    }


def build_monthly_dates(wide: pd.DataFrame) -> list[pd.Timestamp]:
    """取每月最后一个交易日。"""
    dates = wide.index
    monthly = dates.to_period("M").unique()
    result = []
    for period in monthly:
        mask = dates.to_period("M") == period
        if mask.any():
            result.append(dates[mask][-1])
    return result


def run_single_factor_ic(
    factor_name: str,
    factor_values: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    forward_days: int = FORWARD_DAYS,
) -> dict:
    """单因子IC分析。"""
    dates = sorted(factor_values.keys())
    ics = []
    date_ics = []

    for dt in dates:
        fv = factor_values[dt]
        if len(fv) < MIN_FUNCS_PER_DATE:
            continue

        # 前向收益
        dt_idx = nav_wide.index.get_loc(dt)
        if dt_idx + forward_days >= len(nav_wide):
            continue

        fwd_prices = nav_wide.iloc[dt_idx + forward_days]
        cur_prices = nav_wide.iloc[dt_idx]

        common = [c for c in fv if c in nav_wide.columns]
        common = [c for c in common if pd.notna(fwd_prices.get(c)) and pd.notna(cur_prices.get(c))]
        common = [c for c in common if cur_prices[c] > 0]

        if len(common) < MIN_FUNCS_PER_DATE:
            continue

        vals = [fv[c] for c in common]
        rets = [(fwd_prices[c] / cur_prices[c] - 1) for c in common]

        ic, pval = spearmanr(vals, rets)
        if np.isnan(ic):
            continue

        ics.append(ic)
        date_ics.append({"date": dt, "ic": ic, "pval": pval, "n": len(common)})

    if len(ics) < 5:
        return {"factor": factor_name, "avg_ic": np.nan, "stability": 0, "n_periods": 0}

    avg_ic = float(np.mean(ics))
    stability = sum(1 for x in ics if x > 0) / len(ics)
    ic_std = float(np.std(ics))
    ir = avg_ic / ic_std if ic_std > 0 else 0  # Information Ratio

    return {
        "factor": factor_name,
        "avg_ic": avg_ic,
        "ic_std": ic_std,
        "ir": ir,
        "stability": stability,
        "n_periods": len(ics),
        "max_ic": float(np.max(ics)),
        "min_ic": float(np.min(ics)),
        "date_ics": date_ics,
    }


def main() -> None:
    print("加载NAV数据...")
    nav_data = load_all_nav(min_days=504)
    print(f"  基金: {len(nav_data)}")

    print("构建宽表...")
    nav_wide = build_nav_wide(nav_data)
    print(f"  日期范围: {nav_wide.index[0].date()} ~ {nav_wide.index[-1].date()}")
    print(f"  交易日: {len(nav_wide)}, 基金列: {len(nav_wide.columns)}")

    # 取月末日期
    monthly_dates = build_monthly_dates(nav_wide)
    # 只用有足够历史的日期（需要LOOKBACK_DAYS天历史）
    start_date = nav_wide.index[LOOKBACK_DAYS]
    monthly_dates = [d for d in monthly_dates if d >= start_date]
    print(f"  月末截面: {len(monthly_dates)} 个 (从 {monthly_dates[0].date()} 开始)")

    # 预计算所有因子
    print("\n预计算因子...")
    factor_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {f: {} for f in NAV_FACTORS}

    for di, dt in enumerate(monthly_dates):
        dt_idx = nav_wide.index.get_loc(dt)
        for code, df in nav_data.items():
            # 找到该日期在df中的位置
            code_dates = df["date"]
            mask = code_dates <= dt
            if mask.sum() < 60:
                continue
            as_of_idx = int(mask.sum()) - 1
            factors = compute_nav_factors(df, as_of_idx)
            for fname, val in factors.items():
                if fname in factor_panels:
                    factor_panels[fname].setdefault(dt, {})[code] = val

        if (di + 1) % 24 == 0:
            print(f"  {di+1}/{len(monthly_dates)} 截面")

    # 保存因子面板供 final_selection.py 使用
    cache_file = DATA_DIR / "factor_panels.pkl"
    with open(cache_file, "wb") as f:
        pickle.dump({"factor_panels": factor_panels, "nav_wide": nav_wide, "monthly_dates": monthly_dates}, f)
    print(f"  因子面板已缓存: {cache_file}")

    # 逐因子跑IC
    print(f"\n{'='*80}")
    print(f"单因子IC测试 ({len(NAV_FACTORS)} 个因子, {len(monthly_dates)} 个截面)")
    print(f"{'='*80}")
    print(f"{'因子':<25s} {'IC均值':>8s} {'IC标准差':>8s} {'IR':>6s} {'稳定':>5s} {'期数':>4s} {'判断':>4s}")

    results = []
    for fname in NAV_FACTORS:
        r = run_single_factor_ic(fname, factor_panels[fname], nav_wide)
        if np.isnan(r["avg_ic"]):
            print(f"{fname:<25s} {'N/A':>8s} {'':>8s} {'':>6s} {'':>5s} {r['n_periods']:>4d}  跳过")
            continue

        tag = "***" if r["avg_ic"] > 0.03 and r["stability"] > 0.6 else (
            "**" if r["avg_ic"] > 0.02 else ("*" if r["avg_ic"] > 0.01 else ""))
        useful = "✓" if r["avg_ic"] > 0.03 and r["stability"] > 0.5 else (
            "?" if r["avg_ic"] > 0.01 else "✗")

        results.append(r)
        print(f"{fname:<25s} {r['avg_ic']:>8.4f} {r['ic_std']:>8.4f} {r['ir']:>6.2f} "
              f"{r['stability']:>4.0%} {r['n_periods']:>4d} {useful} {tag}")

    # 排名
    results.sort(key=lambda x: x["avg_ic"], reverse=True)
    print(f"\n{'='*80}")
    print(f"因子排名")
    print(f"{'='*80}")
    for i, r in enumerate(results, 1):
        useful = "✓" if r["avg_ic"] > 0.03 and r["stability"] > 0.5 else (
            "?" if r["avg_ic"] > 0.01 else "✗")
        print(f"{i:2d}. {r['factor']:<25s} IC={r['avg_ic']:.4f} IR={r['ir']:.2f} 稳定={r['stability']:.0%} -> {useful}")

    # 保存结果
    out_dir = _ROOT / "results"
    out_dir.mkdir(exist_ok=True)

    # 汇总表
    summary = [{
        "factor": r["factor"], "avg_ic": round(r["avg_ic"], 5),
        "ic_std": round(r["ic_std"], 5), "ir": round(r["ir"], 3),
        "stability": round(r["stability"], 3), "n_periods": r["n_periods"],
    } for r in results]
    pd.DataFrame(summary).to_csv(out_dir / "alphalens_ic_summary.csv", index=False)

    # 逐期IC明细
    all_date_ics = []
    for r in results:
        for di in r.get("date_ics", []):
            all_date_ics.append({"factor": r["factor"], **di})
    if all_date_ics:
        pd.DataFrame(all_date_ics).to_csv(out_dir / "alphalens_ic_detail.csv", index=False)

    print(f"\n结果已保存到 results/alphalens_ic_summary.csv 和 results/alphalens_ic_detail.csv")


if __name__ == "__main__":
    main()
