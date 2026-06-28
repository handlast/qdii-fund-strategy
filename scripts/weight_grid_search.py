"""穷举因子权重：按regime段算IC，找最优/最稳权重。

优化：先预计算所有因子，再穷举权重。
"""

import sys
import time
from itertools import combinations_with_replacement
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

DATA_DIR = _ROOT / "data" / "historical"
NAV_DIR = DATA_DIR / "nav"

FACTORS = ["sharpe", "max_drawdown", "volatility", "calmar", "return_consistency", "momentum_1m", "sortino", "momentum_3m"]
FACTOR_DIR = {
    "sharpe": 1, "calmar": 1, "max_drawdown": -1,
    "volatility": -1, "return_consistency": -1, "momentum_1m": 1,
    "sortino": 1, "momentum_3m": 1,
}


def load_nav_data() -> dict[str, pd.DataFrame]:
    data = {}
    for f in NAV_DIR.glob("*.csv"):
        code = f.stem
        df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
        if len(df) >= 252:
            data[code] = df
    return data


def build_regime_segments() -> list[dict]:
    regimes = pd.read_csv(DATA_DIR / "regimes.csv", parse_dates=["date"])
    regimes["prev"] = regimes["regime"].shift(1)
    regimes["new_seg"] = regimes["regime"] != regimes["prev"]
    seg_ids = regimes["new_seg"].cumsum()

    segments = []
    for sid, grp in regimes.groupby(seg_ids):
        regime = grp["regime"].iloc[0]
        if regime == "unknown":
            continue
        start = grp["date"].iloc[0]
        end = grp["date"].iloc[-1]
        months = max(1, (end - start).days / 30)
        if months < 2:
            continue
        segments.append({"regime": regime, "start": start, "end": end, "months": months})

    return segments


def compute_factors_at(nav_df: pd.DataFrame, as_of: pd.Timestamp) -> dict[str, float]:
    sub = nav_df[nav_df["date"] <= as_of]
    if len(sub) < 60:
        return {}

    nav = sub["nav"].values
    n = len(nav)
    daily_ret = np.diff(nav) / nav[:-1]

    years = n / 252
    ann_ret = (nav[-1] / nav[0]) ** (1 / years) - 1 if years > 0 else 0
    ann_vol = float(np.std(daily_ret, ddof=1) * np.sqrt(252))
    sharpe = (ann_ret - 0.02) / ann_vol if ann_vol > 0 else 0

    cummax = np.maximum.accumulate(nav)
    dd = (nav - cummax) / cummax
    max_dd = float(np.min(dd))
    calmar = ann_ret / abs(max_dd) if abs(max_dd) > 1e-8 else 0

    consistency = float(np.std(daily_ret))

    if n >= 20:
        mom_1m = float((nav[-1] / nav[-20] - 1))
    else:
        mom_1m = 0.0

    if n >= 60:
        mom_3m = float((nav[-1] / nav[-60] - 1))
    else:
        mom_3m = 0.0

    downside = daily_ret[daily_ret < 0]
    downside_std = float(np.std(downside, ddof=1) * np.sqrt(252)) if len(downside) > 10 else ann_vol
    sortino = (ann_ret - 0.02) / downside_std if downside_std > 0 else 0

    return {
        "sharpe": sharpe,
        "max_drawdown": max_dd,
        "volatility": ann_vol,
        "calmar": calmar,
        "return_consistency": consistency,
        "momentum_1m": mom_1m,
        "sortino": sortino,
        "momentum_3m": mom_3m,
    }


