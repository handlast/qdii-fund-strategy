"""Frozen input manifests and deterministic replay helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
import hashlib
import json
import os
from typing import Any

from core.backtest.canonical import canonical_json_sha256, canonicalize_json


INPUT_MANIFEST_MISMATCH = "INPUT_MANIFEST_MISMATCH"
_MANIFEST_HASH_KEY = "manifest_sha256"
_VOLATILE_RESULT_KEYS = frozenset(
    {
        "run_id",
        "run_at",
        "run_dir",
        "result_path",
        "source_path",
        "absolute_path",
        "runtime_seconds",
        "elapsed_seconds",
        "created_at",
        "generated_at",
    }
)


class InputManifestMismatch(ValueError):
    """Raised when a replay is attempted with changed inputs or code."""

    status = INPUT_MANIFEST_MISMATCH

    def __init__(self, message: str = INPUT_MANIFEST_MISMATCH) -> None:
        super().__init__(f"{INPUT_MANIFEST_MISMATCH}: {message}")


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _display_path(path: Path, root: Path | None) -> str:
    resolved = path.resolve()
    if root is not None:
        try:
            return resolved.relative_to(root.resolve()).as_posix()
        except ValueError:
            pass
    return path.name


def _file_records(paths: Sequence[str | Path], root: Path | None) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    for raw_path in sorted({str(path) for path in paths}):
        path = Path(raw_path)
        record: dict[str, object] = {
            "path": _display_path(path, root),
            "exists": path.is_file(),
        }
        if path.is_file():
            record["sha256"] = sha256_file(path)
            record["size"] = path.stat().st_size
        else:
            record["sha256"] = None
            record["size"] = None
        records.append(record)
    return records


def _without_manifest_hash(value: Mapping[str, object]) -> dict[str, object]:
    return {str(key): item for key, item in value.items() if key != _MANIFEST_HASH_KEY}


def build_input_manifest(
    *,
    csv_paths: Sequence[str | Path] = (),
    sidecar_paths: Sequence[str | Path] = (),
    code_paths: Sequence[str | Path] = (),
    root: str | Path | None = None,
    fund_codes: Sequence[str] = (),
    fields: Sequence[str] = (),
    nav_basis: str = "unit_nav_unadjusted_research_only",
    config: Mapping[str, object] | None = None,
    factor_names: Sequence[str] = (),
    train_months: int | None = None,
    test_months: int | None = None,
    fee_schedule: Mapping[str, object] | None = None,
    execution_policy: str = "next_available_nav",
    timezone: str = "Asia/Shanghai",
    currency: str = "CNY",
    date_semantics: str = "fund_nav_date",
    contract: Mapping[str, object] | None = None,
) -> dict[str, object]:
    """Create a stable manifest from all inputs that can affect a result."""
    root_path = Path(root).resolve() if root is not None else None
    payload: dict[str, object] = {
        "manifest_version": 1,
        "fund_codes": sorted({str(code) for code in fund_codes}),
        "fields": [str(field) for field in fields],
        "nav_basis": str(nav_basis),
        "config": dict(config or {}),
        "factor_names": sorted({str(name) for name in factor_names}),
        "train_months": train_months,
        "test_months": test_months,
        "fee_schedule": dict(fee_schedule or {}),
        "execution_policy": str(execution_policy),
        "timezone": str(timezone),
        "currency": str(currency),
        "date_semantics": str(date_semantics),
        "contract": dict(contract or {}),
        "csv": _file_records(csv_paths, root_path),
        "sidecar": _file_records(sidecar_paths, root_path),
        "code": _file_records(code_paths, root_path),
    }
    canonical = canonicalize_json(payload)
    result = dict(canonical)
    result[_MANIFEST_HASH_KEY] = canonical_json_sha256(canonical)
    return result


def input_manifest_sha256(manifest: Mapping[str, object]) -> str:
    """Hash a manifest without trusting a caller-provided hash field."""
    return canonical_json_sha256(_without_manifest_hash(manifest))


def verify_input_manifest(
    expected: Mapping[str, object],
    current: Mapping[str, object],
) -> bool:
    """Raise ``INPUT_MANIFEST_MISMATCH`` instead of silently using new data."""
    expected_payload = _without_manifest_hash(expected)
    current_payload = _without_manifest_hash(current)
    if canonical_json_sha256(expected_payload) != canonical_json_sha256(current_payload):
        raise InputManifestMismatch("manifest content differs")
    expected_hash = expected.get(_MANIFEST_HASH_KEY)
    if expected_hash is not None and str(expected_hash) != input_manifest_sha256(expected):
        raise InputManifestMismatch("expected manifest hash is invalid")
    current_hash = current.get(_MANIFEST_HASH_KEY)
    if current_hash is not None and str(current_hash) != input_manifest_sha256(current):
        raise InputManifestMismatch("current manifest hash is invalid")
    return True


def load_input_manifest(path: str | Path) -> dict[str, object]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_input_manifest(path: str | Path, manifest: Mapping[str, object]) -> str:
    """Write a stable manifest and return its self-contained hash."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    normalized = dict(manifest)
    normalized[_MANIFEST_HASH_KEY] = input_manifest_sha256(normalized)
    target.write_text(
        json.dumps(normalized, ensure_ascii=False, sort_keys=True, indent=2),
        encoding="utf-8",
    )
    return str(normalized[_MANIFEST_HASH_KEY])


def canonical_result_payload(value: Any) -> Any:
    """Remove runtime identity/path fields before canonical result hashing."""
    if isinstance(value, Mapping):
        return {
            str(key): canonical_result_payload(item)
            for key, item in value.items()
            if str(key) not in _VOLATILE_RESULT_KEYS
            and not (
                isinstance(item, str)
                and (str(key).lower().endswith("path") or str(key).lower() == "path")
                and os.path.isabs(item)
            )
        }
    if isinstance(value, (list, tuple)):
        return [canonical_result_payload(item) for item in value]
    if isinstance(value, Path):
        raise ValueError("canonical results cannot contain filesystem paths")
    return value


def canonical_result_sha256(value: Any) -> str:
    return canonical_json_sha256(canonical_result_payload(value))


def replay_status_on_manifest_mismatch(exc: InputManifestMismatch) -> dict[str, object]:
    """Convert a mismatch to a stable blocked status for JSON callers."""
    return {
        "status": INPUT_MANIFEST_MISMATCH,
        "research_only": True,
        "production_allowed": False,
        "gate_unlock": False,
        "error": str(exc),
    }


__all__ = [
    "INPUT_MANIFEST_MISMATCH",
    "InputManifestMismatch",
    "build_input_manifest",
    "canonical_result_payload",
    "canonical_result_sha256",
    "input_manifest_sha256",
    "load_input_manifest",
    "replay_status_on_manifest_mismatch",
    "sha256_file",
    "verify_input_manifest",
    "write_input_manifest",
]
