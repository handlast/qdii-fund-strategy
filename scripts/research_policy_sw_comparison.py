"""Replay a persisted SW first-level policy-factor comparison offline.

This is a separate, research-only robustness lane.  It joins the persisted
union factor/event views to a persisted ``index_hist_sw`` close panel, using
only event-declared first-level SW names.  It never fetches data, assigns a
formal target, registers a factor, or changes a Gate.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.policy_persistence import (  # noqa: E402
    DEFAULT_POLICY_DATASET_ID,
    POLICY_FACTOR_VIEW_TYPE,
    POLICY_PANEL_VIEW_TYPE,
    latest_view_path,
)
from scripts.research_policy_event_study import (  # noqa: E402
    DEFAULT_BOOTSTRAPS,
    DEFAULT_MIN_CONTROL,
    DEFAULT_SEED,
    HORIZONS,
    build_event_study,
)


DEFAULT_INDUSTRY_STORE_ROOT = Path(r"D:\tmp\policy_sw_history_20260831_r01")
DEFAULT_INDUSTRY_DATASET_ID = "policy_sw_history_20260831_r01"
DEFAULT_OUTPUT_DIR = Path(r"D:\tmp\policy_sw_comparison_20260831_r01")
VERSION = "policy-sw-comparison-v1"

# Fixed by the local AKShare documentation snapshot.  This is a comparison
# vocabulary, not a guessed mapping for any missing or new SW code.
SW_CODE_NAMES: dict[str, str] = {
    "801010": "农林牧渔",
    "801030": "基础化工",
    "801040": "钢铁",
    "801050": "有色金属",
    "801080": "电子",
    "801880": "汽车",
    "801110": "家用电器",
    "801120": "食品饮料",
    "801130": "纺织服饰",
    "801140": "轻工制造",
    "801150": "医药生物",
    "801160": "公用事业",
    "801170": "交通运输",
    "801180": "房地产",
    "801200": "商贸零售",
    "801210": "社会服务",
    "801780": "银行",
    "801790": "非银金融",
    "801230": "综合",
    "801710": "建筑材料",
    "801720": "建筑装饰",
    "801730": "电力设备",
    "801890": "机械设备",
    "801740": "国防军工",
    "801750": "计算机",
    "801760": "传媒",
    "801770": "通信",
    "801950": "煤炭",
    "801960": "石油石化",
    "801970": "环保",
    "801980": "美容护理",
}
SW_NAME_CODES = {name: code for code, name in SW_CODE_NAMES.items()}


class PolicySWComparisonError(RuntimeError):
    """Raised when the offline comparison input contract is invalid."""


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise PolicySWComparisonError(f"missing JSONL input: {path}")
    rows: list[dict[str, Any]] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PolicySWComparisonError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(value, dict):
            raise PolicySWComparisonError(f"JSONL row is not an object at {path}:{line_number}")
        rows.append(value)
    return rows


def _resolve_view(
    store_root: Path,
    *,
    view_type: str,
    logical_name: str,
    dataset_id: str,
) -> Path:
    path = latest_view_path(
        store_root,
        view_type=view_type,
        logical_name=logical_name,
        dataset_id=dataset_id,
    )
    if path is None:
        raise PolicySWComparisonError(
            f"persisted view is missing: {store_root} / {dataset_id} / {logical_name}"
        )
    return path


def load_close_panel(path: Path) -> dict[str, pd.Series]:
    """Load a normalized persisted close panel without filling dates."""

    rows = _read_jsonl(path)
    by_code: dict[str, list[tuple[pd.Timestamp, float]]] = defaultdict(list)
    seen: set[tuple[str, str]] = set()
    for row in rows:
        code = str(row.get("sw_code") or "").strip()
        date_text = str(row.get("date") or "").strip()[:10]
        if code not in SW_CODE_NAMES:
            raise PolicySWComparisonError(f"unknown SW code in close panel: {code!r}")
        date_value = pd.to_datetime(date_text, errors="coerce")
        try:
            close = float(row.get("close"))
        except (TypeError, ValueError) as exc:
            raise PolicySWComparisonError(f"invalid close for {code}/{date_text}") from exc
        if pd.isna(date_value) or not math.isfinite(close) or close <= 0:
            raise PolicySWComparisonError(f"invalid close row for {code}/{date_text}")
        key = (code, date_value.strftime("%Y-%m-%d"))
        if key in seen:
            raise PolicySWComparisonError(f"duplicate close row: {code}/{key[1]}")
        seen.add(key)
        by_code[code].append((date_value.normalize(), close))
    expected_codes = set(SW_CODE_NAMES)
    loaded_codes = set(by_code)
    if not loaded_codes:
        raise PolicySWComparisonError("close panel is empty")
    missing_codes = sorted(expected_codes - loaded_codes)
    if missing_codes:
        raise PolicySWComparisonError(
            "close panel is incomplete; missing SW codes: " + ", ".join(missing_codes)
        )
    result: dict[str, pd.Series] = {}
    for code, values in sorted(by_code.items()):
        values.sort(key=lambda item: item[0])
        index = pd.DatetimeIndex([item[0] for item in values])
        result[code] = pd.Series([item[1] for item in values], index=index, name=code)
    return result


def build_coarse_factor_rows(
    event_rows: Sequence[Mapping[str, Any]],
    factor_rows: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Aggregate THS candidate factors to unambiguous event-declared SW names."""

    if any(row.get("research_only") is not True for row in event_rows):
        raise PolicySWComparisonError("event input is not explicitly research_only")
    if any(row.get("research_only") is not True for row in factor_rows):
        raise PolicySWComparisonError("factor input is not explicitly research_only")
    event_names = {
        str(row.get("event_id") or ""): {
            str(name).strip() for name in row.get("sw_industry") or [] if str(name).strip()
        }
        for row in event_rows
        if str(row.get("event_id") or "").strip()
    }
    values: defaultdict[tuple[str, str], float] = defaultdict(float)
    event_ids: defaultdict[tuple[str, str], set[str]] = defaultdict(set)
    excluded = {"ambiguous_event_industry": 0, "unmapped_event_industry": 0, "invalid_factor": 0}
    for row in factor_rows:
        names: set[str] = set()
        ids = [str(value).strip() for value in row.get("event_ids") or [] if str(value).strip()]
        for event_id in ids:
            names.update(event_names.get(event_id, set()))
        if len(names) != 1:
            excluded["ambiguous_event_industry"] += 1
            continue
        code = SW_NAME_CODES.get(next(iter(names)))
        if code is None:
            excluded["unmapped_event_industry"] += 1
            continue
        date_text = str(row.get("event_date") or "").strip()[:10]
        try:
            value = float(row.get("factor_value"))
        except (TypeError, ValueError):
            excluded["invalid_factor"] += 1
            continue
        if not date_text or not math.isfinite(value):
            excluded["invalid_factor"] += 1
            continue
        key = (date_text, code)
        values[key] += value
        event_ids[key].update(ids)
    output = [
        {
            "event_date": date_text,
            "ths_code": code,
            "factor_value": round(value, 8),
            "event_ids": sorted(event_ids[(date_text, code)]),
            "mapping_basis": "event_declared_sw_first_level_comparison",
            "research_only": True,
        }
        for (date_text, code), value in sorted(values.items())
    ]
    return output, excluded


