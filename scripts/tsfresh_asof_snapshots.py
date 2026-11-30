"""tsfresh 按月 as-of 特征快照 + 无前视截面IC。

背景
----
旧 tsfresh_features.csv 是全历史静态截面（2026-07-01 一次性生成），用它做任意
历史月份 IC 都会把"未来数据"写进当月特征（前视）。本脚本改为逐月末生成
as-of 快照：每个截面日 T 只用截至 T 的 NAV 序列提取特征，再与 T->T+forward
前瞻收益做截面 Spearman IC，全程无未来函数。

方法学
- 基金池：与 ic_all_sources/ic_alphalens_all 一致（core.factor_utils.load_nav_data
  + 来源身份/缺口 fail-closed 预筛，198 只，单一 unit_nav_unadjusted_research_only basis）。
- 输入序列：由选定 NAV 序列计算的日收益（pct_change*100），不用 CSV 原始列。
- 窗口：滚动 window 个交易日（默认 504），序列不足时用全部可用（>=252 才参与）。
- 特征：tsfresh EfficientFCParameters（禁用 matrix_profile/query_similarity_count），
  n_jobs=1（Windows 兼容），每期分块提取。
- IC：逐特征逐月截面 Spearman（>=min_funds 只有效基金），聚合
  mean_ic/icir/positive_pct；要求 >=min_months 个有效月份才输出。
- 输出：data/factor/tsfresh/asof/tsfresh_features_<月末>.csv（快照）；
  data/factor/tsfresh/tsfresh_ic_asof_<运行日>.json（IC，兼容 _register_factors 合并）。

用法：
    python scripts/tsfresh_asof_snapshots.py                # 全量（18 个月）
    python scripts/tsfresh_asof_snapshots.py --months 3     # 快速冒烟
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
from core.factor_utils import load_source_identified_nav_data

log = logging.getLogger("tsfresh_asof")

SNAPSHOT_DIR = DATA_DIR / "factor" / "tsfresh" / "asof"
IC_OUT_DIR = DATA_DIR / "factor" / "tsfresh"


def build_resolved_nav_wide(nav_data: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """宽表：每只基金用其选定的 NAV 列（与 ic_all_sources 同 basis）。"""
    frames = {}
    for code, df in nav_data.items():
        attrs = df.attrs if isinstance(df.attrs, dict) else {}
        selected = dict(attrs.get("return_nav_selection") or {})
        col = str(selected.get("selected_column") or "nav")
        if col not in df.columns:
            col = "nav"
        frames[code] = df.set_index("date")[col]
    return pd.DataFrame(frames).sort_index()


def monthly_dates_with_forward(
    nav_wide: pd.DataFrame,
    min_nav: int,
    forward_days: int,
    max_months: int,
) -> list[pd.Timestamp]:
    """月末截面日列表：只保留 T+forward 仍在 NAV 范围内的月份（无未来函数前提）。"""
    dates = nav_wide.index
    monthly: list[pd.Timestamp] = []
    for period in dates.to_period("M").unique():
        mask = dates.to_period("M") == period
        monthly.append(dates[mask][-1])
    start = dates[min(min_nav, len(dates) - 1)]
    monthly = [d for d in monthly if d >= start]
    if max_months > 0:
        monthly = monthly[-max_months:]
    usable = []
    for dt in monthly:
        pos = dates.searchsorted(dt)
        if pos + forward_days < len(dates):
            usable.append(dt)
    return usable


def extract_tsfresh_features(
    nav_data: dict[str, pd.DataFrame],
    dt: pd.Timestamp,
    window: int,
    min_series: int,
    chunk_size: int = 50,
) -> pd.DataFrame:
    """对截面日 dt 之前的序列提取 tsfresh 特征（只用 <= dt 的数据）。"""
    from tsfresh import extract_features
    from tsfresh.feature_extraction import EfficientFCParameters

    settings = EfficientFCParameters()
    for slow_key in ["matrix_profile", "query_similarity_count"]:
        settings.pop(slow_key, None)

    rows: list[pd.DataFrame] = []
    codes: list[str] = []
    for code, df in nav_data.items():
        attrs = df.attrs if isinstance(df.attrs, dict) else {}
        selected = dict(attrs.get("return_nav_selection") or {})
        col = str(selected.get("selected_column") or "nav")
        if col not in df.columns:
            col = "nav"
        series = df.set_index("date")[col]
        visible = series[series.index <= dt]
        if len(visible) < min_series:
            continue
        rets = visible.pct_change(fill_method=None).dropna() * 100.0
        if len(rets) < min_series:
            continue
        rets = rets.iloc[-window:]
        codes.append(code)
        rows.append(pd.DataFrame({
            "id": code,
            "time": np.arange(len(rets)),
            "value": rets.to_numpy(dtype=float),
        }))

    if not rows:
        return pd.DataFrame()
    long_df = pd.concat(rows, ignore_index=True)

    chunks: list[pd.DataFrame] = []
    for i in range(0, len(codes), chunk_size):
        chunk_codes = codes[i:i + chunk_size]
        chunk_df = long_df[long_df["id"].isin(chunk_codes)]
        try:
            feat = extract_features(
                chunk_df,
                column_id="id",
                column_sort="time",
                default_fc_parameters=settings,
                disable_progressbar=True,
                n_jobs=1,
            )
            chunks.append(feat)
        except Exception as exc:
            log.warning("  chunk %d 失败: %s", i // chunk_size + 1, exc)

    if not chunks:
        return pd.DataFrame()
    result = pd.concat(chunks)
    result = result.dropna(axis=1, how="all")
    nunique = result.nunique()
    const_cols = nunique[nunique <= 1].index.tolist()
    if const_cols:
        result = result.drop(columns=const_cols)
    return result


def compute_asof_ic(
    snapshots: dict[pd.Timestamp, pd.DataFrame],
    nav_wide: pd.DataFrame,
    forward_days: int,
    min_funds: int,
    min_months: int,
) -> dict[str, dict[str, object]]:
    """逐特征逐月截面 Spearman IC（向量化，月末对齐 + 前瞻 forward 交易日）。

    与 core.ic_engine 的观测语义一致（截面日 T 的因子值 vs T 之后第 forward
    个有效 NAV 观察的收益）；732 特征规模下用向量化实现（引擎逐代码
    _nav_forward_pair 在 2.46M 次调用下慢到小时级，此处语义等价）。
    """
    from scipy.stats import spearmanr

    fwd = nav_wide.shift(-forward_days) / nav_wide - 1.0
    feature_ics: dict[str, list[float]] = {}

    for dt, snapshot in sorted(snapshots.items()):
        if dt not in nav_wide.index or dt not in fwd.index:
            continue
        cur = nav_wide.loc[dt]
        fwd_row = fwd.loc[dt]
        for feat in snapshot.columns:
            vals = snapshot[feat].dropna()
            if len(vals) < min_funds:
                continue
            common = vals.index.intersection(cur.index)
            common = common[(cur[common] > 0) & fwd_row[common].notna()]
            if len(common) < min_funds:
                continue
            ic, _ = spearmanr(vals[common].to_numpy(dtype=float),
                              fwd_row[common].to_numpy(dtype=float))
            if not np.isfinite(ic):
                continue
            feature_ics.setdefault(feat, []).append(float(ic))

    results: dict[str, dict[str, object]] = {}
    for feat, ics in feature_ics.items():
        if len(ics) < min_months:
            continue
        arr = np.asarray(ics, dtype=float)
        mean_ic = float(arr.mean())
        std_ic = float(arr.std()) if len(arr) > 1 else 1.0
        parts = feat.split("__")
        func_name = parts[0]
        param_str = "__".join(parts[1:])
        computation = f"tsfresh.asof({func_name}" + (f", {param_str})" if param_str else ")")
        results[feat] = {
            "spearman_ic": round(mean_ic, 6),
            "spearman_icir": round(mean_ic / std_ic, 4) if std_ic > 1e-10 else 0.0,
            "spearman_pos_pct": round(float((arr > 0).mean()), 4),
            "n_periods": len(ics),
            "source": "tsfresh",
            "computation": computation,
            "direction": "+" if mean_ic >= 0 else "-",
        }
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="tsfresh 按月 as-of 快照 + 无前视 IC")
    parser.add_argument("--months", type=int, default=18, help="最多月截面数（从最近算起）")
    parser.add_argument("--window", type=int, default=504, help="滚动窗口（交易日）")
    parser.add_argument("--forward", type=int, default=20, help="前瞻天数")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--min-series", type=int, default=252, help="截面日最少序列长度")
    parser.add_argument("--min-funds", type=int, default=30, help="单月最少有效基金")
    parser.add_argument("--min-months", type=int, default=5, help="最少有效月份")
    parser.add_argument("--chunk-size", type=int, default=50)
    parser.add_argument("--reuse-snapshots", action="store_true",
                        help="已存在快照文件时直接加载，跳过重新提取")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    log.info("加载NAV数据...")
    nav_data = load_source_identified_nav_data(args.min_nav)
    log.info("  有效基金: %d", len(nav_data))
    if len(nav_data) < args.min_funds:
        log.error("基金数不足，退出")
        return

    nav_wide = build_resolved_nav_wide(nav_data)
    monthly = monthly_dates_with_forward(nav_wide, args.min_nav, args.forward, args.months)
    log.info("  日期范围: %s ~ %s, 可用月截面: %d",
             nav_wide.index[0].date(), nav_wide.index[-1].date(), len(monthly))
    if not monthly:
        log.error("无可用月截面，退出")
        return

    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    snapshots: dict[pd.Timestamp, pd.DataFrame] = {}
    t0 = time.time()
    for i, dt in enumerate(monthly, 1):
        out = SNAPSHOT_DIR / f"tsfresh_features_{dt.strftime('%Y-%m-%d')}.csv"
        if args.reuse_snapshots and out.exists():
            feat = pd.read_csv(out, index_col=0)
            feat.index = feat.index.astype(str).str.zfill(6)
            log.info("  复用 %d/%d %s (%d 基金 x %d 特征)",
                     i, len(monthly), str(dt)[:10], len(feat), feat.shape[1])
        else:
            log.info("提取特征 %d/%d %s ...", i, len(monthly), str(dt)[:10])
            feat = extract_tsfresh_features(
                nav_data, dt, args.window, args.min_series, args.chunk_size,
            )
            if feat.empty:
                log.warning("  %s 无有效特征", str(dt)[:10])
                continue
            feat.index.name = "fund_code"
            feat.to_csv(out, encoding="utf-8")
            log.info("  %s: %d 基金 x %d 特征 -> %s",
                     str(dt)[:10], len(feat), feat.shape[1], out.name)
        snapshots[dt] = feat
    log.info("快照完成，耗时 %.1f 分钟", (time.time() - t0) / 60)

    log.info("计算 as-of 截面IC (forward=%d)...", args.forward)
    results = compute_asof_ic(snapshots, nav_wide, args.forward, args.min_funds, args.min_months)
    log.info("  IC结果: %d 个特征 (>=%d 月)", len(results), args.min_months)

    out_file = IC_OUT_DIR / f"tsfresh_ic_asof_{pd.Timestamp.now().strftime('%Y-%m-%d')}.json"
    payload = {
        "mined_at": pd.Timestamp.now().isoformat(),
        "method": "monthly_asof_rolling_window",
        "window_days": args.window,
        "forward_days": args.forward,
        "min_funds": args.min_funds,
        "min_months": args.min_months,
        "funds_tested": len(nav_data),
        "n_months": len(monthly),
        "n_features": len(results),
        "results": dict(sorted(results.items(), key=lambda x: abs(x[1]["spearman_ic"]), reverse=True)),
    }
    out_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("结果保存: %s", out_file)

    print(f"\n{'='*100}")
    print(f"  tsfresh as-of IC -- {len(results)} features (window={args.window}d, forward={args.forward}d)")
    print(f"{'='*100}")
    for i, (name, info) in enumerate(list(payload["results"].items())[:25], 1):
        print(f"  {i:>2d}. {name:<60s} IC={info['spearman_ic']:>+.4f} "
              f"ICIR={info['spearman_icir']:>+.3f} pos={info['spearman_pos_pct']:.2f} "
              f"N={info['n_periods']:>2d}")


if __name__ == "__main__":
    main()