def precompute_all(
    nav_data: dict[str, pd.DataFrame],
    segments: list[dict],
) -> list[dict]:
    """预计算每个regime段的所有基金因子值和前向收益。"""
    print("预计算因子...")
    precomputed = []

    for si, seg in enumerate(segments):
        start = seg["start"]
        end = seg["end"]

        raw_factors = {}
        forward_returns = {}

        for code, df in nav_data.items():
            sub_start = df[df["date"] <= start]
            if len(sub_start) < 60:
                continue
            factors = compute_factors_at(df, start)
            if not factors:
                continue

            sub_end = df[(df["date"] >= start) & (df["date"] <= end)]
            if len(sub_end) < 5:
                continue
            fwd_ret = sub_end["nav"].iloc[-1] / sub_end["nav"].iloc[0] - 1

            raw_factors[code] = factors
            forward_returns[code] = fwd_ret

        # Z-Score 归一化
        if len(raw_factors) < 10:
            precomputed.append({"regime": seg["regime"], "normed": {}, "fwd": {}, "n": 0})
            continue

        stats: dict[str, tuple[float, float]] = {}
        for f in FACTORS:
            vals = [d.get(f, 0) for d in raw_factors.values()]
            arr = np.array(vals, dtype=float)
            std = np.std(arr)
            stats[f] = (float(np.mean(arr)), float(std)) if std > 1e-10 else (0.0, 1.0)

        normed = {}
        for code, fdict in raw_factors.items():
            nf = {}
            for f in FACTORS:
                mean, std = stats[f]
                direction = FACTOR_DIR.get(f, 1)
                nf[f] = direction * (fdict.get(f, 0) - mean) / std
            normed[code] = nf

        precomputed.append({
            "regime": seg["regime"],
            "normed": normed,
            "fwd": forward_returns,
            "n": len(raw_factors),
        })
        print(f"  段{si+1}/{len(segments)}: {seg['regime']:8s} {len(raw_factors):3d}基金")

    return precomputed


def compute_ic(precomputed: list[dict], weights: list[float]) -> dict:
    """用预计算的因子值算IC。"""
    ics_by_regime = {"bull": [], "neutral": [], "bear": []}
    all_ics = []

    for pc in precomputed:
        if pc["n"] < 10:
            continue

        normed = pc["normed"]
        fwd = pc["fwd"]

        scores = {}
        for code, fdict in normed.items():
            score = sum(fdict.get(f, 0) * w for f, w in zip(FACTORS, weights))
            scores[code] = score

        common = [c for c in scores if c in fwd]
        if len(common) < 10:
            continue

        score_arr = [scores[c] for c in common]
        ret_arr = [fwd[c] for c in common]

        ic, _ = spearmanr(score_arr, ret_arr)
        if np.isnan(ic):
            continue

        all_ics.append(ic)
        ics_by_regime[pc["regime"]].append(ic)

    if len(all_ics) < 5:
        return {"avg_ic": np.nan, "stability": 0, "bull_ic": 0, "neutral_ic": 0, "bear_ic": 0, "n_seg": 0}

    return {
        "avg_ic": float(np.mean(all_ics)),
        "stability": sum(1 for x in all_ics if x > 0) / len(all_ics),
        "bull_ic": float(np.mean(ics_by_regime["bull"])) if ics_by_regime["bull"] else 0,
        "neutral_ic": float(np.mean(ics_by_regime["neutral"])) if ics_by_regime["neutral"] else 0,
        "bear_ic": float(np.mean(ics_by_regime["bear"])) if ics_by_regime["bear"] else 0,
        "n_seg": len(all_ics),
    }


