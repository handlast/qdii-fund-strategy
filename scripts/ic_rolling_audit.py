"""滚动IC审计：检查因子IC的时间变异性和被误杀的因子。

核心问题：
- 全样本IC低的因子，在某些窗口是否IC很高？
- 当前选中的6因子，在每个窗口都稳定吗？
- 淘汰的因子中有没有"偶尔爆发"的？

用法：
    python scripts/ic_rolling_audit.py
    python scripts/ic_rolling_audit.py --min-nav 252 --forward 20 --window 60
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_utils import (
    ALL_FACTOR_DIRECTION,
    NAV_DIR,
    compute_nav_factors,
    load_static_factors,
    load_universe,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

# ── 默认选中因子 ──────────────────────────────────────────────────────────────

DEFAULT_SELECTED = [
    "risk_reward_peer_3y", "manager_best_return", "mom_12m",
    "mom_1m", "profit_prob_1y", "profit_prob_3y",
]


# ── 截面IC ────────────────────────────────────────────────────────────────────

def compute_cross_section_ic_static(
    all_panels: dict[str, dict[pd.Timestamp, dict[str, float]]],
    selected: list[str],
    direction_map: dict[str, int],
    nav_wide: pd.DataFrame,
    dt: pd.Timestamp,
    forward_days: int,
    min_funds: int = 30,
) -> float | None:
    """等权组合的截面IC。"""
    dt_idx = nav_wide.index.get_loc(dt)
    if dt_idx + forward_days >= len(nav_wide):
        return None
    fwd = nav_wide.iloc[dt_idx + forward_days]
    cur = nav_wide.iloc[dt_idx]

    scores: dict[str, float] = {}
    for code in nav_wide.columns:
        vals: list[float] = []
        valid = True
        for fname in selected:
            panels = all_panels.get(fname, {})
            direction = direction_map.get(fname, 1)
            fv = panels.get(dt, {})
            if code in fv and pd.notna(fv[code]):
                vals.append(fv[code] * direction)
            else:
                valid = False
                break
        if valid and pd.notna(fwd.get(code)) and pd.notna(cur.get(code)) and cur[code] > 0:
            scores[code] = float(np.mean(vals))

    if len(scores) < min_funds:
        return None

    codes = list(scores.keys())
    sc = [scores[c] for c in codes]
    rets = [fwd[c] / cur[c] - 1 for c in codes]
    ic, _ = spearmanr(sc, rets)
    return ic if not np.isnan(ic) else None


# ── 主函数 ────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="滚动IC审计")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--forward", type=int, default=20, help="前瞻天数")
    parser.add_argument("--window", type=int, default=60, help="滚动窗口月数")
    parser.add_argument("--min-funds", type=int, default=30, help="最少基金数")
    args = parser.parse_args()

    # 参数校验
    if args.min_nav < 60:
        log.error("min_nav 必须 >= 60, got %d", args.min_nav)
        sys.exit(1)
    if args.forward < 1:
        log.error("forward 必须 >= 1, got %d", args.forward)
        sys.exit(1)
    if args.window < 12:
        log.error("window 必须 >= 12, got %d", args.window)
        sys.exit(1)

    log.info("滚动IC审计 (min_nav=%d, forward=%d, window=%d)",
             args.min_nav, args.forward, args.window)
    log.info("=" * 60)

    # 1. 加载数据
    log.info("加载基金池...")
    universe = load_universe()
    pool_codes = list(universe.keys())
    if not pool_codes:
        log.error("基金池为空")
        sys.exit(1)

    log.info("加载NAV...")
    nav_data: dict[str, pd.DataFrame] = {}
    for code in pool_codes:
        f = NAV_DIR / f"{code}.csv"
        if f.exists():
            try:
                df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
            except Exception as e:
                log.debug("  skip %s: %s", code, e)
                continue
            if len(df) >= args.min_nav:
                nav_data[code] = df

    if not nav_data:
        log.error("无基金满足 min_nav=%d", args.min_nav)
        sys.exit(1)

    frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()

    dates = nav_wide.index
    monthly = dates.to_period("M").unique()
    monthly_dates: list[pd.Timestamp] = []
    for period in monthly:
        mask = dates.to_period("M") == period
        if mask.any():
            monthly_dates.append(dates[mask][-1])
    start = nav_wide.index[args.min_nav] if args.min_nav < len(nav_wide) else nav_wide.index[0]
    monthly_dates = [d for d in monthly_dates if d >= start]
    log.info("  Funds: %d, Monthly: %d", len(nav_data), len(monthly_dates))

    if len(monthly_dates) < args.window + 3:
        log.error("月截面数(%d) < 窗口(%d) + 3, 数据不足", len(monthly_dates), args.window)
        sys.exit(1)

    # 2. 计算所有因子
    log.info("计算因子...")
    all_factor_names = list(ALL_FACTOR_DIRECTION.keys())

    all_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {
        f: {} for f in all_factor_names
    }
    static_cache: dict[str, dict[str, float]] = {}
    nav_skipped = 0
    static_loaded = 0

    for di, dt in enumerate(monthly_dates):
        for code, df in nav_data.items():
            mask = df["date"] <= dt
            if mask.sum() < args.min_nav:
                nav_skipped += 1
                continue
            as_of = int(mask.sum()) - 1
            factors = compute_nav_factors(df["nav"].values[:as_of + 1].astype(float))
            for fname, val in factors.items():
                if fname in all_panels:
                    all_panels[fname].setdefault(dt, {})[code] = val

            if code not in static_cache:
                static_cache[code] = load_static_factors(code)
                static_loaded += 1
            for fname, val in static_cache[code].items():
                if fname in all_panels:
                    all_panels[fname].setdefault(dt, {})[code] = val

        if (di + 1) % 36 == 0:
            log.info("  %d/%d 月", di + 1, len(monthly_dates))

    log.info("  NAV跳过(不足%d天): %d 次, 静态因子加载: %d 基金",
             args.min_nav, nav_skipped, static_loaded)

    direction_map = {**ALL_FACTOR_DIRECTION}
    window = args.window

    # ══════════════════════════════════════════════════════════════════════
    # 1. 滚动60个月IC（每个因子一条时间序列）
    # ══════════════════════════════════════════════════════════════════════
    log.info("计算滚动%d月IC...", window)

    rolling_ic: dict[str, list[dict]] = {f: [] for f in all_factor_names}

    for end_idx in range(window, len(monthly_dates)):
        window_dates = monthly_dates[end_idx - window:end_idx]

        for fname in all_factor_names:
            panels = all_panels.get(fname, {})
            direction = direction_map.get(fname, 1)
            ics: list[float] = []

            for dt in window_dates:
                fv = panels.get(dt, {})
                if len(fv) < args.min_funds:
                    continue
                dt_idx = nav_wide.index.get_loc(dt)
                if dt_idx + args.forward >= len(nav_wide):
                    continue
                fwd = nav_wide.iloc[dt_idx + args.forward]
                cur = nav_wide.iloc[dt_idx]
                common = [c for c in fv if c in nav_wide.columns
                          and pd.notna(fwd.get(c)) and pd.notna(cur.get(c))
                          and cur[c] > 0 and pd.notna(fv[c])]
                if len(common) < args.min_funds:
                    continue
                vals = [fv[c] * direction for c in common]
                rets = [fwd[c] / cur[c] - 1 for c in common]
                ic, _ = spearmanr(vals, rets)
                if not np.isnan(ic):
                    ics.append(ic)

            if len(ics) >= 10:
                arr = np.array(ics)
                rolling_ic[fname].append({
                    "end_date": monthly_dates[end_idx],
                    "mean_ic": float(arr.mean()),
                    "icir": float(arr.mean() / arr.std()) if arr.std() > 1e-10 else 0,
                    "positive_pct": float((arr > 0).mean()),
                    "n": len(ics),
                })

    # ══════════════════════════════════════════════════════════════════════
    # 2. 因子IC时间变异性分析
    # ══════════════════════════════════════════════════════════════════════
    log.info("\n%s", "=" * 80)
    log.info("  因子IC时间变异性 (滚动%d月窗口)", window)
    log.info("%s", "=" * 80)

    factor_stats: list[dict] = []
    for fname in all_factor_names:
        records = rolling_ic[fname]
        if len(records) < 3:
            continue
        ics = [r["mean_ic"] for r in records]
        arr = np.array(ics)
        factor_stats.append({
            "factor": fname,
            "mean_ic": float(arr.mean()),
            "std_ic": float(arr.std()),
            "min_ic": float(arr.min()),
            "max_ic": float(arr.max()),
            "pct_positive_windows": float((arr > 0).mean()),
            "pct_strong_windows": float((arr > 0.05).mean()),
            "n_windows": len(records),
            "best_window_ic": float(np.max(arr)),
            "worst_window_ic": float(np.min(arr)),
        })

    factor_stats.sort(key=lambda x: x["mean_ic"], reverse=True)

    log.info("\n  %-25s %7s %7s %7s %7s %5s %7s %7s",
             "Factor", "MeanIC", "StdIC", "Min", "Max", "%>0", "%>0.05", "BestW")
    log.info("  %s", "-" * 75)
    for s in factor_stats:
        log.info("  %-25s %+7.3f %7.3f %+7.3f %+7.3f %4.0f%% %6.0f%% %+7.3f",
                 s["factor"], s["mean_ic"], s["std_ic"],
                 s["min_ic"], s["max_ic"],
                 s["pct_positive_windows"] * 100,
                 s["pct_strong_windows"] * 100,
                 s["best_window_ic"])

    # ══════════════════════════════════════════════════════════════════════
    # 3. "偶尔爆发"因子
    # ══════════════════════════════════════════════════════════════════════
    log.info("\n%s", "=" * 80)
    log.info("  '偶尔爆发'因子: 全样本IC低但某些窗口很强")
    log.info("%s", "=" * 80)

    burst_factors = [s for s in factor_stats if s["mean_ic"] < 0.03 and s["best_window_ic"] > 0.06]
    if burst_factors:
        burst_factors.sort(key=lambda x: x["best_window_ic"], reverse=True)
        for s in burst_factors:
            log.info("  %-25s Mean=%+.3f BestWindow=%+.3f Std=%.3f %%Strong=%.0f%%",
                     s["factor"], s["mean_ic"], s["best_window_ic"],
                     s["std_ic"], s["pct_strong_windows"] * 100)
    else:
        log.info("  未发现 (阈值: mean IC < 0.03, best window IC > 0.06)")

    # ══════════════════════════════════════════════════════════════════════
    # 4. 当前6因子在每个窗口的表现
    # ══════════════════════════════════════════════════════════════════════
    selected = DEFAULT_SELECTED

    log.info("\n%s", "=" * 80)
    log.info("  当前6因子: 各窗口IC")
    log.info("%s", "=" * 80)

    all_window_dates = sorted(set(
        r["end_date"]
        for fname in selected
        for r in rolling_ic.get(fname, [])
    ))

    log.info("\n  %-12s%s %8s", "Window End",
             "".join(f" {f[:8]:>8s}" for f in selected), "Avg")
    log.info("  %s", "-" * 70)

    for dt in all_window_dates[-20:]:
        row_ics: list[float] = []
        parts = [f"  {dt.strftime('%Y-%m'):<12s}"]
        for fname in selected:
            records = rolling_ic.get(fname, [])
            ic_val = next((r["mean_ic"] for r in records if r["end_date"] == dt), None)
            if ic_val is not None:
                parts.append(f" {ic_val:>+8.3f}")
                row_ics.append(ic_val)
            else:
                parts.append(f" {'N/A':>8s}")
        if row_ics:
            parts.append(f" {np.mean(row_ics):>+8.3f}")
        log.info("".join(parts))

    # ══════════════════════════════════════════════════════════════════════
    # 5. 动态因子选择 vs 静态因子选择
    # ══════════════════════════════════════════════════════════════════════
    log.info("\n%s", "=" * 80)
    log.info("  动态 vs 静态因子选择")
    log.info("%s", "=" * 80)

    dynamic_oos: list[dict] = []
    static_oos: list[dict] = []

    for end_idx in range(window, len(monthly_dates)):
        window_dates = monthly_dates[end_idx - window:end_idx]
        test_dt = monthly_dates[end_idx] if end_idx < len(monthly_dates) else None
        if test_dt is None:
            continue

        test_idx = nav_wide.index.get_loc(test_dt)
        if test_idx + args.forward >= len(nav_wide):
            continue

        static_ic = compute_cross_section_ic_static(
            all_panels, selected, direction_map, nav_wide, test_dt,
            args.forward, args.min_funds,
        )
        if static_ic is not None:
            static_oos.append({"date": test_dt, "ic": static_ic})

        window_ics: dict[str, float] = {}
        for fname in all_factor_names:
            panels = all_panels.get(fname, {})
            direction = direction_map.get(fname, 1)
            ics: list[float] = []
            for dt in window_dates:
                fv = panels.get(dt, {})
                if len(fv) < args.min_funds:
                    continue
                dt_idx = nav_wide.index.get_loc(dt)
                if dt_idx + args.forward >= len(nav_wide):
                    continue
                fwd = nav_wide.iloc[dt_idx + args.forward]
                cur = nav_wide.iloc[dt_idx]
                common = [c for c in fv if c in nav_wide.columns
                          and pd.notna(fwd.get(c)) and pd.notna(cur.get(c))
                          and cur[c] > 0 and pd.notna(fv[c])]
                if len(common) < args.min_funds:
                    continue
                vals = [fv[c] * direction for c in common]
                rets = [fwd[c] / cur[c] - 1 for c in common]
                ic, _ = spearmanr(vals, rets)
                if not np.isnan(ic):
                    ics.append(ic)
            if len(ics) >= 10:
                window_ics[fname] = float(np.array(ics).mean())

        top6 = sorted(window_ics.items(), key=lambda x: x[1], reverse=True)[:6]
        top6_names = [f[0] for f in top6]

        dynamic_ic = compute_cross_section_ic_static(
            all_panels, top6_names, direction_map, nav_wide, test_dt,
            args.forward, args.min_funds,
        )
        if dynamic_ic is not None:
            dynamic_oos.append({"date": test_dt, "ic": dynamic_ic})

    if static_oos and dynamic_oos:
        s_arr = np.array([r["ic"] for r in static_oos])
        d_arr = np.array([r["ic"] for r in dynamic_oos])

        log.info("\n  静态 (固定6因子):")
        log.info("    OOS IC: %+.4f, ICIR: %.2f, >0: %.0f%%",
                 s_arr.mean(), s_arr.mean() / s_arr.std() if s_arr.std() > 1e-10 else 0,
                 (s_arr > 0).mean() * 100)
        log.info("  动态 (每窗口top6):")
        log.info("    OOS IC: %+.4f, ICIR: %.2f, >0: %.0f%%",
                 d_arr.mean(), d_arr.mean() / d_arr.std() if d_arr.std() > 1e-10 else 0,
                 (d_arr > 0).mean() * 100)

        log.info("\n  动态选择中最常被选中的因子:")
        freq: dict[str, int] = {}
        for end_idx in range(window, len(monthly_dates)):
            window_dates = monthly_dates[end_idx - window:end_idx]
            window_ics = {}
            for fname in all_factor_names:
                panels = all_panels.get(fname, {})
                direction = direction_map.get(fname, 1)
                ics = []
                for dt in window_dates:
                    fv = panels.get(dt, {})
                    if len(fv) < args.min_funds:
                        continue
                    dt_idx = nav_wide.index.get_loc(dt)
                    if dt_idx + args.forward >= len(nav_wide):
                        continue
                    fwd = nav_wide.iloc[dt_idx + args.forward]
                    cur = nav_wide.iloc[dt_idx]
                    common = [c for c in fv if c in nav_wide.columns
                              and pd.notna(fwd.get(c)) and pd.notna(cur.get(c))
                              and cur[c] > 0 and pd.notna(fv[c])]
                    if len(common) < args.min_funds:
                        continue
                    vals = [fv[c] * direction for c in common]
                    rets = [fwd[c] / cur[c] - 1 for c in common]
                    ic, _ = spearmanr(vals, rets)
                    if not np.isnan(ic):
                        ics.append(ic)
                if len(ics) >= 10:
                    window_ics[fname] = float(np.array(ics).mean())
            top6 = sorted(window_ics.items(), key=lambda x: x[1], reverse=True)[:6]
            for f, _ in top6:
                freq[f] = freq.get(f, 0) + 1

        total_windows = len(monthly_dates) - window
        for f, count in sorted(freq.items(), key=lambda x: x[1], reverse=True)[:15]:
            log.info("    %-28s %3d/%d (%.0f%%)", f, count, total_windows,
                     count / total_windows * 100)

    log.info("\n完成。")


if __name__ == "__main__":
    main()
