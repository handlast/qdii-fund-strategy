"""Canonical JSON helpers for deterministic research-result artifacts.

Run metadata is intentionally kept out of this module's payload contract.  A
caller can put timestamps and paths in a separate run record, while the result
payload remains stable for identical inputs.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np


class CanonicalJSONError(ValueError):
    """Raised when a value cannot be represented deterministically as JSON."""


def _canonical_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool)):
        return value

    if isinstance(value, (int, np.integer)) and not isinstance(value, bool):
        return int(value)

    if isinstance(value, (float, np.floating)):
        result = float(value)
        if not math.isfinite(result):
            raise CanonicalJSONError("canonical JSON does not allow NaN or Infinity")
        return result

    if isinstance(value, (datetime, date)):
        return value.isoformat()

    if is_dataclass(value) and not isinstance(value, type):
        return _canonical_value(asdict(value))

    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise CanonicalJSONError(
                    f"canonical JSON mapping keys must be strings: {key!r}"
                )
            if key in result:
                raise CanonicalJSONError(f"duplicate canonical JSON key: {key!r}")
            result[key] = _canonical_value(item)
        return result

    if isinstance(value, (list, tuple)):
        return [_canonical_value(item) for item in value]

    if isinstance(value, (set, frozenset)):
        items = [_canonical_value(item) for item in value]
        return sorted(
            items,
            key=lambda item: json.dumps(
                item,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ),
        )

    if isinstance(value, np.ndarray):
        return _canonical_value(value.tolist())

    if isinstance(value, Path):
        raise CanonicalJSONError("filesystem paths do not belong in canonical results")

    raise CanonicalJSONError(
        f"unsupported canonical JSON value type: {type(value).__name__}"
    )


def canonicalize_json(value: Any) -> Any:
    """Return a JSON-compatible, recursively validated canonical value."""

    return _canonical_value(value)


def canonical_json_bytes(value: Any) -> bytes:
    """Serialize ``value`` using the repository's canonical JSON contract."""

    return json.dumps(
        canonicalize_json(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def canonical_json_text(value: Any) -> str:
    """Return canonical JSON text without a trailing newline."""

    return canonical_json_bytes(value).decode("utf-8")


def canonical_json_sha256(value: Any) -> str:
    """Return the SHA-256 of canonical UTF-8 JSON bytes."""

    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def write_canonical_json(path: Path, value: Any) -> str:
    """Write canonical JSON and return its canonical-result SHA-256."""

    payload = canonical_json_bytes(value)
    path.write_bytes(payload)
    return hashlib.sha256(payload).hexdigest()


__all__ = [
    "CanonicalJSONError",
    "canonicalize_json",
    "canonical_json_bytes",
    "canonical_json_text",
    "canonical_json_sha256",
    "write_canonical_json",
]