def main() -> None:
    print("加载数据...")
    nav_data = load_nav_data()
    segments = build_regime_segments()
    print(f"  基金: {len(nav_data)}, regime段: {len(segments)}")

    # 预计算
    precomputed = precompute_all(nav_data, segments)

    # 生成权重组合 (10%步长)
    n = len(FACTORS)
    slots = 10
    combos = list(combinations_with_replacement(range(n), slots))
    weight_vectors = []
    for combo in combos:
        w = [0.0] * n
        for idx in combo:
            w[idx] += 0.1
        weight_vectors.append(w)
    print(f"\n穷举 {len(weight_vectors)} 种权重组合...")

    # 穷举
    t0 = time.time()
    results = []
    for wi, weights in enumerate(weight_vectors):
        r = compute_ic(precomputed, weights)
        if np.isnan(r["avg_ic"]):
            continue

        # 综合评分：IC + 稳定性 + 各regime最低IC
        min_regime_ic = min(r["bull_ic"], r["neutral_ic"], r["bear_ic"]) if r["bear_ic"] != 0 else min(r["bull_ic"], r["neutral_ic"])
        composite = r["avg_ic"] * 0.4 + r["stability"] * 0.3 + min_regime_ic * 0.3

        results.append({
            "weights": weights,
            **r,
            "composite": composite,
        })

    elapsed = time.time() - t0
    print(f"  耗时: {elapsed:.1f}秒")

    results.sort(key=lambda x: x["composite"], reverse=True)

    print(f"\n{'='*80}")
    print(f"穷举完成: {len(results)} 有效组合")
    print(f"{'='*80}")

    # Top 10 最优
    print(f"\nTop 10 最优 (综合评分 = IC×0.4 + 稳定性×0.3 + 最弱regime×0.3):")
    print(f"{'#':>2} {'IC':>7} {'稳定':>5} {'牛IC':>7} {'中IC':>7} {'熊IC':>7} {'段':>2} 权重")
    for i, r in enumerate(results[:10], 1):
        w_str = " ".join(f"{f[:6]}={v:.0%}" for f, v in zip(FACTORS, r["weights"]) if v > 0)
        print(f"{i:2d} {r['avg_ic']:>7.4f} {r['stability']:>4.0%} {r['bull_ic']:>7.4f} {r['neutral_ic']:>7.4f} {r['bear_ic']:>7.4f} {r['n_seg']:>2d}  {w_str}")

    # Top 10 最稳
    by_stab = sorted(results, key=lambda x: (x["stability"], x["avg_ic"]), reverse=True)
    print(f"\nTop 10 最稳 (稳定性优先):")
    print(f"{'#':>2} {'IC':>7} {'稳定':>5} {'牛IC':>7} {'中IC':>7} {'熊IC':>7} {'段':>2} 权重")
    for i, r in enumerate(by_stab[:10], 1):
        w_str = " ".join(f"{f[:6]}={v:.0%}" for f, v in zip(FACTORS, r["weights"]) if v > 0)
        print(f"{i:2d} {r['avg_ic']:>7.4f} {r['stability']:>4.0%} {r['bull_ic']:>7.4f} {r['neutral_ic']:>7.4f} {r['bear_ic']:>7.4f} {r['n_seg']:>2d}  {w_str}")

    # Top 10 最高IC
    by_ic = sorted(results, key=lambda x: x["avg_ic"], reverse=True)
    print(f"\nTop 10 最高IC:")
    print(f"{'#':>2} {'IC':>7} {'稳定':>5} {'牛IC':>7} {'中IC':>7} {'熊IC':>7} {'段':>2} 权重")
    for i, r in enumerate(by_ic[:10], 1):
        w_str = " ".join(f"{f[:6]}={v:.0%}" for f, v in zip(FACTORS, r["weights"]) if v > 0)
        print(f"{i:2d} {r['avg_ic']:>7.4f} {r['stability']:>4.0%} {r['bull_ic']:>7.4f} {r['neutral_ic']:>7.4f} {r['bear_ic']:>7.4f} {r['n_seg']:>2d}  {w_str}")

    # 保存
    out_dir = _ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    out = []
    for r in results:
        row = {
            "avg_ic": round(r["avg_ic"], 5),
            "stability": round(r["stability"], 3),
            "bull_ic": round(r["bull_ic"], 5),
            "neutral_ic": round(r["neutral_ic"], 5),
            "bear_ic": round(r["bear_ic"], 5),
            "composite": round(r["composite"], 5),
            "n_seg": r["n_seg"],
        }
        for f, v in zip(FACTORS, r["weights"]):
            row[f"w_{f}"] = v
        out.append(row)
    pd.DataFrame(out).to_csv(out_dir / "weight_grid_search.csv", index=False)
    print(f"\n完整结果已保存到 results/weight_grid_search.csv")


if __name__ == "__main__":
    main()
