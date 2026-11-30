"""Acquire a bounded AKShare holdings sample directly into LocalResearchStore.

This adapter persists the returned dataframe immediately.  It is a research
supplier lane: the returned columns are not official evidence and do not
establish historical publication or availability times.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.local_research_store import (  # noqa: E402
    DEFAULT_STORE_ROOT,
    LocalResearchStore,
    LocalResearchStoreError,
    canonical_json,
    sha256_bytes,
)


DEFAULT_CODES = ("000006", "000017", "000021", "000522", "002692")
DEFAULT_YEARS = (2024, 2025)
HOLDING_FIELDS = (
    "序号",
    "股票代码",
    "股票名称",
    "占净值比例",
    "持股数",
    "持仓市值",
    "季度",
)
HOLDING_FIELD_SCHEMA: dict[str, dict[str, str]] = {
    "序号": {"type": "integer", "semantics": "source_row_number"},
    "股票代码": {"type": "string", "semantics": "stock_code"},
    "股票名称": {"type": "string", "semantics": "stock_name"},
    "占净值比例": {"type": "number", "unit": "percent", "semantics": "portfolio_weight"},
    "持股数": {"type": "number", "unit": "ten_thousand_shares", "semantics": "holding_quantity"},
    "持仓市值": {"type": "number", "unit": "ten_thousand_cny", "semantics": "holding_value"},
    "季度": {"type": "string", "semantics": "report_period_label"},
}


def _frame_bytes(frame: pd.DataFrame) -> bytes:
    """Serialize the adapter result without pretending it is the HTTP body."""

    return frame.to_json(
        orient="table",
        force_ascii=False,
        date_format="iso",
        date_unit="ms",
    ).encode("utf-8")


def _version() -> str:
    import akshare as ak

    return str(getattr(ak, "__version__", "unknown"))


def _default_fetcher() -> tuple[Callable[..., pd.DataFrame], str]:
    import akshare as ak

    return ak.fund_portfolio_hold_em, _version()


def acquire(
    codes: Sequence[str],
    years: Sequence[int],
    *,
    store_root: Path | str | None = None,
    round_id: str,
    authorization_ref: str,
    requested_fields: Sequence[str] = HOLDING_FIELDS,
    source_version: str | None = None,
    fetcher: Callable[..., pd.DataFrame] | None = None,
    close_round: bool = False,
) -> dict[str, Any]:
    """Fetch only missing source windows and persist each result immediately."""

    normalized_codes = tuple(sorted({str(code).strip().zfill(6) for code in codes}))
    normalized_years = tuple(sorted({int(year) for year in years}))
    if not normalized_codes or not normalized_years:
        raise LocalResearchStoreError("codes and years must not be empty")
    requested = tuple(dict.fromkeys(str(field).strip() for field in requested_fields if str(field).strip()))
    if not requested:
        raise LocalResearchStoreError("requested_fields must not be empty")

    actual_fetcher = fetcher
    version = source_version
    if actual_fetcher is None:
        actual_fetcher, detected_version = _default_fetcher()
        version = version or detected_version
    version = version or "unknown"
    store = LocalResearchStore(store_root or DEFAULT_STORE_ROOT)
    schema = {
        field: HOLDING_FIELD_SCHEMA.get(
            field, {"type": "unknown", "semantics": "unknown"}
        )
        for field in requested
    }
    store.register_round(
        round_id,
        source_id="akshare.fund_portfolio_hold_em",
        source_version=f"akshare-{version}",
        provider="AKShare/Eastmoney",
        retrieval_method="akshare_dataframe",
        authorization_ref=authorization_ref,
        license_status="unknown",
        scope={
            "fund_codes": list(normalized_codes),
            "years": list(normalized_years),
            "source_interface": "fund_portfolio_hold_em",
        },
        field_schema=schema,
    )

    fetched = 0
    reused = 0
    failed = 0
    outcomes: list[dict[str, Any]] = []
    for code in normalized_codes:
        for year in normalized_years:
            start = f"{year:04d}-01-01"
            end = f"{year:04d}-12-31"
            query = {
                "source_id": "akshare.fund_portfolio_hold_em",
                "source_version": f"akshare-{version}",
                "entity_type": "fund_holdings",
                "entity_key": code,
                "year": year,
            }
            reusable = store.find_reusable_observations(
                source_id=query["source_id"],
                source_version=query["source_version"],
                entity_type=query["entity_type"],
                entity_key=query["entity_key"],
                window_start=start,
                window_end=end,
            )
            missing = store.missing_fields(
                requested,
                source_id=query["source_id"],
                source_version=query["source_version"],
                entity_type=query["entity_type"],
                entity_key=query["entity_key"],
                window_start=start,
                window_end=end,
            )
            if reusable and not missing:
                reused += 1
                outcomes.append({"code": code, "year": year, "status": "reused"})
                print(f"REUSE code={code} year={year}")
                continue

            request_fingerprint = sha256_bytes(canonical_json(query).encode("utf-8"))
            try:
                frame = actual_fetcher(symbol=code, date=str(year))
                if not isinstance(frame, pd.DataFrame):
                    raise TypeError(f"expected DataFrame, got {type(frame).__name__}")
                columns = tuple(str(column) for column in frame.columns)
                field_set = columns or ("__empty_response__",)
                body = _frame_bytes(frame)
                store.record_attempt(
                    round_id,
                    entity_type="fund_holdings",
                    entity_key=code,
                    request_fingerprint=request_fingerprint,
                    status="success",
                    endpoint=f"akshare.fund_portfolio_hold_em(symbol='{code}', date='{year}')",
                )
                observation = store.record_observation(
                    round_id,
                    entity_type="fund_holdings",
                    entity_key=code,
                    field_set=field_set,
                    window_start=start,
                    window_end=end,
                    status="success",
                    body=body,
                    media_type="application/json",
                    response_meta={
                        "source_layer": "akshare_returned_dataframe",
                        "documented_source": "Eastmoney fund holdings",
                        "requested_year": year,
                        "row_count": len(frame),
                        "columns": list(columns),
                        "missing_requested_fields": sorted(set(requested) - set(columns)),
                    },
                )
                fetched += 1
                outcomes.append(
                    {
                        "code": code,
                        "year": year,
                        "status": "fetched",
                        "rows": len(frame),
                        "columns": list(columns),
                        "raw_sha256": observation.raw_sha256,
                    }
                )
                print(
                    f"FETCH code={code} year={year} rows={len(frame)} "
                    f"columns={list(columns)} raw={observation.raw_sha256}"
                )
            except Exception as exc:  # noqa: BLE001 - persist the bounded failure
                failed += 1
                error_type = "parse_error" if isinstance(exc, TypeError) else "transport_error"
                store.record_attempt(
                    round_id,
                    entity_type="fund_holdings",
                    entity_key=code,
                    request_fingerprint=request_fingerprint,
                    status=error_type,
                    endpoint=f"akshare.fund_portfolio_hold_em(symbol='{code}', date='{year}')",
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                )
                outcomes.append(
                    {"code": code, "year": year, "status": "failed", "error": str(exc)}
                )
                print(f"FAIL code={code} year={year} error={type(exc).__name__}: {exc}")

    if close_round and failed == 0:
        store.close_round(round_id)
    return {
        "round_id": round_id,
        "source_version": f"akshare-{version}",
        "fetched": fetched,
        "reused": reused,
        "failed": failed,
        "outcomes": outcomes,
        "store_root": str(store.root),
        "counts": store.counts(),
        "verify_errors": store.verify(),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--code", dest="codes", action="append")
    parser.add_argument("--year", dest="years", action="append", type=int)
    parser.add_argument("--field", dest="fields", action="append")
    parser.add_argument("--store-root", type=Path, default=DEFAULT_STORE_ROOT)
    parser.add_argument(
        "--round-id", default="akshare-holdings-pilot-20260830-r01"
    )
    parser.add_argument("--authorization-ref", required=True)
    parser.add_argument("--close-round", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    result = acquire(
        args.codes or DEFAULT_CODES,
        args.years or DEFAULT_YEARS,
        store_root=args.store_root,
        round_id=args.round_id,
        authorization_ref=args.authorization_ref,
        requested_fields=args.fields or HOLDING_FIELDS,
        close_round=args.close_round,
    )
    print(
        f"SUMMARY fetched={result['fetched']} reused={result['reused']} "
        f"failed={result['failed']} counts={result['counts']} "
        f"verify_errors={result['verify_errors']}"
    )
    return 1 if result["failed"] or result["verify_errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
