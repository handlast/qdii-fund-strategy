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
from collections.abc import Mapping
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
from core.backtest.personal_research import PersonalResearchContract
from core.backtest.contract import (
    BACKTEST_CREDIBILITY_BLOCKED,
    CALCULATION_STATUS_RESEARCH_CONTRACT_VERIFIED,
    input_manifest_sha256_for_nav,
    research_contract_fields,
    research_gate_snapshot,
)
from core.backtest.replay import (
    INPUT_MANIFEST_MISMATCH,
    build_input_manifest,
    canonical_result_payload,
    load_input_manifest,
    sha256_file,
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
_GATE_SNAPSHOT = research_gate_snapshot()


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


def _canonical_scheme(scheme: str) -> str:
    if scheme == "dynamic":
        return "ic"
    return scheme


def _factor_timing_contract(personal_contract: PersonalResearchContract | None) -> dict[str, object]:
    return {
        "signal_timing": "train_window_only",
        "decision_timing": "last_train_nav_at_period_end",
        "execution_timing": (
            personal_contract.execution_policy
            if personal_contract is not None
            else "last_real_nav_at_period_end"
        ),
        "valuation_timing": "test_window_nav_dates",
        "publication_timing": "not_proven",
        "available_timing": "not_proven",
    }


def _factor_result_contract(
    *,
    nav_data: dict[str, pd.Series],
    scheme: str,
    train_months: int,
    test_months: int,
    top_k: int,
    cost_bps: float,
    personal_contract: PersonalResearchContract | None,
    input_manifest: Mapping[str, object] | None,
) -> dict[str, object]:
    if input_manifest is not None and input_manifest.get("manifest_sha256"):
        manifest_hash = str(input_manifest["manifest_sha256"])
    else:
        manifest_hash = input_manifest_sha256_for_nav(
            nav_data,
            config={
                "scheme": scheme,
                "train_months": train_months,
                "test_months": test_months,
                "top_k": top_k,
                "cost_bps": cost_bps,
                "personal_research_contract": (
                    personal_contract.to_dict() if personal_contract is not None else None
                ),
            },
        )
    return research_contract_fields(
        input_manifest_sha256=manifest_hash,
        return_basis=next(
            (
                str(getattr(series, "attrs", {}).get("return_basis") or "")
                for series in nav_data.values()
                if getattr(series, "attrs", {}).get("return_basis")
            ),
            DEFAULT_RETURN_BASIS,
        ),
        timing_contract=_factor_timing_contract(personal_contract),
    )


def _run_factor_walkforward(
    nav_data: dict[str, pd.Series],
    factor_names: list[str],
    *,
    train_months: int = 12,
    test_months: int = 1,
    top_k: int = 10,
    scheme: str = "equal",
    cost_bps: float = 20.0,
    personal_contract: PersonalResearchContract | None = None,
    input_manifest: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Single runner used by both the Python API and the CLI."""
    contract_fields = _factor_result_contract(
        nav_data=nav_data,
        scheme=scheme,
        train_months=train_months,
        test_months=test_months,
        top_k=top_k,
        cost_bps=cost_bps,
        personal_contract=personal_contract,
        input_manifest=input_manifest,
    )
    base: dict[str, object] = {
        "scheme": scheme,
        **contract_fields,
        "status": BACKTEST_CREDIBILITY_BLOCKED,
        "calculation_status": CALCULATION_STATUS_RESEARCH_CONTRACT_VERIFIED,
        "benchmark": "frozen_input_pool_equal_weight",
        "train_months": train_months,
        "test_months": test_months,
        "top_k": top_k,
        "cost_bps": float(cost_bps),
        "periods": [],
        "period_ledger": [],
        "lots": [],
        "daily_ledger": [],
        "exclusion_reasons": {},
    }
    if personal_contract is not None:
        base["personal_research_contract"] = personal_contract.to_dict()
        base["model_profile"] = "personal_research_walkforward"

    if train_months < 1 or test_months < 1 or top_k < 1:
        base.update(
            {
                "n_periods": 0,
                "status": "invalid_parameters",
                "calculation_status": "invalid_parameters",
            }
        )
        return base
    if not math.isfinite(float(cost_bps)) or float(cost_bps) < 0:
        base.update(
            {
                "n_periods": 0,
                "status": "invalid_parameters",
                "calculation_status": "invalid_parameters",
                "exclusion_reasons": {"cost_bps": "cost_bps must be finite and non-negative"},
            }
        )
        return base
    if scheme not in {"fixed", "equal", "ic", "icir", "dynamic"}:
        base.update(
            {
                "n_periods": 0,
                "status": "unknown_weight_scheme",
                "calculation_status": "unknown_weight_scheme",
                "exclusion_reasons": {"scheme": "unknown_weight_scheme"},
            }
        )
        return base
    if personal_contract is not None and test_months > 1:
        base.update(
            {
                "n_periods": 0,
                "status": "personal_test_window_exceeds_one_month",
                "calculation_status": "personal_test_window_exceeds_one_month",
            }
        )
        return base

    basis_by_code: dict[str, str] = {}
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
        base.update(
            {
                "n_periods": 0,
                "status": "nav_contract_rejected",
                "calculation_status": "nav_contract_rejected",
                "basis_by_code": basis_by_code,
                "exclusion_reasons": {"nav_contract": str(exc)},
            }
        )
        return base
    base["basis_by_code"] = basis_by_code
    base["nav_contract"] = nav_contract
    base["return_basis_by_code"] = dict(basis_by_code)
    base["nav_basis_by_code"] = dict(basis_by_code)

    ordered_factor_names = sorted({str(name) for name in factor_names})
    canonical_scheme = _canonical_scheme(scheme)
    all_codes = sorted({str(code) for code in nav_data}, key=str)
    all_dates = sorted(set(d for nav in nav_data.values() for d in nav.index))
    if not all_dates:
        base.update(
            {
                "n_periods": 0,
                "status": "empty_nav_data",
                "calculation_status": "empty_nav_data",
                "exclusion_reasons": {"nav_data": "empty"},
            }
        )
        return base
    monthly_periods = pd.period_range(
        pd.Timestamp(all_dates[0]).to_period("M"),
        pd.Timestamp(all_dates[-1]).to_period("M"),
        freq="M",
    )
    monthly_ts = [period.start_time for period in monthly_periods]
    periods: list[dict[str, object]] = []
    exclusions: dict[str, str] = {}
    portfolio_rets: list[float] = []
    benchmark_rets: list[float] = []
    previous_weights: dict[str, float] = {}
    i = 0
    period_idx = 0
    while i + train_months + test_months <= len(monthly_ts):
        train_start = monthly_ts[i]
        train_end = _month_end(monthly_ts[i + train_months - 1])
        test_start = monthly_ts[i + train_months]
        test_end_idx = min(i + train_months + test_months - 1, len(monthly_ts) - 1)
        test_end = _month_end(monthly_ts[test_end_idx])
        period_idx += 1
        period_key = f"period:{train_start.date()}~{train_end.date()}"

        factor_matrix = pd.DataFrame()
        train_fwd = pd.Series(dtype=float)
        if canonical_scheme != "fixed":
            factor_matrix = compute_factor_matrix(
                nav_data, ordered_factor_names, as_of=str(train_end.date())
            )
            train_fwd = _finite_return_series(
                compute_forward_returns(nav_data, str(train_start.date()), str(train_end.date()))
            )
        raw_test_fwd = compute_forward_returns(
            nav_data, str(test_start.date()), str(test_end.date())
        )
        test_fwd = _finite_return_series(raw_test_fwd)
        if not test_fwd.empty:
            test_fwd.index = test_fwd.index.map(str)
        benchmark_exclusions = {
            code: "missing_or_stale_test_nav"
            for code in all_codes
            if code not in {str(value) for value in test_fwd.index}
        }
        benchmark_members = list(all_codes)
        benchmark_valid = [code for code in benchmark_members if code in test_fwd.index]
        bench_ret = float(test_fwd.loc[benchmark_valid].mean()) if benchmark_valid else 0.0
        bench_status = "invested" if benchmark_valid else "cash_no_valid_benchmark_members"

        top_funds: list[str] = []
        included_codes: list[str] = []
        omitted_codes: list[str] = []
        omission_reasons: dict[str, str] = {}
        current_weights: dict[str, float] = {}
        cycle_reason = ""
        cycle_status = "cash"
        if canonical_scheme == "fixed":
            included_codes = benchmark_valid
            top_funds = list(benchmark_members)
            if included_codes:
                current_weights = {
                    code: 1.0 / len(included_codes) for code in included_codes
                }
                cycle_status = "invested"
            else:
                cycle_reason = "no_valid_test_return_cash"
        elif len(factor_matrix) < 30 or len(train_fwd) < 30:
            cycle_reason = "insufficient_training_data"
        else:
            factor_weights = _weights_for_scheme(
                canonical_scheme,
                nav_data,
                ordered_factor_names,
                train_start,
                train_end,
            )
            top_funds_raw, ranking_reason = _stable_top_funds(
                factor_matrix, factor_weights, top_k
            )
            top_funds = [str(code) for code in top_funds_raw]
            if not factor_weights:
                cycle_reason = "no_valid_factor"
            elif not top_funds:
                cycle_reason = ranking_reason or "no_complete_factor_rows"
            else:
                included_codes = [code for code in top_funds if code in test_fwd.index]
                omitted_codes = [code for code in top_funds if code not in included_codes]
                omission_reasons = {
                    code: "missing_forward_return" for code in omitted_codes
                }
                if included_codes:
                    nominal_weight = 1.0 / len(top_funds)
                    current_weights = {
                        code: nominal_weight for code in included_codes
                    }
                    cycle_status = "invested" if not omitted_codes else "invested_with_cash"
                    if omitted_codes:
                        cycle_reason = "missing_selected_test_returns_cash"
                else:
                    cycle_reason = "no_valid_test_return_cash"

        if cycle_reason:
            exclusions[f"{canonical_scheme}:{period_key}"] = cycle_reason
        prior_weights = dict(sorted(previous_weights.items()))
        turnover = float(
            sum(
                abs(current_weights.get(code, 0.0) - previous_weights.get(code, 0.0))
                for code in set(previous_weights) | set(current_weights)
            )
        )
        gross_return = float(
            sum(current_weights.get(code, 0.0) * float(test_fwd.loc[code]) for code in current_weights)
        )
        cost_return = -(float(cost_bps) / 10000.0) * turnover
        port_ret = gross_return + cost_return
        cash_weight = max(0.0, 1.0 - sum(current_weights.values()))
        previous_weights = dict(sorted(current_weights.items()))
        portfolio_rets.append(float(port_ret))
        benchmark_rets.append(float(bench_ret))
        period_row: dict[str, object] = {
            "train": f"{train_start.date()}~{train_end.date()}",
            "test": f"{test_start.date()}~{test_end.date()}",
            "train_start": train_start.strftime("%Y-%m-%d"),
            "train_end": train_end.strftime("%Y-%m-%d"),
            "test_start": test_start.strftime("%Y-%m-%d"),
            "test_end": test_end.strftime("%Y-%m-%d"),
            "signal_date": train_end.strftime("%Y-%m-%d"),
            "decision_date": train_end.strftime("%Y-%m-%d"),
            "execution_date": test_start.strftime("%Y-%m-%d"),
            "return_start_nav_date": test_start.strftime("%Y-%m-%d"),
            "return_end_nav_date": test_end.strftime("%Y-%m-%d"),
            "port_ret": round(float(port_ret), 6),
            "portfolio_return": round(float(port_ret), 6),
            "bench_ret": round(float(bench_ret), 6),
            "benchmark_return": round(float(bench_ret), 6),
            "alpha": round(float(port_ret - bench_ret), 6),
            "cycle_status": cycle_status,
            "cycle_reason": cycle_reason,
            "benchmark_status": bench_status,
            "benchmark_members": benchmark_members,
            "benchmark_valid_members": benchmark_valid,
            "benchmark_excluded_codes": benchmark_exclusions,
            "n_funds": len(top_funds),
            "included_codes": included_codes,
            "omitted_codes": omitted_codes,
            "omission_reasons": omission_reasons,
            "n_universe": len(benchmark_valid),
            "return_basis": next(iter(basis_by_code.values()), None),
            "weights": dict(sorted(current_weights.items())),
            "previous_weights": prior_weights,
            "cash_weight": round(float(cash_weight), 12),
            "gross_return": round(float(gross_return), 12),
            "turnover": round(float(turnover), 12),
            "cost_bps": float(cost_bps),
            "cost_return": round(float(cost_return), 12),
            "net_return": round(float(port_ret), 12),
            "execution_policy": (
                personal_contract.execution_policy
                if personal_contract is not None
                else "last_real_nav_at_period_end"
            ),
            "holding_period_days": int((test_end - test_start).days),
        }
        periods.append(period_row)
        i += test_months

    if not portfolio_rets:
        base.update(
            {
                "n_periods": 0,
                "basis_by_code": basis_by_code,
                "exclusion_reasons": exclusions,
                "status": "no_valid_period",
                "calculation_status": "no_valid_period",
            }
        )
        return base

    port_arr = np.array(portfolio_rets, dtype=float)
    bench_arr = np.array(benchmark_rets, dtype=float)
    alpha_arr = port_arr - bench_arr
    port_cumret = float(np.prod(1 + port_arr) - 1)
    bench_cumret = float(np.prod(1 + bench_arr) - 1)
    n_years = len(port_arr) * test_months / 12
    port_annual = (1 + port_cumret) ** (1 / max(n_years, 0.1)) - 1 if n_years > 0 else 0.0
    bench_annual = (1 + bench_cumret) ** (1 / max(n_years, 0.1)) - 1 if n_years > 0 else 0.0
    port_sharpe = float(port_arr.mean() / port_arr.std() * np.sqrt(12 / test_months)) if port_arr.std() > 1e-10 else 0.0
    bench_sharpe = float(bench_arr.mean() / bench_arr.std() * np.sqrt(12 / test_months)) if bench_arr.std() > 1e-10 else 0.0
    port_cum = np.cumprod(1 + port_arr)
    port_dd = float(np.min(port_cum / np.maximum.accumulate(port_cum) - 1))
    cumulative = np.cumprod(1 + port_arr) - 1
    benchmark_cumulative = np.cumprod(1 + bench_arr) - 1
    result = dict(base)
    result.update(
        {
            "n_periods": len(periods),
            "n_factors": 0 if canonical_scheme == "fixed" else len(ordered_factor_names),
            "canonical_scheme": canonical_scheme,
            "cumulative_return": round(_safe_float(port_cumret), 4),
            "benchmark_return": round(_safe_float(bench_cumret), 4),
            "alpha_total": round(_safe_float(port_cumret - bench_cumret), 4),
            "annual_return": round(_safe_float(port_annual), 4),
            "benchmark_annual": round(_safe_float(bench_annual), 4),
            "alpha_annual": round(_safe_float(port_annual - bench_annual), 4),
            "sharpe": round(_safe_float(port_sharpe), 4),
            "benchmark_sharpe": round(_safe_float(bench_sharpe), 4),
            "max_drawdown": round(_safe_float(port_dd), 4),
            "win_rate": round(_safe_float(float((alpha_arr > 0).mean())), 4),
            "avg_period_return": round(_safe_float(float(port_arr.mean())), 6),
            "avg_alpha": round(_safe_float(float(alpha_arr.mean())), 6),
            "portfolio_returns": [round(_safe_float(float(value)), 6) for value in port_arr],
            "benchmark_returns": [round(_safe_float(float(value)), 6) for value in bench_arr],
            "period_returns": [round(_safe_float(float(value)), 6) for value in port_arr],
            "period_benchmark_returns": [round(_safe_float(float(value)), 6) for value in bench_arr],
            "cumulative": [round(_safe_float(float(value)), 6) for value in cumulative],
            "benchmark_cumulative": [round(_safe_float(float(value)), 6) for value in benchmark_cumulative],
            "periods": periods,
            "period_ledger": periods,
            "exclusion_reasons": exclusions,
            "benchmark_members": all_codes,
            "status": BACKTEST_CREDIBILITY_BLOCKED,
            "calculation_status": CALCULATION_STATUS_RESEARCH_CONTRACT_VERIFIED,
        }
    )
    return result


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
    cost_bps: float = 20.0,
    *,
    input_manifest: Mapping[str, object] | None = None,
) -> dict:
    """Public API compatibility wrapper around the shared factor runner.

    ``registry`` is retained for callers that still pass it, but no historical
    IC/ICIR weight is read from that mapping.
    """
    del registry
    if personal_contract is not None and contract is not None and personal_contract != contract:
        raise TypeError("provide only one personal research contract")
    selected_contract = personal_contract or contract
    if selected_contract is not None and not isinstance(selected_contract, PersonalResearchContract):
        raise TypeError("personal_contract must be PersonalResearchContract")
    return _run_factor_walkforward(
        nav_data,
        factor_names,
        train_months=train_months,
        test_months=test_months,
        top_k=top_k,
        scheme=scheme,
        cost_bps=cost_bps,
        personal_contract=selected_contract,
        input_manifest=input_manifest,
    )


# ── CLI artifact helpers ────────────────────────────────────────────────────

def _build_contract_artifact_manifest(
    *,
    run_dir: Path,
    result_payload: Mapping[str, object],
    config: Mapping[str, object],
    input_manifest: Mapping[str, object],
    nav_data: Mapping[str, pd.Series],
    basis_by_code: Mapping[str, str],
) -> dict[str, object]:
    """Build the checker-shaped, explicitly non-promoting manifest."""
    def _record(path: Path, relative: str | None = None) -> dict[str, str]:
        return {
            "path": relative or path.name,
            "checksum": f"sha256:{sha256_file(path)}" if path.is_file() else "sha256:missing",
        }

    csv_records = list(input_manifest.get("csv") or [])
    raw_inputs = [
        {
            "path": str(record.get("path") or "in_memory_nav"),
            "checksum": str(record.get("sha256") or input_manifest.get("manifest_sha256") or "sha256:nav"),
        }
        for record in csv_records
        if isinstance(record, Mapping)
    ]
    if not raw_inputs:
        raw_inputs = [
            {
                "path": "in_memory_nav_series",
                "checksum": f"sha256:{input_manifest.get('manifest_sha256') or result_payload.get('input_manifest_sha256')}",
            }
        ]
    basis_values = set(str(value) for value in basis_by_code.values())
    if any(value.startswith("adjusted_nav") for value in basis_values):
        checker_basis = "adjusted_nav"
    elif any(value.startswith("acc_nav") for value in basis_values):
        checker_basis = "acc_nav"
    else:
        checker_basis = "unit_nav"
    gate = dict(result_payload.get("gate_snapshot") or research_gate_snapshot())
    manifest = {
        "strategy": {
            "strategy_id": "factor_walkforward_research",
            "strategy_version": "research_contract_v1",
        },
        "command": "python scripts/factor_walkforward.py",
        "config": _record(run_dir / "config.json", "config.json"),
        "code": {"commit": "working_tree", "dirty_worktree": True},
        "universe": {
            "version": "input_manifest_frozen_pool",
            "inclusion_reasons": {str(code): "accepted_nav_series" for code in sorted(nav_data)},
            "exclusion_reasons": dict(result_payload.get("nav_exclusion_reasons") or {}),
        },
        "data_sources": [
            {
                "name": "local_research_nav",
                "identity": "input_manifest_sha256:" + str(result_payload.get("input_manifest_sha256")),
            }
        ],
        "raw_inputs": raw_inputs,
        "fund_nav_basis": [
            {"fund_code": str(code), "nav_basis": checker_basis}
            for code in sorted(nav_data)
        ] or [{"fund_code": "in_memory", "nav_basis": checker_basis}],
        "return_basis": {
            "basis": str(result_payload.get("return_basis") or DEFAULT_RETURN_BASIS),
            "research_only": True,
            "degraded": True,
        },
        "timing": {
            "signal_date": "period_train_end",
            "visible_date": "not_proven",
            "valuation_date": "period_nav_date",
            "publication_date": "not_proven",
            "execution_date": "period_test_start",
            "confirmation_date": "not_proven",
            "settlement_date": "not_proven",
        },
        "calendar": {
            "fund_rule_calendar_evidence": "not_proven",
            "qdii_calendar_evidence": "not_proven",
        },
        "assumptions": {
            "fees": f"cost_bps={config.get('cost_bps', 20)}",
            "slippage": "not_modeled",
            "quota": "not_proven",
            "suspension": "missing_nav_stays_cash",
        },
        "ledger": _record(run_dir / "period_ledger.json", "period_ledger.json"),
        "trades_orders": _record(run_dir / "trades_orders.json", "trades_orders.json"),
        "benchmark": {
            "benchmark_id": "frozen_input_pool_equal_weight",
            "cash_flow_attribution_basis": "time_weighted_research_only",
        },
        "metrics": _record(run_dir / "metrics.json", "metrics.json"),
        "logs": {
            "stdout": _record(run_dir / "stdout.log", "stdout.log"),
            "stderr": _record(run_dir / "stderr.log", "stderr.log"),
            "log": _record(run_dir / "run.log", "run.log"),
        },
        "gate_snapshot": {
            "eligibility_status": gate.get("eligibility_status", "BACKTEST_ELIGIBILITY_BLOCKED"),
            "credibility_status": gate.get("credibility_status", BACKTEST_CREDIBILITY_BLOCKED),
            "blockers": list(gate.get("blockers") or ["research_only"]),
        },
        "permission_flags": {
            "factor_mining_allowed": False,
            "optimization_allowed": False,
            "shadow_allowed": False,
            "production_allowed": False,
        },
    }
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Research-contract verified factor walk-forward backtest")
    parser.add_argument("--train", type=int, default=12, help="训练窗口(月)")
    parser.add_argument("--test", type=int, default=1, help="测试窗口(月)")
    parser.add_argument("--top", type=int, default=10, help="选基数量")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--cost-bps", type=float, default=20.0, help="完整换手成本(bps)")
    parser.add_argument(
        "--scheme",
        default="all",
        choices=["all", "fixed", "equal", "ic", "icir", "dynamic"],
    )
    parser.add_argument("--pool", default="all", choices=["all", "qdii", "a_share"])
    parser.add_argument("--input-manifest", type=Path, default=None)
    output_group = parser.add_mutually_exclusive_group()
    output_group.add_argument("--stream", action="store_true")
    output_group.add_argument("--stdout-json", action="store_true")
    args = parser.parse_args()
    if args.train < 1 or args.test < 1 or args.top < 1:
        parser.error("--train、--test、--top 必须为正整数")
    if not math.isfinite(args.cost_bps) or args.cost_bps < 0:
        parser.error("--cost-bps 必须为有限非负数")

    t0 = time.time()
    # Factor walk-forward uses its own timing contract by default.  The
    # personal lot replay contract remains an explicit API opt-in; applying it
    # here would make CLI/API period ledgers disagree on execution timing.
    personal_contract: PersonalResearchContract | None = None
    nav_exclusions: dict[str, object] = {}
    nav_input_paths: list[Path] = []
    nav_data = load_all_nav(
        args.min_nav,
        args.pool,
        return_basis=DEFAULT_RETURN_BASIS,
        rejections=nav_exclusions,
        input_paths=nav_input_paths,
    )
    base_config = {
        "train_months": args.train,
        "test_months": args.test,
        "top_k": args.top,
        "min_nav": args.min_nav,
        "cost_bps": args.cost_bps,
        "pool": args.pool,
        "scheme": args.scheme,
    }

    def rejection_payload(status: str, error: str) -> dict[str, object]:
        fields = research_contract_fields(
            input_manifest_sha256=input_manifest_sha256_for_nav(
                nav_data,
                config=base_config,
            ),
            return_basis=DEFAULT_RETURN_BASIS,
            timing_contract=_factor_timing_contract(personal_contract),
        )
        fields.update(
            {
                "config": dict(base_config),
                "funds_tested": len(nav_data),
                "nav_basis_by_code": {},
                "return_basis_by_code": {},
                "nav_exclusion_reasons": {"nav_contract_rejected": nav_exclusions},
                "periods": [],
                "period_ledger": [],
                "results": [],
                "status": BACKTEST_CREDIBILITY_BLOCKED,
                "calculation_status": status,
                "error": error,
            }
        )
        return fields

    if len(nav_data) < 50:
        payload = rejection_payload(
            "nav_contract_rejected",
            f"fewer_than_50_accepted_nav_series:{len(nav_data)}",
        )
        if args.stdout_json:
            print(canonical_json_text(payload), flush=True)
            return
        write_research_rejection_artifact(
            OUT_DIR,
            "factor_walkforward",
            return_basis=DEFAULT_RETURN_BASIS,
            input_paths=nav_input_paths,
            sidecar_paths=[path.with_suffix(".metadata.json") for path in nav_input_paths],
            exclusions=payload.get("nav_exclusion_reasons"),
            payload=payload,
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
        if not all(
            not getattr(series, "attrs", {}).get("source_metadata")
            for series in nav_data.values()
        ):
            payload = rejection_payload("nav_contract_rejected", str(exc))
            if args.stdout_json:
                print(canonical_json_text(payload), flush=True)
                return
            write_research_rejection_artifact(
                OUT_DIR,
                "factor_walkforward",
                return_basis=DEFAULT_RETURN_BASIS,
                input_paths=nav_input_paths,
                sidecar_paths=[path.with_suffix(".metadata.json") for path in nav_input_paths],
                exclusions={"nav_contract": str(exc)},
                payload=payload,
            )
            sys.exit(1)
        basis_by_code = {
            str(code): str(getattr(series, "attrs", {}).get("return_basis") or "")
            for code, series in sorted(nav_data.items(), key=lambda item: str(item[0]))
        }
        nav_contract = {
            "context": "factor_walkforward_cli",
            "status": "legacy_fixture_basis_only",
            "error": str(exc),
            "basis_by_code": basis_by_code,
            "valid_code_count": len(basis_by_code),
        }

    factor_names: list[str] = []
    if args.scheme != "fixed":
        registry = load_registered_factors()
        if not registry:
            payload = rejection_payload("factor_registry_missing", "no registered factors")
            if args.stdout_json:
                print(canonical_json_text(payload), flush=True)
                return
            write_research_rejection_artifact(OUT_DIR, "factor_walkforward", payload=payload)
            return
        probe_series = next(iter(nav_data.values()))
        dynamic_factor_names = set(
            compute_nav_factors(probe_series.values, min_nav=min(120, args.min_nav))
        )
        factor_names = sorted(name for name in registry if name in dynamic_factor_names)
        if not factor_names:
            payload = rejection_payload("factor_registry_missing", "no dated NAV-derived factors")
            if args.stdout_json:
                print(canonical_json_text(payload), flush=True)
                return
            write_research_rejection_artifact(OUT_DIR, "factor_walkforward", payload=payload)
            return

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
    manifest_sidecar_paths = [path.with_suffix(".metadata.json") for path in manifest_input_paths]
    current_input_manifest = build_input_manifest(
        csv_paths=manifest_input_paths,
        sidecar_paths=manifest_sidecar_paths,
        code_paths=[
            __file__,
            _ROOT / "core/backtest/canonical.py",
            _ROOT / "core/backtest/contract.py",
            _ROOT / "core/backtest/personal_research.py",
            _ROOT / "core/backtest/replay.py",
        ],
        root=_ROOT,
        fund_codes=sorted(nav_data),
        fields=["date", "unit_nav"],
        nav_basis=DEFAULT_RETURN_BASIS,
        config=base_config,
        factor_names=factor_names,
        train_months=args.train,
        test_months=args.test,
        execution_policy=(
            personal_contract.execution_policy
            if personal_contract is not None
            else "last_real_nav_at_period_end"
        ),
        contract=personal_contract.to_dict() if personal_contract is not None else {},
    )
    if args.input_manifest is not None:
        try:
            verify_input_manifest(load_input_manifest(args.input_manifest), current_input_manifest)
        except InputManifestMismatch as exc:
            payload = rejection_payload(INPUT_MANIFEST_MISMATCH, str(exc))
            if args.stdout_json:
                print(canonical_json_text(payload), flush=True)
                return
            log.error("%s", exc)
            return

    schemes = ["fixed", "equal", "ic", "icir"] if args.scheme == "all" else [args.scheme]
    runner_results: list[dict[str, object]] = []
    for scheme in schemes:
        result = _run_factor_walkforward(
            nav_data,
            factor_names,
            train_months=args.train,
            test_months=args.test,
            top_k=args.top,
            scheme=scheme,
            cost_bps=args.cost_bps,
            personal_contract=personal_contract,
            input_manifest=current_input_manifest,
        )
        runner_results.append(result)
        if args.stream:
            for index, period in enumerate(result.get("periods") or [], start=1):
                print(
                    json.dumps(
                        {
                            "type": "wf_period",
                            "scheme": result.get("scheme"),
                            "period": index,
                            "test": period.get("test"),
                            "portfolio_return": period.get("portfolio_return"),
                            "benchmark_return": period.get("benchmark_return"),
                            "cumulative": result.get("cumulative", [])[index - 1]
                            if index <= len(result.get("cumulative", []))
                            else None,
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )

    first_result = runner_results[0] if runner_results else {}
    result_payload = {
        **research_contract_fields(
            input_manifest_sha256=str(current_input_manifest["manifest_sha256"]),
            return_basis=next(iter(basis_by_code.values()), DEFAULT_RETURN_BASIS),
            timing_contract=_factor_timing_contract(personal_contract),
        ),
        "config": {**base_config, "n_funds": len(nav_data), "n_factors": len(factor_names)},
        "nav_basis_by_code": basis_by_code,
        "return_basis_by_code": basis_by_code,
        "nav_contract": nav_contract,
        "nav_resolution_by_code": {
            str(code): dict(getattr(series, "attrs", {}).get("nav_resolution") or {})
            for code, series in sorted(nav_data.items(), key=lambda item: str(item[0]))
        },
        "nav_exclusion_reasons": {
            "nav_contract_rejected": nav_exclusions,
            "period_exclusions": {
                str(result.get("scheme")): result.get("exclusion_reasons") or {}
                for result in runner_results
            },
        },
        "periods": first_result.get("periods") or [],
        "period_ledger": first_result.get("period_ledger") or [],
        "portfolio_returns_by_scheme": {
            str(result.get("scheme")): result.get("portfolio_returns") or []
            for result in runner_results
        },
        "benchmark_returns": first_result.get("benchmark_returns") or [],
        "results": runner_results,
        "lots": [],
        "daily_ledger": [],
        "model_profile": "factor_walkforward_research",
        "status": BACKTEST_CREDIBILITY_BLOCKED,
    }
    if args.stdout_json:
        print(canonical_json_text(canonical_result_payload(result_payload)), flush=True)
        return

    run_id, run_dir = versioned_research_output_dir("factor_walkforward", root=OUT_DIR)
    run_dir.mkdir(parents=True, exist_ok=True)
    result_path = run_dir / "walkforward_results.json"
    canonical_payload = canonical_result_payload(result_payload)
    result_hash = write_canonical_json(result_path, canonical_payload)
    (run_dir / "config.json").write_text(
        json.dumps(base_config, ensure_ascii=False, sort_keys=True, indent=2),
        encoding="utf-8",
    )
    write_canonical_json(run_dir / "period_ledger.json", result_payload["period_ledger"])
    write_canonical_json(run_dir / "trades_orders.json", [])
    write_canonical_json(run_dir / "metrics.json", runner_results)
    write_canonical_json(run_dir / "lots.json", [])
    write_canonical_json(run_dir / "daily_ledger.json", [])
    for filename in ("stdout.log", "stderr.log", "run.log"):
        (run_dir / filename).write_text("research-only artifact\n", encoding="utf-8")
    artifact_manifest = _build_contract_artifact_manifest(
        run_dir=run_dir,
        result_payload=result_payload,
        config=base_config,
        input_manifest=current_input_manifest,
        nav_data=nav_data,
        basis_by_code=basis_by_code,
    )
    write_canonical_json(run_dir / "artifact_manifest.json", artifact_manifest)
    run_manifest = build_research_run_manifest(
        run_id=run_id,
        return_basis=DEFAULT_RETURN_BASIS,
        input_paths=manifest_input_paths,
        sidecar_paths=manifest_sidecar_paths,
        run_dir=run_dir,
        canonical_result_sha256=result_hash,
        exclusions=result_payload["nav_exclusion_reasons"],
    )
    run_manifest.update(
        {
            "input_manifest_sha256": current_input_manifest["manifest_sha256"],
            "input_manifest_file": "input_manifest.json",
            "artifact_manifest_file": "artifact_manifest.json",
            "calculation_status": CALCULATION_STATUS_RESEARCH_CONTRACT_VERIFIED,
            "config": dict(base_config),
            "factor_names": list(factor_names),
            "execution_policy": (
                personal_contract.execution_policy
                if personal_contract is not None
                else "last_real_nav_at_period_end"
            ),
        }
    )
    (run_dir / "walkforward_run_record.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "run_at": pd.Timestamp.now().isoformat(),
                "run_dir": str(run_dir),
                "result_path": str(result_path),
                "canonical_result_sha256": result_hash,
                "input_file_sha256": {
                    str(path): sha256_file(path)
                    for path in manifest_input_paths
                    if path.is_file()
                },
                "sidecar_sha256": {
                    str(path): sha256_file(path)
                    for path in manifest_sidecar_paths
                    if path.is_file()
                },
                "input_manifest_sha256": current_input_manifest["manifest_sha256"],
                "calculation_status": CALCULATION_STATUS_RESEARCH_CONTRACT_VERIFIED,
                "status": BACKTEST_CREDIBILITY_BLOCKED,
                "research_only": True,
                "production_allowed": False,
                "gate_unlock": False,
            },
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
        ),
        encoding="utf-8",
    )
    write_research_run_manifest(run_dir, run_manifest)
    write_input_manifest(run_dir / "input_manifest.json", current_input_manifest)
    compatibility_result = OUT_DIR / "walkforward_results.json"
    if not compatibility_result.exists():
        compatibility_result.write_text(result_path.read_text(encoding="utf-8"), encoding="utf-8")
    compatibility_record = OUT_DIR / "walkforward_run_record.json"
    if not compatibility_record.exists():
        compatibility_record.write_text(
            (run_dir / "walkforward_run_record.json").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    log.info("Saved: %s (%.1fs)", result_path, time.time() - t0)


if __name__ == "__main__":
    main()
