#!/usr/bin/env python3
"""Build a bounded, research-only QDII NAV history staging round.

This script orchestrates the NAV source harvester.  It never modifies
``data/**`` or ``results/**`` and never promotes a response to an approved or
adjusted NAV source.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import subprocess
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable, Mapping


ROOT = Path(__file__).resolve().parents[1]
HARVESTER = ROOT / ".agents" / "skills" / "nav-source-harvester" / "scripts" / "batch_fetch.py"
DEFAULT_NAMES = ROOT / "data" / "fund_names.json"
DEFAULT_UNIVERSE = ROOT / "data" / "historical" / "funds_universe.csv"
DEFAULT_NAV_DIR = ROOT / "data" / "historical" / "nav"
EASTMONEY_HOST = "fund.eastmoney.com"
SOURCE_ID = "eastmoney.fund_pingzhongdata_js"
MAX_BATCH_SIZE = 50
# The research lane uses the earliest source-captured unit-NAV history. It
# requires one valid observation, not a hard lookback period or row count.
MIN_HISTORY_YEARS = 0.0
MIN_OBSERVATIONS = 1
MAX_GAP_DAYS = 45
RESEARCH_BASIS = "unit_nav_unadjusted_research_only"
CONTROLS = {
    "research_only": True,
    "backtest_credibility": "BACKTEST_CREDIBILITY_BLOCKED",
    "gate_unlock": False,
    "optimization_allowed": False,
    "shadow_allowed": False,
    "production_allowed": False,
}

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

INTERFACE_PARSER = {
    "format": "javascript_assignments",
    "fund_code_assignment": "fS_code",
    "array_field_map": {
        "Data_netWorthTrend": {
            "nav_field": "unit_nav",
            "date_field": "x",
            "value_field": "y",
        },
        "Data_ACWorthTrend": {
            "nav_field": "acc_nav",
            "date_index": 0,
            "value_index": 1,
        },
    },
}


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


def _normalize_code(value: object) -> str:
    text = str(value or "").strip()
    if not text.isdigit() or len(text) > 6:
        return ""
    return text.zfill(6)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _validate_output_root(path: Path) -> Path:
    resolved = path.resolve()
    if sys.platform.startswith("win"):
        allowed = Path(r"D:\tmp").resolve()
        try:
            resolved.relative_to(allowed)
        except ValueError as exc:
            raise ValueError(f"output root must be below {allowed}") from exc
    if resolved.exists():
        if any(resolved.iterdir()):
            raise ValueError(f"output root must be new and empty: {resolved}")
    else:
        resolved.mkdir(parents=True, exist_ok=False)
    return resolved


def _read_fund_names(path: Path) -> dict[str, str]:
    payload = _read_json(path)
    if not isinstance(payload, Mapping):
        raise ValueError(f"fund names must be an object: {path}")
    result: dict[str, str] = {}
    for raw_code, raw_name in payload.items():
        code = _normalize_code(raw_code)
        name = str(raw_name or "").strip()
        if code and name and "QDII" in name.upper():
            result[code] = name
    return result


def _read_universe_names(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    result: dict[str, str] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            code = _normalize_code(row.get("fund_code") or row.get("code"))
            name = str(row.get("fund_name") or row.get("name") or "").strip()
            if code and name and "QDII" in name.upper():
                result[code] = name
    return result


def _local_hint(nav_dir: Path, code: str) -> dict[str, Any]:
    """Record local facts for audit context; never use them to fill a gap."""

    path = nav_dir / f"{code}.csv"
    sidecar = nav_dir / f"{code}.metadata.json"
    result: dict[str, Any] = {
        "csv_exists": path.is_file(),
        "csv_sha256": _sha256(path) if path.is_file() else None,
        "sidecar_exists": sidecar.is_file(),
        "sidecar_sha256": _sha256(sidecar) if sidecar.is_file() else None,
        "rows": 0,
        "coverage_start": None,
        "coverage_end": None,
    }
    if not path.is_file():
        return result
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        dates = sorted(
            date.fromisoformat(str(row.get("date") or "")[:10])
            for row in rows
            if str(row.get("date") or "")
        )
    except (OSError, UnicodeError, csv.Error, ValueError):
        return result
    result["rows"] = len(rows)
    if dates:
        result["coverage_start"] = dates[0].isoformat()
        result["coverage_end"] = dates[-1].isoformat()
        result["coverage_years"] = round((dates[-1] - dates[0]).days / 365.2425, 6)
    return result


def discover_qdii_candidates(
    names_path: Path = DEFAULT_NAMES,
    universe_path: Path = DEFAULT_UNIVERSE,
    nav_dir: Path = DEFAULT_NAV_DIR,
) -> list[dict[str, Any]]:
    """Return the finite, explicitly named QDII inventory in stable order."""

    names = _read_fund_names(names_path)
    universe_names = _read_universe_names(universe_path)
    codes = sorted(set(names) | set(universe_names))
    candidates: list[dict[str, Any]] = []
    for code in codes:
        name = universe_names.get(code) or names.get(code) or "UNKNOWN"
        sources = []
        if code in names:
            sources.append(str(names_path))
        if code in universe_names:
            sources.append(str(universe_path))
        candidates.append(
            {
                "fund_code": code,
                "fund_name": name,
                "name_sources": sorted(sources),
                "local_hint": _local_hint(nav_dir, code),
            }
        )
    return candidates


def rank_candidates(candidates: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Order candidates using local history only as a screening hint.

    Local rows and dates make a useful deterministic transport priority, but
    they never establish official identity, source semantics, or readiness.
    Missing/invalid hints sort after valid hints and ties remain code-stable.
    """

    def number(value: object, default: float = -1.0) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return default
        return parsed if math.isfinite(parsed) else default

    def key(item: Mapping[str, Any]) -> tuple[float, float, str]:
        hint = item.get("local_hint")
        hint = hint if isinstance(hint, Mapping) else {}
        return (
            -number(hint.get("coverage_years")),
            -number(hint.get("rows")),
            str(item.get("fund_code") or ""),
        )

    return [dict(item) for item in sorted(candidates, key=key)]


