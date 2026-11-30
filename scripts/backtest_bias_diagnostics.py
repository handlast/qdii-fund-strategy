"""Build reproducible, research-only diagnostics for a frozen bridge replay.

This module never fetches data and never writes to the repository's data or
results directories.  It consumes the immutable temporary round produced by
the research bridge and measures internal sensitivities; it cannot estimate
the error versus a true realized account return.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.backtest.canonical import canonical_json_sha256


TMP_ROOT = Path("D:/tmp").resolve()
SELF_HASH_FIELD = "diagnostic_hash"
STRATEGY_ORDER = (
    "factor_t",
    "momentum_120d_t",
    "hold",
    "cash",
    "exposure_matched_cash_hold",
)
COST_ORDER = ("zero", "base", "stress")
BASELINE_PAIRS = (
    ("factor_t", "momentum_120d_t"),
    ("factor_t", "hold"),
    ("momentum_120d_t", "hold"),
)
COST_PAIRS = (("base", "zero"), ("stress", "zero"), ("stress", "base"))
RETURN_METRICS = (
    "total_return",
    "annualized_return",
    "alpha_vs_hold",
    "exposure_matched_alpha",
)
OPERATIONAL_METRICS = (
    "trade_count",
    "turnover",
    "mean_exposure",
    "total_cost",
)


def _read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _without(value: Mapping[str, Any], field: str) -> dict[str, Any]:
    return {key: item for key, item in value.items() if key != field}


def _finite(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _metric_value(row: Mapping[str, Any], field: str) -> object:
    if field in row:
        return row[field]
    metrics = row.get("metrics")
    return metrics.get(field) if isinstance(metrics, Mapping) else None


def _numbers(rows: Iterable[Mapping[str, Any]], field: str) -> list[float]:
    values = [_finite(_metric_value(row, field)) for row in rows]
    return [value for value in values if value is not None]


def _quantile(values: Sequence[float], probability: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return float(ordered[lower])
    weight = position - lower
    return float(ordered[lower] + (ordered[upper] - ordered[lower]) * weight)


def distribution(values: Sequence[float]) -> dict[str, float | int]:
    """Return deterministic descriptive statistics for one numeric sample."""

    if not values:
        return {
            "count": 0,
            "mean": 0.0,
            "median": 0.0,
            "std": 0.0,
            "min": 0.0,
            "p05": 0.0,
            "p25": 0.0,
            "p75": 0.0,
            "p95": 0.0,
            "max": 0.0,
            "positive_ratio": 0.0,
            "zero_ratio": 0.0,
            "negative_ratio": 0.0,
        }
    mean = float(statistics.fmean(values))
    return {
        "count": len(values),
        "mean": mean,
        "median": float(statistics.median(values)),
        "std": float(statistics.pstdev(values)) if len(values) > 1 else 0.0,
        "min": float(min(values)),
        "p05": _quantile(values, 0.05),
        "p25": _quantile(values, 0.25),
        "p75": _quantile(values, 0.75),
        "p95": _quantile(values, 0.95),
        "max": float(max(values)),
        "positive_ratio": sum(value > 0 for value in values) / len(values),
        "zero_ratio": sum(abs(value) <= 1e-12 for value in values) / len(values),
        "negative_ratio": sum(value < 0 for value in values) / len(values),
    }


def _scope(row: Mapping[str, Any]) -> str:
    return "holdout" if bool(row.get("holdout")) else "oos"


def _row_key(row: Mapping[str, Any]) -> tuple[str, str, str]:
    return (str(row["code"]), str(row["fold_id"]), _scope(row))


def _group_key(row: Mapping[str, Any]) -> tuple[str, str, str]:
    return (str(row["strategy"]), str(row["cost_scenario"]), _scope(row))


def _operational_summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for field in OPERATIONAL_METRICS:
        values = _numbers(rows, field)
        result[field] = {
            "sum": float(sum(values)),
            "mean": float(statistics.fmean(values)) if values else 0.0,
            "median": float(statistics.median(values)) if values else 0.0,
            "p95": _quantile(values, 0.95),
            "max": float(max(values)) if values else 0.0,
        }
    return result


def _group_summary(
    rows: Sequence[Mapping[str, Any]],
    *,
    strategy: str,
    cost_scenario: str,
    scope: str,
) -> dict[str, Any]:
    codes = sorted({str(row["code"]) for row in rows})
    folds = sorted({str(row["fold_id"]) for row in rows})
    return {
        "strategy": strategy,
        "cost_scenario": cost_scenario,
        "scope": scope,
        "row_count": len(rows),
        "fund_count": len(codes),
        "fold_count": len(folds),
        "funds": codes,
        "folds": folds,
        "return_distributions": {
            field: distribution(_numbers(rows, field)) for field in RETURN_METRICS
        },
        "operational": _operational_summary(rows),
    }


def _compound(values: Sequence[float]) -> float:
    wealth = 1.0
    for value in values:
        if value <= -1.0:
            return -1.0
        wealth *= 1.0 + value
    return wealth - 1.0


def _per_fund_compounded(
    rows: Sequence[Mapping[str, Any]],
    *,
    strategy: str,
    cost_scenario: str,
) -> list[dict[str, Any]]:
    by_code: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        by_code[str(row["code"])].append(row)
    output: list[dict[str, Any]] = []
    for code in sorted(by_code):
        items = sorted(by_code[code], key=lambda row: str(row["fold_id"]))
        returns = [_finite(_metric_value(row, "total_return")) for row in items]
        valid_returns = [value for value in returns if value is not None]
        annualized = _numbers(items, "annualized_return")
        output.append(
            {
                "code": code,
                "strategy": strategy,
                "cost_scenario": cost_scenario,
                "n_windows": len(items),
                "total_days": int(sum(int(row.get("metrics", {}).get("n_days", 0)) for row in items)),
                "compounded_return": _compound(valid_returns),
                "mean_window_return": float(statistics.fmean(valid_returns)) if valid_returns else 0.0,
                "last_window_return": valid_returns[-1] if valid_returns else 0.0,
                "mean_window_annualized_return": float(statistics.fmean(annualized)) if annualized else 0.0,
            }
        )
    return output


def _delta_distribution(
    left_rows: Sequence[Mapping[str, Any]],
    right_rows: Sequence[Mapping[str, Any]],
    fields: Sequence[str],
) -> dict[str, Any]:
    right_by_key = {_row_key(row): row for row in right_rows}
    deltas: dict[str, list[float]] = {field: [] for field in fields}
    matched = 0
    for left in left_rows:
        right = right_by_key.get(_row_key(left))
        if right is None:
            continue
        matched += 1
        for field in fields:
            left_value = _finite(_metric_value(left, field))
            right_value = _finite(_metric_value(right, field))
            if left_value is not None and right_value is not None:
                deltas[field].append(left_value - right_value)
    return {
        "matched_rows": matched,
        "delta_definition": "left minus right, paired by code/fold/scope",
        "distributions": {field: distribution(values) for field, values in deltas.items()},
    }


def _validate_and_index(
    result: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], dict[tuple[str, str, str], list[dict[str, Any]]]]:
    comparisons = result.get("comparisons")
    if not isinstance(comparisons, list) or not comparisons:
        raise ValueError("bridge result contains no comparisons")
    rows: list[dict[str, Any]] = []
    index: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    seen_keys: set[tuple[str, str, str, str, str, bool]] = set()
    for raw in comparisons:
        if not isinstance(raw, dict):
            raise ValueError("comparison row is not an object")
        required = {"code", "cost_scenario", "fold_id", "holdout", "metrics", "strategy"}
        missing = required.difference(raw)
        if missing:
            raise ValueError(f"comparison row missing fields: {sorted(missing)}")
        if not isinstance(raw["metrics"], dict):
            raise ValueError("comparison metrics must be an object")
        key = (
            str(raw["strategy"]),
            str(raw["cost_scenario"]),
            str(raw["code"]),
            str(raw["fold_id"]),
            _scope(raw),
            bool(raw["holdout"]),
        )
        if key in seen_keys:
            raise ValueError(f"duplicate comparison row: {key}")
        seen_keys.add(key)
        row = dict(raw)
        rows.append(row)
        index[_group_key(row)].append(row)
    return rows, index


def _artifact_integrity(
    round_root: Path,
    manifest: Mapping[str, Any],
    result: Mapping[str, Any],
    cohort: Mapping[str, Any],
    snapshot: Mapping[str, Any],
) -> dict[str, Any]:
    manifest_path = round_root / "bridge" / "manifest.json"
    result_path = round_root / "bridge" / "result.json"
    cohort_path = round_root / "cohort.json"
    snapshot_path = round_root / "snapshot_manifest.json"

    manifest_canonical = canonical_json_sha256(_without(manifest, "manifest_sha256"))
    result_canonical = canonical_json_sha256(_without(result, "canonical_result_hash"))
    snapshot_canonical = canonical_json_sha256(
        {
            key: value
            for key, value in snapshot.items()
            if key not in {"manifest_sha256", "generated_at_utc"}
        }
    )
    source_records: list[dict[str, Any]] = []
    all_inputs_verified = True
    snapshot_inputs = snapshot.get("inputs")
    if not isinstance(snapshot_inputs, list):
        raise ValueError("snapshot manifest inputs are missing")
    for item in sorted(snapshot_inputs, key=lambda value: str(value.get("fund_code"))):
        code = str(item["fund_code"])
        csv_path = round_root / str(item["csv_path"])
        sidecar_path = round_root / str(item["sidecar_path"])
        actual = _file_sha256(csv_path)
        expected = str(item.get("csv_sha256") or "")
        verified = bool(csv_path.is_file() and sidecar_path.is_file() and actual == expected)
        all_inputs_verified = all_inputs_verified and verified
        source_records.append(
            {
                "code": code,
                "csv_sha256": actual,
                "expected_csv_sha256": expected,
                "sidecar_present": sidecar_path.is_file(),
                "verified": verified,
            }
        )
    return {
        "bridge_manifest": {
            "path": str(manifest_path),
            "file_sha256": _file_sha256(manifest_path),
            "stored_canonical_sha256": manifest.get("manifest_sha256"),
            "replayed_canonical_sha256": manifest_canonical,
            "canonical_hash_verified": manifest.get("manifest_sha256") == manifest_canonical,
        },
        "bridge_result": {
            "path": str(result_path),
            "file_sha256": _file_sha256(result_path),
            "stored_canonical_sha256": result.get("canonical_result_hash"),
            "replayed_canonical_sha256": result_canonical,
            "canonical_hash_verified": result.get("canonical_result_hash") == result_canonical,
        },
        "cohort": {
            "path": str(cohort_path),
            "file_sha256": _file_sha256(cohort_path),
            "stored_result_hash": cohort.get("result_hash"),
        },
        "snapshot_manifest": {
            "path": str(snapshot_path),
            "file_sha256": _file_sha256(snapshot_path),
            "stored_canonical_sha256": snapshot.get("manifest_sha256"),
            "replayed_canonical_sha256": snapshot_canonical,
            "canonical_hash_excluded_fields": ["generated_at_utc", "manifest_sha256"],
            "canonical_hash_verified": snapshot.get("manifest_sha256") == snapshot_canonical,
        },
        "input_csv_count": len(source_records),
        "all_input_csv_and_sidecar_hashes_verified": all_inputs_verified,
        "inputs": source_records,
    }


def _comparison_diagnostics(
    index: Mapping[tuple[str, str, str], Sequence[Mapping[str, Any]]],
    *,
    scope: str,
    cost_scenario: str,
) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for left_strategy, right_strategy in BASELINE_PAIRS:
        left = index.get((left_strategy, cost_scenario, scope), ())
        right = index.get((right_strategy, cost_scenario, scope), ())
        output.append(
            {
                "comparison": f"{left_strategy}_vs_{right_strategy}",
                "left_strategy": left_strategy,
                "right_strategy": right_strategy,
                "scope": scope,
                "cost_scenario": cost_scenario,
                **_delta_distribution(
                    left,
                    right,
                    (*RETURN_METRICS, *OPERATIONAL_METRICS),
                ),
            }
        )
    return output


def _cost_diagnostics(
    index: Mapping[tuple[str, str, str], Sequence[Mapping[str, Any]]],
    *,
    scope: str,
) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for strategy in STRATEGY_ORDER:
        for left_cost, right_cost in COST_PAIRS:
            left = index.get((strategy, left_cost, scope), ())
            right = index.get((strategy, right_cost, scope), ())
            output.append(
                {
                    "strategy": strategy,
                    "scope": scope,
                    "left_cost_scenario": left_cost,
                    "right_cost_scenario": right_cost,
                    **_delta_distribution(
                        left,
                        right,
                        (*RETURN_METRICS, *OPERATIONAL_METRICS),
                    ),
                }
            )
    return output


def _regime_gap(
    index: Mapping[tuple[str, str, str], Sequence[Mapping[str, Any]]],
    compounded: Mapping[tuple[str, str], Sequence[Mapping[str, Any]]],
) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for strategy in STRATEGY_ORDER:
        for cost_scenario in COST_ORDER:
            oos = index.get((strategy, cost_scenario, "oos"), ())
            holdout = index.get((strategy, cost_scenario, "holdout"), ())
            oos_annualized = _numbers(oos, "annualized_return")
            holdout_annualized = _numbers(holdout, "annualized_return")
            by_code = {
                str(row["code"]): row for row in compounded[(strategy, cost_scenario)]
            }
            per_fund_gaps: list[float] = []
            for row in holdout:
                oos_row = by_code.get(str(row["code"]))
                holdout_return = _finite(_metric_value(row, "total_return"))
                if oos_row is not None and holdout_return is not None:
                    per_fund_gaps.append(holdout_return - float(oos_row["compounded_return"]))
            output.append(
                {
                    "strategy": strategy,
                    "cost_scenario": cost_scenario,
                    "oos_window_count": len(oos),
                    "holdout_window_count": len(holdout),
                    "oos_total_return": distribution(_numbers(oos, "total_return")),
                    "holdout_total_return": distribution(_numbers(holdout, "total_return")),
                    "oos_annualized_return": distribution(oos_annualized),
                    "holdout_annualized_return": distribution(holdout_annualized),
                    "annualized_mean_gap_holdout_minus_oos": (
                        (statistics.fmean(holdout_annualized) - statistics.fmean(oos_annualized))
                        if holdout_annualized and oos_annualized
                        else 0.0
                    ),
                    "total_return_mean_gap_holdout_minus_oos": (
                        (statistics.fmean(_numbers(holdout, "total_return")) - statistics.fmean(_numbers(oos, "total_return")))
                        if oos and holdout
                        else 0.0
                    ),
                    "per_fund_holdout_minus_oos_compounded": distribution(per_fund_gaps),
                    "per_fund_gap_horizon_note": "holdout 单窗口与全 OOS 折叠复合的期限不同，仅作压力/制度变化诊断",
                }
            )
    return output


def build_diagnostic_payload(
    *,
    round_root: Path,
    manifest: Mapping[str, Any],
    result: Mapping[str, Any],
    cohort: Mapping[str, Any],
    snapshot: Mapping[str, Any],
) -> dict[str, Any]:
    rows, index = _validate_and_index(result)
    codes = sorted(str(code) for code in manifest.get("fund_codes", []))
    strategies = sorted({str(row["strategy"]) for row in rows})
    costs = [cost for cost in COST_ORDER if cost in {str(row["cost_scenario"]) for row in rows}]
    scopes = ("oos", "holdout")
    if len(codes) != 50 or len(set(codes)) != 50:
        raise ValueError(f"expected exactly 50 bridge fund codes, got {len(codes)}")
    if str(result.get("status")) != "BACKTEST_CREDIBILITY_BLOCKED":
        raise ValueError("bridge result is outside the blocked research-only contract")
    if result.get("research_only") is not True or result.get("gate_unlock") is not False:
        raise ValueError("bridge result does not carry research-only gate flags")
    if strategies != sorted(STRATEGY_ORDER):
        raise ValueError(f"unexpected bridge strategies: {strategies}")
    if costs != list(COST_ORDER):
        raise ValueError(f"unexpected bridge cost scenarios: {costs}")

    group_summaries: list[dict[str, Any]] = []
    compounded_map: dict[tuple[str, str], list[dict[str, Any]]] = {}
    compounded_summaries: list[dict[str, Any]] = []
    for strategy in STRATEGY_ORDER:
        for cost_scenario in COST_ORDER:
            for scope in scopes:
                group_rows = index.get((strategy, cost_scenario, scope), ())
                if not group_rows:
                    raise ValueError(f"missing group: {strategy}/{cost_scenario}/{scope}")
                group_codes = {str(row["code"]) for row in group_rows}
                if group_codes != set(codes):
                    raise ValueError(
                        f"incomplete fund coverage: {strategy}/{cost_scenario}/{scope}"
                    )
                group_summaries.append(
                    _group_summary(
                        group_rows,
                        strategy=strategy,
                        cost_scenario=cost_scenario,
                        scope=scope,
                    )
                )
            oos_rows = index[(strategy, cost_scenario, "oos")]
            compounded_rows = _per_fund_compounded(
                oos_rows,
                strategy=strategy,
                cost_scenario=cost_scenario,
            )
            compounded_map[(strategy, cost_scenario)] = compounded_rows
            compounded_summaries.append(
                {
                    "strategy": strategy,
                    "cost_scenario": cost_scenario,
                    "fund_count": len(compounded_rows),
                    "distribution": distribution(
                        [float(row["compounded_return"]) for row in compounded_rows]
                    ),
                }
            )

    oos_fold_count = len({str(row["fold_id"]) for row in rows if _scope(row) == "oos"})
    holdout_fold_count = len({str(row["fold_id"]) for row in rows if _scope(row) == "holdout"})
    integrity = _artifact_integrity(round_root, manifest, result, cohort, snapshot)
    if not integrity["bridge_manifest"]["canonical_hash_verified"]:
        raise ValueError("bridge manifest canonical hash verification failed")
    if not integrity["bridge_result"]["canonical_hash_verified"]:
        raise ValueError("bridge result canonical hash verification failed")
    if not integrity["snapshot_manifest"]["canonical_hash_verified"]:
        raise ValueError("snapshot manifest canonical hash verification failed")
    if not integrity["all_input_csv_and_sidecar_hashes_verified"]:
        raise ValueError("one or more frozen input CSV/sidecar hashes failed")

    comparison_diagnostics = [
        item
        for scope in scopes
        for cost_scenario in COST_ORDER
        for item in _comparison_diagnostics(index, scope=scope, cost_scenario=cost_scenario)
    ]
    cost_diagnostics = [
        item
        for scope in scopes
        for item in _cost_diagnostics(index, scope=scope)
    ]
    regime_gaps = _regime_gap(index, compounded_map)
    all_dates: list[str] = []
    for fold in result.get("folds", []):
        if isinstance(fold, dict):
            all_dates.extend(str(value) for value in fold.get("train_dates", []))
            all_dates.extend(str(value) for value in fold.get("test_dates", []))
    date_range = {"start": min(all_dates) if all_dates else None, "end": max(all_dates) if all_dates else None}

    payload: dict[str, Any] = {
        "artifact_type": "RESEARCH_ONLY_BACKTEST_BIAS_DIAGNOSTICS",
        "schema_version": 1,
        "status": "DIAGNOSTICS_COMPLETE_NOT_CREDIBILITY_PROOF",
        "research_only": True,
        "research_status": "RESEARCH_COMPLETED_NOT_ACCEPTED",
        "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
        "source_credibility": "UNVERIFIED",
        "source_approval_status": "not_approved",
        "official_evidence_readiness": "0/50",
        "gate_unlock": False,
        "shadow_allowed": False,
        "optimization_allowed": False,
        "production_allowed": False,
        "round": {
            "root": str(round_root),
            "date_range_from_folds": date_range,
            "nav_basis": manifest.get("nav_basis"),
            "execution_policy": manifest.get("execution_policy"),
            "return_basis": manifest.get("config", {}).get("return_basis"),
            "bridge_config": manifest.get("config"),
            "input_manifest_sha256": snapshot.get("manifest_sha256"),
            "bridge_manifest_sha256": manifest.get("manifest_sha256"),
            "bridge_result_sha256": result.get("canonical_result_hash"),
        },
        "coverage": {
            "fund_count": len(codes),
            "fund_codes": codes,
            "strategy_count": len(strategies),
            "strategies": STRATEGY_ORDER,
            "cost_scenario_count": len(costs),
            "cost_scenarios": [
                {"name": "zero", "cost_bps": 0.0},
                {"name": "base", "cost_bps": manifest.get("config", {}).get("cost_bps")},
                {"name": "stress", "cost_bps": manifest.get("config", {}).get("stress_cost_bps")},
            ],
            "oos_fold_count": oos_fold_count,
            "holdout_fold_count": holdout_fold_count,
            "comparison_row_count": len(rows),
            "oos_rows_per_strategy_cost": len(index[(STRATEGY_ORDER[0], "zero", "oos")]),
            "holdout_rows_per_strategy_cost": len(index[(STRATEGY_ORDER[0], "zero", "holdout")]),
        },
        "source_integrity": integrity,
        "group_summaries": group_summaries,
        "oos_compounded_return_distributions": compounded_summaries,
        "per_fund_oos_compounded_returns": [
            row
            for key in [(strategy, cost) for strategy in STRATEGY_ORDER for cost in COST_ORDER]
            for row in compounded_map[key]
        ],
        "baseline_comparisons": comparison_diagnostics,
        "cost_sensitivity": cost_diagnostics,
        "oos_holdout_regime_gaps": regime_gaps,
        "limitations": [
            "unit_nav_unadjusted_research_only 不是 total-return NAV；分红、现金分配、复权语义未闭合，因此无法给出相对于真实收益的单一误差百分比。",
            "QDII 净值发布/可见时间与决策时间未建立；抓取日期不能替代 first-visible/publication as-of。",
            "next_available_unit_nav 是研究执行假设，不是实际申购赎回成交价、时区、结算、份额确认或流动性记录。",
            "固定 50 只基金是预筛选/存活者集合，未量化基金选择偏差、退市/清盘/合并和可交易性偏差。",
            "数据可能含 stale 或 delayed NAV observation；本诊断没有独立官方时间序列作为真值参照。",
            "OOS compounded return 是按窗口 total_return 顺序连乘的研究汇总，不等同于桥接器实际连续持仓账户曲线。",
            "成本只测试 0/20/50 bps 的模型冲击，不能证明用户实际费率、申赎费、价差和汇兑成本为零。",
        ],
        "interpretation": {
            "what_is_quantified": [
                "同一冻结输入下，成本、策略规则和 OOS/holdout 区间对测量结果的敏感度。",
                "每个策略/成本/区间的收益分布、交易次数、换手、暴露和模型成本。",
                "factor_t、momentum_120d_t 与 hold 的配对差异。",
            ],
            "what_is_not_quantified": "真实已实现账户收益相对本回测的误差；需要独立且可见时间对齐的参考序列或逐笔成交账本。",
            "decision": "可用于个人策略研究和发现数据/执行假设的敏感性；不可据此宣称真实性、alpha、官方证据就绪或生产可用。",
        },
    }
    payload[SELF_HASH_FIELD] = canonical_json_sha256(payload)
    return payload


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _csv_rows(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    def add(
        section: str,
        scope: str,
        strategy: str,
        cost_scenario: str,
        comparison: str,
        metric: str,
        value: object,
        unit: str = "",
        code: str = "",
        n: object = "",
    ) -> None:
        rows.append(
            {
                "section": section,
                "scope": scope,
                "strategy": strategy,
                "cost_scenario": cost_scenario,
                "comparison": comparison,
                "code": code,
                "metric": metric,
                "value": value,
                "unit": unit,
                "n": n,
            }
        )

    for group in payload["group_summaries"]:
        for field, stats in group["return_distributions"].items():
            for stat, value in stats.items():
                add("group_return", group["scope"], group["strategy"], group["cost_scenario"], "", f"{field}.{stat}", value, "return")
        for field, stats in group["operational"].items():
            for stat, value in stats.items():
                add("group_operation", group["scope"], group["strategy"], group["cost_scenario"], "", f"{field}.{stat}", value, "model_units")
    for item in payload["oos_compounded_return_distributions"]:
        for stat, value in item["distribution"].items():
            add("oos_compounded", "oos", item["strategy"], item["cost_scenario"], "", f"compounded_return.{stat}", value, "return")
    for item in payload["per_fund_oos_compounded_returns"]:
        add("per_fund_oos_compounded", "oos", item["strategy"], item["cost_scenario"], "", "compounded_return", item["compounded_return"], "return", item["code"], item["n_windows"])
    for item in payload["baseline_comparisons"]:
        for field, stats in item["distributions"].items():
            for stat, value in stats.items():
                add("baseline_delta", item["scope"], item["left_strategy"], item["cost_scenario"], item["comparison"], f"{field}.{stat}", value, "left_minus_right")
    for item in payload["cost_sensitivity"]:
        comparison = f"{item['left_cost_scenario']}_minus_{item['right_cost_scenario']}"
        for field, stats in item["distributions"].items():
            for stat, value in stats.items():
                add("cost_delta", item["scope"], item["strategy"], comparison, comparison, f"{field}.{stat}", value, "left_minus_right")
    for item in payload["oos_holdout_regime_gaps"]:
        for metric in ("annualized_mean_gap_holdout_minus_oos", "total_return_mean_gap_holdout_minus_oos"):
            add("regime_gap", "holdout_minus_oos", item["strategy"], item["cost_scenario"], "", metric, item[metric], "holdout_minus_oos")
        for stat, value in item["per_fund_holdout_minus_oos_compounded"].items():
            add("regime_gap", "holdout_minus_oos", item["strategy"], item["cost_scenario"], "", f"per_fund_compounded_gap.{stat}", value, "holdout_minus_oos")
    return rows


def _write_csv(path: Path, payload: Mapping[str, Any]) -> None:
    fields = ("section", "scope", "strategy", "cost_scenario", "comparison", "code", "metric", "value", "unit", "n")
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(_csv_rows(payload))


def _write_readme(path: Path, payload: Mapping[str, Any], json_path: Path, csv_path: Path) -> None:
    coverage = payload["coverage"]
    integrity = payload["source_integrity"]
    lines = [
        "# 50 支 QDII research-only 回测偏差诊断",
        "",
        "本目录只保存对冻结 AKShare 输入和既有桥接结果的离线诊断；没有抓取、没有参数优化、没有 Gate/生产动作。",
        "",
        f"- 状态：`{payload['status']}`",
        f"- 覆盖：`{coverage['fund_count']}` 支基金、`{coverage['oos_fold_count']}` 个 OOS 折叠、`{coverage['holdout_fold_count']}` 个 holdout 折叠、`{coverage['comparison_row_count']}` 行",
        f"- 成本场景：`zero=0 bps`、`base={coverage['cost_scenarios'][1]['cost_bps']} bps`、`stress={coverage['cost_scenarios'][2]['cost_bps']} bps`",
        f"- 诊断 canonical SHA-256：`{payload['diagnostic_hash']}`",
        f"- JSON 文件 SHA-256：`{_file_sha256(json_path)}`",
        f"- CSV 文件 SHA-256：`{_file_sha256(csv_path)}`",
        "",
        "## 如何理解",
        "",
        "成本敏感度、策略配对差异和 OOS/holdout 差异是冻结输入下的内部测量，不是‘真实收益偏差百分比’。若要估计真实误差，必须有独立的、按实际可见时间对齐的参考序列或成交/结算账本。",
        "",
        "当前结果必须继续标记为 `research_only=true`、`BACKTEST_CREDIBILITY_BLOCKED`、`gate_unlock=false`、`production_allowed=false`。",
        "",
        "## 已复核输入",
        "",
        f"- bridge manifest canonical hash verified：`{integrity['bridge_manifest']['canonical_hash_verified']}`；文件 SHA-256：`{integrity['bridge_manifest']['file_sha256']}`",
        f"- bridge result canonical hash verified：`{integrity['bridge_result']['canonical_hash_verified']}`；文件 SHA-256：`{integrity['bridge_result']['file_sha256']}`",
        f"- snapshot manifest canonical hash verified：`{integrity['snapshot_manifest']['canonical_hash_verified']}`",
        f"- 50 个输入 CSV/sidecar SHA-256 verified：`{integrity['all_input_csv_and_sidecar_hashes_verified']}`",
        "",
        "## 未量化偏差",
        "",
    ]
    for limitation in payload["limitations"]:
        lines.append(f"- {limitation}")
    lines.extend(["", "详细长表见 `bias_diagnostics.csv`；结构化结果见 `bias_diagnostics.json`。", ""])
    path.write_text("\n".join(lines), encoding="utf-8")


def run(round_root: Path, out_dir: Path) -> dict[str, Any]:
    resolved_out = out_dir.resolve()
    try:
        resolved_out.relative_to(TMP_ROOT)
    except ValueError as exc:
        raise ValueError(f"diagnostic output must remain under {TMP_ROOT}") from exc
    resolved_out.mkdir(parents=True, exist_ok=True)
    manifest = _read_json(round_root / "bridge" / "manifest.json")
    result = _read_json(round_root / "bridge" / "result.json")
    cohort = _read_json(round_root / "cohort.json")
    snapshot = _read_json(round_root / "snapshot_manifest.json")
    payload = build_diagnostic_payload(
        round_root=round_root.resolve(),
        manifest=manifest,
        result=result,
        cohort=cohort,
        snapshot=snapshot,
    )
    json_path = resolved_out / "bias_diagnostics.json"
    csv_path = resolved_out / "bias_diagnostics.csv"
    readme_path = resolved_out / "README.md"
    _write_json(json_path, payload)
    _write_csv(csv_path, payload)
    _write_readme(readme_path, payload, json_path, csv_path)
    replayed = _read_json(json_path)
    if replayed.get(SELF_HASH_FIELD) != canonical_json_sha256(_without(replayed, SELF_HASH_FIELD)):
        raise ValueError("diagnostic canonical hash replay failed")
    return {
        "status": payload["status"],
        "diagnostic_hash": payload[SELF_HASH_FIELD],
        "json_path": str(json_path),
        "csv_path": str(csv_path),
        "readme_path": str(readme_path),
        "json_file_sha256": _file_sha256(json_path),
        "csv_file_sha256": _file_sha256(csv_path),
        "readme_file_sha256": _file_sha256(readme_path),
        "coverage": payload["coverage"],
    }


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build research-only 50-fund backtest bias diagnostics")
    parser.add_argument("--round-root", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    summary = run(args.round_root.resolve(), args.out_dir)
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
