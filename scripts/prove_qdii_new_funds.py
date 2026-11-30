#!/usr/bin/env python3
"""Capture a bounded AKShare cross-check for newly listed QDII codes.

The script is research-only.  It writes a JSON snapshot and a short report
only below ``D:\\tmp`` and never changes ``data``/``results`` or Gate state.
AKShare output is treated as aggregator/comparison evidence, not official
identity or production evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import math
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping


ROOT = Path(__file__).resolve().parents[1]
TARGET_CODES = (
    "027450",
    "027451",
    "027755",
    "027756",
    "028041",
    "028042",
    "028491",
)
SIBLING_CODE = "080006"
ALLOWED_OUTPUT_ROOT = Path(r"D:\tmp")
CONTROLS = {
    "official_identity_proven": False,
    "research_only": True,
    "gate_unlock": False,
    "production_allowed": False,
    "repository_writes": [],
    "data_or_results_written": False,
}


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _scalar(value: object) -> object:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return _scalar(item())
        except Exception:
            pass
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _normalize_code(value: object) -> str:
    text = str(value or "").strip().split(".")[0]
    return text.zfill(6) if text.isdigit() and len(text) <= 6 else ""


def _code_column(columns: list[str]) -> str | None:
    for name in ("基金代码", "代码", "fund_code", "code"):
        if name in columns:
            return name
    return None


def _frame_snapshot(
    dataframe: Any,
    *,
    targets: tuple[str, ...] = (),
    include_records: bool = False,
) -> dict[str, Any]:
    columns = [str(column) for column in dataframe.columns]
    records = [
        {str(key): _scalar(value) for key, value in row.items()}
        for row in dataframe.to_dict("records")
    ]
    result: dict[str, Any] = {
        "status": "OK",
        "row_count": len(records),
        "columns": columns,
        "normalized_response_sha256": _digest(records),
    }
    code_column = _code_column(columns)
    if code_column and targets:
        result["target_records"] = [
            row
            for row in records
            if _normalize_code(row.get(code_column)) in set(targets)
        ]
    if include_records:
        result["records"] = records
    return result


def _invoke(
    function: Any,
    kwargs: Mapping[str, object],
    *,
    targets: tuple[str, ...] = (),
    include_records: bool = False,
) -> dict[str, Any]:
    try:
        return _frame_snapshot(
            function(**kwargs), targets=targets, include_records=include_records
        )
    except Exception as exc:
        return {
            "status": "ERROR",
            "error_type": type(exc).__name__,
            "error": str(exc),
        }


def _field_map(snapshot: Mapping[str, Any]) -> dict[str, object]:
    if snapshot.get("status") != "OK":
        return {}
    return {
        str(row.get("字段")): row.get("值")
        for row in snapshot.get("records", [])
        if isinstance(row, Mapping)
    }


def _overview_row(snapshot: Mapping[str, Any]) -> dict[str, object]:
    records = snapshot.get("records")
    if snapshot.get("status") == "OK" and records:
        return dict(records[0])
    return {}


def _history_summary(snapshot: Mapping[str, Any]) -> dict[str, Any]:
    if snapshot.get("status") != "OK":
        return dict(snapshot)
    records = snapshot.get("records", [])
    date_key = next(
        (
            key
            for key in ("净值日期", "日期", "date")
            if records and key in records[0]
        ),
        None,
    )
    dates = sorted(
        str(row.get(date_key))[:10]
        for row in records
        if date_key and row.get(date_key)
    )
    return {
        "row_count": snapshot.get("row_count", 0),
        "columns": snapshot.get("columns", []),
        "normalized_response_sha256": snapshot.get("normalized_response_sha256"),
        "coverage_start": dates[0] if dates else None,
        "coverage_end": dates[-1] if dates else None,
        "records": records,
    }


def _validate_output_root(value: Path) -> Path:
    root = value.resolve()
    allowed = ALLOWED_OUTPUT_ROOT.resolve()
    try:
        root.relative_to(allowed)
    except ValueError as exc:
        raise ValueError(f"output root must be below {allowed}") from exc
    if root.exists():
        if any(root.iterdir()):
            raise ValueError(f"output root must be new and empty: {root}")
    else:
        root.mkdir(parents=True, exist_ok=False)
    return root


def _capture(output_root: Path) -> dict[str, Any]:
    lib_dir = ROOT / "_libs"
    if lib_dir.is_dir():
        sys.path.insert(0, str(lib_dir))
    import akshare as ak

    new_found_ths = {
        status: _invoke(
            ak.fund_new_found_ths,
            {"symbol": status},
            targets=TARGET_CODES,
        )
        for status in ("全部", "发行中", "将发行")
    }
    new_found_em = _invoke(
        ak.fund_new_found_em,
        {},
        targets=TARGET_CODES,
    )
    info = {
        code: _invoke(ak.fund_info_ths, {"symbol": code}, include_records=True)
        for code in TARGET_CODES + (SIBLING_CODE,)
    }
    overview = {
        code: _invoke(ak.fund_overview_em, {"symbol": code}, include_records=True)
        for code in TARGET_CODES + (SIBLING_CODE,)
    }
    history = {
        code: {
            indicator: _history_summary(
                _invoke(
                    ak.fund_open_fund_info_em,
                    {
                        "symbol": code,
                        "indicator": indicator,
                        "period": "成立以来",
                    },
                    include_records=True,
                )
            )
            for indicator in ("单位净值走势", "累计净值走势")
        }
        for code in TARGET_CODES + (SIBLING_CODE,)
    }

    ths_matches = {code: [] for code in TARGET_CODES}
    for status, snapshot in new_found_ths.items():
        for row in snapshot.get("target_records", []):
            code = _normalize_code(row.get("基金代码"))
            if code in ths_matches:
                ths_matches[code].append(
                    {"status_filter": status, "record": row}
                )

    assessments: dict[str, Any] = {}
    for code in TARGET_CODES:
        info_fields = _field_map(info[code])
        overview_row = _overview_row(overview[code])
        unit = history[code]["单位净值走势"]
        if code != "028491":
            listed = bool(ths_matches[code])
            assessments[code] = {
                "classification": "NEW_ISSUE_LISTED" if listed else "UNPROVEN",
                "conclusion": (
                    "新发列表直接列出；当前未成立，历史单位/累计净值均为空。"
                    if listed
                    else "本轮未在新发列表命中，不能据此证明。"
                ),
                "evidence": {
                    "ths_new_found_matches": ths_matches[code],
                    "overview_issue_date": overview_row.get("发行日期"),
                    "overview_established_or_scale": overview_row.get("成立日期/规模"),
                    "info_fund_type": info_fields.get("基金类型"),
                    "unit_nav_rows": unit.get("row_count", 0),
                    "acc_nav_rows": history[code]["累计净值走势"].get("row_count", 0),
                },
            }
            continue

        first_nav = unit.get("coverage_start")
        established = str(info_fields.get("成立日期") or "").strip()
        new_share_proven = (
            info_fields.get("基金类型") == "QDII"
            and established == "2026-07-29"
            and first_nav == "2026-07-29"
            and str(overview_row.get("成立日期/规模") or "").startswith(
                "2026年07月29日"
            )
        )
        sibling_overview = _overview_row(overview[SIBLING_CODE])
        sibling_unit = history[SIBLING_CODE]["单位净值走势"]
        old_underlying = (
            str(overview_row.get("发行日期") or "").startswith("2010年")
            and str(sibling_overview.get("成立日期/规模") or "").startswith("2010年")
            and sibling_unit.get("coverage_start") == "2010-05-26"
        )
        assessments[code] = {
            "classification": (
                "NEW_SHARE_CLASS_OF_EXISTING_QDII"
                if new_share_proven and old_underlying
                else "UNPROVEN"
            ),
            "conclusion": (
                "028491 是 2026-07-29 成立且首日有净值的 QDII-C 新份额；"
                "其底层基金不是新产品，因为发行日为 2010 年且 A 份额 080006 有 2010 年历史。"
                if new_share_proven and old_underlying
                else "本轮证据不足以完成新份额分类。"
            ),
            "evidence": {
                "fund_info_ths_fields": info_fields,
                "overview": overview_row,
                "unit_nav_history": unit,
                "sibling_code": SIBLING_CODE,
                "sibling_overview": sibling_overview,
                "sibling_unit_nav_history": sibling_unit,
            },
        }

    doc_manifest = ROOT / ".agents" / "skills" / "akshare" / "references" / "manifest.json"
    payload: dict[str, Any] = {
        "schema_version": 1,
        "artifact_type": "QDII_NEW_FUND_IDENTITY_CROSS_CHECK",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "akshare_version": getattr(ak, "__version__", None),
        "installed_package_version": importlib.metadata.version("akshare"),
        "documentation_manifest": {
            "path": str(doc_manifest),
            "sha256": _file_digest(doc_manifest),
            "apis": [
                "fund_new_found_ths",
                "fund_new_found_em",
                "fund_info_ths",
                "fund_overview_em",
                "fund_open_fund_info_em",
            ],
        },
        "targets": list(TARGET_CODES),
        "new_found_ths": new_found_ths,
        "new_found_em": new_found_em,
        "fund_info_ths": info,
        "fund_overview_em": overview,
        "nav_history": history,
        "assessments": assessments,
        "research_boundary": {
            "source_role": "AKShare aggregator/comparison interface",
            **CONTROLS,
        },
    }
    payload["evidence_sha256"] = _digest(payload)
    (output_root / "evidence_snapshot.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    lines = [
        "# QDII 新基金交叉证明（研究用）",
        "",
        "- 证据快照 SHA-256: " + str(payload["evidence_sha256"]),
        "- AKShare: " + str(payload["akshare_version"]),
        "",
        "| 代码 | 结论 | 关键事实 |",
        "|---|---|---|",
    ]
    for code in TARGET_CODES:
        item = assessments[code]
        evidence = item["evidence"]
        if code != "028491":
            fact = (
                "THS 新发列表命中；发行日 "
                + str(evidence["overview_issue_date"])
                + "；NAV 行数 "
                + str(evidence["unit_nav_rows"])
                + "/"
                + str(evidence["acc_nav_rows"])
            )
        else:
            fact = (
                "成立日/首个 NAV "
                + str(evidence["fund_info_ths_fields"].get("成立日期"))
                + "/"
                + str(evidence["unit_nav_history"].get("coverage_start"))
                + "；A 份额 080006 首日 "
                + str(evidence["sibling_unit_nav_history"].get("coverage_start"))
            )
        lines.append(
            "| "
            + code
            + " | "
            + str(item["classification"])
            + " | "
            + fact
            + " |"
        )
    lines.extend(
        [
            "",
            "解释：前六个代码是当前新发/发行中/将发行的六个 QDII 份额；028491 是现有 2010 年底层 QDII 的 2026 年新 C 份额，不应按全新底层基金计数。",
            "",
            "AKShare 只能提供聚合/比较证据，不能替代官方身份、许可证或 Gate 证据。",
        ]
    )
    (output_root / "proof_report.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    report_hash = _file_digest(output_root / "proof_report.md")
    (output_root / "SHA256.txt").write_text(
        "evidence_snapshot.json  "
        + str(payload["evidence_sha256"])
        + "\nproof_report.md  "
        + report_hash
        + "\n",
        encoding="utf-8",
    )
    return {
        "output_root": str(output_root),
        "evidence_sha256": payload["evidence_sha256"],
        "report_sha256": report_hash,
        "assessments": {
            code: assessments[code]["classification"] for code in TARGET_CODES
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        output_root = _validate_output_root(args.output_root)
        print(json.dumps(_capture(output_root), ensure_ascii=False, sort_keys=True))
    except (OSError, RuntimeError, ValueError, ImportError) as exc:
        print(f"prove_qdii_new_funds failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