def select_batch(
    candidates: list[dict[str, Any]], *, batch_index: int, batch_size: int
) -> list[dict[str, Any]]:
    if batch_index < 0:
        raise ValueError("batch_index must be non-negative")
    if batch_size < 1 or batch_size > MAX_BATCH_SIZE:
        raise ValueError(f"batch_size must be between 1 and {MAX_BATCH_SIZE}")
    ordered = rank_candidates(candidates)
    start = batch_index * batch_size
    selected = ordered[start : start + batch_size]
    if not selected:
        raise ValueError(
            f"batch_index {batch_index} has no candidates; inventory has {len(ordered)}"
        )
    return selected


def build_manifest(
    selected: list[dict[str, Any]], *, run_id: str, inventory_hash: str
) -> dict[str, Any]:
    targets = []
    for candidate in selected:
        code = str(candidate["fund_code"])
        targets.append(
            {
                "target_id": f"{code}:eastmoney_pingzhongdata",
                "fund_code": code,
                "fund_name": candidate["fund_name"],
                "share_class": "UNKNOWN",
                "source_kind": "vendor_public_application",
                "source_id": SOURCE_ID,
                "url": f"https://{EASTMONEY_HOST}/pingzhongdata/{code}.js",
                "allowed_hosts": [EASTMONEY_HOST],
                "requested_fields": ["date", "unit_nav"],
                "return_basis_requested": RESEARCH_BASIS,
                "interface_parser": INTERFACE_PARSER,
            }
        )
    return {
        "run_id": run_id,
        "scope": "discovery_only",
        "return_basis_requested": RESEARCH_BASIS,
        "selection_basis": "explicit_QDII_name_inventory_sorted_by_fund_code",
        "candidate_inventory_sha256": inventory_hash,
        "max_targets": len(targets),
        "targets": targets,
        **CONTROLS,
    }


def _parse_date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


def _parse_positive(value: object) -> Decimal | None:
    try:
        parsed = Decimal(str(value or "").strip())
    except (InvalidOperation, ValueError):
        return None
    if not parsed.is_finite() or parsed <= 0:
        return None
    return parsed


def _valid_hash(value: object) -> bool:
    text = str(value or "").strip().lower()
    return len(text) == 64 and all(char in "0123456789abcdef" for char in text)


def _unit_observations(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        dict(item)
        for item in (record.get("interface_observations") or [])
        if isinstance(item, Mapping) and item.get("nav_field") == "unit_nav"
    ]


def _stage_rejection(
    record: Mapping[str, Any] | None, *, code: str, reasons: list[str]
) -> dict[str, Any]:
    return {
        "fund_code": code,
        "transport_outcome": record.get("outcome") if record else None,
        "http_status": record.get("http_status") if record else None,
        "body_sha256": record.get("body_sha256") if record else None,
        "interface_status": record.get("interface_observation_status") if record else None,
        "unit_observation_count": len(_unit_observations(record or {})),
        "reasons": list(dict.fromkeys(reasons)),
        **CONTROLS,
    }


