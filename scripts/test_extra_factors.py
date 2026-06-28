"""测试非NAV因子的IC：经理、评级、费率。

复用已有 factor_panels.pkl，只测新因子，省去重算NAV因子的时间。
"""

import io
import pickle
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

DATA_DIR = _ROOT / "data" / "historical"

# 非NAV因子（静态，不随时间变化）
EXTRA_FACTORS = [
    "manager_tenure_days", "manager_aum", "manager_best_return",
    "avg_rating", "star5_count", "fee_rate",
]

MIN_FUNCS_PER_DATE = 50
FORWARD_DAYS = 20


def load_extra_factors() -> pd.DataFrame:
    path = DATA_DIR / "extra_factors.csv"
    return pd.read_csv(path, dtype={"fund_code": str})


def load_factor_panels() -> dict:
    with open(DATA_DIR / "factor_panels.pkl", "rb") as f:
        return pickle.load(f)


def run_single_factor_ic(
    factor_name: str,
    factor_values: dict,
    nav_wide: pd.DataFrame,
    monthly_dates: list,
    forward_days: int = FORWARD_DAYS,
) -> dict:
    """单因子IC分析。"""
    ics = []
    date_ics = []

    for dt in monthly_dates:
        fv = factor_values  # 静态因子，所有日期用同一份
        if len(fv) < MIN_FUNCS_PER_DATE:
            continue

        dt_idx = nav_wide.index.get_loc(dt)
        if dt_idx + forward_days >= len(nav_wide):
            continue

        fwd = nav_wide.iloc[dt_idx + forward_days]
        cur = nav_wide.iloc[dt_idx]

        codes = [c for c in fv if c in nav_wide.columns
                 and pd.notna(fwd.get(c)) and pd.notna(cur.get(c)) and cur[c] > 0]
        if len(codes) < MIN_FUNCS_PER_DATE:
            continue

        vals = [fv[c] for c in codes]
        rets = [fwd[c] / cur[c] - 1 for c in codes]

        ic, pval = spearmanr(vals, rets)
        if not np.isnan(ic):
            ics.append(ic)
            date_ics.append({"date": dt, "ic": ic, "pval": pval, "n": len(codes)})

    if len(ics) < 5:
        return {"factor": factor_name, "avg_ic": np.nan, "stability": 0, "n_periods": 0}

    avg_ic = float(np.mean(ics))
    stability = sum(1 for x in ics if x > 0) / len(ics)
    ic_std = float(np.std(ics))
    ir = avg_ic / ic_std if ic_std > 0 else 0

    return {
        "factor": factor_name,
        "avg_ic": avg_ic,
        "ic_std": ic_std,
        "ir": ir,
        "stability": stability,
        "n_periods": len(ics),
        "date_ics": date_ics,
    }


