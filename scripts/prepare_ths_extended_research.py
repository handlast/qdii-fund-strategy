"""Prepare extended THS inputs from persisted objects without network access.

The script joins the bounded 2021--2022 THS history round with the existing
2023+ persisted industry views for the 16 policy-mapped codes.  It writes only
research inputs below ``D:\\tmp`` and never modifies ``data/**`` or a Gate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.policy_persistence import latest_view_paths  # noqa: E402
from scripts.harvest_industry_ths_history import TARGET_CODES  # noqa: E402


DEFAULT_NEW_ROOT = Path(r"D:\tmp\ths_industry_history_20260831_r01")
DEFAULT_FACTOR_STORE_ROOT = ROOT / "data" / "research" / "persistent_store"
DEFAULT_FACTOR_DATASET_ID = "policy_factor_union_scope_20260831_v4"
DEFAULT_OUTPUT_ROOT = Path(r"D:\tmp\ths_industry_extended_20260831_r01")
VERSION = "ths-industry-extended-preparation-v1"


class THSExtendedPreparationError(RuntimeError):
    """Raised when persisted THS inputs cannot be joined safely."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _safe_output_root(path: Path) -> bool:
    resolved = path.resolve()
    root = Path(r"D:\tmp").resolve()
    return resolved == root or root in resolved.parents


