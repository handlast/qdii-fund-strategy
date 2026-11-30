"""Harvest a bounded pre-2023 THS industry-history round into a local store.

The route is already used by ``industry_market_fetch.py``.  This helper keeps
the 2021--2022 recovery separate from ``data/**``: raw JavaScript responses,
observations, coverage facts, and a normalized close panel are written only
below a dated ``D:\\tmp`` root.  ``--offline`` replays the stored response
objects and makes no network request.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import requests

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.local_research_store import LocalResearchStore, canonical_json  # noqa: E402


DEFAULT_OUTPUT_ROOT = Path(r"D:\tmp\ths_industry_history_20260831_r01")
ENDPOINT_TEMPLATE = "https://d.10jqka.com.cn/v4/line/bk_{code}/01/{year}.js"
SOURCE_ID = "ths.10jqka.line"
SOURCE_VERSION = "line-v4/01"
PARSER_ID = "ths_line_v4_parser"
PARSER_VERSION = "v1"
YEARS = (2021, 2022)
TARGET_CODES = (
    "881101",
    "881102",
    "881103",
    "881108",
    "881109",
    "881115",
    "881116",
    "881118",
    "881140",
    "881142",
    "881143",
    "881159",
    "881179",
    "881181",
    "881263",
    "881284",
)
VERSION = "ths-industry-history-harvest-v1"


class THSHistoryHarvestError(RuntimeError):
    """Raised when a bounded history round cannot be completed safely."""


def _canonical(value: Any) -> str:
    return canonical_json(value)


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _safe_output_root(path: Path) -> bool:
    resolved = path.resolve()
    root = Path(r"D:\tmp").resolve()
    return resolved == root or root in resolved.parents


def _request_url(code: str, year: int) -> str:
    return ENDPOINT_TEMPLATE.format(code=code, year=year)


def _parse_body(body: bytes, *, code: str, year: int) -> list[dict[str, Any]]:
    """Parse the declared THS JavaScript wrapper without executing JavaScript."""

    text = body.decode("utf-8", "ignore")
    match = re.search(r"\((.*)\)\s*$", text, re.DOTALL)
    if match is None:
        raise THSHistoryHarvestError(f"response wrapper missing: {code}/{year}")
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise THSHistoryHarvestError(f"response JSON invalid: {code}/{year}") from exc
    data = payload.get("data") if isinstance(payload, Mapping) else None
    if not isinstance(data, str) or not data:
        raise THSHistoryHarvestError(f"response data missing: {code}/{year}")
    rows: list[dict[str, Any]] = []
    seen_dates: set[str] = set()
    for item in data.split(";"):
        fields = item.split(",")
        if len(fields) < 7 or re.fullmatch(r"\d{8}", fields[0] or "") is None:
            continue
        date_text = f"{fields[0][:4]}-{fields[0][4:6]}-{fields[0][6:8]}"
        if not date_text.startswith(f"{year}-"):
            continue
        try:
            close = float(fields[4])
        except (TypeError, ValueError) as exc:
            raise THSHistoryHarvestError(
                f"close is not numeric: {code}/{date_text}"
            ) from exc
        if not math.isfinite(close) or close <= 0:
            raise THSHistoryHarvestError(f"close is invalid: {code}/{date_text}")
        if date_text in seen_dates:
            raise THSHistoryHarvestError(f"duplicate date: {code}/{date_text}")
        seen_dates.add(date_text)
        rows.append(
            {
                "date": date_text,
                "sw_code": code,
                "open": fields[1],
                "high": fields[2],
                "low": fields[3],
                "close": close,
                "volume": fields[5],
                "amount": fields[6],
                "source_year": year,
            }
        )
    if not rows:
        raise THSHistoryHarvestError(f"no valid rows: {code}/{year}")
    return sorted(rows, key=lambda row: row["date"])


def _request_fingerprint(code: str, year: int) -> str:
    return _sha256(
        _canonical(
            {
                "method": "GET",
                "url": _request_url(code, year),
                "headers": {
                    "User-Agent": "Mozilla/5.0",
                    "Referer": "http://q.10jqka.com.cn/thshy/",
                },
            }
        ).encode("utf-8")
    )


def _input_manifest() -> dict[str, Any]:
    return {
        "schema_version": VERSION,
        "source_id": SOURCE_ID,
        "source_version": SOURCE_VERSION,
        "endpoint_template": ENDPOINT_TEMPLATE,
        "codes": list(TARGET_CODES),
        "years": list(YEARS),
        "transport": "requests.Session(trust_env=False)",
        "user_agent": "Mozilla/5.0",
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }


def _round_id(input_hash: str) -> str:
    return f"ths-industry-history-20260831-{input_hash[:16]}"


def _read_cached_observation(
    store: LocalResearchStore,
    *,
    code: str,
    year: int,
) -> tuple[bytes, dict[str, Any]]:
    candidates = store.find_reusable_observations(
        source_id=SOURCE_ID,
        source_version=SOURCE_VERSION,
        entity_type="ths_industry_history",
        entity_key=f"{code}/{year}",
    )
    if len(candidates) != 1:
        raise THSHistoryHarvestError(
            f"offline cache must contain exactly one successful observation: {code}/{year}"
        )
    cached = candidates[0]
    digest = str(cached.get("raw_sha256") or "")
    if not digest:
        raise THSHistoryHarvestError(f"cached observation has no raw object: {code}/{year}")
    return store.read_object(digest), cached


def _register_facts(
    store: LocalResearchStore,
    observation_id: str,
    rows: Sequence[Mapping[str, Any]],
    *,
    code: str,
    year: int,
) -> None:
    store.record_fact(
        observation_id,
        field_name="coverage.row_count",
        value=len(rows),
        semantic_status="observed",
        parser_id=PARSER_ID,
        parser_version=PARSER_VERSION,
        locator="response.data",
    )
    store.record_fact(
        observation_id,
        field_name="coverage.min_date",
        value=rows[0]["date"],
        semantic_status="observed",
        parser_id=PARSER_ID,
        parser_version=PARSER_VERSION,
        locator="response.data[].date",
    )
    store.record_fact(
        observation_id,
        field_name="coverage.max_date",
        value=rows[-1]["date"],
        semantic_status="observed",
        parser_id=PARSER_ID,
        parser_version=PARSER_VERSION,
        locator="response.data[].date",
    )
    store.record_fact(
        observation_id,
        field_name="coverage.source_year",
        value=year,
        semantic_status="observed",
        parser_id=PARSER_ID,
        parser_version=PARSER_VERSION,
        locator=f"request.year:{year}",
    )


def harvest(
    output_root: Path,
    *,
    offline: bool = False,
) -> dict[str, Any]:
    if not _safe_output_root(output_root):
        raise THSHistoryHarvestError("output root must stay below D:\\tmp")
    input_manifest = _input_manifest()
    input_manifest_hash = _sha256(_canonical(input_manifest).encode("utf-8"))
    round_id = _round_id(input_manifest_hash)
    store = LocalResearchStore(root=output_root)
    expected_fields = ("raw_response", "date", "open", "high", "low", "close", "volume", "amount")
    observation_ids: list[str] = []
    parsed_by_target: dict[tuple[str, int], list[dict[str, Any]]] = {}
    responses: list[dict[str, Any]] = []

    if offline:
        try:
            round_record = store.get_round(round_id)
        except Exception as exc:
            raise THSHistoryHarvestError(f"offline round is missing: {round_id}") from exc
        if round_record["status"] != "closed":
            raise THSHistoryHarvestError(f"offline round is not closed: {round_id}")
        for code in TARGET_CODES:
            for year in YEARS:
                body, cached = _read_cached_observation(store, code=code, year=year)
                if _sha256(body) != cached["raw_sha256"]:
                    raise THSHistoryHarvestError(f"cached raw hash mismatch: {code}/{year}")
                rows = _parse_body(body, code=code, year=year)
                parsed_by_target[(code, year)] = rows
                observation_ids.append(str(cached["observation_id"]))
                responses.append(
                    {
                        "code": code,
                        "year": year,
                        "url": _request_url(code, year),
                        "status": "success",
                        "http_status": 200,
                        "bytes": len(body),
                        "raw_sha256": _sha256(body),
                        "rows": len(rows),
                        "min_date": rows[0]["date"],
                        "max_date": rows[-1]["date"],
                        "retrieved_at": cached["retrieved_at"],
                        "cache_replay": True,
                    }
                )
    else:
        round_record = store.register_round(
            round_id,
            source_id=SOURCE_ID,
            source_version=SOURCE_VERSION,
            provider="同花顺行业历史接口（研究采集层）",
            retrieval_method="api",
            authorization_ref="user_request:policy_research_20260831",
            license_status="unknown",
            license_locator="not independently verified",
            scope={
                "codes": list(TARGET_CODES),
                "years": list(YEARS),
                "endpoint_template": ENDPOINT_TEMPLATE,
                "transport": "requests.Session(trust_env=False)",
            },
            field_schema={
                field: {"type": "raw_response_field", "semantic_status": "unknown"}
                for field in expected_fields
            },
            status="open",
        )
        with requests.Session() as session:
            session.trust_env = False
            for code in TARGET_CODES:
                for year in YEARS:
                    url = _request_url(code, year)
                    request_meta = {
                        "code": code,
                        "year": year,
                        "url": url,
                        "request_fingerprint": _request_fingerprint(code, year),
                    }
                    retrieved_at = datetime.now(timezone.utc).isoformat()
                    try:
                        response = session.get(
                            url,
                            headers={
                                "User-Agent": "Mozilla/5.0",
                                "Referer": "http://q.10jqka.com.cn/thshy/",
                            },
                            timeout=20,
                        )
                        body = response.content
                        if not 200 <= response.status_code < 300:
                            attempt_status = "http_error"
                            error_type = "HTTPStatus"
                            error_message = f"HTTP {response.status_code}"
                            rows = None
                        else:
                            try:
                                rows = _parse_body(body, code=code, year=year)
                            except THSHistoryHarvestError as exc:
                                attempt_status = "parse_error"
                                error_type = type(exc).__name__
                                error_message = str(exc)
                                rows = None
                            else:
                                attempt_status = "success"
                                error_type = ""
                                error_message = ""
                        observation = store.record_observation(
                            round_id,
                            entity_type="ths_industry_history",
                            entity_key=f"{code}/{year}",
                            field_set=expected_fields,
                            window_start=rows[0]["date"] if rows else "",
                            window_end=rows[-1]["date"] if rows else "",
                            endpoint=url,
                            method="GET",
                            status=attempt_status,
                            body=body,
                            http_status=response.status_code,
                            response_meta={
                                "requested_url": url,
                                "final_host": response.url.split("/")[2],
                                "content_type": response.headers.get("content-type", ""),
                                "transport": "requests.Session(trust_env=False)",
                                "year": year,
                            },
                            retrieved_at=retrieved_at,
                        )
                        store.record_attempt(
                            round_id,
                            entity_type="ths_industry_history",
                            entity_key=f"{code}/{year}",
                            request_fingerprint=request_meta["request_fingerprint"],
                            attempt_no=1,
                            status=attempt_status,
                            endpoint=url,
                            method="GET",
                            error_type=error_type,
                            error_message=error_message,
                            requested_at=retrieved_at,
                        )
                        response_record = {
                            **request_meta,
                            "status": attempt_status,
                            "http_status": response.status_code,
                            "bytes": len(body),
                            "raw_sha256": observation.raw_sha256,
                            "observation_id": observation.observation_id,
                        }
                        if rows:
                            parsed_by_target[(code, year)] = rows
                            observation_ids.append(observation.observation_id)
                            _register_facts(store, observation.observation_id, rows, code=code, year=year)
                            response_record.update(
                                {
                                    "rows": len(rows),
                                    "min_date": rows[0]["date"],
                                    "max_date": rows[-1]["date"],
                                }
                            )
                        if error_type:
                            response_record.update({"error_type": error_type, "error_message": error_message})
                        responses.append(response_record)
                    except requests.RequestException as exc:
                        store.record_attempt(
                            round_id,
                            entity_type="ths_industry_history",
                            entity_key=f"{code}/{year}",
                            request_fingerprint=request_meta["request_fingerprint"],
                            attempt_no=1,
                            status="transport_error",
                            endpoint=url,
                            method="GET",
                            error_type=type(exc).__name__,
                            error_message=str(exc)[:300],
                            requested_at=retrieved_at,
                        )
                        responses.append(
                            {
                                **request_meta,
                                "status": "transport_error",
                                "error_type": type(exc).__name__,
                                "error_message": str(exc)[:300],
                            }
                        )
        store.close_round(round_id)

    expected_targets = {(code, year) for code in TARGET_CODES for year in YEARS}
    missing = sorted(expected_targets - set(parsed_by_target))
    if missing:
        report = {
            "artifact_type": VERSION,
            "status": "HARVEST_COMPLETED_WITH_GAPS",
            "research_only": True,
            "gate_unlock": False,
            "production_allowed": False,
            "network_calls": 0 if offline else len(expected_targets),
            "input_manifest_sha256": input_manifest_hash,
            "round_id": round_id,
            "responses": responses,
            "missing_targets": [f"{code}/{year}" for code, year in missing],
        }
        output_root.mkdir(parents=True, exist_ok=True)
        (output_root / "harvest_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        raise THSHistoryHarvestError(
            "history round has gaps: " + ", ".join(report["missing_targets"])
        )

    panel_rows: list[dict[str, Any]] = []
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    for code in TARGET_CODES:
        for year in YEARS:
            for row in parsed_by_target[(code, year)]:
                key = (code, row["date"])
                prior = seen.get(key)
                if prior is not None and prior != row:
                    raise THSHistoryHarvestError(f"conflicting duplicate close: {code}/{row['date']}")
                seen[key] = row
    panel_rows = [seen[key] for key in sorted(seen)]
    panel_body = "".join(_canonical(row) + "\n" for row in panel_rows).encode("utf-8")
    panel_sha = _sha256(panel_body)
    manifest_doc = {
        "artifact_type": VERSION,
        "input_manifest": input_manifest,
        "input_manifest_sha256": input_manifest_hash,
        "round_id": round_id,
        "round_manifest_hash": round_record["manifest_hash"],
        "responses": responses,
        "observation_ids": sorted(observation_ids),
        "panel_sha256": panel_sha,
        "panel_row_count": len(panel_rows),
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "network_calls": 0 if offline else len(expected_targets),
    }
    manifest_body = (_canonical(manifest_doc) + "\n").encode("utf-8")
    manifest_sha = _sha256(manifest_body)
    panel_rel = f"views/industry_comparison/ths_history.close_panel.{panel_sha[:16]}.jsonl"
    manifest_rel = f"views/industry_comparison/ths_history.manifest.{manifest_sha[:16]}.json"
    panel_path = output_root / panel_rel
    manifest_path = output_root / manifest_rel
    panel_path.parent.mkdir(parents=True, exist_ok=True)
    panel_path.write_bytes(panel_body)
    manifest_path.write_bytes(manifest_body)
    selector_base = {
        "dataset_id": output_root.name,
        "logical_name": "industry.close_panel",
        "source_round_id": round_id,
        "input_manifest_sha256": input_manifest_hash,
        "comparison_only": True,
    }
    store.register_view(
        f"industry_comparison:industry.close_panel:{panel_sha[:16]}",
        view_type="industry_comparison",
        selector=selector_base,
        input_observation_ids=sorted(observation_ids),
        field_set=("date", "sw_code", "close"),
        code_version="ths-history-materialize-v1",
        output_relative_path=panel_rel,
        output_sha256=panel_sha,
    )
    store.register_view(
        f"industry_comparison:industry.manifest:{manifest_sha[:16]}",
        view_type="industry_comparison",
        selector={**selector_base, "logical_name": "industry.manifest"},
        input_observation_ids=sorted(observation_ids),
        field_set=("manifest",),
        code_version="ths-history-materialize-v1",
        output_relative_path=manifest_rel,
        output_sha256=manifest_sha,
    )
    errors = store.verify()
    if errors:
        raise THSHistoryHarvestError("persistent store verification failed: " + "; ".join(errors))
    report = {
        "status": "HARVEST_COMPLETED",
        "dataset_id": output_root.name,
        "round_id": round_id,
        "input_manifest_sha256": input_manifest_hash,
        "panel_sha256": panel_sha,
        "manifest_sha256": manifest_sha,
        "target_count": len(expected_targets),
        "success_count": len(parsed_by_target),
        "panel_row_count": len(panel_rows),
        "panel_min_date": min(row["date"] for row in panel_rows),
        "panel_max_date": max(row["date"] for row in panel_rows),
        "offline": offline,
        "network_calls": 0 if offline else len(expected_targets),
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "verify": errors,
    }
    (output_root / "harvest_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--offline", action="store_true", help="replay only cached raw objects")
    args = parser.parse_args(argv)
    try:
        report = harvest(args.output_root, offline=args.offline)
    except (OSError, ValueError, THSHistoryHarvestError) as exc:
        print(f"THS history harvest blocked: {exc}")
        return 2
    print(
        "THS history harvest: "
        f"targets={report['target_count']}, rows={report['panel_row_count']}, "
        f"offline={str(report['offline']).lower()}, network_calls={report['network_calls']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
