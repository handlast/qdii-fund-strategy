"""逐因子 Walk-Forward OOS IC（IS/OOS 分离，无未来函数）。

背景
----
注册表的 mean_ic/icir 来自全样本 panel IC（研究级第一层筛选）。本脚本提供
第二层验证：逐因子滚动 walk-forward IC——每个测试月 T 的方向完全由 T 之前
train_months 个月（训练期）的截面 IC 决定，测试月的 OOS IC 只用于记录，
不参与方向拟合。因子注册时把 wf_oos_ic/wf_oos_icir/wf_oos_decay 写入注册表
（FactorDef 预留字段，此前无人填充）。

因子面板来源
- nav (30)/composite (9)/custom (7)：逐月用截至 T 的选定 NAV 序列实时计算
  （compute_nav_factors / compute_composite_factors / compute_custom_factors），
  覆盖全部有前瞻数据的月末（约 2002-12 起）。
- tsfresh (732)：使用 tsfresh_asof_snapshots.py 生成的按月 as-of 快照
  （data/factor/tsfresh/asof/），当前覆盖最近 17 个月。
- static (6)：横截面常量，无时间变化，OOS 无意义，跳过。
- 市场/行业级因子（policy/heat/momentum/market/sector）：不进基金级注册表，跳过。

数据与 Gate
- 基金池与 IC 管道一致（core.factor_utils.load_nav_data + 来源身份/缺口
  fail-closed 预筛，198 只，unit_nav_unadjusted_research_only）。
- 输出 data/factor/oos/factor_oos_ic_<date>.json（research 快照，不改 Gate）。

用法：
    python scripts/factor_oos_ic.py
    python scripts/factor_oos_ic.py --train 12 --forward 20 --min-months 5
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_utils import (
    FACTOR_DIRECTION,
    compute_composite_factors,
    compute_nav_factors,
    load_source_identified_nav_data,
)
from scripts.custom_factors import CUSTOM_FACTORS, compute_custom_factors

log = logging.getLogger("factor_oos_ic")

SNAPSHOT_DIR = DATA_DIR / "factor" / "tsfresh" / "asof"
OUT_DIR = DATA_DIR / "factor" / "oos"


def build_resolved_nav_wide(nav_data: dict[str, pd.DataFrame]) -> pd.DataFrame:
    frames = {}
    for code, df in nav_data.items():
        attrs = df.attrs if isinstance(df.attrs, dict) else {}
        selected = dict(attrs.get("return_nav_selection") or {})
        col = str(selected.get("selected_column") or "nav")
        if col not in df.columns:
            col = "nav"
        frames[code] = df.set_index("date")[col]
    return pd.DataFrame(frames).sort_index()


def month_ends_with_forward(nav_wide: pd.DataFrame, min_nav: int, forward_days: int) -> list[pd.Timestamp]:
    dates = nav_wide.index
    monthly: list[pd.Timestamp] = []
    for period in dates.to_period("M").unique():
        mask = dates.to_period("M") == period
        monthly.append(dates[mask][-1])
    start = dates[min(min_nav, len(dates) - 1)]
    return [d for d in monthly if d >= start and dates.searchsorted(d) + forward_days < len(dates)]


def selected_column(df: pd.DataFrame) -> str:
    attrs = df.attrs if isinstance(df.attrs, dict) else {}
    selected = dict(attrs.get("return_nav_selection") or {})
    col = str(selected.get("selected_column") or "nav")
    return col if col in df.columns else "nav"


def build_nav_panels(
    nav_data: dict[str, pd.DataFrame],
    months: list[pd.Timestamp],
    min_series: int,
) -> tuple[dict[str, dict[pd.Timestamp, dict[str, float]]], dict[str, str]]:
    """NAV + Composite + Custom 面板（逐基金逐月，只用 <= T 的数据）。"""
    nav_factor_names = list(FACTOR_DIRECTION.keys())
    try:
        composite_names = list(compute_composite_factors({k: 0.0 for k in nav_factor_names}).keys())
    except Exception:
        composite_names = []
    custom_names = list(CUSTOM_FACTORS.keys())
    panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {
        f: {} for f in nav_factor_names + composite_names + custom_names
    }
    sources: dict[str, str] = {f: "nav" for f in nav_factor_names}
    sources.update({f: "composite" for f in composite_names})
    sources.update({f: "custom" for f in custom_names})

    for di, dt in enumerate(months):
        for code, df in nav_data.items():
            col = selected_column(df)
            series = df.set_index("date")[col]
            visible = series[series.index <= dt]
            if len(visible) < min_series:
                continue
            nav_arr = visible.to_numpy(dtype=float)
            factors = compute_nav_factors(nav_arr)
            for fname, val in factors.items():
                if fname in panels and np.isfinite(val):
                    panels[fname].setdefault(dt, {})[code] = float(val)
            if composite_names:
                composites = compute_composite_factors(factors)
                for fname, val in composites.items():
                    if fname in panels and np.isfinite(val):
                        panels[fname].setdefault(dt, {})[code] = float(val)
            try:
                sub_df = df[pd.to_datetime(df["date"]).dt.normalize() <= dt].copy()
                sub_df["date"] = pd.to_datetime(sub_df["date"]).dt.normalize()
                sub_df["nav"] = sub_df["date"].map(series)
                sub_df = sub_df.dropna(subset=["nav"])
                cfactors = compute_custom_factors(sub_df, dt)
                for fname, val in cfactors.items():
                    if fname in panels and np.isfinite(val):
                        panels[fname].setdefault(dt, {})[code] = float(val)
            except Exception:
                continue
        if (di + 1) % 24 == 0:
            log.info("  面板 %d/%d 月完成", di + 1, len(months))
    return panels, sources


def load_tsfresh_snapshots(months: list[pd.Timestamp]) -> dict[pd.Timestamp, pd.DataFrame]:
    snapshots: dict[pd.Timestamp, pd.DataFrame] = {}
    for dt in months:
        path = SNAPSHOT_DIR / f"tsfresh_features_{dt.strftime('%Y-%m-%d')}.csv"
        if not path.exists():
            continue
        df = pd.read_csv(path, index_col=0)
        df.index = df.index.astype(str).str.zfill(6)
        snapshots[dt] = df
    return snapshots


def monthly_raw_ic(
    panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    forward_days: int,
    min_funds: int,
) -> list[tuple[pd.Timestamp, float]]:
    """逐月原始（未定向）Spearman IC 序列。"""
    from scipy.stats import spearmanr

    fwd = nav_wide.shift(-forward_days) / nav_wide - 1.0
    out: list[tuple[pd.Timestamp, float]] = []
    for dt in sorted(panels.keys()):
        if dt not in nav_wide.index:
            continue
        cur = nav_wide.loc[dt]
        fwd_row = fwd.loc[dt]
        vals_series = pd.Series(panels[dt])
        common = vals_series.index.intersection(cur.index)
        common = common[(cur[common] > 0) & fwd_row[common].notna()]
        if len(common) < min_funds:
            continue
        ic, _ = spearmanr(vals_series[common].to_numpy(dtype=float),
                          fwd_row[common].to_numpy(dtype=float))
        if np.isfinite(ic):
            out.append((dt, float(ic)))
    return out


def walkforward_oos(
    raw_ics: list[tuple[pd.Timestamp, float]],
    train_months: int,
    min_train_obs: int,
) -> dict[str, object]:
    """滚动 train/test：测试月方向只由该月之前 train 个月的 IC 决定。"""
    if len(raw_ics) < train_months + 1:
        return {}
    months = [dt for dt, _ in raw_ics]
    ic_by_month = {dt: ic for dt, ic in raw_ics}
    oos: list[float] = []
    oos_months: list[str] = []
    for i in range(train_months, len(months)):
        train_ics = [ic for dt, ic in raw_ics[:i]]
        if len(train_ics) < min_train_obs:
            continue
        direction = 1 if float(np.mean(train_ics)) >= 0 else -1
        test_dt = months[i]
        test_ic = ic_by_month[test_dt]
        oos.append(direction * test_ic)
        oos_months.append(str(test_dt)[:10])
    if len(oos) < 1:
        return {}
    arr = np.asarray(oos, dtype=float)
    mean_oos = float(arr.mean())
    std_oos = float(arr.std()) if len(arr) > 1 else 1.0
    decay = 0.0
    if len(arr) >= 3:
        decay = float(np.corrcoef(arr[:-1], arr[1:])[0, 1]) if np.std(arr[:-1]) > 1e-12 and np.std(arr[1:]) > 1e-12 else 0.0
    return {
        "wf_oos_ic": round(mean_oos, 6),
        "wf_oos_icir": round(mean_oos / std_oos, 4) if std_oos > 1e-10 else 0.0,
        "wf_oos_decay": round(decay, 4) if np.isfinite(decay) else 0.0,
        "oos_n_periods": len(oos),
        "oos_first_month": oos_months[0],
        "oos_last_month": oos_months[-1],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="逐因子 Walk-Forward OOS IC")
    parser.add_argument("--train", type=int, default=12, help="训练窗口(月)")
    parser.add_argument("--forward", type=int, default=20, help="前瞻天数")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--min-series", type=int, default=252, help="面板最少序列长度")
    parser.add_argument("--min-funds", type=int, default=30, help="单月最少有效基金")
    parser.add_argument("--min-train-obs", type=int, default=5, help="训练期最少有效月")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    log.info("加载NAV数据...")
    nav_data = load_source_identified_nav_data(args.min_nav)
    log.info("  有效基金: %d", len(nav_data))
    if len(nav_data) < args.min_funds:
        log.error("基金数不足，退出")
        return

    nav_wide = build_resolved_nav_wide(nav_data)
    all_months = month_ends_with_forward(nav_wide, args.min_nav, args.forward)
    log.info("  全部可用月截面: %d (%s ~ %s)", len(all_months),
             str(all_months[0])[:10], str(all_months[-1])[:10])

    t0 = time.time()
    log.info("构建 NAV/Composite/Custom 面板...")
    nav_panels, sources = build_nav_panels(nav_data, all_months, args.min_series)

    tsf_snapshots = load_tsfresh_snapshots(all_months)
    log.info("  tsfresh as-of 快照: %d 个月", len(tsf_snapshots))
    tsf_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}
    for dt, snapshot in tsf_snapshots.items():
        for feat in snapshot.columns:
            row = snapshot[feat].dropna()
            if len(row) < args.min_funds:
                continue
            tsf_panels.setdefault(feat, {})[dt] = {str(c): float(v) for c, v in row.items()}
    log.info("  tsfresh 面板特征: %d", len(tsf_panels))

    log.info("计算逐月原始IC + walk-forward OOS...")
    results: dict[str, dict[str, object]] = {}
    for fname, panels in nav_panels.items():
        raw = monthly_raw_ic(panels, nav_wide, args.forward, args.min_funds)
        oos = walkforward_oos(raw, args.train, args.min_train_obs)
        if oos:
            oos["source"] = sources[fname]
            results[fname] = oos
    for fname, panels in tsf_panels.items():
        raw = monthly_raw_ic(panels, nav_wide, args.forward, args.min_funds)
        oos = walkforward_oos(raw, args.train, args.min_train_obs)
        if oos:
            oos["source"] = "tsfresh"
            results[fname] = oos
    log.info("  OOS结果: %d 因子, 耗时 %.1f 分钟", len(results), (time.time() - t0) / 60)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_file = OUT_DIR / f"factor_oos_ic_{pd.Timestamp.now().strftime('%Y-%m-%d')}.json"
    payload = {
        "mined_at": pd.Timestamp.now().isoformat(),
        "method": "walkforward_oos_ic",
        "train_months": args.train,
        "forward_days": args.forward,
        "min_funds": args.min_funds,
        "funds_tested": len(nav_data),
        "n_factors": len(results),
        "results": dict(sorted(results.items(), key=lambda x: abs(x[1]["wf_oos_ic"]), reverse=True)),
    }
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("结果保存: %s", out_file)

    print(f"\n{'='*110}")
    print(f"  Walk-Forward OOS IC -- {len(results)} 因子 (train={args.train}月, forward={args.forward}d)")
    print(f"{'='*110}")
    for i, (name, info) in enumerate(list(payload["results"].items())[:20], 1):
        print(f"  {i:>2d}. {name:<55s} {info.get('source','?'):>9s} "
              f"OOS_IC={info['wf_oos_ic']:>+.4f} ICIR={info['wf_oos_icir']:>+.3f} "
              f"decay={info['wf_oos_decay']:+.3f} N={info['oos_n_periods']:>3d} "
              f"({info['oos_first_month']}~{info['oos_last_month']})")


if __name__ == "__main__":
    main()
