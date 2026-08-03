"""alphalens 原生多维因子评价：按行业分组、多期前瞻、分位分析。

用法：
    python scripts/ic_alphalens_native.py
    python scripts/ic_alphalens_native.py --factor sharpe --forward 20
    python scripts/ic_alphalens_native.py --factor composite_evolved_mom_quality --periods 1,5,20
"""

from __future__ import annotations

import argparse
import logging
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_utils import ALL_FACTOR_DIRECTION, compute_composite_factors, compute_nav_factors

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

NAV_DIR = DATA_DIR / "historical" / "nav"
OUT_DIR = DATA_DIR / "factor" / "ic"


# ── 数据准备 ──────────────────────────────────────────────────────────────────


def load_universe_groups() -> pd.Series:
    """加载基金类型分组，返回 Series(index=code6, value=type)。"""
    path = DATA_DIR / "historical" / "funds_universe.csv"
    df = pd.read_csv(path)
    df["code6"] = df["code"].astype(str).str.zfill(6)
    return df.set_index("code6")["type"]


def load_nav_data(min_nav: int = 252, universe_only: bool = True) -> dict[str, pd.DataFrame]:
    """加载NAV数据。universe_only=True 时只加载有分组标签的基金。"""
    groups = load_universe_groups() if universe_only else pd.Series(dtype=str)
    data: dict[str, pd.DataFrame] = {}
    for f in NAV_DIR.glob("*.csv"):
        code = f.stem
        if universe_only and code not in groups.index:
            continue
        try:
            df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
            if len(df) >= min_nav:
                data[code] = df
        except Exception:
            continue
    return data


def build_alphalens_data(
    nav_data: dict[str, pd.DataFrame],
    factor_names: list[str],
    max_months: int = 0,
    min_nav: int = 252,
) -> tuple[dict[str, pd.Series], pd.DataFrame, pd.Series]:
    """构建 alphalens 格式的 factors + prices + groupby。

    alphalens 期望 prices（宽表），它自己算 forward returns。

    Returns:
        factors: {因子名: Series(index=MultiIndex(date, asset))}
        prices: DataFrame(index=DatetimeIndex, columns=assets) NAV宽表
        groupby: Series(index=MultiIndex(date, asset), value=group)
    """
    # 构建 NAV 宽表 (alphalens 的 prices)
    frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()

    # 月末日期
    dates = nav_wide.index
    monthly = dates.to_period("M").unique()
    monthly_dates = []
    for period in monthly:
        mask = dates.to_period("M") == period
        if mask.any():
            monthly_dates.append(dates[mask][-1])
    start = nav_wide.index[min(min_nav, len(nav_wide) - 1)]
    monthly_dates = [d for d in monthly_dates if d >= start]
    if max_months > 0:
        monthly_dates = monthly_dates[-max_months:]

    # 基金分组
    groups = load_universe_groups()

    # 构建因子截面
    factor_records: dict[str, list[tuple]] = {fn: [] for fn in factor_names}
    group_records: list[tuple] = []

    for dt in monthly_dates:
        for code, df in nav_data.items():
            mask = df["date"] <= dt
            if mask.sum() < min_nav:
                continue
            as_of = int(mask.sum()) - 1
            nav_arr = df["nav"].values[:as_of + 1].astype(float)

            factors = compute_nav_factors(nav_arr)
            if not factors:
                continue

            composites = compute_composite_factors(factors)
            all_factors = {**factors, **composites}

            for fname in factor_names:
                val = all_factors.get(fname)
                if val is None or not np.isfinite(val):
                    continue
                factor_records[fname].append((dt, code, val))

            group_records.append((dt, code, groups.get(code, "other")))

    # 转为 alphalens 格式
    factors_dict: dict[str, pd.Series] = {}
    idx = pd.MultiIndex.from_tuples([(r[0], r[1]) for r in group_records], names=["date", "asset"])
    groupby = pd.Series([r[2] for r in group_records], index=idx, name="group")

    for fname in factor_names:
        recs = factor_records[fname]
        if recs:
            mi = pd.MultiIndex.from_tuples([(r[0], r[1]) for r in recs], names=["date", "asset"])
            factors_dict[fname] = pd.Series([r[2] for r in recs], index=mi, name=fname)

    return factors_dict, nav_wide, groupby


# ── alphalens 评价 ────────────────────────────────────────────────────────────


