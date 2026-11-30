"""Run a bounded research-report stability and discrimination health check."""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import tempfile
from collections import Counter
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

REPORT_DIR = ROOT / "data" / "reports" / "industry_raw_json"
PDF_CACHE_DIR = ROOT / "data" / "reports" / "pdf_text_cache"
OUTPUT_ROOT = ROOT / "reports" / "laya_report_health"

FIELDS = (
    "evidence_score",
    "evidence_raw_score",
    "trend_direction",
    "hit_policy_signal",
    "risk_alert",
)


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("--as-of must be YYYY-MM-DD") from exc


def _trading_window(as_of: date, lookback: int) -> list[str]:
    if lookback < 1:
        raise ValueError("--lookback-trading-days must be positive")
    import akshare as ak
    import pandas as pd

    frame = ak.tool_trade_date_hist_sina()
    if frame is None or frame.empty:
        raise ValueError("AKShare returned no trading calendar")
    dates = pd.to_datetime(frame.iloc[:, 0], errors="coerce").dropna()
    eligible = dates[dates <= pd.Timestamp(as_of)].sort_values()
    if len(eligible) < lookback:
        raise ValueError(f"trading calendar has fewer than {lookback} eligible dates")
    return eligible.tail(lookback).dt.strftime("%Y-%m-%d").tolist()


def _sw_industry(name: str) -> dict[str, str]:
    import akshare as ak

    frame = ak.sw_index_second_info()
    matches = frame[frame["行业名称"] == name]
    if len(matches) != 1:
        raise ValueError(f"SW level-two industry not found or ambiguous: {name}")
    row = matches.iloc[0]
    return {
        "sw_level": "l2",
        "sw_code": str(row["行业代码"]),
        "sw_name": str(row["行业名称"]),
        "sw_parent": str(row["上级行业"]),
    }


def _collect_reports(
    report_dir: Path,
    *,
    raw_industry: str,
    window_start: str,
    window_end: str,
) -> tuple[list[dict[str, Any]], int, int]:
    by_id: dict[str, dict[str, Any]] = {}
    duplicates = 0
    for path in sorted(report_dir.glob("*.json")):
        try:
            file_date = date.fromisoformat(path.stem)
        except ValueError:
            continue
        if not (
            date.fromisoformat(window_start)
            <= file_date
            <= date.fromisoformat(window_end)
        ):
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"cannot read report file: {path}") from exc
        for item in payload.get("items") or []:
            if not isinstance(item, Mapping) or item.get("qtype") != 1:
                continue
            if item.get("industryName") != raw_industry:
                continue
            report_id = str(item.get("infoCode") or "").strip()
            title = str(item.get("title") or "").strip()
            published_at = str(item.get("publishDate") or "")[:10]
            if not report_id or not title or not published_at:
                raise ValueError(f"invalid report row in {path}")
            if not (window_start <= published_at <= window_end):
                continue
            row = {
                **dict(item),
                "report_id": report_id,
                "published_at": published_at,
                "broker": str(item.get("orgSName") or "").strip(),
                "title": title,
                "raw_industry": raw_industry,
                "source_file": path.name,
            }
            if report_id in by_id:
                duplicates += 1
                continue
            by_id[report_id] = row
    rows = sorted(
        by_id.values(),
        key=lambda row: (row["published_at"], row["report_id"]),
    )
    return rows, duplicates, len(by_id)


def _sample_reports(
    rows: Sequence[dict[str, Any]],
    *,
    maximum: int,
    seed: int,
) -> list[dict[str, Any]]:
    if maximum < 1:
        raise ValueError("--max-reports must be positive")
    if len(rows) <= maximum:
        return list(rows)
    selected = random.Random(seed).sample(list(rows), maximum)
    return sorted(selected, key=lambda row: (row["published_at"], row["report_id"]))


def _reuse_report_ids(path: Path) -> list[str]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload.get("reports") if isinstance(payload, Mapping) else payload
    if not isinstance(rows, list):
        raise ValueError("--reuse-report-ids-from must contain a reports list")
    report_ids: list[str] = []
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("reused report row must be an object")
        report_id = str(row.get("report_id", row.get("id", ""))).strip()
        if report_id:
            report_ids.append(report_id)
    if not report_ids or len(set(report_ids)) != len(report_ids):
        raise ValueError("reused report IDs must be non-empty and unique")
    return report_ids


