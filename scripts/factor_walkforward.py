"""Walk-Forward因子回测：对注册因子做滚动窗口选基回测。

测试多种权重方案在5年历史上的实际收益，消除存活偏差。
训练窗口12个月，测试窗口3个月，滚动推进。

用法：
    python scripts/factor_walkforward.py
    python scripts/factor_walkforward.py --train 12 --test 3 --top 10
    python scripts/factor_walkforward.py --scheme all
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import numpy as np
import pandas as pd
from core.config import DATA_DIR
from core.factor_utils import (
    NAV_DIR,
    ALL_FACTOR_DIRECTION,
    compute_nav_factors,
    load_nav_data as _load_nav_data,
)
from core.metrics import NavBasisError, ensure_homogeneous_nav_basis, resolve_nav_basis

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)

OUT_DIR = DATA_DIR / "factor" / "walkforward"
_GATE_SNAPSHOT = {
    "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
    "gate_unlock": False,
    "production_allowed": False,
}


def _safe_float(v: float, default: float = 0.0) -> float:
    """NaN/Inf → default，用于JSON序列化前的清理。"""
    return default if not math.isfinite(v) else v


def _research_nav_series(df: pd.DataFrame, code: str) -> pd.Series:
    attrs = df.attrs if isinstance(df.attrs, dict) else {}
    selected = dict(attrs.get("return_nav_selection") or {})
    declared = str(selected.get("return_basis") or "")
    declared = {
        "adjusted_nav": "adjusted_nav_research_candidate",
        "acc_nav": "acc_nav_research_only",
        "unit_nav_unadjusted": "unit_nav_unadjusted_research_only",
        "unit_nav_unadjusted_research_only": "unit_nav_unadjusted_research_only",
    }.get(declared, declared)
    if not declared:
        raise NavBasisError(f"{code}: missing explicit return_nav_selection metadata")
    source_metadata = dict(attrs.get("source_metadata") or {})
    if not source_metadata.get("source_id") or not source_metadata.get("source_version"):
        raise NavBasisError(f"{code}: missing NAV source identity/version metadata")
    source_metadata["return_basis"] = declared
    gate_snapshot = attrs.get("gate_snapshot")
    if not isinstance(gate_snapshot, dict):
        raise NavBasisError(f"{code}: missing NAV Gate snapshot metadata")
    resolution = resolve_nav_basis(
        df,
        purpose="factor_research",
        mode="research_only",
        source_metadata=source_metadata,
        gate_snapshot=dict(gate_snapshot),
        code=code,
    )
    return resolution.series


# ── 数据加载 ──────────────────────────────────────────────────────────────────

def _load_fund_pool(pool: str) -> set[str] | None:
    """按池子类型过滤基金代码。None = 不过滤。"""
    if pool == "all":
        return None
    names_file = DATA_DIR / "fund_names.json"
    if not names_file.exists():
        log.warning("fund_names.json 不存在，跳过池子过滤")
        return None
    fund_names = json.loads(names_file.read_text("utf-8"))
    qdii_codes = {c for c, n in fund_names.items() if "qdii" in str(n).lower()}
    if pool == "qdii":
        return qdii_codes
    if pool == "a_share":
        return set(fund_names.keys()) - qdii_codes
    return None


def load_all_nav(min_nav: int = 252, pool: str = "all") -> dict[str, pd.Series]:
    """加载基金NAV（本地CSV），支持按池子过滤。"""
    allowed = _load_fund_pool(pool)
    cache: dict[str, pd.Series] = {}
    for code, df in _load_nav_data(min_len=min_nav).items():
        if allowed is not None and code not in allowed:
            continue
        try:
            series = _research_nav_series(df, code)
            if len(series) >= min_nav:
                cache[code] = series
        except (OSError, ValueError, NavBasisError) as exc:
            log.debug("skip NAV %s: %s", code, exc)
        except Exception:
            continue
    log.info("Loaded NAV: %d funds (pool=%s, >= %d days)", len(cache), pool, min_nav)
    return cache


def load_registered_factors() -> dict[str, dict]:
    """加载注册表（去相关版优先）。"""
    decorr = DATA_DIR / "factor" / "registered_factors_decorrelated.json"
    if decorr.exists():
        data = json.loads(decorr.read_text("utf-8"))
        selected = data.get("selected_factors", [])
        factors = data.get("factors", {})
        result = {}
        for name in selected:
            if name in factors:
                result[name] = factors[name]
        if result:
            log.info("Loaded decorrelated factors: %d", len(result))
            return result

    reg = DATA_DIR / "factor" / "registered_factors.json"
    if reg.exists():
        data = json.loads(reg.read_text("utf-8"))
        log.info("Loaded registered factors: %d", len(data.get("factors", {})))
        return data.get("factors", {})

    return {}


# ── 因子矩阵 ──────────────────────────────────────────────────────────────────

def compute_factor_matrix(
    nav_data: dict[str, pd.Series],
    factor_names: list[str],
    as_of: str | None = None,
) -> pd.DataFrame:
    """计算所有基金在as_of日期的因子值。"""
    rows: dict[str, dict[str, float]] = {}
    cutoff = pd.Timestamp(as_of) if as_of else None

    for code, nav in nav_data.items():
        if cutoff is not None:
            nav_sub = nav[nav.index <= cutoff]
        else:
            nav_sub = nav
        if len(nav_sub) < 120:
            continue
        factors = compute_nav_factors(nav_sub.values, min_nav=120)
        if not factors:
            continue
        row = {f: factors.get(f, np.nan) for f in factor_names}
        rows[code] = row

    df = pd.DataFrame(rows).T
    df.index.name = "fund_code"
    return df


def compute_forward_returns(
    nav_data: dict[str, pd.Series],
    start_date: str,
    end_date: str,
) -> pd.Series:
    """计算所有基金在[start_date, end_date]的收益率。"""
    start_dt = pd.Timestamp(start_date)
    end_dt = pd.Timestamp(end_date)
    returns: dict[str, float] = {}

    for code, nav in nav_data.items():
        sub = nav[(nav.index >= start_dt) & (nav.index <= end_dt)]
        if len(sub) < 5:
            continue
        ret = float(sub.iloc[-1]) / float(sub.iloc[0]) - 1.0
        returns[code] = ret

    return pd.Series(returns, dtype=float)


# ── 权重方案 ──────────────────────────────────────────────────────────────────

def weight_equal(factor_names: list[str]) -> dict[str, float]:
    """等权。"""
    if not factor_names:
        return {}
    w = 1.0 / len(factor_names)
    return {f: w for f in factor_names}


def weight_ic(registry: dict[str, dict], factor_names: list[str]) -> dict[str, float]:
    """IC绝对值加权。"""
    raw = {}
    for f in factor_names:
        info = registry.get(f, {})
        direction = int(info.get("direction", ALL_FACTOR_DIRECTION.get(f, 1)) or 1)
        raw[f] = abs(float(info.get("mean_ic", 0.0) or 0.0) * direction)

    total = sum(raw.values())
    if total < 1e-10:
        return {}
    return {f: v / total for f, v in raw.items()}


def weight_icir(registry: dict[str, dict], factor_names: list[str]) -> dict[str, float]:
    """ICIR绝对值加权。"""
    raw: dict[str, float] = {}
    for f in factor_names:
        info = registry.get(f, {})
        direction = int(info.get("direction", ALL_FACTOR_DIRECTION.get(f, 1)) or 1)
        try:
            ic = float(info.get("mean_ic")) * direction
            std = float(info.get("ic_std"))
        except (TypeError, ValueError):
            continue
        if not math.isfinite(ic) or not math.isfinite(std) or std <= 0:
            continue
        raw[f] = abs(ic / std)

    total = sum(raw.values())
    if total < 1e-10:
        return {}
    return {f: v / total for f, v in raw.items()}


def weight_by_train_ic(
    factor_matrix: pd.DataFrame,
    returns: pd.Series,
    factor_names: list[str],
) -> dict[str, float]:
    """训练期内IC加权（动态权重）。"""
    from scipy.stats import spearmanr

    common = factor_matrix.index.intersection(returns.index)
    if len(common) < 30:
        return {}

    raw: dict[str, float] = {}
    for f in factor_names:
        if f not in factor_matrix.columns:
            raw[f] = 0.0
            continue
        vals = factor_matrix.loc[common, f].values
        ret = returns.loc[common].values
        mask = np.isfinite(vals) & np.isfinite(ret)
        if mask.sum() < 30:
            raw[f] = 0.0
            continue
        valid_vals = vals[mask]
        valid_returns = ret[mask]
        if np.std(valid_vals) < 1e-10 or np.std(valid_returns) < 1e-10:
            raw[f] = 0.0
            continue
        corr, _ = spearmanr(valid_vals, valid_returns)
        direction = ALL_FACTOR_DIRECTION.get(f, 1)
        raw[f] = abs(float(corr) * direction) if np.isfinite(corr) else 0.0

    total = sum(raw.values())
    if total < 1e-10:
        return {}
    return {f: v / total for f, v in raw.items()}


# ── Walk-Forward 回测 ────────────────────────────────────────────────────────

def walk_forward_backtest(
    nav_data: dict[str, pd.Series],
    factor_names: list[str],
    registry: dict[str, dict],
    train_months: int = 12,
    test_months: int = 3,
    top_k: int = 10,
    scheme: str = "equal",
) -> dict:
    """Walk-forward回测主循环。

    Returns:
        {periods, portfolio_returns, benchmark_returns, scheme, ...}
    """
    basis_by_code: dict[str, str] = {}
    exclusions: dict[str, str] = {}
    for code, series in nav_data.items():
        metadata = series.attrs.get("nav_resolution") if isinstance(series.attrs, dict) else None
        if not isinstance(metadata, dict) or not metadata.get("return_basis"):
            exclusions[str(code)] = "missing_nav_resolution_metadata"
            continue
        basis_by_code[str(code)] = str(metadata["return_basis"])
    if exclusions:
        return {
            "scheme": scheme,
            "n_periods": 0,
            "status": "missing_nav_metadata",
            "basis_by_code": basis_by_code,
            "exclusion_reasons": exclusions,
            "gate_snapshot": dict(_GATE_SNAPSHOT),
            "research_only": True,
            "production_allowed": False,
        }
    if len(set(basis_by_code.values())) > 1:
        return {
            "scheme": scheme,
            "n_periods": 0,
            "status": "mixed_nav_basis_rejected",
            "basis_by_code": basis_by_code,
            "exclusion_reasons": {code: "mixed_nav_basis" for code in basis_by_code},
            "gate_snapshot": dict(_GATE_SNAPSHOT),
            "research_only": True,
            "production_allowed": False,
        }
    if scheme not in {"equal", "ic", "icir", "dynamic"}:
        return {
            "scheme": scheme,
            "n_periods": 0,
            "status": "unknown_weight_scheme",
            "basis_by_code": basis_by_code,
            "exclusion_reasons": {"scheme": "unknown_weight_scheme"},
            "gate_snapshot": dict(_GATE_SNAPSHOT),
            "research_only": True,
            "production_allowed": False,
        }

    # 构建月度时间轴
    all_dates = sorted(set(
        d for nav in nav_data.values() for d in nav.index
    ))
    if not all_dates:
        return {}

    monthly = pd.DatetimeIndex(all_dates).to_period("M").unique()
    monthly_ts = [pd.Timestamp(str(p)) for p in monthly]

    # 滚动窗口
    periods: list[dict] = []
    portfolio_rets: list[float] = []
    benchmark_rets: list[float] = []

    i = 0
    period_idx = 0
    while i + train_months + test_months <= len(monthly_ts):
        train_start = monthly_ts[i]
        train_end = monthly_ts[i + train_months - 1]
        test_start = monthly_ts[i + train_months]
        test_end_idx = min(i + train_months + test_months - 1, len(monthly_ts) - 1)
        test_end = monthly_ts[test_end_idx]

        period_idx += 1
        if period_idx % 5 == 0:
            log.info("  [%s] Period %d: train %s~%s, test %s~%s",
                     scheme, period_idx, train_start.date(), train_end.date(),
                     test_start.date(), test_end.date())

        # 1. 训练期：计算因子矩阵 + 前瞻收益
        train_factor_matrix = compute_factor_matrix(
            nav_data, factor_names, as_of=str(train_end.date())
        )
        train_fwd = compute_forward_returns(
            nav_data, str(train_start.date()), str(train_end.date())
        )

        if len(train_factor_matrix) < 30 or len(train_fwd) < 30:
            i += test_months
            continue

        # 2. 选择权重
        if scheme == "equal":
            weights = weight_equal(factor_names)
        elif scheme == "ic":
            weights = weight_ic(registry, factor_names)
        elif scheme == "icir":
            weights = weight_icir(registry, factor_names)
        elif scheme == "dynamic":
            weights = weight_by_train_ic(
                train_factor_matrix, train_fwd, factor_names
            )
        else:
            weights = weight_by_train_ic(train_factor_matrix, train_fwd, factor_names)

        if not weights:
            exclusions[f"period:{train_start.date()}~{train_end.date()}"] = "no_valid_factor"
            i += test_months
            continue

        # 3. 对训练期末的基金打分
        score_series = pd.Series(0.0, index=train_factor_matrix.index)
        for f, w in weights.items():
            if f in train_factor_matrix.columns:
                col = train_factor_matrix[f].fillna(0)
                direction = ALL_FACTOR_DIRECTION.get(f, 1)
                score_series += col * w * direction

        # 4. 选Top-K
        top_funds = score_series.nlargest(top_k).index.tolist()

        # 5. 测试期收益
        test_fwd = compute_forward_returns(
            nav_data, str(test_start.date()), str(test_end.date())
        )

        # 组合收益（等权）
        included_codes = [c for c in top_funds if c in test_fwd.index and np.isfinite(test_fwd[c])]
        omitted_codes = [c for c in top_funds if c not in included_codes]
        fund_rets = [float(test_fwd[c]) for c in included_codes]
        if not fund_rets:
            exclusions[f"period:{test_start.date()}~{test_end.date()}"] = "no_valid_test_return"
            i += test_months
            continue
        port_ret = float(np.mean(fund_rets))

        # 基准收益（全池等权）
        bench_ret = float(test_fwd.mean()) if len(test_fwd) > 0 else 0.0

        portfolio_rets.append(port_ret)
        benchmark_rets.append(bench_ret)
        periods.append({
            "train": f"{train_start.date()}~{train_end.date()}",
            "test": f"{test_start.date()}~{test_end.date()}",
            "port_ret": round(port_ret, 6),
            "bench_ret": round(bench_ret, 6),
            "alpha": round(port_ret - bench_ret, 6),
            "n_funds": len(top_funds),
            "included_codes": included_codes,
            "omitted_codes": omitted_codes,
            "omission_reasons": {code: "missing_forward_return" for code in omitted_codes},
            "n_universe": len(test_fwd),
            "return_basis": next(iter(basis_by_code.values()), None),
            "train_end": train_end.strftime("%Y-%m-%d"),
            "test_start": test_start.strftime("%Y-%m-%d"),
            "test_end": test_end.strftime("%Y-%m-%d"),
        })

        i += test_months

    # 汇总统计
    port_arr = np.array(portfolio_rets)
    bench_arr = np.array(benchmark_rets)

    if len(port_arr) == 0:
        return {
            "scheme": scheme,
            "n_periods": 0,
            "status": "no_valid_period",
            "basis_by_code": basis_by_code,
            "exclusion_reasons": exclusions,
            "gate_snapshot": dict(_GATE_SNAPSHOT),
            "research_only": True,
            "production_allowed": False,
        }

    alpha_arr = port_arr - bench_arr

    # 累计净值
    port_cumret = np.prod(1 + port_arr) - 1
    bench_cumret = np.prod(1 + bench_arr) - 1

    # 年化
    n_years = len(port_arr) * test_months / 12
    port_annual = (1 + port_cumret) ** (1 / max(n_years, 0.1)) - 1 if n_years > 0 else 0
    bench_annual = (1 + bench_cumret) ** (1 / max(n_years, 0.1)) - 1 if n_years > 0 else 0

    # Sharpe
    port_sharpe = float(port_arr.mean() / port_arr.std() * np.sqrt(12 / test_months)) if port_arr.std() > 1e-10 else 0
    bench_sharpe = float(bench_arr.mean() / bench_arr.std() * np.sqrt(12 / test_months)) if bench_arr.std() > 1e-10 else 0

    # 胜率
    win_rate = float((alpha_arr > 0).mean()) if len(alpha_arr) > 0 else 0

    # 最大回撤
    port_cum = np.cumprod(1 + port_arr)
    port_dd = float(np.min(port_cum / np.maximum.accumulate(port_cum) - 1)) if len(port_cum) > 0 else 0.0

    return {
        "scheme": scheme,
        "n_periods": len(periods),
        "train_months": train_months,
        "test_months": test_months,
        "top_k": top_k,
        "n_factors": len(factor_names),
        "cumulative_return": round(_safe_float(float(port_cumret)), 4),
        "benchmark_return": round(_safe_float(float(bench_cumret)), 4),
        "alpha_total": round(_safe_float(float(port_cumret - bench_cumret)), 4),
        "annual_return": round(_safe_float(float(port_annual)), 4),
        "benchmark_annual": round(_safe_float(float(bench_annual)), 4),
        "alpha_annual": round(_safe_float(float(port_annual - bench_annual)), 4),
        "sharpe": round(_safe_float(port_sharpe), 4),
        "benchmark_sharpe": round(_safe_float(bench_sharpe), 4),
        "max_drawdown": round(_safe_float(port_dd), 4),
        "win_rate": round(_safe_float(win_rate), 4),
        "avg_period_return": round(_safe_float(float(port_arr.mean())), 6),
        "avg_alpha": round(_safe_float(float(alpha_arr.mean())), 6),
        "periods": periods,
        "basis_by_code": basis_by_code,
        "exclusion_reasons": exclusions,
        "return_basis": next(iter(basis_by_code.values()), None),
        "gate_snapshot": dict(_GATE_SNAPSHOT),
        "research_only": True,
        "production_allowed": False,
        "status": "research_only",
    }


# ── 主函数（优化版：每个period只算一次因子矩阵）────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Walk-Forward因子回测")
    parser.add_argument("--train", type=int, default=12, help="训练窗口(月)")
    parser.add_argument("--test", type=int, default=3, help="测试窗口(月)")
    parser.add_argument("--top", type=int, default=10, help="选基数量")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--scheme", default="all",
                        choices=["all", "equal", "ic", "icir", "dynamic"],
                        help="权重方案")
    parser.add_argument("--pool", default="all",
                        choices=["all", "qdii", "a_share"],
                        help="基金池: all/qdii/a_share")
    parser.add_argument("--stream", action="store_true",
                        help="每期输出JSON到stdout（供前端实时画曲线）")
    args = parser.parse_args()

    t0 = time.time()
    log.info("=" * 60)
    log.info("Walk-Forward backtest  train=%dm  test=%dm  top=%d  pool=%s",
             args.train, args.test, args.top, args.pool)
    log.info("=" * 60)

    # 1. 加载数据
    nav_data = load_all_nav(args.min_nav, args.pool)
    if len(nav_data) < 50:
        log.error("Not enough funds: %d", len(nav_data))
        sys.exit(1)
    basis_by_code = {
        str(code): str(series.attrs["nav_resolution"]["return_basis"])
        for code, series in nav_data.items()
        if isinstance(series.attrs.get("nav_resolution"), dict)
        and series.attrs["nav_resolution"].get("return_basis")
    }
    if len(basis_by_code) != len(nav_data):
        log.error("NAV resolution metadata missing for one or more funds")
        sys.exit(1)
    if len(set(basis_by_code.values())) > 1:
        log.error("Mixed NAV bases are not aggregable: %s", sorted(set(basis_by_code.values())))
        sys.exit(1)
    nav_resolution_by_code = {
        str(code): dict(series.attrs["nav_resolution"])
        for code, series in nav_data.items()
    }

    # 2. 加载因子
    registry = load_registered_factors()
    if not registry:
        log.error("No registered factors")
        sys.exit(1)

    # Historical WF only accepts dated NAV-derived features. Static factors
    # without an as-of snapshot must not be projected into every period.
    probe_series = next(iter(nav_data.values()))
    dynamic_factor_names = set(compute_nav_factors(probe_series.values, min_nav=min(120, args.min_nav)))
    factor_names = [name for name in registry if name in dynamic_factor_names]
    if not factor_names:
        log.error("No dated NAV-derived factors with an as-of history")
        sys.exit(1)
    log.info("Factors: %d", len(factor_names))

    # 3. 构建月度时间轴
    all_dates = sorted(set(d for nav in nav_data.values() for d in nav.index))
    monthly = pd.DatetimeIndex(all_dates).to_period("M").unique()
    monthly_ts = [pd.Timestamp(str(p)) for p in monthly]

    # 4. 确定方案
    schemes = ["equal", "ic", "icir", "dynamic"] if args.scheme == "all" else [args.scheme]

    # 5. Walk-forward主循环：每个period只算一次因子矩阵
    train_m = args.train
    test_m = args.test
    top_k = args.top

    # 每个方案的逐期收益
    scheme_rets: dict[str, list[float]] = {s: [] for s in schemes}
    bench_rets: list[float] = []
    period_info: list[dict] = []
    scheme_exclusions: dict[str, str] = {}

    # 预算总期数（供前端进度条）
    total_periods = 0
    _ii = 0
    while _ii + train_m + test_m <= len(monthly_ts):
        total_periods += 1
        _ii += test_m

    i = 0
    period_idx = 0
    while i + train_m + test_m <= len(monthly_ts):
        train_start = monthly_ts[i]
        train_end = monthly_ts[i + train_m - 1]
        test_start = monthly_ts[i + train_m]
        test_end_idx = min(i + train_m + test_m - 1, len(monthly_ts) - 1)
        test_end = monthly_ts[test_end_idx]

        period_idx += 1
        log.info("Period %d: train %s~%s, test %s~%s",
                 period_idx, train_start.date(), train_end.date(),
                 test_start.date(), test_end.date())

        # 计算因子矩阵（每个period只算一次）
        t1 = time.time()
        factor_matrix = compute_factor_matrix(
            nav_data, factor_names, as_of=str(train_end.date())
        )
        train_fwd = compute_forward_returns(
            nav_data, str(train_start.date()), str(train_end.date())
        )
        log.info("  Factor matrix: %d funds x %d factors (%.1fs)",
                 len(factor_matrix), len(factor_names), time.time() - t1)

        if len(factor_matrix) < 30 or len(train_fwd) < 30:
            i += test_m
            continue

        # 测试期收益（所有方案共用）
        test_fwd = compute_forward_returns(
            nav_data, str(test_start.date()), str(test_end.date())
        )
        bench_ret = float(test_fwd.mean()) if len(test_fwd) > 0 else 0.0
        bench_rets.append(bench_ret)

        period_info.append({
            "train": f"{train_start.date()}~{train_end.date()}",
            "test": f"{test_start.date()}~{test_end.date()}",
            "bench_ret": round(bench_ret, 6),
            "n_universe": len(test_fwd),
        })

        # 对每个方案计算选基+收益
        for scheme in schemes:
            if scheme == "equal":
                weights = weight_equal(factor_names)
            elif scheme == "ic":
                weights = weight_ic(registry, factor_names)
            elif scheme == "icir":
                weights = weight_icir(registry, factor_names)
            elif scheme == "dynamic":
                weights = weight_by_train_ic(factor_matrix, train_fwd, factor_names)
            else:
                weights = weight_equal(factor_names)

            if not weights:
                scheme_exclusions[
                    f"{scheme}:{train_start.date()}~{train_end.date()}"
                ] = "no_valid_factor"
                continue

            # 打分
            score_series = pd.Series(0.0, index=factor_matrix.index)
            for f, w in weights.items():
                if f in factor_matrix.columns:
                    col = factor_matrix[f].fillna(0)
                    direction = ALL_FACTOR_DIRECTION.get(f, 1)
                    score_series += col * w * direction

            top_funds = score_series.nlargest(top_k).index.tolist()
            fund_rets = [test_fwd.get(c, 0.0) for c in top_funds if c in test_fwd.index]
            port_ret = float(np.mean(fund_rets)) if fund_rets else 0.0
            scheme_rets[scheme].append(port_ret)

        # 流式输出：每期累计收益
        if args.stream:
            cum = {}
            for s in schemes:
                arr = np.array(scheme_rets[s])
                v = float(np.prod(1 + arr) - 1) if len(arr) > 0 else 0.0
                cum[s] = round(_safe_float(v), 6)
            bench_cum = float(np.prod(1 + np.array(bench_rets)) - 1) if bench_rets else 0.0
            try:
                print(json.dumps({
                    "type": "wf_period",
                    "period": period_idx,
                    "total_periods": total_periods,
                    "test": f"{test_start.date()}~{test_end.date()}",
                    "cumulative": cum,
                    "benchmark": round(_safe_float(bench_cum), 6),
                }), flush=True)
            except (TypeError, ValueError) as e:
                log.warning("stream JSON failed (period %d): %s", period_idx, e)

        i += test_m

    # 6. 汇总每个方案
    bench_arr = np.array(bench_rets)
    bench_cumret = float(np.prod(1 + bench_arr) - 1) if len(bench_arr) > 0 else 0.0
    n_years = len(bench_arr) * test_m / 12
    bench_annual = (1 + bench_cumret) ** (1 / max(n_years, 0.1)) - 1 if n_years > 0 else 0

    results: list[dict] = []
    for scheme in schemes:
        port_arr = np.array(scheme_rets[scheme])
        if len(port_arr) == 0:
            continue
        # ponytail: bench_arr长度可能<port_arr，补齐到等长再减
        if len(bench_arr) < len(port_arr):
            bench_arr_full = np.pad(bench_arr, (0, len(port_arr) - len(bench_arr)), constant_values=0.0)
        else:
            bench_arr_full = bench_arr[:len(port_arr)]
        alpha_arr = port_arr - bench_arr_full

        port_cumret = float(np.prod(1 + port_arr) - 1)
        port_annual = (1 + port_cumret) ** (1 / max(n_years, 0.1)) - 1 if n_years > 0 else 0
        port_sharpe = float(port_arr.mean() / port_arr.std() * np.sqrt(12 / test_m)) if port_arr.std() > 1e-10 else 0
        bench_sharpe = float(bench_arr.mean() / bench_arr.std() * np.sqrt(12 / test_m)) if bench_arr.std() > 1e-10 else 0
        win_rate = float((alpha_arr > 0).mean()) if len(alpha_arr) > 0 else 0
        port_cum = np.cumprod(1 + port_arr)
        port_dd = float(np.min(port_cum / np.maximum.accumulate(port_cum) - 1)) if len(port_cum) > 0 else 0.0

        results.append({
            "scheme": scheme,
            "n_periods": len(port_arr),
            "cumulative_return": round(_safe_float(port_cumret), 4),
            "benchmark_return": round(_safe_float(bench_cumret), 4),
            "alpha_total": round(_safe_float(port_cumret - bench_cumret), 4),
            "annual_return": round(_safe_float(port_annual), 4),
            "benchmark_annual": round(_safe_float(bench_annual), 4),
            "alpha_annual": round(_safe_float(port_annual - bench_annual), 4),
            "sharpe": round(_safe_float(port_sharpe), 4),
            "benchmark_sharpe": round(_safe_float(bench_sharpe), 4),
            "max_drawdown": round(_safe_float(port_dd), 4),
            "win_rate": round(_safe_float(win_rate), 4),
        })

    # 7. 保存（含逐期累计数据）
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 逐期累计收益
    cum_series: dict[str, list[float]] = {}
    bench_cum_series: list[float] = []
    for s in schemes:
        running = 1.0
        cum_series[s] = []
        for r in scheme_rets[s]:
            running *= (1 + r)
            cum_series[s].append(round(running - 1, 6))
    running_b = 1.0
    for r in bench_rets:
        running_b *= (1 + r)
        bench_cum_series.append(round(running_b - 1, 6))

    out_file = OUT_DIR / "walkforward_results.json"
    try:
        out_file.write_text(json.dumps({
            "run_at": pd.Timestamp.now().isoformat(),
            "config": {
                "train_months": train_m,
                "test_months": test_m,
                "top_k": top_k,
                "min_nav": args.min_nav,
                "pool": args.pool,
                "n_funds": len(nav_data),
                "n_factors": len(factor_names),
            },
            "nav_basis_by_code": basis_by_code,
            "return_basis_by_code": basis_by_code,
            "nav_resolution_by_code": nav_resolution_by_code,
            "nav_exclusion_reasons": scheme_exclusions,
            "gate_snapshot": dict(_GATE_SNAPSHOT),
            "research_only": True,
            "production_allowed": False,
            "status": "research_only",
            "periods": period_info,
            "cumulative": cum_series,
            "benchmark_cumulative": bench_cum_series,
            "results": results,
        }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        log.info("Saved: %s", out_file)
    except OSError as e:
        log.error("Save failed: %s - %s", out_file, e)

    # 8. 打印对比表
    log.info("\n%s", "=" * 80)
    log.info("  Scheme comparison:")
    log.info("%s", "=" * 80)
    log.info("  %-10s %10s %10s %10s %8s %8s %8s",
             "方案", "累计收益", "年化收益", "Alpha", "Sharpe", "回撤", "胜率")
    log.info("  %s", "-" * 72)
    for r in results:
        log.info("  %-10s %+9.2f%% %+9.2f%% %+9.2f%% %8.2f %7.2f%% %7.0f%%",
                 r["scheme"],
                 r["cumulative_return"] * 100,
                 r["annual_return"] * 100,
                 r["alpha_annual"] * 100,
                 r["sharpe"],
                 r["max_drawdown"] * 100,
                 r["win_rate"] * 100)

    elapsed = time.time() - t0
    log.info("Done in %.1fs", elapsed)


if __name__ == "__main__":
    main()
