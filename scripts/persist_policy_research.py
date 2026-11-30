"""Persist local policy-factor research into the append-only research store.

This command imports already-existing local files only.  It does not fetch,
call an LLM, approve a source, or promote a factor.  Source and derived files
are stored as content-addressed objects and exposed through immutable views;
the SQLite catalog is the resolver, while ``tmp`` remains an input workspace.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import tempfile
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.local_research_store import (  # noqa: E402
    DEFAULT_STORE_ROOT,
    LocalResearchStore,
    LocalResearchStoreError,
    StoredObservation,
    canonical_json,
    sha256_bytes,
)
from core.policy_persistence import (  # noqa: E402
    POLICY_FACTOR_VIEW_TYPE,
    POLICY_INPUT_VIEW_TYPE,
    POLICY_PANEL_VIEW_TYPE,
    POLICY_PERSISTENCE_VERSION,
)


POLICY_ROOT = ROOT / "tmp" / "policy_5y_backfill_20260827_r01"
DEFAULT_PANEL_DIR = POLICY_ROOT / "policy_event_factor_panel_20260830_r02"
DEFAULT_RESEARCH_DIR = ROOT / "tmp" / "policy_factor_research_20260830_r01"
DEFAULT_FUND_DIR = ROOT / "tmp" / "policy_fund_factor_research_20260830_r01"
DEFAULT_FUND_RETURN_DIR = ROOT / "tmp" / "policy_fund_return_research_20260830_r01"
DEFAULT_EXPANSION_DIR = ROOT / "tmp" / "policy_factor_expansion_20260830_r01"
DEFAULT_INDUSTRY_DIR = ROOT / "data" / "raw" / "market" / "industry_ths"
DEFAULT_FUND_NAV_DIR = ROOT / "data" / "historical" / "nav"
DEFAULT_FUND_POOL = ROOT / "data" / "research" / "industry_fund_pool.json"
AUTHORIZATION_REF = "user_request:policy_persistent_research_20260830"
INPUT_SOURCE_ID = "local_policy_research_input"
INPUT_SOURCE_VERSION = "policy-research-input-v1"
ARTIFACT_SOURCE_ID = "local_policy_research_artifact"
ARTIFACT_SOURCE_VERSION = "policy-factor-research-v1"


class PolicyPersistenceError(RuntimeError):
    """Raised when a local artifact cannot be persisted safely."""


@dataclass(frozen=True)
class FileSpec:
    logical_name: str
    path: Path
    view_type: str
    entity_type: str
    entity_key: str
    fields: tuple[str, ...]
    window_start: str = ""
    window_end: str = ""
    as_of: str = "2026-08-30"


def _file_sha256(path: Path) -> str:
    try:
        return sha256_bytes(path.read_bytes())
    except OSError as exc:
        raise PolicyPersistenceError(f"cannot read local artifact: {path}") from exc


def _required_files(specs: Sequence[FileSpec]) -> None:
    missing = [str(spec.path) for spec in specs if not spec.path.is_file()]
    if missing:
        raise PolicyPersistenceError("missing local artifacts: " + ", ".join(missing))


def _parse_date(value: object) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _jsonl_stats(path: Path) -> dict[str, Any]:
    count = 0
    dates: list[date] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise PolicyPersistenceError(f"cannot read JSONL: {path}") from exc
    for line_number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PolicyPersistenceError(f"invalid JSONL at {path}:{line_number}") from exc
        if not isinstance(row, dict):
            raise PolicyPersistenceError(f"JSONL row is not an object at {path}:{line_number}")
        count += 1
        for field in ("published_at", "event_date", "date"):
            parsed = _parse_date(row.get(field))
            if parsed is not None:
                dates.append(parsed)
                break
    return _date_stats(count, dates)


def _csv_stats(path: Path, value_field: str = "close") -> dict[str, Any]:
    dates: list[date] = []
    count = 0
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames or not {"date", value_field}.issubset(reader.fieldnames):
                raise PolicyPersistenceError(
                    f"CSV missing date/{value_field}: {path}"
                )
            for row in reader:
                count += 1
                parsed = _parse_date(row.get("date"))
                if parsed is not None:
                    dates.append(parsed)
    except OSError as exc:
        raise PolicyPersistenceError(f"cannot read CSV: {path}") from exc
    return _date_stats(count, dates)


def _generic_stats(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyPersistenceError(f"cannot read JSON artifact: {path}") from exc
    if not isinstance(value, (dict, list)):
        raise PolicyPersistenceError(f"JSON artifact must be object/list: {path}")
    return {"row_count": len(value) if isinstance(value, list) else 1}


def _union_manifest_input(union_dir: Path, key: str) -> Path | None:
    manifest_path = union_dir / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyPersistenceError(
            f"cannot read union manifest: {manifest_path}"
        ) from exc
    item = (manifest.get("inputs") or {}).get(key)
    if not isinstance(item, Mapping):
        return None
    path = item.get("path")
    if not str(path or "").strip():
        raise PolicyPersistenceError(
            f"union manifest input has no path: {manifest_path}:{key}"
        )
    return Path(str(path))


def _date_stats(count: int, dates: Sequence[date]) -> dict[str, Any]:
    return {
        "row_count": int(count),
        "date_start": min(dates).isoformat() if dates else None,
        "date_end": max(dates).isoformat() if dates else None,
    }


def _file_stats(path: Path, *, csv_value_field: str = "close") -> dict[str, Any]:
    if path.suffix.lower() == ".jsonl":
        return _jsonl_stats(path)
    if path.suffix.lower() == ".csv":
        return _csv_stats(path, csv_value_field)
    return _generic_stats(path)


def _policy_window(clean_path: Path) -> tuple[str, str]:
    stats = _jsonl_stats(clean_path)
    return str(stats.get("date_start") or ""), str(stats.get("date_end") or "")


def _fund_codes_from_pool(path: Path) -> list[str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyPersistenceError(f"invalid fund pool: {path}") from exc
    if not isinstance(payload, Mapping):
        raise PolicyPersistenceError(f"fund pool must be an object: {path}")
    codes: set[str] = set()
    for entry in payload.values():
        if not isinstance(entry, Mapping):
            continue
        for value in entry.get("funds") or []:
            text = str(value or "").strip()
            if text.isdigit() and len(text) <= 6:
                codes.add(text.zfill(6))
    if not codes:
        raise PolicyPersistenceError(f"fund pool has no fund codes: {path}")
    return sorted(codes)


def _fund_codes_from_factor_panel(path: Path) -> list[str]:
    rows = _jsonl_stats(path)
    if int(rows.get("row_count", 0) or 0) <= 0:
        raise PolicyPersistenceError(f"fund factor panel has no rows: {path}")
    codes: set[str] = set()
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if isinstance(row, Mapping):
                text = str(row.get("fund_code") or "").strip()
                if text.isdigit() and len(text) <= 6:
                    codes.add(text.zfill(6))
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyPersistenceError(f"invalid fund factor panel: {path}") from exc
    if not codes:
        raise PolicyPersistenceError(f"fund factor panel has no fund codes: {path}")
    return sorted(codes)


def _spec(
    logical_name: str,
    path: Path,
    view_type: str,
    entity_type: str,
    entity_key: str,
    fields: Iterable[str],
    *,
    window_start: str = "",
    window_end: str = "",
) -> FileSpec:
    return FileSpec(
        logical_name=logical_name,
        path=path,
        view_type=view_type,
        entity_type=entity_type,
        entity_key=entity_key,
        fields=tuple(sorted({str(field) for field in fields if str(field).strip()})),
        window_start=window_start,
        window_end=window_end,
    )


def build_specs(
    panel_dir: Path,
    research_dir: Path,
    industry_dir: Path,
    *,
    policy_input_paths: Mapping[str, Path] | None = None,
    union_dir: Path | None = None,
    fund_dir: Path | None = None,
    fund_pool_path: Path | None = None,
    fund_return_dir: Path | None = None,
    fund_nav_dir: Path | None = None,
    expansion_dir: Path | None = None,
) -> tuple[list[FileSpec], list[FileSpec]]:
    """Return source-input and derived-artifact specs without changing files."""

    if policy_input_paths is None:
        policy_input_paths = {
            "clean": POLICY_ROOT / "red_head_reuse_20260830_r01" / "red_head_clean_403.jsonl",
            "normalization": (
                POLICY_ROOT
                / "offline_layers_20260830_r01"
                / "red_head_clean_403.target_only.v2.2.jsonl"
            ),
            "mapping": POLICY_ROOT / "target_gap_triage_20260830_r02" / "mapping_v3_candidates.target_only.jsonl",
            "derived": (
                POLICY_ROOT
                / "offline_layers_20260830_r01"
                / "red_head_clean_403.derived_features.v5.jsonl"
            ),
        }
    required_policy_keys = {"clean", "normalization", "mapping", "derived"}
    if set(policy_input_paths) != required_policy_keys:
        raise PolicyPersistenceError(
            "policy_input_paths must contain exactly clean/normalization/mapping/derived"
        )
    clean = Path(policy_input_paths["clean"])
    normalization = Path(policy_input_paths["normalization"])
    mapping = Path(policy_input_paths["mapping"])
    derived = Path(policy_input_paths["derived"])
    policy_start, policy_end = _policy_window(clean)
    policy_inputs = [
        _spec(
            "policy.clean_records",
            clean,
            POLICY_INPUT_VIEW_TYPE,
            "policy_clean_records",
            "red_head_clean_403",
            ("record_id", "published_at", "claims"),
            window_start=policy_start,
            window_end=policy_end,
        ),
        _spec(
            "policy.normalization.target_only_v2_2",
            normalization,
            POLICY_INPUT_VIEW_TYPE,
            "policy_normalization",
            "target_only_v2_2",
            ("claim_id", "target_raw", "matched_subsets"),
            window_start=policy_start,
            window_end=policy_end,
        ),
        _spec(
            "policy.mapping.candidate_v3",
            mapping,
            POLICY_INPUT_VIEW_TYPE,
            "policy_mapping_candidates",
            "mapping_v3_target_only",
            ("target_raw", "subset_id", "ths_candidates"),
            window_start=policy_start,
            window_end=policy_end,
        ),
        _spec(
            "policy.derived_features.v5",
            derived,
            POLICY_INPUT_VIEW_TYPE,
            "policy_derived_features",
            "derived_features_v5",
            ("claim_id", "policy_delta"),
            window_start=policy_start,
            window_end=policy_end,
        ),
    ]
    if union_dir is not None:
        policy_inputs.extend(
            [
                _spec(
                    "policy.union.summary",
                    union_dir / "union_summary.json",
                    POLICY_INPUT_VIEW_TYPE,
                    "policy_factor_union",
                    "summary",
                    ("summary",),
                    window_start=policy_start,
                    window_end=policy_end,
                ),
                _spec(
                    "policy.union.manifest",
                    union_dir / "manifest.json",
                    POLICY_INPUT_VIEW_TYPE,
                    "policy_factor_union",
                    "manifest",
                    ("manifest",),
                    window_start=policy_start,
                    window_end=policy_end,
                ),
            ]
        )
        for key, logical_name, entity_key in (
            ("v7_records", "policy.probe.v7_results", "v7"),
            ("v8_unique_records", "policy.probe.v8_unique_results", "v8_unique"),
        ):
            path = _union_manifest_input(union_dir, key)
            if path is None:
                continue
            stats = _jsonl_stats(path)
            policy_inputs.append(
                _spec(
                    logical_name,
                    path,
                    POLICY_INPUT_VIEW_TYPE,
                    "policy_probe_results",
                    entity_key,
                    ("record_id", "claims", "model", "prompt_version", "retrieved_at"),
                    window_start=str(stats.get("date_start") or ""),
                    window_end=str(stats.get("date_end") or ""),
                )
            )
    if fund_dir is not None or fund_return_dir is not None:
        fund_pool_path = fund_pool_path or DEFAULT_FUND_POOL
        policy_inputs.append(
            _spec(
                "policy.fund_pool.static",
                fund_pool_path,
                POLICY_INPUT_VIEW_TYPE,
                "policy_fund_pool",
                "static_proxy",
                ("industry_code", "funds"),
                window_start=policy_start,
                window_end=policy_end,
            )
        )
        if fund_return_dir is not None and fund_dir is None:
            fund_dir = ROOT / "tmp" / "policy_fund_factor_research_20260830_r01"

    if expansion_dir is not None:
        policy_inputs.extend(
            [
                _spec(
                    "policy.expansion.candidates",
                    expansion_dir / "expansion_candidates.jsonl",
                    POLICY_INPUT_VIEW_TYPE,
                    "policy_expansion_candidates",
                    "unprocessed",
                    ("candidate_id", "document_url", "published_at"),
                ),
                _spec(
                    "policy.expansion.summary",
                    expansion_dir / "expansion_summary.json",
                    POLICY_INPUT_VIEW_TYPE,
                    "policy_expansion",
                    "summary",
                    ("summary",),
                ),
                _spec(
                    "policy.expansion.red_head_candidates",
                    expansion_dir / "red_head_candidates.jsonl",
                    POLICY_INPUT_VIEW_TYPE,
                    "policy_expansion_candidates",
                    "red_head",
                    ("candidate_id", "document_url", "published_at"),
                ),
                _spec(
                    "policy.expansion.red_head_decisions",
                    expansion_dir / "red_head_decisions.jsonl",
                    POLICY_INPUT_VIEW_TYPE,
                    "policy_expansion_audit",
                    "red_head_decisions",
                    ("candidate_id", "decision", "reason_codes"),
                ),
                _spec(
                    "policy.expansion.manifest",
                    expansion_dir / "manifest.json",
                    POLICY_INPUT_VIEW_TYPE,
                    "policy_expansion",
                    "manifest",
                    ("manifest",),
                ),
            ]
        )

    fund_nav_specs: list[FileSpec] = []
    if fund_dir is not None or fund_return_dir is not None:
        nav_root = fund_nav_dir or DEFAULT_FUND_NAV_DIR
        if fund_dir is not None:
            fund_codes = _fund_codes_from_factor_panel(
                fund_dir / "fund_daily_factor_panel.jsonl"
            )
        else:
            fund_codes = _fund_codes_from_pool(fund_pool_path or DEFAULT_FUND_POOL)
        for code in fund_codes:
            nav_path = nav_root / f"{code}.csv"
            stats = _csv_stats(nav_path, "nav")
            fund_nav_specs.append(
                _spec(
                    f"fund.nav.{code}",
                    nav_path,
                    "fund_nav_input",
                    "fund_nav_research",
                    code,
                    ("date", "nav"),
                    window_start=str(stats.get("date_start") or ""),
                    window_end=str(stats.get("date_end") or ""),
                )
            )

    panel_specs = [
        _spec(
            "policy.event_panel.events",
            panel_dir / "policy_event_candidates.jsonl",
            POLICY_PANEL_VIEW_TYPE,
            "policy_event_panel",
            "events",
            ("event_date", "ths_code", "signed_strength_sum"),
            window_start=policy_start,
            window_end=policy_end,
        ),
        _spec(
            "policy.event_panel.daily",
            panel_dir / "policy_target_daily_panel.jsonl",
            POLICY_PANEL_VIEW_TYPE,
            "policy_event_panel",
            "daily",
            ("event_date", "subset_id", "signed_strength_sum"),
            window_start=policy_start,
            window_end=policy_end,
        ),
        _spec(
            "policy.event_panel.summary",
            panel_dir / "panel_summary.json",
            POLICY_PANEL_VIEW_TYPE,
            "policy_event_panel",
            "summary",
            ("summary",),
            window_start=policy_start,
            window_end=policy_end,
        ),
        _spec(
            "policy.event_panel.manifest",
            panel_dir / "manifest.json",
            POLICY_PANEL_VIEW_TYPE,
            "policy_event_panel",
            "manifest",
            ("manifest",),
            window_start=policy_start,
            window_end=policy_end,
        ),
    ]

    research_specs = [
        _spec(
            "policy.factor.panel",
            research_dir / "policy_factor_panel.jsonl",
            POLICY_FACTOR_VIEW_TYPE,
            "policy_factor_panel",
            "factor_panel",
            ("event_date", "ths_code", "factor_value"),
            window_start=policy_start,
            window_end=policy_end,
        ),
        _spec(
            "policy.factor.event_observations",
            research_dir / "event_observations.jsonl",
            POLICY_FACTOR_VIEW_TYPE,
            "policy_factor_observations",
            "event_observations",
            ("event_date", "ths_code", "forward_return", "excess_return"),
            window_start=policy_start,
            window_end=policy_end,
        ),
        _spec(
            "policy.factor.ic_periods",
            research_dir / "cross_section_ic_periods.jsonl",
            POLICY_FACTOR_VIEW_TYPE,
            "policy_factor_ic",
            "cross_section_periods",
            ("event_date", "horizon", "ic"),
            window_start=policy_start,
            window_end=policy_end,
        ),
        _spec(
            "policy.factor.summary",
            research_dir / "research_summary.json",
            POLICY_FACTOR_VIEW_TYPE,
            "policy_factor_report",
            "summary",
            ("summary",),
            window_start=policy_start,
            window_end=policy_end,
        ),
        _spec(
            "policy.factor.manifest",
            research_dir / "manifest.json",
            POLICY_FACTOR_VIEW_TYPE,
            "policy_factor_report",
            "manifest",
            ("manifest",),
            window_start=policy_start,
            window_end=policy_end,
        ),
    ]
    fund_specs: list[FileSpec] = []
    if fund_dir is not None:
        fund_specs = [
            _spec(
                "policy.fund_applicability.relations",
                fund_dir / "fund_factor_relations.jsonl",
                POLICY_FACTOR_VIEW_TYPE,
                "policy_fund_applicability",
                "relations",
                ("event_date", "fund_code", "ths_code", "factor_value"),
                window_start=policy_start,
                window_end=policy_end,
            ),
            _spec(
                "policy.fund_applicability.panel",
                fund_dir / "fund_daily_factor_panel.jsonl",
                POLICY_FACTOR_VIEW_TYPE,
                "policy_fund_factor_panel",
                "fund_daily",
                ("event_date", "fund_code", "factor_value"),
                window_start=policy_start,
                window_end=policy_end,
            ),
            _spec(
                "policy.fund_applicability.summary",
                fund_dir / "research_summary.json",
                POLICY_FACTOR_VIEW_TYPE,
                "policy_fund_factor_report",
                "summary",
                ("summary",),
                window_start=policy_start,
                window_end=policy_end,
            ),
            _spec(
                "policy.fund_applicability.manifest",
                fund_dir / "manifest.json",
                POLICY_FACTOR_VIEW_TYPE,
                "policy_fund_factor_report",
                "manifest",
                ("manifest",),
                window_start=policy_start,
                window_end=policy_end,
            ),
        ]
    fund_return_specs: list[FileSpec] = []
    if fund_return_dir is not None:
        fund_return_specs = [
            _spec(
                "policy.fund_returns.observations",
                fund_return_dir / "fund_event_observations.jsonl",
                POLICY_FACTOR_VIEW_TYPE,
                "policy_fund_return_observations",
                "observations",
                ("event_date", "fund_code", "forward_return", "excess_return"),
                window_start=policy_start,
                window_end=policy_end,
            ),
            _spec(
                "policy.fund_returns.ic_periods",
                fund_return_dir / "fund_cross_section_ic_periods.jsonl",
                POLICY_FACTOR_VIEW_TYPE,
                "policy_fund_return_ic",
                "cross_section_periods",
                ("event_date", "horizon", "ic"),
                window_start=policy_start,
                window_end=policy_end,
            ),
            _spec(
                "policy.fund_returns.summary",
                fund_return_dir / "research_summary.json",
                POLICY_FACTOR_VIEW_TYPE,
                "policy_fund_return_report",
                "summary",
                ("summary",),
                window_start=policy_start,
                window_end=policy_end,
            ),
            _spec(
                "policy.fund_returns.manifest",
                fund_return_dir / "manifest.json",
                POLICY_FACTOR_VIEW_TYPE,
                "policy_fund_return_report",
                "manifest",
                ("manifest",),
                window_start=policy_start,
                window_end=policy_end,
            ),
        ]

    industry_specs = []
    for path in sorted(industry_dir.glob("*.csv")):
        stats = _csv_stats(path)
        industry_specs.append(
            _spec(
                f"industry.close.{path.stem}",
                path,
                "industry_input",
                "industry_index_close",
                path.stem,
                ("date", "close"),
                window_start=str(stats.get("date_start") or ""),
                window_end=str(stats.get("date_end") or ""),
            )
        )
    return (
        policy_inputs + fund_nav_specs + industry_specs,
        panel_specs + research_specs + fund_specs + fund_return_specs,
    )


def _round_id(prefix: str, specs: Sequence[FileSpec]) -> str:
    payload = [
        {
            "persistence_version": POLICY_PERSISTENCE_VERSION,
            "logical_name": spec.logical_name,
            "sha256": _file_sha256(spec.path),
            "entity_type": spec.entity_type,
            "entity_key": spec.entity_key,
            "fields": list(spec.fields),
            "window_start": spec.window_start,
            "window_end": spec.window_end,
        }
        for spec in specs
    ]
    digest = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()[:16]
    return f"{prefix}-{digest}"


def _register_round(
    store: LocalResearchStore,
    round_id: str,
    specs: Sequence[FileSpec],
    *,
    source_id: str,
    source_version: str,
    license_status: str,
) -> None:
    hashes = {
        spec.logical_name: _file_sha256(spec.path)
        for spec in specs
    }
    scope = {
        "purpose": "policy_factor_research_persistence",
        "logical_names": [spec.logical_name for spec in specs],
        "input_hashes": hashes,
        "persistence_snapshot": "2026-08-30",
    }
    field_schema = {
        spec.logical_name: {
            "entity_type": spec.entity_type,
            "entity_key": spec.entity_key,
            "fields": list(spec.fields),
            "window_start": spec.window_start,
            "window_end": spec.window_end,
        }
        for spec in specs
    }
    store.register_round(
        round_id,
        source_id=source_id,
        source_version=source_version,
        provider="local_research_store",
        retrieval_method="local_import",
        authorization_ref=AUTHORIZATION_REF,
        license_status=license_status,
        scope=scope,
        field_schema=field_schema,
        status="open",
    )


def _ensure_observation(
    store: LocalResearchStore,
    round_id: str,
    spec: FileSpec,
    *,
    source_id: str,
    source_version: str,
) -> tuple[StoredObservation, dict[str, Any]]:
    body = spec.path.read_bytes()
    digest = sha256_bytes(body)
    existing = store.find_reusable_observations(
        source_id=source_id,
        source_version=source_version,
        entity_type=spec.entity_type,
        entity_key=spec.entity_key,
        window_start=spec.window_start,
        window_end=spec.window_end,
        as_of=spec.as_of,
    )
    for row in existing:
        if row["round_id"] == round_id and row["raw_sha256"] == digest:
            return (
                StoredObservation(row["observation_id"], row["round_id"], digest, "success"),
                _file_stats(
                    spec.path,
                    csv_value_field="nav" if spec.view_type == "fund_nav_input" else "close",
                ),
            )
    round_info = store.get_round(round_id)
    if round_info["status"] == "closed":
        raise PolicyPersistenceError(
            f"closed persistence round does not contain current artifact: {spec.logical_name}"
        )
    observation = store.record_observation(
        round_id,
        entity_type=spec.entity_type,
        entity_key=spec.entity_key,
        field_set=spec.fields,
        window_start=spec.window_start,
        window_end=spec.window_end,
        as_of=spec.as_of,
        endpoint=f"local_import://{spec.logical_name}",
        method="FILE",
        status="success",
        body=body,
        media_type="text/csv" if spec.path.suffix.lower() == ".csv" else "application/json",
        response_meta={
            "logical_name": spec.logical_name,
            "source_filename": spec.path.name,
            "content_sha256": digest,
            "research_only": True,
            "production_allowed": False,
        },
    )
    stats = _file_stats(
        spec.path,
        csv_value_field="nav" if spec.view_type == "fund_nav_input" else "close",
    )
    for field, value in stats.items():
        store.record_fact(
            observation.observation_id,
            field_name=f"persist.{field}",
            value=value,
            semantic_status="observed",
            parser_id="persist_policy_research",
            parser_version=POLICY_PERSISTENCE_VERSION,
            locator=str(spec.path.resolve()),
        )
    return observation, stats


def _safe_name(value: str) -> str:
    return "".join(char if char.isalnum() or char in "._-" else "_" for char in value)


def _materialize(store: LocalResearchStore, spec: FileSpec, digest: str) -> Path:
    suffix = spec.path.suffix or ".blob"
    relative = Path("views") / spec.view_type / f"{_safe_name(spec.logical_name)}.{digest[:16]}{suffix}"
    target = store.root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    body = spec.path.read_bytes()
    if target.exists():
        if sha256_bytes(target.read_bytes()) != digest:
            raise PolicyPersistenceError(f"immutable view path has different content: {target}")
    else:
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=target.parent, prefix=f".{target.name}.", delete=False
            ) as handle:
                temporary = Path(handle.name)
                handle.write(body)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, target)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()
    return relative


def _persist_view(
    store: LocalResearchStore,
    round_id: str,
    spec: FileSpec,
    observation: StoredObservation,
    dependencies: Sequence[str],
    *,
    dataset_id: str | None = None,
) -> dict[str, Any]:
    digest = _file_sha256(spec.path)
    relative = _materialize(store, spec, digest)
    dependency_ids = sorted(set(dependencies or [observation.observation_id]))
    dependency_fingerprint = hashlib.sha256(
        canonical_json(dependency_ids).encode("utf-8")
    ).hexdigest()[:12]
    view_id = f"{spec.view_type}:{spec.logical_name}:{digest[:16]}"
    if spec.view_type not in {POLICY_INPUT_VIEW_TYPE, "industry_input", "fund_nav_input"}:
        view_id = f"{view_id}:{dependency_fingerprint}"
    dataset_id = str(dataset_id or "").strip() or None
    if dataset_id is not None:
        if spec.view_type in {POLICY_INPUT_VIEW_TYPE, "industry_input", "fund_nav_input"}:
            view_id = f"{view_id}:{dependency_fingerprint}"
        view_id = f"{view_id}:dataset:{_safe_name(dataset_id)}"
    view_id = f"{view_id}:round:{_safe_name(round_id)}"
    selector: dict[str, Any] = {
        "logical_name": spec.logical_name,
        "content_sha256": digest,
    }
    if dataset_id is not None:
        selector["dataset_id"] = dataset_id
    selector["view_round_id"] = round_id
    # Keep the legacy round marker for already-imported source input views.
    # Derived views are identified by their content and dependency observation
    # IDs; tying them to an artifact import round makes identical reruns clash
    # when only the importer creates a new round.
    if spec.view_type in {POLICY_INPUT_VIEW_TYPE, "industry_input"}:
        selector["import_round_id"] = round_id
    expected_fields = sorted({"raw_bytes", *spec.fields})
    prior = next(
        (
            row
            for row in store.list_views(view_type=spec.view_type)
            if row["view_id"] == view_id
        ),
        None,
    )
    if prior is not None and (
        "import_round_id" in prior["selector"]
        or "source_path" in prior["selector"]
    ):
        prior_selector = dict(prior["selector"])
        prior_selector.pop("import_round_id", None)
        prior_selector.pop("source_path", None)
        comparable_selector = dict(selector)
        comparable_selector.pop("import_round_id", None)
        comparable_selector.pop("source_path", None)
        prior_dependencies = sorted(set(prior["input_observation_ids"]))
        expected_dependencies = dependency_ids
        if (
            prior_selector == comparable_selector
            and prior_dependencies == expected_dependencies
            and sorted(prior["field_set"]) == expected_fields
            and prior["code_version"] == POLICY_PERSISTENCE_VERSION
            and prior["output_relative_path"] == relative.as_posix()
            and prior["output_sha256"] == digest
            and prior["status"] == "research_only"
        ):
            return {
                "view_id": view_id,
                "path": str((store.root / relative).resolve()),
                "sha256": digest,
                "observation_id": observation.observation_id,
            }
    store.register_view(
        view_id,
        view_type=spec.view_type,
        selector=selector,
        input_observation_ids=dependency_ids,
        field_set=expected_fields,
        code_version=POLICY_PERSISTENCE_VERSION,
        output_relative_path=relative,
        output_sha256=digest,
        status="research_only",
    )
    return {
        "view_id": view_id,
        "path": str((store.root / relative).resolve()),
        "sha256": digest,
        "observation_id": observation.observation_id,
    }


def persist_policy_research(
    *,
    store_root: Path,
    panel_dir: Path,
    research_dir: Path,
    industry_dir: Path,
    policy_input_paths: Mapping[str, Path] | None = None,
    union_dir: Path | None = None,
    fund_dir: Path | None = None,
    fund_pool_path: Path | None = None,
    fund_return_dir: Path | None = None,
    fund_nav_dir: Path | None = None,
    expansion_dir: Path | None = None,
    dataset_id: str | None = None,
) -> dict[str, Any]:
    input_specs, artifact_specs = build_specs(
        panel_dir,
        research_dir,
        industry_dir,
        policy_input_paths=policy_input_paths,
        union_dir=union_dir,
        fund_dir=fund_dir,
        fund_pool_path=fund_pool_path,
        fund_return_dir=fund_return_dir,
        fund_nav_dir=fund_nav_dir,
        expansion_dir=expansion_dir,
    )
    _required_files([*input_specs, *artifact_specs])
    store = LocalResearchStore(store_root)
    input_round_id = _round_id("policy-inputs", input_specs)
    artifact_round_id = _round_id("policy-artifacts", artifact_specs)
    dataset_id = str(dataset_id or "").strip() or (
        union_dir.name if union_dir is not None else f"round-{input_round_id}"
    )
    _register_round(
        store,
        input_round_id,
        input_specs,
        source_id=INPUT_SOURCE_ID,
        source_version=INPUT_SOURCE_VERSION,
        license_status="unknown",
    )
    _register_round(
        store,
        artifact_round_id,
        artifact_specs,
        source_id=ARTIFACT_SOURCE_ID,
        source_version=ARTIFACT_SOURCE_VERSION,
        license_status="not_applicable",
    )

    observations: dict[str, StoredObservation] = {}
    for spec in input_specs:
        observation, _ = _ensure_observation(
            store,
            input_round_id,
            spec,
            source_id=INPUT_SOURCE_ID,
            source_version=INPUT_SOURCE_VERSION,
        )
        observations[spec.logical_name] = observation
    if store.get_round(input_round_id)["status"] == "open":
        store.close_round(input_round_id)

    for spec in artifact_specs:
        observation, _ = _ensure_observation(
            store,
            artifact_round_id,
            spec,
            source_id=ARTIFACT_SOURCE_ID,
            source_version=ARTIFACT_SOURCE_VERSION,
        )
        observations[spec.logical_name] = observation
    if store.get_round(artifact_round_id)["status"] == "open":
        store.close_round(artifact_round_id)

    policy_input_ids = [
        observations[name].observation_id
        for name in (
            "policy.clean_records",
            "policy.normalization.target_only_v2_2",
            "policy.mapping.candidate_v3",
            "policy.derived_features.v5",
            "policy.probe.v7_results",
            "policy.probe.v8_unique_results",
        )
        if name in observations
    ]
    industry_ids = [
        observations[spec.logical_name].observation_id
        for spec in input_specs
        if spec.view_type == "industry_input"
    ]
    fund_nav_ids = [
        observations[spec.logical_name].observation_id
        for spec in input_specs
        if spec.view_type == "fund_nav_input"
    ]
    views: dict[str, dict[str, Any]] = {}
    for spec in input_specs:
        views[spec.logical_name] = _persist_view(
            store,
            input_round_id,
            spec,
            observations[spec.logical_name],
            [observations[spec.logical_name].observation_id],
            dataset_id=dataset_id,
        )
    for spec in artifact_specs:
        if spec.view_type == POLICY_PANEL_VIEW_TYPE:
            dependencies = policy_input_ids
        elif spec.logical_name.startswith("policy.fund_applicability."):
            dependencies = [
                observations["policy.factor.panel"].observation_id,
                observations["policy.fund_pool.static"].observation_id,
            ]
        elif spec.logical_name.startswith("policy.fund_returns."):
            dependencies = [
                observations["policy.fund_applicability.panel"].observation_id,
                *fund_nav_ids,
            ]
        else:
            dependencies = [
                observations["policy.event_panel.events"].observation_id,
                *industry_ids,
            ]
        views[spec.logical_name] = _persist_view(
            store,
            artifact_round_id,
            spec,
            observations[spec.logical_name],
            dependencies,
            dataset_id=dataset_id,
        )

    errors = store.verify()
    if errors:
        raise PolicyPersistenceError("persistent store verification failed: " + "; ".join(errors))
    return {
        "schema": POLICY_PERSISTENCE_VERSION,
        "research_only": True,
        "official_evidence": False,
        "production_allowed": False,
        "gate_unlock": False,
        "llm_calls": 0,
        "network_calls": 0,
        "store_root": str(store.root),
        "dataset_id": dataset_id,
        "input_round_id": input_round_id,
        "artifact_round_id": artifact_round_id,
        "counts": store.counts(),
        "view_count": len(views),
        "views": views,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store-root", type=Path, default=DEFAULT_STORE_ROOT)
    parser.add_argument("--panel-dir", type=Path, default=DEFAULT_PANEL_DIR)
    parser.add_argument("--research-dir", type=Path, default=DEFAULT_RESEARCH_DIR)
    parser.add_argument("--industry-dir", type=Path, default=DEFAULT_INDUSTRY_DIR)
    parser.add_argument("--clean", type=Path, default=None)
    parser.add_argument("--normalization", type=Path, default=None)
    parser.add_argument("--mapping", type=Path, default=None)
    parser.add_argument("--derived", type=Path, default=None)
    parser.add_argument("--union-dir", type=Path, default=None)
    parser.add_argument("--fund-dir", type=Path, default=None)
    parser.add_argument("--fund-pool", type=Path, default=None)
    parser.add_argument("--fund-return-dir", type=Path, default=None)
    parser.add_argument("--fund-nav-dir", type=Path, default=None)
    parser.add_argument("--expansion-dir", type=Path, default=None)
    parser.add_argument("--dataset-id", type=str, default=None)
    args = parser.parse_args(argv)
    try:
        policy_paths = {
            "clean": args.clean,
            "normalization": args.normalization,
            "mapping": args.mapping,
            "derived": args.derived,
        }
        if any(value is not None for value in policy_paths.values()) and not all(
            value is not None for value in policy_paths.values()
        ):
            raise PolicyPersistenceError(
                "--clean/--normalization/--mapping/--derived must be supplied together"
            )
        report = persist_policy_research(
            store_root=args.store_root,
            panel_dir=args.panel_dir,
            research_dir=args.research_dir,
            industry_dir=args.industry_dir,
            policy_input_paths=(
                {key: Path(value) for key, value in policy_paths.items()}
                if all(value is not None for value in policy_paths.values())
                else None
            ),
            union_dir=args.union_dir,
            fund_dir=args.fund_dir,
            fund_pool_path=args.fund_pool,
            fund_return_dir=args.fund_return_dir,
            fund_nav_dir=args.fund_nav_dir,
            expansion_dir=args.expansion_dir,
            dataset_id=args.dataset_id,
        )
    except (OSError, LocalResearchStoreError, PolicyPersistenceError) as exc:
        print(f"policy research persistence blocked: {exc}")
        return 2
    print(
        "policy research persisted: "
        f"views={report['view_count']}, "
        f"rounds={report['counts']['acquisition_rounds']}, "
        "research_only=true, production_allowed=false, gate_unlock=false"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
