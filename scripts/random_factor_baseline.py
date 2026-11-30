"""随机因子 IC 基线：量化挖掘因子的假阳性率。

方法
----
- 基金池、月截面、前瞻收益与 tsfresh as-of IC 完全一致（198 只池、
  月末截面、T+forward 交易日前瞻收益），保证口径可比。
- 随机因子 = 从真实 as-of 特征矩阵随机抽一列、逐期打乱基金顺序
  （保留真实特征的边际分布，破坏特征-收益联合关系）。每随机因子按
  与真实 IC 相同的 common 过滤逐月计算截面 Spearman IC，聚合出
  |IC| 的零分布。
- 真实因子 |IC| 分布来自最新 tsfresh_ic_asof_*.json。多重检验下
  必然出现假阳性：真实因子中 |IC| 超过随机基线 p95/p99 的比例，
  配合随机分档占比（期望假阳性率）一起解读。

用法：
    python scripts/random_factor_baseline.py                # 默认 300 随机因子
    python scripts/random_factor_baseline.py --n-random 500 --seed 7
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_utils import load_source_identified_nav_data
from scripts.tsfresh_asof_snapshots import build_resolved_nav_wide, monthly_dates_with_forward

log = logging.getLogger("random_baseline")

SNAPSHOT_DIR = DATA_DIR / "factor" / "tsfresh" / "asof"
IC_DIR = DATA_DIR / "factor" / "tsfresh"
OUT_DIR = DATA_DIR / "factor" / "random"


def load_latest_snapshot() -> pd.DataFrame:
    files = sorted(SNAPSHOT_DIR.glob("tsfresh_features_*.csv"), reverse=True)
    if not files:
        raise FileNotFoundError(f"无 as-of 快照: {SNAPSHOT_DIR}")
    df = pd.read_csv(files[0], index_col=0)
    df.index = df.index.astype(str).str.zfill(6)
    log.info("最新快照: %s (%d 基金 x %d 特征)", files[0].name, len(df), df.shape[1])
    return df


def load_real_abs_ics() -> list[float]:
    files = sorted(IC_DIR.glob("tsfresh_ic_asof_*.json"), reverse=True)
    if not files:
        raise FileNotFoundError(f"无 tsfresh IC: {IC_DIR}")
    data = json.loads(files[0].read_text("utf-8"))
    results = data.get("results", {})
    ics = [abs(float(v.get("spearman_ic", 0))) for v in results.values()]
    log.info("真实因子: %d 个 (来源 %s)", len(ics), files[0].name)
    return ics


def random_factor_ics(
    snapshot: pd.DataFrame,
    nav_wide: pd.DataFrame,
    monthly: list[pd.Timestamp],
    forward_days: int,
    min_funds: int,
    n_random: int,
    seed: int,
) -> list[float]:
    """生成 n_random 个随机因子，每个返回其逐月 IC 的均值。"""
    rng = np.random.default_rng(seed)
    fwd = nav_wide.shift(-forward_days) / nav_wide - 1.0
    feature_cols = list(snapshot.columns)
    out: list[float] = []
    for r in range(n_random):
        col = feature_cols[r % len(feature_cols)]
        monthly_ics: list[float] = []
        for dt in monthly:
            if dt not in nav_wide.index or dt not in fwd.index:
                continue
            cur = nav_wide.loc[dt]
            fwd_row = fwd.loc[dt]
            vals = snapshot[col].dropna()
            if len(vals) < min_funds:
                continue
            common = vals.index.intersection(cur.index)
            common = common[(cur[common] > 0) & fwd_row[common].notna()]
            if len(common) < min_funds:
                continue
            # 打乱特征在 common 基金上的取值：保留边际分布、破坏联合关系
            x = rng.permutation(vals[common].to_numpy(dtype=float))
            ic, _ = spearmanr(x, fwd_row[common].to_numpy(dtype=float))
            if np.isfinite(ic):
                monthly_ics.append(float(ic))
        if monthly_ics:
            out.append(float(np.mean(monthly_ics)))
    return out


def quantiles(arr: np.ndarray, qs: list[float]) -> dict[str, float]:
    return {f"p{int(q * 100)}": round(float(np.percentile(arr, q * 100)), 6) for q in qs}


def main() -> None:
    parser = argparse.ArgumentParser(description="随机因子 IC 基线")
    parser.add_argument("--n-random", type=int, default=300, help="随机因子数量")
    parser.add_argument("--forward", type=int, default=20, help="前瞻交易日")
    parser.add_argument("--min-nav", type=int, default=252)
    parser.add_argument("--min-funds", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    t0 = time.time()

    log.info("加载 NAV 池（与 tsfresh as-of 同口径）...")
    nav_data = load_source_identified_nav_data(args.min_nav)
    log.info("  有效基金: %d", len(nav_data))
    nav_wide = build_resolved_nav_wide(nav_data)
    monthly = monthly_dates_with_forward(nav_wide, args.min_nav, args.forward, 999)
    log.info("  月截面: %d 个 (%s ~ %s)", len(monthly), monthly[0].date(), monthly[-1].date())

    snapshot = load_latest_snapshot()
    real_abs = np.asarray(load_real_abs_ics(), dtype=float)

    log.info("生成 %d 个随机因子（置换基金标签，seed=%d）...", args.n_random, args.seed)
    random_mean_ics = np.asarray(
        random_factor_ics(
            snapshot, nav_wide, monthly, args.forward, args.min_funds,
            args.n_random, args.seed,
        ),
        dtype=float,
    )
    random_abs = np.abs(random_mean_ics)
    log.info("  随机 |mean IC|: mean=%.4f p95=%.4f p99=%.4f max=%.4f",
             random_abs.mean(), *np.percentile(random_abs, [95, 99]), random_abs.max())

    rq = quantiles(random_abs, [0.5, 0.9, 0.95, 0.99])
    p95, p99 = rq["p95"], rq["p99"]
    n_above_95 = int((real_abs > p95).sum())
    n_above_99 = int((real_abs > p99).sum())

    bands = []
    for threshold in [0.02, 0.05, 0.1, 0.15, 0.2]:
        real_pct = float((real_abs >= threshold).mean())
        random_pct = float((random_abs >= threshold).mean())
        bands.append({
            "min_abs_ic": threshold,
            "real_pct": round(real_pct, 4),
            "random_pct": round(random_pct, 4),
            "real_n": int((real_abs >= threshold).sum()),
            "random_n": int((random_abs >= threshold).sum()),
        })

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUT_DIR / f"random_factor_baseline_{pd.Timestamp.now().strftime('%Y-%m-%d')}.json"
    payload = {
        "mined_at": pd.Timestamp.now().isoformat(),
        "method": "permutation_ic_baseline",
        "n_random": len(random_abs),
        "n_real": len(real_abs),
        "forward_days": args.forward,
        "funds_tested": len(nav_data),
        "n_months": len(monthly),
        "seed": args.seed,
        "random_dist": {**rq, "mean": round(float(random_abs.mean()), 6), "std": round(float(random_abs.std()), 6), "max": round(float(random_abs.max()), 6)},
        "real_dist": {**quantiles(real_abs, [0.5, 0.9, 0.95, 0.99]), "max": round(float(real_abs.max()), 6)},
        "false_positive": {
            "random_p95": p95,
            "random_p99": p99,
            "real_above_p95": n_above_95,
            "real_above_p95_pct": round(n_above_95 / len(real_abs), 4),
            "real_above_p99": n_above_99,
            "real_above_p99_pct": round(n_above_99 / len(real_abs), 4),
            "note": "真实因子 |IC| 超过随机基线分位数的比例；多重检验下 p95 期望假阳性约 5%",
        },
        "bands": bands,
        "distributions": {
            "random_abs_ics": [round(float(v), 6) for v in random_abs],
            "real_abs_ics": [round(float(v), 6) for v in real_abs],
        },
    }
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("保存: %s (耗时 %.1f 秒)", out_file, time.time() - t0)

    print(f"\n{'='*90}")
    print(f"  随机因子 IC 基线 -- 真实 {len(real_abs)} vs 随机 {len(random_abs)} (forward={args.forward}d)")
    print(f"{'='*90}")
    print(f"  随机 |IC| 分位: p50={rq['p50']:.4f} p90={rq['p90']:.4f} p95={rq['p95']:.4f} p99={rq['p99']:.4f} max={random_abs.max():.4f}")
    print(f"  真实 |IC| 分位: p50={np.percentile(real_abs,50):.4f} p95={np.percentile(real_abs,95):.4f} p99={np.percentile(real_abs,99):.4f} max={real_abs.max():.4f}")
    print(f"  真实超过随机 p95: {n_above_95}/{len(real_abs)} ({n_above_95/len(real_abs):.1%})")
    print(f"  真实超过随机 p99: {n_above_99}/{len(real_abs)} ({n_above_99/len(real_abs):.1%})")
    print(f"  分档占比 (真实 vs 随机):")
    for b in bands:
        print(f"    |IC|>={b['min_abs_ic']:<5} 真实 {b['real_pct']:.1%} ({b['real_n']})  vs  随机 {b['random_pct']:.1%} ({b['random_n']})")


if __name__ == "__main__":
    main()