def _laya_runtime() -> tuple[Path, Path]:
    from scripts import research_laya

    local = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FinResearch/laya"
    interpreter = Path(
        os.environ.get("LAYA_PYTHON", local / ".venv/Scripts/python.exe")
    )
    model_dir = Path(
        os.environ.get(
            "LAYA_MODEL_DIR",
            local / "models" / research_laya.REVISION,
        )
    )
    if not interpreter.is_file():
        raise ValueError(f"Laya interpreter not found: {interpreter}")
    if not model_dir.is_dir():
        raise ValueError(f"Laya model directory not found: {model_dir}")
    return interpreter, model_dir


def _materialize_excerpts(
    rows: Sequence[dict[str, Any]],
    *,
    cache_dir: Path,
    sw_industry: Mapping[str, str],
) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    from core.report_pdf_cache import ReportPdfCacheError, ReportPdfTextCache

    cache = ReportPdfTextCache(cache_dir)
    audit_items: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for index, row in enumerate(rows, 1):
        report_id = str(row["report_id"])
        try:
            cached, cache_hit = cache.get(report_id)
        except (OSError, ValueError, ReportPdfCacheError) as exc:
            failures.append(
                {
                    "report_id": report_id,
                    "title": str(row["title"]),
                    "error": str(exc),
                }
            )
            print(f"[PDF {index}/{len(rows)}] FAIL {report_id}: {exc}", flush=True)
            continue
        audit_items.append(
            {
                "report_id": report_id,
                "title": row["title"],
                "excerpt": cached["excerpt"],
                "published_at": row["published_at"],
                "broker": row["broker"],
                "raw_industry": row["raw_industry"],
                "sw_industry": sw_industry["sw_name"],
                "source_url": cached["source_url"],
                "policy_verify_signals": [],
            }
        )
        print(
            f"[PDF {index}/{len(rows)}] "
            f"{'HIT' if cache_hit else 'FETCH'} {report_id} "
            f"{cached['excerpt_chars']} chars",
            flush=True,
        )
    return audit_items, failures


def _run_laya(
    items: Sequence[Mapping[str, Any]],
    *,
    label: str,
) -> list[dict[str, Any]]:
    from scripts import research_laya

    if not items:
        return []
    interpreter, model_dir = _laya_runtime()
    print(f"[Laya] {label}: {len(items)} reports", flush=True)
    with tempfile.NamedTemporaryFile(
        "w",
        suffix=".json",
        encoding="utf-8",
        newline="\n",
        delete=False,
    ) as handle:
        input_path = Path(handle.name)
        json.dump(
            {"schema": "report-audit-input-v1", "items": list(items)},
            handle,
            ensure_ascii=False,
        )
    try:
        args = SimpleNamespace(
            input=input_path,
            raw_root=input_path.parent,
            mode="report-audit",
            limit=None,
            target_industry=None,
            start=None,
            end=None,
        )
        report = research_laya.run(args, interpreter, model_dir)
    finally:
        input_path.unlink(missing_ok=True)
    print(f"[Laya] {label}: completed {report['count']}", flush=True)
    return report["rows"]


def _without_model_details(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "report_id": str(row.get("id") or row.get("report_id")),
        "published_at": row.get("published_at"),
        "broker": row.get("broker"),
        "title": row.get("title"),
        **{field: row.get(field) for field in FIELDS},
        "model_truncated": bool(row.get("model_truncated")),
    }


def _distribution(values: Sequence[int]) -> list[dict[str, Any]]:
    counts = Counter(values)
    total = len(values)
    return [
        {
            "evidence_score": score,
            "count": counts.get(score, 0),
            "share_pct": round(counts.get(score, 0) / total * 100.0, 2)
            if total
            else None,
        }
        for score in range(1, 6)
    ]


