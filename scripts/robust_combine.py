"""稳健因子组合：少因子 + 简单权重 + 滚窗验证。

方法：
1. 选因子：IC>0.03 + 相关性<0.5 → 最多6个
2. 组合：等权 / IC加权 / cvxpy优化 / LightGBM非线性
3. 验证：滚动窗口 OOS（前5年训练，后1年测试）

已知限制：
- 静态因子（manager_best_return, avg_rating等）来自单点CSV快照，
  跨时间不变。OOS测试期使用与训练期相同的值，存在信息泄漏风险。
  修复方案：需要时点版本化的因子CSV数据。

用法：
    python scripts/robust_combine.py
    python scripts/robust_combine.py --pool policy --forward 20
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_utils import (
    ALL_FACTOR_DIR,
    NAV_DIR,
    compute_nav_factors,
    load_static_factors,
    load_universe,
)
from scripts.custom_factors import compute_custom_factors

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)


# ── 因子选择 ──────────────────────────────────────────────────────────────────

def select_factors(
    ic_results: list[dict[str, float]],
    corr_matrix: pd.DataFrame,
    min_ic: float = 0.03,
    max_corr: float = 0.50,
    max_factors: int = 6,
) -> list[str]:
    """贪心选因子：IC从高到低，跳过和已选因子高相关的。"""
    sorted_factors = sorted(ic_results, key=lambda x: x["mean_ic"], reverse=True)

    selected: list[str] = []
    for r in sorted_factors:
        fname = r["factor"]
        if r["mean_ic"] < min_ic:
            break
        if fname not in corr_matrix.columns:
            continue

        too_correlated = False
        for sel in selected:
            if sel in corr_matrix.index and fname in corr_matrix.columns:
                if abs(corr_matrix.loc[sel, fname]) > max_corr:
                    too_correlated = True
                    break

        if not too_correlated:
            selected.append(fname)
            if len(selected) >= max_factors:
                break

    return selected


# ── 组合方法 ──────────────────────────────────────────────────────────────────

def combine_equal(factors: dict[str, float], selected: list[str]) -> float:
    """等权组合。"""
    vals = [factors.get(f, 0.0) for f in selected]
    return float(np.mean(vals)) if vals else 0.0


def combine_ic_weighted(
    factors: dict[str, float],
    selected: list[str],
    ics: dict[str, float],
) -> float:
    """IC加权组合。"""
    total = sum(abs(ics.get(f, 0.0)) for f in selected)
    if total < 1e-10:
        return combine_equal(factors, selected)
    return sum(factors.get(f, 0.0) * abs(ics.get(f, 0.0)) / total for f in selected)


def combine_cvxpy(
    train_data: pd.DataFrame,
    selected: list[str],
) -> dict[str, float] | None:
    """cvxpy优化IC最大化。"""
    try:
        import cvxpy as cp
    except ImportError:
        log.warning("cvxpy 未安装，跳过优化组合")
        return None

    ics: list[float] = []
    for fname in selected:
        vals = train_data[fname].values
        rets = train_data["fwd_ret"].values
        mask = np.isfinite(vals) & np.isfinite(rets)
        if mask.sum() < 20:
            ics.append(0.0)
            continue
        ic, _ = spearmanr(vals[mask], rets[mask])
        ics.append(ic if not np.isnan(ic) else 0.0)

    ic_vec = np.array(ics)
    n = len(selected)

    w = cp.Variable(n)
    objective = cp.Maximize(ic_vec @ w)
    constraints = [
        cp.sum(w) == 1,
        w >= 0,
        w <= 0.40,
    ]
    prob = cp.Problem(objective, constraints)
    try:
        prob.solve(solver=cp.SCS, verbose=False)
        if prob.status in ("optimal", "optimal_inaccurate"):
            return {selected[i]: float(w.value[i]) for i in range(n)}
    except Exception as e:
        log.debug("cvxpy 求解失败: %s", e)
    return None


def combine_lgbm(
    train_data: pd.DataFrame,
    selected: list[str],
) -> object | None:
    """LightGBM非线性组合。返回训练好的模型，predict时用。"""
    try:
        import lightgbm as lgb
    except ImportError:
        log.warning("lightgbm 未安装，跳过LGBM组合")
        return None

    X = train_data[selected].values
    y = train_data["fwd_ret"].values
    mask = np.all(np.isfinite(X), axis=1) & np.isfinite(y)
    X, y = X[mask], y[mask]
    if len(X) < 50:
        return None

    model = lgb.LGBMRegressor(
        n_estimators=100,
        max_depth=4,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        reg_alpha=0.1,
        reg_lambda=0.1,
        min_child_samples=20,
        verbose=-1,
        random_state=42,
    )
    model.fit(X, y)
    return model


# ── 滚动验证 ──────────────────────────────────────────────────────────────────

def rolling_validation(
    all_panels: dict[str, dict[pd.Timestamp, dict[str, float]]],
    nav_wide: pd.DataFrame,
    monthly_dates: list[pd.Timestamp],
    selected: list[str],
    direction_map: dict[str, int],
    train_months: int = 60,
    test_months: int = 12,
    forward_days: int = 20,
    min_funds: int = 30,
) -> dict[str, dict[str, float]]:
    """滚动窗口OOS验证。

    每次用前train_months个月训练，后test_months个月测试。
    训练集IC和权重仅基于训练窗口，测试集严格OOS。
    """
    oos_results: list[dict[str, object]] = []

    for start_idx in range(0, len(monthly_dates) - train_months - test_months, test_months):
        train_dates = monthly_dates[start_idx:start_idx + train_months]
        test_dates = monthly_dates[start_idx + train_months:start_idx + train_months + test_months]

        # 训练集
        train_rows: list[dict[str, object]] = []
        for dt in train_dates:
            for code in nav_wide.columns:
                row: dict[str, object] = {"date": dt, "code": code}
                all_valid = True
                for fname in selected:
                    panels = all_panels.get(fname, {})
                    if dt in panels and code in panels[dt]:
                        row[fname] = panels[dt][code] * direction_map.get(fname, 1)
                    else:
                        all_valid = False
                        break
                if not all_valid:
                    continue

                dt_idx = nav_wide.index.get_loc(dt)
                if dt_idx + forward_days >= len(nav_wide):
                    continue
                fwd = nav_wide.iloc[dt_idx + forward_days]
                cur = nav_wide.iloc[dt_idx]
                if pd.notna(fwd.get(code)) and pd.notna(cur.get(code)) and cur[code] > 0:
                    row["fwd_ret"] = fwd[code] / cur[code] - 1
                else:
                    continue
                train_rows.append(row)

        if len(train_rows) < 100:
            continue

        train_df = pd.DataFrame(train_rows)

        # cvxpy权重
        cvxpy_weights = combine_cvxpy(train_df, selected)

        # LightGBM模型
        lgbm_model = combine_lgbm(train_df, selected)

        # IC加权的IC（仅训练集）
        train_ics: dict[str, float] = {}
        for fname in selected:
            ic, _ = spearmanr(train_df[fname], train_df["fwd_ret"])
            train_ics[fname] = ic if not np.isnan(ic) else 0.0

        # 测试集（严格OOS：仅用训练集的IC和权重）
        for dt in test_dates:
            for code in nav_wide.columns:
                factors: dict[str, float] = {}
                all_valid = True
                for fname in selected:
                    panels = all_panels.get(fname, {})
                    if dt in panels and code in panels[dt]:
                        factors[fname] = panels[dt][code] * direction_map.get(fname, 1)
                    else:
                        all_valid = False
                        break
                if not all_valid:
                    continue

                dt_idx = nav_wide.index.get_loc(dt)
                if dt_idx + forward_days >= len(nav_wide):
                    continue
                fwd = nav_wide.iloc[dt_idx + forward_days]
                cur = nav_wide.iloc[dt_idx]
                if pd.notna(fwd.get(code)) and pd.notna(cur.get(code)) and cur[code] > 0:
                    fwd_ret = fwd[code] / cur[code] - 1
                else:
                    continue

                score_equal = combine_equal(factors, selected)
                score_ic = combine_ic_weighted(factors, selected, train_ics)
                score_cvxpy = combine_ic_weighted(factors, selected, cvxpy_weights) if cvxpy_weights else score_ic

                score_lgbm = 0.0
                if lgbm_model is not None:
                    try:
                        x_df = pd.DataFrame([{f: factors.get(f, 0.0) for f in selected}])
                        score_lgbm = float(lgbm_model.predict(x_df)[0])
                    except Exception:
                        score_lgbm = score_ic

                oos_results.append({
                    "date": dt, "code": code, "fwd_ret": fwd_ret,
                    "score_equal": score_equal, "score_ic": score_ic,
                    "score_cvxpy": score_cvxpy, "score_lgbm": score_lgbm,
                })

    if not oos_results:
        return {}

    oos = pd.DataFrame(oos_results)

    # 计算OOS IC
    results: dict[str, dict[str, float]] = {}
    for method in ["score_equal", "score_ic", "score_cvxpy", "score_lgbm"]:
        ics: list[float] = []
        for dt in oos["date"].unique():
            sub = oos[oos["date"] == dt]
            if len(sub) < min_funds:
                continue
            ic, _ = spearmanr(sub[method], sub["fwd_ret"])
            if not np.isnan(ic):
                ics.append(ic)

        if len(ics) < 3:
            continue

        arr = np.array(ics)
        results[method.replace("score_", "")] = {
            "oos_ic": float(arr.mean()),
            "oos_icir": float(arr.mean() / arr.std()) if arr.std() > 1e-10 else 0.0,
            "oos_positive_pct": float((arr > 0).mean()),
            "n_periods": len(ics),
        }

    # 分组收益
    for method in ["score_equal", "score_ic", "score_cvxpy", "score_lgbm"]:
        name = method.replace("score_", "")
        if name not in results:
            continue

        try:
            oos["q"] = oos.groupby("date")[method].transform(
                lambda x: pd.qcut(x, 5, labels=False, duplicates="drop") + 1
            )
        except Exception:
            continue

        q_ret = oos.groupby("q")["fwd_ret"].mean()
        if len(q_ret) >= 5:
            results[name]["q1_ret"] = float(q_ret.iloc[0])
            results[name]["q5_ret"] = float(q_ret.iloc[-1])
            results[name]["spread"] = float(q_ret.iloc[-1] - q_ret.iloc[0])
            results[name]["mono"] = float(
                all(q_ret.iloc[i] <= q_ret.iloc[i + 1] for i in range(len(q_ret) - 1))
            )

    return results


# ── 主函数 ────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="稳健因子组合")
    parser.add_argument("--pool", default="all", choices=["policy", "qdii", "all"])
    parser.add_argument("--forward", type=int, default=20, help="前瞻天数")
    parser.add_argument("--min-ic", type=float, default=0.03, help="最低IC阈值")
    parser.add_argument("--max-corr", type=float, default=0.50, help="最大因子相关性")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--min-funds", type=int, default=30, help="最少基金数")
    args = parser.parse_args()

    # 参数校验
    if args.forward < 1:
        log.error("forward 必须 >= 1, got %d", args.forward)
        sys.exit(1)
    if args.min_nav < 60:
        log.error("min_nav 必须 >= 60, got %d", args.min_nav)
        sys.exit(1)
    if args.min_funds < 10:
        log.error("min_funds 必须 >= 10, got %d", args.min_funds)
        sys.exit(1)

    log.info("稳健因子组合 (pool=%s, forward=%d, min_nav=%d)",
             args.pool, args.forward, args.min_nav)
    log.info("=" * 60)

    # 1. 加载数据
    log.info("加载基金池...")
    universe = load_universe()
    if not universe:
        log.error("基金池为空")
        sys.exit(1)

    pool_codes = (
        list(universe.keys()) if args.pool == "all"
        else [c for c, p in universe.items() if p == args.pool]
    )
    log.info("  池: %s, 基金: %d", args.pool, len(pool_codes))

    nav_data: dict[str, pd.DataFrame] = {}
    for code in pool_codes:
        f = NAV_DIR / f"{code}.csv"
        if f.exists():
            try:
                df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
            except Exception as e:
                log.debug("  skip %s: %s", code, e)
                continue
            if len(df) >= args.min_nav:
                nav_data[code] = df

    if not nav_data:
        log.error("无基金满足 min_nav=%d", args.min_nav)
        sys.exit(1)

    frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()

    dates = nav_wide.index
    monthly = dates.to_period("M").unique()
    monthly_dates: list[pd.Timestamp] = []
    for period in monthly:
        mask = dates.to_period("M") == period
        if mask.any():
            monthly_dates.append(dates[mask][-1])
    start = nav_wide.index[args.min_nav] if args.min_nav < len(nav_wide) else nav_wide.index[0]
    monthly_dates = [d for d in monthly_dates if d >= start]
    log.info("  Funds: %d, Dates: %d", len(nav_data), len(monthly_dates))

    if len(monthly_dates) < 72:
        log.warning("月截面数(%d) < 72, OOS验证可能不充分", len(monthly_dates))

    # 2. 计算因子
    log.info("计算因子...")
    all_names = list(ALL_FACTOR_DIR.keys())

    all_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {
        f: {} for f in all_names
    }
    static_cache: dict[str, dict[str, float]] = {}

    # 加载finta市场级因子（CSV, index=date）
    finta_path = DATA_DIR / "historical" / "factor" / "finta_factors.csv"
    finta_df: pd.DataFrame | None = None
    if finta_path.exists():
        finta_df = pd.read_csv(finta_path, parse_dates=["date"]).set_index("date")
        log.info("  finta因子: %d行, %d列", len(finta_df), len(finta_df.columns))

    for di, dt in enumerate(monthly_dates):
        for code, df in nav_data.items():
            mask = df["date"] <= dt
            if mask.sum() < args.min_nav:
                continue
            as_of = int(mask.sum()) - 1
            nav_arr = df["nav"].values[:as_of + 1].astype(float)

            # NAV因子 (30)
            factors = compute_nav_factors(nav_arr)
            for fname, val in factors.items():
                if fname in all_panels:
                    all_panels[fname].setdefault(dt, {})[code] = val

            # 自定义NAV衍生因子 (8)
            custom = compute_custom_factors(df, dt)
            for fname, val in custom.items():
                if fname in all_panels:
                    all_panels[fname].setdefault(dt, {})[code] = val

            # 静态因子 (11)
            if code not in static_cache:
                static_cache[code] = load_static_factors(code)
            for fname, val in static_cache[code].items():
                if fname in all_panels:
                    all_panels[fname].setdefault(dt, {})[code] = val

        # finta市场级因子：同值广播到所有基金
        if finta_df is not None and dt in finta_df.index:
            for col in finta_df.columns:
                if col in all_panels:
                    val = float(finta_df.loc[dt, col])
                    if np.isfinite(val):
                        all_panels[col].setdefault(dt, {})
                        for code in nav_data:
                            all_panels[col][dt][code] = val

        if (di + 1) % 36 == 0:
            log.info("  %d/%d 月", di + 1, len(monthly_dates))

    direction_map = {**ALL_FACTOR_DIR}

    # 3. 全样本IC
    log.info("\n全样本IC...")
    ic_results: list[dict[str, float]] = []
    for fname in all_names:
        panels = all_panels.get(fname, {})
        direction = direction_map.get(fname, 1)
        ics: list[float] = []
        for dt in sorted(panels.keys()):
            fv = panels[dt]
            if len(fv) < args.min_funds:
                continue
            dt_idx = nav_wide.index.get_loc(dt)
            if dt_idx + args.forward >= len(nav_wide):
                continue
            fwd = nav_wide.iloc[dt_idx + args.forward]
            cur = nav_wide.iloc[dt_idx]
            common = [c for c in fv if c in nav_wide.columns
                      and pd.notna(fwd.get(c)) and pd.notna(cur.get(c))
                      and cur[c] > 0 and pd.notna(fv[c])]
            if len(common) < args.min_funds:
                continue
            vals = [fv[c] * direction for c in common]
            rets = [fwd[c] / cur[c] - 1 for c in common]
            ic, _ = spearmanr(vals, rets)
            if not np.isnan(ic):
                ics.append(ic)

        if len(ics) < 5:
            continue
        arr = np.array(ics)
        ic_results.append({
            "factor": fname,
            "mean_ic": float(arr.mean()),
            "icir": float(arr.mean() / arr.std()) if arr.std() > 1e-10 else 0.0,
            "positive_pct": float((arr > 0).mean()),
            "n": len(ics),
        })

    ic_results.sort(key=lambda x: x["mean_ic"], reverse=True)
    log.info("\n  Top因子:")
    for r in ic_results[:15]:
        log.info("    %-28s IC=%+.4f ICIR=%+.2f >0=%.0f%%",
                 r["factor"], r["mean_ic"], r["icir"], r["positive_pct"] * 100)

    # 4. 因子相关性
    log.info("\n计算相关性矩阵...")
    recent_dates = monthly_dates[-24:]
    corr_rows: list[dict[str, object]] = []
    for dt in recent_dates:
        for code in nav_data:
            row: dict[str, object] = {}
            for fname in [r["factor"] for r in ic_results[:15]]:
                panels = all_panels.get(fname, {})
                if dt in panels and code in panels[dt]:
                    row[fname] = panels[dt][code] * direction_map.get(fname, 1)
            if len(row) >= 5:
                row["date"] = dt
                row["code"] = code
                corr_rows.append(row)

    corr_df = pd.DataFrame(corr_rows).drop(columns=["date", "code"], errors="ignore")
    corr_matrix = corr_df.corr(method="spearman")

    # 5. 选因子
    selected = select_factors(ic_results, corr_matrix, args.min_ic, args.max_corr, max_factors=6)
    log.info("\n%s", "=" * 70)
    log.info("  选中因子 (%d)", len(selected))
    log.info("%s", "=" * 70)
    for i, fname in enumerate(selected, 1):
        r = next(x for x in ic_results if x["factor"] == fname)
        log.info("  %d. %-28s IC=%+.4f ICIR=%+.2f", i, fname, r["mean_ic"], r["icir"])

    # 相关性检查
    log.info("\n  选中因子相关性矩阵:")
    header = f"  {'':>20s}" + "".join(f" {f[:8]:>8s}" for f in selected)
    log.info(header)
    for f1 in selected:
        parts = [f"  {f1:<20s}"]
        for f2 in selected:
            c = corr_matrix.loc[f1, f2] if f1 in corr_matrix.index and f2 in corr_matrix.columns else 0.0
            parts.append(f" {c:>+8.2f}")
        log.info("".join(parts))

    # 6. 滚动OOS验证
    log.info("\n%s", "=" * 70)
    log.info("  滚动OOS验证 (train=60mo, test=12mo)")
    log.info("%s", "=" * 70)

    oos = rolling_validation(
        all_panels, nav_wide, monthly_dates, selected, direction_map,
        train_months=60, test_months=12,
        forward_days=args.forward, min_funds=args.min_funds,
    )

    if oos:
        log.info("\n  %-12s %8s %7s %6s %8s %5s %4s",
                 "Method", "OOS IC", "ICIR", ">0%", "Spread", "Mono", "N")
        log.info("  %s", "-" * 55)
        for method, r in sorted(oos.items(), key=lambda x: x[1].get("oos_ic", 0), reverse=True):
            mono = "YES" if r.get("mono") else "NO"
            spread = f"{r.get('spread', 0):+.4f}" if "spread" in r else "N/A"
            log.info("  %-12s %+8.4f %+7.2f %5.0f%% %8s %5s %4d",
                     method, r["oos_ic"], r["oos_icir"],
                     r["oos_positive_pct"] * 100, spread, mono, r["n_periods"])

    # 7. 建议
    log.info("\n%s", "=" * 70)
    log.info("  建议")
    log.info("%s", "=" * 70)
    if oos:
        best = max(oos.items(), key=lambda x: x[1].get("oos_ic", 0))
        log.info("  最优方法: %s", best[0])
        log.info("  OOS IC: %+.4f", best[1]["oos_ic"])
        log.info("  因子: %s", ", ".join(selected))

        if best[1].get("spread", 0) > 0.005:
            log.info("  Q5-Q1 spread: %+.4f/月 = %.1f%%/年",
                     best[1]["spread"], best[1]["spread"] * 12 * 100)
        log.info("\n  公式:")
        parts = [f"w_{f[:6]} * {f}" for f in selected]
        log.info("  score = %s", " + ".join(parts))
    else:
        log.info("  数据不足，无法进行OOS验证")


if __name__ == "__main__":
    main()
