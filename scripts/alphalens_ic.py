"""全因子IC分析：NAV因子 + 经理/评级/雪球/研报因子。

用法：
    python scripts/alphalens_ic.py
    python scripts/alphalens_ic.py --pool policy
"""

from __future__ import annotations

import logging
import sys
import warnings
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
warnings.filterwarnings("ignore")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.factor_utils import FACTOR_DIRECTION, compute_nav_factors, load_universe

DATA_DIR = _ROOT / "data" / "historical"
NAV_DIR = DATA_DIR / "nav"


# ── 静态因子加载 ──────────────────────────────────────────────────────────

def load_extra_factors() -> pd.DataFrame:
    """经理/费率因子（静态）。"""
    p = DATA_DIR / "extra_factors.csv"
    if not p.exists():
        return pd.DataFrame()
    df = pd.read_csv(p)
    df["fund_code"] = df["fund_code"].astype(str).str.zfill(6)
    return df.set_index("fund_code")


def load_xq_factors() -> pd.DataFrame:
    """雪球评分因子（静态）。"""
    p = DATA_DIR / "xq_factors.csv"
    if not p.exists():
        return pd.DataFrame()
    df = pd.read_csv(p)
    df["code"] = df["code"].astype(str).str.zfill(6)
    return df.set_index("code")


def load_report_factors_monthly() -> pd.DataFrame:
    """研报因子（月频）。"""
    p = DATA_DIR / "fund_report_factors_monthly.csv"
    if not p.exists():
        return pd.DataFrame()
    df = pd.read_csv(p)
    df["fund_code"] = df["fund_code"].astype(str).str.zfill(6)
    df["month"] = pd.to_datetime(df["month"])
    return df


# ── IC计算 ────────────────────────────────────────────────────────────────

def compute_cross_section_ic(
    factor_values: dict[str, float],
    nav_wide: pd.DataFrame,
    dt: pd.Timestamp,
    forward_days: int,
    min_obs: int = 30,
) -> float | None:
    """单截面Spearman IC。"""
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

    vals = [factor_values[c] for c in common]
    rets = [fwd[c] / cur[c] - 1 for c in common]

    ic, _ = spearmanr(vals, rets)
    return ic if not np.isnan(ic) else None


def run_factor_ic(
    name: str,
    direction: int,
    panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    forward_days: int = 20,
) -> dict | None:
    """因子IC分析。"""
    ics = []
    for dt in sorted(panels.keys()):
        ic = compute_cross_section_ic(panels[dt], nav_wide, dt, forward_days)
        if ic is not None:
            ics.append(ic * direction)

    if len(ics) < 5:
        return None

    arr = np.array(ics)
    return {
        "factor": name,
        "direction": "+" if direction > 0 else "-",
        "mean_ic": float(arr.mean()),
        "ic_std": float(arr.std()),
        "icir": float(arr.mean() / arr.std()) if arr.std() > 1e-10 else 0,
        "positive_pct": float((arr > 0).mean()),
        "n_periods": len(ics),
        "max_ic": float(np.max(arr)),
        "min_ic": float(np.min(arr)),
    }


def compute_quantile_returns(
    panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    direction: int,
    forward_days: int = 20,
    n_q: int = 5,
) -> pd.DataFrame | None:
    """分组收益。"""
    rows = []
    for dt in sorted(panels.keys()):
        fv = panels[dt]
        if len(fv) < 50:
            continue
        dt_idx = nav_wide.index.get_loc(dt)
        if dt_idx + forward_days >= len(nav_wide):
            continue

        fwd = nav_wide.iloc[dt_idx + forward_days]
        cur = nav_wide.iloc[dt_idx]

        common = [c for c in fv if c in nav_wide.columns and pd.notna(fwd.get(c)) and pd.notna(cur.get(c)) and cur[c] > 0 and pd.notna(fv[c])]
        if len(common) < 50:
            continue

        vals = pd.Series({c: fv[c] for c in common})
        rets = pd.Series({c: fwd[c] / cur[c] - 1 for c in common}) * direction

        try:
            groups = pd.qcut(vals, n_q, labels=False, duplicates="drop")
        except Exception:
            continue

        for g in range(n_q):
            mask = groups == g
            if mask.sum() > 0:
                rows.append({"date": dt, "q": g + 1, "ret": float(rets[mask].mean()), "n": int(mask.sum())})

    if not rows:
        return None

    df = pd.DataFrame(rows)
    return df.groupby("q")["ret"].agg(["mean", "std", "count"]).reset_index()


# ── 主函数 ────────────────────────────────────────────────────────────────

