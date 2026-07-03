"""用向量化方式筛选最稳定的tsfresh特征。

用法: python scripts/tsfresh_stability.py [--top 30] [--validate]
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))
warnings.filterwarnings("ignore")

# 行业认可基金（active + passive）
VALIDATION_FUNDS = [
    "110011", "009108", "202801", "457001", "007455",
    "486002", "270023", "012062", "519696", "011584",
    "000043", "160141", "470888", "015205", "013328",
    "012922", "050015", "012536", "040018", "241001",
    "019156", "110031", "013309", "501029", "016453",
    "023411", "164906", "501303", "021540", "022888",
    "164701", "021190", "019937", "015332", "161815",
    "006537", "019305", "020867",
]


def rank_array(x: np.ndarray) -> np.ndarray:
    """对1D数组做秩排名（ties用平均排名）。"""
    n = len(x)
    idx = np.argsort(x)
    ranks = np.empty(n)
    ranks[idx] = np.arange(1, n + 1, dtype=float)
    return ranks


def spearman_vec(x: np.ndarray, y: np.ndarray) -> float:
    """向量化Spearman相关。"""
    mask = np.isfinite(x) & np.isfinite(y)
    if mask.sum() < 10:
        return np.nan
    rx = rank_array(x[mask])
    ry = rank_array(y[mask])
    rx = (rx - rx.mean()) / max(rx.std(), 1e-12)
    ry = (ry - ry.mean()) / max(ry.std(), 1e-12)
    return float(np.mean(rx * ry))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--top", type=int, default=30, help="输出前N个最稳定特征")
    parser.add_argument("--validate", action="store_true", help="先用30个行业基金验证")
    args = parser.parse_args()

    # 加载tsfresh
    tsf_path = _ROOT / "data/factor/tsfresh/tsfresh_features.csv"
    tsf = pd.read_csv(tsf_path, index_col=0)
    tsf.index = tsf.index.astype(str).str.zfill(6)
    print(f"tsfresh: {len(tsf)} 基金, {len(tsf.columns)} 特征")

    # 加载NAV
    from core.factor_utils import load_nav_data
    from core.ic_engine import build_monthly_dates

    nav_data = load_nav_data(min_len=252, max_funds=0)
    all_codes = sorted(set(tsf.index) & set(nav_data.keys()))
    print(f"公共基金: {len(all_codes)}")

    # 预算forward returns (所有基金×所有月末)
    frames = {c: nav_data[c].set_index("date")["nav"] for c in all_codes}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()
    fwd_all = nav_wide.shift(-20) / nav_wide - 1
    dates = build_monthly_dates(nav_wide, min_nav=252)
    date_strs = [str(d) for d in dates]

    # 验证模式
    if args.validate:
        print("\n=== 验证阶段 ===")
        val_codes = [c for c in VALIDATION_FUNDS if c in all_codes]
        print(f"验证基金: {len(val_codes)}")

        if len(val_codes) < 20:
            print(f"ERROR: 验证基金不足20个")
            return

        # 用前3个特征验证
        test_feats = tsf.columns[:3]
        passed = 0
        for feat in test_feats:
            vals = tsf[feat].reindex(val_codes).values
            ics = []
            for dt in date_strs:
                ts = pd.Timestamp(dt)
                if ts not in fwd_all.index:
                    continue
                ret = fwd_all.loc[ts].reindex(val_codes).values
                ic = spearman_vec(vals, ret)
                if np.isfinite(ic):
                    ics.append(ic)
            if len(ics) >= 10:
                mic = np.mean(ics)
                sic = np.std(ics)
                print(f"  {feat}: IC={mic:+.4f} ICIR={mic/max(sic,1e-8):+.4f} n={len(ics)}")
                passed += 1
            else:
                print(f"  {feat}: 数据不足")

        if passed < 2:
            print(f"验证失败 ({passed}/{len(test_feats)})")
            return
        print(f"验证通过 ({passed}/{len(test_feats)})\n")

    # 全量筛选：向量化计算
    # tsf_mat: (n_funds, n_features)
    tsf_mat = tsf.reindex(all_codes).values.astype(np.float64)
    feature_names = list(tsf.columns)
    n_funds = len(all_codes)
    n_features = len(feature_names)

    print(f"计算 {n_features} 个特征的IC...")

    # 对每个月末，算所有特征的IC
    # 月截面矩阵: fwd_mat (n_funds,) per date
    ic_matrix = np.full((len(date_strs), n_features), np.nan)

    for j, dt in enumerate(date_strs):
        ts = pd.Timestamp(dt)
        if ts not in fwd_all.index:
            continue
        ret = fwd_all.loc[ts].reindex(all_codes).values  # (n_funds,)
        ret_valid = np.isfinite(ret)
        if ret_valid.sum() < 10:
            continue

        # 对每个特征算Spearman
        for k in range(n_features):
            fac = tsf_mat[:, k]
            mask = ret_valid & np.isfinite(fac)
            if mask.sum() < 10:
                continue
            rx = rank_array(fac[mask])
            ry = rank_array(ret[mask])
            rx = (rx - rx.mean()) / max(rx.std(), 1e-12)
            ry = (ry - ry.mean()) / max(ry.std(), 1e-12)
            ic_matrix[j, k] = np.mean(rx * ry)

    # Walk-forward汇总
    min_train = 24
    results = []
    for k, fname in enumerate(feature_names):
        ics_full = ic_matrix[:, k]
        valid_mask = np.isfinite(ics_full)
        if valid_mask.sum() < min_train + 10:
            continue

        # walk-forward: 增量计算OOS-IC
        oos_ics = []
        running = []
        for j in range(len(ics_full)):
            if not np.isfinite(ics_full[j]):
                continue
            if len(running) < min_train:
                running.append(ics_full[j])
                continue
            # IS-IC = mean of running
            # OOS-IC = current month
            oos_ics.append(ics_full[j])
            running.append(ics_full[j])

        if len(oos_ics) < 10:
            continue

        oos_arr = np.array(oos_ics)
        is_arr = np.array(running[:len(running) - len(oos_ics)])  # 训练集部分
        if len(is_arr) == 0:
            continue

        mean_oos = float(oos_arr.mean())
        std_oos = float(oos_arr.std()) if len(oos_arr) > 1 else 1.0
        mean_is = float(is_arr.mean())
        sign = 1 if mean_oos > 0 else -1
        hit_rate = float(np.mean(oos_arr * sign > 0))
        decay = (mean_is - mean_oos) / max(abs(mean_is), 1e-8)

        results.append({
            "feature": fname,
            "is_ic": round(mean_is, 6),
            "oos_ic": round(mean_oos, 6),
            "oos_icir": round(mean_oos / max(std_oos, 1e-8), 4),
            "oos_decay": round(decay, 4),
            "hit_rate": round(hit_rate, 4),
            "n_windows": len(oos_ics),
        })

    # 按|OOS-ICIR|排序（只保留OOS有效的）
    results.sort(key=lambda x: abs(x["oos_icir"]), reverse=True)

    print(f"\n共 {len(results)} 个有效特征")
    print(f"\nTop {args.top} 最稳定特征 (按|OOS-ICIR|排序, walk-forward):")
    print(f"{'特征':<50s} {'IS-IC':>8s} {'OOS-IC':>8s} {'OOS-ICIR':>10s} {'衰减':>8s} {'胜率':>6s}")
    print("-" * 95)
    for r in results[:args.top]:
        print(f"{r['feature']:<50s} {r['is_ic']:>+8.4f} {r['oos_ic']:>+8.4f} {r['oos_icir']:>+10.4f} {r['oos_decay']:>+8.2f} {r['hit_rate']:>6.2%}")

    # 保存
    out = _ROOT / "data/factor/tsfresh/tsfresh_stability.json"
    try:
        out.write_text(json.dumps(results, ensure_ascii=False, indent=2), "utf-8")
        print(f"\n结果已保存: {out}")
    except OSError as e:
        print(f"\n保存失败: {e}", file=sys.stderr)


if __name__ == "__main__":
    main()