def build_factor_data(
    factor_series: pd.Series,
    prices: pd.DataFrame,
    groupby: pd.Series,
    periods: list[int],
    quantiles: int = 5,
) -> pd.DataFrame | None:
    """手动构建 alphalens factor_data，绕过频率推断。

    alphalens 的 get_clean_factor_and_forward_returns 在不规则日期上会报
    'Inferred frequency None does not conform to frequency C'。
    这里直接构建它期望的 DataFrame 格式。
    """
    # 提取日期和资产
    dates = factor_series.index.get_level_values("date").unique()
    assets = factor_series.index.get_level_values("asset").unique()

    # 构建 forward returns (从 prices 手动算)
    fwd_records = []
    for dt in dates:
        if dt not in prices.index:
            continue
        dt_idx = prices.index.get_loc(dt)
        for code in assets:
            if code not in prices.columns:
                continue
            cur = prices.iloc[dt_idx][code]
            if pd.isna(cur) or cur <= 0:
                continue
            row = {"date": dt, "asset": code}
            for p in periods:
                if dt_idx + p >= len(prices):
                    row[f"{p}D"] = np.nan
                else:
                    fwd = prices.iloc[dt_idx + p][code]
                    if pd.notna(fwd) and fwd > 0:
                        row[f"{p}D"] = fwd / cur - 1
                    else:
                        row[f"{p}D"] = np.nan
            fwd_records.append(row)

    if not fwd_records:
        return None

    fwd_df = pd.DataFrame(fwd_records).set_index(["date", "asset"])

    # 合并 factor + forward returns + group
    merged = pd.DataFrame({"factor": factor_series})
    for p in periods:
        col = f"{p}D"
        if col in fwd_df.columns:
            merged[col] = fwd_df[col]

    if groupby is not None:
        merged["group"] = groupby

    # 分位（手写，避免 alphalens 格式问题）
    try:
        merged["factor_quantile"] = merged["factor"].groupby(level="date").transform(
            lambda x: pd.qcut(x, quantiles, labels=False, duplicates="drop") + 1
        )
    except Exception:
        merged["factor_quantile"] = pd.qcut(merged["factor"], quantiles, labels=False, duplicates="drop") + 1

    return merged


def _series_to_panels(factor_series: pd.Series) -> dict[pd.Timestamp, dict[str, float]]:
    """alphalens MultiIndex Series → ic_engine 因子面板格式。"""
    panels: dict[pd.Timestamp, dict[str, float]] = {}
    for (dt, code), val in factor_series.items():
        if np.isfinite(val):
            panels.setdefault(dt, {})[code] = float(val)
    return panels


def run_alphalens_eval(
    factor_series: pd.Series,
    prices: pd.DataFrame,
    groupby: pd.Series,
    factor_name: str,
    periods: list[int],
    quantiles: int = 5,
    output_dir: Path | None = None,
) -> dict:
    """对单个因子运行 alphalens 多维评价（委托 ic_engine 计算）。"""
    if factor_series.empty:
        return {}

    from core.ic_engine import compute_factor_eval

    panels = _series_to_panels(factor_series)
    if not panels:
        return {}

    # 方向：用第一个截面的IC符号自动判断
    direction = 1  # 默认正向，ic_engine 内部会处理

    full = compute_factor_eval(
        panels, prices, direction,
        groupby=groupby, periods=periods,
        forward_days=max(periods), quantiles=quantiles,
    )

    results: dict = {"factor": factor_name, "n_obs": len(factor_series)}

    # 多期IC
    multi = full.get("multi_period_ic", {})
    for p, ic_result in multi.items():
        if ic_result is None:
            continue
        results[f"ic_{p}d"] = ic_result["mean_ic"]
        results[f"ic_{p}d_pval"] = ic_result.get("p_value", 1.0)
        results[f"ic_{p}d_sig"] = ic_result.get("significant", "")

    # 分组IC
    gi = full.get("group_ic")
    if gi:
        ic_by_group: dict = {}
        for g, g_result in gi.items():
            if g_result is None:
                continue
            ic_by_group[g] = g_result["mean_ic"]
        if ic_by_group:
            results["ic_by_group"] = {str(periods[0]): ic_by_group}

    # 分位收益
    qr = full.get("quantile_returns")
    if qr:
        results["quantile_returns"] = {str(periods[0]): qr["mean_by_quantile"]}
        results[f"long_short_{periods[0]}d"] = qr["long_short"]
        results["monotonicity"] = qr["monotonicity"]

    return results


# ── 多因子批量 ────────────────────────────────────────────────────────────────


