"""遗传算法因子组合：从IC结果中选出低相关因子子集，用GA优化权重，最大化组合ICIR。

快速版：用per-period IC向量做fitness评估（O(factors×periods)而非O(samples)）。

口径（2026-08 起）：
- 候选因子 = IC 文件实算记录 + 注册表（registered_factors.json）合并，仅保留
  GA/GP 可计算家族（nav/custom/tsfresh；市场级时序因子与无求值实现的
  composite/static 不参与截面框架）。
- 评估池默认 approved（来源身份池，与 IC 文件同口径），--pool all 可退回旧逻辑。
- forward 为 T+0 月末口径：因子 t 收盘确定（只用 <=t 的 NAV），收益
  nav[t+20]/nav[t]-1，与回测框架月度口径一致；不含未来信息。

用法：
    python scripts/ga_factor_combine.py
    python scripts/ga_factor_combine.py --top-n 15 --pop 100 --gen 50
    python scripts/ga_factor_combine.py --pool all --top-n 30
"""

from __future__ import annotations

import argparse
import json
import logging
import random
import sys
from datetime import date as _date
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.ic_engine import IC_METHODS, compute_cross_section_ic_multi
from core.factor_utils import FACTOR_DIRECTION, NAV_DIR, compute_nav_factors

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("ga_combine")

TSFRESH_CSV = DATA_DIR / "factor" / "tsfresh" / "tsfresh_features.csv"
REGISTRY_JSON = DATA_DIR / "factor" / "registered_factors.json"


def tsfresh_columns(path: Path | None = None) -> frozenset[str]:
    """tsfresh 特征列名集合（注册表 tsfresh 因子名与 CSV 列名一致，多数无 tsf_ 前缀）。"""
    csv = Path(path) if path is not None else TSFRESH_CSV
    if not csv.exists():
        return frozenset()
    cols = pd.read_csv(csv, index_col=0, nrows=1).columns
    return frozenset(str(c) for c in cols)


# ── 数据加载 ────────────────────────────────────────────────────────────────


def load_viable_factors(
    ic_file: Path, min_n: int = 20, min_abs_ic: float = 0.01, top_n: int = 0,
    source_filter: str = "",
    factor_subset: list[str] | None = None,
) -> list[dict]:
    data = json.loads(ic_file.read_text("utf-8"))
    subset_set = set(factor_subset) if factor_subset else None
    viable = []
    for name, r in data["results"].items():
        if subset_set and name not in subset_set:
            continue
        if r.get("n_periods", 0) < min_n:
            continue
        if abs(r.get("spearman_ic", 0)) < min_abs_ic:
            continue
        if source_filter and r.get("source", "") != source_filter:
            continue
        viable.append({
            "name": name,
            "direction": 1 if r.get("direction", "+") == "+" else -1,
            "spearman_ic": r["spearman_ic"],
            "spearman_icir": r.get("spearman_icir", 0),
            "n_periods": r["n_periods"],
            "source": r.get("source", "?"),
        })
    viable.sort(key=lambda x: abs(x["spearman_ic"]), reverse=True)
    if top_n > 0:
        viable = viable[:top_n]
    return viable


def load_ga_candidates(
    ic_file: Path,
    registry_path: Path | None = None,
    min_n: int = 20,
    min_abs_ic: float = 0.01,
    top_n: int = 15,
    source_filter: str = "",
    factor_subset: list[str] | None = None,
) -> list[dict]:
    """IC 文件 + 注册表合并候选因子（注册表驱动，覆盖 tsfresh/composite 等）。

    IC 文件实算记录优先；注册表补齐不在 IC 文件内的因子（按 mean_ic/
    wf_oos_ic 作排序键）。仅保留 GA/GP 可计算家族（nav/custom/tsfresh；
    市场级时序因子与无求值实现的 composite/static 不在截面框架内）。
    排序后取 top_n。
    """
    tsf_cols = tsfresh_columns()

    def computable(name: str, source: str) -> bool:
        if name in tsf_cols or name.startswith("tsf_"):
            return True
        if "." in name:
            return False
        return source in ("nav", "custom", "tsfresh") or source == "?"

    by_name = {
        f["name"]: f
        for f in load_viable_factors(
            ic_file, min_n=min_n, min_abs_ic=min_abs_ic, top_n=0,
            source_filter=source_filter, factor_subset=factor_subset,
        )
        if computable(f["name"], f["source"])
    }
    reg_path = Path(registry_path) if registry_path is not None else REGISTRY_JSON
    if reg_path.exists():
        reg = json.loads(reg_path.read_text("utf-8")).get("factors", {})
        subset_set = set(factor_subset) if factor_subset else None
        for name, r in reg.items():
            if subset_set and name not in subset_set:
                continue
            if name in by_name:
                continue
            if r.get("lifecycle") not in (None, "active", "candidate"):
                continue
            src = r.get("source", "?")
            # GP candidates must pass the separate human-review promotion
            # step before they can seed another research combination.
            if src == "gp":
                if r.get("research_approved") is not True:
                    continue
            elif not computable(name, src):
                continue
            if source_filter and src != source_filter:
                continue
            ic_val = r.get("mean_ic") or r.get("wf_oos_ic") or 0.0
            if abs(ic_val) < min_abs_ic:
                continue
            # 注册表项已有完整样本期 IC（mean_ic 基于数百个月计算），
            # 不再用 oos_months（OOS 验证窗口，如 tsfresh=5）当样本数门槛。
            by_name[name] = {
                "name": name,
                "direction": 1 if str(r.get("direction", "+")) in ("+", "1") else -1,
                "spearman_ic": float(ic_val),
                "spearman_icir": float(r.get("icir") or 0),
                "n_periods": int(r.get("oos_months") or r.get("n_periods") or 0),
                "source": src,
                "via_registry": True,
            }
    candidates = sorted(by_name.values(), key=lambda x: abs(x["spearman_ic"]), reverse=True)
    if top_n > 0:
        candidates = candidates[:top_n]
    return candidates


def load_nav_data(
    min_len: int = 252,
    max_funds: int = 200,
    pool: str = "approved",
) -> dict[str, pd.DataFrame]:
    """加载 NAV 数据。

    pool="approved"：来源身份池（与 IC 文件同口径，198 只；统一到
    return_nav_selection 选定的 NAV 列，避免与 IC 评估 basis 不一致）。
    pool="all"：旧逻辑，取历史最长的前 max_funds 只。
    """
    if pool == "approved":
        from core.factor_utils import load_source_identified_nav_data

        data = load_source_identified_nav_data(min_len)
        out: dict[str, pd.DataFrame] = {}
        for code, df in data.items():
            df = df.copy()
            sel = dict(df.attrs.get("return_nav_selection") or {})
            col = str(sel.get("selected_column") or "nav")
            if col not in df.columns:
                col = "nav"
            if col != "nav" and col in df.columns:
                df["nav"] = df[col]
            out[code] = df
        if max_funds > 0 and len(out) > max_funds:
            codes = sorted(out)[:max_funds]
            out = {c: out[c] for c in codes}
        return out

    # Pre-scan: count lines without parsing CSV, then only load the best max_funds
    candidates: list[tuple[str, int, Path]] = []
    for f in NAV_DIR.glob("*.csv"):
        n_lines = sum(1 for _ in open(f, encoding="utf-8", errors="replace")) - 1  # minus header
        if n_lines >= min_len:
            candidates.append((f.stem, n_lines, f))
    # Sort by length descending, keep top max_funds
    candidates.sort(key=lambda x: x[1], reverse=True)
    candidates = candidates[:max_funds]
    data = {}
    for code, _n, f in candidates:
        df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
        data[code] = df
    return data


