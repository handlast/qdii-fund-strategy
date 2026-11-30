#!/usr/bin/env python3
"""Stage bounded official NAV rows below ``D:\\tmp`` for offline audit only.

The command consumes an immutable official round and its derived payload
records.  It never fetches, repairs, sorts, fills, or promotes rows.  The
three-column CSVs are temporary evidence adapters, not production inputs.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Mapping


DEFAULT_CUTOFF = date(2021, 8, 5)
MIN_HISTORY_YEARS = 5.0
MIN_OBSERVATIONS = 1_260
MAX_GAP_DAYS = 45
CONTROLS = {
    "research_only": True,
    "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
    "gate_unlock": False,
    "optimization_allowed": False,
    "shadow_allowed": False,
    "production_allowed": False,
}

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from assemble_official_records import (  # noqa: E402
    extract_official_inception_date,
    load_raw_body,
)


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _canonical_hash(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _load_list(path: Path | None, label: str) -> list[dict[str, Any]]:
    if path is None:
        return []
    payload = _read_json(path)
    if isinstance(payload, Mapping):
        for key in ("records", "items", "targets", "coverage_records"):
            if key in payload:
                payload = payload[key]
                break
        else:
            if all(isinstance(value, Mapping) for value in payload.values()):
                payload = [dict(value, fund_code=key) for key, value in payload.items()]
            else:
                payload = [payload]
    if not isinstance(payload, list):
        raise ValueError(f"{label} must contain a list or records object")
    return [dict(item) for item in payload if isinstance(item, Mapping)]


def _normalize_code(value: object) -> str:
    text = str(value or "").strip()
    if text.isdigit() and len(text) <= 6:
        return text.zfill(6)
    return ""


def _parse_date(value: object) -> date | None:
    text = str(value or "").strip()[:10].replace("/", "-").replace(".", "-")
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _positive(value: object) -> bool:
    try:
        parsed = Decimal(str(value or "").strip())
    except (InvalidOperation, ValueError):
        return False
    return parsed.is_finite() and parsed > 0


def _valid_hash(value: object) -> bool:
    text = str(value or "").strip().lower()
    return len(text) == 64 and all(char in "0123456789abcdef" for char in text)


def _validate_target_codes(
    targets: list[dict[str, Any]], *record_lists: Iterable[Mapping[str, Any]]
) -> list[str]:
    codes = [_normalize_code(item.get("fund_code")) for item in targets]
    if any(not code for code in codes) or len(codes) != len(set(codes)):
        raise ValueError("manifest targets must contain unique six-digit fund codes")
    allowed = set(codes)
    for records in record_lists:
        outside = sorted(
            {
                _normalize_code(item.get("fund_code"))
                for item in records
                if _normalize_code(item.get("fund_code")) not in allowed
            }
        )
        if outside:
            raise ValueError(f"record code outside fixed manifest list: {outside}")
    return sorted(codes)


def _target_map(targets: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {_normalize_code(item.get("fund_code")): dict(item) for item in targets}


def _official_record_map(records: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for item in records:
        code = _normalize_code(item.get("fund_code"))
        if code:
            result[code] = dict(item)
    return result


def _payload_rows(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = payload.get("nav_rows")
    if isinstance(rows, list):
        return [dict(item) for item in rows if isinstance(item, Mapping)]
    collected: list[dict[str, Any]] = []
    for sheet in payload.get("sheets", []):
        if isinstance(sheet, Mapping):
            collected.extend(
                dict(item)
                for item in sheet.get("nav_rows", [])
                if isinstance(item, Mapping)
            )
    return collected


def _payload_body_is_verified(payload: Mapping[str, Any], body_root: Path) -> tuple[bool, str]:
    raw_path = str(payload.get("raw_body_path") or "").strip()
    declared = str(payload.get("raw_body_sha256") or "").strip().lower()
    if not raw_path or not _valid_hash(declared):
        return False, "PAYLOAD_BODY_HASH_MISSING"
    candidate = (body_root / raw_path.replace("\\", "/")).resolve()
    try:
        candidate.relative_to(body_root.resolve())
    except ValueError:
        return False, "PAYLOAD_BODY_PATH_ESCAPES_ROUND"
    if not candidate.is_file():
        return False, "PAYLOAD_BODY_MISSING"
    if _sha256(candidate) != declared:
        return False, "PAYLOAD_BODY_HASH_MISMATCH"
    return True, ""


def _extract_index_inception(
    index_path: Path | None,
    code: str,
) -> dict[str, str] | None:
    if index_path is None or not index_path.is_file():
        return None
    payload = _read_json(index_path)
    observations = payload.get("observations", []) if isinstance(payload, Mapping) else []
    round_root = index_path.parent.parent
    for observation in observations:
        if not isinstance(observation, Mapping):
            continue
        if (
            _normalize_code(observation.get("fund_code")) != code
            or observation.get("scope") != "fund_detail_candidate"
            or str(observation.get("status") or "").upper() != "PASS"
            or not observation.get("body_path")
        ):
            continue
        try:
            return extract_official_inception_date(
                load_raw_body(round_root, dict(observation)), observation
            )
        except (OSError, ValueError):
            return None
    return None


def qualify_targets(
    targets: list[dict[str, Any]],
    official_records: Iterable[Mapping[str, Any]],
    *,
    cutoff: date = DEFAULT_CUTOFF,
    index_path: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Apply the official inception-date pre-screen without touching pages."""

    records = _official_record_map(official_records)
    qualified: list[dict[str, Any]] = []
    rejected: dict[str, dict[str, Any]] = {}
    for target in sorted(targets, key=lambda item: _normalize_code(item.get("fund_code"))):
        code = _normalize_code(target.get("fund_code"))
        record = records.get(code, {})
        inception = _parse_date(
            record.get("inception_date")
            or record.get("share_class_inception_date")
            or record.get("fund_inception_date")
        )
        locator = str(
            record.get("inception_evidence_locator")
            or record.get("share_class_inception_evidence_locator")
            or "UNKNOWN"
        )
        locator_known = locator.strip().upper() not in {"", "UNKNOWN"}
        if inception is None or not locator_known:
            extracted = _extract_index_inception(index_path, code)
            if extracted:
                inception = _parse_date(extracted.get("inception_date"))
                locator = str(extracted.get("inception_evidence_locator") or locator)
                locator_known = locator.strip().upper() not in {"", "UNKNOWN"}
        base = {
            "fund_code": code,
            "fund_name": target.get("catalog_name") or target.get("fund_name") or "UNKNOWN",
            "inception_date": inception.isoformat() if inception else "UNKNOWN",
            "inception_evidence_locator": locator,
            "cutoff": cutoff.isoformat(),
        }
        if inception is None:
            rejected[code] = {
                **base,
                "qualification_status": "UNKNOWN",
                "reasons": ["INCEPTION_DATE_NOT_PROVEN"],
                **CONTROLS,
            }
        elif not locator_known:
            rejected[code] = {
                **base,
                "qualification_status": "UNKNOWN",
                "reasons": ["INCEPTION_EVIDENCE_LOCATOR_MISSING"],
                **CONTROLS,
            }
        elif inception > cutoff:
            rejected[code] = {
                **base,
                "qualification_status": "REJECTED",
                "reasons": ["HISTORY_SHORTER_THAN_THRESHOLD"],
                **CONTROLS,
            }
        else:
            qualified.append({
                **dict(target),
                **base,
                "qualification_status": "PASS",
                **CONTROLS,
            })
    return qualified, rejected


