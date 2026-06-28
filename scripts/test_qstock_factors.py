"""测试qstock因子IC：同类排名、持仓集中度。

复用已有 factor_panels.pkl，只测新因子。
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

MIN_FUNCS_PER_DATE = 50
FORWARD_DAYS = 20


def load_factor_panels() -> dict:
    with open(DATA_DIR / "factor_panels.pkl", "rb") as f:
        return pickle.load(f)


def build_rank_factors(perf_df: pd.DataFrame) -> dict[str, dict[str, float]]:
    """从排名数据构造因子。返回 {factor_name: {code: value}}。"""
    # 只看近1年排名（最有意义）
    periods = {
        "近1月": "rank_1m",
        "近3月": "rank_3m",
        "近6月": "rank_6m",
        "近1年": "rank_1y",
        "近2年": "rank_2y",
        "近3年": "rank_3y",
    }

    factors = {}
    for period_label, factor_name in periods.items():
        sub = perf_df[perf_df["period"] == period_label].copy()
        if sub.empty:
            continue

        # 排名分位数 = 排名/总数（越小越好，所以取反）
        sub["peer_rank"] = pd.to_numeric(sub["peer_rank"], errors="coerce")
        sub["peer_count"] = pd.to_numeric(sub["peer_count"], errors="coerce")
        sub = sub.dropna(subset=["peer_rank", "peer_count"])
        sub = sub[sub["peer_count"] > 0]

        # 取每只基金最新一期
        sub = sub.drop_duplicates(subset=["fund_code"], keep="last")
        sub["rank_pct"] = sub["peer_rank"] / sub["peer_count"]  # 0=最好, 1=最差

        fmap = {}
        for _, row in sub.iterrows():
            code = str(row["fund_code"]).zfill(6)
            # 转换为"越大越好"（1 - rank_pct）
            fmap[code] = 1.0 - float(row["rank_pct"])
        factors[factor_name] = fmap

    # 超额收益 = 基金收益 - 同类平均
    for period_label in ["近1月", "近3月", "近6月", "近1年"]:
        sub = perf_df[perf_df["period"] == period_label].copy()
        if sub.empty:
            continue

        sub["return_pct"] = pd.to_numeric(sub["return_pct"], errors="coerce")
        sub["peer_avg"] = pd.to_numeric(sub["peer_avg"], errors="coerce")
        sub = sub.dropna(subset=["return_pct", "peer_avg"])
        sub = sub.drop_duplicates(subset=["fund_code"], keep="last")
        sub["excess"] = sub["return_pct"] - sub["peer_avg"]

        factor_name = f"excess_{period_label.replace('近', '').replace('月', 'm').replace('年', 'y')}"
        fmap = {}
        for _, row in sub.iterrows():
            code = str(row["fund_code"]).zfill(6)
            fmap[code] = float(row["excess"])
        factors[factor_name] = fmap

    return factors


def build_position_factors(pos_df: pd.DataFrame) -> dict[str, dict[str, float]]:
    """从持仓数据构造因子。返回 {factor_name: {code: value}}。"""
    factors = {}

    # 取每只基金最新一期
    pos_df["date"] = pd.to_datetime(pos_df["date"], errors="coerce")
    latest = pos_df.sort_values("date").drop_duplicates(subset=["fund_code"], keep="last")

    for col, factor_name in [("top1_pct", "hold_top1"), ("top5_pct", "hold_top5"),
                              ("top10_pct", "hold_top10"), ("n_stocks", "hold_n_stocks")]:
        fmap = {}
        for _, row in latest.iterrows():
            code = str(row["fund_code"]).zfill(6)
            val = row[col]
            if pd.notna(val) and val > 0:
                fmap[code] = float(val)
        factors[factor_name] = fmap

    # 持仓变化（如果有2期数据，算变化幅度）
    if len(pos_df) > 0:
        pos_df_sorted = pos_df.sort_values("date")
        changes = {}
        for code, grp in pos_df_sorted.groupby("fund_code"):
            if len(grp) < 2:
                continue
            # 前后两期top10_pct的变化
            vals = grp["top10_pct"].values
            if len(vals) >= 2 and pd.notna(vals[-1]) and pd.notna(vals[-2]):
                code = str(code).zfill(6)
                changes[code] = abs(float(vals[-1]) - float(vals[-2]))
        factors["hold_change"] = changes

    return factors


def run_single_factor_ic(
    factor_name: str,
    factor_values: dict[str, float],
    nav_wide: pd.DataFrame,
    monthly_dates: list,
    forward_days: int = FORWARD_DAYS,
) -> dict:
    """单因子IC分析。"""
    ics = []
    date_ics = []

    for dt in monthly_dates:
        if len(factor_values) < MIN_FUNCS_PER_DATE:
            continue

        dt_idx = nav_wide.index.get_loc(dt)
        if dt_idx + forward_days >= len(nav_wide):
            continue

        fwd = nav_wide.iloc[dt_idx + forward_days]
        cur = nav_wide.iloc[dt_idx]

        codes = [c for c in factor_values if c in nav_wide.columns
                 and pd.notna(fwd.get(c)) and pd.notna(cur.get(c)) and cur[c] > 0]
        if len(codes) < MIN_FUNCS_PER_DATE:
            continue

        vals = [factor_values[c] for c in codes]
        rets = [fwd[c] / cur[c] - 1 for c in codes]

        ic, pval = spearmanr(vals, rets)
        if not np.isnan(ic):
            ics.append(ic)
            date_ics.append({"date": dt, "ic": ic, "pval": pval, "n": len(codes)})

    if len(ics) < 5:
        return {"factor": factor_name, "avg_ic": np.nan, "stability": 0, "n_periods": 0,
                "ic_std": 0, "ir": 0, "date_ics": []}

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
    cache = load_factor_panels()
    nav_wide = cache["nav_wide"]
    monthly_dates = cache["monthly_dates"]
    print(f"  截面: {len(monthly_dates)}, 基金: {len(nav_wide.columns)}", flush=True)

    # 加载qstock数据
    perf_path = DATA_DIR / "qstock_performance.csv"
    pos_path = DATA_DIR / "qstock_position.csv"

    all_factors = {}

    if perf_path.exists():
        perf = pd.read_csv(perf_path, dtype={"fund_code": str})
        rank_factors = build_rank_factors(perf)
        all_factors.update(rank_factors)
        print(f"  排名因子: {len(rank_factors)} 个", flush=True)

    if pos_path.exists():
        pos = pd.read_csv(pos_path, dtype={"fund_code": str})
        pos_factors = build_position_factors(pos)
        all_factors.update(pos_factors)
        print(f"  持仓因子: {len(pos_factors)} 个", flush=True)

    if not all_factors:
        print("无数据可测")
        return

    # 逐因子跑IC
    print(f"\n{'='*80}", flush=True)
    print(f"qstock因子IC测试 ({len(all_factors)} 个因子)", flush=True)
    print(f"{'='*80}", flush=True)
    print(f"{'因子':<25s} {'IC均值':>8s} {'IC标准差':>8s} {'IR':>6s} {'稳定':>5s} {'期数':>4s} {'判断':>4s}", flush=True)

    results = []
    for fname, fmap in all_factors.items():
        t0 = time.time()
        r = run_single_factor_ic(fname, fmap, nav_wide, monthly_dates)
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
    print(f"qstock因子排名", flush=True)
    print(f"{'='*80}", flush=True)
    for i, r in enumerate(results, 1):
        useful = "V" if r["avg_ic"] > 0.03 and r["stability"] > 0.5 else (
            "?" if r["avg_ic"] > 0.01 else "X")
        print(f"{i:2d}. {r['factor']:<25s} IC={r['avg_ic']:.4f} IR={r['ir']:.2f} 稳定={r['stability']:.0%} -> {useful}", flush=True)

    # 合并全部因子排名
    nav_ic_path = _ROOT / "results" / "alphalens_ic_summary.csv"
    extra_ic_path = _ROOT / "results" / "extra_factors_ic.csv"
    if nav_ic_path.exists():
        nav_ic = pd.read_csv(nav_ic_path)
        print(f"\n{'='*80}", flush=True)
        print(f"全部因子排名 (NAV + 非NAV + qstock)", flush=True)
        print(f"{'='*80}", flush=True)

        all_results = []
        for _, row in nav_ic.iterrows():
            all_results.append({"factor": row["factor"], "avg_ic": row["avg_ic"],
                                "ir": row["ir"], "stability": row["stability"], "source": "NAV"})
        if extra_ic_path.exists():
            extra_ic = pd.read_csv(extra_ic_path)
            for _, row in extra_ic.iterrows():
                all_results.append({"factor": row["factor"], "avg_ic": row["avg_ic"],
                                    "ir": row["ir"], "stability": row["stability"], "source": "非NAV"})
        for r in results:
            all_results.append({"factor": r["factor"], "avg_ic": r["avg_ic"],
                                "ir": r["ir"], "stability": r["stability"], "source": "qstock"})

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
    pd.DataFrame(summary).to_csv(out_dir / "qstock_factors_ic.csv", index=False)

    all_date_ics = []
    for r in results:
        for di in r.get("date_ics", []):
            all_date_ics.append({"factor": r["factor"], **di})
    if all_date_ics:
        pd.DataFrame(all_date_ics).to_csv(out_dir / "qstock_factors_ic_detail.csv", index=False)

    print(f"\n结果已保存到 results/qstock_factors_ic.csv", flush=True)


if __name__ == "__main__":
    main()
