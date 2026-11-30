"""Build a retrospective, research-only ETF state from local snapshots.

The 14 calendar days include T and T-13. Policy counts include observed claims
from successfully validated probe records; ignition means presence, not a
positive investment assessment. Strength is the mean available 0-10 score,
or 0.0 when none is available. Inference and extraction were performed after
many publication dates: publication-date filtering alone does not establish
that the derived signals were actually available on a historical trading day.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import tempfile
from collections import Counter, defaultdict, deque
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
RESEARCH = ROOT / "data/research"
MARKET = ROOT / "reports/laya_finetune/full3000-unfreeze-v2/historical_market"
REGISTRY = RESEARCH / "unified_etf_registry.json"
STATE = RESEARCH / "etf_daily_state.jsonl"
COVERAGE = RESEARCH / "etf_daily_state.coverage.json"
PREDICTIONS = MARKET / "v2_all3000_predictions.jsonl"
PRICES = MARKET / "etf_market_sina/etf_close.csv"
SW_MAP = ROOT / "data/reports/industry_ths_map.json"
ETF_MAP = RESEARCH / "industry_etf_map.json"
EM_REPORTS = ROOT / "data/reports/industry_raw_json"
POLICY_DIR = RESEARCH / "persistent_store/views/policy_input"
POLICY_INPUTS = (
    POLICY_DIR / "policy.probe.v8_unique_results.aaeee1df87db53fe.jsonl",
    POLICY_DIR / "policy.probe.v7_results.d750f310e0920fb2.jsonl",
)


def read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open(encoding="utf-8-sig") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise ValueError(f"JSONL row is not an object: {path}")
                yield row


def parse_day(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def market_calendar(path: Path) -> tuple[list[date], dict[str, str]]:
    days: set[date] = set()
    names: dict[str, str] = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            day = parse_day(row.get("date"))
            code, name = row.get("etf_code", ""), row.get("etf_name", "")
            if day is None or not re.fullmatch(r"\d{6}", code) or not name:
                raise ValueError(f"invalid ETF calendar row: {row}")
            if code in names and names[code] != name:
                raise ValueError(f"inconsistent ETF name: {code}")
            days.add(day)
            names[code] = name
    if not days or len(names) != 27:
        raise ValueError(f"expected a nonempty calendar for 27 ETFs, got {len(names)}")
    return sorted(days), names


def validate_registry(payload: dict[str, Any], expected_count: int = 27) -> None:
    entries = payload.get("etfs")
    if not isinstance(entries, list) or len(entries) != expected_count:
        raise ValueError(f"registry must contain {expected_count} ETFs")
    codes: set[str] = set()
    aliases: dict[tuple[str, str], str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("ETF entry must be an object")
        code, name = entry.get("etf_code"), entry.get("etf_name")
        if not isinstance(code, str) or not re.fullmatch(r"\d{6}", code):
            raise ValueError(f"invalid ETF code: {code!r}")
        if code in codes or not isinstance(name, str) or not name.strip():
            raise ValueError(f"duplicate ETF code or invalid name: {code}")
        codes.add(code)
        for field in ("sw_names", "em_names", "policy_keywords"):
            values = entry.get(field)
            if not isinstance(values, list) or any(
                not isinstance(v, str) or not v.strip() for v in values
            ):
                raise ValueError(f"invalid {field}: {code}")
            if len(values) != len(set(values)):
                raise ValueError(f"duplicate {field}: {code}")
            for value in values:
                key = (field, value)
                if key in aliases and aliases[key] != code:
                    raise ValueError(f"conflicting {field} {value!r}: {code}")
                aliases[key] = code


def build_registry(names: dict[str, str]) -> dict[str, Any]:
    sw_map = json.loads(SW_MAP.read_text(encoding="utf-8"))["mapping"]
    etf_map = json.loads(ETF_MAP.read_text(encoding="utf-8"))
    em_names: set[str] = set()
    bad_files: list[str] = []
    for path in sorted(EM_REPORTS.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
            em_names.update(
                item["industryName"]
                for item in payload.get("items", [])
                if isinstance(item, dict) and isinstance(item.get("industryName"), str)
            )
        except (OSError, ValueError, AttributeError, TypeError):
            bad_files.append(str(path))

    candidates: dict[str, dict[str, set[str]]] = {
        field: defaultdict(set) for field in ("sw_names", "em_names", "policy_keywords")
    }
    for sw_name, item in sw_map.items():
        ths = etf_map.get(item.get("ths_code"), {})
        code = ths.get("code")
        if code not in names:
            continue
        candidates["sw_names"][sw_name].add(code)
        for label in (
            sw_name,
            item.get("ths_name"),
            ths.get("kw", "").replace("ETF", ""),
        ):
            if not isinstance(label, str) or not label.strip():
                continue
            if label in em_names:
                candidates["em_names"][label].add(code)
            keyword = re.sub(r"[ⅠⅡⅢ]+$", "", label.strip())
            if len(keyword) >= 2:
                candidates["policy_keywords"][keyword].add(code)
    # Include ETF aliases from the same THS mapping even if no SW row names them.
    for value in etf_map.values():
        code = value.get("code")
        keyword = str(value.get("kw") or "").replace("ETF", "").strip()
        if code in names and len(keyword) >= 2:
            candidates["policy_keywords"][keyword].add(code)

    entries = {
        code: {
            "etf_code": code,
            "etf_name": name,
            "sw_names": [],
            "em_names": [],
            "policy_keywords": [],
        }
        for code, name in sorted(names.items())
    }
    ambiguous: dict[str, dict[str, list[str]]] = {}
    for field, labels in candidates.items():
        ambiguous[field] = {}
        for label, codes in sorted(labels.items()):
            if len(codes) == 1:
                entries[next(iter(codes))][field].append(label)
            else:
                ambiguous[field][label] = sorted(codes)
    registry = {
        "schema": "unified-etf-registry-v1",
        "research_only": True,
        "ambiguous_aliases_excluded": ambiguous,
        "unreadable_em_files": bad_files,
        "etfs": list(entries.values()),
    }
    validate_registry(registry)
    return registry


def indexes(registry: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    sw = {name: e["etf_code"] for e in registry["etfs"] for name in e["sw_names"]}
    keywords = {
        name: e["etf_code"] for e in registry["etfs"] for name in e["policy_keywords"]
    }
    return sw, keywords


def policy_matches(target: str, keywords: dict[str, str]) -> set[str]:
    spans = []
    for keyword, code in keywords.items():
        for match in re.finditer(re.escape(keyword), target):
            spans.append((match.start(), match.end(), code))
    # ponytail: longest overlapping alias wins; use reviewed entity mapping if needed.
    chosen: list[tuple[int, int, str]] = []
    for start, end, code in sorted(spans, key=lambda x: (-(x[1] - x[0]), x[0], x[2])):
        if not any(
            start < other_end and other_start < end
            for other_start, other_end, _ in chosen
        ):
            chosen.append((start, end, code))
    return {code for _, _, code in chosen}


def collect_events(
    registry: dict[str, Any],
    predictions: Iterable[dict[str, Any]],
    policy_paths: Iterable[Path],
) -> tuple[
    dict[str, list[tuple[date, dict[str, Any]]]],
    dict[str, list[tuple[date, dict[str, Any]]]],
    dict[str, Any],
]:
    sw, keywords = indexes(registry)
    reports: dict[str, list[tuple[date, dict[str, Any]]]] = defaultdict(list)
    policies: dict[str, list[tuple[date, dict[str, Any]]]] = defaultdict(list)
    stats: dict[str, Any] = {
        "reports": {
            "total": 0,
            "matched": 0,
            "matched_etfs": [],
            "unmatched_names": {},
        },
        "policy": {
            "total_claims": 0,
            "matched_claims": 0,
            "eligible_claims": 0,
            "eligible_matched_claims": 0,
            "undated_eligible_claims": 0,
            "duplicate_claim_ids": 0,
            "matched_etfs": [],
            "missing_files": [],
        },
    }
    unmatched: Counter[str] = Counter()
    report_ids: set[str] = set()
    for row in predictions:
        stats["reports"]["total"] += 1
        report_id, day = (
            str(row.get("report_id") or ""),
            parse_day(row.get("published_at")),
        )
        if not report_id or report_id in report_ids or day is None:
            raise ValueError(f"invalid/duplicate report identity or date: {report_id}")
        report_ids.add(report_id)
        name = str(row.get("sw_name") or "")
        code = sw.get(name)
        if not code:
            unmatched[name] += 1
            continue
        pred = row.get("predicted") or {}
        evidence, risk, trend = (
            pred.get("evidence_raw_score"),
            pred.get("risk_true_probability"),
            pred.get("trend_direction"),
        )
        if (
            isinstance(evidence, bool)
            or not isinstance(evidence, (int, float))
            or not math.isfinite(evidence)
            or not 1 <= evidence <= 5
            or isinstance(risk, bool)
            or not isinstance(risk, (int, float))
            or not math.isfinite(risk)
            or not 0 <= risk <= 1
            or trend not in ("改善", "持平", "恶化")
        ):
            raise ValueError(f"invalid Laya prediction: {report_id}")
        reports[code].append((day, pred))
        stats["reports"]["matched"] += 1
    stats["reports"]["matched_etfs"] = sorted(reports)
    stats["reports"]["unmatched_names"] = dict(sorted(unmatched.items()))

    seen: set[str] = set()
    for path in policy_paths:
        if not path.is_file():
            stats["policy"]["missing_files"].append(str(path))
            continue
        for row in read_jsonl(path):
            claims = row.get("claims") if "claims" in row else [row]
            if not isinstance(claims, list):
                raise ValueError(f"policy claims must be a list: {path}")
            for claim in claims:
                if not isinstance(claim, dict):
                    raise ValueError(f"policy claim must be an object: {path}")
                claim_id = str(claim.get("claim_id") or "")
                if claim_id and claim_id in seen:
                    stats["policy"]["duplicate_claim_ids"] += 1
                    continue
                if claim_id:
                    seen.add(claim_id)
                stats["policy"]["total_claims"] += 1
                codes = policy_matches(str(claim.get("target_raw") or ""), keywords)
                stats["policy"]["matched_claims"] += bool(codes)
                record_status = (
                    row.get("status", "completed") if "claims" in row else "completed"
                )
                eligible = (
                    record_status == "completed"
                    and row.get("validation_ok", True) is True
                    and claim.get("status", "observed") == "observed"
                )
                if not eligible:
                    continue
                stats["policy"]["eligible_claims"] += 1
                stats["policy"]["eligible_matched_claims"] += bool(codes)
                day = parse_day(claim.get("published_at") or row.get("published_at"))
                if day is None:
                    stats["policy"]["undated_eligible_claims"] += 1
                    continue
                for code in codes:
                    policies[code].append((day, claim))
    stats["policy"]["matched_etfs"] = sorted(policies)
    return reports, policies, stats


def daily_rows(
    registry: dict[str, Any],
    days: Iterable[date],
    reports: dict[str, list[tuple[date, dict[str, Any]]]],
    policies: dict[str, list[tuple[date, dict[str, Any]]]],
) -> Iterable[dict[str, Any]]:
    days = sorted(set(days))
    for entry in registry["etfs"]:
        code = entry["etf_code"]
        sources = [
            sorted(reports.get(code, []), key=lambda item: item[0]),
            sorted(policies.get(code, []), key=lambda item: item[0]),
        ]
        windows: list[deque[tuple[date, dict[str, Any]]]] = [deque(), deque()]
        positions = [0, 0]
        for day in days:
            first = day - timedelta(days=13)
            for i in range(2):
                while (
                    positions[i] < len(sources[i])
                    and sources[i][positions[i]][0] <= day
                ):
                    windows[i].append(sources[i][positions[i]])
                    positions[i] += 1
                while windows[i] and windows[i][0][0] < first:
                    windows[i].popleft()
            report_rows = [item for _, item in windows[0]]
            policy_rows = [item for _, item in windows[1]]
            strengths = [item.get("strength_score") for item in policy_rows]
            strengths = [
                v
                for v in strengths
                if isinstance(v, (int, float))
                and not isinstance(v, bool)
                and math.isfinite(v)
                and 0 <= v <= 10
            ]
            count = len(report_rows)
            risk = max(
                (item["risk_true_probability"] for item in report_rows), default=None
            )
            yield {
                "date": day.isoformat(),
                "etf_code": code,
                "policy_ignited_14d": bool(policy_rows),
                "policy_strength_14d": sum(strengths) / len(strengths)
                if strengths
                else 0.0,
                "policy_claim_count_14d": len(policy_rows),
                "laya_report_count_14d": count,
                "laya_evidence_mean_14d": sum(
                    r["evidence_raw_score"] for r in report_rows
                )
                / count
                if count
                else None,
                "laya_trend_net_14d": sum(
                    (r["trend_direction"] == "改善") - (r["trend_direction"] == "恶化")
                    for r in report_rows
                )
                / count
                if count
                else None,
                "laya_risk_prob_max_14d": risk,
                "laya_risk_flag_005_14d": risk is not None and risk >= 0.05,
            }


def write_new(path: Path, text: str, *, replace: bool) -> None:
    if path.exists() and not replace:
        raise FileExistsError(f"refusing to overwrite {path}; use --replace")
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, encoding="utf-8", newline="\n", delete=False
    ) as handle:
        temporary = Path(handle.name)
        handle.write(text)
    try:
        if replace:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-registry", action="store_true")
    parser.add_argument(
        "--policy-claims",
        type=Path,
        action="append",
        help="override default policy JSONL paths",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="replace this script's existing output files",
    )
    args = parser.parse_args()
    outputs = [STATE, COVERAGE] + ([REGISTRY] if args.build_registry else [])
    if not args.replace and any(path.exists() for path in outputs):
        raise FileExistsError("output exists; use --replace to rebuild")
    days, names = market_calendar(PRICES)
    registry = (
        build_registry(names)
        if args.build_registry
        else json.loads(REGISTRY.read_text(encoding="utf-8"))
    )
    validate_registry(registry)
    if {e["etf_code"] for e in registry["etfs"]} != set(names):
        raise ValueError("registry ETF codes do not match the 27 price histories")
    reports, policies, coverage = collect_events(
        registry, read_jsonl(PREDICTIONS), args.policy_claims or POLICY_INPUTS
    )
    rows = list(daily_rows(registry, days, reports, policies))
    coverage.update(
        {
            "research_only": True,
            "publication_date_only": True,
            "retrospective_predictions_not_historical_availability": True,
            "policy_source_paths": [
                str(p) for p in (args.policy_claims or POLICY_INPUTS)
            ],
            "rows": len(rows),
            "start_date": days[0].isoformat(),
            "end_date": days[-1].isoformat(),
            "report_nonempty_rows": sum(
                row["laya_report_count_14d"] > 0 for row in rows
            ),
            "policy_nonempty_rows": sum(
                row["policy_claim_count_14d"] > 0 for row in rows
            ),
        }
    )
    if args.build_registry:
        write_new(
            REGISTRY,
            json.dumps(registry, ensure_ascii=False, indent=2) + "\n",
            replace=args.replace,
        )
    write_new(
        STATE,
        "".join(
            json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows
        ),
        replace=args.replace,
    )
    write_new(
        COVERAGE,
        json.dumps(coverage, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        replace=args.replace,
    )
    print(json.dumps(coverage, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