def _payloads_by_code(
    payloads: Iterable[Mapping[str, Any]],
    *,
    body_root: Path,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    errors: dict[str, dict[str, Any]] = {}
    for payload in payloads:
        code = _normalize_code(payload.get("fund_code"))
        if not code:
            continue
        if str(payload.get("parse_status") or "").upper() != "PASS":
            errors.setdefault(code, {"reasons": []})["reasons"].append("PAYLOAD_PARSE_NOT_PASS")
            continue
        verified, reason = _payload_body_is_verified(payload, body_root)
        if not verified:
            errors.setdefault(code, {"reasons": []})["reasons"].append(reason)
            continue
        rows = _payload_rows(payload)
        if not rows:
            errors.setdefault(code, {"reasons": []})["reasons"].append("NAV_ROWS_EMPTY")
            continue
        grouped.setdefault(code, []).append(dict(payload))
    return grouped, errors


def _validate_rows(payloads: Iterable[Mapping[str, Any]]) -> tuple[list[dict[str, str]], list[str]]:
    rows: list[dict[str, str]] = []
    reasons: list[str] = []
    previous: date | None = None
    seen: set[str] = set()
    for payload in payloads:
        for raw_row in _payload_rows(payload):
            parsed = _parse_date(raw_row.get("date"))
            if parsed is None:
                reasons.append("DATE_INVALID_OR_MISSING")
                continue
            date_text = parsed.isoformat()
            if date_text in seen:
                reasons.append("DATE_DUPLICATE")
            if previous is not None and parsed <= previous:
                reasons.append("DATE_NOT_STRICTLY_INCREASING")
            seen.add(date_text)
            previous = parsed
            unit = str(raw_row.get("unit_nav") or "").strip()
            acc = str(raw_row.get("acc_nav") or "").strip()
            if not _positive(unit):
                reasons.append("UNIT_NAV_NOT_FINITE_POSITIVE")
            if not _positive(acc):
                reasons.append("ACC_NAV_NOT_FINITE_POSITIVE")
            if unit and acc and _positive(unit) and _positive(acc):
                rows.append({"date": date_text, "unit_nav": unit, "acc_nav": acc})

    if not rows:
        reasons.append("NAV_ROWS_EMPTY")
        return rows, list(dict.fromkeys(reasons))
    if len(rows) < MIN_OBSERVATIONS:
        reasons.append("NAV_OBSERVATIONS_BELOW_MINIMUM")
    start = _parse_date(rows[0]["date"])
    end = _parse_date(rows[-1]["date"])
    if start is None or end is None:
        reasons.append("DATE_INVALID_OR_MISSING")
        return rows, list(dict.fromkeys(reasons))
    history_years = (end - start).days / 365.2425
    if history_years < MIN_HISTORY_YEARS:
        reasons.append("HISTORY_BELOW_MINIMUM")
    gaps = [
        (right - left).days
        for left, right in zip(
            (_parse_date(item["date"]) for item in rows),
            (_parse_date(item["date"]) for item in rows[1:]),
        )
        if left is not None and right is not None
    ]
    if gaps and max(gaps) > MAX_GAP_DAYS:
        reasons.append("MAX_DATE_GAP_EXCEEDS_THRESHOLD")
    return rows, list(dict.fromkeys(reasons))


def _pagination_reasons(payloads: Iterable[Mapping[str, Any]]) -> list[str]:
    """Reject a partial explicit page set without claiming missing rows."""

    totals: set[int] = set()
    pages: list[int] = []
    for payload in payloads:
        info = payload.get("pagination")
        if not isinstance(info, Mapping):
            continue
        raw_total = info.get("total_pages")
        raw_page = info.get("current_page")
        if not str(raw_total or "").isdigit():
            continue
        total = int(raw_total)
        if total < 1:
            continue
        totals.add(total)
        if not str(raw_page or "").isdigit() or int(raw_page) < 1:
            pages.append(0)
        else:
            pages.append(int(raw_page))
    reasons: list[str] = []
    if len(totals) > 1:
        reasons.append("PAGINATION_TOTAL_CONFLICT")
        return reasons
    if not totals:
        return reasons
    total = next(iter(totals))
    if 0 in pages:
        reasons.append("PAGINATION_PAGE_NUMBER_UNKNOWN")
        return reasons
    if len(pages) != len(set(pages)):
        reasons.append("PAGINATION_PAGE_DUPLICATE")
    expected = set(range(1, total + 1))
    if set(pages) != expected:
        reasons.append("PAGINATION_PAGE_MISSING")
    return reasons


def _select_payload_family(
    payloads: Iterable[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Select one independently valid route family without merging alternatives.

    A target may have both a download and a script series for the same
    history.  Concatenating them creates artificial duplicate or decreasing
    dates.  Pages from one scope remain composable; distinct scopes are
    validated independently and only a unique valid family is selected.
    Multiple valid families remain a fail-closed conflict.
    """
    payload_list = [dict(item) for item in payloads]
    grouped: dict[str, list[dict[str, Any]]] = {}
    for payload in payload_list:
        scope = str(payload.get("scope") or "").strip()
        route_id = str(payload.get("route_id") or "").strip()
        key = f"scope:{scope}" if scope else f"route:{route_id}"
        grouped.setdefault(key, []).append(dict(payload))
    if len(grouped) <= 1:
        return payload_list, []

    valid: list[list[dict[str, Any]]] = []
    for family in grouped.values():
        _rows, reasons = _validate_rows(family)
        reasons = list(reasons)
        reasons.extend(_pagination_reasons(family))
        if not reasons:
            valid.append(family)
    if len(valid) == 1:
        return valid[0], []
    if len(valid) > 1:
        return [], ["PAYLOAD_ROUTE_FAMILY_CONFLICT"]
    return payload_list, []


def _coverage_evidence(
    code: str,
    payloads: Iterable[Mapping[str, Any]],
    coverage_record: Mapping[str, Any] | None,
) -> dict[str, Any]:
    pagination = []
    for payload in payloads:
        info = payload.get("pagination")
        if isinstance(info, Mapping):
            pagination.append({
                "route_id": payload.get("route_id"),
                "total_pages": info.get("total_pages", "UNKNOWN"),
                "current_page": info.get("current_page", "UNKNOWN"),
                "page_locator": info.get("page_locator", "UNKNOWN"),
                "total_pages_locator": info.get("total_pages_locator", "UNKNOWN"),
                "termination_status": info.get("termination_status", "UNKNOWN"),
            })
    record_status = str((coverage_record or {}).get("status") or "UNKNOWN").upper()
    return {
        "fund_code": code,
        "official_record": dict(coverage_record) if coverage_record else None,
        "observed_pagination": pagination,
        "status": record_status if coverage_record else "UNKNOWN",
        "reason": "" if coverage_record else "OFFICIAL_COVERAGE_RECORD_MISSING",
        **CONTROLS,
    }


def stage_official_history(
    *,
    manifest_path: Path,
    payload_records_path: Path,
    official_records_path: Path,
    output_root: Path,
    transport_records_path: Path | None = None,
    coverage_records_path: Path | None = None,
    index_path: Path | None = None,
    body_root: Path | None = None,
    cutoff: date = DEFAULT_CUTOFF,
) -> dict[str, Any]:
    manifest = _read_json(manifest_path)
    if not isinstance(manifest, Mapping) or not isinstance(manifest.get("targets"), list):
        raise ValueError("manifest must contain a targets list")
    targets = [dict(item) for item in manifest["targets"] if isinstance(item, Mapping)]
    official_records = _load_list(official_records_path, "official_records")
    payloads = _load_list(payload_records_path, "official_payload_records")
    transports = _load_list(transport_records_path, "transport_records")
    coverage_records = _load_list(coverage_records_path, "coverage_records")
    codes = _validate_target_codes(targets, official_records, payloads, transports, coverage_records)
    target_by_code = _target_map(targets)
    if body_root is None:
        body_root = payload_records_path.parent.parent
    body_root = body_root.resolve()
    qualified, rejected = qualify_targets(
        targets,
        official_records,
        cutoff=cutoff,
        index_path=index_path,
    )
    qualified_codes = {item["fund_code"] for item in qualified}
    payloads_by_code, payload_errors = _payloads_by_code(payloads, body_root=body_root)
    staging_dir = output_root / "staging"
    staging_dir.mkdir(parents=True, exist_ok=False)
    staged: list[dict[str, Any]] = []
    coverage_output: list[dict[str, Any]] = []
    coverage_by_code = _official_record_map(coverage_records)
    official_by_code = _official_record_map(official_records)
    for code in codes:
        if code not in qualified_codes:
            continue
        candidate_payloads, family_reasons = _select_payload_family(
            payloads_by_code.get(code, [])
        )
        if family_reasons:
            rows, reasons = [], list(family_reasons)
        else:
            rows, reasons = _validate_rows(candidate_payloads)
            reasons.extend(_pagination_reasons(candidate_payloads))
        reasons.extend(payload_errors.get(code, {}).get("reasons", []))
        if reasons:
            rejected[code] = {
                "fund_code": code,
                "fund_name": target_by_code[code].get("catalog_name", "UNKNOWN"),
                "qualification_status": "PASS",
                "reasons": list(dict.fromkeys(reasons)),
                **CONTROLS,
            }
            continue
        csv_path = staging_dir / f"{code}.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=["date", "unit_nav", "acc_nav"],
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(rows)
        digest = _sha256(csv_path)
        payload_refs = [
            {
                "route_id": item.get("route_id"),
                "format": item.get("format", "UNKNOWN"),
                "raw_body_path": item.get("raw_body_path", "UNKNOWN"),
                "raw_body_sha256": item.get("raw_body_sha256", "UNKNOWN"),
                "field_observations": item.get("field_observations", []),
                "pagination": item.get("pagination", {}),
            }
            for item in candidate_payloads
        ]
        official = official_by_code.get(code, {})
        inception = _parse_date(
            official.get("inception_date")
            or official.get("share_class_inception_date")
            or target_by_code[code].get("inception_date")
        )
        sidecar = {
            "artifact_type": "OFFICIAL_RESEARCH_ONLY_NAV_STAGE",
            "schema_version": 1,
            "fund_code": code,
            "fund_name": target_by_code[code].get("catalog_name", "UNKNOWN"),
            "source_id": official.get("official_url") or "official_manager_round",
            "source_family": official.get("source_type") or "official_manager",
            "source_version": official.get("source_version", "UNKNOWN"),
            "source_url": official.get("official_url", "UNKNOWN"),
            "inception_date": inception.isoformat() if inception else "UNKNOWN",
            "inception_evidence_locator": official.get("inception_evidence_locator", "UNKNOWN"),
            "official_payload_refs": payload_refs,
            "columns": ["date", "unit_nav", "acc_nav"],
            "row_count": len(rows),
            "coverage_start": rows[0]["date"],
            "coverage_end": rows[-1]["date"],
            "nav_basis_used": "unit_nav",
            "acc_nav_research_only": True,
            "adjusted_nav_semantics_proven": False,
            "date_semantics": official.get("date_semantics", "UNKNOWN"),
            "currency": official.get("currency", "UNKNOWN"),
            "timezone": official.get("timezone", "UNKNOWN"),
            "license_status": official.get("license_status", "UNKNOWN"),
            "license_evidence_locator": official.get("license_evidence_locator", "UNKNOWN"),
            "sha256": digest,
            "csv_sha256": digest,
            "sha256_verified": True,
            "no_date_filling": True,
            "no_sidecar_repair": True,
            **CONTROLS,
        }
        sidecar_path = staging_dir / f"{code}.metadata.json"
        _write_json(sidecar_path, sidecar)
        staged.append({
            "fund_code": code,
            "fund_name": target_by_code[code].get("catalog_name", "UNKNOWN"),
            "csv_path": str(csv_path),
            "sidecar_path": str(sidecar_path),
            "csv_sha256": digest,
            "sidecar_sha256": _sha256(sidecar_path),
            "row_count": len(rows),
            "coverage_start": rows[0]["date"],
            "coverage_end": rows[-1]["date"],
            **CONTROLS,
        })
    for code in codes:
        coverage_output.append(
            _coverage_evidence(code, payloads_by_code.get(code, []), coverage_by_code.get(code))
        )
    transport_by_code = _official_record_map(transports)
    transport_output = [
        dict(transport_by_code.get(code, {
            "fund_code": code,
            "status": "UNKNOWN",
            "reason": "TRANSPORT_RECORD_MISSING",
        }))
        for code in codes
    ]
    _write_json(output_root / "transport_records.json", transport_output)
    _write_json(output_root / "coverage_records.json", coverage_output)
    _write_json(output_root / "coverage_evidence.json", coverage_output)
    _write_json(output_root / "rejected.json", rejected)
    _write_json(output_root / "qualification.json", {
        "cutoff": cutoff.isoformat(),
        "target_count": len(codes),
        "qualified_codes": sorted(qualified_codes),
        "rejected": rejected,
        **CONTROLS,
    })
    input_paths = [manifest_path, payload_records_path, official_records_path]
    input_paths.extend(path for path in (transport_records_path, coverage_records_path, index_path) if path)
    input_inventory = [
        {"path": str(path), "sha256": _sha256(path)}
        for path in input_paths
        if path.is_file()
    ]
    stable_staged = [
        {key: item.get(key) for key in (
            "fund_code", "csv_sha256", "sidecar_sha256", "row_count",
            "coverage_start", "coverage_end",
        )}
        for item in staged
    ]
    summary: dict[str, Any] = {
        "artifact_type": "OFFICIAL_RESEARCH_ONLY_NAV_HISTORY_STAGE",
        "schema_version": 1,
        "manifest_sha256": _sha256(manifest_path),
        "input_files": input_inventory,
        "target_count": len(codes),
        "qualified_count": len(qualified),
        "staged_count": len(staged),
        "rejected_count": len(rejected),
        "staged_hash": _canonical_hash(stable_staged),
        "qualification_status": (
            "READY_FOR_OFFICIAL_HISTORY_STAGE"
            if len(staged) else "BLOCKED_NO_OFFICIAL_HISTORY_STAGE"
        ),
        "research_only_cohort_status": (
            "READY_FOR_RESEARCH" if len(staged) >= 50 else "BLOCKED_INSUFFICIENT_ACCEPTED_COHORT"
        ),
        "repository_writes": [],
        **CONTROLS,
    }
    summary["result_hash"] = _canonical_hash(summary)
    _write_json(output_root / "summary.json", summary)
    return summary


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--payload-records", type=Path, required=True)
    parser.add_argument("--official-records", type=Path, required=True)
    parser.add_argument("--transport-records", type=Path)
    parser.add_argument("--coverage-records", type=Path)
    parser.add_argument("--index", type=Path)
    parser.add_argument("--body-root", type=Path)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--inception-cutoff", default=DEFAULT_CUTOFF.isoformat())
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    cutoff = _parse_date(args.inception_cutoff)
    if cutoff is None:
        print("invalid --inception-cutoff", file=sys.stderr)
        return 2
    output_root = args.output_root.resolve()
    if output_root.exists():
        if any(output_root.iterdir()):
            print(f"refusing to overwrite non-empty output root: {output_root}", file=sys.stderr)
            return 2
    else:
        output_root.mkdir(parents=True, exist_ok=False)
    if sys.platform.startswith("win"):
        try:
            output_root.relative_to(Path(r"D:\tmp").resolve())
        except ValueError:
            print("official staging output must be below D:\\tmp", file=sys.stderr)
            return 2
    try:
        result = stage_official_history(
            manifest_path=args.manifest,
            payload_records_path=args.payload_records,
            official_records_path=args.official_records,
            transport_records_path=args.transport_records,
            coverage_records_path=args.coverage_records,
            index_path=args.index,
            body_root=args.body_root,
            output_root=output_root,
            cutoff=cutoff,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"official NAV staging failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
