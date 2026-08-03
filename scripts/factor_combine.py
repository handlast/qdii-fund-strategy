"""因子组合：把多个弱因子合成一个强信号。

三种组合方式：
1. 等权组合 — 简单平均
2. IC加权 — 用历史IC做权重（IC越大权重越大）
3. ICIR加权 — 用ICIR做权重（稳定性优先）

用法:
    python scripts/factor_combine.py
"""

from __future__ import annotations

import csv
import json
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.ic_engine import compute_ic

from core.config import DATA_DIR
from core.schemas import CombineOutput, FactorEvalResult

sys.stdout.reconfigure(encoding="utf-8")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

# ── 路径 ──────────────────────────────────────────────────────────────────

FACTOR_DIRS: dict[str, Path] = {
    "policy": DATA_DIR / "factor" / "daily",
    "heat": DATA_DIR / "factor" / "daily" / "report_heat",
    "momentum": DATA_DIR / "factor" / "daily" / "report_momentum",
    "market": DATA_DIR / "factor" / "daily" / "market",
}
NAV_DIR = DATA_DIR / "historical" / "nav"
IC_FILE = DATA_DIR / "factor" / "ic" / "ic_results.json"
OUT_DIR = DATA_DIR / "factor" / "ic"

SKIP_FIELDS = frozenset({"date", "top_sectors", "active_sectors"})


def load_factors() -> pd.DataFrame:
    """加载所有因子DataFrame(index=date, columns=因子名)。"""
    frames: list[pd.DataFrame] = []
    for source, d in FACTOR_DIRS.items():
        rows: list[dict[str, object]] = []
        for f in sorted(d.glob("*.json")):
            if f.name == "dynamic_pool.json":
                continue
            try:
                data = json.loads(f.read_text("utf-8"))
            except json.JSONDecodeError:
                continue
            dt = data.get("date", "")
            if not dt:
                continue
            row: dict[str, object] = {"date": dt}
            for k, v in data.items():
                if k in SKIP_FIELDS:
                    continue
                if isinstance(v, (int, float)):
                    row[f"{source}.{k}"] = v
            rows.append(row)
        if rows:
            frames.append(pd.DataFrame(rows).set_index("date"))
    if not frames:
        return pd.DataFrame()
    combined = pd.concat(frames, axis=1)
    combined.index = pd.to_datetime(combined.index)
    return combined


def load_fund_returns() -> pd.DataFrame:
    """加载基金日收益率。"""
    all_data: dict[str, dict[str, float]] = {}
    for f in NAV_DIR.glob("*.csv"):
        code = f.stem
        try:
            with open(f, "r", encoding="utf-8") as fh:
                reader = csv.DictReader(fh)
                for row in reader:
                    dt = row.get("date", "")
                    ret_str = row.get("daily_return_pct", "0")
                    try:
                        ret = float(ret_str)
                    except ValueError:
                        continue
                    if dt:
                        all_data.setdefault(dt, {})[code] = ret
        except Exception:
            continue
    df = pd.DataFrame(all_data).T
    df.index = pd.to_datetime(df.index)
    return df.sort_index()


def monthly_ics(
    dates: pd.DatetimeIndex,
    factors: list[float],
    returns: list[float],
) -> list[float]:
    """按月计算Spearman IC。"""
    monthly: list[float] = []
    months = dates.to_period("M").unique()
    for month in months:
        mask = dates.to_period("M") == month
        mf = [f for f, m in zip(factors, mask) if m]
        mr = [r for r, m in zip(returns, mask) if m]
        if len(mf) < 10:
            continue
        corr = compute_ic(mf, mr)
        if np.isfinite(corr):
            monthly.append(corr)
    return monthly


def evaluate_factor(
    dates: pd.DatetimeIndex,
    factors: list[float],
    returns: list[float],
) -> FactorEvalResult:
    """评估因子IC/ICIR。"""
    ics = monthly_ics(dates, factors, returns)
    if not ics:
        return FactorEvalResult(mean_ic=0.0, icir=0.0, months=0)
    mean_ic = float(np.mean(ics))
    ic_std = float(np.std(ics, ddof=1)) if len(ics) > 1 else 1.0
    icir = mean_ic / ic_std if ic_std > 0 else 0.0
    return FactorEvalResult(
        mean_ic=round(mean_ic, 6),
        icir=round(icir, 4),
        months=len(ics),
    )


