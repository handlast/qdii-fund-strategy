"""Generate research-only policy and US-QDII candidate tables.

This CLI is deliberately local-only. It consumes existing factor files and a
local fund catalog; it never invokes the daily fetcher, an LLM, or an order
path.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.research_candidates import (
    DEFAULT_PURCHASE_MAX_AGE_DAYS,
    build_candidates,
    load_factor_snapshot,
    load_fund_catalog,
    load_holdings_sector_map,
    load_purchase_status_csv,
    load_us_qdii_pool,
)

DATA = ROOT / "data"
RESULTS = ROOT / "results" / "research"
CONFIG = ROOT / "config"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate research-only fund candidates")
    parser.add_argument("--date", dest="target_date", default=date.today().isoformat())
    parser.add_argument("--catalog", type=Path, default=DATA / "fund_names.json")
    parser.add_argument("--factor-dir", type=Path, default=DATA / "factor" / "daily")
    parser.add_argument("--qdii-pool", type=Path, default=CONFIG / "us_qdii_candidate_pool.csv")
    parser.add_argument("--purchase-status-csv", type=Path)
    parser.add_argument("--holdings", type=Path, default=DATA / "reports" / "fund_holdings.csv")
    parser.add_argument("--purchase-max-age-days", type=int, default=DEFAULT_PURCHASE_MAX_AGE_DAYS)
    parser.add_argument("--output-dir", type=Path, default=RESULTS)
    return parser.parse_args()


def _write_rows(path: Path, rows: list[dict[str, object]]) -> None:
    fieldnames = [
        "fund_code",
        "fund_name",
        "share_class",
        "research_candidate_allowed",
        "purchase_status",
        "daily_purchase_limit",
        "purchase_as_of",
        "purchase_reason",
        "reasons",
        "warnings",
        "data_as_of",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    key: "; ".join(row[key]) if isinstance(row.get(key), list) else row.get(key, "")
                    for key in fieldnames
                }
            )


def _write_run_artifacts(output_dir: Path, payload: dict[str, object]) -> dict[str, str]:
    run_id = datetime.now(timezone.utc).strftime("research_candidates_%Y%m%dT%H%M%SZ")
    run_dir = output_dir / "runs"
    run_dir.mkdir(parents=True, exist_ok=True)
    summary_path = run_dir / f"{run_id}.json"
    events_dir = run_dir / "logs"
    events_dir.mkdir(parents=True, exist_ok=True)
    events_path = events_dir / f"{run_id}.jsonl"
    records = list(payload.get("issue_records") or [])
    if not records:
        records = [
            {
                "code": "RUN_OK",
                "severity": "info",
                "stage": "candidate_scan",
                "message": "候选扫描完成",
                "recoverable": False,
            }
        ]
    for record in records:
        record.setdefault("run_id", run_id)
        record.setdefault("timestamp", datetime.now(timezone.utc).replace(microsecond=0).isoformat())
    summary = dict(payload)
    summary.update(
        {
            "run_id": run_id,
            "summary_path": str(summary_path),
            "events_path": str(events_path),
        }
    )
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    events_path.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )
    return {"run_id": run_id, "summary_path": str(summary_path), "events_path": str(events_path)}


def _source_issue(path: Path | None, stage: str, exc: Exception | None = None) -> dict[str, object]:
    if path is None:
        return {
            "code": "SOURCE_MISSING",
            "severity": "warning",
            "stage": stage,
            "message": f"{stage} 未提供本地文件",
            "recoverable": True,
        }
    code = "SOURCE_MISSING" if isinstance(exc, FileNotFoundError) else "PARSE_FAILED"
    detail = str(exc) if exc else str(path)
    return {
        "code": code,
        "severity": "error",
        "stage": stage,
        "message": detail,
        "recoverable": True,
        "path": str(path),
    }


def main() -> int:
    args = _parse_args()
    try:
        target_date = date.fromisoformat(str(args.target_date))
    except ValueError as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False))
        return 2

    issues: list[dict[str, object]] = []
    try:
        funds = load_fund_catalog(args.catalog)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        funds = []
        issues.append(_source_issue(args.catalog, "fund_catalog", exc))

    snapshot = load_factor_snapshot(args.factor_dir, target_date)

    try:
        qdii_pool = load_us_qdii_pool(args.qdii_pool)
    except (OSError, ValueError, csv.Error) as exc:
        qdii_pool = {}
        issues.append(_source_issue(args.qdii_pool, "qdii_pool", exc))

    if args.purchase_status_csv is None:
        purchase_status: dict[str, dict[str, object]] = {}
        issues.append(_source_issue(None, "purchase_status"))
    else:
        try:
            purchase_status = load_purchase_status_csv(args.purchase_status_csv)
        except (OSError, ValueError, csv.Error) as exc:
            purchase_status = {}
            issues.append(_source_issue(args.purchase_status_csv, "purchase_status", exc))

    try:
        holdings_sector_map = load_holdings_sector_map(args.holdings)
    except (OSError, ValueError, csv.Error) as exc:
        holdings_sector_map = {}
        issues.append(_source_issue(args.holdings, "holdings_sector_mapping", exc))

    try:
        payload = build_candidates(
            target_date=target_date,
            factor_snapshot=snapshot,
            funds=funds,
            purchase_status=purchase_status,
            qdii_pool=qdii_pool,
            holdings_sector_map=holdings_sector_map,
            input_issue_records=issues,
            purchase_max_age_days=args.purchase_max_age_days,
        )
    except ValueError as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False))
        return 2

    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / f"research_candidates_{target_date.isoformat()}.json"
    policy_path = args.output_dir / f"policy_industry_candidates_{target_date.isoformat()}.csv"
    qdii_path = args.output_dir / f"us_qdii_candidates_{target_date.isoformat()}.csv"
    run_artifacts = _write_run_artifacts(args.output_dir, payload)
    payload = {**payload, **run_artifacts}
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_rows(policy_path, payload["policy_candidates"])
    _write_rows(qdii_path, payload["us_qdii_candidates"])
    print(
        json.dumps(
            {
                "status": payload["status"],
                "date": payload["date"],
                "policy_count": len(payload["policy_candidates"]),
                "us_qdii_count": len(payload["us_qdii_candidates"]),
                "json": str(json_path.relative_to(ROOT)),
                "policy_csv": str(policy_path.relative_to(ROOT)),
                "us_qdii_csv": str(qdii_path.relative_to(ROOT)),
                "issues": payload["issues"],
                "issue_records": payload["issue_records"],
                "run_id": payload["run_id"],
                "events_path": payload["events_path"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