def _read_new_panel(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        raise THSExtendedPreparationError(f"new history panel is missing: {path}")
    rows: dict[str, dict[str, Any]] = {}
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise THSExtendedPreparationError(f"invalid new panel JSONL at line {line_number}") from exc
        code = str(row.get("sw_code") or "").strip()
        date_text = str(row.get("date") or "").strip()[:10]
        if code not in TARGET_CODES or not date_text:
            raise THSExtendedPreparationError(f"invalid new panel row at line {line_number}")
        try:
            close = float(row.get("close"))
        except (TypeError, ValueError) as exc:
            raise THSExtendedPreparationError(f"invalid new panel close at line {line_number}") from exc
        if not math.isfinite(close) or close <= 0:
            raise THSExtendedPreparationError(f"non-positive new panel close at line {line_number}")
        key = f"{code}|{date_text}"
        if key in rows:
            raise THSExtendedPreparationError(f"duplicate new panel row: {key}")
        rows[key] = {"date": date_text, "close": close, "sw_code": code}
    if {key.split("|", 1)[0] for key in rows} != set(TARGET_CODES):
        raise THSExtendedPreparationError("new history panel does not contain all target codes")
    return rows


def _read_old_file(path: Path, code: str) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        raise THSExtendedPreparationError(f"persisted current history is missing: {path}")
    try:
        frame = pd.read_csv(path)
    except (OSError, pd.errors.ParserError, ValueError) as exc:
        raise THSExtendedPreparationError(f"cannot read persisted current history: {path}") from exc
    if not {"date", "close"}.issubset(frame.columns):
        raise THSExtendedPreparationError(f"current history lacks date/close: {path}")
    dates = pd.to_datetime(frame["date"], errors="coerce").dt.strftime("%Y-%m-%d")
    closes = pd.to_numeric(frame["close"], errors="coerce")
    if dates.isna().any() or closes.isna().any() or (closes <= 0).any() or dates.duplicated().any():
        raise THSExtendedPreparationError(f"invalid current history values: {path}")
    return {
        f"{code}|{date_text}": {"date": date_text, "close": float(close), "sw_code": code}
        for date_text, close in zip(dates, closes)
    }


def merge_close_rows(
    new_rows: Mapping[str, Mapping[str, Any]],
    old_rows: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Merge two immutable rows, rejecting conflicting overlap."""

    merged = {key: dict(row) for key, row in old_rows.items()}
    for key, row in new_rows.items():
        prior = merged.get(key)
        if prior is not None and float(prior["close"]) != float(row["close"]):
            raise THSExtendedPreparationError(f"conflicting close overlap: {key}")
        merged[key] = dict(row)
    return [merged[key] for key in sorted(merged)]


def prepare(
    *,
    new_root: Path,
    factor_store_root: Path,
    factor_dataset_id: str,
    output_root: Path,
) -> dict[str, Any]:
    if not _safe_output_root(output_root):
        raise THSExtendedPreparationError("output root must stay below D:\\tmp")
    new_views = sorted(new_root.glob("views/industry_comparison/ths_history.close_panel.*.jsonl"))
    if len(new_views) != 1:
        raise THSExtendedPreparationError("new history store must contain exactly one close panel view")
    new_panel = new_views[0]
    persisted = latest_view_paths(
        factor_store_root,
        view_type="industry_input",
        logical_prefix="industry.close.",
        dataset_id=factor_dataset_id,
        logical_names=[f"industry.close.{code}" for code in TARGET_CODES],
        require_complete=True,
        require_common_round=True,
    )
    if len(persisted) != len(TARGET_CODES):
        raise THSExtendedPreparationError("persisted current THS input set is incomplete")
    new_rows = _read_new_panel(new_panel)
    input_manifest = {
        "schema_version": VERSION,
        "new_panel": {"path": str(new_panel.resolve()), "sha256": _sha256(new_panel)},
        "current_views": {
            code: {
                "path": str(persisted[f"industry.close.{code}"].resolve()),
                "sha256": _sha256(persisted[f"industry.close.{code}"].resolve()),
            }
            for code in TARGET_CODES
        },
        "factor_dataset_id": factor_dataset_id,
        "codes": list(TARGET_CODES),
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
    }
    input_hash = _sha256_bytes(_canonical(input_manifest).encode("utf-8"))
    output_root.mkdir(parents=True, exist_ok=True)
    manifest_path = output_root / "manifest.json"
    if manifest_path.is_file():
        try:
            prior = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise THSExtendedPreparationError("extended input manifest is unreadable") from exc
        if prior.get("input_manifest") != input_manifest:
            raise THSExtendedPreparationError(
                "output directory contains a different input lineage; choose a new directory"
            )
    elif any(output_root.iterdir()):
        raise THSExtendedPreparationError(
            "output directory is non-empty without a manifest; choose a new directory"
        )

    outputs: dict[str, Any] = {}
    all_rows: dict[str, list[dict[str, Any]]] = {}
    for code in TARGET_CODES:
        old_rows = _read_old_file(persisted[f"industry.close.{code}"], code)
        rows = merge_close_rows(
            {key: row for key, row in new_rows.items() if key.startswith(f"{code}|")},
            old_rows,
        )
        if len(rows) < 2 or rows[0]["date"] >= rows[-1]["date"]:
            raise THSExtendedPreparationError(f"invalid merged date range: {code}")
        dates = [row["date"] for row in rows]
        if len(dates) != len(set(dates)):
            raise THSExtendedPreparationError(f"merged dates are not unique: {code}")
        all_rows[code] = rows
    calendars = {tuple(row["date"] for row in rows) for rows in all_rows.values()}
    if len(calendars) != 1:
        raise THSExtendedPreparationError("merged THS calendars differ")
    # Validate the complete set before writing any output file.  A failed
    # preparation must not leave a directory that looks like a usable input
    # set but has no matching manifest.
    for code in TARGET_CODES:
        rows = all_rows[code]
        output_path = output_root / f"{code}.csv"
        output_path.write_text(
            "date,close\n" + "".join(f"{row['date']},{row['close']}\n" for row in rows),
            encoding="utf-8",
            newline="\n",
        )
        outputs[code] = {
            "path": str(output_path.resolve()),
            "sha256": _sha256(output_path),
            "rows": len(rows),
            "min_date": rows[0]["date"],
            "max_date": rows[-1]["date"],
        }
    manifest = {
        "artifact_type": VERSION,
        "input_manifest": input_manifest,
        "input_manifest_sha256": input_hash,
        "outputs": outputs,
        "calendar": {"rows": len(next(iter(calendars))), "min_date": min(row["date"] for row in next(iter(all_rows.values()))), "max_date": max(row["date"] for row in next(iter(all_rows.values())))},
        "research_only": True,
        "gate_unlock": False,
        "production_allowed": False,
        "network_calls": 0,
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--new-root", type=Path, default=DEFAULT_NEW_ROOT)
    parser.add_argument("--factor-store-root", type=Path, default=DEFAULT_FACTOR_STORE_ROOT)
    parser.add_argument("--factor-dataset-id", default=DEFAULT_FACTOR_DATASET_ID)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    args = parser.parse_args(argv)
    try:
        manifest = prepare(
            new_root=args.new_root,
            factor_store_root=args.factor_store_root,
            factor_dataset_id=args.factor_dataset_id,
            output_root=args.output_root,
        )
    except (OSError, ValueError, THSExtendedPreparationError) as exc:
        print(f"THS extended preparation blocked: {exc}")
        return 2
    print(
        "THS extended preparation: "
        f"codes={len(manifest['outputs'])}, rows={manifest['calendar']['rows']}, network_calls=0"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