def _percentile(values: Sequence[float], fraction: float) -> float | None:
    if not values:
        return None
    if not 0.0 <= fraction <= 1.0:
        raise ValueError("percentile fraction must be between 0 and 1")
    ordered = sorted(float(value) for value in values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _raw_score_summary(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, float | int | None]:
    values = [float(row["evidence_raw_score"]) for row in rows]
    if not values:
        return {
            "count": 0,
            "min": None,
            "max": None,
            "median": None,
            "p80": None,
            "unique_rounded_3dp": 0,
        }
    return {
        "count": len(values),
        "min": round(min(values), 3),
        "max": round(max(values), 3),
        "median": round(_percentile(values, 0.5) or 0.0, 3),
        "p80": round(_percentile(values, 0.8) or 0.0, 3),
        "unique_rounded_3dp": len({round(value, 3) for value in values}),
    }


def _stable_fields(row: Mapping[str, Any]) -> dict[str, Any]:
    return {field: row.get(field) for field in FIELDS}


def _pick_extremes(
    rows: Sequence[Mapping[str, Any]],
    *,
    predicate,
    limit: int = 3,
) -> list[dict[str, Any]]:
    selected = [row for row in rows if predicate(int(row["evidence_score"]))]
    selected.sort(key=lambda row: (row["published_at"], row["report_id"]), reverse=True)
    return [
        {
            "report_id": row["report_id"],
            "title": row["title"],
            "published_at": row["published_at"],
            "broker": row["broker"],
            "evidence_score": row["evidence_score"],
        }
        for row in selected[:limit]
    ]


def _render_markdown(report: Mapping[str, Any]) -> str:
    lines = [
        f"# {report['industry']['sw_name']} Laya 研报体检",
        "",
        f"- 截止日：{report['as_of']}",
        f"- 最近 {report['lookback_trading_days']} 个交易日："
        f"{report['window']['start']}..{report['window']['end']}",
        f"- 申万二级：{report['industry']['sw_parent']} / "
        f"{report['industry']['sw_name']}（{report['industry']['sw_code']}）",
        f"- 匹配研报：{report['selection']['matched_count']} 篇",
        f"- 实际检查：{report['audit']['success_count']} 篇",
        f"- PDF/Laya 失败：{report['audit']['failure_count']} 篇",
        f"- 抽样规则：随机种子 {report['selection']['seed']}，最多 "
        f"{report['selection']['maximum']} 篇"
        if report["selection"]["mode"] == "random"
        else f"- 抽样规则：复用既有报告 ID，共 {report['selection']['selected_count']} 篇",
        "",
        "## evidence_score 分布",
        "",
        "| 分数 | 篇数 | 占比 |",
        "|---:|---:|---:|",
    ]
    for item in report["evidence_distribution"]:
        lines.append(
            f"| {item['evidence_score']} | {item['count']} | {item['share_pct']:.2f}% |"
        )
    raw = report["evidence_raw_score"]
    lines.extend(
        [
            "",
            "## evidence_raw_score 连续分",
            "",
            f"- 最小值：{raw['min']:.3f}",
            f"- 最大值：{raw['max']:.3f}",
            f"- 中位数：{raw['median']:.3f}",
            f"- 80% 分位数：{raw['p80']:.3f}",
            f"- 不同三位小数值：{raw['unique_rounded_3dp']}",
        ]
    )
    lines.extend(
        [
            "",
            "## 分类触发统计",
            "",
            f"- trend_direction：{report['categorical_counts']['trend_direction']}",
            f"- risk_alert=true：{report['categorical_counts']['risk_alert_true']}",
            f"- hit_policy_signal：{report['categorical_counts']['hit_policy_signal']}"
            "（本次未提供政策验证点，因此不作为有效性指标）",
            "",
            "## 双跑一致性",
            "",
            f"- 完全一致：{report['stability']['identical_count']}/"
            f"{report['stability']['sample_count']}",
            "",
            "| 研报ID | 标题 | 第一次 | 第二次 | 一致 |",
            "|---|---|---|---|---|",
        ]
    )
    for item in report["stability"]["items"]:
        lines.append(
            f"| {item['report_id']} | {item['title'].replace('|', '\\|')} | "
            f"{json.dumps(item['run_1'], ensure_ascii=False)} | "
            f"{json.dumps(item['run_2'], ensure_ascii=False)} | "
            f"{'是' if item['identical'] else '否'} |"
        )
    lines.extend(["", "## 最高分样例（5分，最多3篇）", ""])
    if report["extremes"]["highest"]:
        lines.extend(
            f"- {row['evidence_score']}分 | {row['published_at']} | "
            f"{row['title']} | {row['report_id']}"
            for row in report["extremes"]["highest"]
        )
    else:
        lines.append("- 无")
    lines.extend(["", "## 最低分样例（1-2分，最多3篇）", ""])
    if report["extremes"]["lowest"]:
        lines.extend(
            f"- {row['evidence_score']}分 | {row['published_at']} | "
            f"{row['title']} | {row['report_id']}"
            for row in report["extremes"]["lowest"]
        )
    else:
        lines.append("- 无")
    if report["audit"]["failures"]:
        lines.extend(["", "## 抽取失败", ""])
        lines.extend(
            f"- {row['report_id']} | {row['title']} | {row['error']}"
            for row in report["audit"]["failures"]
        )
    lines.extend(
        [
            "",
            "> 仅评估模型字段的稳定性与区分度，不代表研报准确率、投资收益或生产可用性。",
            "",
        ]
    )
    return "\n".join(lines)


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--sw-l2-name", default="电池")
    parser.add_argument("--raw-industry", default="电池")
    parser.add_argument("--lookback-trading-days", type=int, default=60)
    parser.add_argument("--max-reports", type=int, default=50)
    parser.add_argument("--stability-samples", type=int, default=5)
    parser.add_argument("--random-seed", type=int, default=20260829)
    parser.add_argument(
        "--reuse-report-ids-from",
        type=Path,
        help="health_report.json whose successful report IDs should be reused",
    )
    parser.add_argument("--run-label")
    parser.add_argument("--reports-dir", type=Path, default=REPORT_DIR)
    parser.add_argument("--pdf-cache-dir", type=Path, default=PDF_CACHE_DIR)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_ROOT)
    args = parser.parse_args()

    as_of = _parse_date(args.as_of)
    trading_dates = _trading_window(as_of, args.lookback_trading_days)
    industry = _sw_industry(args.sw_l2_name)
    matched, duplicate_count, unique_count = _collect_reports(
        args.reports_dir,
        raw_industry=args.raw_industry,
        window_start=trading_dates[0],
        window_end=trading_dates[-1],
    )
    if args.reuse_report_ids_from:
        wanted_ids = _reuse_report_ids(args.reuse_report_ids_from)
        matched_by_id = {str(row["report_id"]): row for row in matched}
        missing_ids = sorted(set(wanted_ids) - set(matched_by_id))
        if missing_ids:
            raise ValueError(
                f"reused report IDs are outside the local window: {missing_ids}"
            )
        selected = [matched_by_id[report_id] for report_id in wanted_ids]
        selection_mode = "reuse"
    else:
        selected = _sample_reports(
            matched,
            maximum=args.max_reports,
            seed=args.random_seed,
        )
        selection_mode = "random"
    print(
        f"window={trading_dates[0]}..{trading_dates[-1]} "
        f"matched_rows={len(matched)} unique={unique_count} "
        f"duplicates={duplicate_count} selected={len(selected)}",
        flush=True,
    )

    items, failures = _materialize_excerpts(
        selected,
        cache_dir=args.pdf_cache_dir,
        sw_industry=industry,
    )
    baseline = _run_laya(items, label="baseline")
    truncated = [str(row["id"]) for row in baseline if row.get("model_truncated")]
    failures.extend(
        {
            "report_id": report_id,
            "title": next(
                (
                    str(item["title"])
                    for item in items
                    if str(item["report_id"]) == report_id
                ),
                "",
            ),
            "error": "Laya output truncated",
        }
        for report_id in truncated
    )
    audit_rows = [_without_model_details(row) for row in baseline]
    audit_rows = [row for row in audit_rows if not row["model_truncated"]]
    if not audit_rows:
        raise ValueError("no successful report audits")

    evidence_distribution = _distribution(
        [int(row["evidence_score"]) for row in audit_rows]
    )
    raw_score_summary = _raw_score_summary(audit_rows)
    trend_counts = Counter(str(row["trend_direction"]) for row in audit_rows)
    categorical_counts = {
        "trend_direction": {
            key: trend_counts.get(key, 0) for key in ("恶化", "持平", "改善")
        },
        "risk_alert_true": sum(bool(row["risk_alert"]) for row in audit_rows),
        "hit_policy_signal": {
            "true": sum(bool(row["hit_policy_signal"]) for row in audit_rows),
            "false": sum(not bool(row["hit_policy_signal"]) for row in audit_rows),
        },
    }

    items_by_id = {str(item["report_id"]): item for item in items}
    eligible_ids = [
        str(row["report_id"])
        for row in audit_rows
        if str(row["report_id"]) in items_by_id
    ]
    rng = random.Random(args.random_seed)
    stability_ids = rng.sample(
        eligible_ids, min(args.stability_samples, len(eligible_ids))
    )
    stability_items = [items_by_id[report_id] for report_id in stability_ids]
    run_1 = _run_laya(stability_items, label="stability-run-1")
    run_2 = _run_laya(stability_items, label="stability-run-2")
    run_1_by_id = {str(row["id"]): row for row in run_1}
    run_2_by_id = {str(row["id"]): row for row in run_2}
    stability_rows = []
    for report_id in stability_ids:
        item = items_by_id[report_id]
        first = _stable_fields(run_1_by_id[report_id])
        second = _stable_fields(run_2_by_id[report_id])
        stability_rows.append(
            {
                "report_id": report_id,
                "title": item["title"],
                "run_1": first,
                "run_2": second,
                "identical": first == second,
                "run_1_truncated": bool(run_1_by_id[report_id]["model_truncated"]),
                "run_2_truncated": bool(run_2_by_id[report_id]["model_truncated"]),
            }
        )

    result = {
        "schema": "laya-report-health-v1",
        "research_only": True,
        "trade_execution": False,
        "gate_unlock": False,
        "production_allowed": False,
        "as_of": as_of.isoformat(),
        "lookback_trading_days": args.lookback_trading_days,
        "window": {
            "start": trading_dates[0],
            "end": trading_dates[-1],
            "trading_dates": trading_dates,
        },
        "industry": industry,
        "selection": {
            "raw_industry": args.raw_industry,
            "matched_count": len(matched),
            "unique_count": unique_count,
            "duplicate_count": duplicate_count,
            "maximum": args.max_reports,
            "selected_count": len(selected),
            "seed": args.random_seed,
            "mode": selection_mode,
            "reused_from": str(args.reuse_report_ids_from)
            if args.reuse_report_ids_from
            else None,
            "report_ids": [str(row["report_id"]) for row in selected],
        },
        "audit": {
            "success_count": len(audit_rows),
            "failure_count": len(failures),
            "failures": failures,
        },
        "evidence_distribution": evidence_distribution,
        "evidence_raw_score": raw_score_summary,
        "categorical_counts": categorical_counts,
        "stability": {
            "sample_count": len(stability_rows),
            "identical_count": sum(row["identical"] for row in stability_rows),
            "items": stability_rows,
        },
        "extremes": {
            "highest": _pick_extremes(audit_rows, predicate=lambda score: score == 5),
            "lowest": _pick_extremes(audit_rows, predicate=lambda score: score <= 2),
        },
        "reports": audit_rows,
    }

    output_dir = args.output_dir / (
        f"{as_of.isoformat()}_{result['industry']['sw_name']}"
        + (f"_{args.run_label}" if args.run_label else "")
    )
    json_path = output_dir / "health_report.json"
    md_path = output_dir / "health_report.md"
    details_path = output_dir / "audit_details.json"
    if json_path.exists() or md_path.exists() or details_path.exists():
        raise ValueError(f"refusing to overwrite existing health report: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(json_path, result)
    _write_json(details_path, {"reports": audit_rows})
    md_path.write_text(_render_markdown(result), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "complete",
                "report_count": len(audit_rows),
                "failure_count": len(failures),
                "evidence_distribution": evidence_distribution,
                "evidence_raw_score": raw_score_summary,
                "categorical_counts": categorical_counts,
                "stability_identical": f"{sum(row['identical'] for row in stability_rows)}/{len(stability_rows)}",
                "highest": result["extremes"]["highest"],
                "lowest": result["extremes"]["lowest"],
                "json": str(json_path),
                "markdown": str(md_path),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
