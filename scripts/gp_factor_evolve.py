"""遗传编程(GP)因子表达式进化：用gplearn进化数学表达式树，挖掘非线性组合因子。

与 ga_factor_combine.py（权重优化）不同，本脚本通过 +,-,×,÷,sqrt,log,abs,neg
组合原始因子，进化出新的数学表达式作为自定义因子。

口径（2026-08 起）：
- 候选因子与方向来自注册表 + IC 文件合并（load_ga_candidates），仅可计算家族。
- 评估池默认 approved（与 IC 文件同口径），--pool all 退回旧逻辑。
- forward 为 T+0 月末口径：因子只用 <=t 的 NAV，收益 nav[t+20]/nav[t]-1，
  无未来信息；与回测框架月度口径一致。
- 多种子（--seeds "7,42,2024"）：每窗口跑多随机种子 GP，按表达式合并去重，
  作为窗口内多样性约束（同窗口重复表达式只计一次，top3/跨窗口计数不再被
  收敛重复项淹没）。

用法：
    python scripts/gp_factor_evolve.py
    python scripts/gp_factor_evolve.py --top-n 8 --gen 20 --pop 1000 --max-funds 300
    python scripts/gp_factor_evolve.py --seeds "7,42,2024"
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
from gplearn.genetic import SymbolicTransformer
from scipy.stats import spearmanr

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.config import DATA_DIR
from core.factor_promotion import build_review_manifest
from core.factor_utils import FACTOR_DIRECTION, NAV_DIR, compute_nav_factors
from core.ic_engine import compute_cross_section_ic_multi
from scripts.ga_factor_combine import (
    load_ga_candidates,
    load_nav_data,
    tsfresh_columns,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("gp_evolve")

CHECKPOINT_VERSION = 1


def _checkpoint_signature(
    factor_names: list[str],
    monthly_dates: list[pd.Timestamp],
    direction_map: dict[str, int],
    *,
    train_months: int,
    test_months: int,
    forward_days: int,
    pop_size: int,
    n_generations: int,
    seeds: list[int],
) -> str:
    payload = {
        "factor_names": factor_names,
        "monthly_dates": [str(value.date()) for value in monthly_dates],
        "direction_map": direction_map,
        "train_months": train_months,
        "test_months": test_months,
        "forward_days": forward_days,
        "pop_size": pop_size,
        "n_generations": n_generations,
        "seeds": seeds,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _write_checkpoint(
    path: Path,
    *,
    signature: str,
    completed_starts: set[int],
    all_expressions: list[dict],
    oos_details: list[dict],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "checkpoint_version": CHECKPOINT_VERSION,
        "signature": signature,
        "completed_starts": sorted(completed_starts),
        "all_expressions": all_expressions,
        "window_details": oos_details,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _load_checkpoint(path: Path, signature: str) -> tuple[set[int], list[dict], list[dict]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("checkpoint_version") != CHECKPOINT_VERSION:
        raise ValueError(f"unsupported GP checkpoint version: {path}")
    if payload.get("signature") != signature:
        raise ValueError(f"GP checkpoint does not match the requested run: {path}")
    return (
        {int(value) for value in payload.get("completed_starts", [])},
        list(payload.get("all_expressions", [])),
        list(payload.get("window_details", [])),
    )


# ── 因子预计算（复用 ga_factor_combine 的逻辑）──────────────────────────────


def _build_factor_panels(
    factor_names: list[str],
    nav_data: dict[str, pd.DataFrame],
    monthly_dates: list[pd.Timestamp],
) -> dict[pd.Timestamp, dict[str, dict[str, float]]]:
    """构建每月份每因子的截面值。返回 {date: {factor: {code: value}}}。"""
    from scripts.custom_factors import CUSTOM_FACTORS
    from scripts.ga_factor_combine import _batch_nav_factors

    _tsf_cols = tsfresh_columns()
    nav_factor_set = {f for f in factor_names if f not in _tsf_cols and not f.startswith("tsf_") and "." not in f}
    tsfresh_set = {f for f in factor_names if f in _tsf_cols or f.startswith("tsf_")}
    custom_factor_set = {f for f in nav_factor_set if f in CUSTOM_FACTORS}
    pure_nav_set = nav_factor_set - custom_factor_set
    custom_funcs = {name: func for name, (func, _dir) in CUSTOM_FACTORS.items() if name in custom_factor_set}

    # tsfresh 静态数据
    tsf_panel: dict[str, dict[str, float]] = {}
    if tsfresh_set:
        tsfresh_csv = DATA_DIR / "factor" / "tsfresh" / "tsfresh_features.csv"
        if tsfresh_csv.exists():
            tsf_df = pd.read_csv(tsfresh_csv, index_col=0)
            tsf_df.index = tsf_df.index.astype(str).str.zfill(6)
            for col in tsfresh_set:
                if col in tsf_df.columns:
                    tsf_panel[col] = tsf_df[col].dropna().to_dict()

    # 逐基金预计算
    panels: dict[pd.Timestamp, dict[str, dict[str, float]]] = {dt: {} for dt in monthly_dates}
    n_funds = len(nav_data)

    # Try loading from factor_panel_cache first
    _panel_cache_hit = False
    try:
        from core.factor_cache import get_cache
        _pc = get_cache()
        if _pc._data is not None and len(_pc._factors) > 0 and not _pc.is_stale():
            pc_factors = set(_pc.list_factors())
            if pure_nav_set.issubset(pc_factors):
                log.info("factor_cache HIT: loading %d NAV factors", len(pure_nav_set))
                date_strs = [str(dt) for dt in monthly_dates]
                extracted = _pc.extract_panel(list(nav_data.keys()), date_strs, sorted(pure_nav_set))
                for dt_str, dt_dict in extracted.items():
                    dt = pd.Timestamp(dt_str)
                    for fname, code_vals in dt_dict.items():
                        panels[dt].setdefault(fname, {}).update(code_vals)
                _panel_cache_hit = True
    except Exception:
        pass

    for fi, (code, df) in enumerate(nav_data.items()):
        if _panel_cache_hit and not custom_funcs:
            continue  # NAV factors already loaded from cache, no custom factors needed
        dates_arr = df["date"].values.astype("datetime64[ns]")
        nav_arr = df["nav"].values.astype(float)
        if len(nav_arr) < 60:
            continue

        dr_full = np.diff(nav_arr) / np.clip(nav_arr[:-1], 1e-10, None)
        peak_full = np.maximum.accumulate(nav_arr)
        dd_full = (nav_arr - peak_full) / np.clip(peak_full, 1e-10, None)

        month_indices = np.array([
            int(np.searchsorted(dates_arr, np.datetime64(dt, "ns"), side="right")) - 1
            for dt in monthly_dates
        ])
        valid_mask = month_indices >= 59
        valid_indices = month_indices[valid_mask]

        batch: dict[int, dict[str, float]] = {}
        if pure_nav_set and not _panel_cache_hit and len(valid_indices) > 0:
            batch = _batch_nav_factors(nav_arr, dr_full, dd_full, peak_full, valid_indices, needed=pure_nav_set)

        for dt, vi in zip([d for d, v in zip(monthly_dates, valid_mask) if v], valid_indices):
            vals: dict[str, float] = {}
            if pure_nav_set and int(vi) in batch:
                for fname in pure_nav_set:
                    if fname in batch[int(vi)]:
                        vals[fname] = batch[int(vi)][fname]
            if custom_funcs:
                # 直接用 nav 数组切片，避免 DataFrame copy
                vi_int = int(vi)
                nav_slice = nav_arr[:vi_int + 1]
                if len(nav_slice) >= 60:
                    for fname, func in custom_funcs.items():
                        try:
                            val = func(nav_slice)
                            if np.isfinite(val):
                                vals[fname] = float(val)
                        except Exception:
                            pass
            for fname, val in vals.items():
                panels[dt].setdefault(fname, {})[code] = val

        if (fi + 1) % 20 == 0 or fi + 1 == n_funds:
            print(f"  funds: {fi + 1}/{n_funds}", flush=True)

    # tsfresh 截面
    for fname, panel in tsf_panel.items():
        for dt in monthly_dates:
            panels[dt][fname] = panel

    return panels


def _build_xy(
    panels: dict[pd.Timestamp, dict[str, dict[str, float]]],
    nav_wide: pd.DataFrame,
    factor_names: list[str],
    monthly_dates: list[pd.Timestamp],
    forward_days: int = 20,
    direction_map: dict[str, int] | None = None,
) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """构建训练矩阵 X (n_samples, n_factors), y (n_samples,), fund_codes。"""
    if direction_map is None:
        direction_map = {}

    nav_index = nav_wide.index
    nav_values = nav_wide.values  # (n_dates, n_funds)
    fund_codes = list(nav_wide.columns)

    X_rows: list[np.ndarray] = []
    y_rows: list[float] = []

    for dt in monthly_dates:
        panel = panels.get(dt, {})
        if not panel:
            continue

        # forward return: 从 dt 后 forward_days 天的收益率
        dt_idx = nav_index.searchsorted(dt, side="left")
        fwd_idx = min(dt_idx + forward_days, len(nav_index) - 1)
        if fwd_idx <= dt_idx:
            continue

        nav_now = nav_values[dt_idx]  # (n_funds,)
        nav_fwd = nav_values[fwd_idx]
        fwd_ret = (nav_fwd - nav_now) / np.clip(nav_now, 1e-10, None)

        for fi, code in enumerate(fund_codes):
            row: list[float] = []
            valid = True
            for fname in factor_names:
                val = panel.get(fname, {}).get(code, np.nan)
                try:
                    finite_val = float(val)
                except (TypeError, ValueError):
                    finite_val = float("nan")
                if not np.isfinite(finite_val):
                    valid = False
                    break
                direction = direction_map.get(fname, 1)
                row.append(finite_val * direction)
            if valid and np.isfinite(fwd_ret[fi]):
                X_rows.append(row)
                y_rows.append(fwd_ret[fi])

    if not X_rows:
        return np.array([]), np.array([]), fund_codes

    return np.array(X_rows), np.array(y_rows), fund_codes


# ── GP 进化 ──────────────────────────────────────────────────────────────────


def run_gp(
    X_train: np.ndarray,
    y_train: np.ndarray,
    factor_names: list[str],
    pop_size: int = 1000,
    n_generations: int = 20,
    hall_of_fame: int = 30,
    n_components: int = 10,
    parsimony: float = 0.01,
    verbose: int = 1,
    random_state: int = 42,
    n_jobs: int = -1,
) -> tuple[list[str], list[float], SymbolicTransformer]:
    """运行gplearn进化，返回 (表达式列表, 适应度列表, fitted transformer)。

    random_state 固定时结果可复现；多种子调用方传入不同 seed 获取不同
    收敛轨迹。
    """
    gp = SymbolicTransformer(
        population_size=pop_size,
        generations=n_generations,
        hall_of_fame=hall_of_fame,
        n_components=n_components,
        tournament_size=20,
        function_set=("add", "sub", "mul", "div", "sqrt", "log", "abs", "neg"),
        metric="spearman",
        parsimony_coefficient=parsimony,
        p_crossover=0.9,
        p_subtree_mutation=0.01,
        p_hoist_mutation=0.01,
        p_point_mutation=0.01,
        p_point_replace=0.05,
        feature_names=factor_names,
        verbose=verbose,
        n_jobs=n_jobs,
        random_state=random_state,
    )
    gp.fit(X_train, y_train)

    expressions: list[str] = []
    fitnesses: list[float] = []
    for program in gp._best_programs:
        expressions.append(str(program))
        fitnesses.append(program.fitness_)

    return expressions, fitnesses, gp


# ── Walk-forward ──────────────────────────────────────────────────────────────


def walk_forward_gp(
    factor_names: list[str],
    nav_data: dict[str, pd.DataFrame],
    nav_wide: pd.DataFrame,
    monthly_dates: list[pd.Timestamp],
    direction_map: dict[str, int] | None = None,
    train_months: int = 24,
    test_months: int = 6,
    forward_days: int = 20,
    pop_size: int = 1000,
    n_generations: int = 20,
    stream: bool = True,
    seeds: list[int] | None = None,
    n_jobs: int = -1,
    checkpoint_path: Path | None = None,
    resume: bool = False,
) -> dict:
    """Walk-forward GP 因子进化。

    seeds：每窗口的随机种子列表（默认 [42]）。多种子时各 seed 独立进化，
    按表达式字符串合并去重（窗口内多样性约束）：同一表达式只保留一次，
    OOS IC 以该表达式实际计算值为准（同表达式在多种子下输出一致）。
    """
    seeds = seeds if seeds else [42]
    direction_map = {
        f: (direction_map or {}).get(f, FACTOR_DIRECTION.get(f, 1))
        for f in factor_names
    }

    log.info("Precomputing factor panels...")
    panels = _build_factor_panels(factor_names, nav_data, monthly_dates)

    # 过滤掉无数据的因子
    sample_dt = monthly_dates[-1]
    available = {f for f in factor_names if f in panels.get(sample_dt, {})}
    factor_names = [f for f in factor_names if f in available]
    direction_map = {f: direction_map[f] for f in factor_names}
    log.info("Available factors: %d / %d", len(factor_names), len(direction_map))

    signature = _checkpoint_signature(
        factor_names,
        monthly_dates,
        direction_map,
        train_months=train_months,
        test_months=test_months,
        forward_days=forward_days,
        pop_size=pop_size,
        n_generations=n_generations,
        seeds=seeds,
    )

    n_periods = len(monthly_dates)
    total_windows = max(1, (n_periods - train_months - test_months) // test_months + 1)

    all_expressions: list[dict] = []
    oos_details: list[dict] = []
    completed_starts: set[int] = set()
    if resume:
        if checkpoint_path is None or not checkpoint_path.exists():
            raise FileNotFoundError(f"GP checkpoint not found: {checkpoint_path}")
        completed_starts, all_expressions, oos_details = _load_checkpoint(
            checkpoint_path, signature
        )
        log.info("Resuming GP checkpoint: %d completed windows", len(completed_starts))
    window_idx = len(completed_starts)

    def checkpoint() -> None:
        if checkpoint_path is not None:
            _write_checkpoint(
                checkpoint_path,
                signature=signature,
                completed_starts=completed_starts,
                all_expressions=all_expressions,
                oos_details=oos_details,
            )

    for start_idx in range(0, n_periods - train_months - test_months + 1, test_months):
        if start_idx in completed_starts:
            continue
        train_dates = monthly_dates[start_idx:start_idx + train_months]
        test_dates = monthly_dates[start_idx + train_months:start_idx + train_months + test_months]

        if len(test_dates) < 3:
            completed_starts.add(start_idx)
            checkpoint()
            continue

        window_idx += 1
        log.info("Window %d/%d  train=%s~%s  test=%s~%s",
                 window_idx, total_windows,
                 train_dates[0].date(), train_dates[-1].date(),
                 test_dates[0].date(), test_dates[-1].date())

        # 训练集
        X_train, y_train, _ = _build_xy(
            panels, nav_wide, factor_names, train_dates, forward_days, direction_map)
        if len(X_train) < 100:
            log.warning("  Skipped: only %d training samples", len(X_train))
            completed_starts.add(start_idx)
            checkpoint()
            continue

        log.info("  Training: %d samples x %d factors", X_train.shape[0], X_train.shape[1])

        # 测试集：对每个表达式计算截面IC
        X_test, y_test, fund_codes = _build_xy(
            panels, nav_wide, factor_names, test_dates, forward_days, direction_map)
        if len(X_test) < 50:
            log.warning("  Skipped test: only %d samples", len(X_test))
            completed_starts.add(start_idx)
            checkpoint()
            continue

        # 多种子进化 + 按表达式合并去重（窗口内多样性约束）
        seed_results: dict[str, tuple[float, float]] = {}  # expr -> (train_fitness, oos_ic)
        for seed in seeds:
            expressions, fitnesses, gp = run_gp(
                X_train, y_train, factor_names,
                pop_size=pop_size, n_generations=n_generations, verbose=0,
                random_state=seed,
                n_jobs=n_jobs,
            )
            X_evolved = gp.transform(X_test)  # (n_test, n_components)
            for ci, expr in enumerate(expressions):
                if expr in seed_results:
                    continue  # 同表达式在多种子下输出一致，只保留一次
                evolved_vals = X_evolved[:, ci]
                finite = np.isfinite(evolved_vals) & np.isfinite(y_test)
                valid_values = evolved_vals[finite]
                valid_returns = y_test[finite]
                if len(valid_values) < 3 or np.std(valid_values) < 1e-10:
                    ic = 0.0
                else:
                    ic_val, _ = spearmanr(valid_values, valid_returns)
                    ic = float(ic_val) if np.isfinite(ic_val) else 0.0
                seed_results[expr] = (fitnesses[ci], ic)

        if not seed_results:
            log.warning("  Skipped: no expressions evolved")
            completed_starts.add(start_idx)
            checkpoint()
            continue
        expressions = list(seed_results.keys())
        fitnesses = [seed_results[e][0] for e in expressions]
        window_oos_ics = [seed_results[e][1] for e in expressions]

        # 窗口代表表达式按训练适应度选择（OOS 只评估、不参与选择，
        # 避免多候选下用测试集挑最优造成的选择偏差/未来函数）。
        best_fit = max(fitnesses) if fitnesses else 0.0
        best_idx = fitnesses.index(best_fit) if fitnesses else 0
        best_expr = expressions[best_idx] if best_idx < len(expressions) else "?"
        best_ic = window_oos_ics[best_idx] if best_idx < len(window_oos_ics) else 0.0
        if not np.isfinite(best_ic):
            best_ic = 0.0

        # top3 表达式
        ranked_exprs = sorted(
            zip(expressions, fitnesses, window_oos_ics),
            key=lambda x: x[1], reverse=True)
        top3 = [{
            "expression": e, "oos_ic": round(ic, 6),
            "fitness": round(f, 6), "complexity": e.count("("),
        } for e, f, ic in ranked_exprs[:3]]

        oos_details.append({
            "train_start": str(train_dates[0].date()),
            "train_end": str(train_dates[-1].date()),
            "test_start": str(test_dates[0].date()),
            "test_end": str(test_dates[-1].date()),
            "best_oos_ic": round(best_ic, 6),
            "best_expression": best_expr,
            "train_fitness": round(best_fit, 6),
            "all_oos_ics": [round(ic, 6) for ic in window_oos_ics],
            "top3_expressions": top3,
            "n_unique_expressions": len(expressions),
            "seeds": seeds,
        })

        # 收集所有表达式
        for ei, (expr, fit) in enumerate(zip(expressions, fitnesses)):
            all_expressions.append({
                "expression": expr,
                "train_fitness": round(fit, 6),
                "oos_ic": round(window_oos_ics[ei], 6) if ei < len(window_oos_ics) else 0.0,
                "window": window_idx,
                "complexity": expr.count("("),  # 粗略复杂度
            })

        completed_starts.add(start_idx)
        checkpoint()

        if stream:
            print(json.dumps({
                "type": "gp_window",
                "window": window_idx,
                "total_windows": total_windows,
                "test_start": str(test_dates[0].date()),
                "test_end": str(test_dates[-1].date()),
                "oos_ic": round(best_ic, 6),
                "fitness": round(best_fit, 6),
                "best_expression": best_expr,
                "n_expressions": len(expressions),
                "n_unique_expressions": len(expressions),
                "seeds": seeds,
                "top3_expressions": top3,
            }), flush=True)

    if not oos_details:
        log.warning("All windows skipped — no OOS results")

    # 汇总：找出现最多 + OOS IC 最高的表达式
    from collections import Counter
    expr_counter: Counter[str] = Counter()
    expr_oos: dict[str, list[float]] = {}
    expr_fit: dict[str, list[float]] = {}

    for e in all_expressions:
        expr = e["expression"]
        expr_counter[expr] += 1
        expr_oos.setdefault(expr, []).append(e["oos_ic"])
        expr_fit.setdefault(expr, []).append(e["train_fitness"])

    # 按平均 OOS IC 排序
    ranked = []
    for expr, count in expr_counter.items():
        avg_oos = np.mean(expr_oos[expr])
        avg_fit = np.mean(expr_fit[expr])
        # OOS IC decay: how much worse is OOS vs train
        decay = 0.0
        if abs(avg_fit) > 1e-6:
            decay = round(float((avg_fit - abs(avg_oos)) / abs(avg_fit)), 4)
        ranked.append({
            "expression": expr,
            "count": count,
            "avg_oos_ic": round(float(avg_oos), 6),
            "avg_train_fitness": round(float(avg_fit), 6),
            "complexity": expr.count("("),
            "ics": [round(float(x), 6) for x in expr_oos[expr]],
            "oos_decay": decay,
        })
    ranked.sort(key=lambda x: abs(x["avg_oos_ic"]), reverse=True)

    avg_oos = np.mean([d["best_oos_ic"] for d in oos_details]) if oos_details else 0
    pct_positive = (sum(1 for d in oos_details if d["best_oos_ic"] > 0) / len(oos_details) * 100) if oos_details else 0

    best_expr_str = ranked[0]["expression"] if ranked else ""
    best_expr_oos = ranked[0]["avg_oos_ic"] if ranked else 0.0

    result = {
        "n_windows": len(oos_details),
        "avg_oos_ic": round(float(avg_oos), 6),
        "pct_positive_oos": round(float(pct_positive), 1),
        "top_expressions": ranked[:20],
        "window_details": oos_details,
        "total_expressions_evolved": len(all_expressions),
        "n_unique_expressions": len(expr_counter),
        "n_seeds": len(seeds),
        "seeds": seeds,
        "factor_names": factor_names,
        "best_expression": best_expr_str,
        "best_oos_ic": round(float(best_expr_oos), 6),
        "window_selection": "train_fitness_only_oos_evaluation_only",
    }

    return result


# ── Main ──────────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="GP因子表达式进化")
    parser.add_argument("--ic-file", type=str, default="")
    parser.add_argument("--top-n", type=int, default=10)
    parser.add_argument("--min-n", type=int, default=20)
    parser.add_argument("--min-abs-ic", type=float, default=0.01)
    parser.add_argument("--source", type=str, default="")
    parser.add_argument("--forward", type=int, default=20)
    parser.add_argument("--train-months", type=int, default=24)
    parser.add_argument("--test-months", type=int, default=6)
    parser.add_argument("--min-nav", type=int, default=252)
    parser.add_argument("--max-funds", type=int, default=300)
    parser.add_argument("--pool", type=str, default="approved",
                        choices=["approved", "all"],
                        help="评估池：approved=来源身份池（与 IC 文件同口径，默认）；all=历史最长 top-N")
    parser.add_argument("--registry", type=str, default="",
                        help="注册表 JSON（默认 data/factor/registered_factors.json；传空禁用）")
    parser.add_argument("--pop", type=int, default=1000)
    parser.add_argument("--gen", type=int, default=20)
    parser.add_argument("--n-jobs", type=int, default=1,
                        help="每个GP进化任务的并行worker数（默认1，Windows更稳）")
    parser.add_argument("--seeds", type=str, default="42",
                        help="逗号分隔的随机种子列表，如 \"7,42,2024\"（默认 42）")
    parser.add_argument("--checkpoint", type=str, default="",
                        help="checkpoint路径；默认写入data/factor/ic")
    parser.add_argument("--resume", action="store_true",
                        help="从checkpoint继续，且要求运行参数与checkpoint一致")
    parser.add_argument("--stream", action="store_true", default=True)
    args = parser.parse_args()
    try:
        seeds = [int(s) for s in args.seeds.split(",") if s.strip()]
    except ValueError:
        log.error("Invalid --seeds: %s (expect comma-separated ints)", args.seeds)
        return
    if not seeds:
        seeds = [42]
    if args.n_jobs == 0:
        log.error("--n-jobs cannot be 0")
        return

    suffix = "_multiseed" if len(seeds) > 1 else ""
    out_dir = DATA_DIR / "factor" / "ic"
    checkpoint_path = Path(args.checkpoint) if args.checkpoint else (
        out_dir / f"gp_evolve_{_date.today()}{suffix}.checkpoint.json"
    )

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

    # 加载viable因子（IC 文件 + 注册表合并）
    registry_path = Path(args.registry) if args.registry else None
    viable = load_ga_candidates(
        ic_file, registry_path=registry_path,
        min_n=args.min_n, min_abs_ic=args.min_abs_ic, top_n=args.top_n,
        source_filter=args.source,
    )
    if not viable:
        log.error("No viable factors")
        return
    factor_names = [f["name"] for f in viable]
    log.info("Viable factors: %d", len(factor_names))
    for i, f in enumerate(factor_names):
        log.info("  %2d. %s", i + 1, f)

    # 加载NAV
    log.info("Loading NAV data (pool=%s)...", args.pool)
    nav_data = load_nav_data(args.min_nav, args.max_funds, pool=args.pool)
    frames = {c: df.set_index("date")["nav"] for c, df in nav_data.items()}
    nav_wide = pd.DataFrame(frames).sort_index().ffill()
    log.info("  Funds: %d", len(nav_data))

    # 月度日期
    dates = nav_wide.index
    monthly = dates.to_period("M").unique()
    monthly_dates: list[pd.Timestamp] = []
    for period in monthly:
        mask = dates.to_period("M") == period
        if mask.any():
            monthly_dates.append(dates[mask][-1])
    start = nav_wide.index[min(args.min_nav, len(nav_wide) - 1)]
    monthly_dates = [d for d in monthly_dates if d >= start]
    log.info("  Months: %d  (%s ~ %s)", len(monthly_dates),
             monthly_dates[0].date(), monthly_dates[-1].date())

    # GP walk-forward
    log.info("GP walk-forward  pop=%d  gen=%d  train=%dm  test=%dm  seeds=%s",
             args.pop, args.gen, args.train_months, args.test_months, seeds)
    result = walk_forward_gp(
        factor_names, nav_data, nav_wide, monthly_dates,
        direction_map={f["name"]: f["direction"] for f in viable},
        train_months=args.train_months, test_months=args.test_months,
        forward_days=args.forward, pop_size=args.pop, n_generations=args.gen,
        stream=args.stream, seeds=seeds, n_jobs=args.n_jobs,
        checkpoint_path=checkpoint_path, resume=args.resume,
    )

    # 输出结果
    log.info("=" * 60)
    log.info("RESULT  Windows: %d", result["n_windows"])
    log.info("  Avg OOS IC: %.4f", result["avg_oos_ic"])
    log.info("  Positive OOS: %.1f%%", result["pct_positive_oos"])
    log.info("  Total expressions evolved: %d", result["total_expressions_evolved"])
    log.info("Top expressions:")
    for i, e in enumerate(result["top_expressions"][:10]):
        log.info("  %2d. %s", i + 1, e["expression"])
        log.info("      OOS IC=%.4f  train=%.4f  count=%d  complexity=%d",
                 e["avg_oos_ic"], e["avg_train_fitness"], e["count"], e["complexity"])

    if args.stream:
        out = {
            "type": "ga_result",
            "mode": "gp",
            "date": str(_date.today()),
            "research_only": True,
            "production_allowed": False,
            "gate_unlock": False,
            "params": {
                "top_n": args.top_n,
                "pop": args.pop,
                "gen": args.gen,
                "train_months": args.train_months,
                "test_months": args.test_months,
                "max_funds": args.max_funds,
                "pool": args.pool,
                "registry": str(registry_path) if registry_path else None,
                "seeds": seeds,
                "n_jobs": args.n_jobs,
                "checkpoint": str(checkpoint_path),
            },
            "result": result,
        }
        print(json.dumps(out, ensure_ascii=False), flush=True)

    # 保存结果
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / f"gp_evolve_{_date.today()}{suffix}.json"
    out_data = {
        "date": str(_date.today()),
        "mode": "gp",
        "status": "research_only",
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
        "params": {
            "top_n": args.top_n, "pop": args.pop, "gen": args.gen,
            "train_months": args.train_months, "test_months": args.test_months,
            "forward": args.forward, "max_funds": args.max_funds,
            "pool": args.pool,
            "seeds": seeds,
            "n_jobs": args.n_jobs,
            "checkpoint": str(checkpoint_path),
        },
        "result": result,
    }
    out_file.write_text(json.dumps(out_data, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("Saved: %s", out_file)

    # GP 结果自动生成待审核清单；这一步不注册因子，也不改变 Gate。
    review_file = out_dir / f"gp_review_{_date.today()}{suffix}.json"
    review = build_review_manifest(out_data, source_path=out_file)
    review_file.write_text(
        json.dumps(review, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    log.info("Review manifest: %s (%d candidates)", review_file, review["candidate_count"])


if __name__ == "__main__":
    main()