def main() -> None:
    print("加载数据...", flush=True)
    extra_df = load_extra_factors()
    cache = load_factor_panels()
    nav_wide = cache["nav_wide"]
    monthly_dates = cache["monthly_dates"]
    print(f"  截面: {len(monthly_dates)}, 基金: {len(nav_wide.columns)}", flush=True)

    # 构建静态因子面板（每只基金一个值，所有日期共享）
    factor_maps = {}
    for fname in EXTRA_FACTORS:
        fmap = {}
        for _, row in extra_df.iterrows():
            code = str(row["fund_code"]).zfill(6)
            val = row.get(fname, 0)
            if pd.notna(val) and val != 0:
                fmap[code] = float(val)
        factor_maps[fname] = fmap
        print(f"  {fname}: {len(fmap)} 只基金有数据", flush=True)

    # 逐因子跑IC
    print(f"\n{'='*80}", flush=True)
    print(f"非NAV因子IC测试 ({len(EXTRA_FACTORS)} 个因子)", flush=True)
    print(f"{'='*80}", flush=True)
    print(f"{'因子':<25s} {'IC均值':>8s} {'IC标准差':>8s} {'IR':>6s} {'稳定':>5s} {'期数':>4s} {'判断':>4s}", flush=True)

    results = []
    for fname in EXTRA_FACTORS:
        t0 = time.time()
        r = run_single_factor_ic(fname, factor_maps[fname], nav_wide, monthly_dates)
        elapsed = time.time() - t0

        if np.isnan(r["avg_ic"]):
            print(f"{fname:<25s} {'N/A':>8s} {'':>8s} {'':>6s} {'':>5s} {r['n_periods']:>4d}  跳过", flush=True)
            continue

        tag = "***" if r["avg_ic"] > 0.03 and r["stability"] > 0.6 else (
            "**" if r["avg_ic"] > 0.02 else ("*" if r["avg_ic"] > 0.01 else ""))
        useful = "V" if r["avg_ic"] > 0.03 and r["stability"] > 0.5 else (
            "?" if r["avg_ic"] > 0.01 else "X")

        results.append(r)
        print(f"{fname:<25s} {r['avg_ic']:>8.4f} {r['ic_std']:>8.4f} {r['ir']:>6.2f} "
              f"{r['stability']:>4.0%} {r['n_periods']:>4d} {useful} {tag}  ({elapsed:.1f}s)", flush=True)

    # 排名
    results.sort(key=lambda x: x["avg_ic"], reverse=True)
    print(f"\n{'='*80}", flush=True)
    print(f"非NAV因子排名", flush=True)
    print(f"{'='*80}", flush=True)
    for i, r in enumerate(results, 1):
        useful = "V" if r["avg_ic"] > 0.03 and r["stability"] > 0.5 else (
            "?" if r["avg_ic"] > 0.01 else "X")
        print(f"{i:2d}. {r['factor']:<25s} IC={r['avg_ic']:.4f} IR={r['ir']:.2f} 稳定={r['stability']:.0%} -> {useful}", flush=True)

    # 合并NAV因子IC结果
    nav_ic_path = _ROOT / "results" / "alphalens_ic_summary.csv"
    if nav_ic_path.exists():
        nav_ic = pd.read_csv(nav_ic_path)
        print(f"\n{'='*80}", flush=True)
        print(f"全部因子排名 (NAV + 非NAV)", flush=True)
        print(f"{'='*80}", flush=True)

        all_results = []
        for _, row in nav_ic.iterrows():
            all_results.append({"factor": row["factor"], "avg_ic": row["avg_ic"],
                                "ir": row["ir"], "stability": row["stability"], "source": "NAV"})
        for r in results:
            all_results.append({"factor": r["factor"], "avg_ic": r["avg_ic"],
                                "ir": r["ir"], "stability": r["stability"], "source": "非NAV"})

        all_results.sort(key=lambda x: x["avg_ic"], reverse=True)
        for i, r in enumerate(all_results, 1):
            useful = "V" if r["avg_ic"] > 0.03 and r["stability"] > 0.5 else (
                "?" if r["avg_ic"] > 0.01 else "X")
            print(f"{i:2d}. {r['factor']:<25s} IC={r['avg_ic']:.4f} IR={r['ir']:.2f} "
                  f"稳定={r['stability']:.0%} [{r['source']}] -> {useful}", flush=True)

    # 保存
    out_dir = _ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    summary = [{"factor": r["factor"], "avg_ic": round(r["avg_ic"], 5),
                "ic_std": round(r["ic_std"], 5), "ir": round(r["ir"], 3),
                "stability": round(r["stability"], 3), "n_periods": r["n_periods"]}
               for r in results]
    pd.DataFrame(summary).to_csv(out_dir / "extra_factors_ic.csv", index=False)

    # 保存逐期IC明细
    all_date_ics = []
    for r in results:
        for di in r.get("date_ics", []):
            all_date_ics.append({"factor": r["factor"], **di})
    if all_date_ics:
        pd.DataFrame(all_date_ics).to_csv(out_dir / "extra_factors_ic_detail.csv", index=False)

    print(f"\n结果已保存到 results/extra_factors_ic.csv", flush=True)


if __name__ == "__main__":
    main()