def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--pool", default="all", choices=["policy", "qdii", "all"])
    parser.add_argument("--forward", type=int, default=20)
    parser.add_argument("--min-days", type=int, default=252)
    args = parser.parse_args()

    log.info("Loading universe...")
    universe = load_universe()
    if args.pool == "all":
        pool_codes = list(universe.keys())
    else:
        pool_codes = [c for c, p in universe.items() if p == args.pool]
    log.info(f"  Pool: {args.pool}, funds: {len(pool_codes)}")

    # NAV data
    nav_data = {}
    for code in pool_codes:
        f = NAV_DIR / f"{code}.csv"
        if f.exists():
            df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
            if len(df) >= args.min_days:
                nav_data[code] = df
    log.info(f"  Valid NAV: {len(nav_data)}")

    # NAV wide
    frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()

    # Monthly dates
    dates = nav_wide.index
    monthly = dates.to_period("M").unique()
    monthly_dates = []
    for period in monthly:
        mask = dates.to_period("M") == period
        if mask.any():
            monthly_dates.append(dates[mask][-1])
    start = nav_wide.index[args.min_days] if args.min_days < len(nav_wide) else nav_wide.index[0]
    monthly_dates = [d for d in monthly_dates if d >= start]
    log.info(f"  Date range: {nav_wide.index[0].date()} ~ {nav_wide.index[-1].date()}")
    log.info(f"  Monthly slices: {len(monthly_dates)}")

    # ── 1. NAV factors ──
    log.info("\nComputing NAV factors (30)...")
    nav_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {f: {} for f in FACTOR_DIRECTION}

    for di, dt in enumerate(monthly_dates):
        for code, df in nav_data.items():
            mask = df["date"] <= dt
            if mask.sum() < 60:
                continue
            as_of = int(mask.sum()) - 1
            nav_arr = df["nav"].values[:as_of + 1].astype(float)
            factors = compute_nav_factors(nav_arr, min_nav=60)
            for fname, val in factors.items():
                if fname in nav_panels:
                    nav_panels[fname].setdefault(dt, {})[code] = val
        if (di + 1) % 36 == 0:
            log.info(f"  {di+1}/{len(monthly_dates)}")

    # ── 2. Static factors (extra + xq) ──
    log.info("Loading static factors...")
    extra = load_extra_factors()
    xq = load_xq_factors()

    extra_factor_names = ["manager_tenure_days", "manager_aum", "manager_best_return", "avg_rating", "star5_count", "fee_rate"]
    xq_factor_names = ["risk_reward_peer_1y", "risk_resist_peer_1y", "sharpe_xq_1y",
                        "risk_reward_peer_3y", "rank_pct_3m", "rank_pct_1y", "profit_prob_1y", "profit_prob_3y"]

    static_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}
    for fname in extra_factor_names:
        if fname not in extra.columns:
            continue
        panels = {}
        for dt in monthly_dates:
            vals = {}
            for code in nav_data:
                if code in extra.index:
                    v = extra.loc[code, fname]
                    if pd.notna(v):
                        vals[code] = float(v)
            if vals:
                panels[dt] = vals
        static_panels[fname] = panels

    for fname in xq_factor_names:
        if fname not in xq.columns:
            continue
        panels = {}
        for dt in monthly_dates:
            vals = {}
            for code in nav_data:
                if code in xq.index:
                    v = xq.loc[code, fname]
                    if pd.notna(v):
                        vals[code] = float(v)
            if vals:
                panels[dt] = vals
        static_panels[fname] = panels

    log.info(f"  Extra factors: {len([f for f in extra_factor_names if f in static_panels])}")
    log.info(f"  XQ factors: {len([f for f in xq_factor_names if f in static_panels])}")

    # ── 3. Report factors (monthly) ──
    log.info("Loading report factors...")
    report = load_report_factors_monthly()
    report_factor_names = ["report_avg_signal", "report_avg_rating", "report_consensus",
                           "report_eps_revision_pct", "report_cover_brokers",
                           "report_recent_30d", "report_report_count", "report_composite"]

    report_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}
    if not report.empty:
        for fname in report_factor_names:
            if fname not in report.columns:
                continue
            panels = {}
            for dt in monthly_dates:
                # Find the closest month <= dt
                month_str = dt.strftime("%Y-%m")
                sub = report[report["month"] <= dt]
                if sub.empty:
                    continue
                latest_month = sub["month"].max()
                latest = sub[sub["month"] == latest_month]

                vals = {}
                for _, row in latest.iterrows():
                    code = row["fund_code"]
                    if code in nav_data and pd.notna(row[fname]):
                        vals[code] = float(row[fname])
                if vals:
                    panels[dt] = vals
            report_panels[fname] = panels
        log.info(f"  Report factors: {len(report_panels)}")
    else:
        log.info("  Report factors: 0 (file not found)")

    # ── 4. Run IC analysis ──
    all_panels = {**nav_panels, **static_panels, **report_panels}
    direction_map = {**FACTOR_DIRECTION}
    # Static factors: positive direction by default
    for f in extra_factor_names + xq_factor_names + report_factor_names:
        if f not in direction_map:
            direction_map[f] = 1
    # fee_rate and some xq factors are "lower is better"
    direction_map["fee_rate"] = -1
    direction_map["rank_pct_3m"] = -1  # lower rank percentile = better
    direction_map["rank_pct_1y"] = -1

    log.info(f"\n{'='*80}")
    log.info(f"  Factor IC Analysis -- {args.pool} pool -- forward {args.forward}d")
    log.info(f"{'='*80}")

    results = []
    for fname, panels in all_panels.items():
        direction = direction_map.get(fname, 1)
        r = run_factor_ic(fname, direction, panels, nav_wide, args.forward)
        if r:
            results.append(r)

    results.sort(key=lambda x: x["mean_ic"], reverse=True)

    log.info(f"\n  {'Factor':<28s} {'Dir':>3s} {'IC':>8s} {'ICIR':>7s} {'>0%':>6s} {'N':>4s} {'Grade':>5s}")
    log.info(f"  {'-'*65}")
    for r in results:
        grade = "A" if r["mean_ic"] > 0.04 and r["positive_pct"] > 0.6 else (
            "B" if r["mean_ic"] > 0.03 else ("C" if r["mean_ic"] > 0.02 else (
            "D" if r["mean_ic"] > 0.01 else "F")))
        log.info(f"  {r['factor']:<28s} {r['direction']:>3s} {r['mean_ic']:>+8.4f} {r['icir']:>+7.2f} "
              f"{r['positive_pct']:>5.0%} {r['n_periods']:>4d} {grade:>5s}")

    # ── 5. Quantile returns for top factors ──
    log.info(f"\n{'='*80}")
    log.info(f"  Quantile Returns -- Top 8 Factors")
    log.info(f"{'='*80}")

    for r in results[:8]:
        fname = r["factor"]
        direction = direction_map.get(fname, 1)
        panels = all_panels[fname]
        qr = compute_quantile_returns(panels, nav_wide, direction, args.forward)
        if qr is None:
            continue

        log.info(f"\n  {fname} (dir={r['direction']})")
        log.info(f"    {'Q':>3s} {'MeanRet':>10s} {'Std':>8s} {'N':>6s}")
        for _, q in qr.iterrows():
            log.info(f"    Q{int(q['q']):>2d} {q['mean']:>+10.4f} {q['std']:>8.4f} {int(q['count']):>6d}")

        q5 = qr.iloc[-1]["mean"]
        q1 = qr.iloc[0]["mean"]
        spread = q5 - q1
        mono = all(qr.iloc[i]["mean"] <= qr.iloc[i+1]["mean"] for i in range(len(qr)-1))
        log.info(f"    Spread(Q5-Q1): {spread:+.4f}  Mono: {'YES' if mono else 'NO'}")

    # ── 6. Save ──
    output_dir = _ROOT / "results"
    output_dir.mkdir(exist_ok=True)

    df_out = pd.DataFrame(results)
    df_out.to_csv(output_dir / "alphalens_ic_full.csv", index=False)
    log.info(f"\n  Saved: results/alphalens_ic_full.csv ({len(results)} factors)")

    # ── 7. Factor correlation matrix (top 15) ──
    top_names = [r["factor"] for r in results[:15]]
    log.info(f"\n{'='*80}")
    log.info(f"  Factor Correlation Matrix (Top 15)")
    log.info(f"{'='*80}")

    # Build merged factor dataframe
    merged_rows = []
    for dt in monthly_dates:
        for code in nav_data:
            row = {"date": dt, "code": code}
            for fname in top_names:
                panels = all_panels.get(fname, {})
                if dt in panels and code in panels[dt]:
                    row[fname] = panels[dt][code]
            merged_rows.append(row)

    if merged_rows:
        mdf = pd.DataFrame(merged_rows).set_index(["date", "code"])
        corr = mdf[top_names].corr(method="spearman")

        abbrevs = {f: f[:8] for f in top_names}
        header = f"  {'':>18s}" + "".join(f" {abbrevs[f]:>8s}" for f in top_names[:10])
        log.info("\n%s", header)
        for f1 in top_names[:10]:
            row = f"  {f1:<18s}"
            for f2 in top_names[:10]:
                c = corr.loc[f1, f2] if f1 in corr.index and f2 in corr.columns else 0
                row += f" {c:>+8.2f}"
            log.info("%s", row)


if __name__ == "__main__":
    main()