def run_batch(
    nav_data: dict[str, pd.DataFrame],
    factor_names: list[str],
    periods: list[int],
    max_months: int,
    quantiles: int,
    save_tearsheet: bool,
) -> list[dict]:
    """批量运行 alphalens 评价。"""
    log.info("构建 alphalens 数据 (因子=%d, 前瞻=%s)...", len(factor_names), periods)
    factors_dict, prices, groupby = build_alphalens_data(
        nav_data, factor_names, max_months,
    )
    if not factors_dict:
        log.error("无数据")
        return []

    log.info("数据: 基金=%d, 月末截面=%d", len(prices.columns), len(factors_dict[list(factors_dict.keys())[0]]) // max(len(prices.columns), 1))

    output_dir = OUT_DIR / "alphalens_tearsheets" if save_tearsheet else None
    results = []

    for i, fname in enumerate(factor_names, 1):
        if fname not in factors_dict:
            continue
        log.info("[%d/%d] 评价: %s", i, len(factor_names), fname)
        r = run_alphalens_eval(
            factors_dict[fname], prices, groupby, fname, periods, quantiles, output_dir,
        )
        if r:
            results.append(r)

    return results


# ── 输出 ──────────────────────────────────────────────────────────────────────


def print_results(results: list[dict], periods: list[int]) -> None:
    """打印结果表。"""
    if not results:
        print("  无结果")
        return

    # IC 汇总表
    print(f"\n{'='*100}")
    print(f"  alphalens 多维因子评价 — {len(results)} 个因子")
    print(f"{'='*100}")

    header = f"  {'因子':<40s}"
    for p in periods:
        header += f" {'IC_'+str(p)+'d':>10s}"
    header += f" {'N':>6s}"
    print(header)
    print(f"  {'-'*80}")

    for r in sorted(results, key=lambda x: abs(x.get(f"ic_{periods[0]}d", 0)), reverse=True):
        fname = r["factor"][:39]
        line = f"  {fname:<40s}"
        for p in periods:
            ic = r.get(f"ic_{p}d", 0)
            line += f" {ic:>+9.4f}"
        line += f" {r.get('n_obs', 0):>6d}"
        print(line)

    # IC by Group 表
    has_group = any("ic_by_group" in r for r in results)
    if has_group:
        print(f"\n{'='*100}")
        print(f"  IC 按基金类型分组")
        print(f"{'='*100}")

        # 收集所有 group
        all_groups = set()
        for r in results:
            if "ic_by_group" in r:
                for period_key in r["ic_by_group"]:
                    all_groups.update(r["ic_by_group"][period_key].keys())
        groups = sorted(all_groups)

        header = f"  {'因子':<40s}"
        for g in groups:
            header += f" {g[:10]:>10s}"
        print(header)
        print(f"  {'-'*90}")

        for r in results:
            if "ic_by_group" not in r:
                continue
            fname = r["factor"][:39]
            # 用第一个 period
            period_key = str(periods[0])
            group_ics = r["ic_by_group"].get(period_key, {})
            line = f"  {fname:<40s}"
            for g in groups:
                val = group_ics.get(g, 0)
                line += f" {val:>+9.4f}"
            print(line)

    # 分位收益
    has_quantile = any("quantile_returns" in r for r in results)
    if has_quantile:
        print(f"\n{'='*100}")
        print(f"  分位收益 (Q1=最差, Q5=最好)")
        print(f"{'='*100}")

        for r in results:
            if "quantile_returns" not in r:
                continue
            fname = r["factor"][:39]
            period_key = str(periods[0])
            qr = r["quantile_returns"].get(period_key, {})
            if not qr:
                continue
            line = f"  {fname:<40s}"
            for q in sorted(qr.keys()):
                line += f" Q{q}={qr[q]:>+.3f}"
            print(line)


# ── CLI ───────────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="alphalens 原生多维因子评价")
    parser.add_argument("--factor", default="all", help="因子名(逗号分隔)或'all'")
    parser.add_argument("--forward", type=int, default=20, help="主前瞻天数")
    parser.add_argument("--periods", default="1,5,20", help="多期前瞻(逗号分隔)")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--max-months", type=int, default=0, help="最多月数(0=全部)")
    parser.add_argument("--max-funds", type=int, default=0, help="最多基金(0=全部)")
    parser.add_argument("--quantiles", type=int, default=5, help="分位数")
    parser.add_argument("--tearsheet", action="store_true", help="保存HTML tearsheet")
    args = parser.parse_args()

    periods = [int(x) for x in args.periods.split(",")]

    # 因子列表
    if args.factor == "all":
        nav_factor_names = list(compute_nav_factors(np.ones(300)).keys())
        composite_names = list(compute_composite_factors({k: 0.0 for k in nav_factor_names}).keys())
        factor_names = nav_factor_names + composite_names
    else:
        factor_names = [f.strip() for f in args.factor.split(",")]

    # 加载数据
    log.info("加载NAV数据...")
    nav_data = load_nav_data(args.min_nav)
    if args.max_funds > 0:
        sorted_codes = sorted(nav_data, key=lambda c: len(nav_data[c]), reverse=True)
        nav_data = {c: nav_data[c] for c in sorted_codes[:args.max_funds]}
    log.info("  有效基金: %d", len(nav_data))

    if len(nav_data) < 30:
        log.error("基金数不足")
        return

    results = run_batch(
        nav_data, factor_names, periods,
        args.max_months, args.quantiles, args.tearsheet,
    )

    print_results(results, periods)

    # 保存
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    import json
    today = pd.Timestamp.now().strftime("%Y-%m-%d")
    out_file = OUT_DIR / f"alphalens_native_{today}.json"
    out_data = {
        "date": today,
        "config": {"periods": periods, "quantiles": args.quantiles, "funds": len(nav_data)},
        "results": results,
    }
    out_file.write_text(json.dumps(out_data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    log.info("保存: %s", out_file)


if __name__ == "__main__":
    main()
