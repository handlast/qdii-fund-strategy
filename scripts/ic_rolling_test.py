"""IC滚动窗口测试：截面IC + 滚动ICIR。

JSON因子（policy/heat/momentum/market）→ 月度截面IC → 滚动窗口汇总。
因子值对所有基金相同（市场级），收益=基金20日前瞻收益。

用法:
    python scripts/ic_rolling_test.py
    python scripts/ic_rolling_test.py --forward 20 --min-nav 252 --min-funds 30
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_utils import (
    NAV_DIR,
    SKIP_JSON_FIELDS,
    load_universe,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

# ── 因子目录 ──────────────────────────────────────────────────────────────────

FACTOR_DIRS: dict[str, Path] = {
    "policy": DATA_DIR / "factor" / "daily",
    "heat": DATA_DIR / "factor" / "daily" / "report_heat",
    "momentum": DATA_DIR / "factor" / "daily" / "report_momentum",
    "market": DATA_DIR / "factor" / "daily" / "market",
}

OUT_DIR = DATA_DIR / "factor" / "ic"


# ── 数据加载 ──────────────────────────────────────────────────────────────────

def load_all_factors(max_months: int = 12) -> pd.DataFrame:
    """加载JSON因子，返回DataFrame(index=month_end_date, columns=factor_name)。"""
    frames: dict[str, pd.DataFrame] = {}

    for source, d in FACTOR_DIRS.items():
        files = sorted(d.glob("*.json"))
        if not files:
            log.warning("  %s: 无文件", source)
            continue

        # 按月分组取最新
        by_month: dict[str, list[Path]] = {}
        for f in files:
            if f.name == "dynamic_pool.json":
                continue
            dt = f.stem[:10]
            by_month.setdefault(dt[:7], []).append(f)

        recent = sorted(by_month.keys())[-max_months:]
        selected = [by_month[m][-1] for m in recent]

        rows: list[dict[str, object]] = []
        for f in selected:
            try:
                data = json.loads(f.read_text("utf-8"))
            except (json.JSONDecodeError, OSError) as e:
                log.debug("  skip %s: %s", f.name, e)
                continue
            dt = data.get("date", "")
            if not dt:
                continue
            row: dict[str, object] = {"date": dt}
            for k, v in data.items():
                if k in SKIP_JSON_FIELDS or not isinstance(v, (int, float)):
                    continue
                row[f"{source}.{k}"] = v
            rows.append(row)

        if rows:
            df = pd.DataFrame(rows).set_index("date")
            frames[source] = df
            log.info("  %s: %d 因子, %d 月", source, df.shape[1], len(rows))

    if not frames:
        return pd.DataFrame()
    combined = pd.concat(frames.values(), axis=1)
    combined.index = pd.to_datetime(combined.index)
    return combined


def load_nav_wide(min_nav: int = 252) -> pd.DataFrame:
    """加载NAV，返回宽表DataFrame(index=date, columns=code6)。"""
    universe = load_universe()
    if not universe:
        log.error("基金池为空")
        return pd.DataFrame()

    frames: dict[str, pd.Series] = {}
    for code in universe:
        f = NAV_DIR / f"{code}.csv"
        if not f.exists():
            continue
        try:
            df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
        except Exception as e:
            log.debug("  skip %s: %s", code, e)
            continue
        if len(df) >= min_nav:
            frames[code] = df.set_index("date")["nav"]

    if not frames:
        log.error("无基金满足 min_nav=%d", min_nav)
        return pd.DataFrame()

    nav_wide = pd.DataFrame(frames).sort_index().ffill()
    log.info("  NAV: %d 基金, %d 交易日", nav_wide.shape[1], len(nav_wide))
    return nav_wide


# ── IC计算 ────────────────────────────────────────────────────────────────────

def compute_cross_section_ic(
    factor_panels: pd.DataFrame,
    nav_wide: pd.DataFrame,
    factor_cols: list[str],
    forward_days: int = 20,
    min_funds: int = 30,
) -> dict[str, list[float]]:
    """计算截面IC：每月末，因子值 vs forward return，跨基金Spearman。

    Returns:
        {因子名: [月度IC列表]}。
    """
    monthly = nav_wide.index.to_period("M").unique()
    month_ends: list[pd.Timestamp] = []
    for period in monthly:
        mask = nav_wide.index.to_period("M") == period
        if mask.any():
            month_ends.append(nav_wide.index[mask][-1])

    # 只取因子有数据的月份
    factor_dates = set(factor_panels.index)
    month_ends = [d for d in month_ends if d in factor_dates]

    result: dict[str, list[float]] = {c: [] for c in factor_cols}

    for dt in month_ends:
        dt_idx = nav_wide.index.get_loc(dt)
        if dt_idx + forward_days >= len(nav_wide):
            continue
        fwd = nav_wide.iloc[dt_idx + forward_days]
        cur = nav_wide.iloc[dt_idx]

        # 计算forward return
        valid_codes = [
            c for c in nav_wide.columns
            if pd.notna(fwd.get(c)) and pd.notna(cur.get(c)) and cur[c] > 0
        ]
        if len(valid_codes) < min_funds:
            continue

        fwd_ret = {c: fwd[c] / cur[c] - 1 for c in valid_codes}

        for col in factor_cols:
            if dt not in factor_panels.index:
                continue
            fv = factor_panels.loc[dt]
            if pd.isna(fv[col]):
                continue

            # 市场级因子：所有基金共享同一因子值 → 截面无方差，跳过
            # 用 compute_time_series_ic 单独处理
            vals = [fv[col]] * len(valid_codes)
            if np.std(vals) < 1e-10:
                continue

            rets = [fwd_ret[c] for c in valid_codes]
            ic, _ = spearmanr(vals, rets)
            if not np.isnan(ic):
                result[col].append(ic)

    return result


def compute_time_series_ic(
    factor_panels: pd.DataFrame,
    nav_wide: pd.DataFrame,
    factor_cols: list[str],
    forward_days: int = 20,
    min_funds: int = 30,
) -> dict[str, list[float]]:
    """时间序列IC：月度因子值 vs 月度截面平均收益，跨月份Spearman。

    适用于市场级因子（所有基金共享同一因子值）。
    每月算一个(因子值, 平均收益)对，跨月相关。
    """
    monthly = nav_wide.index.to_period("M").unique()
    month_ends: list[pd.Timestamp] = []
    for period in monthly:
        mask = nav_wide.index.to_period("M") == period
        if mask.any():
            month_ends.append(nav_wide.index[mask][-1])

    factor_dates = set(factor_panels.index)
    month_ends = [d for d in month_ends if d in factor_dates]

    # 收集每月的(因子值, 平均收益)
    ts_data: dict[str, list[tuple[float, float]]] = {c: [] for c in factor_cols}

    for dt in month_ends:
        dt_idx = nav_wide.index.get_loc(dt)
        if dt_idx + forward_days >= len(nav_wide):
            continue
        fwd = nav_wide.iloc[dt_idx + forward_days]
        cur = nav_wide.iloc[dt_idx]

        valid_codes = [
            c for c in nav_wide.columns
            if pd.notna(fwd.get(c)) and pd.notna(cur.get(c)) and cur[c] > 0
        ]
        if len(valid_codes) < min_funds:
            continue

        avg_ret = float(np.mean([fwd[c] / cur[c] - 1 for c in valid_codes]))

        fv = factor_panels.loc[dt]
        for col in factor_cols:
            if pd.isna(fv[col]):
                continue
            ts_data[col].append((float(fv[col]), avg_ret))

    # 跨月份Spearman
    result: dict[str, list[float]] = {}
    for col in factor_cols:
        pairs = ts_data[col]
        if len(pairs) < 3:
            continue
        factors, returns = zip(*pairs)
        # 每月只有一个(因子值, 收益)对，直接相关
        if len(set(factors)) < 2:
            continue
        ic, _ = spearmanr(factors, returns)
        if not np.isnan(ic):
            result[col] = [ic]  # 单个IC值（跨月相关）
    return result


def compute_cross_section_ic_fund_level(
    nav_wide: pd.DataFrame,
    factor_func: Callable[[np.ndarray], dict[str, float]],
    factor_names: list[str],
    forward_days: int = 20,
    min_funds: int = 30,
    min_nav: int = 252,
) -> dict[str, list[float]]:
    """计算基金级因子截面IC：每月末，每基金因子值 vs 基金forward return。

    Returns:
        {因子名: [月度IC列表]}。
    """
    monthly = nav_wide.index.to_period("M").unique()
    month_ends: list[pd.Timestamp] = []
    for period in monthly:
        mask = nav_wide.index.to_period("M") == period
        if mask.any():
            month_ends.append(nav_wide.index[mask][-1])

    result: dict[str, list[float]] = {n: [] for n in factor_names}

    for dt in month_ends:
        dt_idx = nav_wide.index.get_loc(dt)
        if dt_idx + forward_days >= len(nav_wide):
            continue
        fwd = nav_wide.iloc[dt_idx + forward_days]
        cur = nav_wide.iloc[dt_idx]

        fund_factors: dict[str, dict[str, float]] = {}
        for code in nav_wide.columns:
            nav_series = nav_wide[code].dropna()
            nav_arr = nav_series[nav_series.index <= dt].values
            if len(nav_arr) < min_nav:
                continue
            fv = factor_func(nav_arr)
            if fv:
                fund_factors[code] = fv

        for col in factor_names:
            vals: list[float] = []
            rets: list[float] = []
            for code, fv in fund_factors.items():
                if col not in fv:
                    continue
                if pd.notna(fwd.get(code)) and pd.notna(cur.get(code)) and cur[code] > 0:
                    vals.append(fv[col])
                    rets.append(fwd[code] / cur[code] - 1)

            if len(vals) < min_funds:
                continue
            ic, _ = spearmanr(vals, rets)
            if not np.isnan(ic):
                result[col].append(ic)

    return result


# ── 滚动IC ────────────────────────────────────────────────────────────────────

def rolling_ic_summary(
    monthly_ics: list[float],
    window: int = 6,
) -> list[dict[str, float]]:
    """滚动窗口IC汇总。

    Returns:
        [{end_idx, mean_ic, icir, positive_pct}, ...]
    """
    results: list[dict[str, float]] = []
    for i in range(window, len(monthly_ics) + 1):
        window_ics = monthly_ics[i - window:i]
        arr = np.array(window_ics)
        mean_ic = float(arr.mean())
        ic_std = float(arr.std(ddof=1)) if len(arr) > 1 else 1.0
        results.append({
            "end_idx": i,
            "mean_ic": mean_ic,
            "icir": mean_ic / ic_std if ic_std > 1e-10 else 0.0,
            "positive_pct": float((arr > 0).mean()),
        })
    return results


# ── 主函数 ────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="IC滚动窗口测试")
    parser.add_argument("--forward", type=int, default=20, help="前瞻天数")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--min-funds", type=int, default=30, help="最少基金数")
    parser.add_argument("--max-months", type=int, default=12, help="最多月数")
    parser.add_argument("--rolling-window", type=int, default=6, help="滚动窗口月数")
    args = parser.parse_args()

    # 参数校验
    if args.forward < 1:
        log.error("forward 必须 >= 1, got %d", args.forward)
        sys.exit(1)
    if args.min_nav < 60:
        log.error("min_nav 必须 >= 60, got %d", args.min_nav)
        sys.exit(1)
    if args.min_funds < 10:
        log.error("min_funds 必须 >= 10, got %d", args.min_funds)
        sys.exit(1)

    log.info("IC滚动窗口测试 (forward=%dd, min_nav=%d, min_funds=%d)",
             args.forward, args.min_nav, args.min_funds)
    log.info("=" * 60)

    # 1. 加载JSON因子
    log.info("加载JSON因子...")
    factors_df = load_all_factors(max_months=args.max_months)
    if factors_df.empty:
        log.error("无因子数据")
        sys.exit(1)
    log.info("  因子: %d 个, %d 月", factors_df.shape[1], factors_df.shape[0])

    # 2. 加载NAV
    log.info("加载NAV...")
    nav_wide = load_nav_wide(min_nav=args.min_nav)
    if nav_wide.empty:
        log.error("无NAV数据")
        sys.exit(1)

    # 3. 计算IC（市场级因子用时间序列IC）
    log.info("计算IC (forward=%dd)...", args.forward)
    factor_cols = list(factors_df.columns)
    ic_dict = compute_time_series_ic(
        factors_df, nav_wide, factor_cols,
        forward_days=args.forward, min_funds=args.min_funds,
    )

    # 4. 汇总
    log.info("\n%-45s %8s %8s %5s", "因子", "均IC", "ICIR", "月数")
    log.info("-" * 70)

    results: dict[str, dict[str, float]] = {}
    for col in factor_cols:
        ics = ic_dict.get(col, [])
        if len(ics) < 3:
            continue
        arr = np.array(ics)
        mean_ic = float(arr.mean())
        ic_std = float(arr.std(ddof=1)) if len(arr) > 1 else 1.0
        icir = mean_ic / ic_std if ic_std > 1e-10 else 0.0
        results[col] = {
            "mean_ic": round(mean_ic, 6),
            "icir": round(icir, 4),
            "positive_pct": round(float((arr > 0).mean()), 4),
            "n_months": len(ics),
        }
        sig = "***" if abs(mean_ic) > 0.03 else "**" if abs(mean_ic) > 0.02 else "*" if abs(mean_ic) > 0.01 else ""
        log.info("%-45s %+8.4f %+8.4f %5d %s", col, mean_ic, icir, len(ics), sig)

    # 5. 滚动IC
    log.info("\n滚动IC窗口 (window=%d月):", args.rolling_window)
    log.info("%-45s %8s %8s %6s", "因子", "均IC", "ICIR", "正IC%")
    log.info("-" * 70)

    for col in sorted(results, key=lambda x: abs(results[x]["mean_ic"]), reverse=True)[:10]:
        ics = ic_dict[col]
        rolling = rolling_ic_summary(ics, args.rolling_window)
        if not rolling:
            continue
        last = rolling[-1]
        log.info("%-45s %+8.4f %+8.4f %5.0f%%",
                 col, last["mean_ic"], last["icir"], last["positive_pct"] * 100)

    # 6. 保存
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUT_DIR / "ic_rolling_test.json"
    out_data = {
        "test_date": str(pd.Timestamp.now().date()),
        "forward_days": args.forward,
        "min_nav": args.min_nav,
        "min_funds": args.min_funds,
        "factors_tested": len(results),
        "results": dict(sorted(results.items(), key=lambda x: abs(x[1]["mean_ic"]), reverse=True)),
    }
    out_file.write_text(json.dumps(out_data, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("\n结果 → %s", out_file)


if __name__ == "__main__":
    main()