def _validate_observations(
    record: Mapping[str, Any] | None, *, code: str
) -> tuple[list[dict[str, str]], dict[str, Any] | None]:
    if record is None:
        return [], _stage_rejection(None, code=code, reasons=["FETCH_RECORD_MISSING"])

    reasons: list[str] = []
    body_hash = str(record.get("body_sha256") or "").lower()
    if record.get("outcome") not in {"FETCHED_HOST_VERIFIED", "FETCHED_HOST_UNVERIFIED"}:
        reasons.append("TRANSPORT_NOT_SUCCESS")
    if record.get("outcome") != "FETCHED_HOST_VERIFIED":
        reasons.append("FINAL_HOST_NOT_VERIFIED")
    if record.get("http_status") != 200:
        reasons.append("HTTP_STATUS_NOT_200")
    if not _valid_hash(body_hash):
        reasons.append("BODY_SHA256_MISSING_OR_INVALID")
    if record.get("interface_response_hash_status") != "VERIFIED":
        reasons.append("RESPONSE_HASH_NOT_VERIFIED")
    raw_response_hashes = record.get("interface_response_sha256")
    if isinstance(raw_response_hashes, list):
        response_hashes = {
            str(value).strip().lower() for value in raw_response_hashes if value
        }
    else:
        response_hashes = {str(raw_response_hashes or "").strip().lower()}
    if body_hash not in response_hashes:
        reasons.append("RESPONSE_HASH_DOES_NOT_MATCH_BODY")
    if record.get("interface_observation_status") != "INTERFACE_EXPLICIT_OBSERVED":
        reasons.append("INTERFACE_NOT_EXPLICITLY_OBSERVED")

    observations = _unit_observations(record)
    rows: list[dict[str, str]] = []
    previous: date | None = None
    for observation in observations:
        observation_code = _normalize_code(observation.get("fund_code"))
        if observation_code != code:
            reasons.append("OBSERVATION_FUND_CODE_MISMATCH")
        if observation.get("observation_status") != "INTERFACE_EXPLICIT_OBSERVED":
            reasons.append("OBSERVATION_STATUS_NOT_EXPLICIT")
        if str(observation.get("response_sha256") or "").lower() != body_hash:
            reasons.append("OBSERVATION_RESPONSE_HASH_MISMATCH")
        if not str(observation.get("raw_field_name") or "").startswith(
            "Data_netWorthTrend."
        ):
            reasons.append("UNIT_NAV_FIELD_LOCUS_UNEXPECTED")
        parsed_date = _parse_date(observation.get("date"))
        parsed_value = _parse_positive(observation.get("raw_value"))
        if parsed_date is None:
            reasons.append("DATE_INVALID_OR_MISSING")
            continue
        if parsed_value is None:
            reasons.append("NAV_NOT_FINITE_POSITIVE")
            continue
        if previous is not None and parsed_date <= previous:
            reasons.append("DATE_NOT_STRICTLY_INCREASING")
        previous = parsed_date
        rows.append(
            {
                "date": parsed_date.isoformat(),
                "unit_nav": str(observation.get("raw_value")).strip(),
            }
        )

    if not rows:
        reasons.append("UNIT_NAV_OBSERVATIONS_EMPTY")
    if len(rows) < MIN_OBSERVATIONS:
        reasons.append("NAV_OBSERVATIONS_BELOW_MINIMUM")
    parsed_dates = [_parse_date(row["date"]) for row in rows]
    if parsed_dates and all(value is not None for value in parsed_dates):
        valid_dates = [value for value in parsed_dates if value is not None]
        history_years = ((valid_dates[-1] - valid_dates[0]).days + 1) / 365.2425
        max_gap = max(
            (right - left).days for left, right in zip(valid_dates, valid_dates[1:])
        ) if len(valid_dates) > 1 else 0
    else:
        history_years = 0.0
        max_gap = 0
    if history_years < MIN_HISTORY_YEARS:
        reasons.append("HISTORY_BELOW_MINIMUM")
    if max_gap > MAX_GAP_DAYS:
        reasons.append("MAX_DATE_GAP_EXCEEDS_THRESHOLD")

    diagnostics = {
        "fund_code": code,
        "body_sha256": body_hash,
        "unit_observation_count": len(rows),
        "coverage_start": rows[0]["date"] if rows else None,
        "coverage_end": rows[-1]["date"] if rows else None,
        "coverage_years": round(history_years, 6),
        "max_gap_days": max_gap,
        "reasons": list(dict.fromkeys(reasons)),
        **CONTROLS,
    }
    if reasons:
        return rows, diagnostics
    return rows, None


