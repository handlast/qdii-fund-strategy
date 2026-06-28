"""两阶段穷举权重 + 量化打分选基（优化版）。

Stage 1: 10%步长粗搜
Stage 2: 对Top结果 ±10%范围用5%步长细搜

优化：预计算每期的因子矩阵和前向收益，穷举时只做矩阵乘法+相关系数。

用法：
    python scripts/final_selection.py
"""

import argparse
import io
import pickle
import sys
import time
from itertools import combinations_with_replacement, product
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

DATA_DIR = _ROOT / "data" / "historical"

MIN_IC = 0.02
MIN_STABILITY = 0.45


def load_ic_results() -> pd.DataFrame:
    return pd.read_csv(_ROOT / "results" / "alphalens_ic_summary.csv")


def load_factor_panels() -> dict:
    with open(DATA_DIR / "factor_panels.pkl", "rb") as f:
        return pickle.load(f)


def precompute_matrices(
    factor_panels: dict[str, dict],
    nav_wide: pd.DataFrame,
    monthly_dates: list,
    valid_factors: list[str],
    forward_days: int = 20,
) -> list[dict]:
    """预计算每期的因子矩阵和前向收益，返回numpy数组。"""
    precomputed = []
    for dt in monthly_dates:
        # 找所有因子都有数据的基金
        codes_with_all = set(nav_wide.columns)
        for fname in valid_factors:
            fv = factor_panels[fname].get(dt, {})
            codes_with_all &= set(fv.keys())

        if len(codes_with_all) < 50:
            continue

        dt_idx = nav_wide.index.get_loc(dt)
        if dt_idx + forward_days >= len(nav_wide):
            continue

        fwd = nav_wide.iloc[dt_idx + forward_days]
        cur = nav_wide.iloc[dt_idx]

        codes = [c for c in codes_with_all if pd.notna(fwd.get(c)) and pd.notna(cur.get(c)) and cur[c] > 0]
        if len(codes) < 50:
            continue

        # 因子矩阵 (n_funds, n_factors)
        n = len(codes)
        nf = len(valid_factors)
        factor_matrix = np.zeros((n, nf))
        for fi, fname in enumerate(valid_factors):
            fv = factor_panels[fname][dt]
            for ci, code in enumerate(codes):
                factor_matrix[ci, fi] = fv[code]

        # 前向收益
        fwd_returns = np.array([fwd[c] / cur[c] - 1 for c in codes])

        # Z-Score标准化因子矩阵
        means = factor_matrix.mean(axis=0)
        stds = factor_matrix.std(axis=0)
        stds[stds < 1e-10] = 1.0
        factor_matrix = (factor_matrix - means) / stds

        precomputed.append({
            "factor_matrix": factor_matrix,
            "fwd_returns": fwd_returns,
            "n": n,
        })

    return precomputed


def compute_ic_fast(
    weight_vec: np.ndarray,
    precomputed: list[dict],
) -> dict:
    """用预计算矩阵快速算IC。"""
    ics = []
    for pc in precomputed:
        scores = pc["factor_matrix"] @ weight_vec
        ic, _ = spearmanr(scores, pc["fwd_returns"])
        if not np.isnan(ic):
            ics.append(ic)

    if len(ics) < 5:
        return {"avg_ic": np.nan, "stability": 0, "n_periods": 0}

    return {
        "avg_ic": float(np.mean(ics)),
        "stability": sum(1 for x in ics if x > 0) / len(ics),
        "n_periods": len(ics),
    }


def grid_search_fast(
    valid_factors: list[str],
    precomputed: list[dict],
    step: float = 0.10,
) -> list[dict]:
    """穷举权重组合（优化版）。"""
    n = len(valid_factors)
    slots = int(1 / step)
    combos = list(combinations_with_replacement(range(n), slots))
    print(f"  穷举 {len(combos)} 种组合 ({n}因子, {step:.0%}步长)...", flush=True)

    results = []
    for ci, combo in enumerate(combos):
        w = np.zeros(n)
        for idx in combo:
            w[idx] += step
        r = compute_ic_fast(w, precomputed)
        if not np.isnan(r["avg_ic"]):
            results.append({**r, "weights": dict(zip(valid_factors, w))})
        if (ci + 1) % 5000 == 0:
            print(f"    {ci+1}/{len(combos)} ({len(results)} 有效)", flush=True)

    results.sort(key=lambda x: x["avg_ic"], reverse=True)
    return results


