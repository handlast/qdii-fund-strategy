"""Produce a research-only industry report/signal status without trading.

This entrypoint:
1. validates an exact SW level-one or level-two industry;
2. loads the five-day report window and the prior 60 trading days;
3. caches and extracts report PDF first-page excerpts;
4. runs the five fixed Laya audit questions; and
5. writes JSON and Markdown signal status only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.report_pdf_cache import (  # noqa: E402
    ReportPdfCacheError,
    ReportPdfTextCache,
    report_pdf_url,
)
from core.report_signal_policy import (  # noqa: E402
    DEFAULT_CONFIG_PATH,
    ReportSignalPolicyError,
    build_etf_metrics,
    evaluate_signal_state,
    load_signal_policy,
)
from scripts import research_laya  # noqa: E402


RAW_REPORTS_DIR = ROOT / "data" / "reports" / "industry_raw_json"
PDF_CACHE_DIR = ROOT / "data" / "reports" / "pdf_text_cache"
OUTPUT_DIR = ROOT / "reports" / "report_signals"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read JSON: {path}") from exc


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        dir=path.parent,
        encoding="utf-8",
        newline="\n",
        delete=False,
    ) as handle:
        temp_path = Path(handle.name)
        handle.write(text)
    try:
        os.replace(temp_path, path)
    finally:
        temp_path.unlink(missing_ok=True)


def _parse_as_of(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("--as-of must be YYYY-MM-DD") from exc


def _validate_sw_industry(
    *,
    level: str,
    code: str,
    name: str,
    parent: str | None,
) -> dict[str, str]:
    import akshare as ak

    normalized_code = code if "." in code else f"{code}.SI"
    if level == "l1":
        frame = ak.sw_index_first_info()
        match = frame[frame["行业代码"] == normalized_code]
        expected_parent = None
    else:
        if not parent:
            raise ValueError("--sw-parent is required for level-two industries")
        frame = ak.sw_index_second_info()
        match = frame[
            (frame["行业代码"] == normalized_code) & (frame["上级行业"] == parent)
        ]
        expected_parent = parent
    if len(match) != 1:
        raise ValueError(
            f"SW industry not found or ambiguous: level={level}, "
            f"code={normalized_code}, name={name}, parent={expected_parent}"
        )
    observed_name = str(match.iloc[0]["行业名称"]).strip()
    if observed_name != name:
        raise ValueError(
            f"SW industry name mismatch for {normalized_code}: "
            f"expected {name!r}, got {observed_name!r}"
        )
    return {
        "sw_level": level,
        "sw_code": normalized_code,
        "sw_name": observed_name,
        "sw_parent": expected_parent,
    }


def _load_policy(
    path: Path,
    *,
    published_at: str,
    sw_name: str,
) -> dict[str, Any]:
    payload = _read_json(path)
    if not isinstance(payload, Mapping) or payload.get("task_type") != "policy_parse":
        raise ValueError("policy file must contain the workflow-1 policy_parse JSON")
    valid_months = payload.get("valid_months")
    if isinstance(valid_months, bool) or not isinstance(valid_months, int):
        raise ValueError("policy valid_months must be an integer")
    if valid_months not in range(3, 13):
        raise ValueError("policy valid_months must be from 3 to 12")
    targets = payload.get("target_industries")
    if not isinstance(targets, list):
        raise ValueError("policy target_industries must be a list")
    matches = [
        item
        for item in targets
        if isinstance(item, Mapping) and item.get("sw_industry") == sw_name
    ]
    if len(matches) != 1:
        raise ValueError(
            f"policy target_industries must contain exactly one exact SW name {sw_name!r}"
        )
    signals = matches[0].get("verify_signals")
    if not isinstance(signals, list) or any(
        not isinstance(item, str) for item in signals
    ):
        raise ValueError("policy verify_signals must be a string list")
    return {
        "published_at": published_at,
        "valid_months": valid_months,
        "hardness_score": payload.get("hardness_score"),
        "policy_level": payload.get("policy_level"),
        "verify_signals": signals,
        "falsify_signals": matches[0].get("falsify_signals") or [],
    }


def _fetch_etf_history(etf_code: str, as_of: date) -> list[dict[str, Any]]:
    if not re.fullmatch(r"\d{6}", etf_code):
        raise ValueError("--etf-code must be a six-digit A-share ETF code")
    import akshare as ak

    start = as_of - timedelta(days=730)
    frame = ak.fund_etf_hist_em(
        symbol=etf_code,
        period="daily",
        start_date=start.strftime("%Y%m%d"),
        end_date=as_of.strftime("%Y%m%d"),
        adjust="",
    )
    if frame is None or frame.empty:
        raise ValueError(f"AKShare returned no ETF history for {etf_code}")
    records = frame.to_dict(orient="records")
    return [
        {
            "date": str(row.get("日期")),
            "pct_change_pct": row.get("涨跌幅"),
            "turnover_pct": row.get("换手率"),
        }
        for row in records
        if str(row.get("日期") or "") <= as_of.isoformat()
    ]


def _read_report_day(
    path: Path,
    *,
    expected_date: str,
    raw_industry: str,
) -> list[dict[str, Any]]:
    payload = _read_json(path)
    if not isinstance(payload, Mapping) or payload.get("date") != expected_date:
        raise ValueError(f"report file date mismatch: {path}")
    selected: list[dict[str, Any]] = []
    for item in payload.get("items") or []:
        if not isinstance(item, Mapping) or item.get("qtype") != 1:
            continue
        if item.get("industryName") != raw_industry:
            continue
        item_date = str(item.get("publishDate") or "")[:10]
        if item_date != expected_date:
            raise ValueError(
                f"report publishDate/date mismatch in {path}: "
                f"{item.get('infoCode')} -> {item_date}"
            )
        selected.append(dict(item))
    return selected


def _collect_report_windows(
    *,
    reports_dir: Path,
    raw_industry: str,
    trading_dates: list[str],
    config: Mapping[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, int], bool, list[str]]:
    current_days = int(config["confirmation"]["report_window_trading_days"])
    baseline_days = int(config["overheat"]["baseline_window_trading_days"])
    required_days = current_days + baseline_days
    if not trading_dates:
        return [], {}, False, ["insufficient_trading_history"]
    current_window = trading_dates[-current_days:]
    prior_window = (
        trading_dates[:-current_days][-baseline_days:]
        if len(trading_dates) >= current_days
        else []
    )
    counts: dict[str, int] = {}
    current_rows: list[dict[str, Any]] = []
    missing: list[str] = (
        [] if len(trading_dates) >= required_days else ["insufficient_trading_history"]
    )
    seen_ids: set[str] = set()
    for day in [*prior_window, *current_window]:
        path = reports_dir / f"{day}.json"
        if not path.is_file():
            missing.append(day)
            continue
        rows = _read_report_day(path, expected_date=day, raw_industry=raw_industry)
        counts[day] = len(rows)
        if day not in current_window:
            continue
        for row in rows:
            report_id = str(row.get("infoCode") or "").strip()
            title = str(row.get("title") or "").strip()
            if not report_id or not title:
                raise ValueError(f"invalid report identity/title in {path}")
            if report_id in seen_ids:
                raise ValueError(f"duplicate report across report days: {report_id}")
            seen_ids.add(report_id)
            current_rows.append(row)
    return current_rows, counts, not missing, missing


def _laya_runtime(checkpoint: Path | None = None) -> tuple[Path, Path]:
    local = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "FinResearch/laya"
    interpreter = Path(
        os.environ.get("LAYA_PYTHON", local / ".venv/Scripts/python.exe")
    )
    model_dir = checkpoint or Path(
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


def _audit_reports(
    raw_rows: list[dict[str, Any]],
    *,
    sw_industry: Mapping[str, Any],
    raw_industry: str,
    policy_signals: list[str],
    cache_dir: Path,
    timeout_seconds: int,
    checkpoint: Path | None = None,
    weights_sha256: str | None = None,
    model_metadata: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], bool]:
    if not raw_rows:
        return [], [], True
    cache = ReportPdfTextCache(cache_dir, timeout_seconds=timeout_seconds)
    audit_items: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for row in raw_rows:
        report_id = str(row["infoCode"])
        source_url = report_pdf_url(report_id)
        try:
            cached, _ = cache.get(report_id, source_url)
        except (OSError, ValueError, ReportPdfCacheError) as exc:
            failures.append(
                {
                    "report_id": report_id,
                    "title": str(row.get("title") or ""),
                    "error": str(exc),
                }
            )
            continue
        audit_items.append(
            {
                "report_id": report_id,
                "title": str(row["title"]),
                "excerpt": cached["excerpt"],
                "published_at": str(row["publishDate"])[:10],
                "broker": str(row.get("orgSName") or ""),
                "raw_industry": raw_industry,
                "sw_industry": sw_industry["sw_name"],
                "source_url": source_url,
                "policy_verify_signals": policy_signals,
            }
        )
    if not audit_items:
        return [], failures, False
    interpreter, model_dir = _laya_runtime(checkpoint)
    with tempfile.NamedTemporaryFile(
        "w",
        suffix=".json",
        encoding="utf-8",
        newline="\n",
        delete=False,
    ) as handle:
        input_path = Path(handle.name)
        json.dump(
            {"schema": "report-audit-input-v1", "items": audit_items},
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
        if checkpoint is None:
            report = research_laya.run(args, interpreter, model_dir)
        else:
            report = research_laya.run(
                args, interpreter, model_dir, weights_sha256=weights_sha256
            )
    finally:
        input_path.unlink(missing_ok=True)
    if model_metadata is not None:
        model_metadata.update(
            checkpoint=str(model_dir.resolve()),
            weights_sha256=report["weights_sha256"],
            inference_ran=True,
        )
    truncated = [row["id"] for row in report["rows"] if row.get("model_truncated")]
    if truncated:
        failures.extend(
            {"report_id": report_id, "title": "", "error": "Laya output truncated"}
            for report_id in truncated
        )
        return report["rows"], failures, False
    return report["rows"], failures, not failures


def _load_holding_audit(path: Path | None) -> list[dict[str, Any]]:
    if path is None:
        return []
    payload = _read_json(path)
    rows = (
        payload.get("rows", payload.get("items"))
        if isinstance(payload, Mapping)
        else payload
    )
    if not isinstance(rows, list):
        raise ValueError("holding audit must contain a rows/items list")
    output: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("holding audit row must be an object")
        item = dict(row)
        item["scope"] = "holding"
        item["published_at"] = item.get("published_at", item.get("date"))
        item["report_id"] = item.get("report_id", item.get("id"))
        if not item.get("holding_code"):
            raise ValueError("holding audit row requires holding_code")
        output.append(item)
    return output


def _render_markdown(
    result: Mapping[str, Any], reports: list[Mapping[str, Any]]
) -> str:
    confirm = result["confirmation"]
    overheat = result["overheat"]
    risk = result["risk"]
    lines = [
        f"# {result['industry']['sw_name']} 研报信号状态",
        "",
        f"- 截止日期：{result['as_of']}",
        f"- 申万层级：{result['industry']['sw_level'].upper()}",
        f"- 申万代码：{result['industry']['sw_code']}",
        f"- 对应ETF：{result['industry']['etf_code']}",
        f"- 信号状态：**{result['status']}**",
        f"- 建议动作：{result['action']}",
        f"- 原因代码：{', '.join(result['reason_codes']) or '无'}",
        "",
        "## 行情确认项",
        "",
        f"- 独立合格券商：{', '.join(confirm['independent_qualifying_brokers']) or '无'}",
        f"- ETF 近10交易日累计涨幅：{confirm['etf_10d_return_pct']}%",
        f"- 近5日平均换手率近1年分位：{confirm['turnover_5d_percentile']}%",
        "",
        "## 过热项",
        "",
        f"- 当前5日研报数：{overheat['current_5d_report_count']}",
        f"- 前60交易日均值：{overheat['prior_60d_daily_average']}",
        f"- 倍数：{overheat['count_multiple']}",
        f"- ETF过热：{overheat['etf_hot']}",
        "",
        "## 风控项",
        "",
    ]
    lines.extend(
        f"- {name}: {str(triggered).lower()}"
        for name, triggered in risk["checks"].items()
    )
    lines.extend(
        [
            "",
            "## 已审核研报",
            "",
            "| 日期 | 券商 | 标题 | 硬度 | 景气 | 政策命中 | 风险 |",
            "|---|---|---|---:|---|---|---|",
        ]
    )
    for row in reports:
        lines.append(
            "| {published_at} | {broker} | {title} | {evidence_score} | "
            "{trend_direction} | {hit_policy_signal} | {risk_alert} |".format(
                **{
                    "published_at": row.get("published_at") or row.get("date") or "",
                    "broker": row.get("broker") or "",
                    "title": str(row.get("title") or "").replace("|", "\\|"),
                    "evidence_score": row.get("evidence_score"),
                    "trend_direction": row.get("trend_direction"),
                    "hit_policy_signal": str(row.get("hit_policy_signal")).lower(),
                    "risk_alert": str(row.get("risk_alert")).lower(),
                }
            )
        )
    lines.extend(
        [
            "",
            "> research_only=true；trade_execution=false；gate_unlock=false；"
            "production_allowed=false。本文件只输出报告与信号状态，不执行实盘交易。",
            "",
        ]
    )
    return "\n".join(lines)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--as-of", required=True, help="decision cutoff date YYYY-MM-DD"
    )
    parser.add_argument("--sw-level", required=True, choices=("l1", "l2"))
    parser.add_argument("--sw-code", required=True)
    parser.add_argument("--sw-name", required=True)
    parser.add_argument("--sw-parent")
    parser.add_argument(
        "--report-industry", required=True, help="exact raw industry label"
    )
    parser.add_argument("--etf-code", required=True)
    parser.add_argument("--policy", type=Path, required=True)
    parser.add_argument("--policy-published-at", required=True)
    parser.add_argument("--reports-dir", type=Path, default=RAW_REPORTS_DIR)
    parser.add_argument("--pdf-cache-dir", type=Path, default=PDF_CACHE_DIR)
    parser.add_argument("--holding-audit", type=Path)
    parser.add_argument("--fund-state", type=Path)
    parser.add_argument("--max-reports", type=int, default=200)
    parser.add_argument("--pdf-timeout", type=int, default=30)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument(
        "--checkpoint", type=Path, help="local Laya checkpoint directory"
    )
    return parser.parse_args(argv)


def main() -> int:
    args = parse_args()

    try:
        checkpoint = args.checkpoint.resolve() if args.checkpoint else None
        model_metadata: dict[str, Any] = {
            "checkpoint": str(checkpoint) if checkpoint else None,
            "weights_sha256": None,
            "inference_ran": False,
        }
        if checkpoint is not None:
            with (checkpoint / "model.safetensors").open("rb") as weights:
                model_metadata["weights_sha256"] = hashlib.file_digest(
                    weights, "sha256"
                ).hexdigest()
        as_of = _parse_as_of(args.as_of)
        policy_date = _parse_as_of(args.policy_published_at)
        if policy_date > as_of:
            raise ValueError("--policy-published-at is after --as-of")
        if args.max_reports < 1:
            raise ValueError("--max-reports must be positive")
        if args.pdf_timeout < 1:
            raise ValueError("--pdf-timeout must be positive")
        config = load_signal_policy(args.config)
        sw_industry = _validate_sw_industry(
            level=args.sw_level,
            code=args.sw_code,
            name=args.sw_name,
            parent=args.sw_parent,
        )
        policy = _load_policy(
            args.policy,
            published_at=policy_date.isoformat(),
            sw_name=sw_industry["sw_name"],
        )
        etf_history = _fetch_etf_history(args.etf_code, as_of)
        metrics = build_etf_metrics(
            etf_history,
            as_of=as_of,
            policy_config=config,
        )
        current_rows, report_counts, report_coverage, missing = _collect_report_windows(
            reports_dir=args.reports_dir,
            raw_industry=args.report_industry,
            trading_dates=metrics["trading_dates"],
            config=config,
        )
        if len(current_rows) > args.max_reports:
            raise ValueError(
                f"current window has {len(current_rows)} reports, above "
                f"--max-reports {args.max_reports}; no silent truncation"
            )
        audit_rows, audit_failures, audit_complete = _audit_reports(
            current_rows,
            sw_industry=sw_industry,
            raw_industry=args.report_industry,
            policy_signals=policy["verify_signals"],
            cache_dir=args.pdf_cache_dir,
            timeout_seconds=args.pdf_timeout,
            checkpoint=checkpoint,
            weights_sha256=model_metadata["weights_sha256"],
            model_metadata=model_metadata,
        )
        reports = list(audit_rows) + _load_holding_audit(args.holding_audit)
        fund_risk = _read_json(args.fund_state) if args.fund_state else {}
        if not isinstance(fund_risk, Mapping):
            raise ValueError("fund-state root must be an object")
        state = {
            "as_of": as_of.isoformat(),
            "industry": {**sw_industry, "etf_code": args.etf_code},
            "policy": policy,
            "reports": reports,
            "report_counts_by_date": report_counts,
            "report_audit_complete": audit_complete,
            "etf_history": etf_history,
            "fund_risk": fund_risk,
        }
        result = evaluate_signal_state(state, policy_config=config)
        result["report_coverage"] = {
            "complete": report_coverage,
            "missing_trading_dates": missing,
        }
        result["report_audit"] = {
            "complete": audit_complete,
            "failure_count": len(audit_failures),
            "failures": audit_failures,
        }
        result["policy_verify_signals"] = policy["verify_signals"]
        result["audited_reports"] = audit_rows
        result["laya_model"] = model_metadata
        args.output_dir.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[^0-9A-Za-z_\-\u4e00-\u9fff]+", "_", sw_industry["sw_name"])
        stem = f"{as_of.isoformat()}_{slug}"
        json_path = args.output_dir / f"{stem}.json"
        md_path = args.output_dir / f"{stem}.md"
        if json_path.exists() or md_path.exists():
            raise ValueError(f"refusing to overwrite existing signal output: {stem}")
        _write_text_atomic(
            json_path,
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        )
        _write_text_atomic(md_path, _render_markdown(result, reports))
    except (ReportPdfCacheError, ReportSignalPolicyError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(f"{result['status']}: {sw_industry['sw_name']} -> {json_path}")
    print(f"markdown -> {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
