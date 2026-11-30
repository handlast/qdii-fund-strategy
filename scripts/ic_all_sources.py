"""五源因子 × 六库IC测试：用 panel/scipy/statsmodels/sklearn/vectorbt 分别算IC，对比差异。

用法：
    python scripts/ic_all_sources.py
    python scripts/ic_all_sources.py --min-nav 120 --forward 20
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import warnings
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.ic_engine import IC_METHODS, compute_panel_ic

from core.config import DATA_DIR
from core.factor_utils import (
    FACTOR_DIRECTION,
    NAV_DIR,
    compute_nav_factors,
    load_nav_data as _load_nav_data,
    load_universe,
)
from core.metrics import DEFAULT_RETURN_BASIS, NavBasisError, resolve_nav_basis
from core.backtest.fund_profile import (
    DOMESTIC_FUND,
    QDII_FUND,
    FundProfileRegistry,
    PROFILE_TABLE,
)
from scripts.custom_factors import CUSTOM_FACTORS, compute_custom_factors
from scripts._backtest_common import (
    build_research_run_manifest,
    versioned_research_output_dir,
    write_research_rejection_artifact,
    write_research_run_manifest,
)

# ── 路径 ─────────────────────────────────────────────────────────────────────

FACTOR_DAILY = DATA_DIR / "factor" / "daily"
IC_OUT_DIR = DATA_DIR / "factor" / "ic"

FACTOR_SOURCES: dict[str, Path] = {
    "policy": FACTOR_DAILY,
    "heat": FACTOR_DAILY / "report_heat",
    "momentum": FACTOR_DAILY / "report_momentum",
    "market": FACTOR_DAILY / "market",
}

SKIP_FIELDS = frozenset({"date", "top_sectors", "active_sectors"})

# 复用 core.factor_utils 的方向映射
NAV_FACTOR_DIRECTION: dict[str, int] = FACTOR_DIRECTION

CUSTOM_FACTOR_DIRECTION: dict[str, int] = {name: _dir for name, (_func, _dir) in CUSTOM_FACTORS.items()}

log = logging.getLogger("ic_all")
_GATE_SNAPSHOT = {
    "gate_status": "BACKTEST_CREDIBILITY_BLOCKED",
    "gate_unlock": False,
    "production_allowed": False,
}

ROUTE_ALL = "all"
ROUTE_CHOICES = (ROUTE_ALL, DOMESTIC_FUND, QDII_FUND)


def _finite_float(value: object) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if np.isfinite(parsed) else None


def _format_ic(value: object) -> str:
    parsed = _finite_float(value)
    return f"{parsed:+.4f}" if parsed is not None else "N/A"


def _resolve_research_nav(df: pd.DataFrame, code: str):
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
        purpose="return_metric",
        mode="research_only",
        source_metadata=source_metadata,
        gate_snapshot=dict(gate_snapshot),
        code=code,
    )
    # Real files carry a source path; fixtures intentionally do not.  Keep
    # fixture loading useful while making the real-data route fail closed on
    # missing source fields, checksum verification, or raw-archive inputs.
    if attrs.get("source_path"):
        from core.metrics import validate_real_nav_source_contract

        validate_real_nav_source_contract(
            {str(code): resolution.series},
            context=f"ic_all_sources:{code}",
        )
    return resolution


# ── IC方法（委托 core.ic_engine）──────────────────────────────────────────────

# IC_METHODS 已从 core.ic_engine 导入


# ── NAV因子计算（复用 core.factor_utils）──────────────────────────────────────
# compute_nav_factors 已从 core.factor_utils 导入
# compute_custom_factors 已从 scripts.custom_factors 导入


# ── 数据加载 ────────────────────────────────────────────────────────────────


def load_json_factors(source: str, path: Path) -> tuple[pd.DataFrame, int, int]:
    rows: list[dict[str, object]] = []
    loaded = 0
    skipped = 0
    for f in sorted(path.glob("*.json")):
        if f.name == "dynamic_pool.json":
            continue
        try:
            data = json.loads(f.read_text("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            skipped += 1
            continue
        dt = data.get("date", "")
        if not dt:
            skipped += 1
            continue
        row: dict[str, object] = {"date": dt}
        for k, v in data.items():
            if k in SKIP_FIELDS:
                continue
            if isinstance(v, (int, float)):
                row[f"{source}.{k}"] = v
        rows.append(row)
        loaded += 1
    if not rows:
        return pd.DataFrame(), loaded, skipped
    df = pd.DataFrame(rows).set_index("date")
    df.index = pd.to_datetime(df.index)
    return df, loaded, skipped


def load_nav_data(
    min_len: int = 60,
    *,
    return_basis: str = DEFAULT_RETURN_BASIS,
) -> dict[str, pd.DataFrame]:
    return _load_nav_data(min_len=min_len, return_basis=return_basis)


# ── IC计算核心 ───────────────────────────────────────────────────────────────


def compute_cross_section_ic_multi(
    factor_values: dict[str, float],
    nav_wide: pd.DataFrame,
    dt: pd.Timestamp,
    forward_days: int,
    min_obs: int = 30,
) -> dict[str, float] | None:
    """单截面，用5个库分别算IC。"""
    if dt not in nav_wide.index:
        # 对齐到最近的交易日
        pos = nav_wide.index.searchsorted(dt)
        if pos >= len(nav_wide):
            return None
        dt = nav_wide.index[pos]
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

    vals = np.array([factor_values[c] for c in common])
    rets = np.array([fwd[c] / cur[c] - 1 for c in common])

    # 边界检查
    if np.std(vals) < 1e-10 or np.std(rets) < 1e-10:
        return None

    results = {}
    for lib_name, ic_func in IC_METHODS.items():
        try:
            results[lib_name] = ic_func(vals, rets)
        except Exception:
            results[lib_name] = np.nan
    return results


def _build_result(
    name: str,
    direction: int,
    source: str,
    lib_ics: dict[str, list[float]],
    n_total: int | None = None,
    invalid_reason_counts: dict[str, int] | None = None,
) -> dict | None:
    """从各库IC序列构建统一结果dict。"""
    valid_libs = {
        lib: [value for value in ics if np.isfinite(value)]
        for lib, ics in lib_ics.items()
    }
    valid_libs = {lib: ics for lib, ics in valid_libs.items() if len(ics) >= 3}
    if not valid_libs:
        return None

    result: dict = {"factor": name, "direction": "+" if direction > 0 else "-", "source": source}
    for lib_name, ics in valid_libs.items():
        arr = np.array(ics)
        ic_std = float(np.std(arr, ddof=1)) if len(arr) > 1 else None
        icir = None if ic_std in (None, 0) else float(arr.mean() / ic_std)
        result[f"{lib_name}_ic"] = float(arr.mean())
        result[f"{lib_name}_ic_std"] = ic_std
        result[f"{lib_name}_icir"] = icir
        result[f"{lib_name}_icir_status"] = (
            "zero_variance_undefined" if ic_std == 0
            else "defined" if icir is not None
            else "undefined"
        )
        result[f"{lib_name}_pos_pct"] = float((arr > 0).mean())
    result["n_periods"] = min(len(ics) for ics in valid_libs.values())
    result["n_total"] = int(n_total if n_total is not None else result["n_periods"])
    result["n_valid"] = result["n_periods"]
    result["n_invalid"] = result["n_total"] - result["n_valid"]
    result["invalid_reason_counts"] = dict(invalid_reason_counts or {})
    result["metric_kind"] = "cross_section"
    return result


def _build_time_series_result(
    name: str,
    direction: int,
    source: str,
    factor_values: np.ndarray,
    return_values: np.ndarray,
) -> dict | None:
    """构建市场级时间序列相关结果；不伪造截面ICIR/正比例。"""
    if len(factor_values) < 5:
        return None
    if np.std(factor_values) < 1e-10 or np.std(return_values) < 1e-10:
        return None

    result: dict = {
        "factor": name,
        "direction": "+" if direction > 0 else "-",
        "source": source,
        "metric_kind": "time_series",
        "n_periods": len(factor_values),
    }
    for lib_name, ic_func in IC_METHODS.items():
        try:
            value = float(ic_func(factor_values, return_values)) * direction
        except Exception:
            continue
        if np.isfinite(value):
            result[f"{lib_name}_ic"] = value
    return result if len(result) > 5 else None


def _detect_source(name: str) -> str:
    if name.startswith("tsf_") or name.startswith("value__"):
        return "tsfresh"
    if "." in name:
        return name.split(".")[0]
    return "nav"


def _align_market_factor_with_forward_returns(
    factor_df: pd.DataFrame,
    daily_returns: pd.Series,
) -> pd.DataFrame:
    """Align month-end factor values at t with compounded returns from t+1."""
    if factor_df.empty or daily_returns.empty:
        return pd.DataFrame(columns=["factor", "forward_return"])
    monthly_factor = factor_df.iloc[:, 0].sort_index().resample("ME").last()
    monthly_forward_return = (
        (1.0 + daily_returns.sort_index()).resample("ME").prod().sub(1.0).shift(-1)
    )
    return pd.concat(
        [monthly_factor.rename("factor"), monthly_forward_return.rename("forward_return")],
        axis=1,
    ).dropna()


def run_factor_ic_multi(
    name: str,
    direction: int,
    panels: dict[pd.Timestamp, dict[str, float]],
    nav_wide: pd.DataFrame,
    forward_days: int = 20,
    min_obs: int = 30,
    min_periods: int = 12,
) -> dict | None:
    """因子IC分析，用统一 core.ic_engine 的日期感知实现。"""
    from core.ic_engine import compute_panel_ic_multi

    stats = compute_panel_ic_multi(
        panels,
        nav_wide,
        direction,
        forward_days,
        min_periods=min_periods,
        return_series=True,
        min_obs=min_obs,
    )
    valid = {
        method: entry for method, entry in stats.items()
        if entry and entry.get("n_valid", 0) >= min_periods
    }
    if not valid:
        return None
    result: dict[str, object] = {
        "factor": name,
        "direction": "+" if direction > 0 else "-",
        "source": _detect_source(name),
        "metric_kind": "cross_section",
        "n_total": max(int(entry.get("n_total", 0)) for entry in valid.values()),
        "n_valid": min(int(entry.get("n_valid", 0)) for entry in valid.values()),
    }
    result["n_invalid"] = int(result["n_total"]) - int(result["n_valid"])
    result["invalid_reason_counts"] = {
        method: entry.get("invalid_reason_counts", {}) for method, entry in valid.items()
    }
    for method, entry in valid.items():
        result[f"{method}_ic"] = entry.get("mean_ic")
        result[f"{method}_ic_std"] = entry.get("ic_std")
        result[f"{method}_icir"] = entry.get("icir")
        result[f"{method}_icir_status"] = entry.get("icir_status")
        result[f"{method}_pos_pct"] = entry.get("positive_pct")
        result["n_periods"] = entry.get("n_valid")
        if method == "spearman":
            result["chronology"] = entry.get("chronology", [])
            result["ic_observations"] = entry.get("ic_observations", [])
    return result


# ── 主函数 ───────────────────────────────────────────────────────────────────


def main() -> None:
    parser = argparse.ArgumentParser(description="五源因子 × 五库IC测试")
    parser.add_argument("--min-nav", type=int, default=252, help="最少NAV天数")
    parser.add_argument("--forward", type=int, default=20, help="前瞻天数")
    parser.add_argument("--min-funds", type=int, default=30, help="最少基金数")
    parser.add_argument("--min-obs", type=int, default=30,
                        help="每个日期截面的最少有效基金数")
    parser.add_argument("--min-periods", type=int, default=12,
                        help="因子至少需要的有效截面月份数；正式候选建议传24")
    parser.add_argument("--route", choices=ROUTE_CHOICES, default=ROUTE_ALL,
                        help="基金画像路由；国内/QDII只接受approved画像，all保留混合研究池")
    parser.add_argument("--profile-as-of", type=str, default=None,
                        help="画像解析日期（默认今天）")
    parser.add_argument("--profile-table", type=str, default=str(PROFILE_TABLE),
                        help="版本化基金画像CSV")
    parser.add_argument("--max-months", type=int, default=18, help="最多月截面数（从最近算起）")
    parser.add_argument("--max-funds", type=int, default=200, help="最多基金数（按历史长度排序取前N）")
    args = parser.parse_args()
    if args.min_obs < 1 or args.min_periods < 1:
        parser.error("--min-obs and --min-periods must be positive")

    profile_as_of = args.profile_as_of or pd.Timestamp.now().strftime("%Y-%m-%d")
    profile_registry = FundProfileRegistry.from_csv(args.profile_table)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    # ── 1. 加载NAV数据 ──
    log.info("加载NAV数据...")
    nav_data = load_nav_data(args.min_nav)
    profile_exclusions: dict[str, str] = {}
    if args.route != ROUTE_ALL:
        approved_codes: list[str] = []
        for code in nav_data:
            resolution = profile_registry.resolve(code, profile_as_of)
            if resolution.status == "approved" and resolution.profile and resolution.profile.route == args.route:
                approved_codes.append(code)
            else:
                profile_exclusions[str(code)] = ",".join(resolution.reason_codes) or resolution.status
        nav_data = {code: nav_data[code] for code in approved_codes}
        log.info("画像路由=%s, approved基金=%d, 排除=%d, as_of=%s",
                 args.route, len(nav_data), len(profile_exclusions), profile_as_of)
        if not nav_data:
            run_id, run_dir = versioned_research_output_dir("ic_all_sources", root=IC_OUT_DIR)
            result_path = IC_OUT_DIR / f"{run_id}.json"
            result_path.parent.mkdir(parents=True, exist_ok=True)
            result_path.write_text(json.dumps({
                "run_id": run_id,
                "test_date": pd.Timestamp.now().strftime("%Y-%m-%d"),
                "route": args.route,
                "profile_as_of": profile_as_of,
                "profile_table": str(args.profile_table),
                "profile_status": "no_approved_profiles",
                "profile_exclusion_counts": {
                    str(reason): int(count)
                    for reason, count in pd.Series(profile_exclusions).value_counts().items()
                },
                "min_cross_section_obs": args.min_obs,
                "min_valid_periods": args.min_periods,
                "funds_tested": 0,
                "factors_tested": 0,
                "results": {},
                "gate_snapshot": dict(_GATE_SNAPSHOT),
                "research_only": True,
                "production_allowed": False,
                "gate_unlock": False,
                "status": "BACKTEST_CREDIBILITY_BLOCKED",
                "calculation_status": "profile_route_rejected",
                "profile_route_rejected": True,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            write_research_run_manifest(
                run_dir,
                build_research_run_manifest(
                    run_id=run_id,
                    return_basis=DEFAULT_RETURN_BASIS,
                    input_paths=[],
                    sidecar_paths=[],
                    exclusions={"profile_route_rejected": profile_exclusions},
                ),
            )
            log.warning("没有可用approved画像，拒绝计算路由IC: %s", args.route)
            return
    # 按历史长度排序，取前max_funds只
    if len(nav_data) > args.max_funds:
        sorted_codes = sorted(nav_data.keys(), key=lambda c: len(nav_data[c]), reverse=True)
        nav_data = {c: nav_data[c] for c in sorted_codes[:args.max_funds]}
    input_paths = [
        Path(str(frame.attrs["source_path"]))
        for frame in nav_data.values()
        if frame.attrs.get("source_path")
    ]
    nav_exclusions: dict[str, str] = {}
    log.info("  有效基金: %d", len(nav_data))
    if len(nav_data) < args.min_funds:
        log.error("基金数不足 (%d < %d)，退出", len(nav_data), args.min_funds)
        reason = f"fewer_than_{args.min_funds}_loaded_nav_series:{len(nav_data)}"
        nav_exclusions["__calculation__"] = reason
        write_research_rejection_artifact(
            IC_OUT_DIR,
            "ic_all_sources",
            return_basis=DEFAULT_RETURN_BASIS,
            input_paths=input_paths,
            sidecar_paths=[path.with_suffix(".metadata.json") for path in input_paths],
            exclusions={
                "nav_contract_rejected": nav_exclusions,
                "calculation_rejected": reason,
            },
            payload={
                "forward_days": args.forward,
                "min_nav": args.min_nav,
                "funds_tested": len(nav_data),
                "nav_exclusion_reasons": {
                    "nav_contract_rejected": nav_exclusions,
                    "calculation_rejected": reason,
                },
                "results": {},
            },
        )
        return

    resolved_nav: dict[str, pd.Series] = {}
    basis_by_code: dict[str, str] = {}
    nav_resolution_by_code: dict[str, dict[str, object]] = {}
    for code, df in nav_data.items():
        try:
            resolution = _resolve_research_nav(df, code)
        except (NavBasisError, ValueError, TypeError) as exc:
            nav_exclusions[code] = str(exc)
            continue
        resolved_nav[code] = resolution.series
        basis_by_code[code] = str(resolution.metadata["return_basis"])
        nav_resolution_by_code[code] = resolution.to_metadata()
    if len(set(basis_by_code.values())) > 1:
        log.error("拒绝混合 NAV basis 的 IC 汇总: %s", sorted(set(basis_by_code.values())))
        reason = f"mixed_nav_basis:{sorted(set(basis_by_code.values()))}"
        nav_exclusions["__aggregation__"] = reason
        write_research_rejection_artifact(
            IC_OUT_DIR,
            "ic_all_sources",
            return_basis=DEFAULT_RETURN_BASIS,
            input_paths=input_paths,
            sidecar_paths=[path.with_suffix(".metadata.json") for path in input_paths],
            exclusions={"nav_contract_rejected": nav_exclusions},
            payload={
                "forward_days": args.forward,
                "min_nav": args.min_nav,
                "funds_tested": len(resolved_nav),
                "nav_basis_by_code": basis_by_code,
                "nav_resolution_by_code": nav_resolution_by_code,
                "nav_exclusion_reasons": {"nav_contract_rejected": nav_exclusions},
                "results": {},
            },
        )
        return
    nav_data = {code: nav_data[code] for code in resolved_nav}
    if len(nav_data) < args.min_funds:
        log.error("NAV resolver 后基金数不足 (%d < %d)，退出", len(nav_data), args.min_funds)
        reason = f"fewer_than_{args.min_funds}_accepted_nav_series:{len(nav_data)}"
        nav_exclusions["__calculation__"] = reason
        write_research_rejection_artifact(
            IC_OUT_DIR,
            "ic_all_sources",
            return_basis=DEFAULT_RETURN_BASIS,
            input_paths=input_paths,
            sidecar_paths=[path.with_suffix(".metadata.json") for path in input_paths],
            exclusions={
                "nav_contract_rejected": nav_exclusions,
                "calculation_rejected": reason,
            },
            payload={
                "forward_days": args.forward,
                "min_nav": args.min_nav,
                "funds_tested": len(nav_data),
                "nav_basis_by_code": basis_by_code,
                "nav_resolution_by_code": nav_resolution_by_code,
                "nav_exclusion_reasons": {
                    "nav_contract_rejected": nav_exclusions,
                    "calculation_rejected": reason,
                },
                "results": {},
            },
        )
        return
    nav_wide = pd.DataFrame(resolved_nav).sort_index()
    nav_wide.attrs["nav_basis_by_code"] = basis_by_code
    nav_wide.attrs["nav_resolution_by_code"] = nav_resolution_by_code
    nav_wide.attrs["nav_exclusion_reasons"] = nav_exclusions
    nav_wide.attrs["gate_snapshot"] = dict(_GATE_SNAPSHOT)

    dates = nav_wide.index
    monthly = dates.to_period("M").unique()
    monthly_dates: list[pd.Timestamp] = []
    for period in monthly:
        mask = dates.to_period("M") == period
        if mask.any():
            monthly_dates.append(dates[mask][-1])
    start = nav_wide.index[min(args.min_nav, len(nav_wide) - 1)]
    monthly_dates = [d for d in monthly_dates if d >= start]
    # 只取最近max_months个月
    if len(monthly_dates) > args.max_months:
        monthly_dates = monthly_dates[-args.max_months:]
    log.info("  日期范围: %s ~ %s, 月截面: %d", nav_wide.index[0].date(), nav_wide.index[-1].date(), len(monthly_dates))

    # ── 2. 加载JSON因子 ──
    all_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {}
    direction_map: dict[str, int] = {}
    try:
        from core.factor_registry import get_registry
        registry = get_registry()
    except Exception:
        registry = {}

    market_factor_dfs: dict[str, pd.DataFrame] = {}  # 市场级因子单独存
    for source, path in FACTOR_SOURCES.items():
        if not path.exists():
            log.warning("  %s 目录不存在，跳过", source)
            continue
        df, loaded, skipped = load_json_factors(source, path)
        if df.empty:
            log.warning("  %s: 无有效数据", source)
            continue
        # 市场级因子：用时间序列IC（因子值 vs 截面平均收益）
        for col in df.columns:
            market_factor_dfs[col] = df[[col]].dropna()
            fdef = registry.get(col)
            direction_map[col] = int(fdef.direction) if fdef is not None else 1
        log.info("  %s: %d 个因子, %d 天, 跳过 %d", source, len(df.columns), loaded, skipped)

    # tsfresh_features.csv 是全历史静态截面，缺少 as-of 快照，禁止回填历史月份。
    log.info("跳过 tsfresh 历史面板：缺少按月 as-of 特征快照")

    # ── 3. 计算NAV因子 + Custom因子面板（每月重算）──
    log.info("计算NAV因子 (21个) + Custom因子 (8个)...")
    nav_factor_names = list(NAV_FACTOR_DIRECTION.keys())
    custom_factor_names = list(CUSTOM_FACTOR_DIRECTION.keys())
    all_factor_names = nav_factor_names + custom_factor_names
    nav_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {f: {} for f in nav_factor_names}
    custom_panels: dict[str, dict[pd.Timestamp, dict[str, float]]] = {f: {} for f in custom_factor_names}
    skip_count = 0
    for di, dt in enumerate(monthly_dates):
        for code, df in nav_data.items():
            series = resolved_nav[code]
            visible = series[series.index <= dt]
            if len(visible) < 60:
                skip_count += 1
                continue
            nav_arr = visible.to_numpy(dtype=float)
            factors = compute_nav_factors(nav_arr)
            for fname, val in factors.items():
                if fname in nav_panels:
                    nav_panels[fname].setdefault(dt, {})[code] = val
            try:
                sub_df = df[pd.to_datetime(df["date"]).dt.normalize() <= dt].copy()
                sub_df["date"] = pd.to_datetime(sub_df["date"]).dt.normalize()
                sub_df["nav"] = sub_df["date"].map(series)
                sub_df = sub_df.dropna(subset=["nav"])
                cfactors = compute_custom_factors(sub_df, dt)
                for fname, val in cfactors.items():
                    if fname in custom_panels:
                        custom_panels[fname].setdefault(dt, {})[code] = val
            except Exception:
                pass
        if (di + 1) % 6 == 0:
            log.info("  %d/%d 月截面完成", di + 1, len(monthly_dates))
    all_panels.update(nav_panels)
    direction_map.update(NAV_FACTOR_DIRECTION)
    all_panels.update(custom_panels)
    direction_map.update(CUSTOM_FACTOR_DIRECTION)
    log.info("  NAV: %d 个, Custom: %d 个, 跳过 %d 次", len(nav_factor_names), len(custom_factor_names), skip_count)

    # ── 5. 跑IC ──
    log.info("计算IC (forward=%dd, 5个库)...", args.forward)
    results: list[dict] = []
    for fname, panels in all_panels.items():
        direction = direction_map.get(fname, 1)
        r = run_factor_ic_multi(
            fname, direction, panels, nav_wide, args.forward,
            min_obs=args.min_obs, min_periods=args.min_periods,
        )
        if r:
            results.append(r)

    # ── 5b. 市场级因子时间序列IC ──
    log.info("计算市场级因子时间序列IC (%d 个)...", len(market_factor_dfs))
    daily_returns = pd.DataFrame(
        {code: series.pct_change(fill_method=None) for code, series in resolved_nav.items()}
    )
    daily_avg_ret = daily_returns.mean(axis=1, skipna=True).dropna()
    for fname, fdf in market_factor_dfs.items():
        aligned = _align_market_factor_with_forward_returns(fdf, daily_avg_ret)
        if len(aligned) < 5:
            continue
        fv = aligned["factor"].to_numpy()
        rv = aligned["forward_return"].to_numpy()
        if np.std(fv) < 1e-10 or np.std(rv) < 1e-10:
            continue
        result = _build_time_series_result(
            fname, direction_map.get(fname, 1), fname.split(".")[0], fv, rv,
        )
        if result:
            results.append(result)

    # ── 5c. 面板Spearman IC（逐因子，跨截面汇总）──
    log.info("计算面板Spearman IC...")
    for r in results:
        if r.get("metric_kind") == "time_series":
            continue
        fname = r["factor"]
        panels = all_panels.get(fname, {})
        direction = direction_map.get(fname, 1)
        panel_result = compute_panel_ic(
            panels, nav_wide, direction, args.forward,
            min_periods=args.min_periods, min_obs=args.min_obs,
        )
        if panel_result:
            panel_ic = _finite_float(panel_result.get("mean_ic"))
            if panel_ic is not None:
                r["panel_ic"] = panel_ic
            r["panel_ic_metadata"] = {
                key: panel_result.get(key)
                for key in (
                    "n_total", "n_valid", "n_invalid", "invalid_reason_counts",
                    "ic_std", "icir", "icir_status", "chronology",
                )
            }

    results.sort(
        key=lambda x: (
            _finite_float(x.get("spearman_ic")) is not None,
            _finite_float(x.get("spearman_ic")) or 0.0,
        ),
        reverse=True,
    )

    def _all_ics(r: dict) -> list[float]:
        values = []
        for lib in IC_METHODS:
            value = _finite_float(r.get(f"{lib}_ic"))
            if value is not None:
                values.append(value)
        return values

    def _spread(r: dict) -> float | None:
        ics = _all_ics(r)
        return max(ics) - min(ics) if len(ics) >= 2 else None

    def _sigma(r: dict) -> float | None:
        ics = _all_ics(r)
        return float(np.std(ics)) if len(ics) >= 2 else None

    # ── 6. 输出 ──
    lib_names = list(IC_METHODS.keys())
    print(f"\n{'='*140}")
    print(f"  五源因子 × 五库IC -- fwd={args.forward}d -- {len(results)} factors -- {len(monthly_dates)} months")
    print(f"{'='*140}")

    header = f"  {'Factor':<50s} {'Src':>8s} "
    for lib in lib_names:
        header += f"{lib:>8s} "
    header += f"{'spread':>8s} {'ICIR':>7s} {'>0':>5s} {'N':>4s}"
    print(f"\n{header}")
    print(f"  {'-'*140}")

    for r in results[:30]:
        icir = _format_ic(r.get("spearman_icir"))
        pos_value = _finite_float(r.get("spearman_pos_pct"))
        pos = f"{pos_value:.0%}" if pos_value is not None else "N/A"
        line = f"  {r['factor']:<50s} {r.get('source','?'):>8s} "
        for lib in lib_names:
            line += f"{_format_ic(r.get(f'{lib}_ic')):>8s} "
        if r.get("metric_kind") == "time_series":
            line += f"{_format_ic(_spread(r)):>8s} {'N/A':>7s} {'N/A':>5s} {r.get('n_periods', 0):>4d}"
        else:
            line += f"{_format_ic(_spread(r)):>8s} {icir:>7s} {pos:>5s} {r.get('n_periods', 0):>4d}"
        print(line)

    # 按来源汇总
    print(f"\n{'='*140}")
    print(f"  按来源汇总 (Spearman IC)")
    print(f"{'='*140}")
    by_source: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        by_source[r.get("source", "?")].append(r)

    print(f"\n  {'来源':<12s} {'因子数':>6s} {'均IC':>8s} {'中位IC':>8s} {'|IC|>0.02':>10s} {'|IC|>0.03':>10s} {'均ICIR':>8s}")
    print(f"  {'-'*70}")
    for src in ["policy", "heat", "momentum", "market", "nav", "tsfresh"]:
        items = by_source.get(src, [])
        if not items:
            continue
        ics = np.array([value for r in items if (value := _finite_float(r.get("spearman_ic"))) is not None])
        icirs = np.array([value for r in items if (value := _finite_float(r.get("spearman_icir"))) is not None])
        if len(ics) == 0:
            continue
        icir_text = f"{icirs.mean():>+8.2f}" if len(icirs) else f"{'N/A':>8s}"
        print(f"  {src:<12s} {len(ics):>6d} {ics.mean():>+8.4f} {np.median(ics):>+8.4f} "
              f"{np.sum(np.abs(ics) > 0.02):>10d} {np.sum(np.abs(ics) > 0.03):>10d} {icir_text}")

    # 库间一致性最高 (|IC|>0.02)
    print(f"\n{'='*140}")
    print(f"  库间一致性最高 (σ_libs最小, |IC|>0.02)")
    print(f"{'='*140}")
    consistent = [
        r for r in results
        if (value := _finite_float(r.get("spearman_ic"))) is not None and abs(value) > 0.02
    ]
    consistent.sort(key=lambda r: _sigma(r) if _sigma(r) is not None else float("inf"))
    for r in consistent[:10]:
        print(f"  {r['factor']:<50s} IC={_format_ic(r.get('spearman_ic'))} "
              f"ICIR={_format_ic(r.get('spearman_icir'))} "
              f"spread={_format_ic(_spread(r))} σ={_format_ic(_sigma(r))}")

    # 库间差异最大 (一致性最差)
    print(f"\n{'='*140}")
    print(f"  库间差异最大 (一致性最差)")
    print(f"{'='*140}")
    by_spread_sorted = sorted(
        results,
        key=lambda r: _spread(r) if _spread(r) is not None else float("-inf"),
        reverse=True,
    )[:10]
    for r in by_spread_sorted:
        print(f"  {r['factor']:<50s} spread={_format_ic(_spread(r))} σ={_format_ic(_sigma(r))}")
        for lib in lib_names:
            val = _finite_float(r.get(f"{lib}_ic"))
            if val is not None:
                print(f"    {lib:<12s} IC={val:+.4f}")
        print()

    # Top 10
    print(f"{'='*140}")
    print(f"  Top 10 因子 (Spearman IC)")
    print(f"{'='*140}")
    for i, r in enumerate(results[:10], 1):
        ic = _format_ic(r.get("spearman_ic"))
        icir = _format_ic(r.get("spearman_icir"))
        pos_value = _finite_float(r.get("spearman_pos_pct"))
        pos = f"{pos_value:.0%}" if pos_value is not None else "N/A"
        n = r.get("n_periods", 0)
        warn = " [!N<20]" if n < 20 else ""
        print(f"  {i:>2d}. {r['factor']:<50s} IC={ic} ICIR={icir} >0={pos} N={n}{warn}")

    # ── 7. 保存 ──
    IC_OUT_DIR.mkdir(parents=True, exist_ok=True)
    today = pd.Timestamp.now().strftime("%Y-%m-%d")
    run_id, run_dir = versioned_research_output_dir(
        "ic_all_sources",
        root=IC_OUT_DIR,
    )
    out_file = IC_OUT_DIR / f"{run_id}.json"
    out_data = {
        "run_id": run_id,
        "test_date": today,
        "forward_days": args.forward,
        "min_cross_section_obs": args.min_obs,
        "min_valid_periods": args.min_periods,
        "route": args.route,
        "profile_as_of": profile_as_of,
        "profile_table": str(args.profile_table),
        "min_nav": args.min_nav,
        "funds_tested": len(nav_data),
        "nav_basis_by_code": basis_by_code,
        "nav_resolution_by_code": nav_resolution_by_code,
        "nav_exclusion_reasons": nav_exclusions,
        "gate_snapshot": dict(_GATE_SNAPSHOT),
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
        "status": "BACKTEST_CREDIBILITY_BLOCKED",
        "factors_tested": len(results),
        "libs_used": lib_names,
        "results": {r["factor"]: {k: v for k, v in r.items() if k != "factor"} for r in results},
    }
    write_research_run_manifest(
        run_dir,
        build_research_run_manifest(
            run_id=run_id,
            return_basis=DEFAULT_RETURN_BASIS,
            input_paths=input_paths,
            sidecar_paths=[path.with_suffix(".metadata.json") for path in input_paths],
            exclusions=nav_exclusions,
        ),
    )
    out_file.write_text(json.dumps(out_data, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("结果保存: %s", out_file)


if __name__ == "__main__":
    main()
