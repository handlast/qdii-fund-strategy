"""Bounded, research-only QDII holdings and underlying-market-data repair.

The tool fills the data gaps identified by ``qdii_fund_lookthrough_v1`` in
separate temporary rounds.  It uses documented AKShare interfaces as supplier
inputs, preserves raw response hashes, and never writes to ``data/**`` or
``results/**``.  Holdings are not historical-OOS eligible until an explicit
publication date is joined from the fund-announcement interface.

Examples (each round is capped at 50 network targets)::

    python scripts/research_qdii_data_repair.py --mode holdings \
        --output-root D:\\tmp\\qdii_holdings_r01 --batch-index 0
    python scripts/research_qdii_data_repair.py --mode publication \
        --output-root D:\\tmp\\qdii_publication_r01 --batch-index 0
    python scripts/research_qdii_data_repair.py --mode merge \
        --holdings D:\\tmp\\qdii_holdings_r01\\holdings.csv \
        --publication D:\\tmp\\qdii_publication_r01\\publication.csv \
        --output-root D:\\tmp\\qdii_merge_r01
    python scripts/research_qdii_data_repair.py --mode bars \
        --holdings D:\\tmp\\qdii_merge_r01\\holdings_enriched.csv \
        --output-root D:\\tmp\\qdii_bars_r01 --batch-index 0
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.research_qdii_fund_lookthrough import discover_qdii_candidates  # noqa: E402


TOOL_ID = "qdii_data_repair_v1"
MODEL_ID = "qdii_fund_lookthrough_v1"
MAX_TARGETS = 50
DEFAULT_YEARS = tuple(range(2019, 2027))
TEMP_ROOT = Path(r"D:\tmp")
NAMES_PATH = ROOT / "data" / "fund_names.json"
UNIVERSE_PATH = ROOT / "data" / "historical" / "funds_universe.csv"
POOL_PATH = ROOT / "config" / "us_qdii_candidate_pool.csv"
PROFILE_PATH = ROOT / "config" / "fund_profiles.csv"

CONTROLS = {
    "model_id": MODEL_ID,
    "research_only": True,
    "production_allowed": False,
    "gate_unlock": False,
    "optimization_allowed": False,
    "shadow_allowed": False,
}

HOLDING_INTERFACES = {
    "stock": "fund_portfolio_hold_em",
    "bond": "fund_portfolio_bond_hold_em",
}
AKSHARE_DOCS = {
    "fund_portfolio_hold_em": "data/fund/fund_public.md.txt:3093",
    "fund_portfolio_bond_hold_em": "data/fund/fund_public.md.txt:3147",
    "fund_announcement_report_em": "data/fund/fund_public.md.txt:4953",
    "fund_etf_hist_em": "data/fund/fund_public.md.txt:949",
    "bond_zh_hs_daily": "data/bond/bond.md.txt:555",
    "stock_zh_a_hist": "data/stock/stock.md.txt:1273",
    "stock_hk_hist": "data/stock/stock.md.txt:4661",
    "stock_us_hist": "data/stock/stock.md.txt:3856",
}


def _json_default(value: object) -> object:
    if isinstance(value, (pd.Timestamp, datetime, date)):
        return value.isoformat()
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value) if math.isfinite(float(value)) else None
    if pd.isna(value):
        return None
    return str(value)


def _canonical_bytes(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=_json_default,
    ).encode("utf-8")


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _relative(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT.resolve())).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def _code(value: object) -> str:
    text = str(value or "").strip()
    if text.endswith(".0"):
        text = text[:-2]
    if text.isdigit() and len(text) <= 6:
        return text.zfill(6)
    return text


def _new_output_root(path: Path) -> Path:
    resolved = path.resolve()
    try:
        resolved.relative_to(TEMP_ROOT.resolve())
    except ValueError as exc:
        raise ValueError(f"output root must be below {TEMP_ROOT}") from exc
    if resolved.exists():
        if any(resolved.iterdir()):
            raise ValueError(f"output root must be new and empty: {resolved}")
    else:
        resolved.mkdir(parents=True, exist_ok=False)
    return resolved


def _read_csv(path: Path) -> pd.DataFrame:
    try:
        return pd.read_csv(path, dtype=str)
    except (OSError, UnicodeError, pd.errors.ParserError, ValueError):
        return pd.DataFrame()


def _period_key(value: object) -> str | None:
    text = str(value or "").strip()
    match = re.search(r"(20\d{2})年[^一二三四1234]*(?:第)?([一二三四1234])季度", text)
    if not match:
        match = re.search(r"(20\d{2})年[^0-9]*(第)?([1-4])季度", text)
        if match:
            year, quarter = match.group(1), match.group(3)
        else:
            annual = re.search(r"(20\d{2})年(?:年度|年报)", text)
            if annual:
                return f"{annual.group(1)}Q4"
            half = re.search(r"(20\d{2})年半年度", text)
            if half:
                return f"{half.group(1)}Q2"
            return None
    else:
        year = match.group(1)
        quarter = match.group(2)
    quarter = {"一": "1", "二": "2", "三": "3", "四": "4"}.get(quarter, quarter)
    return f"{year}Q{quarter}"


def _report_date(period_key: str | None) -> str | None:
    if not period_key:
        return None
    match = re.fullmatch(r"(20\d{2})Q([1-4])", period_key)
    if not match:
        return None
    month_day = {"1": "03-31", "2": "06-30", "3": "09-30", "4": "12-31"}[match.group(2)]
    return f"{match.group(1)}-{month_day}"


def _date_text(value: object) -> str | None:
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    return pd.Timestamp(parsed).strftime("%Y-%m-%d")


def _column(frame: pd.DataFrame, names: Sequence[str]) -> str | None:
    return next((name for name in names if name in frame.columns), None)


def _finite(value: object) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if math.isfinite(parsed) else None


def build_holding_targets(
    records: Sequence[Mapping[str, object]],
    *,
    years: Sequence[int] = DEFAULT_YEARS,
    kinds: Sequence[str] = ("stock", "bond"),
) -> list[dict[str, object]]:
    """Create a stable fund-year-kind target list; no network call occurs."""
    if not years or any(int(year) < 2000 or int(year) > 2100 for year in years):
        raise ValueError("years must be between 2000 and 2100")
    invalid = set(kinds) - set(HOLDING_INTERFACES)
    if invalid:
        raise ValueError(f"unsupported holding kinds: {sorted(invalid)}")
    targets: list[dict[str, object]] = []
    for record in sorted(records, key=lambda item: str(item["fund_code"])):
        for year in sorted({int(value) for value in years}):
            for kind in kinds:
                interface = HOLDING_INTERFACES[kind]
                targets.append({
                    "target_id": f"{record['fund_code']}:{year}:{kind}",
                    "fund_code": str(record["fund_code"]),
                    "fund_name": str(record["name"]),
                    "asset_route": str(record["asset_route"]),
                    "report_year": str(year),
                    "holding_kind": kind,
                    "source_id": f"akshare.{interface}",
                    "source_kind": "akshare_supplier",
                    "interface": interface,
                    "params": {"symbol": str(record["fund_code"]), "date": str(year)},
                    "documentation": AKSHARE_DOCS[interface],
                })
    return targets


def build_publication_targets(records: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    return [
        {
            "target_id": f"{record['fund_code']}:fund_announcement_report_em",
            "fund_code": str(record["fund_code"]),
            "fund_name": str(record["name"]),
            "asset_route": str(record["asset_route"]),
            "source_id": "akshare.fund_announcement_report_em",
            "source_kind": "akshare_supplier",
            "interface": "fund_announcement_report_em",
            "params": {"symbol": str(record["fund_code"])},
            "documentation": AKSHARE_DOCS["fund_announcement_report_em"],
        }
        for record in sorted(records, key=lambda item: str(item["fund_code"]))
    ]


def _bar_target(code: str, name: str, asset_type: str, exchange: str | None = None) -> dict[str, object] | None:
    security_code = str(code).strip()
    exchange_text = str(exchange or "").upper()
    asset_text = asset_type.lower()
    is_etf = "ETF" in name.upper() or asset_text == "etf"
    if asset_text == "bond":
        suffix_match = re.fullmatch(r"(\d+)(?:\.|)(SH|SZ)", security_code.upper())
        if suffix_match:
            security_code = suffix_match.group(1)
            exchange_text = suffix_match.group(2)
        if exchange_text not in {"SSE", "SZSE", "SH", "SZ", "CN", "A股"}:
            return None
        prefix = "sh" if exchange_text in {"SSE", "SH"} else "sz"
        interface = "bond_zh_hs_daily"
        params = {"symbol": f"{prefix}{security_code}"}
        mapping_basis = "explicit_domestic_bond_exchange"
    elif is_etf:
        interface = "fund_etf_hist_em"
        params = {"symbol": security_code, "period": "daily", "start_date": "20000101", "end_date": "20500101", "adjust": "qfq"}
        mapping_basis = "security_name_or_type_explicit_etf"
    else:
        if exchange_text in {"SSE", "SZSE", "BSE", "CN", "A股"} or re.fullmatch(r"\d{6}", security_code):
            interface = "stock_zh_a_hist"
            params = {"symbol": security_code, "period": "daily", "start_date": "19700101", "end_date": "20500101", "adjust": "qfq"}
            mapping_basis = "six_digit_domestic_security_code"
        elif exchange_text in {"HKEX", "HK", "港股"} or re.fullmatch(r"\d{4,5}", security_code):
            interface = "stock_hk_hist"
            params = {"symbol": security_code.zfill(5), "period": "daily", "start_date": "19700101", "end_date": "22220101", "adjust": "qfq"}
            mapping_basis = "four_or_five_digit_hk_security_code"
        elif re.fullmatch(r"(?:\d+\.)?[A-Za-z][A-Za-z0-9._-]{0,9}", security_code):
            interface = "stock_us_hist"
            symbol = security_code if "." in security_code else f"105.{security_code.upper()}"
            params = {"symbol": symbol, "period": "daily", "start_date": "19700101", "end_date": "22220101", "adjust": "qfq"}
            mapping_basis = "documented_us_symbol_shape"
        else:
            return None
    return {
        "target_id": f"{security_code}:{interface}",
        "security_code": security_code,
        "security_name": name,
        "asset_type": asset_type,
        "exchange": exchange,
        "source_id": f"akshare.{interface}",
        "source_kind": "akshare_supplier",
        "interface": interface,
        "params": params,
        "documentation": AKSHARE_DOCS[interface],
        "mapping_basis": mapping_basis,
    }


def build_bar_targets(holdings: pd.DataFrame) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    if holdings.empty:
        return [], []
    code_col = _column(holdings, ("security_code", "stock_code", "underlying_code"))
    name_col = _column(holdings, ("security_name", "stock_name", "underlying_name"))
    type_col = _column(holdings, ("asset_type", "security_type", "holding_kind"))
    exchange_col = _column(holdings, ("exchange",))
    if code_col is None:
        return [], [{"security_code": None, "reason": "security_code_column_missing"}]
    targets: dict[str, dict[str, object]] = {}
    unresolved: dict[str, dict[str, object]] = {}
    for row in holdings.to_dict("records"):
        code = str(row.get(code_col) or "").strip()
        if not code:
            continue
        name = str(row.get(name_col) or "") if name_col else ""
        asset_type = str(row.get(type_col) or "stock") if type_col else "stock"
        exchange = str(row.get(exchange_col) or "") if exchange_col else ""
        target = _bar_target(code, name, asset_type, exchange or None)
        if target is None:
            unresolved.setdefault(code, {
                "security_code": code,
                "security_name": name,
                "asset_type": asset_type,
                "exchange": exchange or None,
                "reason": "no_documented_bar_interface_for_asset_or_code",
            })
        else:
            targets.setdefault(str(target["target_id"]), target)
    return sorted(targets.values(), key=lambda item: str(item["target_id"])), sorted(unresolved.values(), key=lambda item: str(item["security_code"]))


def build_manifest(mode: str, targets: Sequence[Mapping[str, object]], *, batch_index: int, batch_size: int, inputs: Mapping[str, object]) -> dict[str, object]:
    if mode not in {"holdings", "publication", "bars"}:
        raise ValueError(f"unsupported network mode: {mode}")
    if batch_index < 0 or batch_size < 1 or batch_size > MAX_TARGETS:
        raise ValueError(f"batch_index must be non-negative and batch_size between 1 and {MAX_TARGETS}")
    start = batch_index * batch_size
    selected = [dict(item) for item in targets[start : start + batch_size]]
    if not selected:
        raise ValueError(f"batch {batch_index} has no targets; inventory has {len(targets)}")
    return {
        "artifact_type": "QDII_RESEARCH_DATA_REPAIR_MANIFEST",
        "schema_version": 1,
        "tool_id": TOOL_ID,
        "mode": mode,
        "model_id": MODEL_ID,
        "batch_index": batch_index,
        "batch_size": batch_size,
        "target_count": len(selected),
        "inventory_count": len(targets),
        "targets": selected,
        "inputs": dict(inputs),
        "akshare_documentation": AKSHARE_DOCS,
        "missing_date_policy": "publication_date and available_date remain null unless explicitly returned by the announcement interface",
        "bar_policy": "only documented stock history interfaces are fetched; unsupported bonds remain unresolved",
        "repository_writes": [],
        **CONTROLS,
    }


def _frame_json(frame: pd.DataFrame) -> bytes:
    return _canonical_bytes(frame.to_dict(orient="records"))


def _call_interface(ak: object, target: Mapping[str, object]) -> pd.DataFrame:
    interface = str(target["interface"])
    function = getattr(ak, interface)
    result = function(**dict(target["params"]))
    if result is None:
        return pd.DataFrame()
    if not isinstance(result, pd.DataFrame):
        raise TypeError(f"{interface} returned {type(result).__name__}, expected DataFrame")
    return result


def _normalize_holding_rows(frame: pd.DataFrame, target: Mapping[str, object], response_sha256: str, raw_path: str) -> list[dict[str, object]]:
    code_col = _column(frame, ("股票代码", "债券代码", "证券代码", "stock_code", "security_code"))
    name_col = _column(frame, ("股票名称", "债券名称", "证券名称", "stock_name", "security_name"))
    weight_col = _column(frame, ("占净值比例", "weight_pct", "weight"))
    period_col = _column(frame, ("季度", "报告期", "report_period"))
    if code_col is None or name_col is None or weight_col is None:
        return []
    rows: list[dict[str, object]] = []
    for raw in frame.to_dict(orient="records"):
        security_code = str(raw.get(code_col) or "").strip()
        weight = _finite(raw.get(weight_col))
        period = str(raw.get(period_col) or "").strip() if period_col else ""
        period_key = _period_key(period)
        if not security_code or weight is None or not period_key:
            continue
        rows.append({
            "fund_code": str(target["fund_code"]),
            "fund_name": str(target["fund_name"]),
            "asset_route": str(target["asset_route"]),
            "asset_type": str(target["holding_kind"]),
            "security_code": security_code,
            "security_name": str(raw.get(name_col) or "").strip(),
            "weight_pct": weight,
            "report_period": period,
            "report_period_key": period_key,
            "report_date": _report_date(period_key),
            "publication_date": None,
            "available_date": None,
            "date_status": "report_date_only",
            "date_reason": "holdings_interface_does_not_return_publication_date",
            "source_id": str(target["source_id"]),
            "source_interface": str(target["interface"]),
            "source_documentation": target["documentation"],
            "response_sha256": response_sha256,
            "raw_response_path": raw_path,
        })
    return rows


def _normalize_publication_rows(frame: pd.DataFrame, target: Mapping[str, object], response_sha256: str, raw_path: str) -> list[dict[str, object]]:
    title_col = _column(frame, ("公告标题", "title"))
    date_col = _column(frame, ("公告日期", "publication_date", "date"))
    id_col = _column(frame, ("报告ID", "report_id", "id"))
    if title_col is None or date_col is None:
        return []
    rows: list[dict[str, object]] = []
    for raw in frame.to_dict(orient="records"):
        title = str(raw.get(title_col) or "").strip()
        period_key = _period_key(title)
        publication_date = _date_text(raw.get(date_col))
        if not period_key or publication_date is None:
            continue
        rows.append({
            "fund_code": str(target["fund_code"]),
            "fund_name": str(target["fund_name"]),
            "report_period_key": period_key,
            "report_date": _report_date(period_key),
            "publication_date": publication_date,
            "available_date": publication_date,
            "date_status": "explicit_publication_date",
            "date_reason": "公告日期 returned by fund_announcement_report_em",
            "announcement_title": title,
            "report_id": str(raw.get(id_col) or "").strip() if id_col else "",
            "source_id": str(target["source_id"]),
            "source_interface": str(target["interface"]),
            "source_documentation": target["documentation"],
            "response_sha256": response_sha256,
            "raw_response_path": raw_path,
        })
    return rows


def _normalize_bar_frame(frame: pd.DataFrame) -> pd.DataFrame:
    date_col = _column(frame, ("日期", "date"))
    close_col = _column(frame, ("收盘", "close", "最新价", "adj_close"))
    if date_col is None or close_col is None:
        return pd.DataFrame()
    mapping = {
        "date": date_col,
        "open": _column(frame, ("开盘", "open")),
        "high": _column(frame, ("最高", "high")),
        "low": _column(frame, ("最低", "low")),
        "close": close_col,
        "volume": _column(frame, ("成交量", "volume")),
    }
    output = pd.DataFrame()
    output["date"] = pd.to_datetime(frame[mapping["date"]], errors="coerce").dt.strftime("%Y-%m-%d")
    for target, source in mapping.items():
        if target == "date":
            continue
        output[target] = pd.to_numeric(frame[source], errors="coerce") if source else np.nan
    output = output.dropna(subset=["date", "close"])
    output = output[output["close"] > 0].drop_duplicates("date", keep="last").sort_values("date")
    return output.reset_index(drop=True)


def _run_network_round(mode: str, manifest: Mapping[str, object], output_root: Path) -> dict[str, object]:
    try:
        import akshare as ak
    except Exception as exc:
        raise RuntimeError("akshare is required for network modes") from exc
    raw_dir = output_root / "raw"
    raw_dir.mkdir()
    result_rows: list[dict[str, object]] = []
    normalized_rows: list[dict[str, object]] = []
    bar_rows: list[dict[str, object]] = []
    for target in manifest["targets"]:
        target = dict(target)
        started = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        try:
            frame = _call_interface(ak, target)
            raw_bytes = _frame_json(frame)
            response_sha256 = _sha256_bytes(raw_bytes)
            raw_name = f"{target['target_id'].replace(':', '_')}-{response_sha256[:16]}.json"
            raw_path = raw_dir / raw_name
            raw_path.write_bytes(raw_bytes)
            result = {
                **target,
                "status": "PASS" if not frame.empty else "EMPTY_RESULT",
                "started_at_utc": started,
                "finished_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                "row_count": int(len(frame)),
                "columns": [str(column) for column in frame.columns],
                "response_sha256": response_sha256,
                "raw_response_path": str(raw_path.relative_to(output_root)).replace("\\", "/"),
                **CONTROLS,
            }
            normalization_error: Exception | None = None
            try:
                if mode == "holdings" and not frame.empty:
                    normalized_rows.extend(_normalize_holding_rows(frame, target, response_sha256, result["raw_response_path"]))
                elif mode == "publication" and not frame.empty:
                    normalized_rows.extend(_normalize_publication_rows(frame, target, response_sha256, result["raw_response_path"]))
                elif mode == "bars" and not frame.empty:
                    normalized = _normalize_bar_frame(frame)
                    if not normalized.empty:
                        bar_dir = output_root / "bars"
                        bar_dir.mkdir(exist_ok=True)
                        code = str(target["security_code"])
                        csv_path = bar_dir / f"{code.replace('/', '_')}.csv"
                        normalized.to_csv(csv_path, index=False, lineterminator="\n")
                        metadata = {
                            **target,
                            "artifact_type": "QDII_RESEARCH_UNDERLYING_BAR",
                            "price_basis": target["params"].get("adjust", ""),
                            "date_semantics": "supplier_dataframe_date",
                            "coverage_start": normalized["date"].min(),
                            "coverage_end": normalized["date"].max(),
                            "row_count": int(len(normalized)),
                            "csv_sha256": _sha256(csv_path),
                            "response_sha256": response_sha256,
                            "raw_response_path": result["raw_response_path"],
                            **CONTROLS,
                        }
                        (bar_dir / f"{code.replace('/', '_')}.metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2, default=_json_default) + "\n", encoding="utf-8")
                        bar_rows.append(metadata)
            except Exception as exc:
                normalization_error = exc
            if normalization_error is not None:
                result.update({
                    "status": "NORMALIZATION_ERROR",
                    "error_type": type(normalization_error).__name__,
                    "error": str(normalization_error),
                })
            result_rows.append(result)
        except Exception as exc:
            result_rows.append({
                **target,
                "status": "ERROR",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "started_at_utc": started,
                "finished_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                **CONTROLS,
            })
    results_path = output_root / "results.jsonl"
    results_path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True, default=_json_default) + "\n" for row in result_rows), encoding="utf-8")
    if mode in {"holdings", "publication"}:
        filename = "holdings.csv" if mode == "holdings" else "publication.csv"
        pd.DataFrame(normalized_rows).to_csv(output_root / filename, index=False, lineterminator="\n")
    summary = {
        **CONTROLS,
        "artifact_type": "QDII_RESEARCH_DATA_REPAIR_ROUND",
        "tool_id": TOOL_ID,
        "mode": mode,
        "target_count": len(result_rows),
        "pass_count": sum(row.get("status") == "PASS" for row in result_rows),
        "empty_count": sum(row.get("status") == "EMPTY_RESULT" for row in result_rows),
        "normalization_error_count": sum(row.get("status") == "NORMALIZATION_ERROR" for row in result_rows),
        "error_count": sum(row.get("status") == "ERROR" for row in result_rows),
        "normalized_row_count": len(normalized_rows),
        "bar_file_count": len(bar_rows),
        "raw_response_count": len(list(raw_dir.glob("*.json"))),
        "repository_writes": [],
    }
    (output_root / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def merge_publication_dates(holdings_path: Path, publication_path: Path, output_root: Path) -> dict[str, object]:
    holdings = _read_csv(holdings_path)
    publication = _read_csv(publication_path)
    required_h = {"fund_code", "report_period_key"}
    required_p = {"fund_code", "report_period_key", "publication_date", "available_date"}
    if not required_h.issubset(holdings.columns):
        raise ValueError(f"holdings missing columns: {sorted(required_h - set(holdings.columns))}")
    if not required_p.issubset(publication.columns):
        raise ValueError(f"publication missing columns: {sorted(required_p - set(publication.columns))}")
    publication = publication.sort_values(["fund_code", "report_period_key", "publication_date"])
    publication = publication.drop_duplicates(["fund_code", "report_period_key"], keep="first")
    date_columns = publication[["fund_code", "report_period_key", "publication_date", "available_date", "response_sha256", "raw_response_path"]].rename(columns={
        "response_sha256": "publication_response_sha256",
        "raw_response_path": "publication_raw_response_path",
    })
    merged = holdings.drop(columns=["publication_date", "available_date"], errors="ignore").merge(date_columns, on=["fund_code", "report_period_key"], how="left")
    merged["date_status"] = np.where(merged["available_date"].notna(), "explicit_publication_date", "report_date_only")
    merged["date_reason"] = np.where(merged["available_date"].notna(), "matched_fund_announcement_report_em", "no_matching_announcement_period")
    output_path = output_root / "holdings_enriched.csv"
    merged.to_csv(output_path, index=False, lineterminator="\n")
    summary = {
        **CONTROLS,
        "artifact_type": "QDII_RESEARCH_HOLDINGS_DATE_MERGE",
        "holdings_rows": len(holdings),
        "publication_rows": len(publication),
        "enriched_rows": len(merged),
        "explicit_publication_date_rows": int(merged["available_date"].notna().sum()),
        "report_date_only_rows": int(merged["available_date"].isna().sum()),
        "holdings_input_sha256": _sha256(holdings_path),
        "publication_input_sha256": _sha256(publication_path),
        "output_sha256": _sha256(output_path),
        "repository_writes": [],
    }
    (output_root / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def _load_records() -> list[dict[str, object]]:
    records, _ = discover_qdii_candidates(
        names_path=NAMES_PATH,
        universe_path=UNIVERSE_PATH,
        pool_path=POOL_PATH,
        profile_path=PROFILE_PATH,
    )
    return records


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("holdings", "publication", "merge", "bars"), required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--batch-index", type=int, default=0)
    parser.add_argument("--batch-size", type=int, default=MAX_TARGETS)
    parser.add_argument("--years", default=",".join(str(year) for year in DEFAULT_YEARS))
    parser.add_argument("--holdings", type=Path)
    parser.add_argument("--publication", type=Path)
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args(argv)
    output_root = _new_output_root(args.output_root)

    if args.mode == "merge":
        if args.holdings is None or args.publication is None:
            raise SystemExit("--mode merge requires --holdings and --publication")
        summary = merge_publication_dates(args.holdings, args.publication, output_root)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.mode == "bars":
        if args.holdings is None:
            raise SystemExit("--mode bars requires --holdings")
        holdings = _read_csv(args.holdings)
        targets, unresolved = build_bar_targets(holdings)
        inputs = {"holdings_path": str(args.holdings), "holdings_sha256": _sha256(args.holdings)}
        if unresolved:
            (output_root / "unresolved_mappings.json").write_text(json.dumps(unresolved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    elif args.mode == "holdings":
        records = _load_records()
        years = tuple(int(value.strip()) for value in args.years.split(",") if value.strip())
        targets = build_holding_targets(records, years=years)
        inputs = {"names_path": str(NAMES_PATH), "universe_path": str(UNIVERSE_PATH), "years": list(years)}
    else:
        records = _load_records()
        targets = build_publication_targets(records)
        inputs = {"names_path": str(NAMES_PATH), "universe_path": str(UNIVERSE_PATH)}

    manifest = build_manifest(args.mode, targets, batch_index=args.batch_index, batch_size=args.batch_size, inputs=inputs)
    manifest_path = output_root / "source_round_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.plan_only:
        summary = {**CONTROLS, "artifact_type": "QDII_RESEARCH_DATA_REPAIR_PLAN", "manifest_sha256": _sha256(manifest_path), "selected_target_count": manifest["target_count"], "inventory_count": manifest["inventory_count"], "repository_writes": []}
        (output_root / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    summary = _run_network_round(args.mode, manifest, output_root)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