# ── 快速因子计算（预计算dr/dd，避免每月重复O(n)操作）──


def _fast_nav_factors(
    nav: np.ndarray,
    dr: np.ndarray,
    dd: np.ndarray,
    peak: np.ndarray,
    n: int,
) -> dict[str, float]:
    """compute_nav_factors 的快速版本，接受预计算的 dr/dd。

    结果与 compute_nav_factors 完全一致，只是跳过了 O(n) 的 diff/accumulate。
    """
    if n < 60:
        return {}

    years = n / 252
    ann_ret = (nav[-1] / nav[0]) ** (1 / max(years, 0.1)) - 1
    ann_vol = float(np.std(dr, ddof=1) * np.sqrt(252))
    sharpe = (ann_ret - 0.02) / ann_vol if ann_vol > 0 else 0

    max_dd = float(np.min(dd))
    calmar = ann_ret / abs(max_dd) if abs(max_dd) > 1e-8 else 0

    ds = dr[dr < 0]
    ds_std = float(np.std(ds, ddof=1) * np.sqrt(252)) if len(ds) > 10 else ann_vol
    sortino = (ann_ret - 0.02) / ds_std if ds_std > 0 else 0

    mom_1m = float(nav[-1] / nav[-20] - 1) if n >= 20 else 0.0
    mom_3m = float(nav[-1] / nav[-60] - 1) if n >= 60 else 0.0
    mom_6m = float(nav[-1] / nav[-120] - 1) if n >= 120 else 0.0
    mom_12m = float(nav[-1] / nav[-252] - 1) if n >= 252 else 0.0
    mom_weighted = 0.5 * mom_12m + 0.3 * mom_6m + 0.2 * mom_3m if n >= 252 else mom_3m
    vol_adj_mom = mom_6m / ann_vol if ann_vol > 0 else 0.0

    in_dd = dd < -0.01
    pain = 0.0
    if in_dd.any():
        pain = float(np.mean(np.abs(dd[in_dd])) * np.sum(in_dd) / max(years, 0.5))

    # recovery_speed
    recovery_speeds: list[float] = []
    i = 0
    while i < n:
        if dd[i] >= -0.03:
            i += 1
            continue
        trough_idx = i
        trough_val = dd[i]
        peak_val = peak[trough_idx]
        while i < n and dd[i] < -0.03:
            if dd[i] < trough_val:
                trough_val = dd[i]
                trough_idx = i
            i += 1
        for j in range(trough_idx, n):
            if nav[j] >= peak_val:
                recovery_speeds.append(abs(trough_val) / max(j - trough_idx, 1))
                break
    recovery_speed = float(np.mean(recovery_speeds)) if recovery_speeds else 0.0

    # dd_frequency
    dd_count = 0
    i = 0
    while i < n:
        if dd[i] >= -0.05:
            i += 1
            continue
        dd_count += 1
        while i < n and dd[i] < -0.05:
            i += 1
    dd_frequency = dd_count / max(years, 0.5)

    ulcer = float(np.sqrt(np.mean(dd ** 2)))

    monthly_ret = np.array([nav[min(i + 20, n - 1)] / nav[i] - 1 for i in range(0, n - 20, 20)])
    streak = 0
    max_streak = 0
    for r in monthly_ret:
        if r > 0:
            streak += 1
            max_streak = max(max_streak, streak)
        else:
            streak = 0

    pos_streak = 0
    total_streak = 0
    for r in dr:
        if r > 0:
            pos_streak += 1
        total_streak += 1
    consistency = float(pos_streak / total_streak) if total_streak > 0 else 0.0

    skew = float(np.mean(((dr - np.mean(dr)) / max(np.std(dr), 1e-8)) ** 3))

    gains = dr[dr > 0]
    losses = dr[dr < 0]
    omega = float(np.sum(gains) / abs(np.sum(losses))) if len(losses) > 0 and abs(np.sum(losses)) > 1e-8 else 1.0

    p95 = np.percentile(dr, 95)
    p5 = abs(np.percentile(dr, 5))
    tail_ratio = float(p95 / p5) if p5 > 1e-8 else 1.0

    hit_rate = float(np.mean(dr > 0))

    max_dd_dur = 0
    cur_dur = 0
    for d in dd:
        if d < -0.01:
            cur_dur += 1
            max_dd_dur = max(max_dd_dur, cur_dur)
        else:
            cur_dur = 0

    autocorr = float(np.corrcoef(dr[:-1], dr[1:])[0, 1]) if len(dr) > 60 else 0.0

    def _hurst(rs_data: np.ndarray) -> float:
        if len(rs_data) < 100:
            return 0.5
        lags = [10, 20, 50, 100]
        rs_vals: list[tuple[float, float]] = []
        for lag in lags:
            if lag >= len(rs_data):
                continue
            chunks = [rs_data[i:i + lag] for i in range(0, len(rs_data) - lag, lag)]
            rs_list: list[float] = []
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
        return float(np.polyfit(x, y, 1)[0])

    hurst_val = _hurst(dr)

    rolling_calmar = 0.0
    if n >= 504:
        r2 = (nav[-1] / nav[-504]) ** (252 / 504) - 1
        p2 = np.maximum.accumulate(nav[-504:])
        dd2 = (nav[-504:] - p2) / np.clip(p2, 1e-10, None)
        mdd2 = float(np.min(dd2))
        rolling_calmar = r2 / abs(mdd2) if abs(mdd2) > 1e-8 else 0.0

    avg_monthly_ret = float(np.mean(monthly_ret)) if len(monthly_ret) > 0 else 0.0
    positive_month_pct = float(np.mean(monthly_ret > 0)) if len(monthly_ret) > 0 else 0.5
    downside_vol_ratio = float(ds_std / ann_vol) if ann_vol > 0 else 0.0
    gain_loss_ratio = float(np.mean(gains) / np.mean(np.abs(losses))) if len(losses) > 0 else 10.0

    return {
        "sharpe": sharpe, "sortino": sortino, "calmar": calmar,
        "max_dd": max_dd, "volatility": ann_vol, "ann_ret": ann_ret,
        "mom_1m": mom_1m, "mom_3m": mom_3m, "mom_6m": mom_6m, "mom_12m": mom_12m,
        "mom_weighted": mom_weighted, "vol_adj_mom": vol_adj_mom,
        "pain_index": pain, "recovery_speed": recovery_speed,
        "dd_frequency": dd_frequency, "ulcer_index": ulcer,
        "max_streak": max_streak, "consistency": consistency,
        "skewness": skew, "omega_ratio": omega, "tail_ratio": tail_ratio,
        "hit_rate": hit_rate, "max_dd_duration": max_dd_dur,
        "return_autocorr": autocorr, "hurst": hurst_val,
        "rolling_calmar_2y": rolling_calmar,
        "avg_monthly_ret": avg_monthly_ret, "positive_month_pct": positive_month_pct,
        "downside_vol_ratio": downside_vol_ratio, "gain_loss_ratio": gain_loss_ratio,
    }