def _safe_output_dir(path: Path) -> bool:
    resolved = path.resolve()
    allowed_roots = ((ROOT / "tmp").resolve(), Path(r"D:\tmp").resolve())
    return any(resolved == root or root in resolved.parents for root in allowed_roots)


def _write_jsonl(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.write_text(
        "".join(_canonical(dict(row)) + "\n" for row in rows),
        encoding="utf-8",
        newline="\n",
    )


def run_comparison(
    *,
    industry_store_root: Path,
    industry_dataset_id: str,
    factor_store_root: Path,
    factor_dataset_id: str,
    output_dir: Path,
    min_control: int = DEFAULT_MIN_CONTROL,
    bootstraps: int = DEFAULT_BOOTSTRAPS,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    if not _safe_output_dir(output_dir):
        raise PolicySWComparisonError("output must be under D:\\tmp or the repository tmp directory")
    industry_panel = _resolve_view(
        industry_store_root,
        view_type="industry_comparison",
        logical_name="industry.close_panel",
        dataset_id=industry_dataset_id,
    )
    event_path = _resolve_view(
        factor_store_root,
        view_type=POLICY_PANEL_VIEW_TYPE,
        logical_name="policy.event_panel.events",
        dataset_id=factor_dataset_id,
    )
    factor_path = _resolve_view(
        factor_store_root,
        view_type=POLICY_FACTOR_VIEW_TYPE,
        logical_name="policy.factor.panel",
        dataset_id=factor_dataset_id,
    )
    closes = load_close_panel(industry_panel)
    event_rows = _read_jsonl(event_path)
    factor_rows = _read_jsonl(factor_path)
    coarse_rows, excluded = build_coarse_factor_rows(event_rows, factor_rows)
    summary = build_event_study(
        coarse_rows,
        closes,
        min_control=min_control,
        n_bootstrap=bootstraps,
        seed=seed,
    )
    summary["comparison_only"] = True
    summary["source"] = "persisted index_hist_sw first-level close panel"
    summary["mapping_summary"] = {
        "event_rows": len(event_rows),
        "factor_rows": len(factor_rows),
        "coarse_rows": len(coarse_rows),
        **excluded,
    }
    research_config = {
        "min_control": int(min_control),
        "n_bootstrap": int(bootstraps),
        "seed": int(seed),
    }
    inputs = {
        "industry_panel": {
            "path": str(industry_panel.resolve()),
            "sha256": _sha256(industry_panel),
        },
        "event_panel": {
            "path": str(event_path.resolve()),
            "sha256": _sha256(event_path),
        },
        "factor_panel": {
            "path": str(factor_path.resolve()),
            "sha256": _sha256(factor_path),
        },
        "industry_dataset_id": industry_dataset_id,
        "factor_dataset_id": factor_dataset_id,
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    output_paths = {
        "coarse_factor_panel": output_dir / "coarse_factor_panel.jsonl",
        "periods": output_dir / "event_study_periods.jsonl",
        "summary": output_dir / "research_summary.json",
        "manifest": output_dir / "manifest.json",
    }
    manifest_path = output_paths["manifest"]
    if not manifest_path.is_file() and any(output_dir.iterdir()):
        raise PolicySWComparisonError(
            "output directory is non-empty without a manifest; choose a new directory"
        )
    if manifest_path.is_file():
        prior = json.loads(manifest_path.read_text(encoding="utf-8"))
        if prior.get("inputs") != inputs or prior.get("research_config") != research_config:
            raise PolicySWComparisonError(
                "output directory contains a different input lineage or research config; choose a new directory"
            )
    _write_jsonl(output_paths["coarse_factor_panel"], coarse_rows)
    _write_jsonl(
        output_paths["periods"],
        [
            {"horizon": horizon, **row}
            for horizon in HORIZONS
            for row in summary["results"]["periods"][str(horizon)]
        ],
    )
    output_paths["summary"].write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    manifest = {
        "artifact_type": "policy_sw_comparison_manifest",
        "artifact_version": VERSION,
        "comparison_only": True,
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "network_calls": 0,
        "llm_calls": 0,
        "research_config": research_config,
        "inputs": inputs,
        "mapping_summary": summary["mapping_summary"],
        "outputs": {
            name: {"path": str(path.resolve()), "sha256": _sha256(path)}
            for name, path in output_paths.items()
            if name != "manifest"
        },
        "summary": summary,
    }
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--industry-store-root", type=Path, default=DEFAULT_INDUSTRY_STORE_ROOT)
    parser.add_argument("--industry-dataset-id", default=DEFAULT_INDUSTRY_DATASET_ID)
    parser.add_argument("--factor-store-root", type=Path, default=ROOT / "data" / "research" / "persistent_store")
    parser.add_argument("--factor-dataset-id", default=DEFAULT_POLICY_DATASET_ID)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--min-control", type=int, default=DEFAULT_MIN_CONTROL)
    parser.add_argument("--bootstraps", type=int, default=DEFAULT_BOOTSTRAPS)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args(argv)
    try:
        manifest = run_comparison(
            industry_store_root=args.industry_store_root,
            industry_dataset_id=args.industry_dataset_id,
            factor_store_root=args.factor_store_root,
            factor_dataset_id=args.factor_dataset_id,
            output_dir=args.output_dir,
            min_control=args.min_control,
            bootstraps=args.bootstraps,
            seed=args.seed,
        )
    except (OSError, ValueError, PolicySWComparisonError) as exc:
        print(f"policy SW comparison blocked: {exc}")
        return 2
    print(
        "policy SW comparison: "
        f"coarse_rows={manifest['mapping_summary']['coarse_rows']}, "
        f"network_calls={manifest['network_calls']}, comparison_only=true"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