def _stage_sidecar(
    *,
    code: str,
    name: str,
    csv_path: Path,
    rows: list[dict[str, str]],
    record: Mapping[str, Any],
) -> dict[str, Any]:
    digest = _sha256(csv_path)
    response_hash = str(record.get("body_sha256") or "").lower()
    observations = _unit_observations(record)
    metadata: dict[str, Any] = {
        "artifact_type": "QDII_RESEARCH_ONLY_NAV_STAGE",
        "schema_version": 1,
        "fund_code": code,
        "fund_name": name,
        "source_id": SOURCE_ID,
        "source_family": "public_aggregator",
        "source_version": "pingzhongdata/Data_netWorthTrend",
        "source_url": record.get("final_url"),
        "retrieved_at_utc": record.get("retrieved_at_utc"),
        "response_sha256": response_hash,
        "interface_response_sha256": [response_hash],
        "interface_observation_status": "INTERFACE_EXPLICIT_OBSERVED",
        "interface_observed_research_only": True,
        "interface_observation_count": len(observations),
        "interface_unique_date_count": len({row["date"] for row in rows}),
        "interface_date_start": rows[0]["date"],
        "interface_date_end": rows[-1]["date"],
        "interface_field_map": {
            "Data_netWorthTrend.y": "unit_nav",
            "Data_ACWorthTrend.[1]": "acc_nav",
        },
        "interface_observations": observations,
        "columns": ["date", "unit_nav"],
        "coverage_start": rows[0]["date"],
        "coverage_end": rows[-1]["date"],
        "row_count": len(rows),
        "nav_basis_used": "unit_nav",
        "return_basis": RESEARCH_BASIS,
        "date_semantics": "UNKNOWN",
        "currency": "UNKNOWN",
        "timezone": "UNKNOWN",
        "license_status": "UNKNOWN",
        "source_evidence_status": "not_proven",
        "source_approval_status": "not_approved",
        "adjusted_nav_semantics_proven": False,
        "acc_nav_research_only": False,
        "sha256": digest,
        "csv_sha256": digest,
        "sha256_verified": True,
        "no_date_filling": True,
        "no_sidecar_repair": True,
        **CONTROLS,
    }
    sidecar_path = csv_path.with_name(f"{code}.metadata.json")
    _write_json(sidecar_path, metadata)
    return metadata


def _records_from_fetch_roots(fetch_roots: Iterable[Path]) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    for fetch_root in fetch_roots:
        records_payload = _read_json(fetch_root / "fetch_records.json")
        if not isinstance(records_payload, list):
            raise ValueError(f"fetch_records.json must contain a list: {fetch_root}")
        for record in records_payload:
            if not isinstance(record, Mapping):
                continue
            code = _normalize_code(record.get("fund_code"))
            if not code:
                continue
            if code in records:
                raise ValueError(f"duplicate fetch record across rounds: {code}")
            records[code] = dict(record)
    return records


def stage_records(
    fetch_root: Path | Iterable[Path],
    staging_root: Path,
    candidates: list[dict[str, Any]],
) -> dict[str, Any]:
    staging_root.mkdir(parents=True, exist_ok=False)
    fetch_roots = [fetch_root] if isinstance(fetch_root, Path) else list(fetch_root)
    records = _records_from_fetch_roots(fetch_roots)
    staged: list[dict[str, Any]] = []
    rejected: dict[str, dict[str, Any]] = {}
    for candidate in sorted(candidates, key=lambda item: str(item["fund_code"])):
        code = str(candidate["fund_code"])
        record = records.get(code)
        rows, rejection = _validate_observations(record, code=code)
        if rejection is not None:
            rejected[code] = {
                **rejection,
                "fund_name": candidate["fund_name"],
            }
            continue
        csv_path = staging_root / f"{code}.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["date", "unit_nav"], lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        sidecar = _stage_sidecar(
            code=code,
            name=str(candidate["fund_name"]),
            csv_path=csv_path,
            rows=rows,
            record=record or {},
        )
        staged.append(
            {
                "fund_code": code,
                "fund_name": candidate["fund_name"],
                "csv_path": str(csv_path),
                "sidecar_path": str(csv_path.with_name(f"{code}.metadata.json")),
                "csv_sha256": sidecar["sha256"],
                "sidecar_sha256": _sha256(csv_path.with_name(f"{code}.metadata.json")),
                "row_count": len(rows),
                "coverage_start": rows[0]["date"],
                "coverage_end": rows[-1]["date"],
                "response_sha256": record.get("body_sha256") if record else None,
                **CONTROLS,
            }
        )
    stable_staged = [
        {
            key: record.get(key)
            for key in (
                "fund_code",
                "fund_name",
                "csv_sha256",
                "sidecar_sha256",
                "row_count",
                "coverage_start",
                "coverage_end",
                "response_sha256",
            )
        }
        for record in sorted(staged, key=lambda item: str(item["fund_code"]))
    ]
    return {
        "staged": staged,
        "rejected": rejected,
        "staged_count": len(staged),
        "rejected_count": len(rejected),
        "staged_hash": _canonical_hash(stable_staged),
        **CONTROLS,
    }