def _batch_nav_factors(
    nav: np.ndarray,
    dr: np.ndarray,
    dd: np.ndarray,
    peak: np.ndarray,
    month_ends: np.ndarray,
    needed: set[str] | None = None,
) -> dict[int, dict[str, float]]:
    """Compute NAV factors for all month-end indices in one pass.

    Only computes factors listed in *needed* (default: all).
    Vectorized factors are always cheap; loop-based factors are skipped
    when not needed.

    Args:
        nav: full daily nav array
        dr: daily returns, len = len(nav) - 1
        dd: daily drawdown, len = len(nav)
        peak: running peak, len = len(nav)
        month_ends: indices into nav for each month-end
        needed: factor names to compute (None = all)

    Returns:
        {month_end_idx: {factor_name: value}}
    """
    ALL_FACTORS: set[str] = {
        "sharpe", "sortino", "calmar", "max_dd", "volatility", "ann_ret",
        "mom_1m", "mom_3m", "mom_6m", "mom_12m", "mom_weighted", "vol_adj_mom",
        "pain_index", "recovery_speed", "dd_frequency", "ulcer_index",
        "max_streak", "consistency", "skewness", "omega_ratio", "tail_ratio",
        "hit_rate", "max_dd_duration", "return_autocorr", "hurst",
        "rolling_calmar_2y", "avg_monthly_ret", "positive_month_pct",
        "downside_vol_ratio", "gain_loss_ratio",
    }
    want = needed if needed is not None else ALL_FACTORS
    if len(month_ends) == 0:
        return {}

    M = len(month_ends)
    nav_end = nav[month_ends]
    n_arr = month_ends.astype(float) + 1

    def _nav_at(offset: int) -> np.ndarray:
        """nav[month_ends - offset], clamped to valid range."""
        return nav[np.clip(month_ends - offset, 0, len(nav) - 1)]

    # ── Momentum ── (vectorized, always fast)
    # _fast_nav_factors uses nav[-k] on slice len n+1 → offset = k-1
    with np.errstate(divide="ignore", invalid="ignore"):
        mom_1m = np.where(month_ends >= 20, nav_end / _nav_at(19) - 1, 0.0)
        mom_3m = np.where(month_ends >= 60, nav_end / _nav_at(59) - 1, 0.0)
        mom_6m = np.where(month_ends >= 120, nav_end / _nav_at(119) - 1, 0.0)
        mom_12m = np.where(month_ends >= 252, nav_end / _nav_at(251) - 1, 0.0)
        mom_weighted = np.where(month_ends >= 252, 0.5 * mom_12m + 0.3 * mom_6m + 0.2 * mom_3m, mom_3m)

    # ── Annualized return ── (vectorized)
    years_arr = n_arr / 252
    with np.errstate(divide="ignore", invalid="ignore"):
        ann_ret = np.where(
            n_arr >= 60,
            np.power(nav_end / np.clip(nav[0], 1e-10, None), 1.0 / np.maximum(years_arr, 0.1)) - 1,
            0.0,
        )

    # ── Cumulative return stats (prefix sums, vectorized) ──
    cum_dr = np.cumsum(dr)
    cum_dr2 = np.cumsum(dr ** 2)
    cum_pos = np.cumsum((dr > 0).astype(float))
    dr_ends = np.clip(month_ends - 1, 0, len(dr) - 1)
    n_dr = dr_ends + 1

    with np.errstate(divide="ignore", invalid="ignore"):
        sum_r = cum_dr[dr_ends]
        sum_r2 = cum_dr2[dr_ends]
        var_r = (sum_r2 - sum_r ** 2 / n_dr) / np.maximum(n_dr - 1, 1)
        ann_vol = np.sqrt(np.maximum(var_r, 0)) * np.sqrt(252)

    sharpe = np.where(ann_vol > 0, (ann_ret - 0.02) / ann_vol, 0.0)
    max_dd = np.minimum.accumulate(dd)[month_ends]

    with np.errstate(divide="ignore", invalid="ignore"):
        calmar = np.where(np.abs(max_dd) > 1e-8, ann_ret / np.abs(max_dd), 0.0)

    vol_adj_mom = np.where(ann_vol > 0, mom_6m / ann_vol, 0.0)
    hit_rate = cum_pos[dr_ends] / np.maximum(n_dr, 1)

    # ── Skewness (vectorized via cumulative moments) ──
    cum_dr3 = np.cumsum(dr ** 3)
    with np.errstate(divide="ignore", invalid="ignore"):
        mean_r = cum_dr[dr_ends] / np.maximum(n_dr, 1)
        e_x2 = cum_dr2[dr_ends] / np.maximum(n_dr, 1)
        e_x3 = cum_dr3[dr_ends] / np.maximum(n_dr, 1)
        m3 = e_x3 - 3 * mean_r * e_x2 + 2 * mean_r ** 3
        std_r = np.sqrt(np.maximum(var_r, 1e-16))
        skew = m3 / np.maximum(std_r ** 3, 1e-16)

    # ── Omega ratio (vectorized) ──
    cum_gains = np.cumsum(np.where(dr > 0, dr, 0.0))
    cum_losses = np.cumsum(np.where(dr < 0, np.abs(dr), 0.0))
    with np.errstate(divide="ignore", invalid="ignore"):
        omega = np.where(cum_losses[dr_ends] > 1e-8, cum_gains[dr_ends] / cum_losses[dr_ends], 1.0)

    # ── Gain/loss ratio (vectorized) ──
    cum_abs_losses = np.cumsum(np.where(dr < 0, np.abs(dr), 0.0))
    cum_neg_count = np.cumsum((dr < 0).astype(float))
    with np.errstate(divide="ignore", invalid="ignore"):
        mean_gains = cum_gains[dr_ends] / np.maximum(cum_pos[dr_ends], 1)
        mean_losses = cum_abs_losses[dr_ends] / np.maximum(cum_neg_count[dr_ends], 1)
        gain_loss_ratio = np.where(mean_losses > 1e-8, mean_gains / mean_losses, 10.0)

    # ── Downside volatility + sortino (per-month filter, only if needed) ──
    ds_std = np.zeros(M)
    if want & {"sortino", "downside_vol_ratio"}:
        for i, me in enumerate(month_ends):
            neg = dr[:me][dr[:me] < 0]
            ds_std[i] = float(np.std(neg, ddof=1) * np.sqrt(252)) if len(neg) > 10 else ann_vol[i]
    with np.errstate(divide="ignore", invalid="ignore"):
        sortino = np.where(ds_std > 0, (ann_ret - 0.02) / ds_std, 0.0)
    downside_vol_ratio = np.where(ann_vol > 0, ds_std / ann_vol, 0.0)

    # ── Loop-based factors (skip entirely if not needed) ──
    _ZERO = np.zeros(M)
    _ONE = np.full(M, 1.0)
    _HALF = np.full(M, 0.5)

    tail_ratio = _ONE.copy()
    max_dd_dur = _ZERO.copy()
    pain_index = _ZERO.copy()
    recovery_speed = _ZERO.copy()
    dd_frequency = _ZERO.copy()
    ulcer = _ZERO.copy()
    avg_monthly_ret = _ZERO.copy()
    positive_month_pct = _HALF.copy()
    max_streak_arr = _ZERO.copy()
    hurst_val = _HALF.copy()
    return_autocorr = _ZERO.copy()
    rolling_calmar = _ZERO.copy()

    # Only enter the per-month loop if at least one loop-based factor is wanted
    _LOOP_FACTORS = {
        "tail_ratio", "max_dd_duration", "pain_index", "recovery_speed",
        "dd_frequency", "ulcer_index", "avg_monthly_ret", "positive_month_pct",
        "max_streak", "hurst", "return_autocorr", "rolling_calmar_2y",
    }
    loop_needed = want & _LOOP_FACTORS
    if loop_needed:
        for i, me in enumerate(month_ends):
            if me < 60:
                continue
            dr_win = dr[:me]
            dd_win = dd[:me]

            if "tail_ratio" in want and me > 60:
                window = dr_win[-252:] if len(dr_win) > 252 else dr_win
                if len(window) > 20:
                    p95 = np.percentile(window, 95)
                    p5 = abs(np.percentile(window, 5))
                    tail_ratio[i] = p95 / p5 if p5 > 1e-8 else 1.0

            if "max_dd_duration" in want:
                cur = best = 0
                for v in dd_win:
                    if v < -0.01:
                        cur += 1
                        best = max(best, cur)
                    else:
                        cur = 0
                max_dd_dur[i] = best

            if "pain_index" in want:
                in_dd = dd_win[dd_win < -0.01]
                if len(in_dd) > 0:
                    pain_index[i] = float(np.mean(np.abs(in_dd)) * len(in_dd) / max(me / 252, 0.5))

            if "recovery_speed" in want:
                peak_win = peak[:me]
                nav_win = nav[:me]
                speeds: list[float] = []
                j = 0
                while j < len(dd_win):
                    if dd_win[j] >= -0.03:
                        j += 1
                        continue
                    ti = j
                    tv = dd_win[j]
                    pv = peak_win[ti]
                    while j < len(dd_win) and dd_win[j] < -0.03:
                        if dd_win[j] < tv:
                            tv = dd_win[j]
                            ti = j
                        j += 1
                    for k in range(ti, len(dd_win)):
                        if nav_win[k] >= pv:
                            speeds.append(abs(tv) / max(k - ti, 1))
                            break
                recovery_speed[i] = float(np.mean(speeds)) if speeds else 0.0

            if "dd_frequency" in want:
                cnt = j = 0
                while j < len(dd_win):
                    if dd_win[j] >= -0.05:
                        j += 1
                        continue
                    cnt += 1
                    while j < len(dd_win) and dd_win[j] < -0.05:
                        j += 1
                dd_frequency[i] = cnt / max(me / 252, 0.5)

            if "ulcer_index" in want:
                ulcer[i] = float(np.sqrt(np.mean(dd_win ** 2)))

            if want & {"avg_monthly_ret", "positive_month_pct", "max_streak"}:
                nav_win = nav[:me]
                mret = np.array([nav_win[min(j + 20, len(nav_win) - 1)] / nav_win[j] - 1
                                 for j in range(0, len(nav_win) - 20, 20)])
                if len(mret) > 0:
                    avg_monthly_ret[i] = float(np.mean(mret))
                    positive_month_pct[i] = float(np.mean(mret > 0))
                    streak = best_s = 0
                    for r in mret:
                        if r > 0:
                            streak += 1
                            best_s = max(best_s, streak)
                        else:
                            streak = 0
                    max_streak_arr[i] = best_s

            if "hurst" in want:
                window = dr[max(0, me - 252):me]
                if len(window) >= 100:
                    rs_vals: list[tuple[float, float]] = []
                    for lag in (10, 20, 50, 100):
                        if lag >= len(window):
                            continue
                        chunks = [window[j:j + lag] for j in range(0, len(window) - lag, lag)]
                        rs_list: list[float] = []
                        for chunk in chunks:
                            dev = np.cumsum(chunk - np.mean(chunk))
                            S = np.std(chunk, ddof=1)
                            if S > 1e-8:
                                rs_list.append((np.max(dev) - np.min(dev)) / S)
                        if rs_list:
                            rs_vals.append((np.log(lag), np.log(np.mean(rs_list))))
                    if len(rs_vals) >= 2:
                        x, y = zip(*rs_vals)
                        hurst_val[i] = float(np.polyfit(x, y, 1)[0])

            if "return_autocorr" in want:
                if len(dr_win) > 60:
                    return_autocorr[i] = float(np.corrcoef(dr_win[:-1], dr_win[1:])[0, 1])

            if "rolling_calmar_2y" in want and me >= 504:
                r2 = (nav[me] / nav[me - 504]) ** (252 / 504) - 1
                p2 = np.maximum.accumulate(nav[me - 504:me])
                dd2 = (nav[me - 504:me] - p2) / np.clip(p2, 1e-10, None)
                mdd2 = float(np.min(dd2))
                rolling_calmar[i] = r2 / abs(mdd2) if abs(mdd2) > 1e-8 else 0.0

    # ── Assemble ──
    result: dict[int, dict[str, float]] = {}
    for i in range(M):
        result[int(month_ends[i])] = {
            "sharpe": float(sharpe[i]),
            "sortino": float(sortino[i]),
            "calmar": float(calmar[i]),
            "max_dd": float(max_dd[i]),
            "volatility": float(ann_vol[i]),
            "ann_ret": float(ann_ret[i]),
            "mom_1m": float(mom_1m[i]),
            "mom_3m": float(mom_3m[i]),
            "mom_6m": float(mom_6m[i]),
            "mom_12m": float(mom_12m[i]),
            "mom_weighted": float(mom_weighted[i]),
            "vol_adj_mom": float(vol_adj_mom[i]),
            "pain_index": float(pain_index[i]),
            "recovery_speed": float(recovery_speed[i]),
            "dd_frequency": float(dd_frequency[i]),
            "ulcer_index": float(ulcer[i]),
            "max_streak": float(max_streak_arr[i]),
            "consistency": float(hit_rate[i]),
            "skewness": float(skew[i]),
            "omega_ratio": float(omega[i]),
            "tail_ratio": float(tail_ratio[i]),
            "hit_rate": float(hit_rate[i]),
            "max_dd_duration": float(max_dd_dur[i]),
            "return_autocorr": float(return_autocorr[i]),
            "hurst": float(hurst_val[i]),
            "rolling_calmar_2y": float(rolling_calmar[i]),
            "avg_monthly_ret": float(avg_monthly_ret[i]),
            "positive_month_pct": float(positive_month_pct[i]),
            "downside_vol_ratio": float(downside_vol_ratio[i]),
            "gain_loss_ratio": float(gain_loss_ratio[i]),
        }
    return result

    # Downside vol ratio
    downside_vol_ratio = np.where(ann_vol > 0, ds_std / ann_vol, 0.0)

    # Gain/loss ratio (mean of positive returns / mean of |negative returns|)
    cum_abs_losses = np.cumsum(np.where(dr < 0, np.abs(dr), 0.0))
    cum_neg_count = np.cumsum((dr < 0).astype(float))
    with np.errstate(divide="ignore", invalid="ignore"):
        mean_gains = cum_gains[dr_ends] / np.maximum(cum_pos[dr_ends], 1)
        mean_losses = cum_abs_losses[dr_ends] / np.maximum(cum_neg_count[dr_ends], 1)
        gain_loss_ratio = np.where(mean_losses > 1e-8, mean_gains / mean_losses, 10.0)

    # Rolling calmar 2y
    rolling_calmar = np.zeros(M)
    for i, me in enumerate(month_ends):
        if me >= 504:
            r2 = (nav[me] / nav[me - 504]) ** (252 / 504) - 1
            p2 = np.maximum.accumulate(nav[me - 504:me])
            dd2 = (nav[me - 504:me] - p2) / np.clip(p2, 1e-10, None)
            mdd2 = float(np.min(dd2))
            rolling_calmar[i] = r2 / abs(mdd2) if abs(mdd2) > 1e-8 else 0.0

    # Hurst exponent (R/S method, per month-end)
    hurst_val = np.full(M, 0.5)
    for i, me in enumerate(month_ends):
        window = dr[max(0, me - 252):me]
        if len(window) >= 100:
            lags = [10, 20, 50, 100]
            rs_vals = []
            for lag in lags:
                if lag >= len(window):
                    continue
                chunks = [window[j:j + lag] for j in range(0, len(window) - lag, lag)]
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
            if len(rs_vals) >= 2:
                x, y = zip(*rs_vals)
                hurst_val[i] = float(np.polyfit(x, y, 1)[0])

    # Autocorrelation (full history, match _fast_nav_factors)
    return_autocorr = np.zeros(M)
    for i, me in enumerate(month_ends):
        window = dr[:me]
        if len(window) > 60:
            return_autocorr[i] = float(np.corrcoef(window[:-1], window[1:])[0, 1])

    # ── Assemble result dict ──
    result: dict[int, dict[str, float]] = {}
    for i in range(M):
        result[int(month_ends[i])] = {
            "sharpe": float(sharpe[i]),
            "sortino": float(sortino[i]),
            "calmar": float(calmar[i]),
            "max_dd": float(max_dd[i]),
            "volatility": float(ann_vol[i]),
            "ann_ret": float(ann_ret[i]),
            "mom_1m": float(mom_1m[i]),
            "mom_3m": float(mom_3m[i]),
            "mom_6m": float(mom_6m[i]),
            "mom_12m": float(mom_12m[i]),
            "mom_weighted": float(mom_weighted[i]),
            "vol_adj_mom": float(vol_adj_mom[i]),
            "pain_index": float(pain_index[i]),
            "recovery_speed": float(recovery_speed[i]),
            "dd_frequency": float(dd_frequency[i]),
            "ulcer_index": float(ulcer[i]),
            "max_streak": float(max_streak_arr[i]),
            "consistency": float(consistency[i]),
            "skewness": float(skew[i]),
            "omega_ratio": float(omega[i]),
            "tail_ratio": float(tail_ratio[i]),
            "hit_rate": float(hit_rate[i]),
            "max_dd_duration": float(max_dd_dur[i]),
            "return_autocorr": float(return_autocorr[i]),
            "hurst": float(hurst_val[i]),
            "rolling_calmar_2y": float(rolling_calmar[i]),
            "avg_monthly_ret": float(avg_monthly_ret[i]),
            "positive_month_pct": float(positive_month_pct[i]),
            "downside_vol_ratio": float(downside_vol_ratio[i]),
            "gain_loss_ratio": float(gain_loss_ratio[i]),
        }
    return result


