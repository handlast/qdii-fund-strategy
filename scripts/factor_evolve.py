"""遗传编程因子挖掘：用gplearn自动搜索二阶因子组合。

输入：一阶因子（NAV 30个）作为终端节点
输出：进化出的高IC因子表达式，注册到因子注册表，保留演化轨迹

用法：
    python scripts/factor_evolve.py --generations 50 --population 500
    python scripts/factor_evolve.py --generations 50 --population 500 --register
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import sys
from datetime import date as _date
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_utils import ALL_FACTOR_DIRECTION, compute_nav_factors, load_universe

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger(__name__)

NAV_DIR = DATA_DIR / "historical" / "nav"
OUT_DIR = DATA_DIR / "factor" / "evolved"
HISTORY_FILE = OUT_DIR / "evolution_history.jsonl"


def stable_factor_name(expression: str) -> str:
    """Return a process-independent identifier for an evolved expression."""
    digest = hashlib.sha256(str(expression).encode("utf-8")).hexdigest()[:12]
    return f"evolved_{digest}"


# ── 数据准备 ──────────────────────────────────────────────────────────────────


def build_factor_matrix(
    pool: str = "all",
    min_nav: int = 252,
    forward_days: int = 20,
    max_months: int = 0,
) -> tuple[pd.DataFrame, pd.Series, list[str]]:
    """构建截面因子矩阵X和前向收益率y。

    每行 = (基金, 月末日期)，y = 该基金前向收益。
    """
    universe = load_universe()
    pool_codes = (
        list(universe.keys()) if pool == "all"
        else [c for c, p in universe.items() if p == pool]
    )

    nav_data: dict[str, pd.DataFrame] = {}
    for code in pool_codes:
        f = NAV_DIR / f"{code}.csv"
        if f.exists():
            try:
                df = pd.read_csv(f, parse_dates=["date"]).sort_values("date")
                if len(df) >= min_nav:
                    nav_data[code] = df
            except Exception:
                continue

    if not nav_data:
        log.error("无基金数据")
        return pd.DataFrame(), pd.Series(), []

    log.info("加载 %d 只基金", len(nav_data))

    frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()

    dates = nav_wide.index
    monthly = dates.to_period("M").unique()
    monthly_dates = []
    for period in monthly:
        mask = dates.to_period("M") == period
        if mask.any():
            monthly_dates.append(dates[mask][-1])
    start = nav_wide.index[min(min_nav, len(nav_wide) - 1)]
    monthly_dates = [d for d in monthly_dates if d >= start]
    if max_months > 0:
        monthly_dates = monthly_dates[-max_months:]

    factor_names = list(compute_nav_factors(np.ones(300)).keys())
    all_rows = []
    all_returns = []

    for dt in monthly_dates:
        dt_idx = nav_wide.index.get_loc(dt)
        if dt_idx + forward_days >= len(nav_wide):
            continue

        for code, df in nav_data.items():
            mask = df["date"] <= dt
            if mask.sum() < min_nav:
                continue
            as_of = int(mask.sum()) - 1
            nav_arr = df["nav"].values[:as_of + 1].astype(float)

            factors = compute_nav_factors(nav_arr)
            if not factors:
                continue

            cur_nav = nav_wide.loc[dt, code] if code in nav_wide.columns else None
            fwd_dt = nav_wide.index[dt_idx + forward_days]
            fwd_nav = nav_wide.loc[fwd_dt, code] if code in nav_wide.columns else None
            if cur_nav is None or fwd_nav is None or cur_nav <= 0:
                continue

            row: dict[str, float] = {}
            for fname in factor_names:
                try:
                    value = float(factors.get(fname))
                except (TypeError, ValueError):
                    value = float("nan")
                if not np.isfinite(value):
                    row = {}
                    break
                row[fname] = value
            if len(row) != len(factor_names):
                continue
            all_rows.append(row)
            all_returns.append(float(fwd_nav / cur_nav - 1))

    if not all_rows:
        log.error("无有效截面数据")
        return pd.DataFrame(), pd.Series(), []

    X = pd.DataFrame(all_rows)
    y = pd.Series(all_returns, name="fwd_return")

    valid = np.isfinite(y.values)
    X = X[valid]
    y = y[valid]
    finite_rows = np.isfinite(X.to_numpy(dtype=float)).all(axis=1)
    X = X.loc[finite_rows]
    y = y.loc[X.index]
    log.info("截面因子矩阵: %d 行 × %d 因子 (%d 基金 × %d 月)",
             X.shape[0], X.shape[1], len(nav_data), len(monthly_dates))
    return X, y, factor_names


# ── 遗传编程挖掘 ─────────────────────────────────────────────────────────────


def evolve_factors(
    X: pd.DataFrame,
    y: pd.Series,
    factor_names: list[str],
    generations: int = 30,
    population: int = 500,
    tournament_size: int = 20,
    init_depth: tuple[int, int] = (2, 6),
    p_crossover: float = 0.7,
    p_subtree_mutation: float = 0.1,
    p_hoist_mutation: float = 0.05,
    p_point_mutation: float = 0.1,
    max_samples: float = 0.9,
    parsimony_coefficient: float = 0.01,
    n_jobs: int = -1,
    random_state: int = 42,
) -> tuple[list[dict], list[dict]]:
    """用gplearn遗传编程进化因子表达式。

    直接用 prog.execute() 计算值和IC，不做字符串eval。

    Returns:
        (results, trajectory)
        results: 去重后的候选因子 [{expression, depth, length, fitness, eval_ic, p_value, abs_ic, direction, column_map}]
        trajectory: 每代最佳 [{gen, best_fitness, best_expr, avg_length}]
    """
    from gplearn.genetic import SymbolicTransformer

    log.info("开始遗传编程进化 (gen=%d, pop=%d)...", generations, population)

    st = SymbolicTransformer(
        population_size=population,
        generations=generations,
        tournament_size=tournament_size,
        init_depth=init_depth,
        function_set=["add", "sub", "mul", "div", "sqrt", "log", "neg", "abs", "max", "min"],
        p_crossover=p_crossover,
        p_subtree_mutation=p_subtree_mutation,
        p_hoist_mutation=p_hoist_mutation,
        p_point_mutation=p_point_mutation,
        max_samples=max_samples,
        parsimony_coefficient=parsimony_coefficient,
        hall_of_fame=100,
        n_components=50,
        metric="spearman",
        n_jobs=n_jobs,
        random_state=random_state,
        verbose=1,
    )

    st.fit(X, y)

    y_arr = y.values
    X_vals = X.values

    # 用 execute() 直接计算每个 program
    results = []
    seen = set()
    for prog in st._best_programs:
        expr = str(prog)
        if expr in seen:
            continue
        seen.add(expr)
        if prog.fitness_ <= 0.005:
            continue

        try:
            vals = prog.execute(X_vals)
            finite = np.isfinite(vals) & np.isfinite(y_arr)
            if finite.sum() < 3:
                continue
            valid_vals = vals[finite]
            valid_y = y_arr[finite]
            if np.std(valid_vals) < 1e-10 or np.std(valid_y) < 1e-10:
                continue
            ic, pval = spearmanr(valid_vals, valid_y)
            if not np.isfinite(ic):
                continue

            # 解析表达式中用到的因子列
            used_cols = []
            for i, col in enumerate(factor_names):
                if f"X{i}" in expr:
                    used_cols.append(col)

            results.append({
                "expression": expr,
                "depth": prog.depth_,
                "length": prog.length_,
                "fitness": round(float(prog.fitness_), 6),
                "eval_ic": round(float(ic), 6),
                "p_value": round(float(pval), 6),
                "abs_ic": round(abs(float(ic)), 6),
                "direction": 1 if ic > 0 else -1,
                "used_factors": used_cols,
            })
        except Exception as e:
            log.debug("execute失败: %s -> %s", expr[:60], e)
            continue

    results.sort(key=lambda x: x["abs_ic"], reverse=True)

    # 提取进化轨迹
    trajectory = []
    if hasattr(st, 'run_details_'):
        details = st.run_details_
        for gen in range(len(details.get('best_fitness', []))):
            entry = {
                "gen": gen,
                "best_fitness": round(float(details['best_fitness'][gen]), 6),
            }
            if 'best_length' in details:
                entry["best_length"] = int(details['best_length'][gen])
            if 'mean_fitness' in details:
                entry["avg_fitness"] = round(float(details['mean_fitness'][gen]), 6)
            trajectory.append(entry)

    log.info("进化完成: %d 个候选因子", len(results))
    return results, trajectory


# ── 保存 ─────────────────────────────────────────────────────────────────────


def save_evolved_factors(
    factors: list[dict],
    trajectory: list[dict],
    args: argparse.Namespace,
) -> Path:
    """保存进化结果 + 追加历史轨迹。"""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    today = _date.today().isoformat()

    # 本次结果
    out = {
        "date": today,
        "config": {
            "generations": args.generations,
            "population": args.population,
            "pool": args.pool,
            "forward": args.forward,
            "parsimony": args.parsimony,
        },
        "factors": factors,
        "trajectory": trajectory,
    }
    out_file = OUT_DIR / f"evolved_{today}.json"
    out_file.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("保存: %s (%d 因子)", out_file, len(factors))

    # 追加到历史轨迹 (JSONL)
    history_entry = {
        "date": today,
        "config": out["config"],
        "top_factor": factors[0] if factors else None,
        "factor_count": len(factors),
        "trajectory_summary": {
            "first_gen_best": trajectory[0]["best_fitness"] if trajectory else 0,
            "last_gen_best": trajectory[-1]["best_fitness"] if trajectory else 0,
            "generations": len(trajectory),
        },
    }
    with open(HISTORY_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(history_entry, ensure_ascii=False) + "\n")
    log.info("追加历史: %s", HISTORY_FILE)

    return out_file


# ── 注册 ─────────────────────────────────────────────────────────────────────


def register_evolved_factors(
    factors: list[dict],
    ic_threshold: float = 0.02,
) -> int:
    """将进化因子注册到因子注册表和因子方向表。

    注册到：
    1. core.factor_registry (FactorDef)
    2. core.factor_utils.ALL_FACTOR_DIRECTION (方向映射)
    3. ic_engine.build_nav_factor_panels (自动发现)
    """
    from core.factor_registry import FactorDef, get_registry

    registry = get_registry()
    count = 0
    for f in factors:
        abs_ic = f.get("abs_ic", 0)
        if abs_ic < ic_threshold:
            continue

        expr = f["expression"]
        # 用表达式哈希作为唯一名称，避免重复
        name = stable_factor_name(expr)

        if name in registry:
            continue

        direction = f.get("direction", 1)
        registry[name] = FactorDef(
            name=name,
            source="evolved",
            direction=direction,
            computation=f"gplearn: {expr}",
            category="evolved",
            mean_ic=f.get("eval_ic", 0),
            icir=0.0,
            positive_pct=0.0,
        )

        # 也注册到方向映射
        ALL_FACTOR_DIRECTION[name] = direction

        count += 1
        log.info("  注册: %s (IC=%+.4f) <- %s", name, f.get("eval_ic", 0), expr[:80])

    log.info("注册 %d 个进化因子 (|IC|>=%s)", count, ic_threshold)
    return count


# ── CLI ──────────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="遗传编程因子挖掘")
    parser.add_argument("--pool", default="all", help="基金池")
    parser.add_argument("--forward", type=int, default=20, help="前瞻天数")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--generations", type=int, default=30, help="进化代数")
    parser.add_argument("--population", type=int, default=500, help="种群大小")
    parser.add_argument("--top-n", type=int, default=30, help="打印前N个")
    parser.add_argument("--ic-threshold", type=float, default=0.02, help="注册最小|IC|阈值")
    parser.add_argument("--register", action="store_true", help="注册到因子注册表")
    parser.add_argument("--max-months", type=int, default=0, help="最多用近N个月(0=全部)")
    parser.add_argument("--parsimony", type=float, default=0.001, help="简约系数(越小越鼓励复杂)")
    args = parser.parse_args()

    X, y, factor_names = build_factor_matrix(args.pool, args.min_nav, args.forward, args.max_months)
    if X.empty:
        return

    results, trajectory = evolve_factors(
        X, y, factor_names,
        generations=args.generations,
        population=args.population,
        parsimony_coefficient=args.parsimony,
    )

    # 打印进化轨迹
    if trajectory:
        print(f"\n{'='*80}")
        print(f"  进化轨迹 ({len(trajectory)} 代)")
        print(f"{'='*80}")
        for t in trajectory:
            bar = "#" * int(t["best_fitness"] * 200)
            print(f"  Gen {t['gen']:3d}  best={t['best_fitness']:.4f}  avg={t.get('avg_fitness',0):.4f}  len={t.get('best_length',0):3d}  {bar}")

    # 打印结果
    print(f"\n{'='*80}")
    print(f"  进化因子 Top {min(args.top_n, len(results))}")
    print(f"{'='*80}")
    for i, f in enumerate(results[:args.top_n], 1):
        print(f"  {i:2d}. |IC|={f['abs_ic']:.4f}  depth={f['depth']}  len={f['length']}")
        print(f"      {f['expression'][:100]}")
        print(f"      因子: {', '.join(f['used_factors'][:5])}")

    save_evolved_factors(results, trajectory, args)

    if args.register:
        n = register_evolved_factors(results, args.ic_threshold)
        print(f"\n  已注册 {n} 个进化因子")


if __name__ == "__main__":
    main()
