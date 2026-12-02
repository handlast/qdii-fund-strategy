"""统一IC测试套件：一个入口覆盖所有IC分析场景。

模式：
    full     — 全因子×5库IC对比（替代 ic_all_sources/alphalens_ic/full_factor_ic）
    rolling  — 滚动窗口IC审计（替代 ic_rolling_audit/ic_rolling_test）
    regime   — 分牛熊震荡IC（替代 regime_ic_test）
    combine  — 因子选择+OOS验证（替代 robust_combine）

用法：
    python scripts/ic_suite.py full
    python scripts/ic_suite.py rolling --window 12
    python scripts/ic_suite.py regime --forward 20
    python scripts/ic_suite.py combine --pool policy
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.ic_engine import (
    DEFAULT_MIN_CROSS_SECTION_OBS,
    DEFAULT_MIN_PANEL_IC_PERIODS,
    DEFAULT_MIN_TS_IC_PERIODS,
    IC_METHODS,
    REGIMES,
    build_monthly_dates,
    build_nav_factor_panels,
    compute_panel_ic,
    compute_panel_ic_by_regime,
    compute_panel_ic_multi,
    compute_rolling_ic,
    compute_ts_ic,
)
from core.factor_utils import (
    ALL_FACTOR_DIRECTION,
    NAV_DIR,
    load_universe,
)
from core.regime import load_regimes, validate_regimes

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

IC_OUT_DIR = DATA_DIR / "factor" / "ic"


def _try_cache_panels(
    nav_data: dict, monthly_dates: list,
) -> tuple[dict, dict] | None:
    """尝试从 factor_cache 读取面板，命中返回 (panels, direction_map)，否则 None。"""
    try:
        from core.factor_cache import get_cache
        pc = get_cache()
        if pc._data is None or len(pc._factors) == 0:
            return None
        if pc.is_stale():
            return None
        # 检查缓存的基金和日期是否覆盖当前查询
        pc_funds = set(str(f) for f in pc._funds)
        pc_dates = set(str(d) for d in pc._dates)
        if not all(c in pc_funds for c in nav_data):
            return None
        date_strs = {str(dt) for dt in monthly_dates}
        if not date_strs.issubset(pc_dates):
            return None
        # 读取并过滤到请求的日期范围
        all_panels = pc.get_all()
        wanted_dates = {str(dt) for dt in monthly_dates}
        panels: dict = {}
        for fname, date_dict in all_panels.items():
            filtered = {dt: vals for dt, vals in date_dict.items() if dt in wanted_dates}
            if filtered:
                panels[fname] = filtered
        direction_map = {k: v for k, v in ALL_FACTOR_DIRECTION.items() if k in panels}
        log.info("factor_cache HIT: %d 因子, %d 基金, %d 月", len(panels), len(nav_data), len(monthly_dates))
        return panels, direction_map
    except Exception:
        return None


def _safe_float(v: float, default: float = 0.0) -> float:
    """NaN/Inf → default，用于JSON序列化前的清理。"""
    return default if not math.isfinite(v) else float(v)


def _finite_float(value: object) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) else None


def _format_ic(value: object) -> str:
    parsed = _finite_float(value)
    return f"{parsed:+.4f}" if parsed is not None else "N/A"


# ── 数据加载 ────────────────────────────────────────────────────────────────


def load_nav_data(
    pool: str = "all",
    min_nav: int = 252,
    max_funds: int = 0,
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    """加载NAV数据，返回 (nav_data, nav_wide)。

    pool="all" 时扫描NAV目录全部文件，不依赖 funds_universe.csv。
    """
    nav_data: dict[str, pd.DataFrame] = {}

    if pool == "all":
        from core.factor_utils import load_nav_data as _load_nav
        nav_data = _load_nav(min_len=min_nav, max_funds=max_funds if max_funds > 0 else 0)
    else:
        universe = load_universe()
        pool_codes = [c for c, p in universe.items() if p == pool]
        for code in pool_codes:
            f = NAV_DIR / f"{code}.csv"
            if f.exists():
                try:
                    df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
                    if len(df) >= min_nav:
                        nav_data[code] = df
                except Exception:
                    continue

    if pool != "all" and max_funds > 0 and len(nav_data) > max_funds:
        sorted_codes = sorted(nav_data.keys(), key=lambda c: len(nav_data[c]), reverse=True)
        nav_data = {c: nav_data[c] for c in sorted_codes[:max_funds]}

    frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()
    return nav_data, nav_wide


def load_json_factor_panels(
    forward_days: int = 20,
) -> tuple[dict[str, dict[pd.Timestamp, dict[str, float]]], dict[str, int]]:
    """加载JSON因子面板（policy/heat/momentum/market）。"""
    import json as _json

    factor_daily = DATA_DIR / "factor" / "daily"
    sources: dict[str, Path] = {
        "policy": factor_daily,
        "heat": factor_daily / "report_heat",
        "momentum": factor_daily / "report_momentum",
        "market": factor_daily / "market",
    }
    skip = frozenset({"date", "top_sectors", "active_sectors", "items"})
    panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}
    direction_map: dict[str, int] = {}

    for source, path in sources.items():
        if not path.exists():
            continue
        for f in sorted(path.glob("*.json")):
            if f.name == "dynamic_pool.json":
                continue
            try:
                data = _json.loads(f.read_text("utf-8"))
            except (_json.JSONDecodeError, OSError):
                continue
            dt_str = data.get("date", "")
            if not dt_str:
                continue
            dt = pd.Timestamp(dt_str)
            for k, v in data.items():
                if k in skip or not isinstance(v, (int, float)):
                    continue
                fname = f"{source}.{k}"
                panels.setdefault(fname, {}).setdefault(dt, {})["_m"] = float(v)
                direction_map.setdefault(fname, 1)

    return panels, direction_map


# ── mode: full ──────────────────────────────────────────────────────────────


def run_full(args: argparse.Namespace) -> None:
    """全因子×5库IC对比。"""
    nav_data, nav_wide = load_nav_data(args.pool, args.min_nav, args.max_funds)
    if nav_wide.empty:
        log.error("无基金数据")
        return
    monthly_dates = build_monthly_dates(nav_wide, args.min_nav)
    if args.max_months > 0:
        monthly_dates = monthly_dates[-args.max_months:]

    log.info("基金: %d, 月截面: %d", len(nav_data), len(monthly_dates))

    # NAV + Custom 因子面板（优先读缓存）
    cached = _try_cache_panels(nav_data, monthly_dates)
    if cached:
        nav_panels, nav_dir = cached
    else:
        log.info("计算NAV+Custom因子面板...")
        nav_panels, nav_dir = build_nav_factor_panels(nav_data, monthly_dates, args.min_nav)

    # JSON因子（市场级时间序列）
    json_panels, json_dir = load_json_factor_panels(args.forward)

    log.info("计算IC (forward=%d, 5库)...", args.forward)
    results: list[dict] = []
    exploratory_results: list[dict] = []
    n_total = len(nav_panels) + len(json_panels)

    # NAV + Custom + Composite 因子（截面级）
    for i, (fname, panels) in enumerate(nav_panels.items(), 1):
        print(f"IC {i}/{n_total} {fname}", flush=True)
        direction = nav_dir.get(fname, 1)
        multi = compute_panel_ic_multi(panels, nav_wide, direction, args.forward)
        spearman_result = multi.get("spearman")
        if spearman_result is None:
            continue
        row = {
            "factor": fname,
            "source": fname.split(".")[0] if "." in fname else "nav",
            "direction": "+" if direction > 0 else "-",
            "metric_kind": "cross_section",
            "n_periods": spearman_result["n_periods"],
            "period_samples": {
                period["evaluation_date"]: len(period["return_end_date_by_code"])
                for period in spearman_result["chronology"]
            },
            "period_ic": {
                period["evaluation_date"]: period["ic"]
                for period in spearman_result["ic_observations"]
            },
            "invalid_reason_counts": spearman_result["invalid_reason_counts"],
        }
        if "warning" in spearman_result:
            row["warning"] = spearman_result["warning"]
        for method_name, mresult in multi.items():
            if mresult:
                mean_ic = _finite_float(mresult.get("mean_ic"))
                if mean_ic is None:
                    continue
                row[f"{method_name}_ic"] = mean_ic
                icir = _finite_float(mresult.get("icir"))
                if icir is not None:
                    row[f"{method_name}_icir"] = icir
                positive_pct = _finite_float(mresult.get("positive_pct"))
                if positive_pct is not None:
                    row[f"{method_name}_pos"] = positive_pct
        _record_full_ic(row, results, exploratory_results, DEFAULT_MIN_PANEL_IC_PERIODS)

    # JSON因子（市场级，用时间序列IC）
    for j, (fname, date_vals) in enumerate(json_panels.items(), 1):
        print(f"IC {len(nav_panels)+j}/{n_total} {fname}", flush=True)
        direction = json_dir.get(fname, 1)
        ts = pd.Series({dt: v["_m"] for dt, v in date_vals.items()}).sort_index()
        ts_result = compute_ts_ic(
            ts, nav_wide, forward_days=args.forward, include_insufficient=True
        )
        assert ts_result is not None
        mean_ic = _finite_float(ts_result["mean_ic"])
        row = {
            "factor": fname,
            "source": fname.split(".")[0] if "." in fname else "json",
            "direction": "+" if direction > 0 else "-",
            "metric_kind": "time_series",
            "n_periods": ts_result["n_periods"],
            "period_samples": ts_result["period_samples"],
            "invalid_reason_counts": ts_result["invalid_reason_counts"],
        }
        if mean_ic is not None:
            row["spearman_ic"] = round(mean_ic * direction, 6)
            row["p_value"] = ts_result["p_value"]
            if row["p_value"] > 0.05:
                row["warning"] = f"p={row['p_value']:.3f}>0.05"
        _record_full_ic(row, results, exploratory_results, DEFAULT_MIN_TS_IC_PERIODS)

    results.sort(key=lambda x: abs(_finite_float(x.get("spearman_ic")) or 0.0), reverse=True)
    _print_full_results(results, args.forward)
    if exploratory_results:
        print("\n探索性结果（逐期样本量及无效原因见 JSON）")
        for row in exploratory_results:
            print(
                f"  {row['factor']}: IC={_format_ic(row.get('spearman_ic'))}"
                f"  {row['threshold_reason']}"
            )
    _save_results("full", results, args, exploratory_results=exploratory_results)


def _record_full_ic(
    row: dict,
    results: list[dict],
    exploratory_results: list[dict],
    min_periods: int,
) -> None:
    row["required_periods"] = min_periods
    if row["n_periods"] >= min_periods and "spearman_ic" in row:
        results.append(row)
        return
    # The existing factor registration consumer reads only "results".
    row["threshold_reason"] = (
        f"有效期数 {row['n_periods']}/{min_periods}"
        if row["n_periods"] < min_periods
        else "无有限 Spearman IC"
    )
    exploratory_results.append(row)


def _print_full_results(results: list[dict], forward: int) -> None:
    methods = list(IC_METHODS.keys())
    header = f"  {'Factor':<30s} {'Src':>6s} "
    for m in methods:
        header += f"{m[:6]:>7s} "
    header += f"{'spread':>7s} {'N':>4s}"
    print(f"\n{'='*120}")
    print(f"  全因子×5库IC — forward {forward}d — {len(results)} factors")
    print(f"{'='*120}")
    print(f"\n{header}")
    print(f"  {'-'*120}")

    for r in results[:30]:
        line = f"  {r['factor']:<30s} {r.get('source','?'):>6s} "
        ics = []
        for m in methods:
            val = _finite_float(r.get(f"{m}_ic"))
            if val is None:
                line += f"{'N/A':>7s} "
            else:
                ics.append(val)
                line += f"{val:>+7.4f} "
        spread = max(ics) - min(ics) if len(ics) >= 2 else None
        spread_text = f"{spread:>+7.4f}" if spread is not None else f"{'N/A':>7s}"
        line += f"{spread_text} {r.get('n_periods', 0):>4d}"
        print(line)

    # 按来源汇总
    by_source: dict[str, list[float]] = defaultdict(list)
    for r in results:
        value = _finite_float(r.get("spearman_ic"))
        if value is not None:
            by_source[r.get("source", "?")].append(value)

    print(f"\n{'='*80}")
    print(f"  按来源汇总")
    print(f"{'='*80}")
    for src, ics in sorted(by_source.items()):
        arr = np.array(ics)
        if len(arr) == 0:
            continue
        mean_v = float(arr.mean())
        print(f"  {src:<12s} {len(arr):>4d}个  均IC={mean_v:>+.4f}  |IC|>0.02={int(np.sum(np.abs(arr) > 0.02))}")


# ── mode: rolling ───────────────────────────────────────────────────────────


def run_rolling(args: argparse.Namespace) -> None:
    """滚动窗口IC审计。"""
    nav_data, nav_wide = load_nav_data(args.pool, args.min_nav)
    if nav_wide.empty:
        log.error("无基金数据")
        return
    monthly_dates = build_monthly_dates(nav_wide, args.min_nav)

    log.info("基金: %d, 月截面: %d, 窗口: %d", len(nav_data), len(monthly_dates), args.window)

    cached = _try_cache_panels(nav_data, monthly_dates)
    if cached:
        nav_panels, nav_dir = cached
    else:
        nav_panels, nav_dir = build_nav_factor_panels(nav_data, monthly_dates, args.min_nav)

    log.info("计算滚动IC...")
    results: list[dict] = []
    windows_data: dict[str, list[dict]] = {}
    n_total = len(nav_panels)

    for i, (fname, panels) in enumerate(nav_panels.items(), 1):
        print(f"{i}/{n_total} {fname}", flush=True)
        direction = nav_dir.get(fname, 1)
        rolling_df = compute_rolling_ic(
            panels, nav_wide, direction,
            forward_days=args.forward, window=args.window,
        )
        if rolling_df is None or rolling_df.empty:
            continue
        mean_ic = _finite_float(rolling_df["rolling_mean_ic"].mean())
        mean_icir = _finite_float(rolling_df["rolling_icir"].mean())
        if mean_ic is None or abs(mean_ic) < 0.01:
            log.debug("跳过 %s: mean_ic=%s", fname, mean_ic)
            continue

        ic_std = _finite_float(rolling_df["rolling_mean_ic"].std()) if len(rolling_df) > 1 else 0.0
        stable_count = int((rolling_df["rolling_mean_ic"].abs() > 0.02).sum())
        stable_pct = round(stable_count / len(rolling_df), 4) if len(rolling_df) > 0 else 0.0

        # 趋势：后半段均IC - 前半段均IC
        half = len(rolling_df) // 2
        trend = 0.0
        if half > 0:
            tail_mean = _finite_float(rolling_df["rolling_mean_ic"].iloc[half:].mean())
            head_mean = _finite_float(rolling_df["rolling_mean_ic"].iloc[:half].mean())
            trend = tail_mean - head_mean if tail_mean is not None and head_mean is not None else None

        entry = {
            "factor": fname,
            "mean_ic": round(_safe_float(mean_ic), 6),
            "ic_std": round(_safe_float(ic_std), 6) if ic_std is not None else None,
            "stable_pct": stable_pct,
            "n_windows": len(rolling_df),
        }
        if mean_icir is not None:
            entry["mean_icir"] = round(mean_icir, 4)
        if trend is not None:
            entry["trend"] = round(trend, 6)
        results.append(entry)

        windows_data[fname] = []
        for _, window_row in rolling_df.iterrows():
            window_ic = _finite_float(window_row.get("rolling_mean_ic"))
            if window_ic is not None:
                windows_data[fname].append({"date": str(window_row["date"])[:10], "ic": round(window_ic, 6)})

        icir_text = f"{mean_icir:>+.2f}" if mean_icir is not None else "N/A"
        print(f"  {fname:<28s} 滚动IC={_safe_float(mean_ic):>+.4f} ICIR={icir_text} n={len(rolling_df)}")

    results.sort(key=lambda x: abs(x["mean_ic"]), reverse=True)
    _save_results("rolling", results, args)

    # 额外保存窗口明细
    IC_OUT_DIR.mkdir(parents=True, exist_ok=True)
    today = pd.Timestamp.now().strftime("%Y-%m-%d")
    detail_file = IC_OUT_DIR / f"ic_rolling_{today}_windows.json"
    try:
        detail_file.write_text(json.dumps({
            "date": today,
            "window": args.window,
            "forward": args.forward,
            "windows": windows_data,
        }, ensure_ascii=False), encoding="utf-8")
        log.info("窗口明细: %s", detail_file)
    except OSError as e:
        log.error("保存窗口明细失败: %s — %s", detail_file, e)


# ── mode: regime ────────────────────────────────────────────────────────────


def run_regime(args: argparse.Namespace) -> None:
    """分regime IC测试。"""
    regimes = load_regimes()
    validate_regimes(regimes)

    nav_data, nav_wide = load_nav_data(args.pool, args.min_nav)
    if nav_wide.empty:
        log.error("无基金数据")
        return
    monthly_dates = build_monthly_dates(nav_wide, args.min_nav)

    log.info("基金: %d, 月截面: %d", len(nav_data), len(monthly_dates))

    cached = _try_cache_panels(nav_data, monthly_dates)
    if cached:
        nav_panels, nav_dir = cached
    else:
        nav_panels, nav_dir = build_nav_factor_panels(nav_data, monthly_dates, args.min_nav)

    log.info("分regime IC (forward=%d)...", args.forward)
    results: list[dict] = []
    n_total = len(nav_panels)
    for i, (fname, panels) in enumerate(nav_panels.items(), 1):
        print(f"IC {i}/{n_total} {fname}", flush=True)
        direction = nav_dir.get(fname, 1)
        regime_ics = compute_panel_ic_by_regime(
            panels, nav_wide, direction, regimes,
            forward_days=args.forward, min_periods=12,
        )
        row = {"factor": fname}
        for rn, ric in regime_ics.items():
            if ric:
                mean_ic = _finite_float(ric.get("mean_ic"))
                if mean_ic is not None:
                    row[f"{rn}_ic"] = mean_ic
                icir = _finite_float(ric.get("icir"))
                if icir is not None:
                    row[f"{rn}_icir"] = icir
                row[f"{rn}_n"] = ric["n_periods"]
                if "warning" in ric:
                    row[f"{rn}_warning"] = ric["warning"]
            else:
                row[f"{rn}_n"] = 0
        results.append(row)

    results.sort(
        key=lambda x: (
            _finite_float(x.get("all_ic")) is not None,
            abs(_finite_float(x.get("all_ic")) or 0.0),
        ),
        reverse=True,
    )
    _print_regime_results(results)
    _save_results("regime", results, args)


def _print_regime_results(results: list[dict]) -> None:
    header = f"  {'Factor':<28s} {'整体IC':>8s} {'牛IC':>8s} {'熊IC':>8s} {'震荡IC':>8s} {'整体n':>5s} {'牛n':>4s} {'熊n':>4s} {'震荡n':>4s} {'Warning':>20s}"
    print(f"\n{'='*120}")
    print(f"  分Regime IC")
    print(f"{'='*120}")
    print(f"\n{header}")
    print(f"  {'-'*120}")
    for r in results[:20]:
        # 收集各regime的warning
        warnings = []
        for regime in ("all", "bull", "bear", "neutral"):
            w = r.get(f"{regime}_warning", "")
            if w:
                warnings.append(f"{regime}:{w}")
        warn_str = "; ".join(warnings)[:40] if warnings else ""
        print(f"  {r['factor']:<28s} "
              f"{_format_ic(r.get('all_ic')):>8s} "
              f"{_format_ic(r.get('bull_ic')):>8s} "
              f"{_format_ic(r.get('bear_ic')):>8s} "
              f"{_format_ic(r.get('neutral_ic')):>8s} "
              f"{r.get('all_n',0):>5d} "
              f"{r.get('bull_n',0):>4d} "
              f"{r.get('bear_n',0):>4d} "
              f"{r.get('neutral_n',0):>4d} "
              f"{warn_str:>20s}")


# ── mode: combine ───────────────────────────────────────────────────────────


def run_combine(args: argparse.Namespace) -> None:
    """因子选择+OOS验证（委托 robust_combine.py）。"""
    from scripts.robust_combine import main as rc_main
    sys.argv = [
        "robust_combine.py",
        "--pool", args.pool,
        "--forward", str(args.forward),
        "--min-nav", str(args.min_nav),
    ]
    rc_main()


# ── 保存 ────────────────────────────────────────────────────────────────────


def _save_results(
    mode: str,
    results: list[dict],
    args: argparse.Namespace,
    *,
    exploratory_results: list[dict] | None = None,
) -> None:
    IC_OUT_DIR.mkdir(parents=True, exist_ok=True)
    today = pd.Timestamp.now().strftime("%Y-%m-%d")
    out_file = IC_OUT_DIR / f"ic_{mode}_{today}.json"
    out_data = {
        "mode": mode,
        "date": today,
        "forward": args.forward,
        "pool": args.pool,
        "results": results,
    }
    if mode == "full":
        from core.backtest.contract import research_result_gate

        exploratory = exploratory_results or []
        calculated = any(
            any(_finite_float(row.get(f"{method}_ic")) is not None for method in IC_METHODS)
            for row in (*results, *exploratory)
        )
        section = "results" if results else "exploratory_results"
        calculation = (
            {"status": "pass", "ref": f"{out_file.name}#/{section}"}
            if calculated
            else {"status": "fail", "reason": "no_finite_ic_metrics"}
        )
        out_data.update(research_result_gate(calculation))
        out_data["exploratory_results"] = exploratory
        out_data["data_basis"] = {
            "nav_column": "nav",
            "nav_alignment": "forward_filled_on_union_of_nav_dates",
            "return_start": "last_nav_at_or_before_evaluation",
            "horizon_unit": "effective_nav_observations",
            "min_cross_section_samples": DEFAULT_MIN_CROSS_SECTION_OBS,
            "cross_section_min_periods": DEFAULT_MIN_PANEL_IC_PERIODS,
            "time_series_min_periods": DEFAULT_MIN_TS_IC_PERIODS,
            "time_series_return": "mean_fund_forward_return",
            "max_months": args.max_months,
            "max_funds": args.max_funds,
            "min_nav": args.min_nav,
        }
    try:
        out_file.write_text(json.dumps(out_data, ensure_ascii=False, indent=2), encoding="utf-8")
        log.info("保存: %s", out_file)
    except OSError as e:
        log.error("保存失败: %s — %s", out_file, e)


# ── CLI ─────────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="统一IC测试套件")
    sub = parser.add_subparsers(dest="mode")

    # full
    p_full = sub.add_parser("full", help="全因子×5库IC对比")
    p_full.add_argument("--pool", default="all")
    p_full.add_argument("--forward", type=int, default=20)
    p_full.add_argument("--min-nav", type=int, default=252)
    p_full.add_argument("--max-funds", type=int, default=200)
    p_full.add_argument("--max-months", type=int, default=12)

    # rolling
    p_roll = sub.add_parser("rolling", help="滚动窗口IC")
    p_roll.add_argument("--pool", default="all")
    p_roll.add_argument("--forward", type=int, default=20)
    p_roll.add_argument("--min-nav", type=int, default=252)
    p_roll.add_argument("--window", type=int, default=12)

    # regime
    p_regime = sub.add_parser("regime", help="分牛熊震荡IC")
    p_regime.add_argument("--pool", default="all")
    p_regime.add_argument("--forward", type=int, default=20)
    p_regime.add_argument("--min-nav", type=int, default=252)

    # combine
    p_combine = sub.add_parser("combine", help="因子选择+OOS验证")
    p_combine.add_argument("--pool", default="all")
    p_combine.add_argument("--forward", type=int, default=20)
    p_combine.add_argument("--min-nav", type=int, default=252)

    args = parser.parse_args()
    if not args.mode:
        parser.print_help()
        return

    {"full": run_full, "rolling": run_rolling, "regime": run_regime, "combine": run_combine}[args.mode](args)


if __name__ == "__main__":
    main()