# ── IC向量计算 ──────────────────────────────────────────────────────────────


def compute_factor_ic_vectors(
    factor_names: list[str],
    nav_data: dict[str, pd.DataFrame],
    monthly_dates: list[pd.Timestamp],
    nav_wide: pd.DataFrame,
    forward_days: int = 20,
    stream: bool = False,
    directions: dict[str, int] | None = None,
) -> tuple[dict[str, list[float]], list[pd.Timestamp]]:
    """计算每个因子的per-period IC向量。

    directions：调用方提供的方向（注册表方向优先）；缺失时回退
    FACTOR_DIRECTION / tsfresh_registry 快照。

    Returns:
        {factor_name: [ic_1, ic_2, ...]}, [date_1, date_2, ...]
    """
    ic_vectors: dict[str, list[float]] = {f: [] for f in factor_names}
    valid_dates: list[pd.Timestamp] = []

    # NAV因子名集合
    nav_factor_set = set()
    for fname in factor_names:
        if not fname.startswith("tsf_") and "." not in fname:
            nav_factor_set.add(fname)

    # tsfresh因子（注册表因子名 = CSV 列名，多数无 tsf_ 前缀）
    _tsf_cols = tsfresh_columns()
    tsfresh_set = {f for f in factor_names if f in _tsf_cols or f.startswith("tsf_")}
    tsf_data: dict[str, dict[str, float]] = {}
    tsf_directions: dict[str, int] = {}
    tsf_reg_file = DATA_DIR / "factor" / "tsfresh" / "tsfresh_registry.json"
    if tsfresh_set:
        tsfresh_csv = DATA_DIR / "factor" / "tsfresh" / "tsfresh_features.csv"
        if tsfresh_csv.exists():
            tsf_df = pd.read_csv(tsfresh_csv, index_col=0)
            tsf_df.index = tsf_df.index.astype(str).str.zfill(6)
            for col in tsfresh_set:
                if col in tsf_df.columns:
                    tsf_data[col] = tsf_df[col].dropna().to_dict()
        if tsf_reg_file.exists():
            tsf_reg = json.loads(tsf_reg_file.read_text("utf-8"))
            for fname, finfo in tsf_reg.get("factors", {}).items():
                tsf_directions[fname] = finfo.get("direction", 1)

    direction_map = {
        f: (directions or {}).get(f, FACTOR_DIRECTION.get(f, 1))
        for f in factor_names
    }
    if tsfresh_set and tsf_reg_file.exists():
        for f in tsfresh_set:
            direction_map[f] = tsf_directions.get(f, 1)

    from scripts.custom_factors import CUSTOM_FACTORS
    custom_factor_set = {f for f in nav_factor_set if f in CUSTOM_FACTORS}
    _custom_funcs = {name: func for name, (func, _dir) in CUSTOM_FACTORS.items() if name in custom_factor_set}
    pure_nav_set = nav_factor_set - custom_factor_set

    # ── 预计算：每基金一次，按月切片 ──
    log.info("  [1/2] Precompute factors: %d funds x %d months", len(nav_data), len(monthly_dates))
    fund_factor_cache: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}

    # Try loading from factor_panel_cache first (avoids recomputing NAV factors)
    _panel_cache_hit = False
    try:
        from core.factor_cache import get_cache
        _pc = get_cache()
        if _pc._data is not None and len(_pc._factors) > 0 and not _pc.is_stale():
            pc_factors = set(_pc.list_factors())
            nav_factor_set_arr = set(nav_factor_set)
            if nav_factor_set_arr.issubset(pc_factors):
                log.info("  factor_cache HIT: using cached factors for %d NAV factors", len(nav_factor_set_arr))
                date_strs = [str(dt) for dt in monthly_dates]
                extracted = _pc.extract_fund_factor(list(nav_data.keys()), date_strs, sorted(nav_factor_set_arr))
                fund_factor_cache.update(extracted)
                _panel_cache_hit = True
    except Exception as e:
        log.debug("  factor_cache unavailable: %s", e)
    for fi, (code, df) in enumerate(nav_data.items()):
        if _panel_cache_hit and code in fund_factor_cache and not custom_factor_set:
            continue  # already loaded from cache, no custom factors needed
        if code not in fund_factor_cache:
            fund_factor_cache[code] = {}
        dates_arr = df["date"].values.astype("datetime64[ns]")
        nav_arr_full = df["nav"].values.astype(float)
        n_total = len(nav_arr_full)
        if n_total < 60:
            continue

        # precompute O(n) arrays once per fund
        dr_full = np.diff(nav_arr_full) / np.clip(nav_arr_full[:-1], 1e-10, None)
        peak_full = np.maximum.accumulate(nav_arr_full)
        dd_full = (nav_arr_full - peak_full) / np.clip(peak_full, 1e-10, None)

        # batch: compute all factors for all month-ends in one call
        month_indices = np.array([
            int(np.searchsorted(dates_arr, np.datetime64(dt, "ns"), side="right")) - 1
            for dt in monthly_dates
        ])
        valid_mask = month_indices >= 59
        valid_indices = month_indices[valid_mask]
        fund_valid_dates = [d for d, v in zip(monthly_dates, valid_mask) if v]

        batch: dict[int, dict[str, float]] = {}
        if pure_nav_set and not _panel_cache_hit and len(valid_indices) > 0:
            batch = _batch_nav_factors(
                nav_arr_full, dr_full, dd_full, peak_full, valid_indices,
                needed=pure_nav_set,
            )

        for dt, vi in zip(fund_valid_dates, valid_indices):
            vals: dict[str, float] = {}
            if pure_nav_set and int(vi) in batch:
                for fname in pure_nav_set:
                    if fname in batch[int(vi)]:
                        vals[fname] = batch[int(vi)][fname]
            if custom_factor_set:
                # ponytail: numpy slice instead of DataFrame copy (GP already does this)
                vi_int = int(vi)
                nav_slice = nav_arr_full[:vi_int + 1]
                if len(nav_slice) >= 60:
                    for fname in custom_factor_set:
                        func = _custom_funcs.get(fname)
                        if func is None:
                            continue
                        try:
                            val = func(nav_slice)
                            if np.isfinite(val):
                                vals[fname] = float(val)
                        except Exception:
                            pass
            if vals:
                fund_factor_cache[code][dt] = vals
        if (fi + 1) % 50 == 0 or fi + 1 == len(nav_data):
            log.info("    funds: %d/%d", fi + 1, len(nav_data))

    # tsfresh截面（静态值）
    tsf_panel: dict[str, dict[str, float]] = {}
    for fname in tsfresh_set:
        if fname in tsf_data:
            tsf_panel[fname] = tsf_data[fname]

    # ── 逐月计算截面IC (spearman only, GA不用其他方法) ──
    log.info("  [2/2] Compute IC vectors: %d factors x %d months", len(factor_names), len(monthly_dates))

    # 预算 forward return，避免每月重复查 nav_wide
    fwd_returns: dict[pd.Timestamp, dict[str, float]] = {}
    nav_dates = nav_wide.index
    for dt in monthly_dates:
        if dt not in nav_wide.index:
            continue
        future_dates = nav_dates[nav_dates > dt]
        if len(future_dates) < forward_days:
            continue
        fwd_dt = future_dates[forward_days - 1]
        cur = nav_wide.loc[dt]
        fwd = nav_wide.loc[fwd_dt]
        ret = {}
        for c in nav_wide.columns:
            cv, fv = cur[c], fwd[c]
            if pd.notna(cv) and pd.notna(fv) and cv > 0:
                ret[c] = fv / cv - 1
        if len(ret) >= 30:
            fwd_returns[dt] = ret

    for di, dt in enumerate(monthly_dates):
        if dt not in fwd_returns:
            for fname in factor_names:
                ic_vectors[fname].append(0.0)
            continue

        rets_map = fwd_returns[dt]

        # 从缓存构建截面
        nav_panel: dict[str, dict[str, float]] = {}
        for code in fund_factor_cache:
            fvals = fund_factor_cache[code].get(dt)
            if not fvals:
                continue
            for fname, val in fvals.items():
                nav_panel.setdefault(fname, {})[code] = val

        has_valid = False
        for fname in factor_names:
            if fname in nav_panel:
                panel = nav_panel[fname]
            elif fname in tsf_panel:
                panel = tsf_panel[fname]
            else:
                ic_vectors[fname].append(0.0)
                continue

            direction = direction_map.get(fname, 1)

            # 只算 spearman，跳过 kendall/pearson/ols/mi
            common_codes = [c for c in panel if c in rets_map and panel[c] == panel[c]]
            if len(common_codes) < 30:
                ic_vectors[fname].append(0.0)
                continue
            vals = np.array([panel[c] for c in common_codes])
            rets = np.array([rets_map[c] for c in common_codes])
            if np.std(vals) < 1e-10 or np.std(rets) < 1e-10:
                ic_vectors[fname].append(0.0)
                continue
            sp_ic, _ = spearmanr(vals, rets)
            if np.isnan(sp_ic):
                ic_vectors[fname].append(0.0)
            else:
                ic_vectors[fname].append(float(sp_ic) * direction)
                has_valid = True

        if has_valid:
            valid_dates.append(dt)

        if (di + 1) % 6 == 0 or di + 1 == len(monthly_dates):
            log.info("  IC progress: %d/%d months", di + 1, len(monthly_dates))
            if stream:
                print(json.dumps({
                    "type": "ga_ic",
                    "month": di + 1,
                    "total_months": len(monthly_dates),
                    "factors": len(factor_names),
                    "factor_names": factor_names[:10],
                    "date": str(dt.date()) if hasattr(dt, 'date') else str(dt),
                }), flush=True)

    return ic_vectors, valid_dates