def _write_transport_records(
    path: Path, fetch_roots: Iterable[Path], staged_codes: set[str]
) -> None:
    output = []
    records = _records_from_fetch_roots(fetch_roots)
    for code in sorted(staged_codes):
        record = records.get(code)
        if record is None:
            continue
        output.append(
            {
                "fund_code": code,
                "adapter": "nav-source-harvester",
                "endpoint": record.get("final_url"),
                "params": {},
                "fetched_at": record.get("retrieved_at_utc"),
                "upstream_host": record.get("final_host"),
                "response_fields": ["fS_code", "Data_netWorthTrend", "Data_ACWorthTrend"],
                "http_status": record.get("http_status"),
                "response_sha256": record.get("body_sha256"),
            }
        )
    _write_json(path, output)


def _run_harvester(
    manifest_path: Path,
    fetch_root: Path,
    *,
    retries: int,
    timeout: float,
    retry_delay: float,
    dry_run: bool,
) -> dict[str, Any]:
    command = [
        sys.executable,
        str(HARVESTER),
        str(manifest_path),
        "--output-root",
        str(fetch_root),
        "--max-targets",
        str(MAX_BATCH_SIZE),
        "--retries",
        str(retries),
        "--timeout",
        str(timeout),
        "--retry-delay",
        str(retry_delay),
    ]
    if dry_run:
        command.append("--dry-run")
    completed = subprocess.run(
        command,
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"bounded harvester failed ({completed.returncode}): "
            f"{completed.stderr.strip() or completed.stdout.strip()}"
        )
    lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError("bounded harvester returned no summary")
    try:
        summary = json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"bounded harvester summary is not JSON: {lines[-1]}") from exc
    if not isinstance(summary, dict):
        raise RuntimeError("bounded harvester summary must be an object")
    return summary


def _run_comparator(current: Path, baseline: Path, output_root: Path) -> dict[str, Any]:
    command = [
        sys.executable,
        str(ROOT / ".agents" / "skills" / "nav-source-harvester" / "scripts" / "compare_rounds.py"),
        str(current),
        "--baseline-run",
        str(baseline),
        "--output-root",
        str(output_root),
    ]
    completed = subprocess.run(
        command,
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"round comparator failed ({completed.returncode}): "
            f"{completed.stderr.strip() or completed.stdout.strip()}"
        )
    return _read_json(output_root / "round_comparison.json")


def _verify_reused_fetch_bodies(
    root: Path, records_payload: object
) -> None:
    """Revalidate immutable body files before a fetch round is reused."""

    if not isinstance(records_payload, list):
        raise ValueError(f"fetch_records.json must contain a list: {root}")
    resolved_root = root.resolve()
    for index, record in enumerate(records_payload):
        if not isinstance(record, Mapping):
            raise ValueError(f"fetch record {index} is not an object: {root}")
        body_hash = str(record.get("body_sha256") or "").strip().lower()
        body_path_value = record.get("body_path")
        body_path_text = (
            str(body_path_value).strip()
            if body_path_value is not None
            else ""
        )
        if body_hash:
            if not _valid_hash(body_hash):
                raise ValueError(
                    f"reused fetch body hash is invalid for record {index}: {root}"
                )
            if not body_path_text:
                raise ValueError(
                    f"reused fetch body path is missing for record {index}: {root}"
                )
            body_path = (resolved_root / body_path_text).resolve()
            try:
                body_path.relative_to(resolved_root)
            except ValueError as exc:
                raise ValueError(
                    f"reused fetch body path escapes run root for record {index}: {root}"
                ) from exc
            if not body_path.is_file():
                raise ValueError(
                    f"reused fetch body is missing for record {index}: {body_path}"
                )
            actual_hash = _sha256(body_path)
            if actual_hash != body_hash:
                raise ValueError(
                    f"reused fetch body hash mismatch for record {index}: {body_path}"
                )
            if record.get("body_bytes") is not None:
                try:
                    expected_bytes = int(record["body_bytes"])
                except (TypeError, ValueError) as exc:
                    raise ValueError(
                        f"reused fetch body size is invalid for record {index}: {root}"
                    ) from exc
                if expected_bytes != body_path.stat().st_size:
                    raise ValueError(
                        f"reused fetch body size mismatch for record {index}: {body_path}"
                    )
        elif body_path_text:
            raise ValueError(
                f"reused fetch body path has no hash for record {index}: {root}"
            )
        elif record.get("outcome") in {
            "FETCHED_HOST_VERIFIED",
            "FETCHED_HOST_UNVERIFIED",
        }:
            raise ValueError(
                f"successful reused fetch record has no body for record {index}: {root}"
            )


