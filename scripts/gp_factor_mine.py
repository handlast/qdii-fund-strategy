"""遗传编程因子挖掘：对已注册因子做加减乘除组合，5种IC验算。

用gplearn SymbolicTransformer搜索因子组合空间，找到IC更高的复合因子。
验证用5种IC方法（spearman/kendall/pearson/ols/mi）防假IC。

用法：
    python scripts/gp_factor_mine.py
    python scripts/gp_factor_mine.py --generations 30 --population 500
    python scripts/gp_factor_mine.py --base nav+tsfresh --top 20
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import numpy as np
import pandas as pd

from core.factor_promotion import stable_candidate_id
from scipy.stats import spearmanr, kendalltau, pearsonr
from sklearn.linear_model import LinearRegression
from sklearn.feature_selection import mutual_info_regression
from core.config import DATA_DIR
from core.factor_utils import NAV_DIR, compute_nav_factors

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

OUT_DIR = DATA_DIR / "factor" / "gp"


# ── 数据加载 ──────────────────────────────────────────────────────────────────

def load_tsfresh_features() -> pd.DataFrame:
    """加载tsfresh特征矩阵（已注册的360个）。"""
    feat_file = DATA_DIR / "factor" / "tsfresh" / "tsfresh_features.csv"
    if not feat_file.exists():
        return pd.DataFrame()
    df = pd.read_csv(feat_file, index_col=0)
    df.index = df.index.astype(str).str.zfill(6)
    return df


def load_tsfresh_raw_features() -> pd.DataFrame:
    """加载tsfresh原始特征矩阵（全部736个）。"""
    feat_file = DATA_DIR / "factor" / "tsfresh" / "tsfresh_features_raw.csv"
    if not feat_file.exists():
        return pd.DataFrame()
    df = pd.read_csv(feat_file, index_col=0)
    df.index = df.index.astype(str).str.zfill(6)
    return df


def compute_nav_factor_matrix(min_nav: int = 252) -> pd.DataFrame:
    """计算所有基金的NAV因子矩阵。"""
    frames: dict[str, pd.Series] = {}
    for f in NAV_DIR.glob("*.csv"):
        code = f.stem
        try:
            df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
            if len(df) >= min_nav:
                frames[code] = df.set_index("date")["nav"]
        except Exception:
            continue

    if not frames:
        return pd.DataFrame()

    nav_wide = pd.DataFrame(frames).sort_index().ffill()
    log.info("  NAV宽表: %d 日期 × %d 基金", *nav_wide.shape)

    # 逐基金计算因子
    factor_dict: dict[str, dict[str, float]] = {}
    for i, code in enumerate(nav_wide.columns):
        nav_arr = nav_wide[code].dropna().values.astype(float)
        factors = compute_nav_factors(nav_arr, min_nav=min_nav)
        if factors:
            factor_dict[code] = factors
        if (i + 1) % 500 == 0:
            log.info("  NAV因子进度: %d/%d", i + 1, len(nav_wide.columns))

    result = pd.DataFrame(factor_dict).T
    result.index.name = "fund_code"
    log.info("  NAV因子矩阵: %d 基金 × %d 因子", *result.shape)
    return result




def select_uncorrelated_features(
    features: pd.DataFrame,
    ic_results: dict[str, dict[str, float]],
    top_n: int = 30,
    corr_threshold: float = 0.7,
) -> pd.DataFrame:
    """选择top N去相关特征（贪心法）。"""
    # 按|IC|排序
    ranked = sorted(
        ic_results.items(),
        key=lambda x: abs(x[1].get("mean_ic", 0)),
        reverse=True,
    )
    top_names = [name for name, _ in ranked if name in features.columns][:top_n * 3]

    if not top_names:
        return features.iloc[:, :top_n]

    # 贪心去相关
    selected: list[str] = []
    for name in top_names:
        if len(selected) >= top_n:
            break
        if not selected:
            selected.append(name)
            continue
        # 检查与已选特征的相关性
        corr_with_selected = features[selected].corrwith(features[name]).abs()
        if corr_with_selected.max() < corr_threshold:
            selected.append(name)

    log.info("  去相关: %d → %d 特征 (阈值=%.2f)", len(top_names), len(selected), corr_threshold)
    return features[selected]


def build_factor_matrix(
    base: str = "all",
    min_nav: int = 252,
    max_features: int = 30,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """构建因子矩阵和月度收益。

    Returns:
        (factor_matrix, monthly_returns) — factor_matrix: (funds, factors),
        monthly_returns: (months, funds) 每行是一个月的前瞻收益。
    """
    # 加载tsfresh
    if base in ("all", "tsfresh"):
        log.info("加载tsfresh特征...")
        tsfresh = load_tsfresh_features()
        if tsfresh.empty:
            tsfresh = load_tsfresh_raw_features()
        if not tsfresh.empty:
            log.info("  tsfresh: %d 基金 × %d 特征", *tsfresh.shape)
            # 去相关选择
            ic_file = DATA_DIR / "factor" / "tsfresh" / "tsfresh_ic_all.json"
            if ic_file.exists():
                ic_data = json.loads(ic_file.read_text(encoding="utf-8"))
                ic_results = ic_data.get("results", {})
                tsfresh = select_uncorrelated_features(tsfresh, ic_results, max_features)
        else:
            tsfresh = pd.DataFrame()
    else:
        tsfresh = pd.DataFrame()

    # 计算NAV因子
    if base in ("all", "nav"):
        log.info("计算NAV因子...")
        nav_factors = compute_nav_factor_matrix(min_nav)
    else:
        nav_factors = pd.DataFrame()

    # 合并
    frames = []
    if not nav_factors.empty:
        frames.append(nav_factors)
    if not tsfresh.empty:
        frames.append(tsfresh)

    if not frames:
        log.error("无因子数据")
        return pd.DataFrame(), pd.DataFrame()

    combined = pd.concat(frames, axis=1, join="inner")
    # 去除全NaN列和常数列
    combined = combined.dropna(axis=1, how="all")
    nunique = combined.nunique()
    const_cols = nunique[nunique <= 1].index.tolist()
    if const_cols:
        combined = combined.drop(columns=const_cols)

    log.info("合并因子矩阵: %d 基金 × %d 因子", *combined.shape)

    # 计算月度收益
    log.info("计算月度前瞻收益...")
    nav_wide = _load_nav_wide(min_nav)
    monthly_rets = _compute_monthly_panel(nav_wide, combined.index, forward_days=20)
    log.info("  %d 个月 × %d 基金", len(monthly_rets), len(combined.index))

    return combined, monthly_rets


def _load_nav_wide(min_nav: int = 252) -> pd.DataFrame:
    frames: dict[str, pd.Series] = {}
    for f in NAV_DIR.glob("*.csv"):
        code = f.stem
        try:
            df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
            if len(df) >= min_nav:
                frames[code] = df.set_index("date")["nav"]
        except Exception:
            continue
    return pd.DataFrame(frames).sort_index().ffill()


def _compute_monthly_panel(
    nav_wide: pd.DataFrame,
    fund_codes: pd.Index,
    forward_days: int = 20,
) -> list[tuple[pd.Timestamp, pd.Series]]:
    """计算月度前瞻收益面板。"""
    monthly = nav_wide.index.to_period("M").unique()
    month_ends: list[pd.Timestamp] = []
    for period in monthly:
        mask = nav_wide.index.to_period("M") == period
        if mask.any():
            month_ends.append(nav_wide.index[mask][-1])

    common_codes = fund_codes.intersection(nav_wide.columns)
    result: list[tuple[pd.Timestamp, pd.Series]] = []

    for dt in month_ends:
        if dt not in nav_wide.index:
            continue
        future_dates = nav_wide.index[nav_wide.index > dt]
        if forward_days > len(future_dates):
            continue
        fwd_dt = future_dates[forward_days - 1]
        cur = nav_wide.loc[dt, common_codes]
        fwd = nav_wide.loc[fwd_dt, common_codes]
        ret = (fwd / cur - 1).dropna()
        if len(ret) >= 30:
            result.append((dt, ret))

    return result


# ── 5种IC计算 ────────────────────────────────────────────────────────────────

def compute_5_ic(
    factor_values: np.ndarray,
    returns: np.ndarray,
    min_samples: int = 30,
) -> dict[str, float]:
    """计算5种IC方法。

    Returns:
        {spearman, kendall, pearson, ols, mi} IC值。
    """
    mask = np.isfinite(factor_values) & np.isfinite(returns)
    fv = factor_values[mask]
    ret = returns[mask]

    if len(fv) < min_samples:
        return {"spearman": 0, "kendall": 0, "pearson": 0, "ols": 0, "mi": 0}

    # 1. Spearman
    sp_ic, _ = spearmanr(fv, ret)
    sp_ic = float(sp_ic) if not np.isnan(sp_ic) else 0.0

    # 2. Kendall
    kt_ic, _ = kendalltau(fv, ret)
    kt_ic = float(kt_ic) if not np.isnan(kt_ic) else 0.0

    # 3. Pearson
    pr_ic, _ = pearsonr(fv, ret)
    pr_ic = float(pr_ic) if not np.isnan(pr_ic) else 0.0

    # 4. OLS
    X = fv.reshape(-1, 1)
    lr = LinearRegression().fit(X, ret)
    ols_ic = float(lr.coef_[0]) if not np.isnan(lr.coef_[0]) else 0.0

    # 5. Mutual Information
    try:
        mi_val = mutual_info_regression(fv.reshape(-1, 1), ret, random_state=42)
        mi_ic = float(mi_val[0]) if not np.isnan(mi_val[0]) else 0.0
    except Exception:
        mi_ic = 0.0

    return {
        "spearman": round(sp_ic, 6),
        "kendall": round(kt_ic, 6),
        "pearson": round(pr_ic, 6),
        "ols": round(ols_ic, 6),
        "mi": round(mi_ic, 6),
    }


def validate_factor_5ic(
    factor_values: pd.Series,
    monthly_panel: list[tuple[pd.Timestamp, pd.Series]],
) -> dict[str, object]:
    """用5种IC方法验证因子。"""
    all_ics: dict[str, list[float]] = {
        "spearman": [], "kendall": [], "pearson": [], "ols": [], "mi": [],
    }

    for dt, rets in monthly_panel:
        common = factor_values.index.intersection(rets.index)
        if len(common) < 30:
            continue
        fv = factor_values.loc[common].values
        ret = rets.loc[common].values
        ics = compute_5_ic(fv, ret)
        for method, val in ics.items():
            if val != 0:
                all_ics[method].append(val)

    result: dict[str, object] = {}
    for method, vals in all_ics.items():
        if vals:
            arr = np.array(vals)
            result[f"{method}_mean"] = round(float(arr.mean()), 6)
            result[f"{method}_icir"] = round(
                float(arr.mean() / arr.std()) if arr.std() > 1e-10 else 0.0, 4
            )
            result[f"{method}_positive_pct"] = round(float((arr > 0).mean()), 4)
        else:
            result[f"{method}_mean"] = 0.0
            result[f"{method}_icir"] = 0.0
            result[f"{method}_positive_pct"] = 0.0

    result["n_months"] = len([v for v in all_ics["spearman"] if v != 0])
    return result


# ── GP因子挖掘 ────────────────────────────────────────────────────────────────

def run_gp_mining(
    factor_matrix: pd.DataFrame,
    monthly_panel: list[tuple[pd.Timestamp, pd.Series]],
    n_generations: int = 20,
    population_size: int = 300,
    n_components: int = 10,
    parsimony_coefficient: float = 0.01,
    max_samples: float = 0.9,
) -> list[dict]:
    """用gplearn遗传编程挖掘因子组合。

    Returns:
        GP发现的因子列表，每个有表达式、IC、5种验证结果。
    """
    from gplearn.genetic import SymbolicTransformer
    from gplearn.functions import make_function

    # 自定义安全除法
    def _safe_div(x, y):
        with np.errstate(divide="ignore", invalid="ignore"):
            result = np.where(np.abs(y) > 1e-10, x / y, 0.0)
        return result

    def _safe_log(x):
        with np.errstate(divide="ignore", invalid="ignore"):
            result = np.where(x > 1e-10, np.log(x), 0.0)
        return result

    def _safe_sqrt(x):
        with np.errstate(divide="ignore", invalid="ignore"):
            result = np.where(x >= 0, np.sqrt(np.abs(x)), 0.0)
        return result

    protected_div = make_function(function=_safe_div, name="div", arity=2)
    protected_log = make_function(function=_safe_log, name="log", arity=1)
    protected_sqrt = make_function(function=_safe_sqrt, name="sqrt", arity=1)

    # 准备训练数据：所有月度截面合并
    log.info("准备GP训练数据...")
    X_list: list[np.ndarray] = []
    y_list: list[np.ndarray] = []

    for dt, rets in monthly_panel:
        common = factor_matrix.index.intersection(rets.index)
        if len(common) < 30:
            continue
        X_month = factor_matrix.loc[common].values
        y_month = rets.loc[common].values
        # 去除NaN行
        mask = np.all(np.isfinite(X_month), axis=1) & np.isfinite(y_month)
        if mask.sum() >= 30:
            X_list.append(X_month[mask])
            y_list.append(y_month[mask])

    if not X_list:
        log.error("无有效训练数据")
        return []

    X = np.vstack(X_list)
    y = np.concatenate(y_list)
    feature_names = list(factor_matrix.columns)
    log.info("  训练集: %d 样本 × %d 特征", X.shape[0], X.shape[1])

    # 运行GP
    log.info("开始GP挖掘 (generations=%d, population=%d)...",
             n_generations, population_size)
    t0 = time.time()

    gp = SymbolicTransformer(
        generations=n_generations,
        population_size=population_size,
        hall_of_fame=population_size // 2,
        n_components=n_components,
        function_set=["add", "sub", "mul", protected_div, protected_log, protected_sqrt],
        parsimony_coefficient=parsimony_coefficient,
        max_samples=max_samples,
        tournament_size=20,
        init_depth=(2, 6),
        metric="spearman",
        low_memory=True,
        n_jobs=1,  # Windows兼容
        verbose=1,
        random_state=42,
    )

    gp.fit(X, y)
    elapsed = time.time() - t0
    log.info("GP完成: %.1fs, 找到 %d 个因子", elapsed, len(gp))

    # 提取GP因子并验证
    results: list[dict] = []
    for i, program in enumerate(gp):
        log.info("  验证GP因子 #%d: %s", i + 1, str(program)[:80])
        # 用GP表达式计算每个基金的因子值（在原始因子矩阵上执行）
        try:
            factor_vals = program.execute(factor_matrix.values)
            if not np.all(np.isfinite(factor_vals)):
                # 替换NaN/Inf为0
                factor_vals = np.where(np.isfinite(factor_vals), factor_vals, 0.0)
            factor_series = pd.Series(factor_vals, index=factor_matrix.index)

            # 5种IC验证
            validation = validate_factor_5ic(factor_series, monthly_panel)

            results.append({
                "rank": i + 1,
                "expression": str(program),
                "depth": program.depth_,
                "length": program.length_,
                **validation,
            })
        except Exception as e:
            log.warning("  GP因子 #%d 执行失败: %s", i + 1, e)

    # 按spearman IC排序
    results.sort(key=lambda x: abs(x.get("spearman_mean", 0)), reverse=True)
    return results


# ── 注册 ──────────────────────────────────────────────────────────────────────

def register_gp_factors(
    results: list[dict],
    min_ic_methods: int = 3,
    min_abs_ic: float = 0.02,
) -> list[dict]:
    """筛选 GP 候选；这里只生成待审核记录，不写正式注册表。

    要求至少min_ic_methods种IC方法的|IC| >= min_abs_ic。
    """
    registered: list[dict] = []
    for r in results:
        # 检查5种IC方法
        valid_methods = 0
        for method in ["spearman", "kendall", "pearson", "ols", "mi"]:
            ic_val = abs(r.get(f"{method}_mean", 0))
            if ic_val >= min_abs_ic:
                valid_methods += 1

        if valid_methods >= min_ic_methods:
            expression = str(r["expression"])
            factor_id = stable_candidate_id(expression)
            direction = 1 if r.get("spearman_mean", 0) >= 0 else -1
            registered.append({
                "factor_id": factor_id,
                "candidate_id": factor_id,
                "expression": expression,
                "direction": direction,
                "depth": r["depth"],
                "length": r["length"],
                "n_months": r["n_months"],
                "valid_ic_methods": valid_methods,
                "status": "candidate",
                "decision": "pending",
                "evidence_scope": "in_sample_ic_only",
                "promotion_blockers": ["oos_validation_missing"],
                **{k: v for k, v in r.items()
                   if k in ["spearman_mean", "spearman_icir", "spearman_positive_pct",
                            "kendall_mean", "kendall_icir",
                            "pearson_mean", "pearson_icir",
                            "ols_mean", "ols_icir",
                            "mi_mean", "mi_icir"]},
            })

    return registered


# ── 保存 ──────────────────────────────────────────────────────────────────────

def save_results(
    all_results: list[dict],
    registered: list[dict],
    out_dir: Path,
) -> None:
    """保存GP挖掘结果。"""
    out_dir.mkdir(parents=True, exist_ok=True)

    # 全部结果
    all_file = out_dir / "gp_all_results.json"
    all_file.write_text(
        json.dumps({
            "mined_at": pd.Timestamp.now().isoformat(),
            "n_total": len(all_results),
            "results": all_results,
        }, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    log.info("全量结果: %s (%d个)", all_file, len(all_results))

    # 注册的因子
    reg_file = out_dir / "gp_registry.json"
    reg_file.write_text(
        json.dumps({
            "mined_at": pd.Timestamp.now().isoformat(),
            "n_registered": len(registered),
            "n_candidates": len(registered),
            "registration_status": "pending_review",
            "research_only": True,
            "production_allowed": False,
            "gate_unlock": False,
            "factors": {r["factor_id"]: r for r in registered},
        }, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    log.info("注册因子: %s (%d个)", reg_file, len(registered))


# ── 主函数 ────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="GP因子挖掘")
    parser.add_argument("--base", default="tsfresh", choices=["all", "nav", "tsfresh"],
                        help="基础因子来源")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--max-features", type=int, default=30, help="去相关后最大特征数")
    parser.add_argument("--generations", type=int, default=20, help="GP代数")
    parser.add_argument("--population", type=int, default=300, help="GP种群大小")
    parser.add_argument("--top", type=int, default=10, help="GP输出因子数")
    parser.add_argument("--min-ic-methods", type=int, default=3, help="最少IC方法数")
    parser.add_argument("--min-abs-ic", type=float, default=0.02, help="最低|IC|阈值")
    args = parser.parse_args()

    t0 = time.time()
    log.info("=" * 60)
    log.info("GP因子挖掘 (base=%s, generations=%d, population=%d)",
             args.base, args.generations, args.population)
    log.info("=" * 60)

    # 1. 构建因子矩阵
    factor_matrix, monthly_panel = build_factor_matrix(args.base, args.min_nav, args.max_features)
    if factor_matrix.empty:
        log.error("无因子数据")
        sys.exit(1)

    # 2. GP挖掘
    results = run_gp_mining(
        factor_matrix, monthly_panel,
        n_generations=args.generations,
        population_size=args.population,
        n_components=args.top,
    )
    if not results:
        log.error("GP未找到有效因子")
        sys.exit(1)

    # 3. 注册
    registered = register_gp_factors(
        results, args.min_ic_methods, args.min_abs_ic,
    )

    # 4. 保存
    save_results(results, registered, OUT_DIR)

    # 5. 打印
    log.info("\n%s", "=" * 100)
    log.info("  GP因子挖掘结果")
    log.info("%s", "=" * 100)
    log.info("  %-8s %-60s %8s %8s %8s %8s %8s %4s",
             "ID", "Expression", "Spearman", "Kendall", "Pearson", "OLS", "MI", "方法数")
    log.info("  %s", "-" * 120)

    for r in registered[:20]:
        log.info("  %-8s %-60s %+8.4f %+8.4f %+8.4f %+8.4f %+8.4f %4d",
                 r["factor_id"],
                 r["expression"][:58],
                 r.get("spearman_mean", 0),
                 r.get("kendall_mean", 0),
                 r.get("pearson_mean", 0),
                 r.get("ols_mean", 0),
                 r.get("mi_mean", 0),
                 r.get("valid_ic_methods", 0))

    elapsed = time.time() - t0
    log.info("\n完成: %.1fs, %d GP因子, %d 注册", elapsed, len(results), len(registered))


if __name__ == "__main__":
    main()