def refine_search_fast(
    coarse_result: dict,
    valid_factors: list[str],
    precomputed: list[dict],
    fine_step: float = 0.05,
    delta: float = 0.10,
) -> list[dict]:
    """对粗搜结果做细搜。只搜非零因子，零因子固定为0。"""
    base = coarse_result["weights"]
    n = len(valid_factors)

    ranges = []
    for f in valid_factors:
        if base.get(f, 0) < 1e-8:
            # 零权重因子不搜，固定为0
            ranges.append([0.0])
        else:
            lo = max(0, base[f] - delta)
            hi = min(1, base[f] + delta)
            vals = [round(v, 2) for v in np.arange(lo, hi + 1e-8, fine_step)]
            ranges.append(vals)

    all_combos = list(product(*ranges))
    valid_combos = [combo for combo in all_combos if abs(sum(combo) - 1.0) < 1e-6]
    print(f"  细搜 {len(valid_combos)} 种组合 (±{delta:.0%}, {fine_step:.0%}步长)...", flush=True)

    results = []
    for ci, combo in enumerate(valid_combos):
        w = np.array(combo)
        r = compute_ic_fast(w, precomputed)
        if not np.isnan(r["avg_ic"]):
            results.append({**r, "weights": dict(zip(valid_factors, w))})
        if (ci + 1) % 2000 == 0:
            print(f"    {ci+1}/{len(valid_combos)} ({len(results)} 有效)", flush=True)

    results.sort(key=lambda x: x["avg_ic"], reverse=True)
    return results