def _load_reused_fetch_roots(values: Iterable[Path]) -> tuple[list[Path], dict[str, Any]]:
    roots = [Path(value).resolve() for value in values]
    if not roots:
        return [], {}
    rounds = []
    for root in roots:
        manifest_path = root / "run_manifest.json"
        records_path = root / "fetch_records.json"
        if not manifest_path.is_file() or not records_path.is_file():
            raise ValueError(f"reused fetch run is incomplete: {root}")
        records_payload = _read_json(records_path)
        _verify_reused_fetch_bodies(root, records_payload)
        manifest = _read_json(manifest_path)
        if not isinstance(manifest, Mapping):
            raise ValueError(f"reused fetch run manifest is not an object: {root}")
        for key, expected in CONTROLS.items():
            if key in {"backtest_credibility"}:
                continue
            if manifest.get(key) is not expected:
                raise ValueError(f"reused fetch run violates {key}=false/true: {root}")
        if manifest.get("repo_writes") != []:
            raise ValueError(f"reused fetch run declares repository writes: {root}")
        rounds.append(
            {
                "root": str(root),
                "run_id": manifest.get("run_id"),
                "run_manifest_sha256": _sha256(manifest_path),
                "stable_evidence_sha256": manifest.get("stable_evidence_sha256"),
                "target_count": manifest.get("target_count"),
                "status": manifest.get("status"),
                "scorecard": manifest.get("scorecard", {}),
                **CONTROLS,
            }
        )
    return roots, {"rounds": rounds, **CONTROLS}


def _write_screening(
    staging_root: Path, screening_root: Path
) -> tuple[dict[str, Any], Any]:
    from core.nav_research_catalog import (
        ResearchCohortConfig,
        ScreeningConfig,
        select_research_only_cohort,
        screen_nav_directory,
        write_catalog_csv,
        write_catalog_json,
        write_summary,
    )

    screening_root.mkdir(parents=True, exist_ok=False)
    config = ScreeningConfig(
        basis="unit",
        min_observations=MIN_OBSERVATIONS,
        min_history_years=MIN_HISTORY_YEARS,
        max_gap_days=MAX_GAP_DAYS,
        audit_limit=0,
        research_input_lane="strict_research",
    )
    result = screen_nav_directory(staging_root, config=config)
    cohort = select_research_only_cohort(
        result.catalog,
        config=ResearchCohortConfig(
            required_cohort_size=50,
            min_history_years=MIN_HISTORY_YEARS,
            min_observations=MIN_OBSERVATIONS,
            max_gap_days=MAX_GAP_DAYS,
        ),
        input_files=result.input_files,
        input_hash=str(result.summary.get("input_hash") or ""),
    )
    summary = dict(result.summary)
    summary["research_only_cohort"] = cohort.to_dict()
    write_catalog_csv(result.catalog, screening_root / "catalog.csv")
    write_catalog_json(result.catalog, screening_root / "catalog.json")
    write_summary(summary, screening_root / "screening_summary.json")
    write_summary(cohort.to_dict(), screening_root / "cohort.json")
    return summary, cohort


