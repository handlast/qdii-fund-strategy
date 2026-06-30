"""滚动窗口因子测试：月度滚动 + regime特征 + LightGBM组合。

每月末算因子 → 下月收益做目标 → regime作为one-hot特征。
样本量：基金数 × 月份数。

用法：
    python scripts/rolling_factor_test.py
    python scripts/rolling_factor_test.py --min-nav 120
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

DATA_DIR = _ROOT / "data" / "historical"
NAV_DIR = DATA_DIR / "nav"

from scripts.pool_ic_test import (
    load_universe, fetch_csi300, compute_regime, compute_nav_factors,
    FACTOR_DIR, BENCHMARK, POOL_MAP,
)

REPORT_FACTOR_FILE = DATA_DIR / "fund_report_factors.csv"
MONTHLY_REPORT_FILE = DATA_DIR / "fund_report_factors_monthly.csv"
MONTHLY_FACTOR_DIR = DATA_DIR / "factor" / "monthly"
MONTHLY_POLICY_FILE = MONTHLY_FACTOR_DIR / "policy_factors_monthly.csv"


def load_report_factors() -> dict[str, dict]:
    """加载基金研报因子（静态快照，作为fallback）。"""
    if not REPORT_FACTOR_FILE.exists():
        return {}
    df = pd.read_csv(REPORT_FACTOR_FILE, dtype={"fund_code": str})
    df["fund_code"] = df["fund_code"].str.zfill(6)
    result = {}
    for _, row in df.iterrows():
        result[row["fund_code"]] = {
            k: float(row[k]) for k in df.columns if k != "fund_code" and pd.notna(row[k])
        }
    return result


def load_monthly_report_factors() -> dict[tuple[str, str], dict]:
    """加载月度研报因子。key=(month_str, fund_code)。"""
    if not MONTHLY_REPORT_FILE.exists():
        return {}
    df = pd.read_csv(MONTHLY_REPORT_FILE, dtype={"fund_code": str})
    df["fund_code"] = df["fund_code"].str.zfill(6)
    result = {}
    for _, row in df.iterrows():
        key = (row["month"], row["fund_code"])
        result[key] = {
            k: float(row[k]) for k in df.columns
            if k not in ("month", "fund_code") and pd.notna(row[k])
        }
    return result


def load_monthly_policy_factors() -> dict[str, dict]:
    """加载月度政策因子（28天滚动窗口）。key=date_str。"""
    monthly_dir = DATA_DIR / "factor" / "monthly"
    if not monthly_dir.exists():
        return {}
    result = {}
    for f in monthly_dir.glob("*.json"):
        try:
            data = json.loads(f.read_text("utf-8"))
            date_str = data.get("date", f.stem)
            # 取月末日期作为key
            month_str = date_str[:7]  # YYYY-MM
            result[month_str] = {
                k: float(v) for k, v in data.items()
                if k not in ("date", "active_sectors", "days_used") and isinstance(v, (int, float))
            }
        except Exception:
            continue
    return result


def build_monthly_panel(
    nav_data: dict[str, pd.DataFrame],
    pool_codes: list[str],
    regime_df: pd.DataFrame,
    pool_name: str,
    report_factors: dict[str, dict] | None = None,
    monthly_report_factors: dict[tuple[str, str], dict] | None = None,
    monthly_policy_factors: dict[str, dict] | None = None,
) -> pd.DataFrame:
    """构建月度滚动因子面板。

    每月末：算因子 + 查regime → 下月收益做目标。
    研报因子优先用月度快照，fallback到静态。
    """
    regime_df = regime_df.copy()
    regime_df["date"] = pd.to_datetime(regime_df["date"])
    regime_df = regime_df.set_index("date").sort_index()

    rows = []
    for code in pool_codes:
        if code not in nav_data:
            continue
        df = nav_data[code].copy()
        df = df.sort_values("date").reset_index(drop=True)
        df["date"] = pd.to_datetime(df["date"])

        # 按月末采样
        df_monthly = df.set_index("date").resample("ME").last().dropna()
        if len(df_monthly) < 12:
            continue

        for i in range(len(df_monthly) - 1):
            as_of = df_monthly.index[i]
            next_month = df_monthly.index[i + 1]

            # 用截至as_of的全部NAV算因子
            sub = df[df["date"] <= as_of]
            if len(sub) < 60:
                continue
            nav = sub["nav"].values.astype(float)
            factors = compute_nav_factors(nav)
            if not factors:
                continue

            # 前瞻收益：本月末到下月末
            cur_nav = df_monthly.iloc[i]["nav"]
            next_nav = df_monthly.iloc[i + 1]["nav"]
            fwd_ret = next_nav / cur_nav - 1

            # 查regime
            regime_dates = regime_df.index[regime_df.index <= as_of]
            if len(regime_dates) == 0:
                regime = "unknown"
            else:
                regime = regime_df.loc[regime_dates[-1], "regime"]

            row = {
                "date": as_of, "code": code, "fwd_ret": fwd_ret,
                "regime_bull": 1 if regime == "bull" else 0,
                "regime_neutral": 1 if regime == "neutral" else 0,
                "regime_bear": 1 if regime == "bear" else 0,
            }
            row.update(factors)

            # 研报因子：优先月度快照，fallback静态
            month_str = as_of.strftime("%Y-%m")
            if monthly_report_factors:
                key = (month_str, code)
                if key in monthly_report_factors:
                    row.update(monthly_report_factors[key])
                elif report_factors and code in report_factors:
                    row.update(report_factors[code])
            elif report_factors and code in report_factors:
                row.update(report_factors[code])

            # 政策因子：月度信号（所有基金共享同月政策环境）
            if monthly_policy_factors and month_str in monthly_policy_factors:
                row.update(monthly_policy_factors[month_str])

            rows.append(row)

    return pd.DataFrame(rows)


def analyze_pool(panel: pd.DataFrame, pool_name: str) -> dict:
    """单池分析：单因子IC + LightGBM组合。"""
    import lightgbm as lgb
    from sklearn.model_selection import cross_val_predict

    feature_cols = [c for c in panel.columns if c in FACTOR_DIR]
    report_cols = [c for c in panel.columns if c.startswith("report_")]
    fin_cols = [c for c in panel.columns if c.startswith("fin_")]
    regime_cols = ["regime_bull", "regime_neutral", "regime_bear"]
    all_features = feature_cols + report_cols + fin_cols + regime_cols

    X = panel[all_features].fillna(0)
    y = panel["fwd_ret"]

    # ── 单因子IC ──
    print(f"\n{'='*70}")
    print(f"  {pool_name} — 滚动窗口单因子IC（样本={len(panel)}）")
    print(f"{'='*70}")

    single_ics = {}
    for col in feature_cols:
        vals = FACTOR_DIR[col] * panel[col]
        ic, _ = spearmanr(vals, y)
        if not np.isnan(ic):
            single_ics[col] = ic

    # 研报因子IC
    for col in report_cols:
        ic, _ = spearmanr(panel[col], y)
        if not np.isnan(ic):
            single_ics[col] = ic

    # 财报因子IC
    for col in fin_cols:
        ic, _ = spearmanr(panel[col], y)
        if not np.isnan(ic):
            single_ics[col] = ic

    # regime IC
    for col in regime_cols:
        ic, _ = spearmanr(panel[col], y)
        if not np.isnan(ic):
            single_ics[col] = ic

    ranked = sorted(single_ics.items(), key=lambda x: abs(x[1]), reverse=True)
    print(f"  {'因子':<22s} {'IC':>8s} {'正IC%':>6s}")
    print(f"  {'─'*40}")
    for fname, ic in ranked[:15]:
        vals = FACTOR_DIR.get(fname, 1) * panel[fname] if fname in FACTOR_DIR else panel[fname]
        pos_pct = float((panel.groupby(panel.index // 1).apply(
            lambda g: spearmanr(
                FACTOR_DIR.get(fname, 1) * g[fname], g["fwd_ret"]
            )[0] if len(g) >= 5 and not np.isnan(spearmanr(FACTOR_DIR.get(fname, 1) * g[fname], g["fwd_ret"])[0]) else np.nan
        ).dropna() > 0).mean()) if fname in FACTOR_DIR else 0
        marker = " ***" if abs(ic) > 0.05 else (" **" if abs(ic) > 0.03 else "")
        print(f"  {fname:<22s} {ic:>+8.4f} {pos_pct:>5.0%}{marker}")

    best_single = ranked[0] if ranked else ("", 0)

    # ── LightGBM组合 ──
    print(f"\n  LightGBM因子组合：")
    model = lgb.LGBMRegressor(
        n_estimators=200, max_depth=4, learning_rate=0.05,
        min_child_samples=10, subsample=0.8, colsample_bytree=0.8,
        reg_alpha=0.1, reg_lambda=0.1,
        verbose=-1, random_state=42,
    )

    y_pred = cross_val_predict(model, X, y, cv=5)
    pred_ic, _ = spearmanr(y_pred, y)

    model.fit(X, y)
    importance = dict(zip(all_features, model.feature_importances_))
    importance = dict(sorted(importance.items(), key=lambda x: x[1], reverse=True))

    total_imp = sum(importance.values())
    print(f"  组合IC: {pred_ic:+.4f}")
    print(f"\n  特征重要性 Top-10：")
    for fname, imp in list(importance.items())[:10]:
        pct = imp / total_imp * 100
        bar = "#" * int(pct)
        print(f"    {fname:<22s} {pct:>5.1f}% {bar}")

    # ── 分组收益 ──
    panel_copy = panel.copy()
    panel_copy["pred_score"] = y_pred
    panel_copy["group"] = pd.qcut(panel_copy["pred_score"], 5, labels=["Q1", "Q2", "Q3", "Q4", "Q5"])
    group_ret = panel_copy.groupby("group", observed=True)["fwd_ret"].agg(["mean", "count"])
    print(f"\n  分组收益：")
    for g, row in group_ret.iterrows():
        print(f"    {g}  {row['mean']:>+.4f}  (n={int(row['count'])})")

    q5_q1 = group_ret.loc["Q5", "mean"] - group_ret.loc["Q1", "mean"]
    print(f"  Q5-Q1 spread: {q5_q1:+.4f}")

    # ── IC加权组合 ──
    ic_weights = {k: abs(v) for k, v in single_ics.items() if k in feature_cols + report_cols}
    total_w = sum(ic_weights.values())
    if total_w > 0:
        ic_weights = {k: v / total_w for k, v in ic_weights.items()}
        composite = sum(ic_weights[k] * X[k] for k in ic_weights)
        icw_ic, _ = spearmanr(composite, y)
        print(f"\n  IC加权组合IC: {icw_ic:+.4f}")
        top5w = sorted(ic_weights.items(), key=lambda x: x[1], reverse=True)[:5]
        print(f"  权重: {', '.join(f'{k}({v:.0%})' for k, v in top5w)}")
    else:
        icw_ic = 0

    return {
        "best_single_ic": best_single[1],
        "best_single_name": best_single[0],
        "lgb_ic": pred_ic,
        "icw_ic": icw_ic,
        "q5_q1_spread": q5_q1,
        "n_samples": len(panel),
        "top5_factors": [f for f, _ in ranked[:5]],
    }


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--min-nav", type=int, default=252)
    parser.add_argument("--dynamic", action="store_true", help="用动态政策红利池（政策信号驱动+主力过滤）")
    args = parser.parse_args()

    print("加载基金池...")
    if args.dynamic:
        from tools.dynamic_pool import load_dynamic_pool, build_dynamic_policy_pool
        dynamic_codes = load_dynamic_pool()
        if dynamic_codes is None:
            print("  无动态池缓存，先生成...")
            dynamic_codes = build_dynamic_policy_pool()
        pool_map = load_universe()
        qdii_codes = [c for c, p in pool_map.items() if p == "qdii"]
        policy_codes = dynamic_codes
        print(f"  QDII: {len(qdii_codes)}, 动态政策红利: {len(policy_codes)}")
    else:
        pool_map = load_universe()
        qdii_codes = [c for c, p in pool_map.items() if p == "qdii"]
        policy_codes = [c for c, p in pool_map.items() if p == "policy"]
        print(f"  QDII: {len(qdii_codes)}, 政策红利: {len(policy_codes)}")

    print("加载NAV...")
    nav_data = {}
    for f in NAV_DIR.glob("*.csv"):
        code = f.stem
        df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
        if len(df) >= args.min_nav:
            nav_data[code] = df
    print(f"  有效: {len(nav_data)}")

    print("计算regime...")
    fetch_csi300()
    regime_qdii = compute_regime(BENCHMARK["qdii"])
    regime_policy = compute_regime(BENCHMARK["policy"])

    print("加载研报因子...")
    report_factors = load_report_factors()
    monthly_report_factors = load_monthly_report_factors()
    print(f"  静态研报因子: {len(report_factors)} 只基金")
    print(f"  月度研报因子: {len(monthly_report_factors)} 条 ({len(set(k[0] for k in monthly_report_factors))} 个月)")

    print("加载政策因子...")
    monthly_policy_factors = load_monthly_policy_factors()
    print(f"  月度政策因子: {len(monthly_policy_factors)} 个月")

    # QDII
    print("\n构建QDII月度面板...")
    panel_qdii = build_monthly_panel(nav_data, qdii_codes, regime_qdii, "QDII",
                                     report_factors, monthly_report_factors,
                                     monthly_policy_factors)
    print(f"  样本: {len(panel_qdii)}")
    result_qdii = analyze_pool(panel_qdii, "QDII")

    # 政策红利
    print("\n构建政策红利月度面板...")
    panel_policy = build_monthly_panel(nav_data, policy_codes, regime_policy, "政策红利",
                                       report_factors, monthly_report_factors,
                                       monthly_policy_factors)
    print(f"  样本: {len(panel_policy)}")
    result_policy = analyze_pool(panel_policy, "政策红利")

    # 总结
    print(f"\n{'='*70}")
    print(f"  方法对比总结")
    print(f"{'='*70}")
    print(f"  {'指标':<20s} {'QDII':>10s} {'政策红利':>10s}")
    print(f"  {'─'*42}")
    print(f"  {'样本量':<20s} {result_qdii['n_samples']:>10d} {result_policy['n_samples']:>10d}")
    print(f"  {'最佳单因子IC':<20s} {result_qdii['best_single_ic']:>+10.4f} {result_policy['best_single_ic']:>+10.4f}")
    print(f"  {'最佳因子':<20s} {result_qdii['best_single_name']:>10s} {result_policy['best_single_name']:>10s}")
    print(f"  {'LightGBM组合IC':<20s} {result_qdii['lgb_ic']:>+10.4f} {result_policy['lgb_ic']:>+10.4f}")
    print(f"  {'IC加权组合IC':<20s} {result_qdii['icw_ic']:>+10.4f} {result_policy['icw_ic']:>+10.4f}")
    print(f"  {'Q5-Q1 spread':<20s} {result_qdii['q5_q1_spread']:>+10.4f} {result_policy['q5_q1_spread']:>+10.4f}")
    print(f"\n  Top-5因子：")
    print(f"  QDII:  {', '.join(result_qdii['top5_factors'])}")
    print(f"  政策:  {', '.join(result_policy['top5_factors'])}")

    # 保存
    out_path = _ROOT / "results" / "rolling_factor_results.json"
    out_path.parent.mkdir(exist_ok=True)
    out = {"qdii": result_qdii, "policy": result_policy}
    out_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n结果已保存: {out_path}")


if __name__ == "__main__":
    main()