# ── GA核心 ──────────────────────────────────────────────────────────────────


def _eval_pop(pop: np.ndarray, ic_matrix: np.ndarray,
              corr_vals: np.ndarray, penalty_corr: float) -> np.ndarray:
    """向量化评估整个种群。pop: (pop_size, n_factors), ic_matrix: (n_periods, n_factors)"""
    w = np.abs(pop)
    w_sum = w.sum(axis=1, keepdims=True)
    w_sum = np.clip(w_sum, 1e-10, None)
    w = w / w_sum  # (pop_size, n_factors)

    # combined IC: (pop_size, n_periods)
    combined = w @ ic_matrix.T
    mean_ic = combined.mean(axis=1)
    std_ic = combined.std(axis=1)
    std_ic = np.clip(std_ic, 1e-10, None)
    icir = mean_ic / std_ic

    # 稀疏惩罚
    n_active = (w > 0.05).sum(axis=1).astype(float)
    sparsity = 0.05 * np.maximum(0, 6 - n_active)

    # 相关性惩罚 — 向量化: (pop>0.05) @ corr_vals @ (pop>0.05).T 的对角线
    if corr_vals.size > 0:
        active = (w > 0.05).astype(float)              # (pop_size, n_factors)
        # 每行的惩罚 = active[i] @ corr_vals @ active[i].T
        # 用 einsum 一步算完
        corr_penalty = np.einsum('ij,jk,ik->i', active, corr_vals, active) * penalty_corr
    else:
        corr_penalty = np.zeros(len(pop))

    fitnesses = icir + sparsity - corr_penalty
    return np.where(np.isfinite(fitnesses), fitnesses, -1.0)