def _canonical_replay_hash(
    *,
    inventory_hash: str,
    fetch_stable_hashes: list[str],
    staging: Mapping[str, Any],
    cohort: Any,
) -> str:
    staged = [
        {
            key: record.get(key)
            for key in (
                "fund_code",
                "fund_name",
                "csv_sha256",
                "sidecar_sha256",
                "row_count",
                "coverage_start",
                "coverage_end",
                "response_sha256",
            )
        }
        for record in sorted(
            staging.get("staged", []), key=lambda item: str(item.get("fund_code"))
        )
    ]
    rejected = {
        str(code): list((record or {}).get("reasons") or [])
        for code, record in sorted((staging.get("rejected") or {}).items())
    }
    selected_records = [
        {
            key: record.get(key)
            for key in (
                "code",
                "csv_sha256",
                "sidecar_sha256",
                "coverage_start",
                "coverage_end",
                "coverage_years",
                "observations",
                "return_basis",
            )
        }
        for record in cohort.selected_records
    ]
    return _canonical_hash(
        {
            "schema_version": 1,
            "artifact_type": "QDII_RESEARCH_ONLY_HISTORY_REPLAY",
            "candidate_inventory_sha256": inventory_hash,
            "fetch_stable_evidence_sha256": sorted(fetch_stable_hashes),
            "staged_hash": staging.get("staged_hash"),
            "staged": staged,
            "rejected": rejected,
            "eligible_codes": list(cohort.eligible_codes),
            "selected_codes": list(cohort.selected_codes),
            "selected_records": selected_records,
            "cohort_status": cohort.cohort_status,
            "required_cohort_size": cohort.required_cohort_size,
            "criteria": {
                "min_history_years": MIN_HISTORY_YEARS,
                "min_observations": MIN_OBSERVATIONS,
                "max_gap_days": MAX_GAP_DAYS,
                "return_basis": RESEARCH_BASIS,
            },
            **CONTROLS,
        }
    )


def _write_truth_audit(
    staging_root: Path, root: Path, codes: list[str], fetch_roots: Iterable[Path]
) -> dict[str, Any]:
    from core.nav_truth_audit import AuditConfig, audit_nav_directory, write_audit_report

    audit_root = root / "truth_audit"
    audit_root.mkdir(parents=True, exist_ok=False)
    transport_path = root / "transport_records.json"
    _write_transport_records(transport_path, fetch_roots, set(codes))
    report = audit_nav_directory(
        staging_root,
        codes=codes,
        transport_records_path=transport_path,
        config=AuditConfig(
            min_history_years=MIN_HISTORY_YEARS,
            max_gap_days=MAX_GAP_DAYS,
            required_cohort_size=50,
        ),
    )
    paths = write_audit_report(report, audit_root)
    return {
        "summary": report.summary,
        "result_hash": report.result_hash,
        "audit_report": str(paths["audit_report"]),
        **CONTROLS,
    }


