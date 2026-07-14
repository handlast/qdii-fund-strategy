"""因子评价脚本（alphalens风格） — 被前端异步任务调用。

用法:
    python scripts/factor_eval.py --mode multi_period --periods 1,5,20
    python scripts/factor_eval.py --mode quantile --forward 20 --quantiles 5
    python scripts/factor_eval.py --mode group --forward 20
    python scripts/factor_eval.py --mode full --periods 1,5,20 --quantiles 5
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_cache import get_cache

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)


def _load_eval_data(max_funds: int = 0):
    """加载缓存面板 + NAV宽表。"""
    from core.factor_utils import load_nav_data as _load_nav

    cache = get_cache()
    cached = cache.get_all()
    using_cache = bool(cached) and not cache.is_stale()

    direction_map: dict[str, int] = {}
    all_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}

    if using_cache:
        for fname, panel in cached.items():
            converted: dict[pd.Timestamp, dict[str, float]] = {}
            for dt_str, funds in panel.items():
                try:
                    converted[pd.Timestamp(dt_str)] = funds
                except Exception:
                    continue
            if converted:
                all_panels[fname] = converted
            direction_map[fname] = cache._meta.get(fname, {}).get("direction", 1)
        log.info("从缓存加载 %d 因子", len(all_panels))
    else:
        from core.ic_engine import build_nav_factor_panels, build_monthly_dates
        nav_data = _load_nav(min_len=60, max_funds=max_funds)
        if len(nav_data) < 10:
            return None, None, None, False
        frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
        nav_wide = pd.DataFrame(frames).sort_index().ffill()
        monthly_dates = build_monthly_dates(nav_wide, min_nav=252)
        all_panels, direction_map = build_nav_factor_panels(nav_data, monthly_dates)
        log.info("实时计算 %d 因子", len(all_panels))

    nav_data2 = _load_nav(min_len=60, max_funds=max_funds)
    frames = {c: df.set_index("date")["nav"] for c, df in nav_data2.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()

    return all_panels, nav_wide, direction_map, using_cache


def _load_groupby():
    path = DATA_DIR / "historical" / "funds_universe.csv"
    if not path.exists():
        return None
    try:
        df = pd.read_csv(path)
        df["code6"] = df["code"].astype(str).str.zfill(6)
        return df.set_index("code6")["type"]
    except Exception:
        return None


def run_multi_period(all_panels, nav_wide, direction_map, periods, factor_names, n_total):
    from core.ic_engine import compute_panel_ic_multi_period
    results = {}
    for i, (fname, panels) in enumerate(all_panels.items(), 1):
        if factor_names and fname not in factor_names:
            continue
        direction = direction_map.get(fname, 1)
        r = compute_panel_ic_multi_period(panels, nav_wide, direction, periods)
        if r:
            # 转换 key 为 str
            results[fname] = {str(k): v for k, v in r.items()}
        print(f"EVAL {i}/{n_total} {fname}", flush=True)
    return results


def run_quantile(all_panels, nav_wide, direction_map, forward_days, quantiles, factor_names, n_total):
    from core.ic_engine import compute_quantile_returns
    results = {}
    for i, (fname, panels) in enumerate(all_panels.items(), 1):
        if factor_names and fname not in factor_names:
            continue
        direction = direction_map.get(fname, 1)
        r = compute_quantile_returns(panels, nav_wide, direction, forward_days, quantiles)
        if r:
            # mean_by_quantile key 转 str
            if "mean_by_quantile" in r:
                r["mean_by_quantile"] = {str(k): v for k, v in r["mean_by_quantile"].items()}
            results[fname] = r
        print(f"EVAL {i}/{n_total} {fname}", flush=True)
    return results


def run_group(all_panels, nav_wide, direction_map, groupby, forward_days, factor_names, n_total):
    from core.ic_engine import compute_group_ic
    results = {}
    for i, (fname, panels) in enumerate(all_panels.items(), 1):
        if factor_names and fname not in factor_names:
            continue
        direction = direction_map.get(fname, 1)
        r = compute_group_ic(panels, nav_wide, groupby, direction, forward_days)
        if r:
            results[fname] = r
        print(f"EVAL {i}/{n_total} {fname}", flush=True)
    return results


def run_full(all_panels, nav_wide, direction_map, groupby, periods, quantiles, factor_names, n_total):
    from core.ic_engine import compute_factor_eval
    results = {}
    for i, (fname, panels) in enumerate(all_panels.items(), 1):
        if factor_names and fname not in factor_names:
            continue
        direction = direction_map.get(fname, 1)
        r = compute_factor_eval(
            panels, nav_wide, direction,
            groupby=groupby, periods=periods, quantiles=quantiles,
        )
        # 转换嵌套 key
        if r.get("multi_period_ic"):
            r["multi_period_ic"] = {str(k): v for k, v in r["multi_period_ic"].items()}
        if r.get("quantile_returns") and "mean_by_quantile" in r["quantile_returns"]:
            r["quantile_returns"]["mean_by_quantile"] = {
                str(k): v for k, v in r["quantile_returns"]["mean_by_quantile"].items()
            }
        results[fname] = r
        print(f"EVAL {i}/{n_total} {fname}", flush=True)
    return results


def main():
    parser = argparse.ArgumentParser(description="因子评价")
    parser.add_argument("--mode", choices=["multi_period", "quantile", "group", "full"], default="full")
    parser.add_argument("--periods", default="1,5,20", help="前瞻期（逗号分隔）")
    parser.add_argument("--forward", type=int, default=20, help="主前瞻天数")
    parser.add_argument("--quantiles", type=int, default=5, help="分位数")
    parser.add_argument("--max-funds", type=int, default=0, help="最多基金")
    parser.add_argument("--factors", default="", help="因子名（逗号分隔，空=全部）")
    args = parser.parse_args()

    periods = [int(x) for x in args.periods.split(",") if x.strip()]
    factor_names = [f.strip() for f in args.factors.split(",") if f.strip()] if args.factors else []

    log.info("加载数据...")
    all_panels, nav_wide, direction_map, using_cache = _load_eval_data(args.max_funds)
    if all_panels is None:
        print('{"error": "insufficient data"}', flush=True)
        sys.exit(1)

    # 过滤因子
    if factor_names:
        all_panels = {k: v for k, v in all_panels.items() if k in factor_names}
    n_total = len(all_panels)
    log.info("模式=%s 因子=%d 缓存=%s", args.mode, n_total, using_cache)

    groupby = _load_groupby()

    if args.mode == "multi_period":
        results = run_multi_period(all_panels, nav_wide, direction_map, periods, factor_names, n_total)
    elif args.mode == "quantile":
        results = run_quantile(all_panels, nav_wide, direction_map, args.forward, args.quantiles, factor_names, n_total)
    elif args.mode == "group":
        results = run_group(all_panels, nav_wide, direction_map, groupby, args.forward, factor_names, n_total)
    else:
        results = run_full(all_panels, nav_wide, direction_map, groupby, periods, args.quantiles, factor_names, n_total)

    output = {
        "mode": args.mode,
        "periods": periods,
        "quantiles": args.quantiles,
        "n_factors": len(results),
        "groups": sorted(groupby.dropna().unique().tolist()) if groupby is not None else [],
        "using_cache": using_cache,
        "results": results,
    }
    # 保存结果
    out_file = DATA_DIR / "factor" / "ic" / "factor_eval_status.json"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(output, ensure_ascii=False, default=str, indent=2), encoding="utf-8")
    # 最终 JSON 输出
    print(json.dumps(output, ensure_ascii=False, default=str), flush=True)
    log.info("完成: %d 因子", len(results))


if __name__ == "__main__":
    main()