def run_ga(
    ic_matrix: np.ndarray,
    n_factors: int,
    factor_names: list[str] | None = None,
    corr_matrix: np.ndarray | None = None,
    pop_size: int = 100,
    n_generations: int = 50,
    mutation_rate: float = 0.15,
    elite_ratio: float = 0.1,
    verbose: bool = True,
    stream: bool = True,
    seed: int | None = None,
) -> tuple[np.ndarray, float]:
    n_elite = max(1, int(pop_size * elite_ratio))

    # precompute upper-triangle abs(corr) — keep 2D for indexing
    if corr_matrix is not None:
        corr_vals = np.triu(np.abs(corr_matrix), k=1)
    else:
        corr_vals = np.array([])

    rng = np.random.default_rng(seed)

    # 初始化种群 (pop_size, n_factors)
    pop = rng.dirichlet(np.ones(n_factors), size=pop_size)
    fitnesses = _eval_pop(pop, ic_matrix, corr_vals, 0.3)

    best_idx = int(np.argmax(fitnesses))
    best_ever = pop[best_idx].copy()
    best_fitness = float(fitnesses[best_idx])

    for gen in range(n_generations):
        sorted_idx = np.argsort(fitnesses)[::-1]
        elite = pop[sorted_idx[:n_elite]].copy()

        # tournament-3 选择
        need = pop_size - n_elite
        t1 = rng.integers(0, pop_size, size=(need, 3))
        t2 = rng.integers(0, pop_size, size=(need, 3))
        p1_idx = t1[np.arange(need), fitnesses[t1].argmax(axis=1)]
        p2_idx = t2[np.arange(need), fitnesses[t2].argmax(axis=1)]

        # BLX-α 交叉
        alpha = rng.random(need)
        children = alpha[:, None] * pop[p1_idx] + (1 - alpha[:, None]) * pop[p2_idx]

        # 变异
        mut_mask = rng.random(children.shape) < mutation_rate
        children += mut_mask * rng.normal(0, 0.2, children.shape)
        np.clip(children, 0, None, out=children)

        pop = np.vstack([elite, children])
        fitnesses = _eval_pop(pop, ic_matrix, corr_vals, 0.3)

        gen_best_idx = int(np.argmax(fitnesses))
        if fitnesses[gen_best_idx] > best_fitness:
            best_fitness = float(fitnesses[gen_best_idx])
            best_ever = pop[gen_best_idx].copy()

        if verbose:
            log.info("  Gen %02d/%d  best=%.4f  avg=%.4f",
                     gen + 1, n_generations, best_fitness, float(np.mean(fitnesses)))

        if stream:
            w = np.abs(best_ever)
            w_sum = w.sum()
            w = w / w_sum if w_sum > 1e-10 else w
            top_weights = {}
            if factor_names:
                for i in range(len(w)):
                    if w[i] > 0.03:
                        top_weights[factor_names[i]] = round(float(w[i]), 4)
            print(json.dumps({
                "type": "ga_gen",
                "gen": gen + 1,
                "total_gen": n_generations,
                "best_fitness": round(float(best_fitness), 6),
                "avg_fitness": round(float(np.mean(fitnesses)), 6),
                "top_weights": top_weights,
            }), flush=True)

    return best_ever, best_fitness