def run_round(args: argparse.Namespace) -> dict[str, Any]:
    output_root = _validate_output_root(Path(args.output_root))
    names_path = Path(args.names).resolve()
    universe_path = Path(args.universe).resolve()
    nav_dir = Path(args.nav_dir).resolve()
    candidates = discover_qdii_candidates(names_path, universe_path, nav_dir)
    if not candidates:
        raise ValueError("no explicitly named QDII candidates found")
    candidate_inventory = {
        "schema_version": 1,
        "names_path": str(names_path),
        "names_sha256": _sha256(names_path),
        "universe_path": str(universe_path),
        "universe_sha256": _sha256(universe_path) if universe_path.is_file() else None,
        "nav_dir": str(nav_dir),
        "candidate_count": len(candidates),
        "candidates": candidates,
        **CONTROLS,
    }
    inventory_hash = _canonical_hash(candidate_inventory)
    run_id = args.run_id or output_root.name
    reused_roots, reused_summary = _load_reused_fetch_roots(args.reuse_fetch_run)
    if reused_roots:
        records = _records_from_fetch_roots(reused_roots)
        selected = [candidate for candidate in candidates if candidate["fund_code"] in records]
        if not selected:
            raise ValueError("reused fetch runs contain no explicitly named QDII candidates")
        manifest = {
            "artifact_type": "QDII_FETCH_ROUND_CONSOLIDATION",
            "run_id": run_id,
            "input_fetch_runs": reused_summary["rounds"],
            "selected_codes": [candidate["fund_code"] for candidate in selected],
            "selection_basis": "union_of_immutable_bounded_fetch_rounds",
            "candidate_inventory_sha256": inventory_hash,
            **CONTROLS,
        }
        manifest_path = output_root / "consolidation_manifest.json"
        _write_json(manifest_path, manifest)
        manifest_hash = _sha256(manifest_path)
        fetch_roots = reused_roots
        harvester_summary = reused_summary
    else:
        selected = select_batch(
            candidates, batch_index=args.batch_index, batch_size=args.batch_size
        )
        manifest = build_manifest(selected, run_id=run_id, inventory_hash=inventory_hash)
        manifest_path = output_root / "harvest_manifest.json"
        _write_json(manifest_path, manifest)
        manifest_hash = _sha256(manifest_path)
        fetch_root = output_root / "fetch"
        fetch_root.mkdir()
        harvester_summary = _run_harvester(
            manifest_path,
            fetch_root,
            retries=args.retries,
            timeout=args.timeout,
            retry_delay=args.retry_delay,
            dry_run=args.dry_run,
        )
        fetch_roots = [fetch_root]
    _write_json(
        output_root / "candidate_inventory.json",
        {**candidate_inventory, "inventory_hash": inventory_hash, "selected_codes": [item["fund_code"] for item in selected]},
    )

    staging = stage_records(fetch_roots, output_root / "staging", selected)
    _write_json(output_root / "rejected.json", staging["rejected"])
    screening_summary, cohort = _write_screening(
        output_root / "staging", output_root / "screening"
    )
    staged_codes = list(cohort.selected_codes)
    audit = _write_truth_audit(output_root / "staging", output_root, staged_codes, fetch_roots)

    comparison = None
    if args.baseline_run:
        if len(fetch_roots) != 1:
            raise ValueError("round comparison requires exactly one current fetch run")
        comparison_root = output_root / "comparison"
        comparison_root.mkdir()
        comparison = _run_comparator(fetch_roots[0], Path(args.baseline_run).resolve(), comparison_root)

    fetch_manifest_hashes = [_sha256(root / "run_manifest.json") for root in fetch_roots]
    fetch_stable_hashes = [
        str((_read_json(root / "run_manifest.json") or {}).get("stable_evidence_sha256") or "")
        for root in fetch_roots
    ]
    canonical_replay_hash = _canonical_replay_hash(
        inventory_hash=inventory_hash,
        fetch_stable_hashes=fetch_stable_hashes,
        staging=staging,
        cohort=cohort,
    )

    result: dict[str, Any] = {
        "schema_version": 1,
        "artifact_type": "QDII_RESEARCH_ONLY_HISTORY_REPAIR",
        "run_id": run_id,
        "output_root": str(output_root),
        "manifest_sha256": manifest_hash,
        "candidate_inventory_sha256": inventory_hash,
        "fetch_run_manifest_sha256": fetch_manifest_hashes[0] if len(fetch_manifest_hashes) == 1 else fetch_manifest_hashes,
        "fetch_stable_evidence_sha256": fetch_stable_hashes[0] if len(fetch_stable_hashes) == 1 else fetch_stable_hashes,
        "staging_hash": staging["staged_hash"],
        "selected_target_count": len(selected),
        "staged_file_count": staging["staged_count"],
        "rejected_file_count": staging["rejected_count"],
        "research_only_cohort_count": cohort.cohort_count,
        "research_only_cohort_status": cohort.cohort_status,
        "research_only_cohort_result_hash": cohort.result_hash,
        "canonical_replay_hash": canonical_replay_hash,
        "strict_truth_audit_ready_count": audit["summary"].get("ready_count", 0),
        "strict_truth_audit_result_hash": audit["result_hash"],
        "harvester": harvester_summary,
        "truth_audit": audit["summary"],
        "comparison": comparison,
        "next_action": (
            "PROCEED_TO_STRICT_SOURCE_EVIDENCE_REVIEW"
            if cohort.cohort_count >= 50
            else "BLOCKED_INSUFFICIENT_ACCEPTED_COHORT"
        ),
        "repository_writes": [],
        **CONTROLS,
    }
    result["result_hash"] = _canonical_hash(result)
    _write_json(output_root / "summary.json", result)
    return result


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--batch-index", type=int, default=0)
    parser.add_argument("--batch-size", type=int, default=MAX_BATCH_SIZE)
    parser.add_argument("--run-id")
    parser.add_argument("--names", type=Path, default=DEFAULT_NAMES)
    parser.add_argument("--universe", type=Path, default=DEFAULT_UNIVERSE)
    parser.add_argument("--nav-dir", type=Path, default=DEFAULT_NAV_DIR)
    parser.add_argument("--baseline-run", type=Path)
    parser.add_argument(
        "--reuse-fetch-run",
        action="append",
        type=Path,
        default=[],
        help="reuse one or more immutable fetch round directories without refetching",
    )
    parser.add_argument("--retries", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--retry-delay", type=float, default=0.5)
    parser.add_argument("--dry-run", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.reuse_fetch_run and args.dry_run:
        print("repair_qdii_history: --dry-run cannot reuse a fetch run", file=sys.stderr)
        return 2
    if args.retries < 0 or args.timeout <= 0 or args.retry_delay < 0:
        print("repair_qdii_history: invalid transport budget", file=sys.stderr)
        return 2
    try:
        result = run_round(args)
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
        print(f"repair_qdii_history failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
