"""五源因子 × 六库IC测试：用 panel/scipy/statsmodels/sklearn/vectorbt 分别算IC，对比差异。

用法：
    python scripts/ic_all_sources.py
    python scripts/ic_all_sources.py --min-nav 120 --forward 20
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import warnings
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr, kendalltau, pearsonr

warnings.filterwarnings("ignore")

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_utils import (
    FACTOR_DIRECTION,
    NAV_DIR,
    compute_nav_factors,
    load_universe,
)
from scripts.custom_factors import CUSTOM_FACTORS, compute_custom_factors

# ── 路径 ─────────────────────────────────────────────────────────────────────

FACTOR_DAILY = DATA_DIR / "factor" / "daily"
IC_OUT_DIR = DATA_DIR / "factor" / "ic"

FACTOR_SOURCES: dict[str, Path] = {
    "policy": FACTOR_DAILY,
    "heat": FACTOR_DAILY / "report_heat",
    "momentum": FACTOR_DAILY / "report_momentum",
    "market": FACTOR_DAILY / "market",
}

SKIP_FIELDS = frozenset({"date", "top_sectors", "active_sectors"})

# 复用 core.factor_utils 的方向映射
NAV_FACTOR_DIRECTION: dict[str, int] = FACTOR_DIRECTION

CUSTOM_FACTOR_DIRECTION: dict[str, int] = {name: _dir for name, (_func, _dir) in CUSTOM_FACTORS.items()}

log = logging.getLogger("ic_all")


# ── 五库IC函数 ───────────────────────────────────────────────────────────────


def ic_scipy_spearman(vals: np.ndarray, rets: np.ndarray) -> float:
    """scipy: Spearman rank IC。"""
    ic, _ = spearmanr(vals, rets)
    return ic if not np.isnan(ic) else 0.0


def ic_scipy_kendall(vals: np.ndarray, rets: np.ndarray) -> float:
    """scipy: Kendall tau IC。"""
    ic, _ = kendalltau(vals, rets)
    return ic if not np.isnan(ic) else 0.0


def ic_scipy_pearson(vals: np.ndarray, rets: np.ndarray) -> float:
    """scipy: Pearson IC。"""
    ic, _ = pearsonr(vals, rets)
    return ic if not np.isnan(ic) else 0.0


def ic_statsmodels_ols(vals: np.ndarray, rets: np.ndarray) -> float:
    """statsmodels: OLS回归斜率作为IC（标准化后）。"""
    from statsmodels.regression.linear_model import OLS
    from statsmodels.tools import add_constant
    x = add_constant(vals)
    try:
        model = OLS(rets, x).fit()
        # 标准化斜率 = beta * std(x) / std(y)
        beta = model.params[1]
        std_x = np.std(vals, ddof=1)
        std_y = np.std(rets, ddof=1)
        if std_y < 1e-10 or std_x < 1e-10:
            return 0.0
        return float(beta * std_x / std_y)
    except Exception:
        return 0.0


def ic_sklearn_mutual_info(vals: np.ndarray, rets: np.ndarray) -> float:
    """sklearn: 互信息IC（非线性关系检测）。"""
    from sklearn.feature_selection import mutual_info_regression
    try:
        mi = mutual_info_regression(vals.reshape(-1, 1), rets, random_state=42)
        # 归一化到 [-1, 1] 范围（用sign保持方向）
        mi_val = float(mi[0])
        sign = np.sign(ic_scipy_spearman(vals, rets))
        return sign * min(mi_val, 1.0)
    except Exception:
        return 0.0


def ic_panel_spearman(
    factor_panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    direction: int,
    forward_days: int = 20,
    min_obs: int = 30,
) -> float:
    """面板Spearman IC：跨截面汇总计算因子IC。

    逻辑：对每个截面日，计算因子值与前瞻收益的Spearman相关系数，
    然后取所有截面的均值。

    Args:
        factor_panels: {日期: {基金代码: 因子值}} 截面数据。
        nav_wide: NAV宽表（index=日期, columns=基金代码）。
        direction: 因子方向（1或-1）。
        forward_days: 前瞻天数。
        min_obs: 最少观测数（总行数）。

    Returns:
        IC均值，或0.0（数据不足）。
    """
    from scipy.stats import spearmanr

    all_vals: list[float] = []
    all_rets: list[float] = []

    for dt in sorted(factor_panels.keys()):
        fv = factor_panels[dt]
        if dt in nav_wide.index:
            dt_idx = nav_wide.index.get_loc(dt)
        else:
            pos = nav_wide.index.searchsorted(dt)
            if pos >= len(nav_wide):
                continue
            dt_idx = pos
        if dt_idx + forward_days >= len(nav_wide):
            continue
        fwd = nav_wide.iloc[dt_idx + forward_days]
        cur = nav_wide.iloc[dt_idx]
        for code in fv:
            if code == "_m":
                continue
            if code in nav_wide.columns and pd.notna(fwd.get(code)) and pd.notna(cur.get(code)) and cur[code] > 0:
                all_vals.append(fv[code] * direction)
                all_rets.append(fwd[code] / cur[code] - 1)

    if len(all_vals) < min_obs:
        return 0.0

    vals = np.array(all_vals)
    rets = np.array(all_rets)
    if np.std(vals) < 1e-10 or np.std(rets) < 1e-10:
        return 0.0

    ic, _ = spearmanr(vals, rets)
    return float(ic) if not np.isnan(ic) else 0.0


def ic_vectorbt(vals: np.ndarray, rets: np.ndarray) -> float:
    """vectorbt: Rank IC（vectorbt的rank_correlation）。"""
    try:
        from vectorbt.returns.accessors import ReturnsAccessor
        # vectorbt没有直接的IC函数，用pandas rank + corr
        v = pd.Series(vals)
        r = pd.Series(rets)
        return float(v.rank().corr(r.rank()))
    except Exception:
        return 0.0


IC_LIBS: dict[str, callable] = {
    "scipy_spearman": ic_scipy_spearman,
    "scipy_kendall": ic_scipy_kendall,
    "scipy_pearson": ic_scipy_pearson,
    "statsmodels_ols": ic_statsmodels_ols,
    "sklearn_mi": ic_sklearn_mutual_info,
    "vectorbt_rank": ic_vectorbt,
}


# ── NAV因子计算（复用 core.factor_utils）──────────────────────────────────────
# compute_nav_factors 已从 core.factor_utils 导入
# compute_custom_factors 已从 scripts.custom_factors 导入


# ── 数据加载 ────────────────────────────────────────────────────────────────


def load_json_factors(source: str, path: Path) -> tuple[pd.DataFrame, int, int]:
    rows: list[dict[str, object]] = []
    loaded = 0
    skipped = 0
    for f in sorted(path.glob("*.json")):
        if f.name == "dynamic_pool.json":
            continue
        try:
            data = json.loads(f.read_text("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            skipped += 1
            continue
        dt = data.get("date", "")
        if not dt:
            skipped += 1
            continue
        row: dict[str, object] = {"date": dt}
        for k, v in data.items():
            if k in SKIP_FIELDS:
                continue
            if isinstance(v, (int, float)):
                row[f"{source}.{k}"] = v
        rows.append(row)
        loaded += 1
    if not rows:
        return pd.DataFrame(), loaded, skipped
    df = pd.DataFrame(rows).set_index("date")
    df.index = pd.to_datetime(df.index)
    return df, loaded, skipped


def load_nav_data(min_len: int = 60) -> dict[str, pd.DataFrame]:
    data = {}
    for f in NAV_DIR.glob("*.csv"):
        code = f.stem
        df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
        if len(df) >= min_len:
            data[code] = df
    return data


# ── IC计算核心 ───────────────────────────────────────────────────────────────


def compute_cross_section_ic_multi(
    factor_values: dict[str, float],
    nav_wide: pd.DataFrame,
    dt: pd.Timestamp,
    forward_days: int,
    min_obs: int = 30,
) -> dict[str, float] | None:
    """单截面，用5个库分别算IC。"""
    if dt not in nav_wide.index:
        # 对齐到最近的交易日
        pos = nav_wide.index.searchsorted(dt)
        if pos >= len(nav_wide):
            return None
        dt = nav_wide.index[pos]
    dt_idx = nav_wide.index.get_loc(dt)
    if dt_idx + forward_days >= len(nav_wide):
        return None
    fwd = nav_wide.iloc[dt_idx + forward_days]
    cur = nav_wide.iloc[dt_idx]
    common = [c for c in factor_values
              if c in nav_wide.columns
              and pd.notna(fwd.get(c)) and pd.notna(cur.get(c))
              and cur[c] > 0 and pd.notna(factor_values[c])]
    if len(common) < min_obs:
        return None

    vals = np.array([factor_values[c] for c in common])
    rets = np.array([fwd[c] / cur[c] - 1 for c in common])

    # 边界检查
    if np.std(vals) < 1e-10 or np.std(rets) < 1e-10:
        return None

    results = {}
    for lib_name, ic_func in IC_LIBS.items():
        try:
            results[lib_name] = ic_func(vals, rets)
        except Exception:
            results[lib_name] = 0.0
    return results


def run_factor_ic_multi(
    name: str,
    direction: int,
    panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    forward_days: int = 20,
) -> dict | None:
    """因子IC分析，用5个库分别算。"""
    lib_ics: dict[str, list[float]] = {lib: [] for lib in IC_LIBS}

    for dt in sorted(panels.keys()):
        ic_dict = compute_cross_section_ic_multi(panels[dt], nav_wide, dt, forward_days)
        if ic_dict is None:
            continue
        for lib_name, ic_val in ic_dict.items():
            lib_ics[lib_name].append(ic_val * direction)

    # 至少需要3个截面（月频数据+前瞻天数会损失尾部月份）
    valid_libs = {lib: ics for lib, ics in lib_ics.items() if len(ics) >= 3}
    if not valid_libs:
        return None

    result: dict = {"factor": name, "direction": "+" if direction > 0 else "-"}
    for lib_name, ics in valid_libs.items():
        arr = np.array(ics)
        result[f"{lib_name}_ic"] = float(arr.mean())
        result[f"{lib_name}_icir"] = float(arr.mean() / arr.std()) if arr.std() > 1e-10 else 0
        result[f"{lib_name}_pos_pct"] = float((arr > 0).mean())
    result["n_periods"] = min(len(ics) for ics in valid_libs.values())
    result["source"] = name.split(".")[0] if "." in name else "nav"
    return result


# ── 主函数 ───────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="五源因子 × 五库IC测试")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--forward", type=int, default=20, help="前瞻天数")
    parser.add_argument("--min-funds", type=int, default=30, help="最少基金数")
    parser.add_argument("--max-months", type=int, default=12, help="最多月截面数（从最近算起）")
    parser.add_argument("--max-funds", type=int, default=200, help="最多基金数（按历史长度排序取前N）")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    # ── 1. 加载NAV数据 ──
    log.info("加载NAV数据...")
    nav_data = load_nav_data(args.min_nav)
    # 按历史长度排序，取前max_funds只
    if len(nav_data) > args.max_funds:
        sorted_codes = sorted(nav_data.keys(), key=lambda c: len(nav_data[c]), reverse=True)
        nav_data = {c: nav_data[c] for c in sorted_codes[:args.max_funds]}
    log.info("  有效基金: %d", len(nav_data))
    if len(nav_data) < args.min_funds:
        log.error("基金数不足 (%d < %d)，退出", len(nav_data), args.min_funds)
        return

    frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()

    dates = nav_wide.index
    monthly = dates.to_period("M").unique()
    monthly_dates: list[pd.Timestamp] = []
    for period in monthly:
        mask = dates.to_period("M") == period
        if mask.any():
            monthly_dates.append(dates[mask][-1])
    start = nav_wide.index[min(args.min_nav, len(nav_wide) - 1)]
    monthly_dates = [d for d in monthly_dates if d >= start]
    # 只取最近max_months个月
    if len(monthly_dates) > args.max_months:
        monthly_dates = monthly_dates[-args.max_months:]
    log.info("  日期范围: %s ~ %s, 月截面: %d", nav_wide.index[0].date(), nav_wide.index[-1].date(), len(monthly_dates))

    # ── 2. 加载JSON因子 ──
    all_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}
    direction_map: dict[str, int] = {}

    market_factor_dfs: dict[str, pd.DataFrame] = {}  # 市场级因子单独存
    for source, path in FACTOR_SOURCES.items():
        if not path.exists():
            log.warning("  %s 目录不存在，跳过", source)
            continue
        df, loaded, skipped = load_json_factors(source, path)
        if df.empty:
            log.warning("  %s: 无有效数据", source)
            continue
        # 市场级因子：用时间序列IC（因子值 vs 截面平均收益）
        for col in df.columns:
            market_factor_dfs[col] = df[[col]].dropna()
            direction_map[col] = 1
        log.info("  %s: %d 个因子, %d 天, 跳过 %d", source, len(df.columns), loaded, skipped)

    # ── 3. 计算NAV因子 + Custom因子面板（每月重算）──
    log.info("计算NAV因子 (21个) + Custom因子 (8个)...")
    nav_factor_names = list(NAV_FACTOR_DIRECTION.keys())
    custom_factor_names = list(CUSTOM_FACTOR_DIRECTION.keys())
    all_factor_names = nav_factor_names + custom_factor_names
    nav_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {f: {} for f in nav_factor_names}
    custom_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {f: {} for f in custom_factor_names}
    skip_count = 0
    for di, dt in enumerate(monthly_dates):
        for code, df in nav_data.items():
            mask = df["date"] <= dt
            if mask.sum() < 60:
                skip_count += 1
                continue
            as_of = int(mask.sum()) - 1
            nav_arr = df["nav"].values[:as_of + 1].astype(float)
            factors = compute_nav_factors(nav_arr)
            for fname, val in factors.items():
                if fname in nav_panels:
                    nav_panels[fname].setdefault(dt, {})[code] = val
            try:
                sub_df = df[mask].copy()
                cfactors = compute_custom_factors(sub_df, dt)
                for fname, val in cfactors.items():
                    if fname in custom_panels:
                        custom_panels[fname].setdefault(dt, {})[code] = val
            except Exception:
                pass
        if (di + 1) % 6 == 0:
            log.info("  %d/%d 月截面完成", di + 1, len(monthly_dates))
    all_panels.update(nav_panels)
    direction_map.update(NAV_FACTOR_DIRECTION)
    all_panels.update(custom_panels)
    direction_map.update(CUSTOM_FACTOR_DIRECTION)
    log.info("  NAV: %d 个, Custom: %d 个, 跳过 %d 次", len(nav_factor_names), len(custom_factor_names), skip_count)

    # ── 5. 跑IC ──
    log.info("计算IC (forward=%dd, 5个库)...", args.forward)
    results: list[dict] = []
    for fname, panels in all_panels.items():
        direction = direction_map.get(fname, 1)
        r = run_factor_ic_multi(fname, direction, panels, nav_wide, args.forward)
        if r:
            results.append(r)

    # ── 5b. 市场级因子时间序列IC ──
    log.info("计算市场级因子时间序列IC (%d 个)...", len(market_factor_dfs))
    # 计算市场平均日收益
    daily_avg_ret = nav_wide.pct_change().mean(axis=1).dropna()
    for fname, fdf in market_factor_dfs.items():
        # 对齐日期
        common = fdf.index.intersection(daily_avg_ret.index)
        if len(common) < 30:
            continue
        factor_vals = fdf.loc[common].iloc[:, 0].values
        ret_vals = daily_avg_ret.loc[common].values
        # 用每月最后一个值
        common_df = pd.DataFrame({"factor": factor_vals, "ret": ret_vals}, index=common)
        monthly_factor = common_df["factor"].resample("ME").last().dropna()
        monthly_ret = common_df["ret"].resample("ME").sum().dropna()
        common_months = monthly_factor.index.intersection(monthly_ret.index)
        if len(common_months) < 5:
            continue
        fv = monthly_factor.loc[common_months].values
        rv = monthly_ret.loc[common_months].values
        if np.std(fv) < 1e-10 or np.std(rv) < 1e-10:
            continue
        r: dict = {
            "factor": fname, "direction": "+", "source": fname.split(".")[0],
            "n_periods": len(common_months),
        }
        for lib_name, ic_func in IC_LIBS.items():
            try:
                r[f"{lib_name}_ic"] = ic_func(fv, rv)
            except Exception:
                r[f"{lib_name}_ic"] = 0.0
        # 面板IC（市场级因子无截面数据，跳过）
        r["panel_ic"] = 0.0
        results.append(r)

    # ── 5c. 面板Spearman IC（逐因子，跨截面汇总）──
    log.info("计算面板Spearman IC...")
    for r in results:
        fname = r["factor"]
        panels = all_panels.get(fname, {})
        direction = direction_map.get(fname, 1)
        r["panel_ic"] = ic_panel_spearman(panels, nav_wide, direction, args.forward)

    results.sort(key=lambda x: x.get("scipy_spearman_ic", 0), reverse=True)

    # ── 6. 输出 ──
    lib_names = list(IC_LIBS.keys()) + ["panel"]
    print(f"\n{'='*140}")
    print(f"  五源因子 × 五库IC对比 -- forward {args.forward}d -- {len(results)} factors")
    print(f"{'='*140}")

    # 表头
    header = f"  {'Factor':<30s} {'Src':>6s} "
    for lib in lib_names:
        short = lib.split("_")[-1][:6]
        header += f"{short:>7s} "
    header += f"{'spread':>7s} {'σ_libs':>7s} {'N':>4s}"
    print(f"\n{header}")
    print(f"  {'-'*140}")

    for r in results:
        line = f"  {r['factor']:<30s} {r.get('source','?'):>6s} "
        for lib in lib_names:
            ic_key = f"{lib}_ic"
            if ic_key in r:
                line += f"{r[ic_key]:>+7.4f} "
            else:
                line += f"{'N/A':>7s} "
        # 计算spread（包含panel IC）
        all_ics = [r[f"{lib}_ic"] for lib in lib_names if f"{lib}_ic" in r]
        spread = max(all_ics) - min(all_ics) if len(all_ics) >= 2 else 0
        sigma = float(np.std(all_ics)) if len(all_ics) >= 2 else 0
        line += f"{spread:>7.4f} {sigma:>7.4f} {r.get('n_periods', 0):>4d}"
        print(line)

    # 按来源汇总
    print(f"\n{'='*140}")
    print(f"  按来源汇总 (Spearman IC)")
    print(f"{'='*140}")
    by_source: dict[str, list[float]] = defaultdict(list)
    for r in results:
        by_source[r.get("source", "?")].append(r.get("scipy_spearman_ic", 0))

    print(f"\n  {'来源':<12s} {'因子数':>6s} {'均IC':>8s} {'中位IC':>8s} {'|IC|>0.02':>10s} {'|IC|>0.03':>10s}")
    print(f"  {'-'*60}")
    for src in ["policy", "heat", "momentum", "market", "nav"]:
        ics = by_source.get(src, [])
        if not ics:
            continue
        arr = np.array(ics)
        print(f"  {src:<12s} {len(arr):>6d} {arr.mean():>+8.4f} {np.median(arr):>+8.4f} "
              f"{np.sum(np.abs(arr) > 0.02):>10d} {np.sum(np.abs(arr) > 0.03):>10d}")

    # 库间差异最大的因子（一致性最差）
    def _get_all_ics(r: dict) -> list[float]:
        return [r[f"{lib}_ic"] for lib in lib_names if f"{lib}_ic" in r]

    print(f"\n{'='*140}")
    print(f"  库间差异最大的因子 (一致性最差)")
    print(f"{'='*140}")
    by_spread = sorted(results, key=lambda x: max(_get_all_ics(x)) - min(_get_all_ics(x)) if len(_get_all_ics(x)) >= 2 else 0, reverse=True)[:10]
    for r in by_spread:
        all_ics = _get_all_ics(r)
        spread = max(all_ics) - min(all_ics) if len(all_ics) >= 2 else 0
        sigma = float(np.std(all_ics)) if len(all_ics) >= 2 else 0
        print(f"  {r['factor']:<30s} spread={spread:.4f} σ={sigma:.4f}")
        for lib in lib_names:
            ic_key = f"{lib}_ic"
            if ic_key in r:
                print(f"    {lib:<20s} IC={r[ic_key]:+.4f}")
        print()

    # 库间一致性最高的因子
    print(f"{'='*140}")
    print(f"  库间一致性最高的因子 (σ_libs 最小, |IC|>0.02)")
    print(f"{'='*140}")
    consistent = [r for r in results if abs(r.get("scipy_spearman_ic", 0)) > 0.02]
    consistent.sort(key=lambda x: float(np.std(_get_all_ics(x))) if len(_get_all_ics(x)) >= 2 else 999)
    for r in consistent[:10]:
        all_ics = _get_all_ics(r)
        spread = max(all_ics) - min(all_ics) if len(all_ics) >= 2 else 0
        sigma = float(np.std(all_ics)) if len(all_ics) >= 2 else 0
        print(f"  {r['factor']:<30s} IC={r.get('scipy_spearman_ic', 0):+.4f} spread={spread:.4f} σ={sigma:.4f}")

    # Top 10
    print(f"\n{'='*140}")
    print(f"  Top 10 因子 (Spearman IC)")
    print(f"{'='*140}")
    for i, r in enumerate(results[:10], 1):
        print(f"  {i:>2d}. {r['factor']:<30s} IC={r.get('scipy_spearman_ic', 0):+.4f} "
              f"ICIR={r.get('scipy_spearman_icir', 0):+.2f} >0={r.get('scipy_spearman_pos_pct', 0):.0%} "
              f"spread={r.get('ic_spread', 0):.4f}")

    # ── 7. 保存 ──
    IC_OUT_DIR.mkdir(parents=True, exist_ok=True)
    today = pd.Timestamp.now().strftime("%Y-%m-%d")
    out_file = IC_OUT_DIR / f"ic_all_sources_{today}.json"
    out_data = {
        "test_date": today,
        "forward_days": args.forward,
        "min_nav": args.min_nav,
        "funds_tested": len(nav_data),
        "factors_tested": len(results),
        "libs_used": lib_names,
        "results": {r["factor"]: {k: v for k, v in r.items() if k != "factor"} for r in results},
    }
    out_file.write_text(json.dumps(out_data, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("结果保存: %s", out_file)


if __name__ == "__main__":
    main()
