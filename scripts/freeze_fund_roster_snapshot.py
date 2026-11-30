"""Freeze a reproducible, research-only current AKShare fund roster snapshot.

The historical five-year roster is unavailable locally.  This command keeps
the three source responses needed to identify the current exact type without
pretending that the result is the historical 5,032-fund roster.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.fund_classification import (  # noqa: E402
    AKSHARE_FUND_PUBLIC_SNAPSHOT_SHA256,
    AKSHARE_STOCK_SNAPSHOT_SHA256,
    FundRecord,
    canonical_json,
    response_hash,
)


TARGET_COUNT = 5032
SCHEMA = "fund-roster-snapshot-v1"
DEFAULT_OUTPUT_ROOT = ROOT / "data" / "research" / "fund_classification" / "rosters"


class SnapshotError(RuntimeError):
    """Raised when a source response cannot be frozen without silent loss."""


def _records(value: Any) -> list[dict[str, Any]]:
    if hasattr(value, "to_dict"):
        try:
            rows = value.to_dict("records")
            if isinstance(rows, list):
                return [dict(row) for row in rows if isinstance(row, Mapping)]
        except (TypeError, ValueError):
            pass
    if isinstance(value, Mapping):
        return [dict(value)]
    try:
        return [dict(row) for row in value if isinstance(row, Mapping)]
    except TypeError:
        return []


def _field(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in row:
            return row[name]
    normalized = {
        re.sub(r"[\s_\-]", "", str(key)).lower(): value for key, value in row.items()
    }
    for name in names:
        key = re.sub(r"[\s_\-]", "", name).lower()
        if key in normalized:
            return normalized[key]
    return None


def _code(value: Any) -> str:
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    if not text.isdigit() or not text or len(text) > 6:
        raise SnapshotError(f"invalid fund code in source response: {value!r}")
    return text.zfill(6)


def _type(value: Any) -> str:
    text = re.sub(r"\s+", "", str(value or "").strip())
    return re.sub(r"[－—]", "-", text)


def _is_mixed_equity(value: Any) -> bool:
    return _type(value) == "混合型-偏股"


def _frame_csv(value: Any, rows: Sequence[Mapping[str, Any]]) -> bytes:
    if hasattr(value, "to_csv"):
        try:
            return str(value.to_csv(index=False)).encode("utf-8")
        except (TypeError, ValueError):
            pass
    columns: list[str] = []
    for row in rows:
        for key in row:
            if str(key) not in columns:
                columns.append(str(key))
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=columns, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows({str(key): value for key, value in row.items()} for row in rows)
    return stream.getvalue().encode("utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _code_index(rows: Sequence[Mapping[str, Any]], *, source: str) -> dict[str, Mapping[str, Any]]:
    result: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        code = _code(_field(row, "基金代码", "代码", "fund_code", "code"))
        if code in result:
            raise SnapshotError(f"duplicate fund code {code} in {source}")
        result[code] = row
    return result


def build_exact_roster(
    rank_rows: Sequence[Mapping[str, Any]],
    type_rows: Sequence[Mapping[str, Any]],
    *,
    rank_source: str,
    type_source: str = "fund_name_em",
) -> list[dict[str, Any]]:
    """Join ranking rows to an explicit type field, never infer type by name."""

    typed_rows = _code_index(type_rows, source=type_source)
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for row in rank_rows:
        code = _code(_field(row, "基金代码", "代码", "fund_code", "code"))
        if code in seen:
            raise SnapshotError(f"duplicate fund code {code} in {rank_source}")
        seen.add(code)
        typed_row = typed_rows.get(code)
        fund_type = _field(typed_row or {}, "类型", "基金类型", "fund_type", "type")
        if not _is_mixed_equity(fund_type):
            continue
        name = _field(row, "基金简称", "简称", "基金名称", "fund_name", "name")
        if not str(name or "").strip():
            raise SnapshotError(f"fund {code} has no name in {rank_source}")
        record = FundRecord(code, str(name or "").strip(), "混合型-偏股")
        result.append(
            {
                "fund_code": record.code,
                "fund_name": record.name,
                "fund_type": "混合型-偏股",
                "share_class": record.share_class,
                "rank": _field(row, "序号", "rank"),
                "as_of": _field(row, "日期", "as_of", "date"),
                "source": f"{rank_source}+{type_source}",
                "source_type": type_source,
            }
        )
    return result


def _write_bytes(path: Path, data: bytes) -> dict[str, Any]:
    path.write_bytes(data)
    return {"path": path.name, "bytes": len(data), "sha256": _sha256(data)}


def _write_json(path: Path, value: Mapping[str, Any]) -> dict[str, Any]:
    data = (canonical_json(value) + "\n").encode("utf-8")
    return _write_bytes(path, data)


def _roster_csv(rows: Sequence[Mapping[str, Any]]) -> bytes:
    columns = ("fund_code", "fund_name", "fund_type", "share_class", "rank", "as_of", "source", "source_type")
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows({column: row.get(column, "") for column in columns} for row in rows)
    return stream.getvalue().encode("utf-8")


def _roster_summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    codes = [str(row["fund_code"]) for row in rows]
    return {
        "count": len(rows),
        "unique_code_count": len(set(codes)),
        "code_hash": response_hash(codes),
        "share_class_counts": {
            "A": sum(row.get("share_class") == "A" for row in rows),
            "C": sum(row.get("share_class") == "C" for row in rows),
            "other": sum(row.get("share_class") not in {"A", "C"} for row in rows),
        },
    }


def freeze_snapshot(*, output_root: Path = DEFAULT_OUTPUT_ROOT, run_id: str | None = None) -> Path:
    try:
        import akshare as ak
    except Exception as exc:  # pragma: no cover - depends on the environment
        raise SnapshotError("AKShare is required to create a current snapshot") from exc

    run_id = run_id or f"akshare-current-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    run_dir = output_root / run_id
    if run_dir.exists():
        raise SnapshotError(f"refusing to overwrite existing snapshot: {run_dir}")
    run_dir.mkdir(parents=True, exist_ok=False)

    rank_all_frame = ak.fund_open_fund_rank_em(symbol="全部")
    rank_mixed_frame = ak.fund_open_fund_rank_em(symbol="混合型")
    type_frame = ak.fund_name_em()
    rank_all = _records(rank_all_frame)
    rank_mixed = _records(rank_mixed_frame)
    typed_rows = _records(type_frame)
    if not rank_all or not rank_mixed or not typed_rows:
        raise SnapshotError("AKShare returned an empty roster source response")

    artifacts: list[dict[str, Any]] = []
    raw_sources: dict[str, dict[str, Any]] = {}
    for name, frame, rows, api, parameters in (
        ("rank_all.csv", rank_all_frame, rank_all, "fund_open_fund_rank_em", {"symbol": "全部"}),
        ("rank_mixed.csv", rank_mixed_frame, rank_mixed, "fund_open_fund_rank_em", {"symbol": "混合型"}),
        ("fund_name.csv", type_frame, typed_rows, "fund_name_em", {}),
    ):
        artifact = _write_bytes(run_dir / name, _frame_csv(frame, rows))
        artifacts.append(artifact)
        raw_sources[name] = {
            "api": f"ak.{api}",
            "parameters": parameters,
            "row_count": len(rows),
            "unique_code_count": len(_code_index(rows, source=api)),
            "response_hash": artifact["sha256"],
            "artifact": artifact["path"],
        }

    all_exact = build_exact_roster(
        rank_all,
        typed_rows,
        rank_source="ak.fund_open_fund_rank_em(symbol='全部')",
        type_source="ak.fund_name_em",
    )
    mixed_exact = build_exact_roster(
        rank_mixed,
        typed_rows,
        rank_source="ak.fund_open_fund_rank_em(symbol='混合型')",
        type_source="ak.fund_name_em",
    )
    artifacts.append(_write_bytes(run_dir / "roster_all_exact_type.csv", _roster_csv(all_exact)))
    artifacts.append(_write_bytes(run_dir / "roster_mixed_exact_type.csv", _roster_csv(mixed_exact)))
    all_summary = _roster_summary(all_exact)
    mixed_summary = _roster_summary(mixed_exact)
    target_match = all_summary["count"] == TARGET_COUNT
    manifest = {
        "schema": SCHEMA,
        "snapshot_id": run_id,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "akshare_version": getattr(ak, "__version__", None),
        "source": {
            "provider": "AKShare",
            "documentation_manifest_sha256": {
                "fund_public": AKSHARE_FUND_PUBLIC_SNAPSHOT_SHA256,
                "stock": AKSHARE_STOCK_SNAPSHOT_SHA256,
            },
            "semantic_boundary": "supplier/aggregator research input; not official evidence",
            "raw_responses": raw_sources,
        },
        "selection": {
            "primary_roster": "roster_all_exact_type.csv",
            "eligibility_rule": "fund_name_em explicit 基金类型 == 混合型-偏股, joined to fund_open_fund_rank_em(symbol=全部)",
            "type_source": "ak.fund_name_em",
            "secondary_roster": "roster_mixed_exact_type.csv",
            "no_name_inference": True,
            "a_c_shares_independent": True,
        },
        "historical_target": {
            "label": "historical mixed-equity roster",
            "expected_count": TARGET_COUNT,
            "matched": target_match,
            "status": "current_count_match" if target_match else "current_count_mismatch",
            "membership_provenance": "current rank/type intersection; historical membership date is not independently proven",
            "reason": None if target_match else "current rank/type intersection does not contain the expected 5,032 funds",
        },
        "candidates": {
            "roster_all_exact_type": all_summary,
            "roster_mixed_exact_type": mixed_summary,
        },
        "artifacts": artifacts,
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }
    _write_json(run_dir / "manifest.json", manifest)
    return run_dir


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Freeze a current AKShare fund roster for research")
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--run-id", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = freeze_snapshot(output_root=args.output_root, run_id=args.run_id)
    print(json.dumps({"snapshot_dir": str(path), "manifest": str(path / "manifest.json")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
