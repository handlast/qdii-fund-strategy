"""Build an auditable, research-only strategy-difference report.

This module consumes the immutable JSON artifacts written by
``research_factor_t_bridge.py``.  It does not rerun a strategy, alter NAV
data, or write to ``data/**``/``results/**``.  Its purpose is narrower than
performance approval: show whether frozen strategy definitions produced
different signals, execution paths, or measured outcomes on the same inputs.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core.backtest.canonical import canonical_json_sha256


TMP_ROOT = Path("D:/tmp").resolve()
REPORT_SCHEMA_VERSION = 1
REQUIRED_COHORT_SIZE = 50
BASE_COST_SCENARIO = "base"
ACTIVE_STRATEGIES = ("factor_t", "momentum_120d_t")
ALL_STRATEGIES = (
    "factor_t",
    "momentum_120d_t",
    "hold",
    "cash",
    "exposure_matched_cash_hold",
)
DIFFERENCE_PAIRS = (
    ("factor_t", "momentum_120d_t"),
    ("factor_t", "hold"),
    ("momentum_120d_t", "hold"),
)
METRIC_FIELDS = (
    "total_return",
    "annualized_return",
    "sharpe",
    "max_drawdown",
    "mean_exposure",
    "turnover",
    "trade_count",
    "total_cost",
)
NUMERIC_TOLERANCE = 1e-12


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hash_record(path: Path, declared: object) -> dict[str, object]:
    expected = str(declared or "").strip().lower()
    actual = _file_sha256(path).lower()
    return {
        "path": str(path),
        "declared_sha256": expected or None,
        "actual_sha256": actual,
        "verified": bool(expected) and expected == actual,
    }


def _canonical_without(payload: Mapping[str, object], field: str) -> dict[str, object]:
    result = dict(payload)
    result.pop(field, None)
    return result


def _finite_float(value: object, default: float = 0.0) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return parsed if math.isfinite(parsed) else default


def _distinct(left: object, right: object) -> bool:
    if left is None or right is None:
        return left != right
    try:
        return abs(float(left) - float(right)) > NUMERIC_TOLERANCE
    except (TypeError, ValueError):
        return left != right


def _metric_payload(row: Mapping[str, object]) -> dict[str, object]:
    metrics = row.get("metrics")
    if not isinstance(metrics, Mapping):
        return {field: None for field in METRIC_FIELDS}
    return {field: metrics.get(field) for field in METRIC_FIELDS}


def _trade_payload(row: Mapping[str, object]) -> list[dict[str, object]]:
    daily = row.get("daily")
    if not isinstance(daily, list):
        return []
    output: list[dict[str, object]] = []
    for day in daily:
        if not isinstance(day, Mapping):
            continue
        trades = day.get("trades")
        normalized_trades: list[dict[str, object]] = []
        if isinstance(trades, list):
            for trade in trades:
                if not isinstance(trade, Mapping):
                    continue
                normalized_trades.append(
                    {
                        field: trade.get(field)
                        for field in (
                            "date",
                            "code",
                            "action",
                            "amount",
                            "shares",
                            "nav",
                            "cost",
                            "reason",
                        )
                    }
                )
        output.append({"date": day.get("date"), "trades": normalized_trades})
    return output


def _signal_payload(row: Mapping[str, object]) -> list[dict[str, object]]:
    daily = row.get("daily")
    if not isinstance(daily, list):
        return []
    output: list[dict[str, object]] = []
    for day in daily:
        if not isinstance(day, Mapping):
            continue
        output.append(
            {
                "date": day.get("date"),
                "factor_scores": day.get("factor_scores") or {},
                "diagnostics": day.get("diagnostics") or {},
            }
        )
    return output


def _path_hash(row: Mapping[str, object], *, signals: bool) -> str:
    payload = _signal_payload(row) if signals else _trade_payload(row)
    return canonical_json_sha256(payload)


def _comparison_index(
    comparisons: Sequence[object],
) -> dict[tuple[str, bool, str, str, str], tuple[int, Mapping[str, object]]]:
    indexed: dict[tuple[str, bool, str, str, str], tuple[int, Mapping[str, object]]] = {}
    for index, raw_row in enumerate(comparisons):
        if not isinstance(raw_row, Mapping):
            raise ValueError(f"comparison row {index} is not an object")
        key = (
            str(raw_row.get("fold_id") or ""),
            bool(raw_row.get("holdout")),
            str(raw_row.get("code") or ""),
            str(raw_row.get("strategy") or ""),
            str(raw_row.get("cost_scenario") or ""),
        )
        if not key[0] or not key[2] or not key[3] or not key[4]:
            raise ValueError(f"comparison row {index} has an incomplete key")
        if key in indexed:
            raise ValueError(f"duplicate comparison key: {key}")
        indexed[key] = (index, raw_row)
    return indexed


def _compare_scope(
    indexed: Mapping[tuple[str, bool, str, str, str], tuple[int, Mapping[str, object]]],
    *,
    code: str,
    left_strategy: str,
    right_strategy: str,
    holdout: bool,
) -> dict[str, object]:
    left_rows = {
        key[0]: value
        for key, value in indexed.items()
        if key[1] is holdout
        and key[2] == code
        and key[3] == left_strategy
        and key[4] == BASE_COST_SCENARIO
    }
    right_rows = {
        key[0]: value
        for key, value in indexed.items()
        if key[1] is holdout
        and key[2] == code
        and key[3] == right_strategy
        and key[4] == BASE_COST_SCENARIO
    }
    fold_ids = sorted(set(left_rows) | set(right_rows))
    evidence: list[dict[str, object]] = []
    missing: list[str] = []
    for fold_id in fold_ids:
        left_entry = left_rows.get(fold_id)
        right_entry = right_rows.get(fold_id)
        if left_entry is None or right_entry is None:
            missing.append(fold_id)
            continue
        left_index, left = left_entry
        right_index, right = right_entry
        left_metrics = _metric_payload(left)
        right_metrics = _metric_payload(right)
        metric_differences = {
            field: _distinct(left_metrics[field], right_metrics[field])
            for field in METRIC_FIELDS
        }
        left_trade_hash = _path_hash(left, signals=False)
        right_trade_hash = _path_hash(right, signals=False)
        left_signal_hash = _path_hash(left, signals=True)
        right_signal_hash = _path_hash(right, signals=True)
        evidence.append(
            {
                "fold_id": fold_id,
                "left_locator": f"/comparisons/{left_index}",
                "right_locator": f"/comparisons/{right_index}",
                "left_trade_path_sha256": left_trade_hash,
                "right_trade_path_sha256": right_trade_hash,
                "trade_path_different": left_trade_hash != right_trade_hash,
                "left_signal_path_sha256": left_signal_hash,
                "right_signal_path_sha256": right_signal_hash,
                "signal_path_different": left_signal_hash != right_signal_hash,
                "left_metrics": left_metrics,
                "right_metrics": right_metrics,
                "total_return_delta": _finite_float(left_metrics["total_return"])
                - _finite_float(right_metrics["total_return"]),
                "metric_differences": metric_differences,
                "result_different": any(metric_differences.values()),
            }
        )
    deltas = [float(row["total_return_delta"]) for row in evidence]
    result_different = [row for row in evidence if row["result_different"]]
    trade_different = [row for row in evidence if row["trade_path_different"]]
    signal_different = [row for row in evidence if row["signal_path_different"]]
    return {
        "holdout": holdout,
        "n_windows": len(evidence),
        "missing_window_ids": missing,
        "distinct_result_windows": len(result_different),
        "distinct_trade_path_windows": len(trade_different),
        "distinct_signal_path_windows": len(signal_different),
        "mean_total_return_delta": sum(deltas) / len(deltas) if deltas else None,
        "mean_abs_total_return_delta": (
            sum(abs(delta) for delta in deltas) / len(deltas) if deltas else None
        ),
        "positive_total_return_delta_ratio": (
            sum(delta > 0 for delta in deltas) / len(deltas) if deltas else None
        ),
        "evidence": evidence,
    }


def _pair_summary(
    per_fund: Mapping[str, Mapping[str, object]],
    *,
    left_strategy: str,
    right_strategy: str,
) -> dict[str, object]:
    pair_key = f"{left_strategy}_vs_{right_strategy}"
    rows = [value[pair_key] for value in per_fund.values()]
    oos_rows = [row["oos"] for row in rows if isinstance(row, Mapping)]
    fund_result_codes = sorted(
        code
        for code, value in per_fund.items()
        if value[pair_key]["oos"]["distinct_result_windows"] > 0
    )
    fund_trade_codes = sorted(
        code
        for code, value in per_fund.items()
        if value[pair_key]["oos"]["distinct_trade_path_windows"] > 0
    )
    fund_signal_codes = sorted(
        code
        for code, value in per_fund.items()
        if value[pair_key]["oos"]["distinct_signal_path_windows"] > 0
    )
    all_deltas = [
        float(item["mean_total_return_delta"])
        for item in oos_rows
        if item.get("mean_total_return_delta") is not None
    ]
    return {
        "pair": [left_strategy, right_strategy],
        "pair_key": pair_key,
        "oos_fund_count": len(per_fund),
        "oos_funds_with_distinct_results": len(fund_result_codes),
        "oos_funds_with_distinct_trade_paths": len(fund_trade_codes),
        "oos_funds_with_distinct_signal_paths": len(fund_signal_codes),
        "funds_with_distinct_results": fund_result_codes,
        "funds_with_distinct_trade_paths": fund_trade_codes,
        "funds_with_distinct_signal_paths": fund_signal_codes,
        "oos_window_count": sum(int(item["n_windows"]) for item in oos_rows),
        "oos_distinct_result_window_count": sum(
            int(item["distinct_result_windows"]) for item in oos_rows
        ),
        "oos_distinct_trade_path_window_count": sum(
            int(item["distinct_trade_path_windows"]) for item in oos_rows
        ),
        "oos_distinct_signal_path_window_count": sum(
            int(item["distinct_signal_path_windows"]) for item in oos_rows
        ),
        "mean_fund_total_return_delta": (
            sum(all_deltas) / len(all_deltas) if all_deltas else None
        ),
        "observed_difference": bool(fund_result_codes),
        "interpretation": (
            "冻结输入下观察到不同策略产生不同测量结果；这不是收益有效性、因果性或优越性的证明。"
            if fund_result_codes
            else "在当前窗口没有观察到最终测量结果差异；不能据此声称策略已被区分。"
        ),
    }


def _strategy_coverage(
    indexed: Mapping[tuple[str, bool, str, str, str], tuple[int, Mapping[str, object]]],
    codes: Sequence[str],
) -> dict[str, dict[str, object]]:
    result: dict[str, dict[str, object]] = {}
    for strategy in ALL_STRATEGIES:
        rows = [
            key
            for key in indexed
            if key[1] is False and key[2] in codes and key[3] == strategy and key[4] == BASE_COST_SCENARIO
        ]
        covered_codes = sorted({key[2] for key in rows})
        result[strategy] = {
            "oos_base_row_count": len(rows),
            "oos_base_fund_count": len(covered_codes),
            "oos_base_funds": covered_codes,
            "all_50_funds_covered": len(covered_codes) == len(codes),
        }
    return result


def _selected_cohort(cohort: Mapping[str, object]) -> tuple[list[str], list[dict[str, object]]]:
    raw_codes = cohort.get("selected_codes")
    codes = [str(code).zfill(6) if str(code).isdigit() else str(code) for code in (raw_codes or [])]
    if len(codes) != REQUIRED_COHORT_SIZE or len(set(codes)) != REQUIRED_COHORT_SIZE:
        raise ValueError("the strategy comparison requires exactly 50 unique selected_codes")
    records = cohort.get("selected_records")
    if not isinstance(records, list):
        raise ValueError("cohort selected_records are required for traceability")
    record_map = {str(row.get("code")): dict(row) for row in records if isinstance(row, Mapping)}
    if set(record_map) != set(codes):
        raise ValueError("cohort selected_records do not match selected_codes")
    return sorted(codes), [record_map[code] for code in sorted(codes)]


def _source_integrity(
    records: Sequence[Mapping[str, object]],
    nav_inputs: Sequence[object],
) -> tuple[list[dict[str, object]], bool]:
    nav_map = {
        str(row.get("code")): (index, row)
        for index, row in enumerate(nav_inputs)
        if isinstance(row, Mapping) and row.get("code") is not None
    }
    output: list[dict[str, object]] = []
    all_verified = True
    for record in records:
        code = str(record["code"])
        csv_path = Path(str(record.get("csv_path") or ""))
        sidecar_path = Path(str(record.get("sidecar_path") or ""))
        csv_hash = _hash_record(csv_path, record.get("csv_sha256"))
        sidecar_hash = _hash_record(sidecar_path, record.get("sidecar_sha256"))
        nav_index, nav_input = nav_map.get(code, (-1, {}))
        bridge_raw_hash = str(nav_input.get("raw_file_sha256") or "").lower()
        bridge_frame_hash = str(nav_input.get("frame_sha256") or "")
        verified = bool(csv_hash["verified"] and sidecar_hash["verified"] and bridge_raw_hash == csv_hash["actual_sha256"])
        all_verified = all_verified and verified
        output.append(
            {
                "code": code,
                "csv": csv_hash,
                "sidecar": sidecar_hash,
                "bridge_raw_file_sha256": bridge_raw_hash or None,
                "bridge_frame_sha256": bridge_frame_hash or None,
                "verified": verified,
                "locator": {
                    "csv": str(csv_path),
                    "sidecar": str(sidecar_path),
                    "result_provenance": f"/input_provenance/inputs/{nav_index}",
                },
            }
        )
    return output, all_verified


def build_report(
    *,
    result: Mapping[str, object],
    manifest: Mapping[str, object],
    cohort: Mapping[str, object],
    cohort_path: Path,
    manifest_path: Path,
    funds_universe_path: Path,
    nav_dir: Path,
    start: str | None = None,
    end: str | None = None,
    official_evidence_dir: Path | None = None,
) -> dict[str, object]:
    codes, records = _selected_cohort(cohort)
    if cohort.get("cohort_status") != "READY_FOR_RESEARCH":
        raise ValueError("cohort is not READY_FOR_RESEARCH")
    if str(result.get("status")) != "BACKTEST_CREDIBILITY_BLOCKED":
        raise ValueError("bridge result is outside the blocked research-only contract")
    if result.get("research_only") is not True or result.get("gate_unlock") is not False:
        raise ValueError("bridge result does not carry research-only gate flags")

    manifest_stored_hash = str(manifest.get("manifest_sha256") or "")
    manifest_replayed_hash = canonical_json_sha256(_canonical_without(manifest, "manifest_sha256"))
    if not manifest_stored_hash or manifest_stored_hash != manifest_replayed_hash:
        raise ValueError("bridge manifest hash verification failed")
    result_stored_hash = str(result.get("canonical_result_hash") or "")
    result_replayed_hash = canonical_json_sha256(_canonical_without(result, "canonical_result_hash"))
    if not result_stored_hash or result_stored_hash != result_replayed_hash:
        raise ValueError("bridge result hash verification failed")
    if str(result.get("manifest_sha256") or "") != manifest_stored_hash:
        raise ValueError("result and manifest hashes are not linked")
    if sorted(str(code) for code in manifest.get("fund_codes") or []) != codes:
        raise ValueError("bridge manifest fund_codes do not match the frozen cohort")
    date_range = manifest.get("date_range")
    if not isinstance(date_range, Mapping):
        raise ValueError("bridge manifest date_range is required")
    if start is not None and date_range.get("start") != start:
        raise ValueError("bridge manifest start does not match the frozen window")
    if end is not None and date_range.get("end") != end:
        raise ValueError("bridge manifest end does not match the frozen window")

    comparisons = result.get("comparisons")
    if not isinstance(comparisons, list) or not comparisons:
        raise ValueError("bridge result contains no comparisons")
    indexed = _comparison_index(comparisons)
    source_records, source_verified = _source_integrity(records, manifest.get("nav_inputs") or [])
    per_fund: dict[str, dict[str, object]] = {}
    for code in codes:
        pair_records: dict[str, object] = {}
        for left, right in DIFFERENCE_PAIRS:
            key = f"{left}_vs_{right}"
            pair_records[key] = {
                "oos": _compare_scope(
                    indexed,
                    code=code,
                    left_strategy=left,
                    right_strategy=right,
                    holdout=False,
                ),
                "holdout": _compare_scope(
                    indexed,
                    code=code,
                    left_strategy=left,
                    right_strategy=right,
                    holdout=True,
                ),
            }
        per_fund[code] = {"code": code, "pairs": pair_records}

    # Flatten pair values for the aggregate helper while retaining a compact
    # per-fund shape in the serialized report.
    pair_views = {
        code: value["pairs"] for code, value in per_fund.items()
    }
    pair_summaries = [
        _pair_summary(pair_views, left_strategy=left, right_strategy=right)
        for left, right in DIFFERENCE_PAIRS
    ]
    for code in codes:
        per_fund[code]["source"] = next(row for row in source_records if row["code"] == code)

    strategy_definitions = {
        "factor_t": {
            "type": "training_only_factor_t_signal",
            "definition": "每个 walk-forward fold 只用训练区间拟合因子权重，在测试区间转成 T 分并执行。",
            "parameters_from_bridge_config": {
                "top_k_factors": result.get("config", {}).get("top_k_factors")
                if isinstance(result.get("config"), Mapping)
                else None,
                "t_buy_score": result.get("config", {}).get("t_buy_score")
                if isinstance(result.get("config"), Mapping)
                else None,
                "t_sell_score": result.get("config", {}).get("t_sell_score")
                if isinstance(result.get("config"), Mapping)
                else None,
            },
        },
        "momentum_120d_t": {
            "type": "120_day_momentum_t_signal",
            "definition": "用 120 个观察日动量并按训练分布转成 T 分，再使用同一执行规则。",
            "parameters_from_bridge_config": {
                "lookback_days": 120,
                "t_buy_score": result.get("config", {}).get("t_buy_score")
                if isinstance(result.get("config"), Mapping)
                else None,
                "t_sell_score": result.get("config", {}).get("t_sell_score")
                if isinstance(result.get("config"), Mapping)
                else None,
            },
        },
        "hold": {
            "type": "buy_and_hold_baseline",
            "definition": "测试窗口首个可用 NAV 买入并持有，报告与 active strategy 相同的成本口径。",
        },
        "cash": {
            "type": "constant_cash_baseline",
            "definition": "测试窗口内保持初始现金，不产生交易收益。",
        },
        "exposure_matched_cash_hold": {
            "type": "exposure_matched_baseline",
            "definition": "按 factor_t 每日投资暴露复制 NAV 变动，用来排除单纯低暴露造成的差异。",
        },
    }
    coverage = _strategy_coverage(indexed, codes)
    all_active_covered = all(
        bool(coverage[strategy]["all_50_funds_covered"]) for strategy in ACTIVE_STRATEGIES
    )
    any_result_difference = any(
        bool(summary["observed_difference"]) for summary in pair_summaries
    )
    source_artifacts = {
        "cohort": {
            "path": str(cohort_path),
            "sha256": _file_sha256(cohort_path),
            "cohort_result_hash": cohort.get("result_hash"),
            "input_hash": cohort.get("input_hash"),
        },
        "bridge_manifest": {
            "path": str(manifest_path),
            "sha256": _file_sha256(manifest_path),
            "canonical_manifest_sha256": manifest_stored_hash,
        },
        "funds_universe": {
            "path": str(funds_universe_path),
            "sha256": _file_sha256(funds_universe_path),
        },
        "nav_staging": {"path": str(nav_dir)},
        "funds": source_records,
    }
    if official_evidence_dir is not None:
        official_files = (
            "source_round_manifest.json",
            "sha256.txt",
            "truth_audit_fixed50/audit_report.json",
            "truth_audit_fixed50/audit_summary.json",
        )
        official_artifacts: list[dict[str, object]] = []
        for relative in official_files:
            path = official_evidence_dir / relative
            if not path.is_file():
                raise ValueError(f"official evidence artifact is missing: {path}")
            official_artifacts.append({"path": str(path), "sha256": _file_sha256(path)})
        source_artifacts["official_evidence_round"] = {
            "path": str(official_evidence_dir),
            "status": "not_approved",
            "files": official_artifacts,
        }
    report: dict[str, object] = {
        "artifact_type": "RESEARCH_ONLY_STRATEGY_COMPARISON",
        "schema_version": REPORT_SCHEMA_VERSION,
        "status": (
            "RESEARCH_DIFFERENCE_OBSERVED"
            if all_active_covered and any_result_difference
            else "RESEARCH_RESULTS_AVAILABLE_DIFFERENCE_NOT_OBSERVED"
            if all_active_covered
            else "RESEARCH_COVERAGE_INCOMPLETE"
        ),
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
        "cohort": {
            "count": len(codes),
            "codes": codes,
            "status": cohort.get("cohort_status"),
            "selection_basis": cohort.get("selection_basis"),
        },
        "window": {
            "start": date_range.get("start"),
            "end": date_range.get("end"),
            "requested_start": start,
            "requested_end": end,
            "common_window": True,
        },
        "cost_scenarios": [
            {"name": "zero", "cost_bps": 0.0},
            {"name": "base", "cost_bps": result.get("config", {}).get("cost_bps")},
            {"name": "stress", "cost_bps": result.get("config", {}).get("stress_cost_bps")},
        ],
        "strategy_definitions": strategy_definitions,
        "input_artifacts": source_artifacts,
        "bridge_artifacts": {
            "manifest_sha256": manifest_stored_hash,
            "manifest_hash_replayed": manifest_replayed_hash,
            "result_sha256": result_stored_hash,
            "result_hash_replayed": result_replayed_hash,
            "comparison_row_count": len(comparisons),
        },
        "integrity": {
            "all_50_csv_and_sidecar_hashes_verified": source_verified,
            "manifest_hash_verified": True,
            "result_hash_verified": True,
            "result_manifest_link_verified": True,
        },
        "coverage": coverage,
        "difference_proof": pair_summaries,
        "per_fund": per_fund,
        "limitations": [
            "这是同一输入、同一窗口、同一成本假设下的计算差异证明，不是收益有效性或因果性证明。",
            "NAV return basis 是 unit_nav_unadjusted_research_only；官方 source approval 仍为 not_approved。",
            "publication timing、availability timing 和 license 仍未闭合，不能称为官方可信收益、alpha、Gate-ready 或生产结果。",
            "active strategy 的结果按基金和 walk-forward 窗口报告；没有把 50 只基金合成为可交易组合。",
            "holdout 结果与 OOS 结果分开保存；本报告不使用 holdout 调参。",
        ],
        "traceability": {
            "result_json_comparisons_pointer": "/comparisons/{index}",
            "source_locator": "/input_artifacts/funds/{code}",
            "difference_definition": {
                "result_different": "任一固定 metrics 字段超过 1e-12 差异",
                "trade_path_different": "规范化交易日/交易字段 SHA-256 不同",
                "signal_path_different": "规范化信号与 diagnostics SHA-256 不同",
            },
        },
    }
    report["canonical_report_hash"] = canonical_json_sha256(report)
    return report


def _write_json(path: Path, payload: Mapping[str, object]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _write_csv(report: Mapping[str, object], path: Path) -> None:
    fields = [
        "code",
        "pair",
        "oos_windows",
        "oos_distinct_result_windows",
        "oos_distinct_trade_path_windows",
        "oos_distinct_signal_path_windows",
        "mean_total_return_delta",
        "holdout_windows",
        "holdout_distinct_result_windows",
    ]
    per_fund = report.get("per_fund")
    rows: list[dict[str, object]] = []
    if isinstance(per_fund, Mapping):
        for code in sorted(per_fund):
            pairs = per_fund[code].get("pairs", {})
            for pair in sorted(pairs):
                value = pairs[pair]
                oos = value["oos"]
                holdout = value["holdout"]
                rows.append(
                    {
                        "code": code,
                        "pair": pair,
                        "oos_windows": oos["n_windows"],
                        "oos_distinct_result_windows": oos["distinct_result_windows"],
                        "oos_distinct_trade_path_windows": oos["distinct_trade_path_windows"],
                        "oos_distinct_signal_path_windows": oos["distinct_signal_path_windows"],
                        "mean_total_return_delta": oos["mean_total_return_delta"],
                        "holdout_windows": holdout["n_windows"],
                        "holdout_distinct_result_windows": holdout["distinct_result_windows"],
                    }
                )
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _write_markdown(report: Mapping[str, object], path: Path) -> None:
    proof = report.get("difference_proof") or []
    lines = [
        "# 50 只 QDII research-only 策略差异报告",
        "",
        f"- 状态：`{report.get('status')}`",
        "- 研究边界：`research_only=true`、`BACKTEST_CREDIBILITY_BLOCKED`、`source_approval_status=not_approved`",
        f"- 共同窗口：`{report.get('window', {}).get('start')}` 至 `{report.get('window', {}).get('end')}`",
        f"- 基金数：`{report.get('cohort', {}).get('count')}`",
        "",
        "## 结论",
        "",
        "本报告只证明：在相同冻结 NAV 输入、窗口和成本口径下，策略规则可以产生不同的信号、交易路径和测量结果。它不证明任何策略有 alpha、收益有效性、因果性或生产可用性。",
        "",
        "## 差异证据（OOS）",
        "",
        "| 策略对 | 覆盖基金 | 结果不同基金 | 交易路径不同基金 | 信号路径不同基金 | 结果不同窗口 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in proof:
        lines.append(
            "| `{}` vs `{}` | {} | {} | {} | {} | {} |".format(
                row["pair"][0],
                row["pair"][1],
                row["oos_fund_count"],
                row["oos_funds_with_distinct_results"],
                row["oos_funds_with_distinct_trade_paths"],
                row["oos_funds_with_distinct_signal_paths"],
                row["oos_distinct_result_window_count"],
            )
        )
    lines.extend(
        [
            "",
            "## 可追溯性",
            "",
            "每只基金的 `per_fund` 记录包含 CSV、sidecar、frame SHA-256，以及 `/comparisons/{index}` locator；该 locator 可回到 bridge 的原始每日结果、交易和 diagnostics。",
            "",
            f"- bridge manifest SHA-256：`{report.get('bridge_artifacts', {}).get('manifest_sha256')}`",
            f"- bridge result SHA-256：`{report.get('bridge_artifacts', {}).get('result_sha256')}`",
            f"- 本报告 canonical SHA-256：`{report.get('canonical_report_hash')}`",
            "",
            "## 限制",
            "",
        ]
    )
    for item in report.get("limitations") or []:
        lines.append(f"- {item}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_report(report: Mapping[str, object], out_dir: Path) -> tuple[Path, Path, Path]:
    resolved = out_dir.resolve()
    try:
        resolved.relative_to(TMP_ROOT)
    except ValueError as exc:
        raise ValueError(f"report output must remain under {TMP_ROOT}") from exc
    resolved.mkdir(parents=True, exist_ok=True)
    json_path = resolved / "strategy_comparison.json"
    csv_path = resolved / "fund_strategy_differences.csv"
    markdown_path = resolved / "strategy_comparison_report.md"
    _write_json(json_path, report)
    _write_csv(report, csv_path)
    _write_markdown(report, markdown_path)
    return json_path, csv_path, markdown_path


def write_replay_check(report: Mapping[str, object], reference_dir: Path, out_dir: Path) -> Path:
    reference = _read_json(reference_dir / "strategy_comparison.json")
    check: dict[str, object] = {
        "artifact_type": "RESEARCH_ONLY_STRATEGY_COMPARISON_REPLAY_CHECK",
        "reference_report": str((reference_dir / "strategy_comparison.json").resolve()),
        "reference_report_hash": reference.get("canonical_report_hash"),
        "replay_report_hash": report.get("canonical_report_hash"),
        "match": reference.get("canonical_report_hash") == report.get("canonical_report_hash"),
    }
    check["canonical_check_hash"] = canonical_json_sha256(check)
    path = out_dir.resolve() / "replay_check.json"
    _write_json(path, check)
    return path


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build an auditable research-only strategy comparison report")
    parser.add_argument("--result-dir", type=Path, required=True)
    parser.add_argument("--cohort", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--funds-universe", type=Path, required=True)
    parser.add_argument("--nav-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--start", default=None)
    parser.add_argument("--end", default=None)
    parser.add_argument("--official-evidence-dir", type=Path, default=None)
    parser.add_argument("--replay-of", type=Path, default=None)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    result_dir = args.result_dir.resolve()
    result = _read_json(result_dir / "result.json")
    manifest = _read_json(result_dir / "manifest.json")
    cohort = _read_json(args.cohort)
    report = build_report(
        result=result,
        manifest=manifest,
        cohort=cohort,
        cohort_path=args.cohort,
        manifest_path=args.manifest,
        funds_universe_path=args.funds_universe,
        nav_dir=args.nav_dir,
        start=args.start,
        end=args.end,
        official_evidence_dir=args.official_evidence_dir,
    )
    json_path, csv_path, markdown_path = write_report(report, args.out_dir)
    replay_path = None
    if args.replay_of is not None:
        replay_path = write_replay_check(report, args.replay_of, args.out_dir)
    print(
        json.dumps(
            {
                "status": report["status"],
                "canonical_report_hash": report["canonical_report_hash"],
                "json_path": str(json_path),
                "csv_path": str(csv_path),
                "markdown_path": str(markdown_path),
                "replay_check_path": str(replay_path) if replay_path else None,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