def normalize_factor(vals: list[float]) -> list[float]:
    """Z-score标准化。"""
    arr = np.array(vals, dtype=float)
    std = np.std(arr)
    if std < 1e-10:
        return [0.0] * len(vals)
    mean = np.mean(arr)
    return list((arr - mean) / std)


def build_combo(
    norm_factors: dict[str, list[float]],
    weights: dict[str, float],
    n_days: int,
) -> list[float]:
    """加权组合因子。"""
    combo = [0.0] * n_days
    total_w = 0.0
    for col, w in weights.items():
        if col not in norm_factors:
            continue
        for i in range(n_days):
            combo[i] += w * norm_factors[col][i]
        total_w += w
    if total_w > 0:
        combo = [v / total_w for v in combo]
    return combo


def run_combine() -> None:
    """因子组合测试。"""
    log.info("因子组合测试")
    log.info("=" * 70)

    log.info("加载因子...")
    factors_df = load_factors()
    if factors_df.empty:
        log.error("无因子数据")
        return
    log.info("  因子: %d个, %d天", factors_df.shape[1], factors_df.shape[0])

    log.info("加载基金收益率...")
    returns_df = load_fund_returns()
    if returns_df.empty:
        log.error("无收益率数据")
        return
    log.info("  基金: %d只", returns_df.shape[1])

    common = factors_df.index.intersection(returns_df.index)
    factors_df = factors_df.loc[common]
    returns_df = returns_df.loc[common]
    forward_returns = returns_df.shift(-1)
    market_ret = forward_returns.mean(axis=1)

    valid_cols: list[str] = [
        col for col in factors_df.columns
        if factors_df[col].dropna().shape[0] >= 30
    ]
    factors_df = factors_df[valid_cols]
    log.info("  有效因子: %d个", len(valid_cols))

    ts_factors: dict[str, list[float]] = {}
    ts_returns: list[float] = []
    ts_dates: list[pd.Timestamp] = []

    for dt in factors_df.index:
        if dt not in market_ret.index:
            continue
        mr = market_ret[dt]
        if np.isnan(mr):
            continue
        ts_dates.append(dt)
        ts_returns.append(mr)
        for col in factors_df.columns:
            val = factors_df.loc[dt, col]
            ts_factors.setdefault(col, []).append(val if not np.isnan(val) else 0.0)

    ts_idx = pd.DatetimeIndex(ts_dates)
    n_days = len(ts_dates)
    log.info("  共同日期: %d天", n_days)

    # ── 单因子IC ──
    log.info("\n%s", "=" * 70)
    log.info("单因子IC:")
    log.info("%-45s %8s %8s %5s", "因子", "IC", "ICIR", "信号")
    log.info("-" * 70)

    single_results: dict[str, FactorEvalResult] = {}
    for col in factors_df.columns:
        r = evaluate_factor(ts_idx, ts_factors[col], ts_returns)
        single_results[col] = r
        sig = "***" if abs(r["mean_ic"]) > 0.03 else "**" if abs(r["mean_ic"]) > 0.02 else "*" if abs(r["mean_ic"]) > 0.01 else ""
        log.info("%-45s %+8.4f %+8.4f %5s", col, r["mean_ic"], r["icir"], sig)

    # ── 选强因子 ──
    threshold = 0.02
    strong: dict[str, FactorEvalResult] = {
        k: v for k, v in single_results.items() if abs(v["mean_ic"]) >= threshold
    }
    if len(strong) < 3:
        threshold = 0.01
        strong = {k: v for k, v in single_results.items() if abs(v["mean_ic"]) >= threshold}

    log.info("\n参与组合的因子 (|IC|>=%s): %d个", threshold, len(strong))
    for name, r in sorted(strong.items(), key=lambda x: abs(x[1]["mean_ic"]), reverse=True):
        direction = "反向" if r["mean_ic"] < 0 else "正向"
        log.info("  %s: IC=%+.4f (%s)", name, r["mean_ic"], direction)

    # ── 标准化因子（方向修正：IC<0的取反）──
    norm_factors: dict[str, list[float]] = {}
    for col in strong:
        sign = -1.0 if strong[col]["mean_ic"] < 0 else 1.0
        norm_factors[col] = normalize_factor([sign * v for v in ts_factors[col]])

    # ── 组合方法 ──
    log.info("\n%s", "=" * 70)
    log.info("因子组合:")
    log.info("%-35s %8s %8s %5s", "组合方式", "IC", "ICIR", "月数")
    log.info("-" * 60)

    combo_results: dict[str, FactorEvalResult] = {}

    # 等权
    eq_weights = {col: 1.0 for col in norm_factors}
    eq_combo = build_combo(norm_factors, eq_weights, n_days)
    res = evaluate_factor(ts_idx, eq_combo, ts_returns)
    combo_results["equal"] = res
    log.info("%-35s %+8.4f %+8.4f %5d", "等权（Z-score标准化）", res["mean_ic"], res["icir"], res["months"])

    # IC加权
    ic_weights = {col: abs(r["mean_ic"]) for col, r in strong.items()}
    ic_combo = build_combo(norm_factors, ic_weights, n_days)
    res = evaluate_factor(ts_idx, ic_combo, ts_returns)
    combo_results["ic_weighted"] = res
    log.info("%-35s %+8.4f %+8.4f %5d", "IC加权", res["mean_ic"], res["icir"], res["months"])

    # ICIR加权
    icir_weights = {col: abs(r["icir"]) for col, r in strong.items()}
    icir_combo = build_combo(norm_factors, icir_weights, n_days)
    res = evaluate_factor(ts_idx, icir_combo, ts_returns)
    combo_results["icir_weighted"] = res
    log.info("%-35s %+8.4f %+8.4f %5d", "ICIR加权", res["mean_ic"], res["icir"], res["months"])

    # 纯市场因子
    market_factors = [c for c in strong if c.startswith("market.")]
    if len(market_factors) >= 2:
        mkt_weights = {col: 1.0 for col in market_factors}
        mkt_combo = build_combo(norm_factors, mkt_weights, n_days)
        res = evaluate_factor(ts_idx, mkt_combo, ts_returns)
        combo_results["market_only"] = res
        log.info("%-35s %+8.4f %+8.4f %5d", "纯市场因子等权", res["mean_ic"], res["icir"], res["months"])

    # 非市场因子
    non_market = [c for c in strong if not c.startswith("market.")]
    if len(non_market) >= 2:
        nm_weights = {col: 1.0 for col in non_market}
        nm_combo = build_combo(norm_factors, nm_weights, n_days)
        res = evaluate_factor(ts_idx, nm_combo, ts_returns)
        combo_results["non_market"] = res
        log.info("%-35s %+8.4f %+8.4f %5d", "非市场因子等权", res["mean_ic"], res["icir"], res["months"])

    # ── 对比 ──
    best_single = max(single_results.items(), key=lambda x: abs(x[1]["mean_ic"]))
    best_combo = max(combo_results.items(), key=lambda x: abs(x[1]["mean_ic"]))

    log.info("\n%s", "=" * 70)
    log.info("对比:")
    log.info("  最优单因子: %s", best_single[0])
    log.info("    IC=%+.4f, ICIR=%+.4f", best_single[1]["mean_ic"], best_single[1]["icir"])
    log.info("  最优组合: %s", best_combo[0])
    log.info("    IC=%+.4f, ICIR=%+.4f", best_combo[1]["mean_ic"], best_combo[1]["icir"])
    lift = abs(best_combo[1]["mean_ic"]) - abs(best_single[1]["mean_ic"])
    log.info("  IC提升: %+.4f", lift)

    # ── 权重分配 ──
    total_ic_w = sum(ic_weights.values())
    log.info("\n%s", "=" * 70)
    log.info("IC加权组合 — 权重分配:")
    for col, r in sorted(strong.items(), key=lambda x: abs(x[1]["mean_ic"]), reverse=True):
        w = abs(r["mean_ic"]) / total_ic_w
        bar = "#" * int(w * 50)
        log.info("  %-40s %6.1f%% %s", col, w * 100, bar)

    # 保存
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = CombineOutput(
        single_factors=dict(sorted(single_results.items(), key=lambda x: abs(x[1]["mean_ic"]), reverse=True)),
        combos=combo_results,
        best_single=best_single[0],
        best_combo=best_combo[0],
        strong_factors=list(strong.keys()),
    )
    out_file = OUT_DIR / "combine_results.json"
    out_file.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("\n结果 → %s", out_file)


if __name__ == "__main__":
    run_combine()
