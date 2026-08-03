"""两池因子IC测试：QDII池 vs 政策红利池，各自独立regime和IC。

用法：
    python scripts/pool_ic_test.py
    python scripts/pool_ic_test.py --min-nav 120
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.ic_engine import compute_ic
from core.factor_utils import (
    FACTOR_DIRECTION,
    NAV_DIR,
    load_universe,
)
from scripts._backtest_common import (
    DEFAULT_RETURN_BASIS,
    get_period_return,
    load_nav_frames_strict,
    select_return_nav_frame,
    build_research_run_manifest,
    versioned_research_output_dir,
    write_research_run_manifest,
)


# ── 池子映射 ──────────────────────────────────────────────────────────────

POOL_MAP = {
    "bond": "qdii", "passive": "qdii", "active": "qdii", "other": "qdii",
    "policy_other": "policy", "policy_消费": "policy",
}

BENCHMARK = {
    "qdii": DATA_DIR / "benchmark_sp500.csv",
    "policy": DATA_DIR / "benchmark_csi300.csv",
}


# ── 基准数据 ──────────────────────────────────────────────────────────────


def fetch_csi300() -> pd.DataFrame:
    """拉取沪深300日线，缓存到本地。"""
    cache = BENCHMARK["policy"]
    if cache.exists():
        return pd.read_csv(cache, parse_dates=["date"])

    import akshare as ak
    print("拉取沪深300指数...")
    df = ak.stock_zh_index_daily(symbol="sh000300")
    df["date"] = pd.to_datetime(df["date"])
    df = df[["date", "close"]].dropna().sort_values("date").reset_index(drop=True)
    df.to_csv(cache, index=False)
    print(f"  {len(df)} 条, {df['date'].iloc[0]} ~ {df['date'].iloc[-1]}")
    return df


# ── Regime 划分 ────────────────────────────────────────────────────────────


def compute_regime(bench_path: Path, method: str = "ma_mom") -> pd.DataFrame:
    """计算regime：MA200 + 动量组合。

    method: "ma_mom" = 均线+动量, "markov" = Markov区制转换
    """
    df = pd.read_csv(bench_path, parse_dates=["date"]).sort_values("date")
    df = df.set_index("date")

    # 按月末重采样
    monthly = df["close"].resample("ME").last().dropna()
    monthly = monthly.to_frame("close")

    if method == "ma_mom":
        # MA200 + 3月动量
        monthly["ma200"] = monthly["close"].rolling(200, min_periods=100).mean()
        monthly["mom_3m"] = monthly["close"].pct_change(3) * 100

        def classify(row):
            if pd.isna(row["ma200"]) or pd.isna(row["mom_3m"]):
                return "unknown"
            above_ma = row["close"] > row["ma200"]
            mom = row["mom_3m"]
            if above_ma and mom > 3:
                return "bull"
            elif not above_ma and mom < -3:
                return "bear"
            else:
                return "neutral"

        monthly["regime"] = monthly.apply(classify, axis=1)

    elif method == "markov":
        from statsmodels.tsa.regime_switching.markov_regression import MarkovRegression
        ret = monthly["close"].pct_change().dropna()
        model = MarkovRegression(ret, k_regimes=2, switching_variance=True)
        result = model.fit(maxiter=200, em_iter=50)
        probs = result.smoothed_marginal_probabilities
        # regime 0 = 低收益(熊), regime 1 = 高收益(牛)
        monthly["regime"] = "neutral"
        monthly.loc[probs[0] > 0.7, "regime"] = "bear"
        monthly.loc[probs[1] > 0.7, "regime"] = "bull"

    return monthly.reset_index()[["date", "close", "regime"]]


def build_segments(regime_df: pd.DataFrame) -> list[dict]:
    """把regime时间序列切成段。"""
    regime_df["prev"] = regime_df["regime"].shift(1)
    regime_df["new_seg"] = regime_df["regime"] != regime_df["prev"]
    seg_ids = regime_df["new_seg"].cumsum()
    segments = []
    for _, grp in regime_df.groupby(seg_ids):
        regime = grp["regime"].iloc[0]
        if regime == "unknown":
            continue
        start, end = grp["date"].iloc[0], grp["date"].iloc[-1]
        if max(1, (end - start).days / 30) < 2:
            continue
        segments.append({"regime": regime, "start": start, "end": end})
    return segments


# ── 因子计算 ──────────────────────────────────────────────────────────────


def compute_nav_factors(nav: np.ndarray) -> dict[str, float]:
    """从NAV序列计算全部因子。"""
    n = len(nav)
    if n < 60:
        return {}
    dr = np.diff(nav) / nav[:-1]
    years = n / 252

    # 基础收益风险
    ann_ret = (nav[-1] / nav[0]) ** (1 / max(years, 0.1)) - 1
    ann_vol = float(np.std(dr, ddof=1) * np.sqrt(252))
    sharpe = (ann_ret - 0.02) / ann_vol if ann_vol > 0 else 0

    # 回撤
    peak = np.maximum.accumulate(nav)
    dd = (nav - peak) / peak
    max_dd = float(np.min(dd))
    calmar = ann_ret / abs(max_dd) if abs(max_dd) > 1e-8 else 0

    # Sortino
    ds = dr[dr < 0]
    ds_std = float(np.std(ds, ddof=1) * np.sqrt(252)) if len(ds) > 10 else ann_vol
    sortino = (ann_ret - 0.02) / ds_std if ds_std > 0 else 0

    # 动量
    mom_1m = float(nav[-1] / nav[-20] - 1) if n >= 20 else 0
    mom_3m = float(nav[-1] / nav[-60] - 1) if n >= 60 else 0
    mom_6m = float(nav[-1] / nav[-120] - 1) if n >= 120 else 0
    mom_12m = float(nav[-1] / nav[-252] - 1) if n >= 252 else 0

    # 新因子1：加权动量
    mom_weighted = 0.5 * mom_12m + 0.3 * mom_6m + 0.2 * mom_3m if n >= 252 else mom_3m

    # 新因子2：波动率调整动量
    vol_adj_mom = mom_6m / ann_vol if ann_vol > 0 else 0

    # 新因子3：pain_index (回撤面积)
    in_dd = dd < -0.01
    pain = 0.0
    if in_dd.any():
        pain = float(np.mean(np.abs(dd[in_dd])) * np.sum(in_dd) / max(years, 0.5))

    # 新因子4：recovery_speed (平均恢复速度)
    recovery_speeds = []
    i = 0
    while i < len(nav):
        if dd[i] >= -0.03:
            i += 1
            continue
        trough_idx = i
        trough_val = dd[i]
        while i < len(nav) and dd[i] < -0.03:
            if dd[i] < trough_val:
                trough_val = dd[i]
                trough_idx = i
            i += 1
        for j in range(trough_idx, len(nav)):
            if nav[j] >= peak[trough_idx]:
                recovery_speeds.append(abs(trough_val) / max(j - trough_idx, 1))
                break
    recovery_speed = float(np.mean(recovery_speeds)) if recovery_speeds else 0

    # 新因子5：dd_frequency (每年回撤次数)
    dd_count = 0
    i = 0
    while i < len(nav):
        if dd[i] >= -0.05:
            i += 1
            continue
        dd_count += 1
        while i < len(nav) and dd[i] < -0.05:
            i += 1
    dd_frequency = dd_count / max(years, 0.5)

    # 新因子6：ulcer_index
    ulcer = float(np.sqrt(np.mean(dd ** 2)))

    # 新因子7：连胜/连败
    monthly_ret = np.array([nav[min(i+20, n-1)] / nav[i] - 1 for i in range(0, n-20, 20)])
    streak = 0
    max_streak = 0
    for r in monthly_ret:
        if r > 0:
            streak += 1
            max_streak = max(max_streak, streak)
        else:
            streak = 0

    # 新因子8：一致性 (正月占比)
    consistency = float(np.mean(monthly_ret > 0)) if len(monthly_ret) > 3 else 0

    # 新因子9：skewness
    skew = float(np.mean(((dr - np.mean(dr)) / max(np.std(dr), 1e-8)) ** 3))

    # 新因子10：omega_ratio (收益/损失概率加权比)
    gains = dr[dr > 0]
    losses = dr[dr < 0]
    omega = float(np.sum(gains) / abs(np.sum(losses))) if len(losses) > 0 and abs(np.sum(losses)) > 1e-8 else 1.0

    # 新因子11：tail_ratio (95%分位 / 5%分位)
    p95 = np.percentile(dr, 95)
    p5 = abs(np.percentile(dr, 5))
    tail_ratio = float(p95 / p5) if p5 > 1e-8 else 1.0

    # 新因子12：hit_rate (正收益日占比)
    hit_rate = float(np.mean(dr > 0))

    # 新因子13：max_dd_duration (最长回撤持续天数)
    max_dd_dur = 0
    cur_dur = 0
    for d in dd:
        if d < -0.01:
            cur_dur += 1
            max_dd_dur = max(max_dd_dur, cur_dur)
        else:
            cur_dur = 0

    # 新因子14：return_autocorr (收益自相关，正=趋势延续)
    if len(dr) > 60:
        autocorr = float(np.corrcoef(dr[:-1], dr[1:])[0, 1])
    else:
        autocorr = 0.0

    # 新因子15：hurst指数 (简化R/S法, >0.5趋势, <0.5均值回复)
    def _hurst(rs_data: np.ndarray) -> float:
        if len(rs_data) < 100:
            return 0.5
        lags = [10, 20, 50, 100]
        rs_vals = []
        for lag in lags:
            if lag >= len(rs_data):
                continue
            chunks = [rs_data[i:i+lag] for i in range(0, len(rs_data) - lag, lag)]
            rs_list = []
            for chunk in chunks:
                mean_c = np.mean(chunk)
                dev = np.cumsum(chunk - mean_c)
                R = np.max(dev) - np.min(dev)
                S = np.std(chunk, ddof=1)
                if S > 1e-8:
                    rs_list.append(R / S)
            if rs_list:
                rs_vals.append((np.log(lag), np.log(np.mean(rs_list))))
        if len(rs_vals) < 2:
            return 0.5
        x, y = zip(*rs_vals)
        slope = np.polyfit(x, y, 1)[0]
        return float(np.clip(slope, 0, 1))
    hurst = _hurst(dr)

    # 新因子16：rolling_calmar_2y (近2年滚动Calmar)
    recent = nav[-504:] if n >= 504 else nav
    if len(recent) >= 120:
        r_peak = np.maximum.accumulate(recent)
        r_dd = (recent - r_peak) / r_peak
        r_max_dd = abs(float(np.min(r_dd)))
        r_years = len(recent) / 252
        r_ann_ret = (recent[-1] / recent[0]) ** (1 / max(r_years, 0.1)) - 1
        rolling_calmar_2y = r_ann_ret / r_max_dd if r_max_dd > 1e-8 else 0
    else:
        rolling_calmar_2y = 0.0

    # 新因子17：avg_monthly_ret (月均收益)
    monthly_rets = np.array([nav[min(i+20, n-1)] / nav[i] - 1 for i in range(0, n-20, 20)])
    avg_monthly_ret = float(np.mean(monthly_rets)) if len(monthly_rets) > 3 else 0

    # 新因子18：positive_month_pct (正月占比，比consistency更直接)
    positive_month_pct = float(np.mean(monthly_rets > 0)) if len(monthly_rets) > 3 else 0

    # 新因子19：downside_vol_ratio (下行波动/总波动)
    downside_vol_ratio = float(ds_std / ann_vol) if ann_vol > 0 else 0.5

    # 新因子20：gain_loss_ratio (平均盈利/平均亏损)
    avg_gain = float(np.mean(gains)) if len(gains) > 0 else 0
    avg_loss = abs(float(np.mean(losses))) if len(losses) > 0 else 1e-8
    gain_loss_ratio = avg_gain / avg_loss if avg_loss > 1e-8 else 1.0

    return {
        "sharpe": sharpe, "sortino": sortino, "calmar": calmar,
        "max_dd": max_dd, "volatility": ann_vol, "ann_ret": ann_ret,
        "mom_1m": mom_1m, "mom_3m": mom_3m, "mom_6m": mom_6m, "mom_12m": mom_12m,
        "mom_weighted": mom_weighted, "vol_adj_mom": vol_adj_mom,
        "pain_index": pain, "recovery_speed": recovery_speed,
        "dd_frequency": dd_frequency, "ulcer_index": ulcer,
        "max_streak": max_streak, "consistency": consistency, "skewness": skew,
        "omega_ratio": omega, "tail_ratio": tail_ratio, "hit_rate": hit_rate,
        "max_dd_duration": max_dd_dur, "return_autocorr": autocorr, "hurst": hurst,
        "rolling_calmar_2y": rolling_calmar_2y, "avg_monthly_ret": avg_monthly_ret,
        "positive_month_pct": positive_month_pct, "downside_vol_ratio": downside_vol_ratio,
        "gain_loss_ratio": gain_loss_ratio,
    }


# ── IC 测试 ──────────────────────────────────────────────────────────────


def test_pool_ic(
    nav_data: dict[str, pd.DataFrame],
    pool_codes: list[str],
    segments: list[dict],
    pool_name: str,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict[str, dict]:
    """对指定池子跑因子IC测试。"""
    # 预计算
    precomputed = []
    for seg in segments:
        raw = {}
        fwd = {}
        for code in pool_codes:
            if code not in nav_data:
                continue
            df = select_return_nav_frame(
                nav_data[code],
                return_basis=return_basis,
                context="pool_ic_test.compute_factors",
            )
            sub = df[df["date"] <= seg["start"]]
            if len(sub) < 60:
                continue
            factors = compute_nav_factors(sub["nav"].values.astype(float))
            if not factors:
                continue
            ret = get_period_return(
                df,
                pd.Timestamp(seg["start"]) + pd.Timedelta(days=1),
                pd.Timestamp(seg["end"]),
                return_basis=return_basis,
            )
            if ret is None:
                continue
            raw[code] = factors
            fwd[code] = ret
        if len(raw) >= 5:
            precomputed.append({"regime": seg["regime"], "raw": raw, "fwd": fwd})

    # IC计算
    results = {}
    for fname in FACTOR_DIRECTION:
        all_ics = []
        ics_by_r: dict[str, list[float]] = {"bull": [], "neutral": [], "bear": []}
        direction = FACTOR_DIRECTION[fname]

        for pc in precomputed:
            codes_common = [c for c in pc["raw"] if fname in pc["raw"][c] and c in pc["fwd"]]
            if len(codes_common) < 5:
                continue
            vals = [direction * pc["raw"][c][fname] for c in codes_common]
            rets = [pc["fwd"][c] for c in codes_common]
            ic = compute_ic(vals, rets)
            if not np.isfinite(ic):
                continue
            all_ics.append(ic)
            ics_by_r[pc["regime"]].append(ic)

        if len(all_ics) < 3:
            results[fname] = {"mean_ic": 0, "icir": 0, "positive_pct": 0, "n": 0}
            continue

        arr = np.array(all_ics)
        results[fname] = {
            "mean_ic": float(arr.mean()),
            "icir": float(arr.mean() / arr.std()) if arr.std() > 1e-10 else 0,
            "positive_pct": float((arr > 0).mean()),
            "n": len(all_ics),
            "bull_ic": float(np.mean(ics_by_r["bull"])) if ics_by_r["bull"] else None,
            "neutral_ic": float(np.mean(ics_by_r["neutral"])) if ics_by_r["neutral"] else None,
            "bear_ic": float(np.mean(ics_by_r["bear"])) if ics_by_r["bear"] else None,
        }
    return results


def print_ic_table(results: dict[str, dict], pool_name: str) -> None:
    """打印IC结果表。"""
    ranked = sorted(results.items(), key=lambda x: abs(x[1]["mean_ic"]), reverse=True)

    print(f"\n{'='*90}")
    print(f"  {pool_name} 池 — 因子IC排名")
    print(f"{'='*90}")
    print(f"{'因子':<20s} {'IC':>8s} {'ICIR':>7s} {'正IC%':>6s} {'段':>3s}  {'牛':>8s} {'中':>8s} {'熊':>8s}")
    print(f"{'─'*90}")

    for fname, d in ranked:
        if d["n"] == 0:
            continue
        bull = f"{d['bull_ic']:>+.4f}" if d["bull_ic"] is not None else "    -  "
        neut = f"{d['neutral_ic']:>+.4f}" if d["neutral_ic"] is not None else "    -  "
        bear = f"{d['bear_ic']:>+.4f}" if d["bear_ic"] is not None else "    -  "
        marker = " ***" if abs(d["mean_ic"]) > 0.05 and d["n"] >= 5 else (" **" if abs(d["mean_ic"]) > 0.03 else "")
        print(f"{fname:<20s} {d['mean_ic']:>+8.4f} {d['icir']:>7.2f} {d['positive_pct']:>5.0%} {d['n']:>3d}  {bull} {neut} {bear}{marker}")

    # top-5
    top5 = [f for f, _ in ranked[:5] if results[f]["n"] > 0]
    if top5:
        print(f"\n  Top-5: {', '.join(top5)}")


# ── 主流程 ──────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-nav", type=int, default=252)
    parser.add_argument("--dynamic", action="store_true", help="用动态政策红利池（政策信号驱动+主力过滤）")
    args = parser.parse_args()

    # 1. 加载数据
    print("加载基金池...")
    if args.dynamic:
        from tools.dynamic_pool import load_dynamic_pool, build_dynamic_policy_pool
        dynamic_codes = load_dynamic_pool()
        if dynamic_codes is None:
            print("  无动态池缓存，先生成...")
            dynamic_codes = build_dynamic_policy_pool()
        pool_map = load_universe()
        qdii_codes = [c for c, p in pool_map.items() if p == "qdii"]
        policy_codes = dynamic_codes
        print(f"  QDII: {len(qdii_codes)}, 动态政策红利: {len(policy_codes)}")
    else:
        pool_map = load_universe()
        qdii_codes = [c for c, p in pool_map.items() if p == "qdii"]
        policy_codes = [c for c, p in pool_map.items() if p == "policy"]
        print(f"  QDII: {len(qdii_codes)}, 政策红利: {len(policy_codes)}")

    print("加载NAV数据...")
    nav_data, rejected = load_nav_frames_strict(
        nav_dir=NAV_DIR,
        min_days=args.min_nav,
        return_basis=DEFAULT_RETURN_BASIS,
    )
    print(f"  nav_contract_rejected: {len(rejected)}")
    print(f"  有效基金: {len(nav_data)}")

    # 2. 拉基准+计算regime
    fetch_csi300()

    print("计算regime...")
    regime_qdii = compute_regime(BENCHMARK["qdii"])
    regime_policy = compute_regime(BENCHMARK["policy"])
    segs_qdii = build_segments(regime_qdii)
    segs_policy = build_segments(regime_policy)
    print(f"  QDII段: {len(segs_qdii)}, 政策红利段: {len(segs_policy)}")

    # 3. 跑IC
    print("\n计算QDII池因子IC...")
    ic_qdii = test_pool_ic(
        nav_data,
        qdii_codes,
        segs_qdii,
        "QDII",
        return_basis=DEFAULT_RETURN_BASIS,
    )
    print_ic_table(ic_qdii, "QDII")

    print("\n计算政策红利池因子IC...")
    ic_policy = test_pool_ic(
        nav_data,
        policy_codes,
        segs_policy,
        "政策红利",
        return_basis=DEFAULT_RETURN_BASIS,
    )
    print_ic_table(ic_policy, "政策红利")

    # 4. 保存结果
    import json
    out = {
        "qdii": {f: {k: v for k, v in d.items()} for f, d in ic_qdii.items()},
        "policy": {f: {k: v for k, v in d.items()} for f, d in ic_policy.items()},
    }
    run_id, out_dir = versioned_research_output_dir("pool_ic_test")
    input_paths = [
        Path(str(frame.attrs["source_path"]))
        for frame in nav_data.values()
        if frame.attrs.get("source_path")
    ]
    write_research_run_manifest(
        out_dir,
        build_research_run_manifest(
            run_id=run_id,
            return_basis=DEFAULT_RETURN_BASIS,
            input_paths=input_paths,
            sidecar_paths=[path.with_suffix(".metadata.json") for path in input_paths],
            exclusions=rejected,
        ),
    )
    out_path = out_dir / "pool_ic_results.json"
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n结果已保存: {out_path}")


if __name__ == "__main__":
    main()