def score_funds(
    weights: dict[str, float],
    factor_panels: dict,
    nav_wide: pd.DataFrame,
    monthly_dates: list,
) -> pd.DataFrame:
    """用最优权重对所有基金打分。"""
    latest_dt = monthly_dates[-1]
    factors = list(weights.keys())

    scores = {}
    for code in nav_wide.columns:
        vals = {}
        valid = True
        for fname in factors:
            fv = factor_panels[fname].get(latest_dt, {})
            if code not in fv:
                valid = False
                break
            vals[fname] = fv[code]
        if not valid:
            continue
        score = sum(vals[f] * w for f, w in weights.items())
        scores[code] = {"total_score": score, **vals}

    df = pd.DataFrame.from_dict(scores, orient="index")
    df.index.name = "code"
    df = df.sort_values("total_score", ascending=False)
    return df


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--top", type=int, default=50)
    parser.add_argument("--stage3-only", action="store_true", help="跳过粗搜和细搜，直接用已知最优做1%精搜")
    args = parser.parse_args()

    print("加载数据...", flush=True)
    ic_df = load_ic_results()
    cache = load_factor_panels()
    factor_panels = cache["factor_panels"]
    nav_wide = cache["nav_wide"]
    monthly_dates = cache["monthly_dates"]
    print(f"  因子: {len(factor_panels)}, 截面: {len(monthly_dates)}, 基金: {len(nav_wide.columns)}", flush=True)

    valid = ic_df[(ic_df["avg_ic"] > MIN_IC) & (ic_df["stability"] > MIN_STABILITY)]
    valid_factors = valid["factor"].tolist()
    print(f"\n有效因子 ({len(valid_factors)}):", flush=True)
    for _, r in valid.iterrows():
        print(f"  {r['factor']:<25s} IC={r['avg_ic']:.4f} 稳定={r['stability']:.0%}", flush=True)

    if len(valid_factors) < 2:
        print("有效因子不足")
        return

    # 预计算矩阵
    print("\n预计算因子矩阵...", flush=True)
    t0 = time.time()
    precomputed = precompute_matrices(factor_panels, nav_wide, monthly_dates, valid_factors)
    print(f"  {len(precomputed)} 期, 耗时 {time.time()-t0:.1f}秒", flush=True)

    # Stage 3 only: 直接用已知最优做1%精搜
    if args.stage3_only:
        # 已知最优权重（来自上一轮 Stage 2）
        best_known = {
            "momentum_1m": 0.50,
            "momentum_3m": 0.25,
            "annualized_return": 0.15,
            "risk_reward": 0.10,
            "sharpe": 0.0,
            "sortino": 0.0,
            "total_return": 0.0,
            "calmar": 0.0,
        }
        # 确保所有 valid_factors 都有值
        for f in valid_factors:
            if f not in best_known:
                best_known[f] = 0.0
        best_known = {f: best_known[f] for f in valid_factors}

        print(f"\n{'='*80}", flush=True)
        print(f"Stage 3: 精搜 (1%步长, ±5%范围)", flush=True)
        print(f"{'='*80}", flush=True)
        print(f"  基准权重:", flush=True)
        for f, v in best_known.items():
            if v > 0:
                print(f"    {f}: {v:.0%}", flush=True)

        t2 = time.time()
        precise = refine_search_fast(
            {"weights": best_known, "avg_ic": 0, "stability": 0, "n_periods": 0},
            valid_factors, precomputed, fine_step=0.01, delta=0.05,
        )
        print(f"  耗时: {time.time()-t2:.1f}秒, 有效: {len(precise)}", flush=True)

        if precise:
            results = precise
        else:
            print("  精搜无有效结果")
            return

        # 跳转到最终输出
        print(f"\n{'='*80}", flush=True)
        print(f"精搜 Top 20", flush=True)
        print(f"{'='*80}", flush=True)
        print(f"{'#':>2} {'IC':>7} {'稳定':>5} {'期':>3} 权重", flush=True)
        for i, r in enumerate(results[:20], 1):
            w_str = " ".join(f"{f[:8]}={v:.0%}" for f, v in r["weights"].items() if v > 0)
            print(f"{i:2d} {r['avg_ic']:>7.4f} {r['stability']:>4.0%} {r['n_periods']:>3d}  {w_str}", flush=True)

        best = results[0]
        print(f"\n{'='*80}", flush=True)
        print(f"最优权重打分: IC={best['avg_ic']:.4f}", flush=True)
        print(f"{'='*80}", flush=True)
        fund_scores = score_funds(best["weights"], factor_panels, nav_wide, monthly_dates)

        universe_path = DATA_DIR / "funds_universe.csv"
        names = {}
        if universe_path.exists():
            udf = pd.read_csv(universe_path, dtype={"code": str})
            udf["code"] = udf["code"].str.zfill(6)
            names = dict(zip(udf["code"], udf["name"]))

        top = fund_scores.head(args.top)
        factor_cols = [c for c in top.columns if c != "total_score"]
        print(f"\nTop {args.top} 基金:", flush=True)
        header = f"{'排名':>4} {'代码':>8} {'总分':>7} "
        for f in factor_cols[:5]:
            header += f"{f[:8]:>8s} "
        header += f"{'名称':>30s}"
        print(header, flush=True)
        print("-" * 80, flush=True)

        for rank, (code, row) in enumerate(top.iterrows(), 1):
            name = names.get(code, "")[:25]
            line = f"{rank:4d} {code:>8s} {row['total_score']:>7.3f} "
            for f in factor_cols[:5]:
                line += f"{row[f]:>8.3f} "
            line += f"{name:>30s}"
            print(line, flush=True)

        out_dir = _ROOT / "results"
        out_dir.mkdir(exist_ok=True)
        w_rows = [{**r["weights"], "avg_ic": r["avg_ic"], "stability": r["stability"], "n_periods": r["n_periods"]}
                  for r in results[:100]]
        pd.DataFrame(w_rows).to_csv(out_dir / "weight_grid_results.csv", index=False)
        fund_scores.to_csv(out_dir / "fund_scores.csv")
        print(f"\n结果已保存到 results/", flush=True)
        return

    # Stage 1: 粗搜 10%
    print(f"\n{'='*80}", flush=True)
    print(f"Stage 1: 粗搜 (10%步长)", flush=True)
    print(f"{'='*80}", flush=True)
    t0 = time.time()
    coarse = grid_search_fast(valid_factors, precomputed, step=0.10)
    print(f"  耗时: {time.time()-t0:.1f}秒, 有效: {len(coarse)}", flush=True)

    print(f"\n粗搜 Top 10:", flush=True)
    print(f"{'#':>2} {'IC':>7} {'稳定':>5} 权重", flush=True)
    for i, r in enumerate(coarse[:10], 1):
        w_str = " ".join(f"{f[:8]}={v:.0%}" for f, v in r["weights"].items() if v > 0)
        print(f"{i:2d} {r['avg_ic']:>7.4f} {r['stability']:>4.0%}  {w_str}", flush=True)

    # Stage 2: 细搜 5% (对粗搜Top 3做±10%范围)
    print(f"\n{'='*80}", flush=True)
    print(f"Stage 2: 细搜 (5%步长, ±10%范围)", flush=True)
    print(f"{'='*80}", flush=True)

    all_fine = []
    for rank, cr in enumerate(coarse[:3], 1):
        print(f"\n  粗搜#{rank} 细搜中...", flush=True)
        t1 = time.time()
        fine = refine_search_fast(cr, valid_factors, precomputed, fine_step=0.05, delta=0.10)
        print(f"  耗时: {time.time()-t1:.1f}秒, 有效: {len(fine)}", flush=True)
        all_fine.extend(fine)

    # 合并去重
    seen = set()
    merged = []
    for r in sorted(all_fine, key=lambda x: x["avg_ic"], reverse=True):
        key = tuple(sorted(r["weights"].items()))
        if key not in seen:
            seen.add(key)
            merged.append(r)

    results = merged
    print(f"\n合并: {len(results)} 种唯一组合", flush=True)

    # Stage 3: 精搜 1% (对细搜Top 1做±5%范围)
    print(f"\n{'='*80}", flush=True)
    print(f"Stage 3: 精搜 (1%步长, ±5%范围)", flush=True)
    print(f"{'='*80}", flush=True)

    best_fine = results[0]
    print(f"  基准: IC={best_fine['avg_ic']:.4f}", flush=True)
    for f, v in best_fine["weights"].items():
        if v > 0:
            print(f"    {f}: {v:.0%}", flush=True)

    t2 = time.time()
    precise = refine_search_fast(best_fine, valid_factors, precomputed, fine_step=0.01, delta=0.05)
    print(f"  耗时: {time.time()-t2:.1f}秒, 有效: {len(precise)}", flush=True)

    if precise and precise[0]["avg_ic"] > results[0]["avg_ic"]:
        results = precise
        print(f"  精搜更优: IC={results[0]['avg_ic']:.4f}", flush=True)
    else:
        print(f"  精搜未超越细搜结果", flush=True)

    # Top 10
    print(f"\n{'='*80}", flush=True)
    print(f"最终 Top 10", flush=True)
    print(f"{'='*80}", flush=True)
    print(f"{'#':>2} {'IC':>7} {'稳定':>5} {'期':>3} 权重", flush=True)
    for i, r in enumerate(results[:10], 1):
        w_str = " ".join(f"{f[:8]}={v:.0%}" for f, v in r["weights"].items() if v > 0)
        print(f"{i:2d} {r['avg_ic']:>7.4f} {r['stability']:>4.0%} {r['n_periods']:>3d}  {w_str}", flush=True)

    # 打分
    best = results[0]
    print(f"\n{'='*80}", flush=True)
    print(f"最优权重打分: IC={best['avg_ic']:.4f}", flush=True)
    print(f"{'='*80}", flush=True)
    fund_scores = score_funds(best["weights"], factor_panels, nav_wide, monthly_dates)

    universe_path = DATA_DIR / "funds_universe.csv"
    names = {}
    if universe_path.exists():
        udf = pd.read_csv(universe_path, dtype={"code": str})
        udf["code"] = udf["code"].str.zfill(6)
        names = dict(zip(udf["code"], udf["name"]))

    top = fund_scores.head(args.top)
    factor_cols = [c for c in top.columns if c != "total_score"]
    print(f"\nTop {args.top} 基金:", flush=True)
    header = f"{'排名':>4} {'代码':>8} {'总分':>7} "
    for f in factor_cols[:5]:
        header += f"{f[:8]:>8s} "
    header += f"{'名称':>30s}"
    print(header, flush=True)
    print("-" * 80, flush=True)

    for rank, (code, row) in enumerate(top.iterrows(), 1):
        name = names.get(code, "")[:25]
        line = f"{rank:4d} {code:>8s} {row['total_score']:>7.3f} "
        for f in factor_cols[:5]:
            line += f"{row[f]:>8.3f} "
        line += f"{name:>30s}"
        print(line, flush=True)

    # 保存
    out_dir = _ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    w_rows = [{**r["weights"], "avg_ic": r["avg_ic"], "stability": r["stability"], "n_periods": r["n_periods"]}
              for r in results[:100]]
    pd.DataFrame(w_rows).to_csv(out_dir / "weight_grid_results.csv", index=False)
    fund_scores.to_csv(out_dir / "fund_scores.csv")
    print(f"\n结果已保存到 results/", flush=True)


if __name__ == "__main__":
    main()
