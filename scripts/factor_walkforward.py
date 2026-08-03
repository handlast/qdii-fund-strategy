"""Walk-Forward因子回测：对注册因子做滚动窗口选基回测。

测试多种权重方案在5年历史上的实际收益，消除存活偏差。
训练窗口12个月，个人研究测试窗口默认为1个月，滚动推进。

用法：
    python scripts/factor_walkforward.py
python scripts/factor_walkforward.py --train 12 --test 1 --top 10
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
from core.metrics import (
    DEFAULT_RETURN_BASIS,
    MAX_NAV_GAP_DAYS,
    NavBasisError,
    compute_period_return,
    resolve_nav_basis,
    validate_real_nav_source_contract,
    validate_nav_aggregation_contract,
    validate_research_nav_aggregation_contract,
)
from core.backtest.personal_research import (
    DEFAULT_PERSONAL_RESEARCH_CONTRACT,
    PersonalResearchContract,
)
from core.backtest.replay import (
    INPUT_MANIFEST_MISMATCH,
    build_input_manifest,
    canonical_result_payload,
    load_input_manifest,
    verify_input_manifest,
    write_input_manifest,
)
from scripts._backtest_common import (
    build_research_run_manifest,
    canonical_json_sha256,
    canonical_json_text,
    versioned_research_output_dir,
    write_canonical_json,
    write_research_rejection_artifact,
    write_research_run_manifest,
)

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


def _research_nav_series(
    df: pd.DataFrame,
    code: str,
    *,
    return_basis: str | None = None,
) -> pd.Series:
    attrs = df.attrs if isinstance(df.attrs, dict) else {}
    selected = dict(attrs.get("return_nav_selection") or {})
    declared = str(selected.get("return_basis") or "")
    declared = {
        "adjusted_nav": "adjusted_nav_research_candidate",
        "acc_nav": "acc_nav_research_only",
        "unit_nav_unadjusted": "unit_nav_unadjusted_research_only",
        "unit_nav_unadjusted_research_only": "unit_nav_unadjusted_research_only",
    }.get(declared, declared)
    if return_basis is not None:
        declared = return_basis
    if not declared:
        raise NavBasisError(f"{code}: missing explicit return_nav_selection metadata")
    source_metadata = dict(attrs.get("source_metadata") or {})
    if return_basis is None and (
        not source_metadata.get("source_id") or not source_metadata.get("source_version")
    ):
        raise NavBasisError(f"{code}: missing NAV source identity/version metadata")
    source_metadata["return_basis"] = declared
    gate_snapshot = attrs.get("gate_snapshot")
    if not isinstance(gate_snapshot, dict):
        if return_basis is None:
            raise NavBasisError(f"{code}: missing NAV Gate snapshot metadata")
        gate_snapshot = dict(_GATE_SNAPSHOT)
    resolution = resolve_nav_basis(
        df,
        purpose="factor_research",
        mode="research_only",
        source_metadata=source_metadata,
        gate_snapshot=dict(gate_snapshot),
        code=code,
    )
    series = resolution.series
    if attrs.get("source_path"):
        series.attrs["source_path"] = str(attrs["source_path"])
        validate_real_nav_source_contract(
            {str(code): series},
            context=f"factor_walkforward:{code}",
        )
    return series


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


def load_all_nav(
    min_nav: int = 252,
    pool: str = "all",
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
    rejections: dict[str, object] | None = None,
    input_paths: list[Path] | None = None,
) -> dict[str, pd.Series]:
    """加载基金NAV（本地CSV），支持按池子过滤。"""
    allowed = _load_fund_pool(pool)
    cache: dict[str, pd.Series] = {}
    for code, df in _load_nav_data(
        min_len=min_nav,
        return_basis=return_basis,
    ).items():
        if allowed is not None and code not in allowed:
            continue
        if input_paths is not None and df.attrs.get("source_path"):
            input_paths.append(Path(str(df.attrs["source_path"])))
        try:
            series = _research_nav_series(
                df,
                code,
                return_basis=return_basis,
            )
            if len(series) >= min_nav:
                cache[code] = series
        except (OSError, ValueError, NavBasisError) as exc:
            log.debug("skip NAV %s: %s", code, exc)
            if rejections is not None:
                rejections[str(code)] = (
                    str(exc)
                    if "nav_contract_rejected" in str(exc)
                    else f"nav_contract_rejected: {exc}"
                )
        except Exception:
            if rejections is not None:
                rejections[str(code)] = "nav_contract_rejected: unexpected NAV loading error"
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
    ordered_factor_names = sorted({str(name) for name in factor_names})
    rows: dict[str, dict[str, float]] = {}
    cutoff = pd.Timestamp(as_of) if as_of else None

    for code in sorted(nav_data, key=str):
        nav = nav_data[code]
        if cutoff is not None:
            nav_sub = nav[nav.index <= cutoff]
        else:
            nav_sub = nav
        if len(nav_sub) < 120:
            continue
        factors = compute_nav_factors(nav_sub.values, min_nav=120)
        if not factors:
            continue
        row = {f: factors.get(f, np.nan) for f in ordered_factor_names}
        rows[code] = row

    df = pd.DataFrame(rows).T
    df.index.name = "fund_code"
    return df


def compute_forward_returns(
    nav_data: dict[str, pd.Series],
    start_date: str,
    end_date: str,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> pd.Series:
    """计算所有基金在[start_date, end_date]的收益率。"""
    start_dt = pd.Timestamp(start_date).normalize()
    end_dt = pd.Timestamp(end_date)
    returns: dict[str, float] = {}

    for code in sorted(nav_data, key=str):
        nav = nav_data[code]
        ret = compute_period_return(
            nav,
            start_dt,
            end_dt,
            return_basis=return_basis,
            max_gap_days=MAX_NAV_GAP_DAYS,
        )
        if ret is not None:
            returns[code] = ret

    return pd.Series(returns, dtype=float)


# ── 权重方案 ──────────────────────────────────────────────────────────────────

def weight_equal(factor_names: list[str]) -> dict[str, float]:
    """等权。"""
    names = sorted({str(name) for name in factor_names})
    if not names:
        return {}
    w = 1.0 / len(names)
    return {f: w for f in names}


def weight_ic(registry: dict[str, dict], factor_names: list[str]) -> dict[str, float]:
    """IC绝对值加权。"""
    raw = {}
    for f in sorted({str(name) for name in factor_names}):
        info = registry.get(f, {})
        direction = int(info.get("direction", ALL_FACTOR_DIRECTION.get(f, 1)) or 1)
        raw[f] = abs(float(info.get("mean_ic", 0.0) or 0.0) * direction)

    total = sum(raw.values())
    if total < 1e-10:
        return {}
    return {f: raw[f] / total for f in sorted(raw)}


def weight_icir(registry: dict[str, dict], factor_names: list[str]) -> dict[str, float]:
    """ICIR绝对值加权。"""
    raw: dict[str, float] = {}
    for f in sorted({str(name) for name in factor_names}):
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
    return {f: raw[f] / total for f in sorted(raw)}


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
    for f in sorted({str(name) for name in factor_names}):
        if f not in factor_matrix.columns:
            continue
        vals = pd.to_numeric(factor_matrix.loc[common, f], errors="coerce").to_numpy(dtype=float)
        ret = pd.to_numeric(returns.loc[common], errors="coerce").to_numpy(dtype=float)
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
    return {f: raw[f] / total for f in sorted(raw)}


def _month_end(value: object) -> pd.Timestamp:
    """Return the normalized calendar month end for a month-start marker."""
    return pd.Timestamp(value).to_period("M").end_time.normalize()


def _weight_by_train_period_ic(
    nav_data: dict[str, pd.Series],
    factor_names: list[str],
    train_start: pd.Timestamp,
    train_end: pd.Timestamp,
    scheme: str,
) -> dict[str, float]:
    """Compute IC/ICIR weights from dated observations wholly inside training."""
    from scipy.stats import spearmanr

    ordered_factor_names = sorted({str(name) for name in factor_names})
    ic_values: dict[str, list[float]] = {name: [] for name in ordered_factor_names}
    decision_month = train_start.to_period("M").start_time
    final_train_month = train_end.to_period("M").start_time

    while decision_month < final_train_month:
        decision_end = _month_end(decision_month)
        next_month = decision_month + pd.offsets.MonthBegin(1)
        next_end = _month_end(next_month)
        if next_end > train_end:
            break

        factor_matrix = compute_factor_matrix(
            nav_data,
            factor_names,
            as_of=str(decision_end.date()),
        )
        forward_returns = compute_forward_returns(
            nav_data,
            str(next_month.date()),
            str(next_end.date()),
        )
        common = factor_matrix.index.intersection(forward_returns.index)
        if len(common) >= 30:
            for factor in ordered_factor_names:
                if factor not in factor_matrix.columns:
                    continue
                values = pd.to_numeric(factor_matrix.loc[common, factor], errors="coerce").to_numpy()
                returns = pd.to_numeric(forward_returns.loc[common], errors="coerce").to_numpy()
                valid = np.isfinite(values) & np.isfinite(returns)
                if valid.sum() < 30 or np.std(values[valid]) < 1e-10 or np.std(returns[valid]) < 1e-10:
                    continue
                corr, _ = spearmanr(values[valid], returns[valid])
                if np.isfinite(corr):
                    direction = ALL_FACTOR_DIRECTION.get(factor, 1)
                    ic_values[factor].append(float(corr) * direction)

        decision_month = next_month

    raw: dict[str, float] = {}
    for factor, values in ic_values.items():
        if not values:
            continue
        mean_ic = float(np.mean(values))
        if scheme == "ic":
            raw[factor] = abs(mean_ic)
        else:
            if len(values) < 2:
                continue
            ic_std = float(np.std(values, ddof=1))
            if not np.isfinite(ic_std) or ic_std <= 0:
                continue
            raw[factor] = abs(mean_ic / ic_std)

    total = sum(value for value in raw.values() if np.isfinite(value))
    if total < 1e-10:
        return {}
    return {factor: raw[factor] / total for factor in sorted(raw)}


def _weights_for_scheme(
    scheme: str,
    nav_data: dict[str, pd.Series],
    factor_names: list[str],
    train_start: pd.Timestamp,
    train_end: pd.Timestamp,
) -> dict[str, float]:
    """Select only dated, point-in-time training weights for every scheme."""
    ordered_factor_names = sorted({str(name) for name in factor_names})
    if scheme == "equal":
        return weight_equal(ordered_factor_names)
    if scheme in {"ic", "dynamic"}:
        return _weight_by_train_period_ic(
            nav_data,
            ordered_factor_names,
            train_start,
            train_end,
            "ic",
        )
    if scheme == "icir":
        return _weight_by_train_period_ic(
            nav_data,
            ordered_factor_names,
            train_start,
            train_end,
            "icir",
        )
    return {}


def _stable_top_funds(
    factor_matrix: pd.DataFrame,
    weights: dict[str, float],
    top_k: int,
) -> tuple[list[object], str]:
    """Rank only complete finite factor rows with deterministic tie breaks."""
    ordered_weights = {
        str(factor): float(weights[factor])
        for factor in sorted(weights)
        if np.isfinite(float(weights[factor])) and float(weights[factor]) >= 0
    }
    if not ordered_weights or sum(ordered_weights.values()) <= 0:
        return [], "no_valid_factor_weights"
    columns = sorted(ordered_weights)
    if any(column not in factor_matrix.columns for column in columns):
        return [], "missing_factor_column"

    values = factor_matrix.loc[:, columns].apply(pd.to_numeric, errors="coerce")
    matrix = values.to_numpy(dtype=float)
    complete = np.isfinite(matrix).all(axis=1)
    if not complete.any():
        return [], "no_complete_factor_rows"

    scores = matrix[complete].dot(
        np.array([
            ordered_weights[column] * ALL_FACTOR_DIRECTION.get(column, 1)
            for column in columns
        ])
    )
    finite_scores = np.isfinite(scores)
    if not finite_scores.any():
        return [], "no_finite_scores"
    row_positions = np.flatnonzero(complete)[finite_scores]
    ranked = pd.DataFrame(
        {
            "fund_code": [str(factor_matrix.index[position]) for position in row_positions],
            "score": scores[finite_scores],
            "position": row_positions,
        }
    )
    ranked = ranked.sort_values(
        ["score", "fund_code"],
        ascending=[False, True],
        kind="mergesort",
    )
    return [factor_matrix.index[int(position)] for position in ranked.head(top_k)["position"]], ""


def _finite_return_series(values: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce")
    return numeric[np.isfinite(numeric.to_numpy(dtype=float))]


# ── Walk-Forward 回测 ────────────────────────────────────────────────────────

def walk_forward_backtest(
    nav_data: dict[str, pd.Series],
    factor_names: list[str],
    registry: dict[str, dict],
    train_months: int = 12,
    test_months: int = 1,
    top_k: int = 10,
    scheme: str = "equal",
    personal_contract: PersonalResearchContract | None = None,
    contract: PersonalResearchContract | None = None,
) -> dict:
    """Walk-forward回测主循环。

    Returns:
        {periods, portfolio_returns, benchmark_returns, scheme, ...}
    """
    if train_months < 1 or test_months < 1 or top_k < 1:
        return {
            "scheme": scheme,
            "n_periods": 0,
            "status": "invalid_parameters",
            "exclusion_reasons": {"parameters": "train_months/test_months/top_k must be positive"},
            "gate_snapshot": dict(_GATE_SNAPSHOT),
            "research_only": True,
            "production_allowed": False,
        }
    if personal_contract is not None and contract is not None and personal_contract != contract:
        raise TypeError("provide only one personal research contract")
    personal_contract = personal_contract or contract
    if personal_contract is not None:
        if not isinstance(personal_contract, PersonalResearchContract):
            raise TypeError("personal_contract must be PersonalResearchContract")
        if test_months > 1:
            return {
                "scheme": scheme,
                "n_periods": 0,
                "status": "personal_test_window_exceeds_one_month",
                "test_months": test_months,
                "personal_research_contract": personal_contract.to_dict(),
                "gate_snapshot": dict(_GATE_SNAPSHOT),
                "research_only": True,
                "production_allowed": False,
            }

    basis_by_code: dict[str, str] = {}
    exclusions: dict[str, str] = {}
    nav_contract: dict[str, object]
    try:
        nav_contract = validate_research_nav_aggregation_contract(
            nav_data,
            context="factor_walkforward",
            max_gap_days=MAX_NAV_GAP_DAYS,
        )
        basis_by_code = {
            str(code): str(value)
            for code, value in sorted(
                (nav_contract.get("basis_by_code") or {}).items(), key=lambda item: str(item[0])
            )
        }
    except NavBasisError as exc:
        return {
            "scheme": scheme,
            "n_periods": 0,
            "status": "nav_contract_rejected",
            "exclusion_reasons": {"nav_contract": str(exc)},
            "gate_snapshot": dict(_GATE_SNAPSHOT),
            "research_only": True,
            "production_allowed": False,
        }
    if scheme not in {"fixed", "equal", "ic", "icir", "dynamic"}:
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
    all_dates = sorted(set(d for nav in nav_data.values() for d in nav.index))
    if not all_dates:
        return {
            "scheme": scheme,
            "n_periods": 0,
            "status": "empty_nav_data",
            "basis_by_code": basis_by_code,
            "exclusion_reasons": {"nav_data": "empty"},
            "gate_snapshot": dict(_GATE_SNAPSHOT),
            "research_only": True,
            "production_allowed": False,
        }

    monthly_periods = pd.period_range(
        pd.Timestamp(all_dates[0]).to_period("M"),
        pd.Timestamp(all_dates[-1]).to_period("M"),
        freq="M",
    )
    monthly_ts = [period.start_time for period in monthly_periods]

    # 滚动窗口。每个可比测试窗口都保留；无效方案期显式记为现金 0。
    periods: list[dict] = []
    portfolio_rets: list[float] = []
    benchmark_rets: list[float] = []

    i = 0
    period_idx = 0
    ordered_factor_names = sorted({str(name) for name in factor_names})
    while i + train_months + test_months <= len(monthly_ts):
        train_start = monthly_ts[i]
        train_end = _month_end(monthly_ts[i + train_months - 1])
        test_start = monthly_ts[i + train_months]
        test_end_idx = min(i + train_months + test_months - 1, len(monthly_ts) - 1)
        test_end = _month_end(monthly_ts[test_end_idx])
        period_key = f"period:{train_start.date()}~{train_end.date()}"

        period_idx += 1
        if period_idx % 5 == 0:
            log.info("  [%s] Period %d: train %s~%s, test %s~%s",
                     scheme, period_idx, train_start.date(), train_end.date(),
                     test_start.date(), test_end.date())

        test_fwd = _finite_return_series(
            compute_forward_returns(nav_data, str(test_start.date()), str(test_end.date()))
        )
        bench_ret = float(test_fwd.mean()) if len(test_fwd) else 0.0
        bench_status = "invested" if len(test_fwd) else "cash_no_valid_benchmark_members"

        port_ret = 0.0
        cycle_status = "cash"
        cycle_reason = ""
        weights: dict[str, float] = {}
        top_funds: list[object] = []
        included_codes: list[object] = []
        omitted_codes: list[object] = []
        omission_reasons: dict[str, str] = {}

        if scheme == "fixed":
            included_codes = sorted(test_fwd.index.tolist(), key=str)
            top_funds = list(included_codes)
            if included_codes:
                # Fixed control: equal-weight every valid test-window member;
                # no factors, training weights, or ranking are consulted.
                port_ret = bench_ret
                cycle_status = "invested"
            else:
                cycle_reason = "no_valid_test_return_cash"
                exclusions[period_key] = cycle_reason
        else:
            train_factor_matrix = compute_factor_matrix(
                nav_data, ordered_factor_names, as_of=str(train_end.date())
            )
            train_fwd = _finite_return_series(
                compute_forward_returns(nav_data, str(train_start.date()), str(train_end.date()))
            )
            if len(train_factor_matrix) < 30 or len(train_fwd) < 30:
                cycle_reason = "insufficient_training_data"
                exclusions[period_key] = cycle_reason
            else:
                weights = _weights_for_scheme(
                    scheme,
                    nav_data,
                    ordered_factor_names,
                    train_start,
                    train_end,
                )
                top_funds, ranking_reason = _stable_top_funds(train_factor_matrix, weights, top_k)
                if not weights:
                    cycle_reason = "no_valid_factor"
                    exclusions[period_key] = cycle_reason
                elif not top_funds:
                    cycle_reason = ranking_reason or "no_complete_factor_rows"
                    exclusions[period_key] = cycle_reason
                else:
                    included_codes = [code for code in top_funds if code in test_fwd.index]
                    omitted_codes = [code for code in top_funds if code not in included_codes]
                    omission_reasons = {
                        str(code): "missing_forward_return" for code in omitted_codes
                    }
                    if included_codes:
                        # Missing selected members stay in cash; do not reweight the
                        # remaining funds or manufacture a zero fund return.
                        port_ret = float(sum(float(test_fwd[code]) for code in included_codes) / len(top_funds))
                        cycle_status = "invested" if not omitted_codes else "invested_with_cash"
                        if omitted_codes:
                            cycle_reason = "missing_selected_test_returns_cash"
                    else:
                        cycle_reason = "no_valid_test_return_cash"
                        exclusions[period_key] = cycle_reason

        period_status = cycle_status if cycle_status != "cash" else "cash"
        if cycle_status == "cash" and not cycle_reason:
            cycle_reason = "no_valid_period"
        portfolio_rets.append(float(port_ret))
        benchmark_rets.append(float(bench_ret))
        period_row = {
            "train": f"{train_start.date()}~{train_end.date()}",
            "test": f"{test_start.date()}~{test_end.date()}",
            "port_ret": round(float(port_ret), 6),
            "bench_ret": round(float(bench_ret), 6),
            "alpha": round(float(port_ret - bench_ret), 6),
            "cycle_status": period_status,
            "cycle_reason": cycle_reason,
            "benchmark_status": bench_status,
            "n_funds": len(top_funds),
            "included_codes": [str(code) for code in included_codes],
            "omitted_codes": [str(code) for code in omitted_codes],
            "omission_reasons": omission_reasons,
            "n_universe": len(test_fwd),
            "return_basis": next(iter(basis_by_code.values()), None),
            "train_end": train_end.strftime("%Y-%m-%d"),
            "test_start": test_start.strftime("%Y-%m-%d"),
            "test_end": test_end.strftime("%Y-%m-%d"),
            "execution_policy": (
                personal_contract.execution_policy
                if personal_contract is not None
                else "last_real_nav_at_period_end"
            ),
            "holding_period_days": int((test_end - test_start).days),
        }
        if personal_contract is not None:
            period_row["personal_research_contract"] = personal_contract.to_dict()
        periods.append(period_row)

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
    cumulative = np.cumprod(1 + port_arr) - 1
    benchmark_cumulative = np.cumprod(1 + bench_arr) - 1

    result = {
        "scheme": scheme,
        "n_periods": len(periods),
        "train_months": train_months,
        "test_months": test_months,
        "top_k": top_k,
        "n_factors": 0 if scheme == "fixed" else len(ordered_factor_names),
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
        "portfolio_returns": [round(_safe_float(float(value)), 6) for value in port_arr],
        "benchmark_returns": [round(_safe_float(float(value)), 6) for value in bench_arr],
        "cumulative": [round(_safe_float(float(value)), 6) for value in cumulative],
        "benchmark_cumulative": [
            round(_safe_float(float(value)), 6) for value in benchmark_cumulative
        ],
        "periods": periods,
        "basis_by_code": basis_by_code,
        "nav_contract": nav_contract,
        "exclusion_reasons": exclusions,
        "return_basis": next(iter(basis_by_code.values()), None),
        "gate_snapshot": dict(_GATE_SNAPSHOT),
        "research_only": True,
        "production_allowed": False,
        "status": "BACKTEST_CREDIBILITY_BLOCKED",
    }
    if personal_contract is not None:
        result["personal_research_contract"] = personal_contract.to_dict()
        result["model_profile"] = "personal_research_walkforward"
    return result


# ── 主函数（优化版：每个period只算一次因子矩阵）────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="Walk-Forward因子回测")
    parser.add_argument("--train", type=int, default=12, help="训练窗口(月)")
    parser.add_argument("--test", type=int, default=1, help="测试窗口(月)")
    parser.add_argument("--top", type=int, default=10, help="选基数量")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--scheme", default="all",
                        choices=["all", "fixed", "equal", "ic", "icir", "dynamic"],
                        help="权重方案")
    parser.add_argument("--pool", default="all",
                        choices=["all", "qdii", "a_share"],
                        help="基金池: all/qdii/a_share")
    parser.add_argument(
        "--input-manifest",
        type=Path,
        default=None,
        help="冻结输入 manifest；内容变化时返回 INPUT_MANIFEST_MISMATCH",
    )
    output_group = parser.add_mutually_exclusive_group()
    output_group.add_argument(
        "--stream",
        action="store_true",
        help="每期输出JSON到stdout（供前端实时画曲线）",
    )
    output_group.add_argument(
        "--stdout-json",
        action="store_true",
        help="只向stdout输出一次规范结果JSON，不写results目录",
    )
    args = parser.parse_args()
    if args.train < 1 or args.test < 1 or args.top < 1:
        parser.error("--train、--test、--top 必须为正整数")
    personal_contract = DEFAULT_PERSONAL_RESEARCH_CONTRACT

    t0 = time.time()
    log.info("=" * 60)
    log.info("Walk-Forward backtest  train=%dm  test=%dm  top=%d  pool=%s",
             args.train, args.test, args.top, args.pool)
    log.info("=" * 60)

    # 1. 加载数据
    nav_exclusions: dict[str, object] = {}
    nav_input_paths: list[Path] = []
    nav_data = load_all_nav(
        args.min_nav,
        args.pool,
        return_basis=DEFAULT_RETURN_BASIS,
        rejections=nav_exclusions,
        input_paths=nav_input_paths,
    )
    if len(nav_data) < 50:
        log.error("Not enough funds: %d", len(nav_data))
        if args.stdout_json:
            print(
                canonical_json_text(
                    {
                        "config": {
                            "train_months": args.train,
                            "test_months": args.test,
                            "top_k": args.top,
                            "min_nav": args.min_nav,
                            "pool": args.pool,
                        },
                        "funds_tested": len(nav_data),
                        "nav_basis_by_code": {},
                        "return_basis_by_code": {},
                        "nav_exclusion_reasons": {
                            "nav_contract_rejected": nav_exclusions,
                            "calculation_rejected": (
                                f"fewer_than_50_accepted_nav_series:{len(nav_data)}"
                            ),
                        },
                        "periods": [],
                        "results": [],
                        "research_only": True,
                        "production_allowed": False,
                        "gate_unlock": False,
                        "status": "BACKTEST_CREDIBILITY_BLOCKED",
                        "calculation_status": "nav_contract_rejected",
                    }
                ),
                flush=True,
            )
            return
        write_research_rejection_artifact(
            OUT_DIR,
            "factor_walkforward",
            return_basis=DEFAULT_RETURN_BASIS,
            input_paths=nav_input_paths,
            sidecar_paths=[path.with_suffix(".metadata.json") for path in nav_input_paths],
            exclusions={
                "nav_contract_rejected": nav_exclusions,
                "calculation_rejected": f"fewer_than_50_accepted_nav_series:{len(nav_data)}",
            },
            payload={
                "config": {
                    "train_months": args.train,
                    "test_months": args.test,
                    "top_k": args.top,
                    "min_nav": args.min_nav,
                    "pool": args.pool,
                },
                "funds_tested": len(nav_data),
                "nav_basis_by_code": {},
                "return_basis_by_code": {},
                "nav_exclusion_reasons": {
                    "nav_contract_rejected": nav_exclusions,
                    "calculation_rejected": f"fewer_than_50_accepted_nav_series:{len(nav_data)}",
                },
                "results": [],
                "periods": [],
            },
        )
        sys.exit(1)
    try:
        nav_contract = validate_nav_aggregation_contract(
            nav_data,
            context="factor_walkforward_cli",
            max_gap_days=MAX_NAV_GAP_DAYS,
        )
        basis_by_code = {
            str(code): str(value)
            for code, value in sorted(
                (nav_contract.get("basis_by_code") or {}).items(), key=lambda item: str(item[0])
            )
        }
    except NavBasisError as exc:
        # Keep the small explicit-basis fixture boundary usable in tests; the
        # production loader attaches source metadata and is rejected here.
        if not all(
            not getattr(series, "attrs", {}).get("source_metadata")
            for series in nav_data.values()
        ):
            log.error("NAV aggregation contract rejected: %s", exc)
            nav_exclusions["__aggregation__"] = str(exc)
            if args.stdout_json:
                print(
                    canonical_json_text(
                        {
                            "config": {
                                "train_months": args.train,
                                "test_months": args.test,
                                "top_k": args.top,
                                "min_nav": args.min_nav,
                                "pool": args.pool,
                            },
                            "funds_tested": len(nav_data),
                            "nav_basis_by_code": {},
                            "return_basis_by_code": {},
                            "nav_contract": {
                                "status": "nav_contract_rejected",
                                "error": str(exc),
                            },
                            "nav_exclusion_reasons": {
                                "nav_contract_rejected": nav_exclusions,
                            },
                            "periods": [],
                            "results": [],
                            "research_only": True,
                            "production_allowed": False,
                            "gate_unlock": False,
                            "status": "BACKTEST_CREDIBILITY_BLOCKED",
                            "calculation_status": "nav_contract_rejected",
                        }
                    ),
                    flush=True,
                )
                return
            write_research_rejection_artifact(
                OUT_DIR,
                "factor_walkforward",
                return_basis=DEFAULT_RETURN_BASIS,
                input_paths=nav_input_paths,
                sidecar_paths=[path.with_suffix(".metadata.json") for path in nav_input_paths],
                exclusions={"nav_contract_rejected": nav_exclusions},
                payload={
                    "config": {
                        "train_months": args.train,
                        "test_months": args.test,
                        "top_k": args.top,
                        "min_nav": args.min_nav,
                        "pool": args.pool,
                    },
                    "funds_tested": len(nav_data),
                    "nav_basis_by_code": {},
                    "return_basis_by_code": {},
                    "nav_contract": {
                        "status": "nav_contract_rejected",
                        "error": str(exc),
                    },
                    "nav_exclusion_reasons": {"nav_contract_rejected": nav_exclusions},
                    "results": [],
                    "periods": [],
                },
            )
            sys.exit(1)
        basis_by_code = {}
        for code, series in sorted(nav_data.items(), key=lambda item: str(item[0])):
            attrs = getattr(series, "attrs", {})
            resolution = attrs.get("nav_resolution")
            basis = str(
                resolution.get("return_basis") if isinstance(resolution, dict) else ""
            )
            if not basis:
                log.error("NAV resolution metadata missing for %s", code)
                sys.exit(1)
            basis_by_code[str(code)] = basis
        if len(set(basis_by_code.values())) > 1:
            log.error("Mixed NAV bases are not aggregable: %s", sorted(set(basis_by_code.values())))
            sys.exit(1)
        nav_contract = {
            "context": "factor_walkforward_cli",
            "status": "legacy_fixture_basis_only",
            "error": str(exc),
            "basis_by_code": basis_by_code,
            "valid_code_count": len(basis_by_code),
        }
    nav_resolution_by_code = {
        str(code): dict(getattr(series, "attrs", {}).get("nav_resolution") or {})
        for code, series in sorted(nav_data.items(), key=lambda item: str(item[0]))
    }

    # 2. 加载因子。The fixed control deliberately has no factor dependency.
    factor_names: list[str] = []
    if args.scheme != "fixed":
        registry = load_registered_factors()
        if not registry:
            log.error("No registered factors")
            sys.exit(1)

        # Historical WF only accepts dated NAV-derived features. Static factors
        # without an as-of snapshot must not be projected into every period.
        probe_series = next(iter(nav_data.values()))
        dynamic_factor_names = set(
            compute_nav_factors(probe_series.values, min_nav=min(120, args.min_nav))
        )
        factor_names = sorted(name for name in registry if name in dynamic_factor_names)
        if not factor_names:
            log.error("No dated NAV-derived factors with an as-of history")
            sys.exit(1)
        log.info("Factors: %d", len(factor_names))
    else:
        log.info("Fixed control: factors disabled")

    manifest_input_paths = sorted(
        {
            Path(str(path))
            for path in [
                *nav_input_paths,
                *[
                    series.attrs["source_path"]
                    for series in nav_data.values()
                    if series.attrs.get("source_path")
                ],
            ]
            if path
        },
        key=lambda path: str(path),
    )
    manifest_sidecar_paths = [
        path.with_suffix(".metadata.json") for path in manifest_input_paths
    ]
    current_input_manifest = build_input_manifest(
        csv_paths=manifest_input_paths,
        sidecar_paths=manifest_sidecar_paths,
        code_paths=[
            __file__,
            _ROOT / "core/backtest/canonical.py",
            _ROOT / "core/backtest/personal_research.py",
            _ROOT / "core/backtest/replay.py",
        ],
        root=_ROOT,
        fund_codes=sorted(nav_data),
        fields=["date", "unit_nav"],
        nav_basis=DEFAULT_RETURN_BASIS,
        config={
            "train_months": args.train,
            "test_months": args.test,
            "top_k": args.top,
            "min_nav": args.min_nav,
            "pool": args.pool,
            "scheme": args.scheme,
        },
        factor_names=factor_names,
        train_months=args.train,
        test_months=args.test,
        execution_policy=personal_contract.execution_policy,
        contract=personal_contract.to_dict(),
    )
    if args.input_manifest is not None:
        try:
            verify_input_manifest(
                load_input_manifest(args.input_manifest),
                current_input_manifest,
            )
        except InputManifestMismatch as exc:
            payload = {
                "config": {
                    "train_months": args.train,
                    "test_months": args.test,
                    "top_k": args.top,
                    "min_nav": args.min_nav,
                    "pool": args.pool,
                },
                "status": INPUT_MANIFEST_MISMATCH,
                "error": str(exc),
                "research_only": True,
                "production_allowed": False,
                "gate_unlock": False,
            }
            if args.stdout_json:
                print(canonical_json_text(payload), flush=True)
                return
            log.error("%s", exc)
            sys.exit(1)

    # 3. 构建月度时间轴
    all_dates = sorted(set(d for nav in nav_data.values() for d in nav.index))
    monthly_periods = pd.period_range(
        pd.Timestamp(all_dates[0]).to_period("M"),
        pd.Timestamp(all_dates[-1]).to_period("M"),
        freq="M",
    )
    monthly_ts = [period.start_time for period in monthly_periods]

    # 4. 确定方案
    schemes = ["fixed", "equal", "ic", "icir", "dynamic"] if args.scheme == "all" else [args.scheme]

    # 5. Walk-forward主循环：每个period只算一次因子矩阵
    train_m = args.train
    test_m = args.test
    top_k = args.top

    # 每个方案的逐期收益；所有方案共享同一 canonical 测试周期索引。
    scheme_rets: dict[str, list[float]] = {s: [] for s in schemes}
    scheme_bench_rets: dict[str, list[float]] = {s: [] for s in schemes}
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
        train_end = _month_end(monthly_ts[i + train_m - 1])
        test_start = monthly_ts[i + train_m]
        test_end_idx = min(i + train_m + test_m - 1, len(monthly_ts) - 1)
        test_end = _month_end(monthly_ts[test_end_idx])

        period_idx += 1
        log.info("Period %d: train %s~%s, test %s~%s",
                 period_idx, train_start.date(), train_end.date(),
                 test_start.date(), test_end.date())

        period_key = f"period:{train_start.date()}~{train_end.date()}"

        # 计算因子矩阵（每个 period 只算一次）。The fixed control does not
        # consult factors, training weights, or ranking at all.
        factor_matrix = pd.DataFrame()
        train_fwd = pd.Series(dtype=float)
        if any(scheme != "fixed" for scheme in schemes):
            t1 = time.time()
            factor_matrix = compute_factor_matrix(
                nav_data, factor_names, as_of=str(train_end.date())
            )
            train_fwd = _finite_return_series(
                compute_forward_returns(nav_data, str(train_start.date()), str(train_end.date()))
            )
            log.info("  Factor matrix: %d funds x %d factors (%.1fs)",
                     len(factor_matrix), len(factor_names), time.time() - t1)

        # 测试期收益与基准对所有方案共用。
        test_fwd = _finite_return_series(
            compute_forward_returns(nav_data, str(test_start.date()), str(test_end.date()))
        )
        bench_ret = float(test_fwd.mean()) if len(test_fwd) else 0.0
        bench_status = "invested" if len(test_fwd) else "cash_no_valid_benchmark_members"

        period_scheme_rets: dict[str, float] = {}
        for scheme in schemes:
            port_ret = 0.0
            reason = ""
            weights: dict[str, float] = {}
            top_funds: list[object] = []
            included_codes: list[object] = []
            omitted_codes: list[object] = []

            if scheme == "fixed":
                included_codes = sorted(test_fwd.index.tolist(), key=str)
                top_funds = list(included_codes)
                if included_codes:
                    # Fixed control: equal-weight every valid test-window member;
                    # its return is the current benchmark by construction.
                    port_ret = bench_ret
                else:
                    reason = "no_valid_test_return_cash"
            elif len(factor_matrix) < 30 or len(train_fwd) < 30:
                reason = "insufficient_training_data"
            else:
                weights = _weights_for_scheme(
                    scheme,
                    nav_data,
                    factor_names,
                    train_start,
                    train_end,
                )
                top_funds, ranking_reason = _stable_top_funds(factor_matrix, weights, top_k)
                if not weights:
                    reason = "no_valid_factor"
                elif not top_funds:
                    reason = ranking_reason or "no_complete_factor_rows"
                else:
                    included_codes = [code for code in top_funds if code in test_fwd.index]
                    omitted_codes = [code for code in top_funds if code not in included_codes]
                    if included_codes:
                        # Omitted selected funds remain in cash; no zero return
                        # is fabricated and the nominal top-k weight is retained.
                        port_ret = float(
                            sum(float(test_fwd[code]) for code in included_codes) / len(top_funds)
                        )
                        if omitted_codes:
                            reason = "missing_selected_test_returns_cash"
                    else:
                        reason = "no_valid_test_return_cash"

            period_scheme_rets[scheme] = float(port_ret)
            if reason:
                scheme_exclusions[f"{scheme}:{period_key}"] = reason

        bench_rets.append(bench_ret)
        period_info.append({
            "train": f"{train_start.date()}~{train_end.date()}",
            "test": f"{test_start.date()}~{test_end.date()}",
            "bench_ret": round(bench_ret, 6),
            "n_universe": len(test_fwd),
            "benchmark_status": bench_status,
        })
        for scheme, port_ret in period_scheme_rets.items():
            scheme_rets[scheme].append(port_ret)
            scheme_bench_rets[scheme].append(bench_ret)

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

    results: list[dict] = []
    for scheme in schemes:
        port_arr = np.array(scheme_rets[scheme])
        if len(port_arr) == 0:
            continue
        scheme_bench_arr = np.array(scheme_bench_rets[scheme])
        if len(scheme_bench_arr) != len(port_arr):
            log.error("Benchmark alignment failed for scheme %s", scheme)
            continue

        scheme_bench_cumret = (
            float(np.prod(1 + scheme_bench_arr) - 1)
            if len(scheme_bench_arr) > 0
            else 0.0
        )
        n_years = len(scheme_bench_arr) * test_m / 12
        scheme_bench_annual = (
            (1 + scheme_bench_cumret) ** (1 / max(n_years, 0.1)) - 1
            if n_years > 0
            else 0
        )
        alpha_arr = port_arr - scheme_bench_arr

        port_cumret = float(np.prod(1 + port_arr) - 1)
        port_annual = (1 + port_cumret) ** (1 / max(n_years, 0.1)) - 1 if n_years > 0 else 0
        port_sharpe = float(port_arr.mean() / port_arr.std() * np.sqrt(12 / test_m)) if port_arr.std() > 1e-10 else 0
        bench_sharpe = float(scheme_bench_arr.mean() / scheme_bench_arr.std() * np.sqrt(12 / test_m)) if scheme_bench_arr.std() > 1e-10 else 0
        win_rate = float((alpha_arr > 0).mean()) if len(alpha_arr) > 0 else 0
        port_cum = np.cumprod(1 + port_arr)
        port_dd = float(np.min(port_cum / np.maximum.accumulate(port_cum) - 1)) if len(port_cum) > 0 else 0.0

        results.append({
            "scheme": scheme,
            "n_factors": 0 if scheme == "fixed" else len(factor_names),
            "n_periods": len(port_arr),
            "period_returns": [round(_safe_float(float(value)), 6) for value in port_arr],
            "period_benchmark_returns": [
                round(_safe_float(float(value)), 6) for value in scheme_bench_arr
            ],
            "cumulative_return": round(_safe_float(port_cumret), 4),
            "benchmark_return": round(_safe_float(scheme_bench_cumret), 4),
            "alpha_total": round(_safe_float(port_cumret - scheme_bench_cumret), 4),
            "annual_return": round(_safe_float(port_annual), 4),
            "benchmark_annual": round(_safe_float(scheme_bench_annual), 4),
            "alpha_annual": round(_safe_float(port_annual - scheme_bench_annual), 4),
            "sharpe": round(_safe_float(port_sharpe), 4),
            "benchmark_sharpe": round(_safe_float(bench_sharpe), 4),
            "max_drawdown": round(_safe_float(port_dd), 4),
            "win_rate": round(_safe_float(win_rate), 4),
        })

    # 7. 保存（含逐期累计数据）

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

    out_file: Path | None = None
    try:
        result_payload = canonical_result_payload({
            "config": {
                "train_months": train_m,
                "test_months": test_m,
                "top_k": top_k,
                "min_nav": args.min_nav,
                "pool": args.pool,
                "n_funds": len(nav_data),
                "n_factors": len(factor_names),
                "personal_research_contract": personal_contract.to_dict(),
                "input_manifest_sha256": current_input_manifest["manifest_sha256"],
            },
            "nav_basis_by_code": basis_by_code,
            "return_basis_by_code": basis_by_code,
            "nav_contract": nav_contract,
            "nav_resolution_by_code": nav_resolution_by_code,
            "nav_exclusion_reasons": {
                "nav_contract_rejected": nav_exclusions,
                "period_exclusions": scheme_exclusions,
            },
            "gate_snapshot": dict(_GATE_SNAPSHOT),
            "research_only": True,
            "production_allowed": False,
            "status": "BACKTEST_CREDIBILITY_BLOCKED",
            "periods": period_info,
            "cumulative": cum_series,
            "benchmark_cumulative": bench_cum_series,
            "results": results,
            "model_profile": "personal_research_walkforward",
        })
        canonical_result_sha256 = canonical_json_sha256(result_payload)
        if args.stdout_json:
            print(canonical_json_text(result_payload), flush=True)
            return

        run_id, run_dir = versioned_research_output_dir(
            "factor_walkforward",
            root=OUT_DIR,
        )
        run_dir.mkdir(parents=True, exist_ok=True)
        out_file = run_dir / "walkforward_results.json"
        written_sha256 = write_canonical_json(out_file, result_payload)
        if written_sha256 != canonical_result_sha256:
            raise OSError("canonical result hash changed while writing")
        input_paths = manifest_input_paths
        sidecar_paths = manifest_sidecar_paths
        run_manifest = build_research_run_manifest(
            run_id=run_id,
            return_basis=DEFAULT_RETURN_BASIS,
            input_paths=input_paths,
            sidecar_paths=sidecar_paths,
            run_dir=run_dir,
            canonical_result_sha256=canonical_result_sha256,
            exclusions={
                "nav_contract_rejected": nav_exclusions,
                "period_exclusions": scheme_exclusions,
            },
        )
        run_manifest["input_manifest_sha256"] = current_input_manifest["manifest_sha256"]
        run_manifest["input_manifest_file"] = "input_manifest.json"
        run_manifest["config"] = {
            "train_months": train_m,
            "test_months": test_m,
            "top_k": top_k,
            "min_nav": args.min_nav,
            "pool": args.pool,
            "scheme": args.scheme,
        }
        run_manifest["factor_names"] = list(factor_names)
        run_manifest["execution_policy"] = personal_contract.execution_policy
        run_record = {
            "run_id": run_id,
            "run_at": pd.Timestamp.now().isoformat(),
            "run_dir": str(run_dir),
            "result_path": str(out_file),
            "canonical_result_sha256": canonical_result_sha256,
            "input_file_sha256": run_manifest["input_file_sha256"],
            "sidecar_sha256": run_manifest["sidecar_sha256"],
            "input_manifest_sha256": current_input_manifest["manifest_sha256"],
            "research_only": True,
            "production_allowed": False,
            "gate_unlock": False,
            "status": "BACKTEST_CREDIBILITY_BLOCKED",
        }
        (run_dir / "walkforward_run_record.json").write_text(
            json.dumps(
                run_record,
                ensure_ascii=False,
                indent=2,
                sort_keys=True,
                separators=(",", ":"),
            ),
            encoding="utf-8",
        )
        write_research_run_manifest(run_dir, run_manifest)
        write_input_manifest(run_dir / "input_manifest.json", current_input_manifest)
        # Preserve the old read path for existing fixture consumers only when
        # it is absent.  A legacy file is never overwritten; new runs remain
        # under their immutable run directory above.
        compatibility_result = OUT_DIR / "walkforward_results.json"
        if not compatibility_result.exists():
            compatibility_result.write_text(
                out_file.read_text(encoding="utf-8"),
                encoding="utf-8",
            )
        compatibility_record = OUT_DIR / "walkforward_run_record.json"
        if not compatibility_record.exists():
            compatibility_record.write_text(
                json.dumps(
                    run_record,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                encoding="utf-8",
            )
        log.info("Saved: %s", out_file)
    except OSError as e:
        log.error("Save failed: %s - %s", out_file or OUT_DIR, e)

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