# ── Walk-forward验证 ────────────────────────────────────────────────────────


def _window_corr(ic_matrix: np.ndarray, train_slice: slice) -> np.ndarray:
    """train 窗口内因子 IC 相关性矩阵（NaN 清零），避免测试期信息进入惩罚项。"""
    corr = np.corrcoef(ic_matrix[train_slice].T)
    return np.nan_to_num(corr, 0.0)


def walk_forward_ga(
    ic_vectors: dict[str, list[float]],
    dates: list[pd.Timestamp],
    factor_names: list[str],
    train_months: int = 24,
    test_months: int = 6,
    pop_size: int = 80,
    n_generations: int = 40,
    stream: bool = False,
) -> dict:
    n_periods = len(dates)
    n_factors = len(factor_names)

    ic_matrix = np.zeros((n_periods, n_factors))
    for j, fname in enumerate(factor_names):
        ics = ic_vectors[fname]
        for i in range(min(len(ics), n_periods)):
            ic_matrix[i, j] = ics[i]

    oos_ics: list[float] = []
    oos_details: list[dict] = []
    all_weights: list[np.ndarray] = []

    # 计算总窗口数
    total_windows = max(1, (n_periods - train_months - test_months + 1) // test_months)
    window_idx = 0

    for start_idx in range(0, n_periods - train_months - test_months + 1, test_months):
        train_slice = slice(start_idx, start_idx + train_months)
        test_slice = slice(start_idx + train_months, start_idx + train_months + test_months)

        ic_train = ic_matrix[train_slice]
        ic_test = ic_matrix[test_slice]
        test_dates = dates[test_slice]

        if len(ic_test) < 3:
            continue

        window_idx += 1
        log.info("  Window %d/%d  train=%s~%s  test=%s~%s",
                 window_idx, total_windows,
                 dates[start_idx].date(), dates[start_idx + train_months - 1].date(),
                 test_dates[0].date(), test_dates[-1].date())

        weights, fit = run_ga(
            ic_train, n_factors, factor_names=factor_names,
            corr_matrix=_window_corr(ic_matrix, train_slice),
            pop_size=pop_size, n_generations=n_generations,
            verbose=False, stream=False,
        )
        all_weights.append(weights)

        w = np.abs(weights)
        w = w / w.sum() if w.sum() > 1e-10 else w
        combined_test = ic_test @ w
        oos_so_far = oos_ics + combined_test.tolist()

        oos_ics.extend(combined_test.tolist())
        oos_details.append({
            "train_start": str(dates[start_idx].date()),
            "train_end": str(dates[start_idx + train_months - 1].date()),
            "test_start": str(test_dates[0].date()),
            "test_end": str(test_dates[-1].date()),
            "oos_ic": float(np.mean(combined_test)),
            "n_test_periods": len(combined_test),
            "fitness": fit,
        })

        if stream:
            top_w = {factor_names[i]: round(float(w[i]), 4) for i in range(n_factors) if w[i] > 0.05}
            print(json.dumps({
                "type": "ga_window",
                "window": window_idx,
                "total_windows": total_windows,
                "test_start": str(test_dates[0].date()),
                "test_end": str(test_dates[-1].date()),
                "oos_ic": round(float(np.mean(combined_test)), 6),
                "cumulative_ic": round(float(np.mean(oos_so_far)), 6),
                "fitness": round(float(fit), 4),
                "top_weights": top_w,
            }), flush=True)

    if not oos_ics:
        return {"error": "no OOS data"}

    arr = np.array(oos_ics)
    avg_weights = np.mean(all_weights, axis=0) if all_weights else np.zeros(n_factors)
    w = np.abs(avg_weights)
    w = w / w.sum() if w.sum() > 1e-10 else w

    selected = [(factor_names[i], float(w[i])) for i in range(n_factors) if w[i] > 0.05]
    selected.sort(key=lambda x: x[1], reverse=True)

    return {
        "oos_ic_mean": float(arr.mean()),
        "oos_ic_std": float(arr.std()),
        "oos_icir": float(arr.mean() / arr.std()) if arr.std() > 1e-10 else 0.0,
        "oos_positive_pct": float((arr > 0).mean()),
        "n_oos_periods": len(oos_ics),
        "n_windows": len(oos_details),
        "selected_factors": selected,
        "avg_weights": {factor_names[i]: float(w[i]) for i in range(n_factors) if w[i] > 0.01},
        "window_details": oos_details,
    }


# ── 主函数 ───────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="GA因子组合（快速版）")
    parser.add_argument("--ic-file", type=str, default="")
    parser.add_argument("--min-n", type=int, default=20)
    parser.add_argument("--min-abs-ic", type=float, default=0.02)
    parser.add_argument("--top-n", type=int, default=15)
    parser.add_argument("--source", type=str, default="", help="只用指定来源的因子 (nav/tsfresh)")
    parser.add_argument("--factors", type=str, default="", help="逗号分隔的因子子集（显式指定，忽略top-n/source筛选）")
    parser.add_argument("--pop", type=int, default=80)
    parser.add_argument("--gen", type=int, default=40)
    parser.add_argument("--train-months", type=int, default=24)
    parser.add_argument("--test-months", type=int, default=6)
    parser.add_argument("--stream", action="store_true", help="流式输出JSON事件（前端实时图表用）")
    parser.add_argument("--forward", type=int, default=20)
    parser.add_argument("--min-nav", type=int, default=252)
    parser.add_argument("--max-funds", type=int, default=200)
    parser.add_argument("--pool", type=str, default="approved",
                        choices=["approved", "all"],
                        help="评估池：approved=来源身份池（与 IC 文件同口径，默认）；all=历史最长 top-N")
    parser.add_argument("--registry", type=str, default="",
                        help="注册表 JSON（默认 data/factor/registered_factors.json；传空禁用）")
    args = parser.parse_args()

    # 找IC文件
    ic_file = Path(args.ic_file) if args.ic_file else None
    if not ic_file:
        ic_dir = DATA_DIR / "factor" / "ic"
        candidates = sorted(ic_dir.glob("ic_all_sources_*.json"), reverse=True)
        if not candidates:
            log.error("No IC result files found")
            return
        ic_file = candidates[0]
    log.info("IC file: %s", ic_file.name)

    # load viable factors（IC 文件 + 注册表合并）
    factor_subset = [f.strip() for f in args.factors.split(",") if f.strip()] if args.factors else None
    registry_path = Path(args.registry) if args.registry else None
    viable = load_ga_candidates(
        ic_file, registry_path=registry_path,
        min_n=args.min_n, min_abs_ic=args.min_abs_ic, top_n=args.top_n,
        source_filter=args.source, factor_subset=factor_subset,
    )
    if not viable:
        log.error("No viable factors")
        return
    factor_names = [f["name"] for f in viable]
    log.info("Viable factors: %d", len(factor_names))
    for i, f in enumerate(factor_names):
        log.info("  %2d. %s", i + 1, f)

    # load NAV
    log.info("Loading NAV data (pool=%s)...", args.pool)
    nav_data = load_nav_data(args.min_nav, args.max_funds, pool=args.pool)
    frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()
    log.info("  Funds: %d", len(nav_data))

    # monthly cross-sections
    dates = nav_wide.index
    monthly = dates.to_period("M").unique()
    monthly_dates = []
    for period in monthly:
        mask = dates.to_period("M") == period
        if mask.any():
            monthly_dates.append(dates[mask][-1])
    start = nav_wide.index[min(args.min_nav, len(nav_wide) - 1)]
    monthly_dates = [d for d in monthly_dates if d >= start]
    log.info("  Months: %d  (%s ~ %s)", len(monthly_dates),
             monthly_dates[0].date(), monthly_dates[-1].date())

    # compute IC vectors
    log.info("Computing per-period IC vectors...")
    ic_vectors, valid_dates = compute_factor_ic_vectors(
        factor_names, nav_data, monthly_dates, nav_wide, args.forward,
        stream=args.stream,
        directions={f["name"]: f["direction"] for f in viable},
    )
    log.info("  Valid dates: %d", len(valid_dates))

    # filter zero-IC factors
    valid_factors = [f for f in factor_names if any(v != 0 for v in ic_vectors[f])]
    if len(valid_factors) < 1:
        log.error("No valid factors (all zero IC)")
        if args.stream:
            print(json.dumps({"type": "ga_result", "error": "No valid factors"}))
        return
    factor_names = valid_factors
    log.info("  Valid factors: %d", len(factor_names))

    # GA walk-forward
    log.info("GA walk-forward  pop=%d  gen=%d  train=%dm  test=%dm",
             args.pop, args.gen, args.train_months, args.test_months)
    result = walk_forward_ga(
        ic_vectors, monthly_dates, factor_names,
        train_months=args.train_months, test_months=args.test_months,
        pop_size=args.pop, n_generations=args.gen,
        stream=args.stream,
    )

    if "error" in result:
        log.error("GA failed: %s", result["error"])
        if args.stream:
            print(json.dumps({"type": "error", "msg": result["error"]}), flush=True)
        return

    # results
    log.info("=" * 50)
    log.info("RESULT  OOS IC: %+.4f +/- %.4f", result["oos_ic_mean"], result["oos_ic_std"])
    log.info("RESULT  OOS ICIR: %+.2f", result["oos_icir"])
    log.info("RESULT  OOS >0: %.0f%%", result["oos_positive_pct"] * 100)
    log.info("RESULT  Windows: %d", result["n_windows"])
    log.info("-" * 50)
    log.info("Selected factors:")
    for fname, weight in result["selected_factors"]:
        ic_info = next((f for f in viable if f["name"] == fname), None)
        ic_str = f"IC={ic_info['spearman_ic']:+.4f}" if ic_info else ""
        log.info("  %-40s  w=%5.1f%%  %s", fname, weight * 100, ic_str)
    log.info("=" * 50)

    # 最终结果JSON事件
    if args.stream:
        print(json.dumps({
            "type": "ga_result",
            "oos_ic": round(result["oos_ic_mean"], 6),
            "oos_icir": round(result["oos_icir"], 4),
            "oos_positive_pct": round(result["oos_positive_pct"], 4),
            "n_windows": result["n_windows"],
            "selected_factors": result["selected_factors"],
            "avg_weights": result["avg_weights"],
        }), flush=True)

    # 保存
    out_dir = DATA_DIR / "factor" / "ic"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"ga_combine_{_date.today()}.json"
    out_data = {
        "date": str(_date.today()),
        "params": {
            "pop": args.pop, "gen": args.gen,
            "train_months": args.train_months, "test_months": args.test_months,
            "forward": args.forward, "min_n": args.min_n, "top_n": args.top_n,
            "source_filter": args.source,
            "pool": args.pool,
            "registry": str(registry_path) if registry_path else None,
            "factor_subset": factor_subset,
        },
        "result": {k: v for k, v in result.items() if k != "window_details"},
        "window_details": result.get("window_details", []),
    }
    out_file.write_text(json.dumps(out_data, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("Saved: %s", out_file)


if __name__ == "__main__":
    main()
